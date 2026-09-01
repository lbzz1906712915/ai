package com.lbzz.harness

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.os.IBinder
import android.os.PowerManager
import android.util.Log
import androidx.core.app.NotificationCompat

/**
 * 保活前台服务：只在有会话正在跑的时候挂着，让进程不被系统冻结或回收，
 * 网页里那条 WebSocket 才能继续收推送、跑完才能按时响铃震动。
 * 空闲下来就自己停掉，不常驻通知。
 */
class ShellKeepAliveService : Service() {

    private var wake: PowerManager.WakeLock? = null

    override fun onCreate() {
        super.onCreate()
        val nm = getSystemService(NotificationManager::class.java)
        if (nm.getNotificationChannel(CHANNEL) == null) {
            nm.createNotificationChannel(
                NotificationChannel(CHANNEL, "任务运行中", NotificationManager.IMPORTANCE_LOW).apply {
                    description = "有会话在跑时保持应用存活，跑完即停"
                    enableVibration(false)
                    setSound(null, null)
                },
            )
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val count = (intent?.getIntExtra(EXTRA_COUNT, 1) ?: 1).coerceAtLeast(1)
        val open = PendingIntent.getActivity(
            this, 0,
            Intent(this, MainActivity::class.java)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val text = if (count == 1) "有 1 个任务正在运行" else "有 $count 个任务正在运行"
        val notification = NotificationCompat.Builder(this, CHANNEL)
            .setSmallIcon(R.drawable.ic_launcher)
            .setContentTitle("Harness 待命中")
            .setContentText(text)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setSilent(true)
            .setContentIntent(open)
            .build()
        startForeground(NOTIFICATION_ID, notification)
        holdWake()
        return START_STICKY
    }

    /**
     * 熄屏后 CPU 会进睡，网页里那条推送流就读不动，完成帧要拖到亮屏才处理。
     * 任务跑着的时候握一把部分唤醒锁：只顶住 CPU，屏幕照常熄灭；带 6 小时上限，漏放也不会一直耗电。
     */
    private fun holdWake() {
        if (wake?.isHeld == true) return
        val pm = getSystemService(Context.POWER_SERVICE) as PowerManager
        wake = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "Harness:keep-alive").apply {
            setReferenceCounted(false)
            acquire(6 * 60 * 60 * 1000L)
        }
        Log.d("HarnessOpen", "wakelock held")
    }

    override fun onDestroy() {
        wake?.let { if (it.isHeld) it.release() }
        wake = null
        Log.d("HarnessOpen", "wakelock released")
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    companion object {
        private const val CHANNEL = "dsh-keep-alive"
        private const val NOTIFICATION_ID = 41
        const val EXTRA_COUNT = "count"

        /** 有任务在跑就挂上保活，全跑完就撤掉。 */
        fun update(context: Context, count: Int) {
            val intent = Intent(context, ShellKeepAliveService::class.java).putExtra(EXTRA_COUNT, count)
            if (count > 0) {
                context.startForegroundService(intent)
            } else {
                context.stopService(intent)
            }
        }
    }
}
