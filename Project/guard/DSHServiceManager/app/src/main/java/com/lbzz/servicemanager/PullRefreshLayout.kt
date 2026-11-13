package com.lbzz.servicemanager

import android.content.Context
import android.util.AttributeSet
import android.view.MotionEvent
import android.view.View
import android.view.ViewConfiguration
import android.view.ViewGroup
import android.view.animation.DecelerateInterpolator
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView

/** 轻量全页下拉/上拉刷新容器，不引入第三方依赖；刷新完成后自动收起。
 *  上拉只在页面挂了 onRefreshUp 且内容已滚到底时生效（日志页用它拉最新日志）。 */
class PullRefreshLayout @JvmOverloads constructor(
    context: Context, attrs: AttributeSet? = null
) : FrameLayout(context, attrs) {
    private val touchSlop = ViewConfiguration.get(context).scaledTouchSlop
    private val trigger = (56 * resources.displayMetrics.density).toInt()
    private val maxPull = (112 * resources.displayMetrics.density).toInt()
    private val headerHeight = (48 * resources.displayMetrics.density).toInt()
    private val header = FrameLayout(context)
    private val footer = FrameLayout(context)
    private val indicator = LinearLayout(context)
    private val footerIndicator = LinearLayout(context)
    private val spinner = ProgressBar(context, null, android.R.attr.progressBarStyleSmall)
    private val footerSpinner = ProgressBar(context, null, android.R.attr.progressBarStyleSmall)
    private val label = TextView(context)
    private val footerLabel = TextView(context)
    private var content: View? = null
    private var startY = 0f
    private var refreshing = false
    /** 本次刷新态起始时间与代次：保证最短可见时长，且新刷新能作废上一笔待收起 */
    private var refreshStartAt = 0L
    private var finishGen = 0
    /** 有符号拖距：>0 下拉中，<0 上拉中 */
    private var pull = 0f
    var onRefresh: (() -> Unit)? = null
    var onRefreshUp: (() -> Unit)? = null
    val isRefreshing: Boolean get() = refreshing
    /** 关掉时禁止下拉/上拉刷新（手势与刷新钩子都走这条线），不与 View.isEnabled 冲突 */
    var refreshEnabled: Boolean = true
        set(value) {
            field = value
            isClickable = value
            // 显式还原一次偏移，避免从关闭切回开启时还卡在中间
            if (!value) {
                content?.translationY = 0f
                header.translationY = -headerHeight.toFloat(); footer.translationY = headerHeight.toFloat()
                header.visibility = View.GONE; footer.visibility = View.GONE
                spinner.visibility = View.GONE; footerSpinner.visibility = View.GONE
                refreshing = false
            }
        }

    init {
        clipChildren = false
        clipToPadding = false
        header.visibility = View.GONE
        footer.visibility = View.GONE
        label.text = "下拉刷新"
        label.textSize = 11f
        label.setTextColor(context.getColor(R.color.muted_dim))
        label.gravity = android.view.Gravity.CENTER_VERTICAL
        footerLabel.text = "上拉刷新"
        footerLabel.textSize = 11f
        footerLabel.setTextColor(context.getColor(R.color.muted_dim))
        footerLabel.gravity = android.view.Gravity.CENTER_VERTICAL
        val density = resources.displayMetrics.density
        spinner.visibility = View.GONE
        footerSpinner.visibility = View.GONE
        indicator.orientation = LinearLayout.HORIZONTAL
        indicator.gravity = android.view.Gravity.CENTER
        indicator.addView(spinner, LinearLayout.LayoutParams((18 * density).toInt(), (18 * density).toInt()))
        indicator.addView(label, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.MATCH_PARENT).apply {
            leftMargin = (6 * density).toInt()
        })
        footerIndicator.orientation = LinearLayout.HORIZONTAL
        footerIndicator.gravity = android.view.Gravity.CENTER
        footerIndicator.addView(footerSpinner, LinearLayout.LayoutParams((18 * density).toInt(), (18 * density).toInt()))
        footerIndicator.addView(footerLabel, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.MATCH_PARENT).apply {
            leftMargin = (6 * density).toInt()
        })
        // Keep the spinner and message as one centered group, so both share the
        // same visual center instead of being laid out at the parent's left edge.
        header.addView(indicator, LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.MATCH_PARENT, android.view.Gravity.CENTER))
        footer.addView(footerIndicator, LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.MATCH_PARENT, android.view.Gravity.CENTER))
        addView(header, LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, headerHeight, android.view.Gravity.TOP))
        addView(footer, LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, headerHeight, android.view.Gravity.BOTTOM))
        isClickable = true
        spinner.indeterminateDrawable?.setColorFilter(context.getColor(R.color.accent), android.graphics.PorterDuff.Mode.SRC_IN)
        footerSpinner.indeterminateDrawable?.setColorFilter(context.getColor(R.color.accent), android.graphics.PorterDuff.Mode.SRC_IN)
    }

    override fun onViewAdded(child: View) {
        super.onViewAdded(child)
        if (child !== header && child !== footer) content = child
    }

    override fun onLayout(changed: Boolean, left: Int, top: Int, right: Int, bottom: Int) {
        super.onLayout(changed, left, top, right, bottom)
        header.bringToFront()
        footer.bringToFront()
    }

    override fun onInterceptTouchEvent(ev: MotionEvent): Boolean {
        if (!refreshEnabled) return false
        when (ev.actionMasked) {
            MotionEvent.ACTION_DOWN -> { startY = ev.y }
            MotionEvent.ACTION_MOVE -> {
                if (refreshing) return true
                val dy = ev.y - startY
                if (dy > touchSlop && !canChildScrollUp()) {
                    // 一旦确认是下拉：堵住祖先（pager / 浮层）再抢手势，
                    // 否则下拉途中被横向拖走，下拉刷新就废了（2026-11-05 用户报）
                    parent?.requestDisallowInterceptTouchEvent(true)
                    return true
                }
                if (dy < -touchSlop && onRefreshUp != null && !canChildScrollDown()) {
                    parent?.requestDisallowInterceptTouchEvent(true)
                    return true
                }
            }
        }
        return false
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        if (!refreshEnabled) return false
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> { startY = event.y; return true }
            MotionEvent.ACTION_MOVE -> {
                val dy = event.y - startY
                // 拖距直接跟手指走（不再乘 0.52）：触发距离量的是手指实际拖了多远，
                // 之前乘完再比 72dp，等于要拖 138dp 才算"下拉到位"——很多人根本拖不到那个距离，
                // 于是看着像"下拉没反应"。56dp 是常见的触发距离。
                pull = when {
                    dy >= 0 -> dy.coerceAtMost(maxPull.toFloat())
                    onRefreshUp != null -> dy.coerceAtLeast(-maxPull.toFloat())
                    else -> 0f
                }
                setPullOffset(pull)
                if (pull > 0) {
                    header.visibility = View.VISIBLE
                    label.text = if (pull >= trigger) "松开刷新" else "下拉刷新"
                } else if (pull < 0) {
                    footer.visibility = View.VISIBLE
                    footerLabel.text = if (-pull >= trigger) "松开刷新" else "上拉刷新"
                }
                return true
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                // 手势结束，把祖先的手势权还回去（不然之后横滑会失效）
                parent?.requestDisallowInterceptTouchEvent(false)
                if (event.actionMasked == MotionEvent.ACTION_UP && pull >= trigger) beginRefresh()
                else if (event.actionMasked == MotionEvent.ACTION_UP && pull <= -trigger && onRefreshUp != null) beginRefreshUp()
                else resetPull()
                return true
            }
        }
        return true
    }

    private fun canChildScrollUp(): Boolean {
        fun canScroll(view: View): Boolean {
            if (view.canScrollVertically(-1)) return true
            if (view is ViewGroup) for (i in 0 until view.childCount) if (canScroll(view.getChildAt(i))) return true
            return false
        }
        return content?.let(::canScroll) ?: false
    }

    private fun canChildScrollDown(): Boolean {
        fun canScroll(view: View): Boolean {
            if (view.canScrollVertically(1)) return true
            if (view is ViewGroup) for (i in 0 until view.childCount) if (canScroll(view.getChildAt(i))) return true
            return false
        }
        return content?.let(::canScroll) ?: false
    }

    private fun setPullOffset(offset: Float) {
        content?.translationY = offset
        header.translationY = if (offset >= 0) offset - headerHeight else -headerHeight.toFloat()
        footer.translationY = if (offset <= 0) headerHeight + offset else headerHeight.toFloat()
    }

    private fun beginRefresh() {
        refreshing = true
        finishGen++
        refreshStartAt = android.os.SystemClock.uptimeMillis()
        header.visibility = View.VISIBLE
        label.text = "正在刷新…"
        spinner.visibility = View.VISIBLE
        animateOffset(headerHeight.toFloat())
        val action = onRefresh
        if (action == null) finishRefresh() else {
            action()
            // 兜底：页面忘了收就 75 秒后强制收；用代次把旧计时器作废，不许它收掉下一笔刷新。
            // 75 秒不是随手写的：首页额度是手机直连供应商，最慢 40 秒（QuotaDirect 的 OVERALL_S），
            // 30 秒兜底会在数据还没回来时就把下拉态收掉——用户看着像"下拉没生效"。
            val gen = finishGen
            postDelayed({ if (refreshing && finishGen == gen) finishRefresh() }, 75_000)
        }
    }

    private fun beginRefreshUp() {
        refreshing = true
        finishGen++
        refreshStartAt = android.os.SystemClock.uptimeMillis()
        footer.visibility = View.VISIBLE
        footerLabel.text = "正在刷新…"
        footerSpinner.visibility = View.VISIBLE
        animateOffset(-headerHeight.toFloat())
        val action = onRefreshUp
        if (action == null) finishRefresh() else {
            action()
            val gen = finishGen
            postDelayed({ if (refreshing && finishGen == gen) finishRefresh() }, 30_000)
        }
    }

    fun finishRefresh() {
        if (!refreshing) return
        refreshing = false
        // 数据拉得快时不能一闪就收：至少让用户看到刷新态 0.25 秒再收起（全 App 统一节奏）
        // 转圈图标留到真正收起那一刻再撤，最短可见期间它继续转，视觉上才是“还在刷新”
        val gen = ++finishGen
        val hold = MIN_VISIBLE_MS - (android.os.SystemClock.uptimeMillis() - refreshStartAt)
        if (hold > 0) postDelayed({ if (finishGen == gen) resetPull() }, hold) else resetPull()
    }

    private fun resetPull() {
        refreshing = false
        spinner.visibility = View.GONE
        footerSpinner.visibility = View.GONE
        animateOffset(0f) {
            header.visibility = View.GONE
            footer.visibility = View.GONE
            label.text = "下拉刷新"
            footerLabel.text = "上拉刷新"
        }
    }

    private fun animateOffset(target: Float, end: (() -> Unit)? = null) {
        val from = content?.translationY ?: 0f
        android.animation.ValueAnimator.ofFloat(from, target).apply {
            duration = 180
            interpolator = DecelerateInterpolator()
            addUpdateListener { setPullOffset(it.animatedValue as Float) }
            if (end != null) addListener(object : android.animation.AnimatorListenerAdapter() {
                override fun onAnimationEnd(animation: android.animation.Animator) = end()
            })
            start()
        }
    }

    companion object {
        /** 全 App 统一的刷新态最短可见时长（0.25 秒）：所有页面走这一个数，
         *  数据秒回也先停够再收起，不允许某页自己定另一套节奏。 */
        const val MIN_VISIBLE_MS = 250L
    }
}
