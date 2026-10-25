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

/** 轻量全页下拉刷新容器，不引入第三方依赖；刷新完成后自动收起。 */
class PullRefreshLayout @JvmOverloads constructor(
    context: Context, attrs: AttributeSet? = null
) : FrameLayout(context, attrs) {
    private val touchSlop = ViewConfiguration.get(context).scaledTouchSlop
    private val trigger = (72 * resources.displayMetrics.density).toInt()
    private val maxPull = (112 * resources.displayMetrics.density).toInt()
    private val headerHeight = (48 * resources.displayMetrics.density).toInt()
    private val header = FrameLayout(context)
    private val indicator = LinearLayout(context)
    private val spinner = ProgressBar(context, null, android.R.attr.progressBarStyleSmall)
    private val label = TextView(context)
    private var content: View? = null
    private var startY = 0f
    private var refreshing = false
    private var pull = 0f
    var onRefresh: (() -> Unit)? = null
    val isRefreshing: Boolean get() = refreshing
    /** 关掉时禁止下拉刷新（手势与刷新钩子都走这条线），不与 View.isEnabled 冲突 */
    var refreshEnabled: Boolean = true
        set(value) {
            field = value
            isClickable = value
            // 显式还原一次偏移，避免从关闭切回开启时还卡在中间
            if (!value) { content?.translationY = 0f; header.translationY = -headerHeight.toFloat(); refreshing = false }
        }

    init {
        clipChildren = false
        clipToPadding = false
        header.visibility = View.GONE
        label.text = "下拉刷新"
        label.textSize = 11f
        label.setTextColor(context.getColor(R.color.muted_dim))
        label.gravity = android.view.Gravity.CENTER_VERTICAL
        val density = resources.displayMetrics.density
        spinner.visibility = View.GONE
        indicator.orientation = LinearLayout.HORIZONTAL
        indicator.gravity = android.view.Gravity.CENTER
        indicator.addView(spinner, LinearLayout.LayoutParams((18 * density).toInt(), (18 * density).toInt()))
        indicator.addView(label, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.MATCH_PARENT).apply {
            leftMargin = (6 * density).toInt()
        })
        // Keep the spinner and message as one centered group, so both share the
        // same visual center instead of being laid out at the parent's left edge.
        header.addView(indicator, LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.MATCH_PARENT, android.view.Gravity.CENTER))
        addView(header, LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, headerHeight, android.view.Gravity.TOP))
        isClickable = true
        spinner.indeterminateDrawable?.setColorFilter(context.getColor(R.color.accent), android.graphics.PorterDuff.Mode.SRC_IN)
    }

    override fun onViewAdded(child: View) {
        super.onViewAdded(child)
        if (child !== header) content = child
    }

    override fun onLayout(changed: Boolean, left: Int, top: Int, right: Int, bottom: Int) {
        super.onLayout(changed, left, top, right, bottom)
        header.bringToFront()
    }

    override fun onInterceptTouchEvent(ev: MotionEvent): Boolean {
        if (!refreshEnabled) return false
        when (ev.actionMasked) {
            MotionEvent.ACTION_DOWN -> { startY = ev.y }
            MotionEvent.ACTION_MOVE -> {
                if (refreshing) return true
                val dy = ev.y - startY
                if (dy > touchSlop && !canChildScrollUp()) {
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
                val dy = (event.y - startY).coerceAtLeast(0f)
                pull = (dy * .52f).coerceAtMost(maxPull.toFloat())
                setPullOffset(pull)
                header.visibility = View.VISIBLE
                label.text = if (pull >= trigger) "松开刷新" else "下拉刷新"
                return true
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                if (pull >= trigger && event.actionMasked == MotionEvent.ACTION_UP) beginRefresh() else resetPull()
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

    private fun setPullOffset(offset: Float) {
        content?.translationY = offset
        header.translationY = offset - headerHeight
    }

    private fun beginRefresh() {
        refreshing = true
        header.visibility = View.VISIBLE
        label.text = "正在刷新…"
        spinner.visibility = View.VISIBLE
        animateOffset(headerHeight.toFloat())
        val action = onRefresh
        if (action == null) finishRefresh() else {
            action()
            postDelayed({ if (refreshing) finishRefresh() }, 30_000)
        }
    }

    fun finishRefresh() {
        if (!refreshing) return
        refreshing = false
        spinner.visibility = View.GONE
        resetPull()
    }

    private fun resetPull() {
        refreshing = false
        animateOffset(0f) {
            header.visibility = View.GONE
            label.text = "下拉刷新"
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
}
