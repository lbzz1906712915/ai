package com.lbzz.servicemanager

import android.content.Context
import android.util.AttributeSet
import android.view.GestureDetector
import android.view.MotionEvent
import android.widget.FrameLayout
import kotlin.math.abs

/** 只包住内容区的横向滑动容器：竖向滚动、快捷入口横滑都不受影响。 */
class SwipeFrame @JvmOverloads constructor(context: Context, attrs: AttributeSet? = null) : FrameLayout(context, attrs) {
    var swipeAllowed: (Float) -> Boolean = { false }
    var onSwipe: (Int) -> Unit = {}
    private val edge = 26 * context.resources.displayMetrics.density
    private val detector = GestureDetector(context, object : GestureDetector.SimpleOnGestureListener() {
        override fun onDown(e: MotionEvent) = true
        override fun onFling(e1: MotionEvent?, e2: MotionEvent, vx: Float, vy: Float): Boolean {
            if (abs(vx) < 900 || abs(vx) < abs(vy) * 1.5) return false
            onSwipe(if (vx < 0) 1 else -1); return true
        }
    })
    private var startX = 0f
    private var startY = 0f
    override fun onInterceptTouchEvent(ev: MotionEvent): Boolean {
        when (ev.actionMasked) {
            MotionEvent.ACTION_DOWN -> { startX = ev.x; startY = ev.y; detector.onTouchEvent(ev) }
            MotionEvent.ACTION_MOVE -> {
                detector.onTouchEvent(ev)
                val dx = ev.x - startX; val dy = ev.y - startY
                if (abs(dx) > edge && abs(dx) > abs(dy) * 1.4 && swipeAllowed(startY)) return true
            }
            else -> detector.onTouchEvent(ev)
        }
        return false
    }
    override fun onTouchEvent(ev: MotionEvent): Boolean { detector.onTouchEvent(ev); return true }
}
