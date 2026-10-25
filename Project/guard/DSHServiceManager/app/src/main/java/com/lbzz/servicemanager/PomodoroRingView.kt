package com.lbzz.servicemanager

import android.content.Context
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.RectF
import android.util.AttributeSet
import android.view.View
import kotlin.math.min

/**
 * 番茄钟计时环：底环 track + 值环（按阶段染色）+ 圆头大数字 + 阶段副标。
 * 与 RingView 的区别：值环颜色随阶段（work=红、short=绿、long=紫）变，中心字号比 RingView 更大更醒目。
 */
class PomodoroRingView @JvmOverloads constructor(context: Context, attrs: AttributeSet? = null) : View(context, attrs) {
    /** 0..1，已完成占比。 */
    var progress: Float = 0f
        set(v) { field = v.coerceIn(0f, 1f); invalidate() }
    /** 中心大数字（MM:SS）。 */
    var centerText: String = "25:00"
        set(v) { field = v; invalidate() }
    /** 中心下方副标，如「工作中」「休息中」。 */
    var centerSub: String = "工作中"
        set(v) { field = v; invalidate() }
    /** 值环颜色：工作=红、短休=绿、长休=紫。 */
    var valueColor: Int = 0xFFF06A75.toInt()
        set(v) { field = v; value.color = v; invalidate() }

    private val track = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; color = 0xFF242424.toInt() }
    private val value = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; color = valueColor; strokeCap = Paint.Cap.ROUND }
    private val num = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = 0xFFEAF0F6.toInt(); textAlign = Paint.Align.CENTER; typeface = android.graphics.Typeface.MONOSPACE }
    private val sub = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = 0xFF91A2AF.toInt(); textAlign = Paint.Align.CENTER; typeface = android.graphics.Typeface.MONOSPACE }

    override fun onDraw(canvas: Canvas) {
        val w = width.toFloat(); val h = height.toFloat()
        val side = min(w, h)
        val stroke = side * 0.075f
        track.strokeWidth = stroke; value.strokeWidth = stroke
        val half = stroke / 2f + dp(2)
        val rect = RectF((w - side) / 2 + half, (h - side) / 2 + half, (w + side) / 2 - half, (h + side) / 2 - half)
        canvas.drawArc(rect, -90f, 360f, false, track)
        if (progress > 0f) canvas.drawArc(rect, -90f, 360f * progress, false, value)
        // 中心数字大小随长度自适应：5 位 00:00 占 5 格，4 位 0:00 占 4 格
        num.textSize = if (centerText.length >= 5) side * 0.22f else side * 0.28f
        sub.textSize = side * 0.07f
        val cx = w / 2f
        val cy = h / 2f
        // 数字上下两行：数字略偏上，副标紧贴下方；视觉上居中而非几何居中
        canvas.drawText(centerText, cx, cy - sub.textSize * 0.2f, num)
        canvas.drawText(centerSub, cx, cy + num.textSize * 0.7f, sub)
    }

    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()
}
