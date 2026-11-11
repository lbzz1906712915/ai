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
import kotlin.math.sin

private val GAUGE_SAFE = 0xFF34C77B.toInt()
private val GAUGE_WARN = 0xFFF5A623.toInt()
private val GAUGE_DANGER = 0xFFF0443C.toInt()

/** 用量→水色无级渐变：0-50% 绿→琥珀，50-100% 琥珀→红。 */
fun gaugeColor(pct: Int): Int {
    val p = pct.coerceIn(0, 100)
    return when {
        p <= 50 -> ColorUtils.blendARGB(GAUGE_SAFE, GAUGE_WARN, p / 50f)
        else -> ColorUtils.blendARGB(GAUGE_WARN, GAUGE_DANGER, (p - 50) / 50f)
    }
}

/** 会话气泡的"水位罐"背景（2026-11-11 用户定）：气泡当罐子，水位=上下文用量百分比。
 *  水面 = 双层正弦行进波（常驻微波 + 晃动加成），随相位横向流动，肉眼常在；
 *  罐体随重力倾斜（水面垂直于重力），晃动加大波幅。
 *  无背景填充：罐内除水体外透出页面底色。
 *  本类只负责画：相位/晃动/倾角全在 WaterMotion 单例，构造即自注册进心跳。
 *
 *  性能护栏（2026-11-08 掉帧教训的工程化）：
 *  - WaterMotion 单一全局心跳 20fps 限帧，N 个罐共用一个定时器；
 *  - 滚动时冻结重绘（scrollPaused，MainActivity 静止 120ms 后解除）；
 *  - 弱引用注册、清单全空自停。 */
class WaveFillDrawable(
    private val corner: Float,      // 圆角 px（对齐 chip_bg 的 14dp）
    private val level: Float,       // 0..1
    private val waterColor: Int,
    private val selected: Boolean,  // 选中态先铺 accent 浅底（文字深色才看得清）
    private val accent: Int,
    private val border: Int,
    private val borderWidth: Float,
) : Drawable() {

    init {
        WaterMotion.register(this)   // 弱引用：心跳驱动重绘，气泡丢弃后自动出册
    }

    private val borderPaint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val backWave = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = ColorUtils.setAlphaComponent(waterColor, 0x33)
    }
    private val frontWave = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = ColorUtils.setAlphaComponent(waterColor, 0x59)
    }
    private val crest = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = ColorUtils.setAlphaComponent(waterColor, 0x9A)
        style = Paint.Style.STROKE
        strokeWidth = 2f
    }
    private val clip = Path()
    private val rect = RectF()

    override fun draw(canvas: Canvas) {
        val b = bounds
        if (b.isEmpty) return
        rect.set(b.left.toFloat(), b.top.toFloat(), b.right.toFloat(), b.bottom.toFloat())
        // 罐底两态：选中=accent 浅底，未选中=描边
        if (selected) {
            borderPaint.style = Paint.Style.FILL
            borderPaint.color = accent
            canvas.drawRoundRect(rect, corner, corner, borderPaint)
        } else {
            borderPaint.style = Paint.Style.STROKE
            borderPaint.strokeWidth = borderWidth
            borderPaint.color = border
            canvas.drawRoundRect(rect, corner, corner, borderPaint)
        }
        val lv = level.coerceIn(0f, 1f)
        if (lv <= 0.01f) return
        val tiltDeg = Math.toDegrees(WaterMotion.tilt.toDouble()).toFloat()
        val surfaceY = rect.centerY() + b.height() * (0.5f - lv)
        clip.reset()
        clip.addRoundRect(rect, corner, corner, Path.Direction.CCW)
        val save = canvas.save()
        canvas.clipPath(clip)
        canvas.rotate(tiltDeg, rect.centerX(), rect.centerY())
        // 出血 = 罐高：旋转与波峰都不在罐边露白
        val ext = b.height().toFloat()
        // 双层行进波：常驻微波 5% 罐高 + 晃动加成 11%；后波浅做纵深、前波实
        val amp = b.height() * (0.05f + WaterMotion.slosh * 0.11f)
        drawWaveLayer(canvas,
            left = rect.left - ext, right = rect.right + ext,
            surfaceY = surfaceY, bottom = rect.bottom + ext,
            wavelength = b.width().toFloat().coerceAtLeast(90f),
            phase = WaterMotion.phase * 1.6f,
            amp = amp * 0.7f, paint = backWave)
        drawWaveLayer(canvas,
            left = rect.left - ext, right = rect.right + ext,
            surfaceY = surfaceY, bottom = rect.bottom + ext,
            wavelength = b.width().toFloat().coerceAtLeast(90f),
            phase = WaterMotion.phase * 2.2f + 1.3f,
            amp = amp, paint = frontWave)
        canvas.restoreToCount(save)
    }

    /** 一层波：正弦面 + 向下灌满；paint 决定颜色/透明度，另描水面亮线。 */
    private fun drawWaveLayer(canvas: Canvas, left: Float, right: Float, surfaceY: Float,
                              bottom: Float, wavelength: Float, phase: Float,
                              amp: Float, paint: Paint) {
        val wave = Path()
        val line = Path()
        val k = TAU / wavelength
        var first = true
        var x = left
        while (x <= right) {
            val y = surfaceY + amp * sin(k * (x - left) + phase)
            if (first) {
                wave.moveTo(x, y)
                line.moveTo(x, y)
                first = false
            } else {
                wave.lineTo(x, y)
                line.lineTo(x, y)
            }
            x += 12f
        }
        wave.lineTo(right, bottom)
        wave.lineTo(left, bottom)
        wave.close()
        canvas.drawPath(wave, paint)
        canvas.drawPath(line, crest)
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
