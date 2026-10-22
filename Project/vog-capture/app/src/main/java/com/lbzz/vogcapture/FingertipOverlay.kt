package com.lbzz.vogcapture

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.view.View
import kotlin.math.max
import kotlin.math.min

/**
 * 指尖标记层：画在显示帧上方。
 *
 * 坐标来自电脑端的检测结果，坐标系是分析帧（640x480）像素。
 * 显示层用 FIT_CENTER 摆放，这里按同样的规则把分析帧坐标映射到屏幕坐标，
 * 所以圈一定落在手指上，不会因为裁切/留边偏移。
 */
class FingertipOverlay(context: Context, attrs: android.util.AttributeSet? = null) : View(context, attrs) {

    data class Mark(val x: Float, val y: Float, val conf: Float, val speed: Float)

    private val trail = ArrayDeque<PointF2>()
    private val ringPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = 6f
        color = Color.parseColor("#F06A75")
    }
    private val crossPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = 4f
        color = Color.parseColor("#F06A75")
    }
    private val trailPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = 3f
        color = Color.parseColor("#70DEA7")
    }
    private val textPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#83C9F4")
        textSize = 34f
    }
    private val path = Path()

    private var mark: Mark? = null
    private var frameWidth = 640
    private var frameHeight = 480
    private var drawnX = 0f
    private var drawnY = 0f

    /** 上一次实际画在视图里的位置（视图坐标），用于对外自检。 */
    fun drawnPosition(): Pair<Float, Float> = drawnX to drawnY

    fun setFrameSize(w: Int, h: Int) {
        frameWidth = if (w > 0) w else frameWidth
        frameHeight = if (h > 0) h else frameHeight
    }

    fun setMark(x: Float, y: Float, conf: Float, speed: Float) {
        val m = Mark(x, y, conf, speed)
        mark = m
        trail.addLast(PointF2(x, y))
        while (trail.size > 60) trail.removeFirst()
        invalidate()
    }

    fun clearMark() {
        mark = null
        trail.clear()
        invalidate()
    }

    override fun onDraw(canvas: Canvas) {
        val m = mark ?: return
        if (frameWidth <= 0 || frameHeight <= 0 || width <= 0 || height <= 0) return
        val scale = min(width.toFloat() / frameWidth, height.toFloat() / frameHeight)
        val offX = (width - frameWidth * scale) / 2f
        val offY = (height - frameHeight * scale) / 2f

        if (trail.size > 1) {
            path.reset()
            var first = true
            for (p in trail) {
                val sx = offX + p.x * scale
                val sy = offY + p.y * scale
                if (first) {
                    path.moveTo(sx, sy)
                    first = false
                } else {
                    path.lineTo(sx, sy)
                }
            }
            canvas.drawPath(path, trailPaint)
        }

        val cx = offX + m.x * scale
        val cy = offY + m.y * scale
        drawnX = cx
        drawnY = cy
        val r = max(18f, 26f * scale / 2f)
        canvas.drawCircle(cx, cy, r, ringPaint)
        canvas.drawLine(cx - r - 18f, cy, cx - r + 8f, cy, crossPaint)
        canvas.drawLine(cx + r - 8f, cy, cx + r + 18f, cy, crossPaint)
        canvas.drawLine(cx, cy - r - 18f, cx, cy - r + 8f, crossPaint)
        canvas.drawLine(cx, cy + r - 8f, cx, cy + r + 18f, crossPaint)
        canvas.drawText(
            String.format("tip  conf %.2f  v %.0f px/s", m.conf, m.speed),
            offX + 12f, offY + 46f, textPaint
        )
    }

    data class PointF2(val x: Float, val y: Float)
}
