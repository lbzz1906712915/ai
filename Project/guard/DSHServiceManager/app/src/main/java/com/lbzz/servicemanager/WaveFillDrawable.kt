package com.lbzz.servicemanager

import android.graphics.Canvas
import android.graphics.ColorFilter
import android.graphics.Paint
import android.graphics.Path
import android.graphics.PixelFormat
import android.graphics.RectF
import android.graphics.drawable.Drawable
import androidx.core.graphics.ColorUtils
import kotlin.math.PI
import kotlin.math.hypot
import kotlin.math.sin
import kotlin.math.sqrt
import kotlin.math.tanh

private val GAUGE_SAFE = 0xFF34C77B.toInt()
private val GAUGE_WARN = 0xFFF5A623.toInt()
private val GAUGE_DANGER = 0xFFF0443C.toInt()

/** 水位显示换算（2026-11-11 用户定）：引擎自动压缩点提到 55% 用量
 *  （opencode.json compaction.buffer=45%＝留 45% 空量），水位罐把 0-55% 的实际用量
 *  线性拉满到 0-100% 显示——常用区间在水里看得出差别，过 55% 就是满格。
 *  只改显示与配色，菜单里的百分比仍是实际用量。 */
const val COMPACT_AT_PCT = 55
fun waterLevelPct(pct: Int): Int = (pct * 100 / COMPACT_AT_PCT).coerceIn(0, 100)

/** 用量→水色无级渐变：0-50% 绿→琥珀，50-100% 琥珀→红。 */
fun gaugeColor(pct: Int): Int {
    val p = pct.coerceIn(0, 100)
    return when {
        p <= 50 -> ColorUtils.blendARGB(GAUGE_SAFE, GAUGE_WARN, p / 50f)
        else -> ColorUtils.blendARGB(GAUGE_WARN, GAUGE_DANGER, (p - 50) / 50f)
    }
}

/** 会话气泡的"水位罐"背景（2026-11-11 用户定）：气泡当罐子，水位=上下文用量百分比。
 *  水面 = 正弦行进波（常驻微波 + 晃动加成），随相位横向流动，肉眼常在；
 *  水体随重力刚体旋转：面积守恒，水量精确对应用量百分比（2026-11-11 用户定）。
 *  无背景填充：罐内除水体外透出页面底色。
 *  本类只负责画：倾角（整机姿态）仍取 WaterMotion 单例；相位、波幅、余晃按各自水量派生。
 *
 *  性能护栏（2026-11-08 掉帧教训的工程化）：
 *  - WaterMotion 单一全局心跳 20fps 限帧，N 个罐共用一个定时器；
 *  - 滚动时冻结重绘（scrollPaused，MainActivity 静止 120ms 后解除）；
 *  - 弱引用注册、清单全空自停。 */
