package com.lbzz.servicemanager

import android.content.Context
import android.util.AttributeSet
import android.view.MotionEvent
import android.view.ViewConfiguration
import android.widget.HorizontalScrollView
import kotlin.math.abs

/**
 * 输入框的横向滚动容器：左右滑动＝滚动输入框里的文字（不是挪光标）。
 *
 * 做法：EditText 装在本容器里、宽度按文字本身（wrap_content），所以文字永远不被 EditText 裁剪，
 * 它自己不会横向滚，拖动也就不会跳光标——滑动由本容器接管，滚的是整段文字。
 * 文字没超出可视区时一律不抢手势（页面左右的滑动手势照旧走 ViewPager2）。
 */
class InputScrollView @JvmOverloads constructor(
    context: Context, attrs: AttributeSet? = null, defStyleAttr: Int = 0
) : HorizontalScrollView(context, attrs, defStyleAttr) {

    private val slop = ViewConfiguration.get(context).scaledTouchSlop
    private var downX = 0f
    private var downY = 0f
    private var moved = false

    override fun onInterceptTouchEvent(ev: MotionEvent): Boolean {
        if (ev.actionMasked == MotionEvent.ACTION_DOWN && canScrollHorizontally(1)) {
            // 有得滚才抢：先跟父层报备，别让 ViewPager2 把横向手势截走
            // （一旦被截走就只剩「挪光标」，文字滚不动了）。
            parent?.requestDisallowInterceptTouchEvent(true)
        }
        return super.onInterceptTouchEvent(ev)
    }

    override fun onTouchEvent(ev: MotionEvent): Boolean {
        val before = scrollX
        val handled = super.onTouchEvent(ev)
        if (scrollX != before) parent?.requestDisallowInterceptTouchEvent(true)
        when (ev.actionMasked) {
            MotionEvent.ACTION_DOWN -> { downX = ev.rawX; downY = ev.rawY; moved = false }
            MotionEvent.ACTION_MOVE -> {
                if (abs(ev.rawX - downX) > slop || abs(ev.rawY - downY) > slop) moved = true
            }
            MotionEvent.ACTION_UP -> {
                // 容器自己把抬手吃掉了（走的是拖动分支），不会触发 performClick——
                // 这里补一次：没拖动就当普通点击，让「点输入框空白处也能唤起键盘」成立。
                if (!moved) performClick()
                parent?.requestDisallowInterceptTouchEvent(false)
            }
            MotionEvent.ACTION_CANCEL -> parent?.requestDisallowInterceptTouchEvent(false)
        }
        return handled
    }
}
