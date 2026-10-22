package com.lbzz.vogcapture

import android.Manifest
import android.content.pm.PackageManager
import android.graphics.BitmapFactory
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.util.Log
import android.view.WindowManager
import android.widget.ImageView
import android.widget.TextView
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.ImageProxy
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.core.content.ContextCompat
import org.json.JSONObject
import java.net.Inet4Address
import java.net.NetworkInterface
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicInteger

/**
 * VOG 采集端：平板只做摄像头 + 局域网推流，识别与算法全部在电脑端。
 * 电脑端算出的指尖坐标会回传给本 App（POST /mark），在画面上直接画标记。
 */
class MainActivity : AppCompatActivity() {

    private lateinit var previewImage: ImageView
    private lateinit var overlay: FingertipOverlay
    private lateinit var statusView: TextView
    private lateinit var server: MjpegServer

    private val analysisExecutor: ExecutorService = Executors.newSingleThreadExecutor()
    private val frameCounter = AtomicInteger(0)
    private val handler = Handler(Looper.getMainLooper())
    private var cameraLabel = "未启动"
    private var cameraSelector: CameraSelector = CameraSelector.DEFAULT_BACK_CAMERA
    private var lastError = ""
    private var lastMark = "无"
    private var lastFrameCount = 0
    private var lastShowAt = 0L
    private var lastFpsStamp = System.currentTimeMillis()
    private var fps = 0.0

    private val permissionLauncher =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            if (granted) startCamera() else setError("未授予相机权限，无法推流")
        }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        previewImage = findViewById(R.id.preview)
        overlay = findViewById(R.id.overlay)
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
        server.markSink = { body -> onMark(body) }
        server.start()

        previewImage.setOnClickListener {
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
                val analysis = ImageAnalysis.Builder()
                    .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
                    .build()
                analysis.setAnalyzer(analysisExecutor) { image -> analyze(image) }
                provider.unbindAll()
                provider.bindToLifecycle(this, selector, analysis)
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
                showFrame(jpeg, image.width, image.height)
            }
        } catch (e: Throwable) {
            Log.e(TAG, "帧处理失败", e)
        } finally {
            image.close()
        }
    }

    /** 把分析帧显示到屏幕上：屏幕显示的就是电脑端分析的那一帧，标记不会错位。 */
    private fun showFrame(jpeg: ByteArray, w: Int, h: Int) {
        val now = System.currentTimeMillis()
        if (now - lastShowAt < DISPLAY_INTERVAL_MS) return   // 屏幕刷新不用跟相机帧率
        lastShowAt = now
        val bitmap = BitmapFactory.decodeByteArray(jpeg, 0, jpeg.size) ?: return
        runOnUiThread {
            previewImage.setImageBitmap(bitmap)
            overlay.setFrameSize(w, h)
        }
    }

    /** 电脑端回传的指尖坐标。 */
    private fun onMark(body: String): Boolean {
        return try {
            val json = JSONObject(body)
            val x = json.optDouble("x", Double.NaN)
            val y = json.optDouble("y", Double.NaN)
            if (x.isNaN() || y.isNaN()) return false
            val conf = json.optDouble("conf", 0.0)
            val speed = json.optDouble("speed", 0.0)
            runOnUiThread { overlay.setMark(x.toFloat(), y.toFloat(), conf.toFloat(), speed.toFloat()) }
            lastMark = String.format("x=%.0f y=%.0f conf=%.2f v=%.0f", x, y, conf, speed)
            true
        } catch (e: Throwable) {
            false
        }
    }

    /** 原始 YUV 平面的抽样统计：用来区分「场景确实是黑的」和「转码出错」。 */
    private fun rawStats(image: ImageProxy): String {
        return try {
            val ySum = ySumOf(image.planes[0].buffer)
            val uSum = ySumOf(image.planes[1].buffer)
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
            append(" · 客户端 ").append(server.clientCount()).append("\n")
            append("标记  ").append(lastMark)
            append("\n屏幕标记  ").append(screenMarkText())
            if (lastError.isNotEmpty()) append("\n错误  ").append(lastError)
        }
    }

    /** 标记在屏幕上的绝对坐标：视图位置 + 视图内绘制位置。用于外部自检。 */
    private fun screenMarkText(): String {
        val loc = IntArray(2)
        overlay.getLocationOnScreen(loc)
        val (dx, dy) = overlay.drawnPosition()
        return String.format("x=%.0f y=%.0f", loc[0] + dx, loc[1] + dy)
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
        private const val DISPLAY_INTERVAL_MS = 60L
    }
}
