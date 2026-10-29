package com.lbzz.servicemanager

import android.content.Context
import android.provider.Settings
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

/**
 * 守护程序控制面的连接方式解析与请求封装。
 *
 * 连接方式按冷启动优先级选择：先局域网（192.168.1.65:8888），不可达才用公网隧道
 * （8.137.213.214:16178）。选定后复用，请求失败时如果当前用的是隧道就补探一次局域网。
 *
 * 所有请求都带 X-Android-ID：控制面（非回环来源）按设备白名单校验，
 * 平板在公网也认得出自己。
 */
object ControlLink {

    private val controlUrls = listOf("http://192.168.1.65:8888", "http://8.137.213.214:16178")

    @Volatile private var resolvedBase: String? = null
    @Volatile private var lastLanReprobe = 0L
    private val baseLock = Any()

    fun deviceId(context: Context): String =
        Settings.Secure.getString(context.contentResolver, Settings.Secure.ANDROID_ID) ?: "unknown"

    /** 探活：轻量的 /help（约 1ms），局域网成功时绝不被更快的隧道抢走。 */
    private fun probeBase(context: Context): String? {
        for (base in controlUrls) {
            try {
                val c = URL("$base/help").openConnection() as HttpURLConnection
                c.connectTimeout = 1500
                c.readTimeout = 2500
                c.setRequestProperty("X-Android-ID", deviceId(context))
                if (c.responseCode in 200..299) {
                    c.inputStream.use { it.readBytes() }
                    return base
                }
            } catch (_: Exception) {
                // 局域网失败继续试隧道；失败不缓存成全局选择。
            }
        }
        return null
    }

    /** 当前连接基址；未定就探一次（探不通返回 null）。 */
    fun base(context: Context): String? {
        resolvedBase?.let { return it }
        synchronized(baseLock) {
            resolvedBase?.let { return it }
            val found = probeBase(context)
            if (found != null) resolvedBase = found
            return found
        }
    }

    /** 重探一次基址：缓存的地址可能已经失效（出门后局域网不通）。15 秒去抖防风暴。 */
    private fun reprobe(context: Context) {
        val now = System.currentTimeMillis()
        if (now - lastLanReprobe < 15_000) return
        lastLanReprobe = now
        resolvedBase = null
        probeBase(context)?.let { resolvedBase = it }
    }

    private fun execute(
        context: Context,
        method: String,
        path: String,
        body: String?,
        readTimeoutMs: Int,
    ): JSONObject {
        var base = base(context)
        if (base == null) {
            synchronized(baseLock) {
                if (resolvedBase == null) resolvedBase = probeBase(context)
                base = resolvedBase
            }
        }
        if (base == null) throw IllegalStateException("未连接守护程序")
        try {
            return request(context, base, method, path, body, readTimeoutMs)
        } catch (e: Exception) {
            // 缓存的基址可能已经失效（比如带着设备出门，局域网不通了）：重探后重试一次。
            reprobe(context)
            val next = resolvedBase
            if (next == null || next == base) throw e
            return request(context, next, method, path, body, readTimeoutMs)
        }
    }

