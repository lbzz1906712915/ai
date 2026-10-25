package com.lbzz.servicemanager

import android.graphics.Canvas
import android.graphics.ColorFilter
import android.graphics.Paint
import android.graphics.PixelFormat
import android.graphics.RectF
import android.graphics.drawable.Drawable

/** 按钮内联加载转轮：一段 280° 圆弧持续自旋，start/stop 控制生死；颜色跟按钮文字色。 */
class SpinnerDrawable(color: Int) : Drawable() {
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        this.color = color
    }
    private var running = false
    private var angle = 0f

    fun start() {
        running = true
        invalidateSelf()
    }

    fun stop() {
        running = false
    }

    override fun draw(canvas: Canvas) {
        val b = bounds
        if (b.isEmpty) return
        val stroke = b.width() / 7f
        paint.strokeWidth = stroke
        val half = stroke / 2f + 0.5f
        val rect = RectF(b.left + half, b.top + half, b.right - half, b.bottom - half)
        canvas.drawArc(rect, angle, 280f, false, paint)
        if (running) {
            angle = (angle + 9f) % 360f
            invalidateSelf()
        }
    }

    override fun setAlpha(alpha: Int) {
        paint.alpha = alpha
    }

    override fun setColorFilter(colorFilter: ColorFilter?) {
        paint.colorFilter = colorFilter
    }

    @Deprecated("Deprecated in Java")
    override fun getOpacity(): Int = PixelFormat.TRANSLUCENT
}
