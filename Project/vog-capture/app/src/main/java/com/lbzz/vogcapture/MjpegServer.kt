package com.lbzz.vogcapture

import java.io.ByteArrayOutputStream
import java.net.ServerSocket
import java.net.Socket
import java.util.concurrent.atomic.AtomicInteger

/**
 * 局域网 MJPEG 推流服务。
 *
 * 平板只负责出画面，所有识别与算法都在电脑端跑。
 *
 *   GET /stream    → multipart/x-mixed-replace 的 MJPEG 流（OpenCV/ffmpeg 可直接读）
 *   GET /photo.jpg → 最新单帧 JPEG
 *   GET /info      → JSON 状态（分辨率、帧率、客户端数）
 *   GET /          → 内置预览页
 */
class MjpegServer(private val port: Int) : Thread("mjpeg-server") {

    private val lock = Object()
    private var latest: ByteArray? = null
    private var version = 0L
    @Volatile private var running = true
    private var serverSocket: ServerSocket? = null

    private val clients = AtomicInteger(0)
    private val frames = AtomicInteger(0)
    @Volatile var frameWidth = 0
        private set
    @Volatile var frameHeight = 0
        private set
    @Volatile var lastFrameAt = 0L
        private set

    fun submit(jpeg: ByteArray, width: Int, height: Int) {
        frameWidth = width
        frameHeight = height
        lastFrameAt = System.currentTimeMillis()
        frames.incrementAndGet()
        synchronized(lock) {
            latest = jpeg
            version += 1
            lock.notifyAll()
        }
    }

    @Volatile var statusProvider: (() -> String)? = null
    @Volatile var rawStats: String = ""
    @Volatile var cameraSwitch: ((String) -> Unit)? = null
    @Volatile var markSink: ((String) -> Boolean)? = null
    @Volatile var latestMark: String = ""

    fun clientCount(): Int = clients.get()

    fun shutdown() {
        running = false
        synchronized(lock) { lock.notifyAll() }
        runCatching { serverSocket?.close() }
    }

    override fun run() {
        val ss = try {
            ServerSocket(port)
        } catch (e: Exception) {
            return
        }
        serverSocket = ss
        while (running) {
            val client = try {
                ss.accept()
            } catch (e: Exception) {
                break
            }
            Thread { handle(client) }.apply { isDaemon = true }.start()
        }
    }

    private fun handle(socket: Socket) {
        try {
            socket.soTimeout = 5000
            val reader = socket.getInputStream().bufferedReader()
            val requestLine = reader.readLine() ?: run { socket.close(); return }
            var contentLength = 0
            while (true) {
                val line = reader.readLine() ?: break
                if (line.isEmpty()) break
                if (line.lowercase().startsWith("content-length:")) {
                    contentLength = line.substringAfter(':').trim().toIntOrNull() ?: 0
                }
            }
            val raw = requestLine.split(" ").getOrNull(1) ?: "/"
            val path = raw.substringBefore('?')
            val query = raw.substringAfter('?', "")
            when {
                path.startsWith("/mark") -> {
                    if (requestLine.startsWith("POST")) {
                        val body = if (contentLength > 0) {
                            val buf = CharArray(contentLength)
                            reader.read(buf)
                            String(buf)
                        } else ""
                        latestMark = body
                        val handled = markSink?.invoke(body) ?: false
                        serveText(socket, if (handled) "ok" else "ignored")
                    } else {
                        serveText(socket, latestMark.ifEmpty { "no mark yet" })
                    }
                }
                path.startsWith("/camera") -> {
                    val side = query.split("&").firstOrNull { it.startsWith("side=") }
                        ?.substringAfter('=') ?: "back"
                    cameraSwitch?.invoke(side)
                    serveText(socket, "camera -> $side")
                }
                path.startsWith("/stream") || path.contains("action=stream") -> serveStream(socket)
                path.startsWith("/photo.jpg") -> servePhoto(socket)
                path.startsWith("/status") -> serveText(socket, statusProvider?.invoke() ?: "")
                path.startsWith("/info") -> serveJson(socket)
                else -> servePage(socket)
            }
        } catch (_: Exception) {
            // 客户端断开属于正常情况
        } finally {
            runCatching { socket.close() }
        }
    }

    private fun serveStream(socket: Socket) {
        val out = socket.getOutputStream()
        out.write(
            ("HTTP/1.1 200 OK\r\n" +
                "Content-Type: multipart/x-mixed-replace; boundary=frame\r\n" +
                "Cache-Control: no-cache\r\n" +
                "Pragma: no-cache\r\n" +
                "Connection: close\r\n\r\n").toByteArray()
        )
        out.flush()
        clients.incrementAndGet()
        try {
            var seen = -1L
            while (running) {
                val (v, data) = awaitFrame(seen)
                if (!running) break
                if (v == seen) continue
                seen = v
                val frame = data ?: continue
                out.write(
                    ("--frame\r\nContent-Type: image/jpeg\r\n" +
                        "Content-Length: ${frame.size}\r\n\r\n").toByteArray()
                )
                out.write(frame)
                out.write("\r\n".toByteArray())
                out.flush()
            }
        } finally {
            clients.decrementAndGet()
        }
    }

    private fun awaitFrame(seen: Long): Pair<Long, ByteArray?> {
        synchronized(lock) {
            while (version == seen && running) {
                try {
                    lock.wait(300)
                } catch (e: InterruptedException) {
                    return seen to null
                }
            }
            return version to latest
        }
    }

    private fun servePhoto(socket: Socket) {
        val frame = synchronized(lock) { latest }
        if (frame == null) {
            socket.getOutputStream().write("HTTP/1.1 503 No Frame\r\n\r\n".toByteArray())
            return
        }
        val out = socket.getOutputStream()
        out.write(
            ("HTTP/1.1 200 OK\r\nContent-Type: image/jpeg\r\n" +
                "Content-Length: ${frame.size}\r\n\r\n").toByteArray()
        )
        out.write(frame)
        out.flush()
    }

    private fun serveText(socket: Socket, text: String) {
        val bytes = text.toByteArray()
        val out = socket.getOutputStream()
        out.write(
            ("HTTP/1.1 200 OK\r\nContent-Type: text/plain; charset=utf-8\r\n" +
                "Content-Length: ${bytes.size}\r\n\r\n").toByteArray()
        )
        out.write(bytes)
        out.flush()
    }

    private fun serveJson(socket: Socket) {
        val body = """{"port":$port,"width":$frameWidth,"height":$frameHeight,""" +
            """"frames":${frames.get()},"clients":${clients.get()},""" +
            """"rawStats":"$rawStats","streamUrl":"/stream"}"""
        val out = socket.getOutputStream()
        out.write(
            ("HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n" +
                "Content-Length: ${body.toByteArray().size}\r\n\r\n$body").toByteArray()
        )
        out.flush()
    }

    private fun servePage(socket: Socket) {
        val body = """
            <!doctype html><meta charset="utf-8"><title>VOG 采集端</title>
            <style>body{background:#000;color:#83C9F4;font:14px -apple-system,sans-serif;margin:0}
            img{width:100%;display:block}a{color:#70DEA7}</style>
            <img src="/stream"><p>电脑端读取地址：<a href="/stream">/stream</a> · <a href="/info">/info</a></p>
        """.trimIndent()
        val bytes = body.toByteArray()
        val out = socket.getOutputStream()
        out.write(
            ("HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\n" +
                "Content-Length: ${bytes.size}\r\n\r\n").toByteArray()
        )
        out.write(bytes)
        out.flush()
    }
}