    private fun request(
        context: Context,
        base: String,
        method: String,
        path: String,
        body: String?,
        readTimeoutMs: Int,
    ): JSONObject {
        val c = URL("$base$path").openConnection() as HttpURLConnection
        c.requestMethod = method
        c.connectTimeout = 2500
        c.readTimeout = readTimeoutMs
        c.setRequestProperty("Accept", "application/json")
        c.setRequestProperty("X-Android-ID", deviceId(context))
        if (body != null) {
            c.doOutput = true
            c.setRequestProperty("Content-Type", "application/json; charset=utf-8")
            c.outputStream.use { it.write(body.toByteArray(Charsets.UTF_8)) }
        }
        val code = c.responseCode
        val stream = if (code in 200..299) c.inputStream else c.errorStream
        val text = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }.orEmpty()
        c.disconnect()
        if (code !in 200..299) {
            val msg = try { JSONObject(text).optString("message").ifBlank { "HTTP $code" } }
            catch (_: Exception) { "HTTP $code" }
            throw IllegalStateException(msg)
        }
        return JSONObject(text)
    }

    fun get(context: Context, path: String, readTimeoutMs: Int = 8000): JSONObject =
        execute(context, "GET", path, null, readTimeoutMs)

    fun post(context: Context, path: String, body: JSONObject, readTimeoutMs: Int = 8000): JSONObject =
        execute(context, "POST", path, body.toString(), readTimeoutMs)

    /** 一条 SSE 长连接的句柄：页面退场时 cancel 断连；cancel 后回调不再触发。 */
    class SseStream internal constructor() {
        @Volatile private var cancelled = false
        @Volatile private var conn: HttpURLConnection? = null
        fun cancel() {
            cancelled = true
            val c = conn; conn = null
            try { c?.disconnect() } catch (_: Exception) {}
        }
        internal fun isCancelled() = cancelled
        /** 连接建好后挂上来；若已 cancel 则立即断开，不再读流。 */
        internal fun attach(c: HttpURLConnection): Boolean {
            if (cancelled) { try { c.disconnect() } catch (_: Exception) {}; return false }
            conn = c
            return true
        }
        internal fun detach(c: HttpURLConnection) { if (conn === c) conn = null }
    }

    /**
     * SSE 流式 POST：复用 base 解析与 X-Android-ID，后台线程逐行读 text/event-stream，
     * 每凑齐一帧（event + data，空行分隔）回调一次；回调在后台线程，上 UI 由调用方转。
     * 生成过程可能长时间静默（Pi 跑工具），读超时放开为无限，断连只由 cancel / 服务端关闭负责。
     */
    fun ssePost(context: Context, path: String, body: JSONObject?,
                onEvent: (event: String, data: String) -> Unit,
                onError: (String) -> Unit): SseStream =
        sseStream(context, "POST", path, body, onEvent, onError)

    /** SSE 流式 GET：断线续传（GET /api/v1/pi/turn）尾随守护侧轮次缓冲，读流纪律与 ssePost 一致。 */
    fun sseGet(context: Context, path: String,
               onEvent: (event: String, data: String) -> Unit,
               onError: (String) -> Unit): SseStream =
        sseStream(context, "GET", path, null, onEvent, onError)

    private fun sseStream(context: Context, method: String, path: String, body: JSONObject?,
                          onEvent: (event: String, data: String) -> Unit,
                          onError: (String) -> Unit): SseStream {
        val handle = SseStream()
        val t = Thread {
            var c: HttpURLConnection? = null
            try {
                val base = base(context) ?: throw IllegalStateException("未连接守护程序")
                c = URL("$base$path").openConnection() as HttpURLConnection
                if (!handle.attach(c)) return@Thread
                c.requestMethod = method
                c.connectTimeout = 4000
                c.readTimeout = 0
                c.setRequestProperty("Accept", "text/event-stream")
                c.setRequestProperty("X-Android-ID", deviceId(context))
                if (body != null) {
                    c.doOutput = true
                    c.setRequestProperty("Content-Type", "application/json; charset=utf-8")
                    c.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
                }
                val code = c.responseCode
                if (code !in 200..299) {
                    val text = try { c.errorStream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }.orEmpty() } catch (_: Exception) { "" }
                    // Envelope 错误信息在 error.message（顶层 message 是旧形状），两处都认
                    val msg = try {
                        val j = JSONObject(text)
                        j.optString("message").ifBlank {
                            j.optJSONObject("error")?.optString("message").orEmpty()
                        }.ifBlank { "HTTP $code" }
                    } catch (_: Exception) { "HTTP $code" }
                    throw IllegalStateException(msg)
                }
                val reader = c.inputStream.bufferedReader(Charsets.UTF_8)
                var event = "message"
                val data = StringBuilder()
                var sawDone = false
                while (!handle.isCancelled()) {
                    val line = reader.readLine() ?: break
                    when {
                        line.startsWith("event:") -> event = line.removePrefix("event:").trim()
                        line.startsWith("data:") -> {
                            if (data.isNotEmpty()) data.append('\n')
                            data.append(line.removePrefix("data:").trimStart())
                        }
                        line.isEmpty() -> {
                            if (data.isNotEmpty()) {
                                val payload = data.toString(); data.setLength(0)
                                val ev = event; event = "message"
                                if (ev == "done") sawDone = true
                                if (!handle.isCancelled()) onEvent(ev, payload)
                            }
                        }
                        else -> Unit  // ": ping" 等注释行
                    }
                }
                if (!handle.isCancelled() && !sawDone) onError("流已结束但未收到完成事件")
            } catch (e: Exception) {
                if (!handle.isCancelled()) onError(e.message ?: "流式连接失败")
            } finally {
                c?.let { handle.detach(it); try { it.disconnect() } catch (_: Exception) {} }
            }
        }
        t.isDaemon = true
        t.start()
        return handle
    }
}
