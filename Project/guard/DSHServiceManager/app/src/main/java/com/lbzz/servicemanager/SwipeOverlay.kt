package com.lbzz.servicemanager

import android.content.Context
import android.util.AttributeSet
import android.view.GestureDetector
import android.view.MotionEvent
import android.view.View
import android.view.ViewGroup
import android.widget.FrameLayout
import android.widget.HorizontalScrollView
import kotlin.math.abs

/**
 * 子页面浮层：在页面自己处理滚动/点击之外，额外认一个"向右快滑"手势——
 * 让用户从任何子页面直接滑到聊天页（聊天页在功能页左侧，往右滑就是回到它），
 * 且子页面栈不拆（点返回才回上一层）。
 *
 * 手势起点落在横向滚动容器里（文件页地址条、标签行等）就让给那个容器，不抢它的手势；
 * 纵向列表的甩动方向不对，也不会误触发。
 */
class SwipeOverlay @JvmOverloads constructor(
    context: Context, attrs: AttributeSet? = null
) : FrameLayout(context, attrs) {

    /** 向右快滑的回调（滑到聊天页）。 */
    var onSwipeRight: (() -> Unit)? = null

    /** 本次手势是否起自横向滚动容器内：起自那里就不抢。 */
    private var fromHorizontalScroller = false

    private val detector = GestureDetector(context, object : GestureDetector.SimpleOnGestureListener() {
        override fun onFling(e1: MotionEvent?, e2: MotionEvent, velocityX: Float, velocityY: Float): Boolean {
            if (fromHorizontalScroller) return false
            if (velocityX < FLING_MIN) return false                  // 不是向右甩
            if (abs(velocityX) < abs(velocityY) * 1.5f) return false // 横向为主才认
            onSwipeRight?.invoke()
            return true
        }
    })

    override fun dispatchTouchEvent(ev: MotionEvent): Boolean {
        if (ev.actionMasked == MotionEvent.ACTION_DOWN) {
            fromHorizontalScroller = insideHorizontalScroller(ev.x, ev.y)
        }
        // 手势识别器独立于子页面的消费：页面滚自己的，我们照样看着这一路手势
        detector.onTouchEvent(ev)
        return super.dispatchTouchEvent(ev)
    }

    /** 命中点是否在某个横向滚动容器里（含它自己的子视图）。 */
    private fun insideHorizontalScroller(x: Float, y: Float): Boolean {
        var v: View? = deepestChildAt(this, x, y)
        while (v != null) {
            if (v is HorizontalScrollView) return true
            v = v.parent as? View
        }
        return false
    }

    /** 找到命中点最深的那一层子视图。 */
    private fun deepestChildAt(group: ViewGroup, x: Float, y: Float): View? {
        for (i in group.childCount - 1 downTo 0) {
            val c = group.getChildAt(i)
            if (c.visibility != View.VISIBLE) continue
            if (x < c.left || x > c.right || y < c.top || y > c.bottom) continue
            val lx = x - c.left + c.scrollX
            val ly = y - c.top + c.scrollY
            return if (c is ViewGroup) deepestChildAt(c, lx, ly) ?: c else c
        }
        return null
    }

    companion object {
        /** 认定为"快滑"的最小横向速度（px/s）：日常轻扫达不到，甩一下才够。 */
        private const val FLING_MIN = 1200f
    }
}
