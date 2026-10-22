package com.lbzz.vogcapture

import android.Manifest
import android.content.pm.PackageManager
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.util.Log
import android.view.WindowManager
import android.widget.TextView
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.ImageProxy
import androidx.camera.core.Preview
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.view.PreviewView
import androidx.core.content.ContextCompat
import java.net.Inet4Address
import java.net.NetworkInterface
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicInteger
import kotlin.math.max

/**
 * VOG 采集端：平板只做摄像头 + 局域网推流，识别与算法全部在电脑端。
 */
class MainActivity : AppCompatActivity() {

    private lateinit var previewView: PreviewView
    private lateinit var statusView: TextView
    private lateinit var server: MjpegServer

    private val analysisExecutor: ExecutorService = Executors.newSingleThreadExecutor()
    private val frameCounter = AtomicInteger(0)
    private val handler = Handler(Looper.getMainLooper())
    private var cameraLabel = "未启动"
    private var cameraSelector: CameraSelector = CameraSelector.DEFAULT_BACK_CAMERA
    private var lastError = ""
    private var lastFrameCount = 0
    private var lastFpsStamp = System.currentTimeMillis()
    private var fps = 0.0

    private val permissionLauncher =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            if (granted) startCamera() else setError("未授予相机权限，无法推流")
        }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        previewView = findViewById(R.id.preview)
        statusView = findViewById(R.id.status)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)

        server = MjpegServer(PORT)
        server.statusProvider = { statusText() }
        server.cameraSwitch = { side ->
            runOnUiThread {
                cameraSelector = if (side == "front")
                    CameraSelector.DEFAULT_FRONT_CAMERA else CameraSelector.DEFAULT_BACK_CAMERA
                startCamera()
            }
        }
        server.start()

        previewView.setOnClickListener {
            cameraSelector = if (cameraSelector == CameraSelector.DEFAULT_BACK_CAMERA)
                CameraSelector.DEFAULT_FRONT_CAMERA else CameraSelector.DEFAULT_BACK_CAMERA
            startCamera()
        }

        if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA)
            == PackageManager.PERMISSION_GRANTED
        ) {
            startCamera()
        } else {
            permissionLauncher.launch(Manifest.permission.CAMERA)
        }
        scheduleStatus()
    }

    private fun startCamera() {
        val future = ProcessCameraProvider.getInstance(this)
        future.addListener({
            try {
                val provider = future.get()
                val selector = pickSelector(provider)
                val preview = Preview.Builder().build().also {
                    it.setSurfaceProvider(previewView.surfaceProvider)
                }
                val analysis = ImageAnalysis.Builder()
                    .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
                    .build()
                analysis.setAnalyzer(analysisExecutor) { image -> analyze(image) }
                provider.unbindAll()
                provider.bindToLifecycle(this, selector, preview, analysis)
                lastError = ""
                cameraLabel = if (selector == CameraSelector.DEFAULT_BACK_CAMERA) "后置" else "前置"
            } catch (e: Throwable) {
                setError("相机绑定失败: ${e.javaClass.simpleName}: ${e.message}")
                Log.e(TAG, "相机绑定失败", e)
            }
        }, ContextCompat.getMainExecutor(this))
    }

    private fun pickSelector(provider: ProcessCameraProvider): CameraSelector = when {
        provider.hasCamera(cameraSelector) -> cameraSelector
        provider.hasCamera(CameraSelector.DEFAULT_BACK_CAMERA) -> CameraSelector.DEFAULT_BACK_CAMERA
        else -> CameraSelector.DEFAULT_FRONT_CAMERA
    }

    private fun analyze(image: ImageProxy) {
        try {
            val stats = rawStats(image)   // 先取样：buffer 一旦被编码消费就取不到了
            val jpeg = FrameEncoder.toJpeg(image, JPEG_QUALITY)
            if (jpeg != null) {
                server.submit(jpeg, image.width, image.height)
                frameCounter.incrementAndGet()
                server.rawStats = stats
            }
        } catch (e: Throwable) {
            Log.e(TAG, "帧处理失败", e)
        } finally {
            image.close()
        }
    }

    /** 原始 YUV 平面的抽样统计：用来区分「场景确实是黑的」和「转码出错」。 */
    private fun rawStats(image: ImageProxy): String {
        return try {
            val y = image.planes[0].buffer
            val ySum = ySumOf(y)
            val uBuf = image.planes[1].buffer
            val uSum = ySumOf(uBuf)
            "rawY=%.1f rawCb=%.1f".format(ySum, uSum)
        } catch (e: Throwable) {
            "rawStats 失败: ${e.javaClass.simpleName}"
        }
    }

    private fun ySumOf(buf: java.nio.ByteBuffer): Double {
        val total = buf.limit()
        if (total <= 0) return -1.0
        val step = maxOf(1, total / 2000)
        var sum = 0L
        var n = 0
        var i = 0
        while (i < total) {
            sum += buf.get(i).toInt() and 0xFF
            n++
            i += step
        }
        return if (n > 0) sum.toDouble() / n else -1.0
    }

    private fun setError(message: String) {
        lastError = message
        Log.e(TAG, message)
    }

    private fun statusText(): String {
        val now = System.currentTimeMillis()
        val dt = now - lastFpsStamp
        if (dt > 0) {
            fps = (frameCounter.get() - lastFrameCount) * 1000.0 / dt
            lastFrameCount = frameCounter.get()
            lastFpsStamp = now
        }
        val ip = localIp()
        val url = if (ip.isNullOrEmpty()) "http://<本机IP>:$PORT" else "http://$ip:$PORT"
        return buildString {
            append("推流地址  ").append(url).append("/stream\n")
            append("状态  相机 ").append(cameraLabel)
            append(" · 画幅 ").append(server.frameWidth).append("x").append(server.frameHeight)
            append(" · 推流 ").append(String.format("%.1f", fps)).append(" fps")
            append(" · 客户端 ").append(server.clientCount())
            if (lastError.isNotEmpty()) append("\n错误  ").append(lastError)
        }
    }

    private fun scheduleStatus() {
        handler.postDelayed({
            statusView.text = statusText()
            scheduleStatus()
        }, 500)
    }

    private fun localIp(): String? = runCatching {
        NetworkInterface.getNetworkInterfaces().toList()
            .filter { it.isUp && !it.isLoopback }
            .flatMap { it.inetAddresses.toList() }
            .filterIsInstance<Inet4Address>()
            .firstOrNull { !it.isLoopbackAddress }
            ?.hostAddress
    }.getOrNull()

    override fun onDestroy() {
        super.onDestroy()
        server.shutdown()
        analysisExecutor.shutdown()
    }

    companion object {
        private const val TAG = "VogCapture"
        private const val PORT = 8080
        private const val JPEG_QUALITY = 72
    }
}
