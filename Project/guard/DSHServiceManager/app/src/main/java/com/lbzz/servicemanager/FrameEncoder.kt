package com.lbzz.servicemanager

import android.graphics.ImageFormat
import android.graphics.Rect
import android.graphics.YuvImage
import androidx.camera.core.ImageProxy
import java.io.ByteArrayOutputStream

/**
 * ImageProxy(YUV_420_888) → JPEG。
 *
 * 走 YUV 而不是 RGBA：RGBA 输出在部分设备上会直接让 CameraX 绑定失败，
 * YUV_420_888 是所有设备都支持的格式，转 NV21 后交给系统的 YuvImage 压缩。
 *
 * CameraX 的 setTargetRotation 只改元数据，不动 YUV 缓冲区，
 * 所以方向必须在这里手工旋转；旋转后的帧就是流出去的帧，
 * 电脑端算出的坐标因此天然与画面同向。
 */
object FrameEncoder {

    data class EncodedFrame(val jpeg: ByteArray, val width: Int, val height: Int)

    fun toJpeg(image: ImageProxy, quality: Int = 72): ByteArray? =
        encode(image, quality, rotateClockwise = false)?.jpeg

    /**
     * @param rotateClockwise true 时把画面顺时针转 90°，输出的宽高随之交换。
     */
    fun encode(image: ImageProxy, quality: Int = 72, rotateClockwise: Boolean = true): EncodedFrame? {
        return try {
            val w = image.width
            val h = image.height
            if (w <= 0 || h <= 0) return null
            val nv21 = toNv21(image, w, h)
            val out = ByteArrayOutputStream()
            if (!rotateClockwise || w % 2 != 0 || h % 2 != 0) {
                val yuv = YuvImage(nv21, ImageFormat.NV21, w, h, null)
                if (!yuv.compressToJpeg(Rect(0, 0, w, h), quality, out)) return null
                EncodedFrame(out.toByteArray(), w, h)
            } else {
                val rotated = rotateNv21Clockwise(nv21, w, h)
                val yuv = YuvImage(rotated, ImageFormat.NV21, h, w, null)
                if (!yuv.compressToJpeg(Rect(0, 0, h, w), quality, out)) return null
                EncodedFrame(out.toByteArray(), h, w)
            }
        } catch (e: Throwable) {
            null
        }
    }

    /**
     * NV21 顺时针旋转 90°。
     *
     * Y 平面：src(x,y) → dst(y' = x, x' = h-1-y)。
     * 色度平面是 2x2 下采样，同样按块整体映射，不会产生插值误差。
     */
    private fun rotateNv21Clockwise(nv21: ByteArray, w: Int, h: Int): ByteArray {
        val out = ByteArray(nv21.size)
        val ySize = w * h
        val outW = h

        for (y in 0 until h) {
            val srcRow = y * w
            for (x in 0 until w) {
                out[x * outW + (h - 1 - y)] = nv21[srcRow + x]
            }
        }

        val cw = w / 2
        val ch = h / 2
        val outCw = h / 2
        for (cy in 0 until ch) {
            for (cx in 0 until cw) {
                val srcIdx = ySize + cy * w + cx * 2
                val dstIdx = ySize + cx * outW + (outCw - 1 - cy) * 2
                out[dstIdx] = nv21[srcIdx]
                out[dstIdx + 1] = nv21[srcIdx + 1]
            }
        }
        return out
    }

    private fun toNv21(image: ImageProxy, w: Int, h: Int): ByteArray {
        val yPlane = image.planes[0]
        val uPlane = image.planes[1]
        val vPlane = image.planes[2]
        val nv21 = ByteArray(w * h * 3 / 2)

        // Y 平面
        val yBuf = yPlane.buffer
        val yRow = ByteArray(yPlane.rowStride)
        var out = 0
        for (y in 0 until h) {
            val base = y * yPlane.rowStride
            if (base >= yBuf.limit()) break
            yBuf.position(base)
            val n = minOf(yPlane.rowStride, yBuf.remaining())
            yBuf.get(yRow, 0, n)
            System.arraycopy(yRow, 0, nv21, out, minOf(w, n))
            out += w
        }

        // VU 交错（NV21）
        val uBuf = uPlane.buffer
        val vBuf = vPlane.buffer
        val uvOut = w * h
        var p = 0
        for (y in 0 until h / 2) {
            val uBase = y * uPlane.rowStride
            val vBase = y * vPlane.rowStride
            if (uBase >= uBuf.limit() || vBase >= vBuf.limit()) break
            for (x in 0 until w / 2) {
                val ui = uBase + x * uPlane.pixelStride
                val vi = vBase + x * vPlane.pixelStride
                if (ui >= uBuf.limit() || vi >= vBuf.limit()) break
                nv21[uvOut + p] = vBuf.get(vi)
                nv21[uvOut + p + 1] = uBuf.get(ui)
                p += 2
            }
        }
        return nv21
    }
}
