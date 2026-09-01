package com.lbzz.harness

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.media.AudioManager
import android.media.RingtoneManager
import android.os.Build
import android.os.VibrationEffect
import android.os.Vibrator
import android.os.VibratorManager
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat

/**
 * 任务提醒的统一出口：全程只挂一条通知，新的提醒并进去，
 * 标题报数量，正文只留最新一条；声音和震动按系统铃声档位自己发。
 */
object ShellNotify {

    const val CHANNEL_DONE = "dsh-done-v2"

    // 渠道一旦建好，声音就改不动了，只能换编号重建；旧的直接删掉。
    private val LEGACY_CHANNELS = listOf("dsh-done", "dsh-ask", "dsh-ask-v2")
    private const val NOTIFY_ID = 42
    private const val TAG = "HarnessOpen"
    private val PATTERN_DONE = longArrayOf(0, 220, 120, 220)
    private val PATTERN_ASK = longArrayOf(0, 380, 160, 380, 160, 380)

    /**
     * 渠道只负责横幅和落不落地，声音与震动由下面按系统铃声档位自己发一次。
     * 安卓 10 之后渠道上的震动参数已被忽略，声音交给渠道又常被厂商 ROM 掐掉，
     * 自己放音反而能跟着「响铃 / 仅震动 / 静音」走。
     */
    fun ensureChannels(context: Context) {
        val manager = context.getSystemService(NotificationManager::class.java)
        LEGACY_CHANNELS.forEach { manager.deleteNotificationChannel(it) }
        val channels = listOf(
            NotificationChannel(CHANNEL_DONE, "任务完成", NotificationManager.IMPORTANCE_HIGH).apply {
                description = "会话跑完时弹横幅，声音和震动跟随系统铃声档位"
                setSound(null, null); enableVibration(false)
            },
        )
        manager.createNotificationChannels(channels)
    }

    private var doneCount = 0
    private var askCount = 0
    private var latest = ""

    fun post(context: Context, kind: String, title: String, body: String) {
        ensureChannels(context)
        if (kind == "ask") askCount++ else doneCount++
        latest = body
        val open = Intent(context, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
        val pending = PendingIntent.getActivity(
            context, NOTIFY_ID, open,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val notification = NotificationCompat.Builder(context, CHANNEL_DONE)
            .setSmallIcon(R.drawable.ic_launcher)
            .setContentTitle(headline())
            .setContentText(latest)
            .setStyle(NotificationCompat.BigTextStyle().bigText(latest))
            .setNumber(doneCount + askCount)
            .setAutoCancel(true)
            .setContentIntent(pending)
            .build()
        try {
            // 编号固定，所以永远只有这一条，新的直接盖上去。
            NotificationManagerCompat.from(context).notify(NOTIFY_ID, notification)
        } catch (e: SecurityException) {
            Log.d(TAG, "通知未授权：${e.message}")
        }
        alert(context, if (kind == "ask") PATTERN_ASK else PATTERN_DONE)
    }

    private fun headline(): String = when {
        doneCount > 0 && askCount > 0 -> "已完成 $doneCount 个 · 等你回应 $askCount 个"
        askCount > 0 -> "等你回应 $askCount 个"
        else -> "已完成 $doneCount 个任务"
    }

    /** 打开 App 就算看过了：数量清零、这条通知撤掉。 */
    fun resetOnOpen(context: Context) {
        if (doneCount + askCount == 0) return
        doneCount = 0; askCount = 0; latest = ""
        NotificationManagerCompat.from(context).cancel(NOTIFY_ID)
    }

    /** 按系统铃声档位提醒：响铃档放音加震动，仅震动档只震，静音档什么都不发。 */
    private fun alert(context: Context, pattern: LongArray) {
        val am = context.getSystemService(AudioManager::class.java)
        when (am?.ringerMode) {
            AudioManager.RINGER_MODE_NORMAL -> {
                playTone(context)
                buzz(context, pattern)
            }
            AudioManager.RINGER_MODE_VIBRATE -> buzz(context, pattern)
            else -> Unit
        }
    }

    private fun playTone(context: Context) {
        try {
            val tone = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_NOTIFICATION)
            RingtoneManager.getRingtone(context.applicationContext, tone)?.play()
        } catch (e: Exception) {
            Log.d(TAG, "放音失败：${e.message}")
        }
    }

    fun buzz(context: Context, pattern: LongArray) {
        val vibrator = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            (context.getSystemService(Context.VIBRATOR_MANAGER_SERVICE) as? VibratorManager)?.defaultVibrator
        } else {
            @Suppress("DEPRECATION")
            context.getSystemService(Context.VIBRATOR_SERVICE) as? Vibrator
        } ?: return
        if (vibrator.hasVibrator()) {
            vibrator.vibrate(VibrationEffect.createWaveform(pattern, -1))
        }
    }
}
