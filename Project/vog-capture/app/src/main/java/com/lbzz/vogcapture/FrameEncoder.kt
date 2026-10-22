package com.lbzz.vogcapture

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
 */
object FrameEncoder {

    fun toJpeg(image: ImageProxy, quality: Int = 72): ByteArray? {
        return try {
            val w = image.width
            val h = image.height
            if (w <= 0 || h <= 0) return null
            val nv21 = toNv21(image, w, h)
            val out = ByteArrayOutputStream()
            val yuv = YuvImage(nv21, ImageFormat.NV21, w, h, null)
            if (!yuv.compressToJpeg(Rect(0, 0, w, h), quality, out)) null else out.toByteArray()
        } catch (e: Throwable) {
            null
        }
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
