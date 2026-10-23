package com.lbzz.vogcapture

import android.Manifest
import android.content.pm.PackageManager
import android.graphics.BitmapFactory
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.util.Log
import android.view.WindowManager
import android.widget.Button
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
import java.net.HttpURLConnection
import java.net.Inet4Address
import java.net.NetworkInterface
import java.net.URL
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger

/**
 * VOG 采集端：平板只做摄像头 + 局域网推流，识别与算法全部在电脑端。
 * 电脑端算出的指尖坐标会回传给本 App（POST /mark），在画面上直接画标记。
 */
class MainActivity : AppCompatActivity() {

    private lateinit var previewImage: ImageView
    private lateinit var overlay: FingertipOverlay
    private lateinit var statusView: TextView
    private lateinit var algorithmButton: Button
    private lateinit var algorithmStateView: TextView
    private lateinit var server: MjpegServer

    private val analysisExecutor: ExecutorService = Executors.newSingleThreadExecutor()
    private val controllerExecutor: ExecutorService = Executors.newSingleThreadExecutor()
    private val algorithmPollInFlight = AtomicBoolean(false)
    private val frameCounter = AtomicInteger(0)
    private val handler = Handler(Looper.getMainLooper())
    private var cameraLabel = "未启动"
    private var cameraSelector: CameraSelector = CameraSelector.DEFAULT_FRONT_CAMERA
    private var lastError = ""
    private var lastMark = "无"
    private var lastFrameCount = 0
    private var lastShowAt = 0L
    private var cameraStarting = false
    private var lastFpsStamp = System.currentTimeMillis()
    private var fps = 0.0
    @Volatile private var previewFrameId = 0L
    @Volatile private var previewCaptureNs = 0L
    @Volatile private var controllerConnected = false
    @Volatile private var algorithmRequested = false
    @Volatile private var algorithmRunning = false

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
        algorithmButton = findViewById(R.id.algorithmButton)
        algorithmStateView = findViewById(R.id.algorithmState)
        algorithmButton.setOnClickListener { toggleAlgorithm() }
        algorithmStateView.text = "正在连接 Mac 控制服务…"
        updateAlgorithmButton()
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)

        server = MjpegServer(PORT)
        server.statusProvider = { statusText() }
        server.timingProvider = { timingJson() }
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
        scheduleAlgorithmStatus()
    }

    private fun startCamera() {
        if (cameraStarting) return
        cameraStarting = true
        val future = ProcessCameraProvider.getInstance(this)
        future.addListener({
            cameraStarting = false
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
            val encoded = FrameEncoder.encode(image, JPEG_QUALITY, rotateClockwise = true)
            if (encoded != null) {
                val captureNs = image.imageInfo.timestamp
                val frameId = server.submit(encoded.jpeg, encoded.width, encoded.height, captureNs)
                frameCounter.incrementAndGet()
                server.rawStats = stats
                showFrame(encoded.jpeg, encoded.width, encoded.height, frameId, captureNs)
            }
        } catch (e: Throwable) {
            Log.e(TAG, "帧处理失败", e)
        } finally {
            image.close()
        }
    }

    /** 把分析帧显示到屏幕上：屏幕显示的就是电脑端分析的那一帧，标记不会错位。 */
    private fun showFrame(jpeg: ByteArray, w: Int, h: Int, frameId: Long, captureNs: Long) {
        val now = System.currentTimeMillis()
        if (now - lastShowAt < DISPLAY_INTERVAL_MS) return   // 屏幕刷新不用跟相机帧率
        lastShowAt = now
        val bitmap = BitmapFactory.decodeByteArray(jpeg, 0, jpeg.size) ?: return
        runOnUiThread {
            previewImage.setImageBitmap(bitmap)
            overlay.setFrameSize(w, h)
            previewFrameId = frameId
            previewCaptureNs = captureNs
            overlay.setPreviewFrame(frameId, captureNs)
        }
    }

    /** 电脑端回传的指尖坐标。 */
    private fun onMark(body: String): Boolean {
        return try {
            val json = JSONObject(body)
            if (json.optBoolean("clear", false)) {
                lastMark = "无"
                runOnUiThread { overlay.clearMark() }
                return true
            }
            val x = json.optDouble("x", Double.NaN)
            val y = json.optDouble("y", Double.NaN)
            if (x.isNaN() || y.isNaN()) return false
            val conf = json.optDouble("conf", 0.0)
            val speed = json.optDouble("speed", 0.0)
            val frameId = json.optLong("frameId", -1L)
            val captureNs = json.optLong("captureNs", 0L)
            val probe = json.optBoolean("probe", false)
            val recvNs = SystemClock.elapsedRealtimeNanos()
            server.recordMarkReceived(recvNs)
            runOnUiThread {
                overlay.setMark(x.toFloat(), y.toFloat(), conf.toFloat(), speed.toFloat(), frameId, captureNs, recvNs, probe)
            }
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

    private fun timingJson(): String = runCatching {
        val json = JSONObject(overlay.timingSnapshotJson())
        json.put("markReceiveNs", server.lastMarkReceiveNs)
        json.put("cameraToJpegMs", server.latestCameraToJpegMs)
        json.put("cameraFrameAgeMs", frameAgeMs())
        json.toString()
    }.getOrElse { "{}" }

    private fun frameAgeMs(): Long {
        val captureNs = server.latestCaptureNs
        return if (captureNs > 0L) ((SystemClock.elapsedRealtimeNanos() - captureNs) / 1_000_000).coerceAtLeast(0L) else -1L
    }

    private fun previewAgeMs(): Long {
        val captureNs = previewCaptureNs
        return if (captureNs > 0L) ((SystemClock.elapsedRealtimeNanos() - captureNs) / 1_000_000).coerceAtLeast(0L) else -1L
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
            append("最新帧  ").append(server.latestFrameId)
            append(" · CameraX->JPEG ").append(String.format("%.1f", server.latestCameraToJpegMs)).append(" ms")
            append(" · 帧 age ").append(frameAgeMs()).append(" ms")
            append(" · 预览帧 age ").append(previewAgeMs()).append(" ms")
            append(" · 标记-预览帧差 ").append(server.latestFrameId - previewFrameId).append(" 帧")
            append("\n标记  ").append(lastMark)
            append("\n时延  ").append(overlay.timingSnapshot())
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

    private fun toggleAlgorithm() {
        if (!controllerConnected) {
            showAlgorithmState("Mac 控制服务未连接")
            return
        }
        val enabled = !algorithmRequested && !algorithmRunning
        algorithmButton.isEnabled = false
        showAlgorithmState(if (enabled) "正在请求启动…" else "正在请求停止…")
        controllerExecutor.execute {
            try {
                val result = controllerRequest("POST", "/algorithm", JSONObject().put("enabled", enabled))
                applyAlgorithmState(result)
            } catch (e: Exception) {
                runOnUiThread {
                    controllerConnected = false
                    showAlgorithmState("Mac 控制请求失败：${e.javaClass.simpleName}")
                    updateAlgorithmButton()
                }
            }
        }
    }

    private fun scheduleAlgorithmStatus() {
        handler.postDelayed({
            if (algorithmPollInFlight.compareAndSet(false, true)) {
                controllerExecutor.execute {
                    try {
                        val result = controllerRequest("GET", "/algorithm/status")
                        applyAlgorithmState(result)
                    } catch (_: Exception) {
                        runOnUiThread {
                            controllerConnected = false
                            algorithmStateView.text = "Mac 控制服务未连接"
                            updateAlgorithmButton()
                        }
                    } finally {
                        algorithmPollInFlight.set(false)
                    }
                }
            }
            scheduleAlgorithmStatus()
        }, 1000)
    }

    private fun controllerRequest(method: String, path: String, json: JSONObject? = null): JSONObject {
        val connection = URL("http://127.0.0.1:$CONTROLLER_PORT$path").openConnection() as HttpURLConnection
        connection.requestMethod = method
        connection.connectTimeout = 700
        connection.readTimeout = 700
        connection.setRequestProperty("Accept", "application/json")
        if (json != null) {
            connection.doOutput = true
            connection.setRequestProperty("Content-Type", "application/json; charset=utf-8")
            connection.outputStream.use { it.write(json.toString().toByteArray(Charsets.UTF_8)) }
        }
        try {
            val code = connection.responseCode
            val stream = if (code in 200..299) connection.inputStream else connection.errorStream
            val body = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }.orEmpty()
            if (code !in 200..299) throw IllegalStateException("HTTP $code $body")
            return JSONObject(body)
        } finally {
            connection.disconnect()
        }
    }

    private fun applyAlgorithmState(json: JSONObject) {
        runOnUiThread {
            controllerConnected = json.optBoolean("connected", true)
            algorithmRequested = json.optBoolean("requested", false)
            algorithmRunning = json.optBoolean("running", false)
            val base = json.optString("state", if (algorithmRunning) "算法运行中" else "算法已停止")
            val detail = json.optString("detections", "")
            val error = json.optString("error", "")
            showAlgorithmState(listOf(base, detail, error).filter { it.isNotBlank() }.joinToString("\n"))
            updateAlgorithmButton()
        }
    }

    private fun showAlgorithmState(text: String) {
        algorithmStateView.text = text
    }

    private fun updateAlgorithmButton() {
        algorithmButton.isEnabled = controllerConnected
        algorithmButton.text = if (algorithmRequested || algorithmRunning) "停止算法" else "开始算法"
        algorithmButton.backgroundTintList = ContextCompat.getColorStateList(
            this,
            if (algorithmRequested || algorithmRunning) android.R.color.holo_red_light else android.R.color.holo_green_light
        )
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
        handler.removeCallbacksAndMessages(null)   // 停掉定时刷新，避免旧实例继续写界面
        server.shutdown()
        analysisExecutor.shutdown()
        controllerExecutor.shutdownNow()
    }

    companion object {
        private const val TAG = "VogCapture"
        private const val PORT = 8080
        private const val CONTROLLER_PORT = 18889
        private const val JPEG_QUALITY = 72
        private const val DISPLAY_INTERVAL_MS = 60L
    }
}
