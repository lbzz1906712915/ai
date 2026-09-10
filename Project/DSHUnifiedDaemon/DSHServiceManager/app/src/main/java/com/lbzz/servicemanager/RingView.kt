package com.lbzz.servicemanager

import android.content.Context
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.RectF
import android.util.AttributeSet
import android.view.View

/** 隧道配额环形进度：底环描 track 色，值环描紫色，末端圆头；数字画在正中（大号）与下方（小标签）。 */
class RingView @JvmOverloads constructor(context: Context, attrs: AttributeSet? = null) : View(context, attrs) {
    var progress: Float = 0f   // 0..1
        set(v) { field = v.coerceIn(0f, 1f); invalidate() }
    var centerText: String = "--"
    var centerUnit: String = "GB 已用"
    var centerSecondary: String = "总量 -- GB"
    private val track = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; color = 0xFF223140.toInt() }
    private val value = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; color = 0xFFC5A0F5.toInt(); strokeCap = Paint.Cap.ROUND }
    private val num = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = 0xFFEAF0F6.toInt(); textAlign = Paint.Align.CENTER; typeface = android.graphics.Typeface.MONOSPACE }
    private val unit = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = 0xFF748A9A.toInt(); textAlign = Paint.Align.CENTER }
    private val secondary = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = 0xFFEAF0F6.toInt(); textAlign = Paint.Align.CENTER; typeface = android.graphics.Typeface.MONOSPACE }

    override fun onDraw(canvas: Canvas) {
        val w = width.toFloat(); val h = height.toFloat()
        val stroke = w * 0.085f
        track.strokeWidth = stroke; value.strokeWidth = stroke
        val half = stroke / 2f + dp(2)
        val rect = RectF(half, half, w - half, h - half)
        canvas.drawArc(rect, -90f, 360f, false, track)
        if (progress > 0f) canvas.drawArc(rect, -90f, 360f * progress, false, value)
        num.textSize = if (centerText.length >= 5) w * 0.16f else w * 0.20f
        unit.textSize = w * 0.075f
        secondary.textSize = w * 0.07f
        val cy = h / 2f
        canvas.drawText(centerText, w / 2f, cy - unit.textSize * 0.75f, num)
        canvas.drawText(centerUnit, w / 2f, cy + num.textSize * 0.25f, unit)
        canvas.drawText(centerSecondary, w / 2f, cy + num.textSize * 0.95f, secondary)
    }
    private fun dp(v: Int) = v * resources.displayMetrics.density
}
