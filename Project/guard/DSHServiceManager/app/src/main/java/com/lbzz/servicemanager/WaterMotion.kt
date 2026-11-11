package com.lbzz.servicemanager

import android.content.Context
import android.graphics.drawable.Drawable
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.os.Handler
import android.os.Looper
import java.lang.ref.WeakReference
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.sqrt

/** 水位罐运动引擎（单例，2026-11-11 用户定"手机方向驱动水面"）：
 *  - 加速度计（含重力）给出倾斜角与晃动能量；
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
    private const val MAX_TILT = 0.3f     // 倾角封顶（弧度）
    private val TAU = (2.0 * PI).toFloat()

    /** 行进波相位（波浪横向流动）。 */
    var phase = 0f
        private set

    /** 晃动能量 0..1.2：波幅加成来源。 */
    var slosh = 0f
        private set

    /** 水面倾角（弧度，±MAX_TILT）：水面垂直于重力。 */
    var tilt = 0f
        private set

    private var sm: SensorManager? = null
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
        // 晃动：偏离重力模长的扰动注入能量
        val dev = abs(sqrt(x * x + y * y + z * z) - G)
        if (dev > DEAD_ZONE) slosh = (slosh + dev * GAIN).coerceAtMost(1.2f)
        // 倾斜：重力在屏幕平面内的方向；近乎平放（平面分量弱）时回正
        val flat = sqrt(x * x + y * y)
        val target = if (flat < 1.5f) 0f else atan2(y, x).coerceIn(-MAX_TILT, MAX_TILT)
        tilt += (target - tilt) * 0.15f
        poke()
    }

    override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) {}

    private fun tickDecay() {
        slosh *= DAMP
        if (slosh < STOP_AT) slosh = 0f
        phase = (phase + 0.35f) % TAU
    }

    /** 全局心跳：相位推进 + 能量衰减 + 重绘；清单全空自停，注册/传感器事件即唤醒。 */
    private val tick = object : Runnable {
        override fun run() {
            tickQueued = false
            gauges.removeAll { it.get() == null }
            if (gauges.isEmpty()) return
            tickDecay()
            if (!WaveFillDrawable.scrollPaused) {   // 滚动冻结：状态照算、跳过重绘
                for (g in gauges.toList()) g.get()?.invalidateSelf()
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
