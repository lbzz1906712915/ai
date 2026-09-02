package com.lbzz.harness

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.media.RingtoneManager
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat

/**
 * 任务提醒的统一出口：全程只挂一条通知，新的提醒并进去，
 * 标题报数量，正文只留最新一条；声音和震动由通知渠道交给系统放。
 */
object ShellNotify {

    const val CHANNEL_DONE = "dsh-done-v3"

    // 渠道建好之后声音、震动就改不动了，只能换编号重建；旧的直接删掉。
    private val LEGACY_CHANNELS = listOf("dsh-done", "dsh-ask", "dsh-ask-v2", "dsh-done-v2")
    private const val NOTIFY_ID = 42
    private const val TAG = "HarnessOpen"
    private val PATTERN_DONE = longArrayOf(0, 220, 120, 220)

    /**
     * 熄屏时系统一律不弹横幅，只按渠道设置放音、震动、亮锁屏，所以声音和震动必须挂在渠道上。
     * 之前是自己用 RingtoneManager 放音：实测小米熄屏那条通知（16:09:46）取铃声地址直接
     * NullPointerException，通知发出去了却毫无动静；交给系统放才跟得住省电和勿扰。
     */
    fun ensureChannels(context: Context) {
        val manager = context.getSystemService(NotificationManager::class.java)
        LEGACY_CHANNELS.forEach { manager.deleteNotificationChannel(it) }
        val channel = NotificationChannel(
            CHANNEL_DONE, "任务完成", NotificationManager.IMPORTANCE_HIGH,
        ).apply {
            description = "会话跑完或等你回应时提醒；熄屏时靠声音和震动"
            setSound(RingtoneManager.getDefaultUri(RingtoneManager.TYPE_NOTIFICATION), null)
            enableVibration(true)
            @Suppress("DEPRECATION")
            setVibrationPattern(PATTERN_DONE)
            lockscreenVisibility = Notification.VISIBILITY_PUBLIC
        }
        manager.createNotificationChannel(channel)
    }

    private val doneSessions = LinkedHashSet<String>()
    private var askCount = 0
    private var anon = 0
    private var latest = ""
    private var latestSessionId = ""
    private var lastContext: Context? = null

    fun post(context: Context, kind: String, title: String, body: String, sessionId: String = "") {
        ensureChannels(context)
        lastContext = context.applicationContext
        if (kind == "ask") askCount++
        else doneSessions.add(if (sessionId.isNotEmpty()) sessionId else "anon-" + (++anon))
        latest = body
        if (sessionId.isNotEmpty()) latestSessionId = sessionId
        buildAndPost(context, alert = true)
    }

    /** 会话又跑起来了：之前替它报的「已完成」是轮次边界误报，从计数里撤掉；全撤光就把通知收走。 */
    fun retractDone(context: Context, sessionId: String) {
        if (sessionId.isEmpty() || !doneSessions.remove(sessionId)) return
        if (doneSessions.isEmpty() && askCount == 0) {
            latest = ""
            latestSessionId = ""
            NotificationManagerCompat.from(context).cancel(NOTIFY_ID)
            Log.d(TAG, "retract done $sessionId: 通知已撤")
            return
        }
        // 还剩别的：只刷新计数，不再响。
        (lastContext ?: context).let { buildAndPost(it, alert = false) }
        Log.d(TAG, "retract done $sessionId: 剩已完成 ${doneSessions.size} 个")
    }

    private fun buildAndPost(context: Context, alert: Boolean) {
        val open = Intent(context, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
            .putExtra(MainActivity.EXTRA_JUMP_SESSION, latestSessionId)
        val pending = PendingIntent.getActivity(
            context, NOTIFY_ID, open,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val notification = NotificationCompat.Builder(context, CHANNEL_DONE)
            .setSmallIcon(R.drawable.ic_launcher)
            .setContentTitle(headline())
            .setContentText(latest)
            .setStyle(NotificationCompat.BigTextStyle().bigText(latest))
            .setNumber(doneSessions.size + askCount)
            .setAutoCancel(true)
            .setOnlyAlertOnce(!alert)
            .setVisibility(Notification.VISIBILITY_PUBLIC)
            .setContentIntent(pending)
            .build()
        try {
            // 编号固定，所以永远只有这一条，新的直接盖上去。
            NotificationManagerCompat.from(context).notify(NOTIFY_ID, notification)
        } catch (e: SecurityException) {
            Log.d(TAG, "通知未授权：${e.message}")
        }
    }

    private fun headline(): String = when {
        doneSessions.isNotEmpty() && askCount > 0 -> "已完成 ${doneSessions.size} 个 · 等你回应 $askCount 个"
        askCount > 0 -> "等你回应 $askCount 个"
        else -> "已完成 ${doneSessions.size} 个任务"
    }

    /** 打开 App 就算看过了：数量清零、这条通知撤掉。 */
    fun resetOnOpen(context: Context) {
        if (doneSessions.isEmpty() && askCount == 0) return
        doneSessions.clear(); askCount = 0; latest = ""; latestSessionId = ""
        NotificationManagerCompat.from(context).cancel(NOTIFY_ID)
    }
}
