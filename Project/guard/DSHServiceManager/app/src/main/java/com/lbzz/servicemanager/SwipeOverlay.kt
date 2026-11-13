package com.lbzz.servicemanager

import android.content.Context
import android.util.AttributeSet
import android.view.GestureDetector
import android.view.MotionEvent
import android.view.View
import android.view.ViewGroup
import android.view.ViewConfiguration
import android.webkit.WebView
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
 *
 * **滑动与点按的隔离（2026-11-04 用户报"滑到聊天页时子页面的窗口跟着弹出来"）**：
 * 一次手势只有一个身份。横向位移超过触摸阈值就是滑动——本层当场抢下手势，
 * 子页面（含卡片、按钮、列表行）收到 CANCEL、按压作废，抬手不会再触发点按；
 * 位移不足阈值就是普通点按，照常点。滑动绝不带出点击，点击也绝不带出滑动。
 */
class SwipeOverlay @JvmOverloads constructor(
    context: Context, attrs: AttributeSet? = null
) : FrameLayout(context, attrs) {

    /** 向右快滑的回调（滑到聊天页）。 */
    var onSwipeRight: (() -> Unit)? = null

    /** 外层方向锁判给纵向时（用户在下拉），这一层绝不抢横滑手势。 */
    var verticalIntent: Boolean = false

    /** 当前页是不是内置浏览器：浏览器页要让出横滑（否则 WebView 吞掉手势，滑不回聊天）。
     *  H5 插件页仍然不给抢——那是插件自己的横向手势（轮播、画布）。 */
    var allowWebViewSwipe: Boolean = false

    /** 浏览器页只在左边缘起手才认横滑：页面中间的点击/长按一点都不碰，
     *  否则输入框、按钮会被这一层半路抢走手势（2026-11-13 用户报"点输入框没反应"）。 */
    var edgeSwipeOnly: Boolean = false

    private val edgePx = (20 * resources.displayMetrics.density).toInt()
    private var downFromEdge = false

    /** 本次手势是否起自横向滚动容器内：起自那里就不抢。 */
    private var fromHorizontalScroller = false
    /** 本次手势是否已判为横向滑动：判为滑动后，子页面的按压/点按一律作废。 */
    private var swiping = false
    /** 本次手势是否已判给纵向：判给纵向后整条手势都不再考虑横滑。 */
    private var verticalLocked = false
    /** 本次手势横向走过的最大位移（px）：太短的手滑不算一次横滑。 */
    private var travel = 0f
    private var downX = 0f
    private var downY = 0f
    /** 触摸位移阈值：超过它才算"滑动"，不足就算"点按"。 */
    private val touchSlop = ViewConfiguration.get(context).scaledTouchSlop
    /** 一次横滑至少要走的距离（px）：太短的手滑不算（2026-11-05 用户报左右滑动太灵敏） */
    private val minTravelPx = (32 * resources.displayMetrics.density).toInt()

    private val detector = GestureDetector(context, object : GestureDetector.SimpleOnGestureListener() {
        override fun onFling(e1: MotionEvent?, e2: MotionEvent, velocityX: Float, velocityY: Float): Boolean {
            if (!swiping) return false                       // 位移没过阈值：这是点按，不换页
            if (fromHorizontalScroller) return false
            if (verticalIntent || verticalLocked) return false  // 这一下手势判给纵向（在下拉），不换页
            if (velocityX < FLING_MIN) return false          // 不是向右甩
            if (abs(velocityX) < abs(velocityY) * 1.5f) return false // 横向为主才认
            if (travel < minTravelPx) return false           // 位移太小：不算一次横滑（手滑不算）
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

    /**
     * 横向位移一过阈值就抢下手势：子页面收到 CANCEL、按压作废，抬手不会再触发点按。
     * 这样"往右滑＝回聊天页"和"点卡片＝开子页面"彻底分开：滑过去只会换页，不会顺手弹窗。
     * 只有浮层里真有子页面时才有事——空浮层的触摸本来就落到下面的 pager。
     */
    override fun onInterceptTouchEvent(ev: MotionEvent): Boolean {
        // 浮层里没有子页面（空壳）：这层不碰手势，全交给下面的 pager
        if (childCount == 0) return false
        when (ev.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                downX = ev.rawX
                downY = ev.rawY
                downFromEdge = ev.x <= edgePx
                swiping = false
                verticalLocked = false
                travel = 0f
            }
            MotionEvent.ACTION_MOVE -> {
                val dx = ev.rawX - downX
                val dy = ev.rawY - downY
                // 横滑的实际位移量：太短的“手滑”不算（2026-11-05 用户报左右滑动太灵敏）
                // 必须一直统计（不能因为已经判为滑动就停止统计），否则 travel 永远停在刚过阈值的十几 px
                if (abs(dx) > travel) travel = abs(dx)
                if (!swiping && !fromHorizontalScroller) {
                    // 方向锁（2026-11-05 用户报“下拉还没拉完就触发了左右滑动”）：
                    // 纵向为主就先判给纵向，整条手势不再考虑横滑；横滑必须明显横向（dx 明显大于 dy）。
                    if (!verticalLocked && abs(dy) > touchSlop && abs(dy) > abs(dx)) {
                        verticalLocked = true
                    }
                    if (!verticalLocked && !verticalIntent &&
                        abs(dx) > minTravelPx && abs(dx) > abs(dy) * HORIZONTAL_RATIO &&
                        (!edgeSwipeOnly || downFromEdge)
                    ) {
                        swiping = true
                    }
                }
                if (swiping) return true   // 抢下：子页面的按压/点按就此作废
            }
        }
        return false
    }

    /** 抢下手势后由本层吃住后续事件，不再往子页面送（子页面已经被 CANCEL 过了）。 */
    override fun onTouchEvent(event: MotionEvent): Boolean =
        if (swiping) true else super.onTouchEvent(event)

    /** 命中点是否在横向滚动容器里（含它自己的子视图）：起自那里就把手势让给它，不抢。 */
    private fun insideHorizontalScroller(x: Float, y: Float): Boolean {
        var v: View? = deepestChildAt(this, x, y)
        while (v != null) {
            if (v is HorizontalScrollView) return true
            // H5 插件页保留它自己的横向手势；浏览器页不保留，横滑要能回聊天页
            if (v is WebView && !allowWebViewSwipe) return true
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
        /** 横滑必须比纵向大这么多倍才算横向：斜着划不算，别抢下拉刷新。 */
        private const val HORIZONTAL_RATIO = 1.5f
    }
}
