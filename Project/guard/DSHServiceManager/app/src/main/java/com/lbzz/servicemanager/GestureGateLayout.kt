package com.lbzz.servicemanager

import android.content.Context
import android.util.AttributeSet
import android.view.MotionEvent
import android.view.ViewConfiguration
import android.widget.FrameLayout
import kotlin.math.abs

/**
 * 全局手势方向锁：整屏最外层盯住这一下手势当前到底是横向（换页）还是纵向（滚动 / 下拉刷新）。
 *
 * 之前没有这一层，谁都抢手势：ViewPager2 内部的 RecyclerView 判横向只看横向位移
 * （横向过阈值就抢下），完全不看纵向位移。于是"往下拉"的途中手指只要横漂一点，
 * 横向就被抢走，页面里的下拉刷新收到 CANCEL，中途夭折——这就是用户说的
 * "下拉还没拉完就触发了左右滑动，导致下拉刷新失败"。
 *
 * 这里逐帧判方向，但**竖向一旦定型即锁定**（2026-11-08 用户定"先触发滚动就只认滚动"）：
 * 判给纵向后整条手势不再改判——竖滚途中手一横漂不会再把 pager 撞回来；
 * 起手就明确在横滑的（"先往下沉一点再横滑"这种）依旧归 pager 换页：
 * - 偏竖着划（纵移刚过手势阈值，且纵向至少是横向的 0.8 倍）→ 判给纵向：
 *   回调 onVerticalIntent(true)，调用方关掉 pager 的横滑、并让 pager 内部的
 *   RecyclerView 不再拦截触摸，手势原路落到内容上（下拉刷新、列表滚动正常）；
 * - 明确在横滑（横移已过 3 倍手势阈值，且横向至少是纵向的 1.5 倍）→ 判给横向：
 *   回调 false，pager 照常换页；
 * - 两者都不成立 → 保持当前判定，不来回抖动。
 *
 * 为什么纵向判得比 pager 早：pager 要横移约 16dp 才抢手势，这里纵移 8dp 就锁纵向，
 * 所以"下拉"一定抢在 pager 前面，下拉刷新不会再被半路夺走。
 */
class GestureGateLayout @JvmOverloads constructor(
    context: Context, attrs: AttributeSet? = null
) : FrameLayout(context, attrs) {

    /** 方向判定结果：true = 判给纵向（横滑该关），false = 判给横向或解除锁定。 */
    var onVerticalIntent: ((Boolean) -> Unit)? = null

    /** 触摸位移阈值：超过它才算"真的在划"，否则只是手指微抖。 */
    private val touchSlop = ViewConfiguration.get(context).scaledTouchSlop

    private var downX = 0f
    private var downY = 0f
    /** 当前是否判给纵向。 */
    private var vertical = false

    override fun dispatchTouchEvent(ev: MotionEvent): Boolean {
        when (ev.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                downX = ev.rawX
                downY = ev.rawY
                setVertical(false)
            }
            MotionEvent.ACTION_MOVE -> {
                // 判给纵向就锁死整条手势（2026-11-08 用户定"先触发滚动就只认滚动"）：
                // 旧逻辑逐帧重判，竖滚途中手一横漂就把纵向翻回横向——pager 半路夺走手势，
                // 列表收到 CANCEL 滚动夭折还顺带切了页。现在纵向一旦定型，直到抬手不再改判
                if (vertical) return super.dispatchTouchEvent(ev)
                val absDx = abs(ev.rawX - downX)
                val absDy = abs(ev.rawY - downY)
                // 明确在横滑：横移已过 3 倍手势阈值，且横向明显强过纵向 → 归 pager，不干预
                val wantHorizontal = absDx > touchSlop * 3f && absDx > absDy * HORIZONTAL_RATIO
                // 偏竖着划：纵移刚过手势阈值，且纵向至少是横向的 0.8 倍 → 判给纵向，下拉优先
                val wantVertical = absDy > touchSlop && absDy >= absDx * VERTICAL_RATIO
                // 两个都成立时以横向为准（用户明确在横滑，别把左右翻页掐掉）；
                // 只成立一个就按那个走；都不成立就保持原判定（不来回抖动）。
                setVertical(if (wantHorizontal) false else if (wantVertical) true else vertical)
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> setVertical(false)
        }
        return super.dispatchTouchEvent(ev)
    }

    /** 只在状态变化时回调，避免每帧都去动 pager 的输入开关。 */
    private fun setVertical(value: Boolean) {
        if (vertical == value) return
        vertical = value
        onVerticalIntent?.invoke(value)
    }

    companion object {
        /** 横向要领先纵向这么多倍才算"明确在横滑"。1.5 ≈ 34° 夹角。 */
        private const val HORIZONTAL_RATIO = 1.5f
        /** 判纵向时，纵向至少要达到横向的这个比例（0.8 ≈ 斜着下拉也算下拉）。 */
        private const val VERTICAL_RATIO = 0.8f
    }
}
