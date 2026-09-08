package com.lbzz.servicemanager

import android.content.Context
import android.graphics.Canvas
import android.graphics.LinearGradient
import android.graphics.Paint
import android.graphics.Path
import android.graphics.Shader
import android.graphics.Typeface
import android.util.AttributeSet
import android.view.View
import androidx.core.content.ContextCompat

/** 隧道近 30 天每日流量折线：纯 Canvas 手绘零依赖；数据为 (MM-DD, bytes) 升序，末点高亮 + 峰值标注。 */
class LineChartView @JvmOverloads constructor(context: Context, attrs: AttributeSet? = null) : View(context, attrs) {
    private data class Pt(val label: String, val gb: Float)
    private var pts: List<Pt> = emptyList()
    private val dp = resources.displayMetrics.density

    private val linePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = ContextCompat.getColor(context, R.color.accent); strokeWidth = 2f * dp
        style = Paint.Style.STROKE; strokeCap = Paint.Cap.ROUND; strokeJoin = Paint.Join.ROUND }
    private val fillPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private val gridPaint = Paint().apply { color = ContextCompat.getColor(context, R.color.track); strokeWidth = dp }
    private val dotPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = ContextCompat.getColor(context, R.color.white) }
    private val labelPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = ContextCompat.getColor(context, R.color.muted_dim); textSize = 9.5f * dp; typeface = Typeface.MONOSPACE }

    fun setData(data: List<Pair<String, Float>>) {
        pts = data.map { Pt(it.first, (it.second.toDouble() / 1073741824.0).toFloat()) }
        invalidate()
    }

    override fun onDraw(c: Canvas) {
        val w = width.toFloat(); val h = height.toFloat()
        val padL = 4f * dp; val padR = 4f * dp; val padT = 16f * dp; val padB = 17f * dp
        for (i in 0..2) {   // 三条横向弱网格
            val y = padT + (h - padT - padB) * i / 2f
            c.drawLine(padL, y, w - padR, y, gridPaint)
        }
        if (pts.isEmpty()) return
        val accent = ContextCompat.getColor(context, R.color.accent)
        val maxV = (pts.maxOf { it.gb } * 1.15f).coerceAtLeast(0.001f)
        val step = if (pts.size > 1) (w - padL - padR) / (pts.size - 1) else 0f
        fun x(i: Int) = padL + step * i
        fun y(v: Float) = padT + (h - padT - padB) * (1f - (v / maxV).coerceIn(0f, 1f))
        val path = Path().apply { pts.forEachIndexed { i, p -> if (i == 0) moveTo(x(i), y(p.gb)) else lineTo(x(i), y(p.gb)) } }
        fillPaint.shader = LinearGradient(0f, padT, 0f, h - padB,
            (accent and 0x00FFFFFF) or 0x59000000, accent and 0x00FFFFFF, Shader.TileMode.CLAMP)
        val fillPath = Path().apply { addPath(path); lineTo(x(pts.size - 1), h - padB); lineTo(x(0), h - padB); close() }
        c.drawPath(fillPath, fillPaint)
        c.drawPath(path, linePaint)
        val last = pts.last()
        c.drawCircle(x(pts.size - 1), y(last.gb), 2.5f * dp, dotPaint)
        c.drawText(pts.first().label, padL, h - 5f * dp, labelPaint)
        c.drawText(last.label, w - padR - labelPaint.measureText(last.label), h - 5f * dp, labelPaint)
        val peak = pts.maxByOrNull { it.gb } ?: return
        val peakText = if (peak.gb >= 1f) "%.2f GB".format(peak.gb) else "%.0f MB".format(peak.gb * 1024f)
        c.drawText("峰值 $peakText", padL, 10f * dp, labelPaint)
    }
}
