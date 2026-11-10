package com.lbzz.servicemanager

import android.content.Context
import android.graphics.PointF
import android.net.Uri
import android.util.AttributeSet
import android.view.MotionEvent
import android.view.ViewParent
import com.davemorrissey.labs.subscaleview.ImageSource
import com.davemorrissey.labs.subscaleview.SubsamplingScaleImageView

/**
 * 文件页图片预览视图（2026-11-09）：缩放/平移/分块解码交给开源件 SubsamplingScaleImageView
 * （`com.davemorrissey.labs:subsampling-scale-image-view-androidx:3.10.0`，大图按可视区域分块采样，
 *  原图不整张进内存）。本地只做两件事：
 *
 * ① 放开缩放与拖拽的边界（2026-11-09 用户报"一到等宽/等高就捏不动了"）：
 *   库默认把地板定在「整图适配」、天花板定在「4×屏幕密度」，所以缩到等高、放到等宽就顶到头。
 *   这里显式覆盖成 0.05×～12×（绝对像素倍率），拖拽边界从「贴死屏幕边缘」放宽到「图心不出屏」；
 *   初始显示仍是整图居中——用 onReady 回调落一次 CENTER_INSIDE，不靠默认值。
 *
 * ② 手势仲裁：阅读页浮在 SwipeOverlay 上，「右滑回聊天页」的判定在浮层那一层，两指捏合的横向位移
 *   会触发它、整页被划走（看着就是图片消失）。第二指落下、或已放大时的单指按下，
 *   沿整条祖先链 requestDisallowInterceptTouchEvent(true) 并借 overlay.verticalIntent 闸门按住横滑；
 *   抬手交还，整图适配态的单指横滑仍留给父级返回。
 */
class ImageZoomView @JvmOverloads constructor(context: Context, attrs: AttributeSet? = null) :
    SubsamplingScaleImageView(context, attrs) {

    init {
        // 这两个只有公开 setter、没有公开 getter，Kotlin 属性语法够不着，直接调 setter
        setMinimumScaleType(SCALE_TYPE_CENTER_INSIDE)
        minScale = SCALE_FLOOR
        maxScale = SCALE_CEILING
        setPanLimit(PAN_LIMIT_CENTER)
        setOnImageEventListener(object : DefaultOnImageEventListener() {
            override fun onReady() = snapToWhole()
        })
    }

    /** 喂一张本地文件（分块解码器自己按可视区域采样）。这版 ImageSource 没有 file(File) 工厂，走 file:// URI。 */
    fun showFile(file: java.io.File) {
        setImage(ImageSource.uri(Uri.fromFile(file)))
    }

    /** 落回「整图可见并居中」：setScaleAndCenter 收的是绝对倍率（不是 ScaleType），
     *  所以自己算适配倍率；用户已经动过手势就不校正，免得打断正在进行的捏合。 */
    private fun snapToWhole() {
        if (touched) return
        val fit = wholeScale()
        if (fit <= 0f) return
        setScaleAndCenter(fit, PointF(sWidth / 2f, sHeight / 2f))
    }

    override fun dispatchTouchEvent(event: MotionEvent): Boolean {
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> if (zoomedIn()) { touched = true; lock(true) }
            MotionEvent.ACTION_POINTER_DOWN -> { touched = true; lock(true) }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> lock(false)
        }
        return super.dispatchTouchEvent(event)
    }

    /** 已经放到超出整图适配的倍率＝这条手势要在图里找细节，不该被翻页抢走。 */
    private fun zoomedIn(): Boolean {
        val base = scale
        val floor = minScale
        return base > 0f && floor > 0f && base > floor * 1.02f && base > wholeScale() * 1.02f
    }

    /** 整图适配倍率（CENTER_INSIDE 算出来的那个），跟用户可缩的下限区分开。 */
    private fun wholeScale(): Float {
        val d = sWidth.coerceAtLeast(1).toFloat()
        val dh = sHeight.coerceAtLeast(1).toFloat()
        if (width == 0 || height == 0) return 0f
        return minOf(width / d, height / dh)
    }

    private fun lock(on: Boolean) {
        (context as? MainActivity)?.setImageGestureLock(on)
        var p: ViewParent? = parent
        while (p != null) {
            p.requestDisallowInterceptTouchEvent(on)
            p = p.parent
        }
    }

    private var touched = false

    companion object {
        private const val SCALE_FLOOR = 0.05f     // 可以缩到只有原图的 5%，比屏幕更小也允许
        private const val SCALE_CEILING = 12f     // 可以放到原图的 12 倍，不设"等宽就顶死"的天花板
    }
}
