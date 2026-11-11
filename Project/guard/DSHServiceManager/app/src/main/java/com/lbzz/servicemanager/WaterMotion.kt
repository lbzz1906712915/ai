package com.lbzz.servicemanager

import android.content.Context
import android.graphics.drawable.Drawable
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.os.Handler
import android.os.Looper
import android.view.Display
import android.view.Surface
import android.view.WindowManager
import java.lang.ref.WeakReference
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.sqrt

/** 设备系重力向量 → 屏幕系（按显示旋转补偿，纯函数便于核对）。
 *  平板横屏（2026-11-11 用户报"水位还在用竖屏的水平线"）：UI 相对设备自然方向转了 90°，
 *  重力角必须跟着转，否则水面永远停在竖屏的横线上。旋转 0 度恒等，手机竖屏行为不变。
 *  符号以平板实测钉死（2026-11-11 用户实机验证）：ROTATION_90＝设备逆时针转 90°，
 *  此姿位静止时物理上＝设备 +x，必须映射出 sy>0（水贴罐底），即 (−y, x)。 */
internal fun screenGravity(x: Float, y: Float, rotation: Int): Pair<Float, Float> = when (rotation) {
    Surface.ROTATION_90 -> -y to x
    Surface.ROTATION_180 -> -x to -y
    Surface.ROTATION_270 -> y to -x
    else -> x to y
}

/** 水位罐运动引擎（单例，2026-11-11 用户定"手机方向驱动水面"）：
 *  - 加速度计（含重力）给出倾斜角与晃动能量；倾角按显示旋转补偿（screenGravity），
 *    平板横屏水面竖线、竖屏横线，转屏下一拍跟换；
 *  - 20fps 全局单心跳：推进波浪相位、衰减晃动能量、重绘注册的罐；
 *  - 滚动冻结期间状态照算、只跳过重绘；
 *  - 罐由 WaveFillDrawable 构造时自注册（弱引用），清空后心跳自停。 */
object WaterMotion : SensorEventListener {
    private const val TICK_MS = 50L       // 20fps
    private const val G = 9.81f
    private const val DEAD_ZONE = 0.5f    // m/s²：低于此视为手抖
    private const val GAIN = 0.04f        // 扰动 → 晃动能量注入
    private const val DAMP = 0.90f        // 每 tick 能量衰减
    private const val STOP_AT = 0.02f     // 能量低于此归零
    private val TAU = (2.0 * PI).toFloat()

    /** 晃动能量 0..1.2：全局注入量（传感器事件，与水量无关）。 */
    var slosh = 0f
        private set

    /** 水体旋转角（弧度，0=水贴底，π=屏幕朝下水挂罐顶）：弹簧显示值，带惯性延迟。 */
    var tilt = 0f
        private set
    private var tiltTarget = 0f
    private var tiltVel = 0f
    private var flatMode = false

    /** 角度差卷绕到 (-π, π]：弹簧永远走最短路，不绕 2π 转圈。 */
    private fun wrapAngle(a: Float): Float {
        var r = a
        while (r > TAU / 2f) r -= TAU
        while (r <= -TAU / 2f) r += TAU
        return r
    }

    private var sm: SensorManager? = null
    private var display: Display? = null   // 读显示旋转用（横竖屏换水线方向，见 screenGravity）
    private var sensorOn = false
    private var tickQueued = false
    private val gauges = ArrayList<WeakReference<Drawable>>()
    private val handler = Handler(Looper.getMainLooper())

    /** 罐注册（WaveFillDrawable 构造时自调）：弱引用，重启心跳。 */
    fun register(d: Drawable) {
        if (gauges.none { it.get() === d }) {
            gauges.add(WeakReference(d))
            poke()
        }
    }

    /** 传感器生命周期：聊天页回前台注册加速度计，切后台注销。 */
    fun register(context: Context) {
        if (sensorOn) return
        val mgr = context.applicationContext
            .getSystemService(Context.SENSOR_SERVICE) as? SensorManager ?: return
        val s = mgr.getDefaultSensor(Sensor.TYPE_ACCELEROMETER) ?: return
        mgr.registerListener(this, s, SensorManager.SENSOR_DELAY_GAME)
        sm = mgr
        // 显示对象缓存住、rotation 每次事件现读：用户转横竖屏不用重注册，下一拍水线方向就跟着换
        display = context.applicationContext
            .getSystemService(WindowManager::class.java)?.defaultDisplay
        sensorOn = true
        poke()
    }

    fun unregister(context: Context) {
        if (!sensorOn) return
        sm?.unregisterListener(this)
        sm = null
        sensorOn = false
    }

    override fun onSensorChanged(e: SensorEvent) {
        val x = e.values[0]
        val y = e.values[1]
        val z = e.values[2]
        // 晃动：偏离重力模长的扰动注入能量（模长与坐标系无关，不补偿）
        val dev = abs(sqrt(x * x + y * y + z * z) - G)
        if (dev > DEAD_ZONE) slosh = (slosh + dev * GAIN).coerceAtMost(1.2f)
        // 水体旋转角：重力在【屏幕】平面内的投影方向（0=水贴底）；
        // 平板横屏（2026-11-11 用户报）：显示旋转了几度，重力角就跟着补偿几度，
        // 否则水面永远停在竖屏的横线上。近平放投影无定义：屏幕朝上回正、朝下水挂罐顶。
        // 平放判定带滞回（<2 进 / >3 出）防边界抖动；角度解卷绕防绕圈。
        val rot = display?.rotation ?: Surface.ROTATION_0
        val (sx, sy) = screenGravity(x, y, rot)
        val mag = sqrt(sx * sx + sy * sy)
        if (!flatMode && mag < 2.0f) flatMode = true
        else if (flatMode && mag > 3.0f) flatMode = false
        val raw = if (flatMode) {
            if (z < 0f) PI.toFloat() else 0f
        } else {
            atan2(sx, sy)
        }
        // 迟钝化（2026-11-11 用户定）：目标值低速追踪 + 小角死区，手机一抖不甩圈
        val diff = wrapAngle(raw - tiltTarget)
        if (abs(diff) > 0.06f) tiltTarget += diff * 0.15f
        poke()
    }

    override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) {}

    private fun tickDecay() {
        slosh *= DAMP
        if (slosh < STOP_AT) slosh = 0f
        // 倾角弹簧追踪目标：刚度调低，水面翻转从容（约 1 秒到位）
        tiltVel += (tiltTarget - tilt) * 0.06f
        tiltVel *= 0.88f
        tilt += tiltVel
    }

    /** 全局心跳：能量衰减 + 各罐各自的相位/余晃 + 重绘；清单全空自停，注册/传感器事件即唤醒。 */
    private val tick = object : Runnable {
        override fun run() {
            tickQueued = false
            gauges.removeAll { it.get() == null }
            if (gauges.isEmpty()) return
            tickDecay()
            val paused = WaveFillDrawable.scrollPaused   // 滚动冻结：状态照算、只跳过重绘
            for (g in gauges.toList()) {
                val d = g.get() ?: continue
                (d as? WaveFillDrawable)?.advance()
                if (!paused) d.invalidateSelf()
            }
            tickQueued = true
            handler.postDelayed(this, TICK_MS)
        }
    }

    /** 唤醒入口：幂等（已在队列就不重复排）。 */
    fun poke() {
        if (tickQueued || gauges.isEmpty()) return
        tickQueued = true
        handler.post(tick)
    }
}
