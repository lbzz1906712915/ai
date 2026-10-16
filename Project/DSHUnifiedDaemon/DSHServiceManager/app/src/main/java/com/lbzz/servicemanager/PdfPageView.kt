package com.lbzz.servicemanager

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.RectF
import android.os.Handler
import android.os.Looper
import android.util.AttributeSet
import android.util.LruCache
import android.view.GestureDetector
import android.view.MotionEvent
import android.view.ScaleGestureDetector
import android.widget.FrameLayout
import java.util.concurrent.Executors

/** 逐页 PDF 容器：每页按屏宽自适应，渲染带位图缓存，避免一次性把所有页加载进内存造成 OOM 闪退。 */
class PdfPageView @JvmOverloads constructor(
    context: Context, attrs: AttributeSet? = null
) : FrameLayout(context, attrs) {

    private val paint = Paint(Paint.FILTER_BITMAP_FLAG or Paint.ANTI_ALIAS_FLAG).apply { color = Color.WHITE }
    private val bgPaint = Paint().apply { color = Color.WHITE }
    private var userScale = 1f
    private var translateX = 0f
    private var translateY = 0f
    private var focusX = 0f
    private var focusY = 0f
    private val scaleDetector = ScaleGestureDetector(context, ScaleListener())
    private val gestureDetector = GestureDetector(context, GestureListener())
    private val pageSpacing = (4 * resources.displayMetrics.density)
    private val mainHandler = Handler(Looper.getMainLooper())
    private val ioExecutor = Executors.newSingleThreadExecutor { r ->
        Thread(r, "PdfPageView-IO").apply { priority = Thread.NORM_PRIORITY - 1 }
    }
    // 位图缓存：按 (页号, 缩放桶) 复用，避免来回重建
    private val bitmapCache = object : LruCache<Int, Bitmap>(8) {
        override fun sizeOf(key: Int, value: Bitmap): Int = 1
        override fun entryRemoved(evicted: Boolean, key: Int, oldValue: Bitmap, newValue: Bitmap?) {
            if (oldValue !== newValue && !oldValue.isRecycled) oldValue.recycle()
        }
    }
    // 当前已加载的页号集合；按页号升序保存位图
    private val loadedPages = LinkedHashMap<Int, Bitmap>()
    // 文档元信息
    private var pageCount: Int = 0
    private var pageWidth: Int = 0
    private var pageHeight: Int = 0
    private var source: PageSource? = null
    // 节流：滚动到哪里要预渲染前几页和后几页
    private var lastRenderTriggerY = 0f
    // 默认先渲染首页，并按"视口可见 + 上下预热"两屏
    private val preloadRadius = 2
    // 渲染任务合并：避免在拖动过程中反复 openPage
    private val pendingRenders = HashSet<Int>()

    init {
        setWillNotDraw(false)
        isClickable = true; isFocusable = true
    }

    /** 上层传一个能异步按页号取位图的数据源。 */
    fun interface PageSource {
        /** 在工作线程回调；返回 null 表示该页渲染失败（占位）。 */
        fun load(index: Int, targetWidth: Int, callback: (Bitmap?) -> Unit)
    }

    fun setSource(source: PageSource, pageCount: Int, pageWidth: Int, pageHeight: Int) {
        this.source = source
        this.pageCount = pageCount
        this.pageWidth = pageWidth
        this.pageHeight = pageHeight
        ensureLoadedAround(currentCenterPage())
    }

    /** 切到新文档前调用：清空缓存与状态。 */
    fun reset() {
        cancelPending()
        bitmapCache.evictAll()
        loadedPages.clear()
        source = null
        pageCount = 0; pageWidth = 0; pageHeight = 0
        userScale = 1f; translateX = 0f; translateY = 0f
        lastRenderTriggerY = 0f
        invalidate()
    }

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        super.onSizeChanged(w, h, oldw, oldh)
        clampOffset()
        ensureLoadedAround(currentCenterPage())
        invalidate()
    }

    /** 缩放时把每页重新居中，避免缩放围绕焦点后停在偏右。 */
    private fun recenter() {
        val viewportWidth = width.toFloat()
        val perPageBase = viewportWidth / pageWidth
        val scale = perPageBase * userScale
        val scaledW = pageWidth * scale
        if (scaledW <= viewportWidth) translateX = 0f
        val contentH = totalContentHeight()
        val viewH = height.toFloat()
        if (contentH <= viewH) translateY = 0f
    }

    override fun onDetachedFromWindow() {
        super.onDetachedFromWindow()
        cancelPending()
        ioExecutor.shutdownNow()
    }

    private fun cancelPending() {
        pendingRenders.clear()
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        scaleDetector.onTouchEvent(event)
        if (!scaleDetector.isInProgress) gestureDetector.onTouchEvent(event)
        when (event.actionMasked) {
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL, MotionEvent.ACTION_POINTER_UP -> {
                clampOffset()
                ensureLoadedAround(currentCenterPage())
            }
        }
        return true
    }

    override fun dispatchTouchEvent(ev: MotionEvent): Boolean {
        parent?.requestDisallowInterceptTouchEvent(true)
        return super.dispatchTouchEvent(ev)
    }

    override fun computeScroll() {
        super.computeScroll()
        invalidate()
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        if (pageCount <= 0 || pageWidth <= 0 || pageHeight <= 0) return
        val viewportWidth = width.toFloat()
        val perPageBase = viewportWidth / pageWidth
        val scale = perPageBase * userScale
        val spacing = pageSpacing
        // 整组实际绘制宽度：比屏宽就贴左，否则水平居中
        val groupW = pageWidth * scale
        val groupLeft = if (groupW < viewportWidth) (viewportWidth - groupW) / 2f else 0f
        canvas.save()
        canvas.translate(translateX + groupLeft, translateY)
        var y = 0f
        for (index in 0 until pageCount) {
            val h = pageHeight * scale
            val drawW = pageWidth * scale
            val bmp = loadedPages[index]
            canvas.drawRect(RectF(0f, y, drawW, y + h), bgPaint)
            if (bmp != null && !bmp.isRecycled) {
                canvas.drawBitmap(bmp, null, RectF(0f, y, drawW, y + h), paint)
            } else {
                paint.color = Color.argb(180, 110, 110, 110)
                paint.textSize = 12f * resources.displayMetrics.density
                canvas.drawText("第 ${index + 1} 页 加载中…", 12f, y + 20f * resources.displayMetrics.density, paint)
                paint.color = Color.WHITE
            }
            y += h + spacing
        }
        canvas.restore()
    }

    private fun totalContentHeight(): Float {
        if (pageHeight <= 0 || pageCount <= 0) return 0f
        val viewportWidth = width.toFloat().coerceAtLeast(1f)
        val perPageBase = viewportWidth / pageWidth
        val scale = perPageBase * userScale
        return (pageHeight * pageCount + pageSpacing * (pageCount - 1)) * scale
    }

    /** 重新算最小缩放：保证所有页面拼起来宽度不超过屏宽、整组高度不超过屏高（按"全局最佳观察"）。 */
    private fun fitScale(): Float {
        if (pageCount <= 0 || pageWidth <= 0 || pageHeight <= 0 || width <= 0 || height <= 0) return 1f
        val viewportWidth = width.toFloat()
        val scaleW = viewportWidth / pageWidth
        val totalH = pageHeight * pageCount + pageSpacing * (pageCount - 1).coerceAtLeast(0)
        val scaleH = height.toFloat() / totalH
        return minOf(scaleW, scaleH)
    }

    private fun clampOffset() {
        if (pageCount <= 0 || pageWidth <= 0) return
        val viewportWidth = width.toFloat()
        val perPageBase = viewportWidth / pageWidth
        val scale = perPageBase * userScale
        val contentH = totalContentHeight()
        val viewH = height.toFloat()
        val maxY = if (contentH > viewH) 0f else (viewH - contentH) / 2f
        val minY = viewH - contentH - maxY
        translateY = translateY.coerceIn(minY, maxY)
        // 绘制时已经做了水平居中，translateX 只在内容比屏宽时控制左右滑动
        val scaledW = pageWidth * scale
        translateX = if (scaledW > viewportWidth) {
            translateX.coerceIn(viewportWidth - scaledW, 0f)
        } else 0f
    }

    private fun currentCenterPage(): Int {
        if (pageCount <= 0 || pageHeight <= 0) return 0
        val viewportWidth = width.toFloat().coerceAtLeast(1f)
        val perPageBase = viewportWidth / pageWidth
        val scale = perPageBase * userScale
        val pagePx = pageHeight * scale + pageSpacing
        // 视口中心的 y（在内容坐标系里）：translateY 是顶部偏移，所以中心 = -translateY + viewH/2
        val viewH = height.toFloat()
        val centerY = (-translateY + viewH / 2f).coerceAtLeast(0f)
        val idx = (centerY / pagePx).toInt().coerceIn(0, pageCount - 1)
        return idx
    }

    private fun ensureLoadedAround(center: Int) {
        val src = source ?: return
        if (pageCount <= 0) return
        val targetWidth = (resources.displayMetrics.widthPixels).coerceAtLeast(720)
        val from = (center - preloadRadius).coerceAtLeast(0)
        val to = (center + preloadRadius).coerceAtMost(pageCount - 1)
        for (i in from..to) {
            if (!loadedPages.containsKey(i) && pendingRenders.add(i)) {
                ioExecutor.execute { src.load(i, targetWidth) { bmp -> onPageLoaded(i, bmp) } }
            }
        }
        // 远处页可丢弃，保留滑动顺畅
        val keep = (preloadRadius * 2 + 1)
        val keepFrom = (center - keep).coerceAtLeast(0)
        val keepTo = (center + keep).coerceAtMost(pageCount - 1)
        val iterator = loadedPages.keys.iterator()
        while (iterator.hasNext()) {
            val key = iterator.next()
            if (key < keepFrom || key > keepTo) {
                val removed = loadedPages.remove(key)
                removed?.recycle()
            }
        }
    }

    private fun onPageLoaded(index: Int, bmp: Bitmap?) {
        mainHandler.post {
            pendingRenders.remove(index)
            if (bmp != null && !bmp.isRecycled) {
                loadedPages[index] = bmp
                bitmapCache.put(index, bmp)
                invalidate()
            }
        }
    }

    private inner class ScaleListener : ScaleGestureDetector.SimpleOnScaleGestureListener() {
        override fun onScaleBegin(detector: ScaleGestureDetector): Boolean {
            focusX = detector.focusX
            focusY = detector.focusY
            return true
        }
        override fun onScale(detector: ScaleGestureDetector): Boolean {
            val factor = detector.scaleFactor
            val minScale = fitScale()
            val newScale = (userScale * factor).coerceIn(minScale, MAX_SCALE)
            val realFactor = if (userScale == 0f) 1f else newScale / userScale
            val wasWider = (pageWidth * (width.toFloat() / pageWidth) * userScale) > width.toFloat()
            userScale = newScale
            // 仅在比屏宽时按"焦点对齐"算 translate；缩到比屏宽小就直接交给绘制层的水平居中
            if (wasWider) {
                translateX = focusX - (focusX - translateX) * realFactor
            } else {
                translateX = 0f
            }
            val contentH = totalContentHeight()
            val viewH = height.toFloat()
            if (contentH > viewH) {
                translateY = focusY - (focusY - translateY) * realFactor
            } else {
                translateY = 0f
            }
            focusX = detector.focusX
            focusY = detector.focusY
            recenter()
            ensureLoadedAround(currentCenterPage())
            invalidate()
            return true
        }
    }

    private inner class GestureListener : GestureDetector.SimpleOnGestureListener() {
        override fun onScroll(e1: MotionEvent?, e2: MotionEvent, dx: Float, dy: Float): Boolean {
            if (pageCount <= 0 || pageWidth <= 0) return false
            val viewportWidth = width.toFloat().coerceAtLeast(1f)
            val perPageBase = viewportWidth / pageWidth
            val scale = perPageBase * userScale
            val contentH = totalContentHeight()
            val viewH = height.toFloat()
            if (contentH > viewH) translateY = (translateY - dy).coerceAtLeast(viewH - contentH).coerceAtMost(0f)
            val scaledW = pageWidth * scale
            if (scaledW > viewportWidth) translateX = (translateX - dx).coerceAtLeast(viewportWidth - scaledW).coerceAtMost(0f)
            // 滑动超过一屏才触发重新预热，避免来回调度
            if (kotlin.math.abs(translateY - lastRenderTriggerY) > viewH) {
                lastRenderTriggerY = translateY
                ensureLoadedAround(currentCenterPage())
            }
            invalidate()
            return true
        }

        override fun onDoubleTap(e: MotionEvent): Boolean {
            focusX = e.x; focusY = e.y
            val target = if (userScale > 1.05f) 1f else 2.2f
            val factor = target / userScale
            userScale = target
            translateX = focusX - (focusX - translateX) * factor
            translateY = focusY - (focusY - translateY) * factor
            recenter()
            ensureLoadedAround(currentCenterPage())
            invalidate()
            return true
        }
    }

    companion object {
        private const val MAX_SCALE = 5f
    }
}
