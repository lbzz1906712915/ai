package com.lbzz.servicemanager

import android.Manifest
import android.content.pm.PackageManager
import android.graphics.BitmapFactory
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.util.Base64
import android.util.Log
import android.util.Size
import android.view.View
import android.view.WindowManager
import android.widget.Button
import android.widget.ImageView
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.activity.result.contract.ActivityResultContracts
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CaptureRequest
import androidx.camera.camera2.interop.Camera2CameraControl
import androidx.camera.camera2.interop.Camera2CameraInfo
import androidx.camera.camera2.interop.CaptureRequestOptions
import androidx.camera.core.Camera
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
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger

/**
 * 手指跟踪采集页：守护程序 App 内的独立页面。
 *
 * 手机端只负责出画面（后置摄像头 → 顺时针 90° → JPEG），识别与算法全部在电脑端跑；
 * 电脑端算出的指尖坐标回传到本页（POST /mark），直接画在预览画面上。
 *
 * 推流端口 8080，接口与原采集端一致：/stream、/photo.jpg、/info、/mark、/clock、/timing。
 */
class FingerTrackActivity : FontScaleActivity() {

    private lateinit var previewImage: ImageView
    private lateinit var overlay: FingertipOverlay
    private lateinit var statusView: TextView
    private lateinit var algorithmButton: Button
    private lateinit var algorithmStateView: TextView
    private lateinit var server: MjpegServer

    private val analysisExecutor: ExecutorService = Executors.newSingleThreadExecutor()
    private val controllerExecutor: ExecutorService = Executors.newSingleThreadExecutor()
    private val uploadExecutor: ExecutorService = Executors.newSingleThreadExecutor()
    private val algorithmPollInFlight = AtomicBoolean(false)
    private val uploadLoopRunning = AtomicBoolean(false)
    @Volatile private var pendingFrame: PendingFrame? = null
    @Volatile private var lastUploadAt = 0L
    private val frameCounter = AtomicInteger(0)
    private val handler = Handler(Looper.getMainLooper())
    private var cameraLabel = "未启动"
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

    // 本地外推状态（只在主线程读写）：最近一次响应的标记 + 速度
    private var markX = 0f
    private var markY = 0f
    private var markVx = 0f
    private var markVy = 0f
    private var markConf = 0f
    private var markSpeed = 0f
    private var markFrameId = -1L
    private var markCaptureNs = 0L
    private var markAtMs = 0L
    private var extrapolating = false