class WaveFillDrawable(
    private val corner: Float,      // 圆角 px（对齐 chip_bg 的 14dp）
    private val level: Float,       // 0..1
    private val waterColor: Int,
    private val selected: Boolean,  // 选中态：accent 描边加粗（不铺实底，别遮水面）
    private val accent: Int,
    private val border: Int,
    private val borderWidth: Float,
) : Drawable() {

    init {
        WaterMotion.register(this)   // 弱引用：心跳驱动重绘，气泡丢弃后自动出册
    }

    /* 每个罐按自己的水量派生晃动参数（2026-11-11 用户定"水量不同，运动轨迹也要不同"）：
     *  - 固有周期随水深变：矩形罐 ω²=g·k·tanh(kh)，浅水 ω≈k√gh；这里按 √(tanh(3h)/tanh(3)) 归一，
     *    水深 1.0 时就是原来的 0.35/tick，浅水明显慢下来；
     *  - 波幅：浅水相对波高更大（水少、同样能量抬得更高），最多放大 50%；
     *  - 衰减：浅水贴壁摩擦大、余晃收得快；深水惯性大、晃得久；
     *  - 相位起点按水量错开（同水量同姿态必然同步，这是物理上对的，不硬编随机数）。
     *  只在原有 20fps 全局心跳里多算几次浮点，定时器与重绘次数都不增加。 */
    private val depth = level.coerceIn(0.06f, 1f)
    private val waveSpeed = 0.35f * sqrt(tanh(3f * depth) / tanh(3f))
    private val ampK = 1f + 0.5f * (1f - depth)
    private val damp = 0.86f + 0.04f * depth
    private var phase = (level * 7.31f) % TAU
    private var sloshShow = 0f

    /** 心跳推进：自己的相位 + 自己的波幅上升/余晃衰减（滚动冻结期间照算）。 */
    fun advance() {
        phase = (phase + waveSpeed) % TAU
        val target = WaterMotion.slosh
        if (target > sloshShow) sloshShow += (target - sloshShow) * 0.12f
        else {
            sloshShow *= damp
            if (sloshShow < 0.02f) sloshShow = 0f
        }
    }

    private val borderPaint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val wavePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = ColorUtils.setAlphaComponent(waterColor, 0x59)   // 35% 半透明：不挡罐内文字
    }
    private val clip = Path()
    private val rect = RectF()
    private val edge = RectF()

    override fun draw(canvas: Canvas) {
        val b = bounds
        if (b.isEmpty) return
        rect.set(b.left.toFloat(), b.top.toFloat(), b.right.toFloat(), b.bottom.toFloat())
        // 罐底两态都只描边（2026-11-11 用户定）：选中=accent 描边加粗，
        // 不再铺 accent 实底——实底会把水面遮得看不出水位。
        // 描边必须往内缩半个线宽：描边以路径为中心，半根线落在 View 边界外会被裁掉，
        // 四条直边只剩内侧半宽、圆角内外都在边界内显得更粗，于是"角比直线粗、过渡不匀"。
        val sw = if (selected) borderWidth * 1.6f else borderWidth
        val inset = sw / 2f
        edge.set(b.left + inset, b.top + inset, b.right - inset, b.bottom - inset)
        val rc = (corner - inset).coerceAtLeast(0f)
        borderPaint.style = Paint.Style.STROKE
        borderPaint.strokeWidth = sw
        borderPaint.color = if (selected) accent else border
        canvas.drawRoundRect(edge, rc, rc, borderPaint)
        val lv = level.coerceIn(0f, 1f)
        if (lv <= 0.01f) return
        val tiltDeg = Math.toDegrees(WaterMotion.tilt.toDouble()).toFloat()
        // 纯水位：水量精确对应用量百分比，无加大无补偿
        val surfaceY = rect.centerY() + b.height() * (0.5f - lv)
        clip.reset()
        clip.addRoundRect(rect, corner, corner, Path.Direction.CCW)
        val save = canvas.save()
        canvas.clipPath(clip)
        // 水体刚体旋转（面积守恒）；出血=罐对角线：旋转后仍覆盖全罐
        val ext = hypot(b.width().toFloat(), b.height().toFloat())
        // 单层行进波：常驻微波 5% 罐高 + 晃动加成 11%，再乘本罐水量派生的波幅系数
        // （sloshShow 弹簧平滑，剧烈晃动波幅不突变）
        val amp = b.height() * (0.05f + sloshShow * 0.11f) * ampK
        canvas.rotate(tiltDeg, rect.centerX(), rect.centerY())
        drawWaveLayer(canvas,
            left = rect.left - ext, right = rect.right + ext,
            surfaceY = surfaceY, bottom = rect.bottom + ext,
            wavelength = b.width().toFloat().coerceAtLeast(90f),
            phase = phase,
            amp = amp, paint = wavePaint)
        canvas.restoreToCount(save)
    }

    /** 一层波：正弦面 + 向下灌满。 */
    private fun drawWaveLayer(canvas: Canvas, left: Float, right: Float, surfaceY: Float,
                              bottom: Float, wavelength: Float, phase: Float,
                              amp: Float, paint: Paint) {
        val wave = Path()
        val k = TAU / wavelength
        var first = true
        var x = left
        while (x <= right) {
            val y = surfaceY + amp * sin(k * (x - left) + phase)
            if (first) {
                wave.moveTo(x, y)
                first = false
            } else {
                wave.lineTo(x, y)
            }
            x += 12f
        }
        wave.lineTo(right, bottom)
        wave.lineTo(left, bottom)
        wave.close()
        canvas.drawPath(wave, paint)
    }

    override fun setAlpha(alpha: Int) {}
    override fun setColorFilter(cf: ColorFilter?) {}
    @Deprecated("Deprecated in Java")
    override fun getOpacity(): Int = PixelFormat.TRANSLUCENT

    companion object {
        /** 滚动中冻结：滚动回调置 true，静止 120ms 后由 MainActivity 解除。 */
        @Volatile
        var scrollPaused = false
        private val TAU = (2.0 * PI).toFloat()
    }
}
