package com.lbzz.servicemanager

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

    data class Mark(val x: Float, val y: Float, val conf: Float, val speed: Float, val probe: Boolean)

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
    private var markFrameId = -1L
    private var markCaptureNs = 0L
    private var markReceiveNs = 0L
    private var previewFrameId = 0L
    private var previewCaptureNs = 0L
    private var drawnFrameId = -1L
    private var drawnNs = 0L
    private var lastRecordedFrameId = -1L
    private val timingLock = Object()
    private val captureToDrawSamples = ArrayDeque<Long>()
    private val receiveToDrawSamples = ArrayDeque<Long>()
    private val previewAgeAtDrawSamples = ArrayDeque<Long>()
    private val markPreviewFrameDeltaSamples = ArrayDeque<Long>()

    /** 上一次实际画在视图里的位置（视图坐标），用于对外自检。 */
    fun drawnPosition(): Pair<Float, Float> = drawnX to drawnY

    private fun percentileMs(samples: ArrayDeque<Long>, fraction: Double): Long {
        if (samples.isEmpty()) return -1L
        val sorted = samples.toList().sorted()
        val index = ((sorted.size - 1) * fraction).toInt().coerceIn(0, sorted.lastIndex)
        return sorted[index] / 1_000_000
    }

    private fun percentileAbs(samples: ArrayDeque<Long>, fraction: Double): Long {
        if (samples.isEmpty()) return -1L
        val sorted = samples.map { kotlin.math.abs(it) }.sorted()
        val index = ((sorted.size - 1) * fraction).toInt().coerceIn(0, sorted.lastIndex)
        return sorted[index]
    }

    fun timingSnapshot(): String = synchronized(timingLock) {
        "frame=$drawnFrameId captureToDrawP50=${percentileMs(captureToDrawSamples, 0.50)}ms " +
            "P95=${percentileMs(captureToDrawSamples, 0.95)}ms " +
            "receiveToDrawP50=${percentileMs(receiveToDrawSamples, 0.50)}ms " +
            "previewAgeP50=${percentileMs(previewAgeAtDrawSamples, 0.50)}ms " +
            "markPreviewGapP50=${percentileAbs(markPreviewFrameDeltaSamples, 0.50)}f n=${captureToDrawSamples.size}"
    }

    fun timingSnapshotJson(): String = synchronized(timingLock) {
        """{"frameId":$drawnFrameId,"captureToDrawP50Ms":${percentileMs(captureToDrawSamples, 0.50)},""" +
            """"captureToDrawP95Ms":${percentileMs(captureToDrawSamples, 0.95)},""" +
            """"receiveToDrawP50Ms":${percentileMs(receiveToDrawSamples, 0.50)},""" +
            """"receiveToDrawP95Ms":${percentileMs(receiveToDrawSamples, 0.95)},""" +
            """"previewAgeAtDrawP50Ms":${percentileMs(previewAgeAtDrawSamples, 0.50)},""" +
            """"previewAgeAtDrawP95Ms":${percentileMs(previewAgeAtDrawSamples, 0.95)},""" +
            """"markPreviewGapP50Frames":${percentileAbs(markPreviewFrameDeltaSamples, 0.50)},""" +
            """"markPreviewGapP95Frames":${percentileAbs(markPreviewFrameDeltaSamples, 0.95)},""" +
            """"previewFrameId":$previewFrameId,"previewAgeMs":${if (previewCaptureNs > 0L) ((android.os.SystemClock.elapsedRealtimeNanos() - previewCaptureNs) / 1_000_000).coerceAtLeast(0L) else -1L},""" +
            """"samples":${captureToDrawSamples.size}}"""
    }

    fun setFrameSize(w: Int, h: Int) {
        frameWidth = if (w > 0) w else frameWidth
        frameHeight = if (h > 0) h else frameHeight
    }

    fun setPreviewFrame(frameId: Long, captureNs: Long) {
        previewFrameId = frameId
        previewCaptureNs = captureNs
    }

    fun setMark(
        x: Float, y: Float, conf: Float, speed: Float,
        frameId: Long = -1L, captureNs: Long = 0L, receiveNs: Long = 0L, probe: Boolean = false
    ) {
        val m = Mark(x, y, conf, speed, probe)
        mark = m
        markFrameId = frameId
        markCaptureNs = captureNs
        markReceiveNs = receiveNs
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
        val label = if (m.probe) "LATENCY TEST POINT" else String.format("tip  conf %.2f  v %.0f px/s", m.conf, m.speed)
        canvas.drawText(label, offX + 12f, offY + 46f, textPaint)
        val nowNs = android.os.SystemClock.elapsedRealtimeNanos()
        synchronized(timingLock) {
            drawnFrameId = markFrameId
            drawnNs = nowNs
            // 仅为每个相机帧记一次，避免 View 重绘把样本重复计数。
            if (markFrameId > 0L && markFrameId != lastRecordedFrameId) {
                lastRecordedFrameId = markFrameId
                if (markCaptureNs > 0L && nowNs >= markCaptureNs) {
                    captureToDrawSamples.addLast(nowNs - markCaptureNs)
                    while (captureToDrawSamples.size > 300) captureToDrawSamples.removeFirst()
                }
                if (markReceiveNs > 0L && nowNs >= markReceiveNs) {
                    receiveToDrawSamples.addLast(nowNs - markReceiveNs)
                    while (receiveToDrawSamples.size > 300) receiveToDrawSamples.removeFirst()
                }
                if (previewCaptureNs > 0L && nowNs >= previewCaptureNs) {
                    previewAgeAtDrawSamples.addLast(nowNs - previewCaptureNs)
                    while (previewAgeAtDrawSamples.size > 300) previewAgeAtDrawSamples.removeFirst()
                }
                if (markFrameId > 0L && previewFrameId > 0L) {
                    markPreviewFrameDeltaSamples.addLast(markFrameId - previewFrameId)
                    while (markPreviewFrameDeltaSamples.size > 300) markPreviewFrameDeltaSamples.removeFirst()
                }
            }
        }
    }

    data class PointF2(val x: Float, val y: Float)
}