    private val permissionLauncher =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            if (granted) startCamera() else setError("未授予相机权限，无法推流")
        }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_finger_track)
        previewImage = findViewById(R.id.preview)
        overlay = findViewById(R.id.overlay)
        statusView = findViewById(R.id.status)
        algorithmButton = findViewById(R.id.algorithmButton)
        algorithmStateView = findViewById(R.id.algorithmState)
        algorithmButton.setOnClickListener { toggleAlgorithm() }
        findViewById<View>(R.id.back).setOnClickListener { finish() }
        algorithmStateView.text = "正在连接 Mac 控制服务…"
        updateAlgorithmButton()
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)

        server = MjpegServer(PORT)
        server.statusProvider = { statusText() }
        server.timingProvider = { timingJson() }
        server.cameraSwitch = { /* 前置已禁用，忽略切换请求 */ }
        server.markSink = { body -> onMark(body) }
        server.start()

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
                val analysis = ImageAnalysis.Builder()
                    .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
                    .setTargetResolution(Size(480, 270))
                    .build()
                analysis.setAnalyzer(analysisExecutor) { image -> analyze(image) }
                provider.unbindAll()
                val camera = provider.bindToLifecycle(this, CameraSelector.DEFAULT_BACK_CAMERA, analysis)
                lastError = ""
                cameraLabel = "后置" + applyMaxFps(camera)
            } catch (e: Throwable) {
                setError("相机绑定失败: ${e.javaClass.simpleName}: ${e.message}")
                Log.e(TAG, "相机绑定失败", e)
            }
        }, ContextCompat.getMainExecutor(this))
    }

    /**
     * 问相机支持哪些帧率区间，有高于 30fps 的就通过 Camera2 底层参数把分析流锁到最高档。
     * 返回给状态栏用的后缀标签；不支持或设置失败就回空串，维持默认 30fps。
     */
    private fun applyMaxFps(camera: Camera): String {
        return try {
            val ranges = Camera2CameraInfo.from(camera.cameraInfo)
                .getCameraCharacteristic(CameraCharacteristics.CONTROL_AE_AVAILABLE_TARGET_FPS_RANGES)
                ?: return ""
            val best: android.util.Range<Int> = ranges.maxByOrNull { it.upper } ?: return ""
            if (best.upper <= 30) return " ${best.upper}fps上限"
            val options = CaptureRequestOptions.Builder()
                .setCaptureRequestOption(CaptureRequest.CONTROL_AE_TARGET_FPS_RANGE, best)
                .build()
            Camera2CameraControl.from(camera.cameraControl).setCaptureRequestOptions(options)
            " ${best.upper}fps"
        } catch (e: Throwable) {
            Log.e(TAG, "帧率设置失败，维持默认", e)
            ""
        }
    }

    private fun analyze(image: ImageProxy) {
        try {
            val stats = rawStats(image)
            val encoded = FrameEncoder.encode(image, JPEG_QUALITY, rotate = 90)
            if (encoded != null) {
                val captureNs = image.imageInfo.timestamp
                val frameId = server.submit(encoded.jpeg, encoded.width, encoded.height, captureNs)
                frameCounter.incrementAndGet()
                server.rawStats = stats
                showFrame(encoded.jpeg, encoded.width, encoded.height, frameId, captureNs)
                enqueueUpload(encoded.jpeg, frameId, captureNs)
            }
        } catch (e: Throwable) {
            Log.e(TAG, "帧处理失败", e)
        } finally {
            image.close()
        }
    }

    /**
     * 把这一帧推给电脑端算法（局域网直连或公网隧道，同一个控制面入口），
     * 同一响应里带回指尖标记。只留最新一帧，避免积压。
     */
    private fun enqueueUpload(jpeg: ByteArray, frameId: Long, captureNs: Long) {
        if (!algorithmRequested && !algorithmRunning) return
        pendingFrame = PendingFrame(jpeg, frameId, captureNs)
        if (!uploadLoopRunning.compareAndSet(false, true)) return
        uploadExecutor.execute {
            try {
                while (true) {
                    val frame = pendingFrame ?: break
                    pendingFrame = null
                    val sent = System.currentTimeMillis()
                    if (sent - lastUploadAt < UPLOAD_INTERVAL_MS) {
                        Thread.sleep(UPLOAD_INTERVAL_MS - (sent - lastUploadAt))
                    }
                    lastUploadAt = System.currentTimeMillis()
                    pushFrame(frame)
                }
            } catch (_: Exception) {
                // 单次失败不打断页面：下一帧继续试
            } finally {
                uploadLoopRunning.set(false)
            }
        }
    }

    private fun pushFrame(frame: PendingFrame) {
        try {
            val b64 = Base64.encodeToString(frame.jpeg, Base64.NO_WRAP)
            val body = JSONObject()
                .put("jpeg", b64)
                .put("frameId", frame.frameId)
                .put("captureNs", frame.captureNs)
            val result = ControlLink.post(this, "/api/v1/finger/frame", body, 6000)
            controllerConnected = true
            if (result.optBoolean("ok", false)) {
                val x = result.optDouble("x", Double.NaN)
                val y = result.optDouble("y", Double.NaN)
                if (!x.isNaN() && !y.isNaN()) {
                    val vValid = result.optBoolean("v_valid", false)
                    applyMark(
                        x, y,
                        result.optDouble("conf", 0.0),
                        result.optDouble("speed", 0.0),
                        if (vValid) result.optDouble("vx", 0.0) else 0.0,
                        if (vValid) result.optDouble("vy", 0.0) else 0.0,
                        result.optLong("frameId", frame.frameId),
                        result.optLong("captureNs", frame.captureNs)
                    )
                }
            } else {
                lastMark = "无"
                runOnUiThread {
                    markAtMs = 0L
                    overlay.clearMark()
                }
            }
        } catch (e: Exception) {
            controllerConnected = false
            lastError = "推帧失败：${e.message}"
        }
    }

    /** 把分析帧显示到屏幕上：屏幕显示的就是电脑端分析的那一帧，标记不会错位。 */
    private fun showFrame(jpeg: ByteArray, w: Int, h: Int, frameId: Long, captureNs: Long) {
        val now = System.currentTimeMillis()
        if (now - lastShowAt < DISPLAY_INTERVAL_MS) return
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
                runOnUiThread {
                    markAtMs = 0L
                    overlay.clearMark()
                }
                return true
            }
            val x = json.optDouble("x", Double.NaN)
            val y = json.optDouble("y", Double.NaN)
            if (x.isNaN() || y.isNaN()) return false
            applyMark(x, y, json.optDouble("conf", 0.0), json.optDouble("speed", 0.0),
                0.0, 0.0, json.optLong("frameId", -1L), json.optLong("captureNs", 0L))
            true
        } catch (e: Throwable) {
            false
        }
    }

    /**
     * 把一帧的标记画到预览画面上（坐标与预览同一坐标系，不会错位）。
     * 同时记下速度，供本地 60fps 外推用：响应之间标记靠本地推进，
     * 网络抖动不再让标记冻结，新响应到达即纠偏。
     */
    private fun applyMark(
        x: Double,
        y: Double,
        conf: Double,
        speed: Double,
        vx: Double,
        vy: Double,
        frameId: Long,
        captureNs: Long,
    ) {
        val recvNs = SystemClock.elapsedRealtimeNanos()
        server.recordMarkReceived(recvNs)
        runOnUiThread {
            markX = x.toFloat()
            markY = y.toFloat()
            markVx = vx.toFloat()
            markVy = vy.toFloat()
            markConf = conf.toFloat()
            markSpeed = speed.toFloat()
            markFrameId = frameId
            markCaptureNs = captureNs
            markAtMs = SystemClock.uptimeMillis()
            overlay.setMark(markX, markY, markConf, markSpeed, frameId, captureNs, recvNs, false)
        }
        lastMark = String.format("x=%.0f y=%.0f conf=%.2f v=%.0f", x, y, conf, speed)
    }

    /** 本地外推：每 16ms 沿最近一次响应的速度匀速推进标记，速度按 τ 衰减防甩出。 */
    private val extrapolateTick = object : Runnable {
        override fun run() {
            if (!extrapolating) return
            val now = SystemClock.uptimeMillis()
            if (markAtMs > 0L) {
                val gap = now - markAtMs
                if (gap > MARK_STALE_MS) {
                    markAtMs = 0L
                    overlay.clearMark()
                } else if (gap > 0) {
                    val dt = (gap / 1000.0).toFloat()
                    val decay = kotlin.math.exp(-(gap / 1000.0) / EXTRAP_DECAY_TAU).toFloat()
                    markX = (markX + markVx * dt)
                        .coerceIn(0f, server.frameWidth.toFloat())
                    markY = (markY + markVy * dt)
                        .coerceIn(0f, server.frameHeight.toFloat())
                    markVx *= decay
                    markVy *= decay
                    markSpeed = kotlin.math.hypot(markVx.toDouble(), markVy.toDouble()).toFloat()
                    markAtMs = now
                    overlay.setMark(markX, markY, markConf, markSpeed, markFrameId, markCaptureNs, 0L, false)
                }
            }
            handler.postDelayed(this, EXTRAP_INTERVAL_MS)
        }
    }

    private fun startExtrapolation() {
        if (extrapolating) return
        extrapolating = true
        handler.post(extrapolateTick)
    }

    private fun stopExtrapolation() {
        extrapolating = false
        handler.removeCallbacks(extrapolateTick)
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
            if (lastError.isNotEmpty()) append("\n错误  ").append(lastError)
        }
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
                val result = ControlLink.post(this, "/api/v1/finger/algorithm", JSONObject().put("enabled", enabled))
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
                        val result = ControlLink.get(this, "/api/v1/finger/status")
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

    private fun applyAlgorithmState(json: JSONObject) {
        runOnUiThread {
            controllerConnected = json.optBoolean("ok", true)
            algorithmRequested = json.optBoolean("enabled", false)
            algorithmRunning = json.optBoolean("running", false)
            val detections = json.optInt("detections", 0)
            val frames = json.optInt("frames", 0)
            val base = if (algorithmRunning) "算法运行中" else if (algorithmRequested) "算法已启动" else "算法已停止"
            val detail = "已处理 $frames 帧 · 检出 $detections"
            showAlgorithmState("$base\n$detail")
            updateAlgorithmButton()
            if (algorithmRequested || algorithmRunning) startExtrapolation() else stopExtrapolation()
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
        extrapolating = false
        handler.removeCallbacksAndMessages(null)
        server.shutdown()
        analysisExecutor.shutdown()
        controllerExecutor.shutdownNow()
        uploadExecutor.shutdownNow()
    }

    /** 一次待上传的帧。 */
    private data class PendingFrame(val jpeg: ByteArray, val frameId: Long, val captureNs: Long)

    companion object {
        private const val TAG = "FingerTrack"
        private const val PORT = 8080
        private const val JPEG_QUALITY = 30
        private const val DISPLAY_INTERVAL_MS = 33L
        /** 推帧最小间隔：33ms，与电脑端模型真跑的 30fps 对齐；多余的帧由本地外推补。 */
        private const val UPLOAD_INTERVAL_MS = 33L
        /** 本地外推节拍：16ms（60fps），标记不再跟着网络往返一跳一顿。 */
        private const val EXTRAP_INTERVAL_MS = 16L
        /** 外推时速度衰减时间常数（秒），防止手停了标记还往前甩。 */
        private const val EXTRAP_DECAY_TAU = 0.15
        /** 超过这个时间没有新响应就清标记。 */
        private const val MARK_STALE_MS = 1000L
    }
}
