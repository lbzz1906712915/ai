package com.lbzz.servicemanager

import android.animation.ValueAnimator
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.ServiceConnection
import android.content.pm.PackageManager
import android.net.Uri
import android.app.Dialog
import android.app.AlertDialog
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import androidx.core.app.NotificationCompat
import android.os.Build
import android.os.Bundle
import android.os.IBinder
import android.os.ParcelFileDescriptor
import android.graphics.Bitmap
import android.graphics.Color
import android.content.res.ColorStateList
import android.graphics.pdf.PdfRenderer
import android.media.MediaPlayer
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import androidx.media3.common.MediaItem
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.datasource.DefaultHttpDataSource
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import android.util.Base64
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.provider.OpenableColumns
import android.text.Editable
import android.text.SpannableStringBuilder
import android.text.Spanned
import android.text.TextWatcher
import android.text.style.ForegroundColorSpan
import android.text.style.RelativeSizeSpan
import android.text.style.StyleSpan
import android.os.SystemClock
import android.text.style.TypefaceSpan
import android.view.inputmethod.InputMethodManager
import android.webkit.WebView
import android.webkit.WebViewClient
import android.view.LayoutInflater
import android.view.MotionEvent
import android.view.View
import android.view.ViewConfiguration
import android.view.ViewGroup
import android.view.Gravity
import android.view.WindowManager
import android.view.ViewTreeObserver
import android.view.animation.DecelerateInterpolator
import android.view.animation.LinearInterpolator
import android.view.animation.OvershootInterpolator
import android.widget.*
import androidx.activity.ComponentActivity
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.content.ContextCompat
import androidx.viewpager2.widget.ViewPager2
import androidx.recyclerview.widget.RecyclerView
import androidx.recyclerview.widget.LinearLayoutManager
import android.view.inputmethod.EditorInfo
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import kotlin.math.abs
import java.util.concurrent.TimeUnit
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone

/** 横向滑动后"点按保护窗"的时长（毫秒）：滑动刚发生这段时间里落下的点按一律不认。 */
private const val SWIPE_CLICK_BLOCK_MS = 350L

class MainActivity : FontScaleActivity() {
    // 并发线程池：文件页点目录、隧道页、状态刷新可能同时发请求；单线程队列会让
    // 一个慢请求（如等局域网地址超时）把后面所有点击都堵上。
    // 2026-10-29 改弹性池：重连(120s)、任务运行(130s)、逐句合成(160s)这类长请求会长时间占线程，
    // 固定 4 条曾被占满导致工具清单一直排队显示"正在读取…"；HTTP 全是 IO 等待，弹性池按需扩、空闲 60 秒回收。
    private val executor = Executors.newCachedThreadPool()
    private val controlUrls = listOf("http://192.168.1.65:8888", "http://8.137.213.214:16178")
    private val tunnelBase = "http://8.137.213.214:16178"
    // 连接方式按冷启动优先级选择：先局域网，局域网不可达才用隧道；选定后复用，避免每次请求重复探测。
    @Volatile private var resolvedBase: String? = null
    @Volatile private var lastLanReprobe = 0L
    private val baseReady = CountDownLatch(1)
    private val baseRetryLock = Any()

    /** 局域网优先补测：隧道在身（请求失败/回前台）时重探路由，15 秒去抖防风暴；探通即切回局域网。 */
    private fun reprobeLan() {
        if (System.currentTimeMillis() - lastLanReprobe < 15_000) return
        lastLanReprobe = System.currentTimeMillis()
        probeBase()?.let { resolvedBase = it }
    }

    /** 开屏按优先级选定连接方式：局域网成功时绝不被更快的隧道抢走；局域网失败才试公网。
     *  探活用轻量的 /help（约 1ms）而非 /status（聚合设备要数秒），否则局域网会被自己的读超时误判为连不上。 */
    private fun probeBase(): String? {
        for (base in controlUrls) {
            try {
                val c = URL("$base/help").openConnection() as HttpURLConnection
                c.connectTimeout = 1500; c.readTimeout = 2500
                c.setRequestProperty("X-Android-ID", deviceId())
                if (c.responseCode in 200..299) {
                    c.inputStream.use { it.readBytes() }
                    baseReady.countDown()
                    return base
                }
            } catch (_: Exception) {
                // 局域网失败后继续试隧道；不把失败路由缓存成全局选择。
            }
        }
        baseReady.countDown()
        return null
    }
    /** 首页服务卡：顺序就是这个列表的顺序——Bridge 在 Practice 上方（2026-10-30 用户定）。
     *  隧道不占卡片（首页另有「常驻入口」卡），只计入运行数。 */
    private val fixed = listOf(Triple("bridge", "Bridge", 8897), Triple("practice", "Practice", 19531), Triple("tunnel", "隧道", 10585), Triple("websearch", "联网搜索", 18893))
    private lateinit var message: TextView
    private lateinit var list: LinearLayout
    private lateinit var servicesLoading: View
    /** 首页是否分了三栏（宽平板）：分栏后栏内可用宽度只剩屏宽 1/3，栏内卡片按 1/3 宽算列数。 */
    private var homeThreeCol = false
    /** 首页 Mac 指标下方的模型入口长条（显示当前模型与分组）。 */
    private var modelEntry: View? = null
    private lateinit var pager: ViewPager2
    private lateinit var overlay: SwipeOverlay
    /** 手势方向锁：这一下是否判给纵向（纵向时 pager 横滑要关，否则下拉刷新被抢走） */
    private var verticalGesture = false
    /** pager 两页：0＝AI 聊天页（启动落这里，在左），1＝首页（服务 + 工具，在右）。
     *  顺序跟用户 2026-10-30 定的口径一致：聊天页在功能页左侧，
     *  于是在功能页/子页面向右滑＝回聊天页。 */
    private val IDX_CHAT = 0
    private val IDX_HOME = 1
    /** 浮在 pager 之上的一层子页面：页面视图 + 身份 + 退场要做的清理。 */
    private class Overlay(val view: View, val name: String, val onLeave: (() -> Unit)? = null)
    /** 子页面栈，栈顶就是用户当前看到的页；"返回"永远只退一层，回到它的父页。 */
    private val overlays = ArrayList<Overlay>()
    /** 子页面里向左滑到了聊天页：栈没拆，只是把浮层挪出屏外；点返回才放回来。 */
    private var chatOverStack = false
    /** 栈底那层子页面下面垫着的 pager 页：滑到聊天页再返回时回到它。 */
    private var stackBasePage = IDX_HOME
    /** 横向滑动刚发生的时刻：这之后落下的点按一律作废（滑动与点按隔离，滑动不带着点击走）。 */
    private var swipeLockUntil = 0L
    private var pageName = ""
    // pager 两个主页面的身份，页面切换回调与子页面归属共用这一份
    private val pageNames = arrayOf("chat", "services")

    /** 设备卡状态（守护 /status devices[] 的本地镜像）；busy/self 一律以守护判定为准，这里的清单只做首帧占位。 */
    private data class DeviceCardState(
        val key: String, val name: String, val token: String,
        val busy: Boolean, val self: Boolean, val discovered: Boolean? = null, val metrics: String = "",
        val statusText: String = "", val hint: String = "",
    )
    private val serviceRows = HashMap<String, View>()   // id → 服务行卡（隧道等需要在数据到位后重画详情）
    private val serviceRowDetail = HashMap<String, String>()   // id → 最近一次快照的详情文案
    private var tunnelOverview: JSONObject? = null   // /api/v1/tunnel/overview 最近一次成功回包
    // Mac 指标卡不再定时轮询 /status（2026-10-25 用户点名轮询太频繁）：
    // 进页/下拉刷新时随整页走一次，平时要点指标卡右上角「刷新」手动拉。

    private var deviceStates = listOf(
        DeviceCardState("mac", "我的 Mac", "", busy = false, self = false, metrics = "正在读取监控指标…"),
        DeviceCardState("tablet", "Xiaomi Pad 7", "6b8f0f5ac0c7c504", busy = false, self = false, discovered = null, statusText = "正在读取设备状态…"),
        DeviceCardState("phone", "Redmi K80 Ultra", "7a5162abc530f941", busy = false, self = false, discovered = null, statusText = "正在读取设备状态…"),
    )

    /** 自动拉起总开关：真相在守护侧持久化（/status.autoRelaunch），null=还没读到（呼吸加载态）；开启时服务卡隐藏启停按钮。 */
    @Volatile private var autoRelaunch: Boolean? = null
    private var daemonSlot: LinearLayout? = null
    private var autoRelaunchBusy = false
    private var autoRelaunchSwitch: Switch? = null
    private var autoRelaunchDetail: TextView? = null

    // ---- 接口翻译词典：真相源在守护 /help 的 dict 字段，这里只缓存；拉不到就原样显示 ----
    private var dictPaths: Map<String, String> = emptyMap()
    private var dictSegments: Map<String, String> = emptyMap()
    private var dictSkip: Set<String> = setOf("public", "vendor", "dist", "node_modules")
    private val staticExt = setOf("html","htm","css","js","mjs","map","png","jpg","jpeg","gif","svg","ico","webp","woff","woff2","ttf","txt","json","xml","zst","wasm","mp4")
    // 日志页实时流（SSE）：进页挂一条长连接，守护端推一行显示一行。
    // 代次号防串页：每次进新日志页 gen+1，旧流回包直接丢弃；离开页面 disconnect 断开连接。
    @Volatile private var logStreamConn: HttpURLConnection? = null
    @Volatile private var logStreamGen = 0
    private val logStreamLock = Any()

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        NetAnnouncer.start(applicationContext)  // 设备上线信号：进局域网手套护补连无线调试
        val shell = LayoutInflater.from(this).inflate(R.layout.page_shell, null)
        pager = shell.findViewById(R.id.pager); overlay = shell.findViewById<SwipeOverlay>(R.id.overlay)
        // 手势方向锁（2026-11-05 用户报"下拉还没拉完就触发了左右滑动，下拉刷新失败"）：
        // 判给纵向就把 pager 的横滑关掉，让下拉刷新拿完整条手势；抬手时恢复。
        shell.findViewById<GestureGateLayout>(R.id.gesture_gate).onVerticalIntent = { vertical ->
            verticalGesture = vertical
            overlay.verticalIntent = vertical
            // 方向判给纵向时，直接让 pager 内部的 RecyclerView 不许再拦截触摸：
            // 光靠 isUserInputEnabled 只是不让它起新的拖拽，已经起手的拖拽还会把内容抢走（页面收到 CANCEL）
            (pager.getChildAt(0) as? RecyclerView)?.requestDisallowInterceptTouchEvent(vertical)
            updatePagerInput()
        }
        // 子页面里向右快滑＝直接去聊天页；栈不拆，返回时才回到刚才那层
        overlay.onSwipeRight = { noteSwipe(); openChatOverStack() }
        // 两个主页面全部用真实滑动组件（ViewPager2）：跟手拖动、边界自然停
        pager.adapter = object : RecyclerView.Adapter<RecyclerView.ViewHolder>() {
            override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): RecyclerView.ViewHolder {
                val v = when (viewType) { IDX_HOME -> buildServicesPage(); else -> buildChatPage() }
                // ViewPager2 要求每页严格 match_parent：null 父布局 inflate 出来的视图没有布局参数，会被当作 wrap_content 而崩溃
                v.layoutParams = ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
                return object : RecyclerView.ViewHolder(v) {}
            }
            override fun getItemViewType(position: Int) = position
            override fun getItemCount() = 2
            override fun onBindViewHolder(holder: RecyclerView.ViewHolder, position: Int) {}
            override fun onViewAttachedToWindow(holder: RecyclerView.ViewHolder) {
                // 聊天页挂上时才拉会话；首页无副作用
            }
        }
        pager.registerOnPageChangeCallback(object : ViewPager2.OnPageChangeCallback() {
            override fun onPageScrolled(position: Int, positionOffset: Float, offsetPx: Int) {}
            override fun onPageScrollStateChanged(state: Int) {
                // 用户手指正在拖页面（不是代码切页）：滑动刚发生，落下的点按一律作废
                if (state == ViewPager2.SCROLL_STATE_DRAGGING) noteSwipe()
            }
            override fun onPageSelected(position: Int) {
                if (chatOverStack) {
                    // 从聊天页滑回底下那页：把刚才那层子页面放回来（栈一直没拆）
                    if (position == stackBasePage) restoreStackFromChat()
                    return
                }
                if (overlays.isNotEmpty()) return  // 有子页面浮在上面时，页面命名由栈自己负责
                pageName = pageNames[position]
                when (position) {
                    // 落在首页就刷一遍状态（行情轮询随卡片一起退役，2026-11-13）
                    IDX_HOME -> if (::message.isInitialized) refresh()
                    // 落在聊天页就重拉一次会话清单（2026-11-11 用户定）：压缩百分比/水位
                    // 读的是这份清单，切页进来不重拉会拿旧值糊菜单
                    IDX_CHAT -> chatRefreshSessions?.invoke()
                }
            }
        })
        setContentView(shell)
        // 进 App 直接落在聊天页；向右滑出首页（首页含工具段），向左滑回聊天
        pager.setCurrentItem(IDX_CHAT, false)
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                // 首页顺序编辑态：返回＝先退出编辑（顺序已存），不要把整个 App 退掉
                if (homeEditing) { exitHomeEdit(); return }
                // 子页面里滑到了聊天页：返回＝回到刚才那层子页面（栈还在）
                if (chatOverStack) { restoreStackFromChat(); return }
                // H5 页全屏：返回＝先退出全屏（2026-11-11 用户定），再退一次才回父页
                if (h5Fullscreen && h5FullscreenExit != null) { h5FullscreenExit?.invoke(); return }
                // 浏览器页：返回＝先网页后退（用户 2026-11-13 定），退到头才退出本页
                if (pageName == "browser") {
                    val w = browserWeb
                    if (w != null && w.canGoBack()) { w.goBack(); return }
                }
                // 返回只有一个含义：回父页。有子页面浮着就先退一层（文件页正多选时先收选择态，不算一层），
                // 栈空了才退回首页；首页是根，再退才退出应用。
                if (overlays.isNotEmpty()) {
                    if (pageName == "files" && fileSelectMode) clearSelection() else popOverlay()
                    return
                }
                if (pager.currentItem != IDX_HOME) goTab(IDX_HOME) else finish()
            }
        })
        pageName = "chat"
        // 连接方式判定：冷启动只在这里做一次（并发探测局域网/公网，先回 200 的赢），
        // 之后全部请求直连选定地址、零判断；探测完成前的请求会在 executor 队列自然排队。
        executor.execute { resolvedBase = probeBase() }
        // 工具清单先拉起来：首页晚建也能直接拿到数据，不必先看见"正在读取工具清单…"再等刷新
        loadTools()
        // 等 pager 首次布局、服务页视图真正建好（message 初始化）后再拉状态；顺手拉翻译词典
        pager.post { if (::message.isInitialized) { refresh(); loadDict() } }
        handleOpenIntent(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent); setIntent(intent); handleOpenIntent(intent)
    }

    /** 从 Harness 壳跳过来：直接落到该文件所在目录并打开阅读器。 */
    private fun handleOpenIntent(intent: Intent?) {
        // 系统文件器/图库"分享到 AI"：收 SEND / SEND_MULTIPLE 流。注意这里只负责收与传，界面不动（分享是异步后台行为）
        val shareAction = intent?.action
        if (shareAction == Intent.ACTION_SEND || shareAction == Intent.ACTION_SEND_MULTIPLE) {
            handleSendIntent(intent!!); return
        }
        // AI 提问通知点进来（2026-11-08"提问不弹"修复配套）：记下目标会话，聊天页下一次
        // 会话清单落地时优先落它（selectSession 是页面局部 lambda，这里直接够不着）
        val targetSession = intent?.getStringExtra(EXTRA_OPEN_SESSION)?.trim().orEmpty()
        if (targetSession.isNotEmpty()) {
            pendingOpenSession = targetSession
            if (chatOverStack) restoreStackFromChat()
            goTab(IDX_CHAT)
            return
        }
        val raw = intent?.getStringExtra("path")?.trim()?.takeIf { it.isNotEmpty() } ?: return
        filePath = raw.substringBeforeLast('/')
        showFiles()
        openFile(raw, raw.substringAfterLast('/'))
    }

    // ---- AI 提问弹窗（2026-11-08"提问不弹"修复）----
    // 以前 question.asked 只在"正开着那个会话"时画卡，别处一律丢弃且无任何提醒，
    // 错过（会话不在前台、SSE 断开重连、APP 重启）后问题永远不可见、会话永远等答案。
    // 现在：非当前会话的提问弹系统通知，点了直达该会话；答完随 question_closed 事件撤走。
    private val QUESTION_NOTIF_CHANNEL = "chat_question_pending"
    private val EXTRA_OPEN_SESSION = "open_session"
    /** 提醒去重台账（requestID → 本次进程已弹过）：快照 15 秒一班重发，别把同一问题刷成连环通知。 */
    private val pendingNotified = HashSet<String>()
    /** 通知点进来要打开的会话 id：聊天页首读落地时优先落它（selectSession 是页面局部 lambda，外面够不着）。 */
    private var pendingOpenSession: String? = null
    private var notifPermAsked = false
    private val notifPermLauncher = registerForActivityResult(ActivityResultContracts.RequestPermission()) { }

    /** 聊天加号上传（2026-11-10）：两个选择器的落点都汇到 onChatPicked——
     *  launch 必须在活动注册期完成，而聊天页是构造期才建的，所以注册挂在这里、sink 由页面填。 */
    private var chatAttachSink: ((Uri, Boolean) -> Unit)? = null
    private val chatImagePick = registerForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri ->
        if (uri != null) chatAttachSink?.invoke(uri, true)
    }
    private val chatDocPick = registerForActivityResult(ActivityResultContracts.GetContent()) { uri ->
        if (uri != null) chatAttachSink?.invoke(uri, false)
    }
    private fun pickChatImage() {
        chatImagePick.launch(androidx.activity.result.PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly))
    }
    private fun pickChatDoc() { chatDocPick.launch("*/*") }

    /** 附件选择器回的 Uri 是临时的，不能直接给 uploadFileToGuard（它要可定位 File）：
     *  先拉一份进本机缓存目录，重编码图片（HEIC 等引擎不收的格式一律落成 JPEG），再流式上传守护。 */
    private fun prepareChatAttach(uri: Uri, image: Boolean, mime: String?, done: (java.io.File?, String?, Boolean) -> Unit) {
        executor.execute {
            try {
                val cr = contentResolver
                val type = mime ?: cr.getType(uri)
                val display = queryDisplayName(uri)
                    ?: uri.lastPathSegment?.substringAfterLast('/')?.takeIf { it.isNotBlank() }
                    ?: "附件"
                val supportedImage = type?.startsWith("image/") == true &&
                        type in setOf("image/jpeg", "image/png", "image/gif", "image/webp")
                val looksImage = image || type?.startsWith("image/") == true
                val stamp = java.text.SimpleDateFormat("HHmmssSSS", java.util.Locale.US).format(java.util.Date())
                val out: java.io.File
                if (looksImage && !supportedImage) {
                    // HEIC/AVIF 这类引擎看不见的图：解码后重编码 JPEG（引擎只认 JPEG/PNG/GIF/WebP）
                    val opts = android.graphics.BitmapFactory.Options().apply { inJustDecodeBounds = true }
                    cr.openInputStream(uri)?.use { android.graphics.BitmapFactory.decodeStream(it, null, opts) }
                    var sample = 1
                    while (opts.outWidth / sample > 2000 || opts.outHeight / sample > 2000) sample *= 2
                    val bmp = cr.openInputStream(uri)?.use { ins ->
                        val opts2 = android.graphics.BitmapFactory.Options().apply { inSampleSize = sample }
                        android.graphics.BitmapFactory.decodeStream(ins, null, opts2)
                    } ?: throw IllegalStateException("这张图解码不了")
                    out = java.io.File(cacheDir, "attach-$stamp.jpg")
                    out.outputStream().use { o ->
                        bmp.compress(android.graphics.Bitmap.CompressFormat.JPEG, 92, o)
                        bmp.recycle()
                    }
                } else {
                    out = java.io.File(cacheDir, "attach-$stamp-$display")
                    cr.openInputStream(uri)?.use { ins -> out.outputStream().use { o -> ins.copyTo(o) } }
                        ?: throw IllegalStateException("读不到这个文件")
                }
                runOnUiThread { done(out, display, looksImage) }
            } catch (e: Exception) {
                runOnUiThread { done(null, e.message ?: "读取失败", false) }
            }
        }
    }

    private fun notifyQuestionPending(sid: String, rid: String, qs: JSONArray) {
        if (Build.VERSION.SDK_INT >= 33 && ContextCompat.checkSelfPermission(
                this, android.Manifest.permission.POST_NOTIFICATIONS
            ) != android.content.pm.PackageManager.PERMISSION_GRANTED) {
            // Android 13+ 没权限就先请求一次；拿到后下一班快照（≤15 秒）自然补发，不做二次投递
            if (!notifPermAsked) {
                notifPermAsked = true
                notifPermLauncher.launch(android.Manifest.permission.POST_NOTIFICATIONS)
            }
            return
        }
        if (Build.VERSION.SDK_INT >= 26) {
            val nm = getSystemService(NotificationManager::class.java) ?: return
            if (nm.getNotificationChannel(QUESTION_NOTIF_CHANNEL) == null) {
                nm.createNotificationChannel(NotificationChannel(
                    QUESTION_NOTIF_CHANNEL, "AI 提问待回答",
                    NotificationManager.IMPORTANCE_HIGH).apply {
                    description = "AI 在某个会话里等你回答时的提醒"
                })
            }
        }
        if (!pendingNotified.add(rid)) return
        val first = qs.optJSONObject(0)?.optString("question").orEmpty().ifBlank { "AI 在等你回答" }
        val total = qs.length()
        val open = Intent(this, MainActivity::class.java)
            .putExtra(EXTRA_OPEN_SESSION, sid)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
        val pi = PendingIntent.getActivity(
            this, rid.hashCode(), open,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        val n = NotificationCompat.Builder(this, QUESTION_NOTIF_CHANNEL)
            .setSmallIcon(R.drawable.ic_brain)
            .setContentTitle("AI 提问待回答")
            .setContentText(if (total > 1) "共 $total 个问题：$first" else first)
            .setStyle(NotificationCompat.BigTextStyle().bigText(first))
            .setContentIntent(pi)
            .setAutoCancel(true)
            .build()
        runCatching { getSystemService(NotificationManager::class.java)?.notify(rid.hashCode(), n) }
    }

    /** 系统分享到 AI（SEND / SEND_MULTIPLE + EXTRA_STREAM）：文件先落缓存，再按原始字节流传给守护。
     *  守护把文件存进电脑 ~/AI/.tmp/（AI 资产临时区）。通道与其余请求一致：
     *  局域网优先，连不上自动用隧道。多选分享（相册/文件器选多个）走 SEND_MULTIPLE，
     *  这里按列表逐个传，纯文本分享不接（如实说明，不给假恢复入口）。 */
    private fun handleSendIntent(intent: Intent) {
        val uris: List<Uri> = if (intent.action == Intent.ACTION_SEND_MULTIPLE) {
            val list = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU)
                intent.getParcelableArrayListExtra(Intent.EXTRA_STREAM, Uri::class.java)
            else @Suppress("DEPRECATION") intent.getParcelableArrayListExtra<Uri>(Intent.EXTRA_STREAM)
            list ?: emptyList()
        } else {
            listOfNotNull(if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU)
                intent.getParcelableExtra(Intent.EXTRA_STREAM, Uri::class.java)
            else @Suppress("DEPRECATION") intent.getParcelableExtra<Uri>(Intent.EXTRA_STREAM))
        }
        if (uris.isEmpty()) {
            iconlessToast("该分享没有携带文件，AI 只接收文件分享",Toast.LENGTH_LONG)
            return
        }
        iconlessToast(if (uris.size == 1) "收到分享，正在把文件传到电脑…"
        else "收到 ${uris.size} 个文件，正在逐个传到电脑…",Toast.LENGTH_SHORT)
        executor.execute {
            val type = intent.type ?: "bin"
            val okPaths = java.util.Collections.synchronizedList(ArrayList<String>())
            val doneCount = java.util.concurrent.atomic.AtomicInteger(0)
            val firstErr = java.util.concurrent.atomic.AtomicReference<String?>(null)
            val total = uris.size
            // 收齐 total 个结果才 Toast：上传回调在各后台线程，计数与首个错误都走原子类
            fun settle() {
                if (doneCount.incrementAndGet() != total) return
                runOnUiThread {
                    val err = firstErr.get()
                    iconlessToast(when {
                        total == 1 && okPaths.size == 1 -> "已传到电脑：${okPaths[0]}"
                        err == null -> "已传到电脑 $total 个文件"
                        okPaths.isNotEmpty() -> "已传 ${okPaths.size}/$total 个文件，失败：${err ?: "未知错误"}"
                        else -> "传输失败：${err ?: "未知错误"}"
                    },Toast.LENGTH_LONG)
                }
            }
            uris.forEach { stream ->
                // content URI 先流式拷进缓存目录，查不到真实文件名就按 MIME 推断兜底名
                var name = queryDisplayName(stream)
                if (name.isNullOrBlank())
                    name = "share-${System.currentTimeMillis()}.${type.substringAfterLast('/', "bin")}"
                val tmp = java.io.File.createTempFile("share-in-", "-${name}", cacheDir)
                try {
                    contentResolver.openInputStream(stream)?.use { input ->
                        java.io.FileOutputStream(tmp).use { input.copyTo(it, 8192) }
                    } ?: throw Exception("没有可读的文件内容")
                    uploadFileToGuard(tmp, name) { okPath, err ->
                        // 缓存副本传完/传失败都删（上传线程读完才删：这里比 finally 加删更安全）
                        try { tmp.delete() } catch (_: Exception) {}
                        if (okPath != null) okPaths.add(okPath)
                        else firstErr.compareAndSet(null, err)
                        settle()
                    }
                } catch (e: Exception) {
                    try { tmp.delete() } catch (_: Exception) {}
                    firstErr.compareAndSet(null, e.message ?: "未知错误")
                    settle()
                }
            }
        }
    }

    /** content URI 的真实文件名；查不到回 null（由调用方兜底命名）。 */
    private fun queryDisplayName(uri: Uri): String? {
        return try {
            contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
                if (c.moveToFirst() && !c.isNull(0)) c.getString(0)?.takeIf { it.isNotBlank() } else null
            }
        } catch (_: Exception) { null }
    }

    /** 原始字节流上传：POST {base}/api/v1/files/upload?name=<文件名>，回包 ok 后带电脑侧绝对路径。
     *  与 request() 同一套地址基建：探测未出先等，冷启动空转补探一次，隧道兜底失败后回探局域网。
     *  setFixedLengthStreamingMode 让上传边读边发，不把整文件读进内存。 */
    private fun uploadFileToGuard(file: java.io.File, name: String, done: (String?, String?) -> Unit) {
        executor.execute {
            try { baseReady.await(3, TimeUnit.SECONDS) } catch (_: InterruptedException) {}
            var base = resolvedBase
            if (base == null) { synchronized(baseRetryLock) { if (resolvedBase == null) { resolvedBase = probeBase(); baseReady.countDown() }; base = resolvedBase } }
            if (base == null) { done(null, "未连接守护程序"); return@execute }
            try {
                val c = URL("$base/api/v1/files/upload?name=" + enc(name)).openConnection() as HttpURLConnection
                c.requestMethod = "POST"; c.connectTimeout = 2500; c.readTimeout = 120000
                c.doOutput = true
                c.setFixedLengthStreamingMode(file.length())
                c.setRequestProperty("Content-Type", "application/octet-stream")
                c.setRequestProperty("Accept", "application/json")
                c.setRequestProperty("X-Android-ID", deviceId())
                // 流式模式必须先写完正文再取响应码：responseCode 一调就开始冲刷，
                // 先取码会让服务器在等 Content-Length 字节时撞上 EOF（unexpected end of stream）
                c.outputStream.use { out -> file.inputStream().use { it.copyTo(out, 8192) } }
                val code = c.responseCode
                val st = if (code in 200..299) c.inputStream else c.errorStream
                val resp = st?.bufferedReader()?.use { it.readText() }
                if (code in 200..299 && resp != null && JSONObject(resp).optBoolean("ok")) {
                    done(JSONObject(resp).optString("path"), null)
                } else {
                    val msg = try { JSONObject(resp ?: "").optString("message").ifBlank { "HTTP $code" } } catch (_: Exception) { "HTTP $code" }
                    done(null, msg)
                }
            } catch (e: Exception) {
                if (base == tunnelBase) executor.execute { reprobeLan() }
                done(null, e.message ?: "网络错误")
            }
        }
    }

    /**
     * 挂一层子页面（浮在 pager 之上，只从右滑入；入场慢、出场快一档）。
     * 页头那颗 `chip_back`（返回父页，Lucide 左箭头）在这里统一接线到 popOverlay()：
     * 以后新加子页面只要 include 这颗按钮就自动会返回，页面自己不再决定"返回该去哪"。
     */
    private fun mount(o: Overlay) {
        val view = o.view
        view.isClickable = true  // 覆盖页吃掉空白处触摸，防止穿透到下层卡片误跳转
        // 内容区与底栏在壳层里已上下分区：子页面铺满内容区就行，不再猜底栏高度留白
        overlay.addView(view, FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT))
        val shift = if (overlay.width > 0) overlay.width.toFloat() else resources.displayMetrics.widthPixels.toFloat()
        view.translationX = shift
        val prev = overlays.lastOrNull()
        if (prev == null) {
            view.translationX = 0f
        } else {
            view.animate().translationX(0f).setDuration(300).setInterpolator(DecelerateInterpolator(1.3f)).start()
            prev.view.animate().translationX(-shift * 0.25f).setDuration(300).setInterpolator(DecelerateInterpolator(1.3f)).start()  // 父页让位但不清出屏
        }
        view.findViewById<View>(R.id.page_back)?.also { pressScale(it); it.setOnClickListener { popOverlay() } }
        if (overlays.isEmpty()) stackBasePage = pager.currentItem  // 记下栈底垫着的是哪一页
        overlays.add(o)
        updatePagerInput()  // 覆盖页在上层时，别让横滑穿透到下面的 pager
        pageName = o.name
        overlay.allowWebViewSwipe = (o.name == "browser")
        overlay.edgeSwipeOnly = false
    }

    /**
     * 打开一个子页面（浮在 pager 之上）。子页面返回走页头那颗左箭头按钮。
     */
    private fun openPage(name: String, view: View, onLeave: (() -> Unit)? = null) {
        // 之前已经滑到聊天页（浮层让开在屏外）：先把浮层放回来，再叠新页
        if (chatOverStack) restoreStackFromChat()
        val content = if (view.findViewById<View>(R.id.page_back) != null) view else withUnifiedBackBar(view, name)
        mount(Overlay(content, name, onLeave))
    }

    /** 浮层让开/回位的横向位移量：浮层宽度（没布局好时用屏幕宽）。 */
    private fun overlayShift(): Float =
        (if (overlay.width > 0) overlay.width else resources.displayMetrics.widthPixels).toFloat()

    /**
     * 子页面里向右快滑：直接滑到聊天页（聊天页在功能页左侧，往右滑就是回到它）。
     * 子页面栈不拆（层级还在），点返回才回到刚才那层——用户 2026-10-30 定的导航契约。
     */
    private fun openChatOverStack() {
        if (overlays.isEmpty() || chatOverStack) return
        chatOverStack = true
        val shift = overlayShift()
        overlays.forEachIndexed { i, o ->
            o.view.animate().cancel()
            if (i == overlays.lastIndex) {
                // 顶层那页向右滑出屏外；下面几层先藏起来（栈不销毁，返回时原样回来）
                o.view.animate().translationX(shift).setDuration(260)
                    .setInterpolator(DecelerateInterpolator(1.2f)).start()
            } else {
                // 下面几层先藏起来（栈不销毁，返回时原样回来）；位置不动，回来时还是原来的层叠关系
                o.view.visibility = View.INVISIBLE
            }
        }
        // 底层换成聊天页：pager 自己的动画方向就是"内容向右、聊天页从左进"
        if (pager.currentItem != IDX_CHAT) pager.setCurrentItem(IDX_CHAT, true)
        updatePagerInput()  // 浮层已让开，聊天页可以左右滑
        pageName = "chat"
    }

    /** 从聊天页回到刚才那层子页面：浮层原样滑回来，栈不重建。 */
    private fun restoreStackFromChat() {
        if (!chatOverStack) return
        chatOverStack = false
        val shift = overlayShift()
        overlays.forEach { it.view.visibility = View.VISIBLE }
        overlays.lastOrNull()?.view?.let { v ->
            v.animate().cancel()
            v.translationX = shift
            v.animate().translationX(0f).setDuration(240)
                .setInterpolator(DecelerateInterpolator(1.2f)).start()
        }
        if (pager.currentItem != stackBasePage) pager.setCurrentItem(stackBasePage, false)
        updatePagerInput()  // 浮层又盖回来了，横滑归浮层管
        pageName = overlays.lastOrNull()?.name ?: pageNames[pager.currentItem]
    }

    /** 统一页头注入：没自带返回钮的子页面（隧道/定时任务/文件等）套一条「左箭头 + 标题」栏；已有页头的页面不动。 */
    private fun withUnifiedBackBar(content: View, name: String): View {
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
            setBackgroundColor(getColor(R.color.bg))
        }
        val bar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(20), dp(4), dp(20), dp(2))
        }
        bar.addView(LayoutInflater.from(this).inflate(R.layout.chip_back, bar, false))
        bar.addView(TextView(this).apply {
            text = when (name.substringBefore('-')) {
                "tunnel" -> "隧道"
                "stocks" -> "股票"
                "schedule" -> "定时任务"
                "files" -> "文件"
                "mac_processes" -> "Mac 进程"
                "models" -> "模型"
                "balance" -> "余额"
                "reader" -> "阅读"
                "browser" -> "浏览器"
                else -> name
            }
            textSize = 15f; setTextColor(getColor(R.color.white))
            setTypeface(typeface, android.graphics.Typeface.BOLD); setPadding(dp(8), 0, 0, 0)
        })
        box.addView(bar)
        box.addView(content, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f))
        return box
    }

    /**
     * 切到某个主页面。必须先摘掉子页面：它们是浮在 pager 之上的整屏层，
     * 不退掉的话 setCurrentItem 只是在它背后换了一页，用户看到的就是"点了菜单没反应"。
     */
    private fun goTab(index: Int) {
        val changed = pager.currentItem != index
        popOverlays()
        pageName = pageNames[index]
        // 真切换由 onPageSelected 负责刷新；本来就在这一页时它不回调，这里补一次，否则落地看到的是旧数据
        if (changed) pager.setCurrentItem(index, true)
        else if (index == IDX_HOME && ::message.isInitialized) refresh()
        // 本来就停在聊天页再点聊天：一样补重拉（2026-11-11 用户定，同 onPageSelected 口径）
        else if (index == IDX_CHAT) chatRefreshSessions?.invoke()
    }

    /** 退一层子页面，回到它的父页：上一层子页面，或底下那页主页面。 */
    private fun popOverlay() {
        if (overlays.isEmpty()) return
        chatOverStack = false
        val top = overlays.removeAt(overlays.lastIndex)
        top.onLeave?.invoke()
        slideOut(top.view)
        overlay.allowWebViewSwipe = (overlays.lastOrNull()?.name == "browser")
        overlay.edgeSwipeOnly = false
        revealParent(refreshUnderlying = true)
    }

    /** 一次性摘掉挂着的全部子页面（dock 直达主页面）；出栈逻辑仍只有 popOverlay 这一套。 */
    private fun popOverlays() {
        chatOverStack = false
        overlay.allowWebViewSwipe = false
        overlay.edgeSwipeOnly = false
        while (overlays.isNotEmpty()) {
            val top = overlays.removeAt(overlays.lastIndex)
            top.onLeave?.invoke()
            slideOut(top.view)
        }
        revealParent(refreshUnderlying = false)  // 调用方（goTab）自己负责落地后的刷新
    }

    private fun slideOut(v: View) {
        val shift = if (overlay.width > 0) overlay.width.toFloat() else resources.displayMetrics.widthPixels.toFloat()
        v.animate().translationX(shift).setDuration(200).setInterpolator(DecelerateInterpolator(1.3f))
            .withEndAction { overlay.removeView(v) }.start()
    }

    /** 退场后把页面身份落到真正露出来的那一层；栈空才恢复 pager 横滑。 */
    private fun revealParent(refreshUnderlying: Boolean) {
        val under = overlays.lastOrNull()
        if (under != null) {
            pageName = under.name
            under.view.animate().translationX(0f).setDuration(220).setInterpolator(DecelerateInterpolator(1.3f)).start()
            return
        }
        updatePagerInput()  // 不退回可滑，横滑就永久失效了
        pageName = pageNames[pager.currentItem]
        if (refreshUnderlying && pageName == "services" && ::message.isInitialized) refresh()
    }

    /**
     * pager 的横滑开关统一走这里，规则只有一条：
     *  - 子页面浮在上面（且没让开给聊天页）→ 关，横滑归浮层管；
     *  - 这次手势判给纵向 → 关，别把下拉刷新抢走；
     *  - 其余 → 开。
     */
    private fun updatePagerInput() {
        if (!::pager.isInitialized) return
        // 首页顺序编辑态也关横滑：拖动换序的这一下必须留在浮层里，不能让 pager 抢走当翻页
        val overlayBlocks = (overlays.isNotEmpty() && !chatOverStack) || homeEditing
        pager.isUserInputEnabled = !overlayBlocks && !verticalGesture
    }

    /** 图片预览捏合期间锁住横滑浮层（2026-11-09 修"一放大图片就没了"）：
     *  SwipeOverlay 用 verticalIntent 这条现成闸门判"这一下手势归纵向、不抢横滑"，
     *  两指捏合的横向位移本来会被它当成"右滑回聊天页"，整页划走＝看着像图片消失。 */
    fun setImageGestureLock(on: Boolean) {
        if (!::overlay.isInitialized) return
        overlay.verticalIntent = on || verticalGesture
    }

    private fun spin(v: View?) {
        if (v == null) return
        v.animate().cancel(); v.rotation = 0f
        v.animate().rotation(360f).setDuration(650).setInterpolator(LinearInterpolator()).withEndAction { v.rotation = 0f }.start()
    }

    /** 按钮统一加载态：整钮文案替换为居中旋转转轮（颜色取按钮文字色），禁点；结束恢复原文与可用。
     *  转轮画在 view overlay 正中——复合图元只能贴文字流居不了中。 */
    private val buttonSpinners = java.util.WeakHashMap<TextView, SpinnerDrawable>()

    private fun TextView.buttonLoading(loading: Boolean) {
        if (loading) {
            if (tag != null) return
            val color = currentTextColor   // 先取色再禁用，避免取到禁用态颜色
            tag = text
            isEnabled = false
            // 冻结当前宽度再清空文字：wrap_content 的按钮（聊天页"发送"）
            // 清空后会缩成一小块，转轮也跟着错位（2026-10-28 用户反馈）。
            if (width > 0) {
                val lp = layoutParams
                lp.width = width
                layoutParams = lp
            }
            text = ""
            val spinner = SpinnerDrawable(color)
            buttonSpinners[this] = spinner
            val attach = {
                val size = dp(16)
                val left = (width - size) / 2
                val top = (height - size) / 2
                spinner.setBounds(left, top, left + size, top + size)
                spinner.callback = this   // invalidateSelf → 整钮重绘
                overlay.add(spinner)
                spinner.start()
            }
            if (width == 0) post { if (buttonSpinners[this] === spinner) attach() } else attach()
        } else {
            buttonSpinners.remove(this)?.let { it.stop(); overlay.remove(it) }
            if (tag != null) { text = tag as CharSequence; tag = null }
            val lp = layoutParams
            lp.width = ViewGroup.LayoutParams.WRAP_CONTENT
            layoutParams = lp
            isEnabled = true
        }
    }

    // ---- 动效契约（v2）：按压反馈 / 入场级联 / 生长动画 ----

    /**
     * 卡片的"真点按"入口：只有真点按才触发，横向/纵向滑动一律不触发。
     * 判定两层——① 手指位移超过触摸阈值＝滑动（滑动照旧交给外层 ScrollView / SwipeOverlay）；
     * ② 应用层刚发生过横向滑动（换页）＝滑动。这两层挡住"滑一下顺手把子页面点开"。
     * 按压反馈与位移判定合并在同一个 OnTouchListener 里：一个 View 只能装一个触摸监听器，
     * 分开装后装的会覆盖先装的（滑动保护就失效了），所以要防误触的卡片统一走这里。
     */
    private fun tapOnly(v: View, action: () -> Unit) {
        val slop = ViewConfiguration.get(this).scaledTouchSlop
        var downX = 0f
        var downY = 0f
        var moved = false
        v.isClickable = true
        v.isFocusable = true
        v.setOnTouchListener { view, e ->
            when (e.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    downX = e.rawX; downY = e.rawY; moved = false
                    view.animate().scaleX(0.97f).scaleY(0.97f).setDuration(60).start()
                }
                MotionEvent.ACTION_MOVE -> {
                    if (abs(e.rawX - downX) > slop || abs(e.rawY - downY) > slop) moved = true
                }
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                    view.animate().scaleX(1f).scaleY(1f).setDuration(140).setInterpolator(OvershootInterpolator(0.7f)).start()
                    // 点击回调在 ACTION_UP 之后同帧触发；延迟复位，滑动那次不会误触发
                    if (moved) view.postDelayed({ moved = false }, 150)
                }
            }
            false
        }
        v.setOnClickListener { if (!moved && !swipeLocked()) action() }
    }

    /** 记一次横向滑动：滑动刚发生的一小段时间里，落下的点按一律不认（滑动与点按隔离）。 */
    private fun noteSwipe() {
        swipeLockUntil = SystemClock.uptimeMillis() + SWIPE_CLICK_BLOCK_MS
    }

    /** 是否处在"滑动刚发生"的保护窗里：这期间的点按一律忽略（滑动不带着点击走）。 */
    private fun swipeLocked(): Boolean = SystemClock.uptimeMillis() < swipeLockUntil

    /** 按压缩放：按下 0.97、抬起弹回（轻微回弹），60ms 压下 / 140ms 弹回。 */
    private fun pressScale(v: View) {
        val down = View.OnTouchListener { _, e ->
            when (e.actionMasked) {
                MotionEvent.ACTION_DOWN -> v.animate().scaleX(0.97f).scaleY(0.97f).setDuration(60).start()
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL ->
                    v.animate().scaleX(1f).scaleY(1f).setDuration(140).setInterpolator(OvershootInterpolator(0.7f)).start()
            }
            false  // 不消费，点击/长按照常触发
        }
        v.setOnTouchListener(down)
    }

    /** 长按会话气泡弹出的操作小气泡：分支（复制同上下文会话）＋删除，点一下即生效、不做二次确认。
     *
     * 只允许一个气泡存在：列表刷新后旧气泡的 anchor 已被摘掉，留着它会让用户
     * 误点到「已经删掉的会话」，再删一次。点一次即失效，不重复触发。
     */
    /** 弹出菜单的一行（共享组件 showPopupMenu 的数据形状，action 放最后方便尾随 lambda 调用）。 */
    private class PopupRow(
        val label: String,
        val iconRes: Int,
        val labelColorRes: Int = R.color.white,
        val iconTintRes: Int = R.color.muted,
        val action: () -> Unit,
    )

    /** 当前挂着的弹出菜单：全 App 只允许一个（旧 anchor 会随列表刷新被摘掉，留着会误点）。 */
    private var popupMenu: PopupWindow? = null

    /**
     * 无框实底弹出菜单，全 App 唯一形态（2026-11-10 从"分支/删除气泡"与"加号附件菜单"
     * 两处复制粘贴的实现收敛而来）：bg_inner 暗实底 10dp 圆角，行＝17dp 图标 + 13.5sp 文案，
     * **行与行之间一律画 1dp card_border 横线**（左右各缩进 14dp），整块宽度取最宽的一行，
     * 点一次即失效，anchor 压暗到 0.85、关闭复原。
     *
     * @param above 按钮贴屏幕底时要往上弹（yoff 取负），默认往下弹一格
     */
    private fun showPopupMenu(anchor: View, rows: List<PopupRow>, above: Boolean = false) {
        val ctx = this
        popupMenu?.dismiss()
        popupMenu = null
        val box = LinearLayout(ctx).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundResource(R.drawable.bg_inner)
        }
        var used = 0
        val built = rows.map { spec ->
            val r = LinearLayout(ctx).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setPadding(dp(14), dp(10), dp(18), dp(10))
            }
            val iv = android.widget.ImageView(ctx).apply {
                setImageResource(spec.iconRes)
                imageTintList = ColorStateList.valueOf(getColor(spec.iconTintRes))
            }
            r.addView(iv, LinearLayout.LayoutParams(dp(17), dp(17)).apply { marginEnd = dp(10) })
            r.addView(TextView(ctx).apply {
                text = spec.label
                textSize = 13.5f
                setTextColor(getColor(spec.labelColorRes))
            })
            pressScale(r)
            r.setOnClickListener {
                if (used == 0) {
                    used = 1
                    popupMenu?.dismiss()
                    spec.action()
                }
            }
            r
        }
        // 自适应宽度：裸量一次各行取较宽者当整块定宽——竖排 LinearLayout 给子项默认
        // MATCH_PARENT，会把弹层一路撑到整屏宽。行还没挂进父容器时 layoutParams 是 null
        // （历史闪退根因），参数一律新建、不问旧的。
        fun rowWidth(r: View): Int {
            r.measure(View.MeasureSpec.makeMeasureSpec(0, View.MeasureSpec.UNSPECIFIED),
                View.MeasureSpec.makeMeasureSpec(0, View.MeasureSpec.UNSPECIFIED))
            return r.measuredWidth
        }
        val w = built.maxOf { rowWidth(it) } + dp(2)
        built.forEach { r ->
            r.layoutParams = LinearLayout.LayoutParams(w, ViewGroup.LayoutParams.WRAP_CONTENT)
        }
        built.forEachIndexed { i, r ->
            if (i > 0) {
                val divider = View(ctx).apply { setBackgroundColor(getColor(R.color.card_border)) }
                val lp = LinearLayout.LayoutParams(w - dp(28), dp(1))
                lp.setMargins(dp(14), 0, dp(14), 0)
                divider.layoutParams = lp
                box.addView(divider)
            }
            box.addView(r)
        }
        val pop = PopupWindow(box, ViewGroup.LayoutParams.WRAP_CONTENT,
            ViewGroup.LayoutParams.WRAP_CONTENT, true)
        pop.setBackgroundDrawable(null)
        pop.isOutsideTouchable = true
        pop.setOnDismissListener { anchor.alpha = 1f }
        anchor.alpha = 0.85f
        popupMenu = pop
        // 贴屏幕底的入口（加号）默认往下弹会跑到屏外：量出菜单实高，把底对到 anchor 上缘再收一格。
        box.measure(View.MeasureSpec.makeMeasureSpec(0, View.MeasureSpec.UNSPECIFIED),
            View.MeasureSpec.makeMeasureSpec(0, View.MeasureSpec.UNSPECIFIED))
        pop.showAsDropDown(anchor, 0, if (above) -(anchor.height + dp(4) + box.measuredHeight) else dp(2))
    }

    /** 长按会话气泡弹出的操作小气泡：用量到阈值才带「压缩」（2026-11-11 用户定，菜单字只留
     *  "压缩"两字、后面跟当前上下文占用百分比），另有分支（复制同上下文会话）＋删除，
     *  点一下即生效、不做二次确认。compactPct 非空＝可压缩并作菜单文字，由调用方按会话水位算好传入。 */
    private fun showSessionDeleteBubble(anchor: View, compactPct: Int?, onFork: () -> Unit,
                                        onCompact: () -> Unit, onDelete: () -> Unit) {
        val rows = buildList {
            if (compactPct != null) add(PopupRow("压缩($compactPct%)", R.drawable.ic_archive) { onCompact() })
            add(PopupRow("分支", R.drawable.ic_git_branch,
                labelColorRes = R.color.accent, iconTintRes = R.color.accent) { onFork() })
            add(PopupRow("删除", R.drawable.ic_trash,
                labelColorRes = R.color.red, iconTintRes = R.color.red) { onDelete() })
        }
        showPopupMenu(anchor, rows)
    }

        /** App 通用无图标提示（2026-11-10 用户定）：HyperOS 的系统 Toast 卡上带 APP 图标芯，
         *  全 App 的 Toast.makeText 一律改走这里换成自定义视图——前台合法，底部居中，没有图标。
         *  配色跟系统深浅主题走（同日用户报"要适应一下主题"），不写死暗色。
     */
    private fun iconlessToast(msg: String, dur: Int = Toast.LENGTH_SHORT) {
        val t = Toast(this)
        val night = (resources.configuration.uiMode and
            android.content.res.Configuration.UI_MODE_NIGHT_MASK) ==
            android.content.res.Configuration.UI_MODE_NIGHT_YES
        @Suppress("DEPRECATION")
        t.view = TextView(this).apply {
            text = msg
            textSize = 13f
            setTextColor(if (night) 0xFFEAF0F6.toInt() else 0xFF1B2228.toInt())
            background = android.graphics.drawable.GradientDrawable().apply {
                setColor(if (night) 0xF2151515.toInt() else 0xF2FFFFFF.toInt())
                cornerRadius = dp(10).toFloat()
            }
            setPadding(dp(14), dp(9), dp(14), dp(9))
        }
        t.duration = dur
        t.setGravity(Gravity.BOTTOM or Gravity.CENTER_HORIZONTAL, 0, dp(96))
        t.show()
    }

    /** 入场级联：整卡淡入 + 8% 上移回弹落位，index×30ms 逐卡错峰；重复刷新不打扰。 */
    private fun enterStagger(v: View, index: Int) {
        v.alpha = 0f; v.translationY = dp(10).toFloat()
        v.animate().alpha(1f).translationY(0f).setStartDelay((index % 8) * 30L)
            .setDuration(260).setInterpolator(OvershootInterpolator(0.6f)).start()
    }

    /** 生长动画：配额条 progress 从 0 涨到目标，与环同数据。 */
    private fun barGrow(bar: ProgressBar, to: Int) {
        val a = ValueAnimator.ofInt(0, to)
        a.duration = 500; a.interpolator = DecelerateInterpolator(1.2f)
        a.addUpdateListener { bar.progress = it.animatedValue as Int }
        a.start()
    }

    /** 生长动画：配额环 progress 从 0 扫到目标比例。 */
    private fun ringGrow(ring: RingView, to: Float) {
        val a = ValueAnimator.ofFloat(0f, to)
        a.duration = 600; a.interpolator = DecelerateInterpolator(1.2f)
        a.addUpdateListener { ring.progress = it.animatedValue as Float }
        a.start()
    }

    /** 拉翻译词典：/help 的 dict 字段（路径短语 + 路径段），失败保持空表，日志原样显示。 */
    private fun loadDict() {
        request("GET", "/help") { body, _ -> runOnUiThread {
            val d = try { JSONObject(body ?: return@runOnUiThread).optJSONObject("dict") } catch (_: Exception) { null } ?: return@runOnUiThread
            dictPaths = d.optJSONObject("paths").strMap()
            dictSegments = d.optJSONObject("segments").strMap()
            d.optJSONArray("skip")?.let { arr -> dictSkip = (0 until arr.length()).mapNotNull { arr.optString(it) }.toSet() }
        } }
    }

    /** 接口路径 → 中文：整路径优先，逐段其次；静态资源段统一「静态文件」，版本段略过。 */
    private fun translatePath(p: String): String {
        dictPaths[p]?.let { return it }
        val parts = p.split('/').filter { it.isNotBlank() }.mapNotNull { seg ->
            when {
                seg == "v1" || seg == "api" || seg in dictSkip -> null       // 结构段，不进展示
                seg.toLongOrNull() != null -> ":$seg"                        // 端口/数字段保留冒号形态
                dictSegments[seg] != null -> dictSegments[seg]
                seg.substringAfterLast('.', "").lowercase() in staticExt -> "静态文件"
                else -> seg                                                  // 专有名词（Practice 等）保留原文
            }
        }
        return parts.joinToString(" · ").ifBlank { p }
    }

    /** 服务页常驻视图：pager 的一页，只建一次。 */
    private fun buildServicesPage(): View {
        val root = LayoutInflater.from(this).inflate(R.layout.page_services, null)
        message = root.findViewById(R.id.message); list = root.findViewById(R.id.service_list); servicesLoading = root.findViewById(R.id.servicesLoading)
        root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).onRefresh = { refresh(forceBalance = true) }
        // 扩展入口卡（与隧道同一张卡形，2026-11-09 用户定名「扩展」）：点进列表页，副标题报工具数与本机已占体积
        h5EntrySub = root.findViewById(R.id.h5_tools_entry_sub)
        root.findViewById<View>(R.id.h5_tools_entry).also{pressScale(it)}.setOnClickListener { openH5ToolsPage() }
        paintH5ToolEntry()
        // 浏览器入口（2026-11-13）：与扩展同形，点开就是书签首页；标题/描述走清单 homeEntry 条目
        browserEntrySub = root.findViewById(R.id.browser_entry_sub)
        browserEntryTitle = root.findViewById(R.id.browser_entry_title)
        root.findViewById<View>(R.id.browser_entry).also{pressScale(it)}.setOnClickListener { openBrowserPage() }
        paintBrowserEntry()
        // 模型入口：Mac 指标下方一条长条，点整条进「模型」页选择；内容由 paintModelEntry 填
        modelEntry = root.findViewById<View>(R.id.model_entry)
        modelEntry?.let { pressScale(it); it.setOnClickListener { openModelsPage() } }
        // 2026-11-09 用户定：模型退坞，长条卡复活，与「余额」一组（上模型、下余额）；内容由 paintModelEntry 填
        modelEntry?.visibility = View.VISIBLE
        paintModelEntry()
        autoRelaunchSwitch = root.findViewById(R.id.auto_relaunch_switch)
        autoRelaunchDetail = root.findViewById(R.id.auto_relaunch_detail)
        daemonSlot = root.findViewById(R.id.daemon_slot)
        // 开关已并入守护卡右侧（paintDaemonCard），原独立行退役不再显示
        root.findViewById<View>(R.id.auto_relaunch_row).visibility = View.GONE
        paintAutoRelaunch()
        loadHomeOrder()            // 首页卡片顺序（端上偏好，长按进编辑态拖动换序）
        applyHomeLayout(root)      // 平板：按顺序分三栏各占 1/3；手机：同一份顺序摊成单列
        layoutDeviceGroup(root)   // 设备区按可用宽度定列：手机/分栏后上下两块，单列宽屏平板左右两块
        paintDeviceCards(root)
        // 常用工具：宫格清单驱动（2026-10-28 封装化改造）——唯一数据源 GET /api/v1/tools，清单有几条展示几条
        val grid = root.findViewById<GridLayout>(R.id.tool_grid)
        toolGrids[grid] = true
        paintToolGrid(grid)
        paintCoreTools(root)   // 核心功能坞（清单 core=true 的四项，无副标题，正好一排）
        setupBalanceCard(root) // 首页余额卡：只报正在使用分组的一家额度
        return root
    }

    // ===== 工具宫格：清单驱动（2026-10-28 封装化改造） =====
    // 唯一数据源是守护 GET /api/v1/tools（登记表 guard/tool_manifest.py）：清单有几条渲染几条，
    // 表单控件按参数声明自动生成（select/slider/text/textarea），新增服务端工具只加登记数据、App 零改动。
    /** 首页工具宫格：页面可能被重建（同一时刻有多份宫格），每份都得跟着清单状态重画——
     *  否则会出现「卡片是新的、'正在读取工具清单…' 那行还赖在旧宫格上」的老大难。 */
    private val toolGrids = java.util.WeakHashMap<GridLayout, Boolean>()
    private var toolManifest: JSONArray? = null
    private var toolManifestError: String? = null
    private var stockToolList: LinearLayout? = null
    private var toolPlayer: MediaPlayer? = null

    /** 启动/下拉刷新时拉清单：失败保住旧清单，只有从没加载出来才显示失败行（与首页服务清单同一纪律）。 */
    private fun loadTools() {
        request("GET", "/api/v1/tools") { body, error -> runOnUiThread {
            if (error == null && body != null) {
                val arr = try { JSONObject(body).optJSONArray("tools") } catch (e: Exception) { null }
                if (arr != null) { toolManifest = arr; toolManifestError = null }
                else if (toolManifest == null) toolManifestError = "清单格式不对"
            } else if (toolManifest == null) toolManifestError = error ?: "无响应"
            for (grid in toolGrids.keys.toList()) paintToolGrid(grid)
            refreshCoreTools()
            stockToolList?.let(::paintStockToolList)
        } }
    }

    /** 工具宫格重画：清单没到＝独立的加载位转圈（不塞进宫格里，免得跟卡片混在一块）；
     *  清单到了＝加载位整块收掉，宫格里只剩工具卡。 */
    private fun paintToolGrid(grid: GridLayout) {
        // 加载位与宫格是同一页里的兄弟控件，从宫格的父容器里找，不用跨页乱认
        val loading = (grid.parent as? ViewGroup)?.findViewById<View>(R.id.tool_loading)
        grid.removeAllViews()
        val tools = toolManifest
        if (tools == null) {
            // 诚实状态：没加载出来就是读取中/失败，不空着冒充"没有工具"
            val err = toolManifestError
            if (err == null) {
                setLoading(loading, true, "正在读取工具清单…")
            } else {
                setLoading(loading, false)
                grid.addView(toolStateRow("工具清单读取失败：$err"),
                    GridLayout.LayoutParams(GridLayout.spec(0), GridLayout.spec(0, 1f)).apply { width = 0 })
                grid.columnCount = 1
            }
            return
        }
        setLoading(loading, false)
        val title = (grid.parent as? ViewGroup)?.findViewById<TextView>(R.id.tools_section_title)
        // 列数自适应（2026-11-06 用户定：平板工具区不再参差；2026-11-09 定死上限三列）：
        // 手机保持 2 列，平板按整屏宽算——每列至少 280dp、**最多 3 列**，一行装满、不留半屏宽的稀拉卡
        val cols = flowColumns(250, 3, 2)
        grid.columnCount = cols
        grid.background = null; grid.setPadding(0, 0, 0, 0)
        title?.visibility = View.VISIBLE
        var slot = 0
        for (i in 0 until tools.length()) {
            val t = tools.optJSONObject(i) ?: continue
            if (t.optString("group").isNotEmpty()) continue // 分组工具在分组页内展示，宫格只留分组入口
            // 「模型」入口固定为 Mac 指标下方的长条（homeStrip；旧清单没有该字段时按 client=quota 认），不进宫格
            if (t.optBoolean("homeStrip") || t.optString("client") == "quota") continue
            // 2026-11-04 方案A：核心功能进顶部核心坞，宫格只留扩展工具
            if (t.optBoolean("core")) continue
            // 2026-11-08 用户定：扩展工具不占宫格——首页由一张隧道形入口卡承载，点进去才是列表
            if (t.optString("h5").isNotEmpty()) continue
            // 2026-11-09 用户定：带 homeCard 的条目（股票行情卡、接口文档卡）自己成卡，不占宫格
            if (t.optBoolean("homeCard")) continue
            // 2026-11-13：带 homeEntry 的条目（浏览器）走「扩展」同形的入口卡，也不占宫格
            if (t.optBoolean("homeEntry")) continue
            val lp = GridLayout.LayoutParams(GridLayout.spec(slot / cols), GridLayout.spec(slot % cols, 1f)).apply {
                width = 0; setMargins(dp(5), dp(5), dp(5), dp(5))
            }
            grid.addView(toolCard(t), lp)
            slot += 1
        }
        // 扩展工具不占宫格位，宫格一条不留时分区标题跟着收掉
        title?.visibility = if (slot > 0) View.VISIBLE else View.GONE
        paintH5ToolEntry()   // 入口卡的副标题跟着清单走（工具数与本机占用）
        paintBrowserEntry()  // 浏览器入口卡的文字也跟清单走
    }

    /** 浏览器入口卡（2026-11-13）：标题/描述取清单里 client=browser 那条，App 不写死文案。 */
    private fun paintBrowserEntry() {
        val sub = browserEntrySub
        val entry = toolManifest?.let { arr ->
            (0 until arr.length()).mapNotNull { arr.optJSONObject(it) }
                .firstOrNull { it.optString("client") == "browser" }
        }
        browserEntryTitle?.text = entry?.optString("name").orEmpty().ifBlank { "浏览器" }
        sub?.text = entry?.optString("description").orEmpty().ifBlank { "网页 · 书签 · 桌面模式" }
    }

    /** 首页入口卡（隧道形）的副标题：工具数 + 本机已占体积。
     *  体积直接扫本地目录实测（不依赖服务端清单），清单没到就写读取中，不拿 0 冒充结果。 */
    private fun paintH5ToolEntry() {
        val sub = h5EntrySub ?: return
        val arr = toolManifest
        val count = if (arr == null) 0 else (0 until arr.length()).mapNotNull { arr.optJSONObject(it) }
            .count { it.optString("h5").isNotEmpty() }
        var mine = 0L
        val root = java.io.File(filesDir, "h5")
        if (root.isDirectory) root.walkTopDown().forEach { if (it.isFile) mine += it.length() }
        sub.text = if (arr == null) "正在读取工具清单…"
        else "$count 个 · 本机已占 ${fmtBytes(mine)}"
    }

    // ===== 核心功能坞（2026-11-04 用户定方案A）=====
    // 清单里 core=true 的条目（当前：文件/模型/接口文档/定时任务）从常用工具宫格提到 Mac 指标下方，
    // 模型原来的长条并入坞里（它本就是四项之一）。清单驱动，App 不写死条目；
    // 副标题按工具取实时状态，取不到就退回清单描述，不显示空、不显示 0。
    private val coreToolRows = java.util.WeakHashMap<LinearLayout, Boolean>()

    /** 建页时登记坞格：清单驱动，清单到了会重画。 */
    private fun paintCoreTools(root: View) {
        root.findViewById<LinearLayout>(R.id.core_tools_rows)?.let { host ->
            coreToolRows[host] = true
            paintCoreRows(host)
        }
    }

    /** 坞内容重画（模型换了、文件目录变了、清单到了都会调它）。 */
    private fun refreshCoreTools() {
        for (host in coreToolRows.keys.toList()) paintCoreRows(host)
    }

    /** 坞按 dockRow 分排（缺省第一排）；2026-11-13 起坞里是文件/定时任务/接口文档/股票 一排四格。 */

    private fun paintCoreRows(host: LinearLayout) {
        host.removeAllViews()
        val tools = toolManifest
        val core = if (tools == null) emptyList() else (0 until tools.length()).mapNotNull { tools.optJSONObject(it) }
            .filter { it.optBoolean("core") }
        if (core.isEmpty()) {
            host.addView(TextView(this).apply {
                text = if (tools == null) "正在读取核心功能…" else "清单里没有核心功能"
                textSize = 10.5f; setTextColor(getColor(R.color.muted_dim)); gravity = Gravity.CENTER
                setPadding(dp(6), dp(6), dp(6), dp(6))
            }, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT))
            return
        }
        // 按 dockRow 分组（缺省第一排），排内保持清单顺序；排按行号升序，不随清单条目先后漂移
        val rows = HashMap<Int, MutableList<JSONObject>>()
        for (t in core) rows.getOrPut(t.optInt("dockRow", 1)) { mutableListOf() }.add(t)
        var rowNo = 0
        for ((_, items) in rows.toSortedMap()) {
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            for (t in items) row.addView(coreToolCell(t), LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
            host.addView(row, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT)
                .apply { if (rowNo > 0) topMargin = dp(10) })
            rowNo++
        }
    }

    /** 坞里的一格：42dp 图标块 + 一行名称（2026-11-06 用户定：副标题整行不要，四格紧凑一排）。
     *  模型格的"名称"直接显示当前选中的模型；无副标题信息，工具名走进 contentDescription。 */
    private fun coreToolCell(t: JSONObject): View {
        val name = t.optString("name").ifBlank { t.optString("id") }
        val cell = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            contentDescription = name
            // 滑动隔离：手滑到聊天页时，落到格上的那一下不许把工具页打开
            tapOnly(this) { openTool(t) }
        }
        val iconName = t.optString("icon")
        val iconRes = iconName.takeIf { it.isNotEmpty() }
            ?.let { resources.getIdentifier("ic_tools_$it", "drawable", packageName) }
            ?.takeIf { it != 0 } ?: R.drawable.ic_tools_docs
        val box = FrameLayout(this).apply {
            background = getDrawable(R.drawable.bg_inner)
            setPadding(dp(10), dp(10), dp(10), dp(10))
        }
        box.addView(ImageView(this).apply {
            setImageResource(iconRes); scaleType = ImageView.ScaleType.FIT_CENTER
            imageTintList = android.content.res.ColorStateList.valueOf(getColor(R.color.accent))
            contentDescription = name
        }, FrameLayout.LayoutParams(dp(22), dp(22)))
        cell.addView(box, LinearLayout.LayoutParams(dp(42), dp(42)))
        cell.addView(TextView(this).apply {
            // 模型格标题=当前模型名（未选/清单未到时退回"模型"两个字）；其他格用清单名
            text = if (t.optString("client") == "quota") {
                val p = chatSelectedProvider(); val m = chatSelectedModel()
                (if (p != null && m != null) chatModelName(p, m) else null) ?: name
            } else name
            textSize = 11f; setTextColor(getColor(R.color.fg_soft))
            maxLines = 1; gravity = Gravity.CENTER; includeFontPadding = false
            ellipsize = android.text.TextUtils.TruncateAt.END
        }, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { topMargin = dp(6) })
        return cell
    }

    /** 工具区的一行状态文字（失败原因等），跟旧提示一个样式。 */
    private fun toolStateRow(text: String): View = TextView(this).apply {
        this.text = text; textSize = 12f; setTextColor(getColor(R.color.muted_dim))
        setPadding(dp(12), dp(12), dp(12), dp(12)); background = getDrawable(R.drawable.bg_card)
        contentDescription = text
    }

    /** 单卡视觉与旧写死宫格一致（图标方块 + 名称 + 一行描述）；名称做 contentDescription，控件树可验。
     *  compact=true 时去掉 96dp 最小高（分组页整行卡片按内容自适应）；
     *  icon 以 logo_ 开头的是公司标志图（drawable-nodpi 下自带配色），不套主题色 tint。 */
    private fun toolCard(t: JSONObject, compact: Boolean = false): View {
        val name = t.optString("name").ifBlank { t.optString("id") }
        val card = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = getDrawable(R.drawable.bg_card)
            setPadding(dp(12), dp(12), dp(14), dp(12))
            if (!compact) minimumHeight = dp(96)
            contentDescription = name
            // 滑动隔离：手滑到聊天页时，落到工具卡上的那一下不许把工具页打开
            tapOnly(this) { openTool(t) }
        }
        // 图标按清单 icon 字段找 ic_tools_<name>；清单没给或本版本没有该图，落通用 docs 图标——新增工具不逼 App 发版
        val iconName = t.optString("icon")
        val iconRes = iconName.takeIf { it.isNotEmpty() }
            ?.let { resources.getIdentifier("ic_tools_$it", "drawable", packageName) }
            ?.takeIf { it != 0 } ?: R.drawable.ic_tools_docs
        // 图标直接贴左侧展示（不再套方形盒子）；logo_ 前缀为公司标志图自带配色
        val icon: View = if (iconName == "etf") {
            TextView(this).apply {
                text = "ETF"
                textSize = if (compact) 13f else 10f
                setTypeface(typeface, android.graphics.Typeface.BOLD)
                gravity = Gravity.CENTER
                setTextColor(getColor(R.color.accent))
                contentDescription = "ETF"
            }
        } else ImageView(this).apply {
            setImageResource(iconRes)
            scaleType = ImageView.ScaleType.FIT_CENTER
            adjustViewBounds = true
            if (!iconName.startsWith("logo_")) {
                imageTintList = android.content.res.ColorStateList.valueOf(getColor(R.color.accent))
            }
        }
        card.addView(icon, LinearLayout.LayoutParams(if (compact) dp(64) else dp(36), if (compact) dp(44) else dp(36)))
        val right = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; gravity = Gravity.CENTER_VERTICAL; setPadding(dp(10), dp(2), dp(0), dp(2)) }
        right.addView(TextView(this@MainActivity).apply { text = name; textSize = 15f; setTextColor(getColor(R.color.white)); setTypeface(typeface, android.graphics.Typeface.BOLD) })
        if (!compact) right.addView(TextView(this@MainActivity).apply {
            text = t.optString("description"); textSize = 10f; setTextColor(getColor(R.color.muted_dim))
            setPadding(0, dp(4), 0, dp(0)); maxLines = 1; ellipsize = android.text.TextUtils.TruncateAt.END
        })  // 描述限一行：长文案折行会把卡撑高、行与行错位（2026-11-06 平板参差修复）
        card.addView(right, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        return card
    }

    /** 入口分流：h5=守护托管的扩展插件页（通用 WebView 容器打开）；
     *  client=App 页面路由（页面本体在 App，清单只登记入口）；
     *  endpoint=服务端工具（有参数出通用表单、无参数直接执行）。 */
    private fun openTool(t: JSONObject) {
        if (t.optString("h5").isNotEmpty()) { openH5Page(t); return }
        // 分组页里的个股条目（group=stocks）只有 reportKind：点开就是该股的综合分析页
        if (t.optString("group") == "stocks" && t.optString("reportKind").isNotEmpty()) {
            openStockReportPage(t); return
        }
        val client = t.optString("client")
        if (client.isNotEmpty()) {
            when (client) {
                "stocks" -> openStocksPage()
                "hengli" -> openStockReportPage(t)
                "quota" -> openModelsPage()
                "balance" -> openBalancePage()
                "api_docs" -> openApiDocsPage()
                "schedule" -> openSchedulePage()
                "script_audio" -> openScriptAudioPage()
                "finger" -> openFingerTrack()
                "files" -> showFiles()
                "browser" -> openBrowserPage()
                else -> iconlessToast("本版本 App 不认识入口：$client",Toast.LENGTH_SHORT)
            }
            return
        }
        val ep = t.optJSONObject("endpoint") ?: return
        val name = t.optString("name").ifBlank { t.optString("id") }
        val params = t.optJSONArray("params") ?: JSONArray()
        if (params.length() == 0) {
            val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(20), dp(4), dp(20), dp(8)) }
            val result = ToolResultView(box)
            result.busy()
            val dialog = AlertDialog.Builder(this, R.style.AppDialog).setTitle(name).setView(box)
                .setNegativeButton("关闭", null).create()
            dialog.setOnShowListener { dialog.window?.setBackgroundDrawableResource(R.drawable.bg_dialog) }
            dialog.setOnDismissListener { stopToolAudio() }
            dialog.show()
            submitTool(ep, JSONObject(), result, null)
        } else {
            showToolForm(name, ep, params)
        }
    }

    // ===== H5 扩展插件容器 =====
    // 扩展功能（TTS/股票/手指跟踪等）的页面本体由守护在 /h5/<插件>/ 静态托管，
    // 清单登记一条 h5 入口即可，App 零改动。页面 JS 直调现有接口（网址带 android_id，
    // fetch 统一带 X-Android-ID 头）；相机这类设备能力通过注入的 GuardNative 桥取用。
    private var h5Web: WebView? = null
    @Volatile private var h5CameraOn = false
    private var h5CameraProvider: androidx.camera.lifecycle.ProcessCameraProvider? = null
    private val h5FrameExecutor = Executors.newSingleThreadExecutor()
    private val h5FrameId = java.util.concurrent.atomic.AtomicLong(0)
    @Volatile private var h5LastInjectAt = 0L
    @Volatile private var h5CameraFront = false   // 视线焦点页要前置摄像头，其余插件用后置
    private var h5ToolName = "H5 工具"
    private var h5CamOwner: H5CamOwner? = null
    // H5 页全屏（2026-11-11 用户定）：只藏容器页头，让页面吃满屏；系统状态栏保留。
    // 退出＝右上角同一个钮或系统返回手势（全局返回回调里优先判它）。
    @Volatile private var h5Fullscreen = false
    private var h5FullscreenExit: (() -> Unit)? = null
    // 倾斜注入句柄：H5 页要，才注册加速度计（30fps 推给页面），退页/退后台即解绑。
    private var h5TiltListener: android.hardware.SensorEventListener? = null
    private var h5TiltSensor: android.hardware.Sensor? = null
    @Volatile private var h5TiltWanted = false

    // ---- 扩展离线化（2026-11-08 用户定：宫格四条 h5 入口收成一张卡，2026-11-09 定名「扩展」，点进去是列表）----
    // 数据源 GET /api/v1/h5/tools（guard/h5_assets.py）：每个插件的本体体积 + 它依赖的共享算法库（_ort/_mp）。
    // 落盘：filesDir/h5/<插件>/…（本体）与 filesDir/h5/_shared/<库名>/…（共享，多插件共用只存一份）。
    // 为什么不落 cacheDir：每日缓存清扫会把它们当一次性副本删掉，离线包必须活过清扫。
    // 生效方式：容器 WebView 的 shouldInterceptRequest 命中本地文件就回本地流，没下载的资源照常回源守护。
    private var h5Assets: JSONObject? = null
    private var h5AssetsError: String? = null
    private var h5EntrySub: TextView? = null
    private var browserEntrySub: TextView? = null
    private var browserEntryTitle: TextView? = null
    private val h5AssetLists = java.util.WeakHashMap<LinearLayout, Boolean>()
    private val h5LocalRoot: java.io.File get() = java.io.File(filesDir, "h5")

    /** 恒 RESUMED 的 LifecycleOwner：Activity 退后台也不让 CameraX 自动停相机
     *  （配合 camera 型前台服务解除系统后台相机限制，H5 工具切后台继续跑）。 */
    private class H5CamOwner : androidx.lifecycle.LifecycleOwner {
        private val reg = androidx.lifecycle.LifecycleRegistry.createUnsafe(this)
        init { reg.currentState = androidx.lifecycle.Lifecycle.State.RESUMED }
        override val lifecycle: androidx.lifecycle.Lifecycle get() = reg
        fun destroy() { runCatching { reg.currentState = androidx.lifecycle.Lifecycle.State.DESTROYED } }
    }
    private val h5CameraPermission = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (granted) h5BindCamera(h5CameraFront)
        else iconlessToast("未授予相机权限，插件拿不到画面",Toast.LENGTH_LONG)
    }

    /** 拉扩展资源清点（体积/共享依赖）：失败保住旧数据，只有从没拉到才显示失败行（与工具清单同一纪律）。 */
    private fun loadH5Assets() {
        request("GET", "/api/v1/h5/tools") { body, error -> runOnUiThread {
            if (error == null && body != null) {
                val obj = try { JSONObject(body) } catch (e: Exception) { null }
                if (obj != null && obj.optBoolean("ok")) { h5Assets = obj; h5AssetsError = null }
                else if (h5Assets == null) h5AssetsError = "清点数据格式不对"
            } else if (h5Assets == null) h5AssetsError = error ?: "无响应"
            for (l in h5AssetLists.keys.toList()) paintH5ToolList(l)
            h5ComputeLocalVersions()   // 清单到手才算本机指纹，「更新」按钮靠它
        } }
    }

    private fun h5PluginDir(plugin: String) = java.io.File(h5LocalRoot, plugin)
    private fun h5SharedDir(name: String) = java.io.File(h5LocalRoot, "_shared/$name")
    /** 认 index.html 在不在：缺它等于没下全，不能冒充"已离线"。 */
    private fun h5Downloaded(plugin: String) = plugin.isNotEmpty() && java.io.File(h5PluginDir(plugin), "index.html").isFile

    // 本机副本的内容指纹（plugin → 指纹/null）：与守护 _dir_version 同一条算法，
    // 清单载入、下载、移除后重算。指纹对不上服务端 version ＝电脑端有新版本。
    // key 不在表里＝还没算过；值 null＝本机没有副本。
    private val h5LocalVersions = HashMap<String, String?>()

    /** 本机副本指纹复算：排序相对路径逐个喂 relpath + NUL + 文件内容，SHA-256。
     *  跳过的噪声文件与守护 SKIP_NAMES 口径一致（.DS_Store、._ 资源叉）。 */
    private fun h5LocalVersion(plugin: String): String? {
        val d = h5PluginDir(plugin)
        if (!d.isDirectory) return null
        val dig = java.security.MessageDigest.getInstance("SHA-256")
        val files = d.walk().filter { it.isFile && it.name != ".DS_Store" && !it.name.startsWith("._") }
            .sortedBy { it.relativeTo(d).path }
        for (f in files) {
            dig.update(f.relativeTo(d).path.toByteArray(Charsets.UTF_8))
            dig.update(byteArrayOf(0))
            try {
                java.io.FileInputStream(f).use { ins ->
                    val buf = ByteArray(8192)
                    while (true) { val n = ins.read(buf); if (n < 0) break; dig.update(buf, 0, n) }
                }
            } catch (e: Exception) { return null }
        }
        return dig.digest().joinToString("") { "%02x".format(it) }
    }

    /** 后台重算全部本机指纹，算完重画扩展列表（列表行靠它判「更新」按钮出不出现）。 */
    private fun h5ComputeLocalVersions() {
        executor.execute {
            val versions = HashMap<String, String?>()
            val items = h5Assets?.optJSONArray("items")
            if (items != null) for (i in 0 until items.length()) {
                val a = items.optJSONObject(i) ?: continue
                val p = a.optString("plugin")
                versions[p] = if (h5Downloaded(p)) h5LocalVersion(p) else null
            }
            runOnUiThread {
                h5LocalVersions.clear(); h5LocalVersions.putAll(versions)
                for (l in h5AssetLists.keys.toList()) paintH5ToolList(l)
            }
        }
    }

    /** 这条共享库还被几个「已下载」的插件用着（移除时靠它决定共享库删不删）。 */
    private fun h5SharedUsers(name: String): Int {
        val items = h5Assets?.optJSONArray("items") ?: return 0
        var n = 0
        for (i in 0 until items.length()) {
            val it = items.optJSONObject(i) ?: continue
            if (!h5Downloaded(it.optString("plugin"))) continue
            val shared = it.optJSONArray("shared") ?: continue
            if ((0 until shared.length()).any { k -> shared.optString(k) == name }) n++
        }
        return n
    }

    /** 按 h5 目录名找回清单条目：点行进工具要沿用原有 openTool 分流，不在这里重写路由。 */
    private fun h5ManifestEntries(): Map<String, JSONObject> {
        val arr = toolManifest ?: return emptyMap()
        val out = HashMap<String, JSONObject>()
        for (i in 0 until arr.length()) {
            val t = arr.optJSONObject(i) ?: continue
            val p = t.optString("h5")
            if (p.isNotEmpty()) out[p] = t
        }
        return out
    }

    /** 下载离线包：zip 先流式解进临时目录，全部解完才整目录归位——
     *  中途断网留在原目录里会留半份包，工具会拿残缺资源跑出莫名其妙的错。 */
    private fun downloadH5Plugin(plugin: String, name: String) {
        val base = resolvedBase
        if (base == null) { iconlessToast("未连接守护程序",Toast.LENGTH_LONG); return }
        iconlessToast("正在下载「$name」的算法资源…",Toast.LENGTH_SHORT)
        executor.execute {
            var tmp: java.io.File? = null
            try {
                val c = URL("$base/api/v1/h5/pull?plugin=" + enc(plugin)).openConnection() as HttpURLConnection
                c.requestMethod = "GET"; c.connectTimeout = 3000; c.readTimeout = 180000
                c.setRequestProperty("X-Android-ID", deviceId())
                val code = c.responseCode
                if (code !in 200..299) throw Exception("HTTP $code")
                tmp = java.io.File(h5LocalRoot, ".pull-" + System.currentTimeMillis())
                if (!tmp.mkdirs()) throw Exception("建不了临时目录")
                java.util.zip.ZipInputStream(c.inputStream.buffered()).use { zin ->
                    var e = zin.nextEntry
                    while (e != null) {
                        if (!e.isDirectory) {
                            val out = java.io.File(tmp, e.name)
                            out.parentFile?.mkdirs()
                            java.io.FileOutputStream(out).use { f -> zin.copyTo(f, 8192) }
                        }
                        zin.closeEntry()
                        e = zin.nextEntry
                    }
                }
                // 顶层归位：共享库（_ort/_mp 这类）进 _shared/，插件本体进 h5/<插件>/
                tmp.listFiles()?.forEach { top ->
                    val target = if (top.name.startsWith("_")) java.io.File(h5LocalRoot, "_shared/${top.name}")
                    else java.io.File(h5LocalRoot, top.name)
                    target.parentFile?.mkdirs()
                    if (target.exists() && !target.deleteRecursively()) throw Exception("清旧副本失败：${top.name}")
                    if (!top.renameTo(target)) throw Exception("落盘失败：${top.name}")
                }
                runOnUiThread {
                    iconlessToast("已下载「$name」的算法资源到本机",Toast.LENGTH_LONG)
                    for (l in h5AssetLists.keys.toList()) paintH5ToolList(l)
                    paintH5ToolEntry()   // 入口卡副标题里的"本机已占"要跟着变
                    h5ComputeLocalVersions()   // 新副本的指纹重算，更新按钮随之消失
                }
            } catch (ex: Exception) {
                runOnUiThread { iconlessToast("下载失败：${ex.message ?: "网络错误"}",Toast.LENGTH_LONG) }
            } finally {
                try { tmp?.deleteRecursively() } catch (_: Exception) {}
            }
        }
    }

    /** 移除：删掉插件本体，再按引用计数删没人用的共享库。算法仍在电脑上，回源照样能用。 */
    private fun removeH5Plugin(plugin: String, name: String) {
        val items = h5Assets?.optJSONArray("items")
        val deps = ArrayList<String>()
        if (items != null) for (i in 0 until items.length()) {
            val it = items.optJSONObject(i) ?: continue
            if (it.optString("plugin") != plugin) continue
            val shared = it.optJSONArray("shared") ?: continue
            for (k in 0 until shared.length()) deps.add(shared.optString(k))
        }
        executor.execute {
            h5PluginDir(plugin).deleteRecursively()
            for (s in deps) if (h5SharedUsers(s) == 0) h5SharedDir(s).deleteRecursively()
            runOnUiThread {
                iconlessToast("已移除「$name」的本机副本，在线照常用",Toast.LENGTH_LONG)
                for (l in h5AssetLists.keys.toList()) paintH5ToolList(l)
                paintH5ToolEntry()   // 移除后入口卡的"本机已占"要跟着变
                h5ComputeLocalVersions()
            }
        }
    }

    /** 「扩展」列表页（2026-11-09 用户定名）：一行一个插件（标题 + 体积 + 本机状态 + 下载/移除），点行进工具本体。 */
    private fun openH5ToolsPage() {
        val scroller = ScrollView(this)
        val list = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL; setPadding(dp(16), dp(4), dp(16), dp(24))
        }
        scroller.addView(list)
        h5AssetLists[list] = true
        paintH5ToolList(list)
        openPage("扩展", scroller)
        loadH5Assets()
    }

    private fun paintH5ToolList(list: LinearLayout) {
        list.removeAllViews()
        val assets = h5Assets
        if (assets == null) {
            list.addView(TextView(this).apply {
                text = if (h5AssetsError == null) "正在读取扩展资源…" else "资源清点读取失败：$h5AssetsError"
                textSize = 12f; setTextColor(getColor(R.color.muted_dim)); setPadding(dp(4), dp(10), dp(4), dp(10))
            })
            return
        }
        val items = assets.optJSONArray("items") ?: JSONArray()
        val entries = h5ManifestEntries()
        for (i in 0 until items.length()) {
            val a = items.optJSONObject(i) ?: continue
            list.addView(h5ToolRow(a, entries[a.optString("plugin")]), LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
            ).apply { bottomMargin = dp(10) })
        }
    }

    private fun h5ToolRow(a: JSONObject, entry: JSONObject?): View {
        val plugin = a.optString("plugin")
        val name = a.optString("name").ifBlank { plugin }
        val downloaded = h5Downloaded(plugin)
        // 有新版本＝本机已装载、服务端 version 已下发、两端指纹算出来且对不上。
        // 清单没给 version（旧守护）或还没算完本机指纹时都不亮更新，宁不误报
        val updateAvailable = downloaded && a.optString("version").isNotEmpty() &&
            h5LocalVersions.containsKey(plugin) &&
            h5LocalVersions[plugin] != a.optString("version")
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL
            background = getDrawable(R.drawable.bg_card); setPadding(dp(12), dp(12), dp(12), dp(12))
        }
        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL; setPadding(dp(2), 0, dp(8), 0)
        }
        col.addView(TextView(this).apply {
            text = name; textSize = 15f; setTextColor(getColor(R.color.white))
            setTypeface(typeface, android.graphics.Typeface.BOLD)
        })
        // 只报一个数：这份算法装载到手机要占多大（含它依赖的共用库），状态由按钮本身表达
        col.addView(TextView(this@MainActivity).apply {
            text = fmtBytes(a.optLong("totalBytes"))
            textSize = 10.5f; setTextColor(getColor(if (downloaded) R.color.green else R.color.muted_dim))
            setPadding(0, dp(3), 0, 0)
        })
        row.addView(col, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        // 有新版本：先给「更新」（就是把电脑端最新包重新拉一份盖掉旧副本），移除照旧跟在后面
        if (updateAvailable) {
            val ub = TextView(this).apply {
                text = "更新"
                textSize = 12f; setTypeface(typeface, android.graphics.Typeface.BOLD)
                gravity = Gravity.CENTER; setPadding(dp(14), dp(8), dp(14), dp(8))
                setBackgroundResource(R.drawable.btn_primary)
                setTextColor(getColor(R.color.accent_ink))
                contentDescription = "更新 $name 的本机副本"
                setOnClickListener { downloadH5Plugin(plugin, name) }
            }
            pressScale(ub)
            row.addView(ub, LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT
            ).apply { marginEnd = dp(8) })
        }
        val btn = TextView(this).apply {
            // 装载到手机了才给「移除」；没装载时是「下载」，按下就是把算法挪一份到本机
            text = if (downloaded) "移除" else "下载"
            textSize = 12f; setTypeface(typeface, android.graphics.Typeface.BOLD)
            gravity = Gravity.CENTER; setPadding(dp(14), dp(8), dp(14), dp(8))
            setBackgroundResource(if (downloaded) R.drawable.bg_inner else R.drawable.btn_primary)
            setTextColor(getColor(if (downloaded) R.color.red else R.color.accent_ink))
            contentDescription = if (downloaded) "移除 $name 的本机副本" else "下载 $name 的算法资源"
            setOnClickListener { if (downloaded) removeH5Plugin(plugin, name) else downloadH5Plugin(plugin, name) }
        }
        pressScale(btn)
        row.addView(btn, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT))
        // 点行进工具本体；滑动隔离照旧，别把手势的落点当点按
        tapOnly(row) {
            val t = entry
            if (t == null) iconlessToast("工具清单里找不到这个入口，暂时打不开",Toast.LENGTH_SHORT)
            else openTool(t)
        }
        return row
    }

    /** /h5/<相对路径> → 本机离线包里的文件；没下载或路径可疑就回 null（照常走网络回源）。 */
    private fun h5LocalFileFor(rel: String): java.io.File? {
        if (rel.isBlank() || rel.contains("..")) return null
        val head = rel.substringBefore('/')
        val f = if (head.startsWith("_")) java.io.File(h5LocalRoot, "_shared/$rel") else java.io.File(h5LocalRoot, rel)
        return if (f.isFile) f else null
    }

    private fun h5MimeOf(path: String): String = when {
        path.endsWith(".wasm") -> "application/wasm"
        path.endsWith(".js") || path.endsWith(".mjs") -> "text/javascript"
        path.endsWith(".css") -> "text/css"
        path.endsWith(".html") || path.endsWith(".htm") -> "text/html"
        path.endsWith(".json") -> "application/json"
        else -> android.webkit.MimeTypeMap.getSingleton().getMimeTypeFromExtension(
            path.substringAfterLast('.', "").lowercase()
        ) ?: "application/octet-stream"
    }

    /** H5 页全屏开关：藏页头、页面吃满整屏；退出靠右上角同一个钮或系统返回手势。 */
    private fun h5SetFullscreen(on: Boolean, bar: View, btn: ImageView) {
        h5Fullscreen = on
        h5FullscreenExit = if (on) { { h5SetFullscreen(false, bar, btn) } } else null
        bar.visibility = if (on) View.GONE else View.VISIBLE
        btn.setImageResource(if (on) R.drawable.ic_fullscreen_exit else R.drawable.ic_fullscreen)
        btn.contentDescription = if (on) "退出全屏" else "全屏"
    }

    /** 页面要方向感应：原生读加速度计，按约 30fps 推设备坐标的重力分量（单位 g）给页面。
     *  为什么不在网页里监听：WebView 加载的是明文 http，不是安全上下文，
     *  Chromium 直接不派发 deviceorientation/devicemotion，页面怎么监听都是"设备不支持"。 */
    private fun h5StartTilt(): Boolean {
        h5TiltWanted = true
        if (h5TiltListener != null) return true
        val sm = getSystemService(Context.SENSOR_SERVICE) as? SensorManager ?: return false
        val s = sm.getDefaultSensor(Sensor.TYPE_ACCELEROMETER) ?: return false
        val listener = object : SensorEventListener {
            private var lastPush = 0L
            override fun onSensorChanged(e: SensorEvent?) {
                val values = e?.values ?: return
                val now = System.currentTimeMillis()
                if (now - lastPush < 33) return      // 约 30fps：再快只会拖慢页面
                lastPush = now
                val web = h5Web ?: return
                // 发设备坐标原值，屏幕旋转补偿交给页面（同一段 JS 逻辑管两边）
                val gx = values[0]; val gy = values[1]
                runOnUiThread {
                    try { web.evaluateJavascript("window.onNativeTilt&&window.onNativeTilt($gx,$gy)", null) }
                    catch (_: Exception) {}
                }
            }
            override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) {}
        }
        if (!sm.registerListener(listener, s, SensorManager.SENSOR_DELAY_GAME)) return false
        h5TiltListener = listener
        h5TiltSensor = s
        return true
    }

    private fun h5UnbindTilt() {
        val l = h5TiltListener ?: return
        (getSystemService(Context.SENSOR_SERVICE) as? SensorManager)?.unregisterListener(l)
        h5TiltListener = null
        h5TiltSensor = null
    }

    /** 页面主动关掉感应：连"待恢复"的意愿一起清掉。 */
    private fun h5StopTilt() {
        h5TiltWanted = false
        h5UnbindTilt()
    }

    private fun openH5Page(t: JSONObject) {
        val plugin = t.optString("h5")
        val name = t.optString("name").ifBlank { plugin }
        // 未下载装载就不给用（2026-11-11 用户定）：插件必须先把资源落到本机，
        // 不做"在线回源试用"，也就不会在 WebView 里留下随手抓来的缓存副本
        if (!h5Downloaded(plugin)) {
            iconlessToast("「$name」还没下载，先去「扩展」列表下载到本机", Toast.LENGTH_LONG)
            return
        }
        val base = ControlLink.base(this)
        if (base == null) { iconlessToast("未连接守护程序",Toast.LENGTH_SHORT); return }
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(getColor(R.color.bg))
        }
        // 页头与原生子页同一套（左箭头由 mount() 统一退层），标题用清单里的 name，不写死
        val bar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(20), dp(4), dp(20), dp(2))
        }
        bar.addView(LayoutInflater.from(this).inflate(R.layout.chip_back, bar, false))
        bar.addView(TextView(this).apply {
            text = name; textSize = 15f; setTextColor(getColor(R.color.white))
            setTypeface(typeface, android.graphics.Typeface.BOLD); setPadding(dp(8), 0, 0, 0)
        }, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        // 右上角全屏开关：点了藏起本页页头，页面吃到整屏；系统状态栏不藏（状态栏藏着没法看电量）
        val fsBtn = ImageView(this).apply {
            setImageResource(R.drawable.ic_fullscreen)
            setColorFilter(getColor(R.color.muted))
            contentDescription = "全屏"
            setPadding(dp(10), dp(10), dp(10), dp(10))
            setOnClickListener { h5SetFullscreen(!h5Fullscreen, bar, this) }
            pressScale(this)
        }
        bar.addView(fsBtn, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT))
        box.addView(bar)
        h5Fullscreen = false
        h5FullscreenExit = null
        val web = newWebView(WebMode.H5)
        // TTS 逐句连播要在上一句 ended 后自动起播，不能逼用户每句再点一次
        web.settings.mediaPlaybackRequiresUserGesture = false
        web.addJavascriptInterface(H5Bridge(), "GuardNative")
        web.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView?, req: android.webkit.WebResourceRequest?): Boolean {
                val url = req?.url?.toString() ?: return true
                if (url.startsWith(base)) return false   // 插件内部跳转（含 #hash 路由）留在本页
                // 站外链接不再丢给系统浏览器：统一进 App 内置浏览器（2026-11-13 用户定）
                openUrl(url)
                return true                              // 插件页里不加载站外内容
            }

            // 离线优先：本机已下载过这份资源就直接回文件，没下的照常回源守护。
            // 只认 URL 的 path（不看 host）：局域网与隧道切地址时同一份离线包仍该命中。
            override fun shouldInterceptRequest(view: WebView?, request: android.webkit.WebResourceRequest?): android.webkit.WebResourceResponse? {
                val u = request?.url ?: return null
                val p = u.path ?: return null
                if (!p.startsWith("/h5/")) return null
                val local = h5LocalFileFor(p.removePrefix("/h5/").trim('/')) ?: return null
                return try { android.webkit.WebResourceResponse(h5MimeOf(p), null, local.inputStream()) }
                catch (_: Exception) { null }
            }
        }
        web.loadUrl("$base/h5/$plugin/index.html?android_id=${ControlLink.deviceId(this)}")
        box.addView(web, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f))
        h5Web = web
        h5ToolName = name
        openPage("h5-$plugin", box, onLeave = {
            h5StopTilt()
            h5Fullscreen = false; h5FullscreenExit = null
            h5StopCamera()
            H5ToolService.stop(this)
            h5CamOwner?.destroy(); h5CamOwner = null
            if (h5Web === web) h5Web = null
            // 退场动画期间视图还挂在窗口上：先摘下来再 destroy，否则 WebView 报"仍在附着"
            (web.parent as? ViewGroup)?.removeView(web)
            try { web.destroy() } catch (_: Exception) {}
        })
    }

    /** 注入给插件页面的设备能力桥：目前只有相机（手指跟踪要画面）与关页。
     *  @JavascriptInterface 方法跑在 WebView 的后台线程，碰 UI/权限一律先回主线程。 */
    private inner class H5Bridge {
        @android.webkit.JavascriptInterface
        fun startCamera() = runOnUiThread { h5RequestCamera(front = false) }
        /** 前置摄像头（视线焦点页用）：传感器方向与后置相反，帧要逆时针转才有正像。 */
        @android.webkit.JavascriptInterface
        fun startFrontCamera() = runOnUiThread { h5RequestCamera(front = true) }
        @android.webkit.JavascriptInterface
        fun stopCamera() = runOnUiThread { h5StopCamera() }
        /** 方向感应：有没有传感器同步答，绑定动作回主线程做（WebView 桥线程没有主 Looper）。 */
        @android.webkit.JavascriptInterface
        fun startTilt(): Boolean {
            val sm = getSystemService(Context.SENSOR_SERVICE) as? SensorManager
            val has = sm?.getDefaultSensor(Sensor.TYPE_ACCELEROMETER) != null
            if (has) runOnUiThread { h5StartTilt() }
            return has
        }
        @android.webkit.JavascriptInterface
        fun stopTilt() = runOnUiThread { h5StopTilt() }
        @android.webkit.JavascriptInterface
        fun close() = runOnUiThread { popOverlay() }
    }

    // ===== 内置浏览器（2026-11-13 用户定稿）=====
    // 口径：单标签、暗色优先、前进后退、桌面模式、首页=书签、退出即清历史、下载交电脑。
    // 与 H5 扩展共用同一套容器配置（newWebView/WebMode），但**不注入任何 JS 桥**：
    // H5 那套 GuardNative（相机/方向）在浏览器场景等于把设备能力开给任意网页。
    // 外链统一走 openUrl()：http/https 进本页，其余 scheme 交系统。
    private enum class WebMode { H5, WEB }

    private var browserWeb: WebView? = null
    private var browserInput: EditText? = null
    private var browserBookmarkBtn: ImageView? = null
    private var browserDesktopBtn: ImageView? = null
    private var browserHome: View? = null
    private var browserHomeList: LinearLayout? = null
    private var browserError: View? = null
    private var browserErrorText: TextView? = null
    private var browserDesktop = false
    private var browserMobileUa: String? = null
    private var browserCurrentUrl: String = ""

    /** 表单提交钩子用的私有前缀：网页 prompt 里的内容带这个头才认。 */
    private val SAVE_PROMPT_PREFIX = "__guard_save__"

    private val browserDesktopUa =
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 " +
            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

    /** 全局链接路由：网页、聊天、文件页里的链接都从这里过，不再各写一句 startActivity。 */
    private fun openUrl(raw: String) {
        val url = raw.trim()
        if (url.isEmpty()) return
        val scheme = try { Uri.parse(url).scheme?.lowercase() } catch (_: Exception) { null }
        if (scheme == "http" || scheme == "https") { openBrowserPage(url); return }
        // mailto/tel/intent 这类交系统；打不开就明说，不静默失败
        try { startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url))) }
        catch (_: Exception) { iconlessToast("没有能打开这个链接的应用", Toast.LENGTH_SHORT) }
    }

    /** 两种容器的唯一创建口：H5 禁缓存（只从离线包出），浏览器走默认缓存与桌面 UA。 */
    @Suppress("DEPRECATION")
    private fun newWebView(mode: WebMode): WebView {
        val web = WebView(this)
        web.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            if (mode == WebMode.H5) {
                cacheMode = android.webkit.WebSettings.LOAD_NO_CACHE
            } else {
                cacheMode = android.webkit.WebSettings.LOAD_DEFAULT
                useWideViewPort = true
                loadWithOverviewMode = true
                builtInZoomControls = true
                displayZoomControls = false
                setSupportZoom(true)
                mixedContentMode = android.webkit.WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE
                // 浏览器页不给文件域与本地内容访问：任意网页都不该读本机文件
                allowFileAccess = false
                allowContentAccess = false
                allowFileAccessFromFileURLs = false
                allowUniversalAccessFromFileURLs = false
                // 2026-11-13 修：登录完"不跳转"多半是新窗口被丢掉——
                // 单标签里由 onCreateWindow 把新窗口地址接过来在本页打开
                setSupportMultipleWindows(true)
                javaScriptCanOpenWindowsAutomatically = true
                mediaPlaybackRequiresUserGesture = true
            }
        }
        web.setBackgroundColor(getColor(R.color.bg))
        // 暗色：系统 WebView 的自带反色（新版本 WebView 已忽略 forceDark，靠下面的 JS 兜底）
        if (mode == WebMode.WEB && Build.VERSION.SDK_INT >= 29) {
            try { web.settings.forceDark = android.webkit.WebSettings.FORCE_DARK_ON } catch (_: Throwable) {}
        }
        return web
    }

    private fun openBrowserPage(startUrl: String? = null) {
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(getColor(R.color.bg))
        }
        // 顶栏（2026-11-13 用户定）：后退 / 前进 / 输入框 / 加书签 / 电脑版 / 刷新。
        // 输入框口径：像地址就直接跳，别的内容一律交给必应搜。
        val bar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(8), dp(2), dp(8), dp(2))
        }
        // 2026-11-13 用户定：整页只有一排操作栏，App 的返回钮就在这一排里，
        // 不再另起一条页头（那样等于上下两行工具条）。前进后退都不做按钮。
        bar.addView(LayoutInflater.from(this).inflate(R.layout.chip_back, bar, false))
        val input = EditText(this).apply {
            hint = "输入网址或搜索内容"
            textSize = 12.5f
            setSingleLine(true)
            inputType = android.text.InputType.TYPE_CLASS_TEXT or
                android.text.InputType.TYPE_TEXT_VARIATION_URI
            imeOptions = android.view.inputmethod.EditorInfo.IME_ACTION_GO
            setTextColor(getColor(R.color.white))
            setHintTextColor(getColor(R.color.muted_dim))
            background = getDrawable(R.drawable.bg_input)
            setPadding(dp(10), dp(8), dp(10), dp(8))
            contentDescription = "地址或搜索"
            // 只在用户真的点进输入框时全选一次，别挂在焦点变化上：
            // 输入法弹起/收起也会触发 focus 抖动，一抖就 selectAll，接着上屏的文字把前面全替掉。
            setOnClickListener { selectAll() }
            setOnEditorActionListener { _, actionId, _ ->
                val go = actionId == android.view.inputmethod.EditorInfo.IME_ACTION_GO ||
                    actionId == android.view.inputmethod.EditorInfo.IME_ACTION_DONE
                if (!go) return@setOnEditorActionListener false
                doBrowserGo()
                true
            }
            // 有些输入法不吃 IME_ACTION_GO（只给换行）：回车键也当"前往"
            setOnKeyListener { _, keyCode, event ->
                val enter = keyCode == android.view.KeyEvent.KEYCODE_ENTER ||
                    keyCode == android.view.KeyEvent.KEYCODE_NUMPAD_ENTER
                if (enter && event.action == android.view.KeyEvent.ACTION_DOWN) {
                    doBrowserGo(); true
                } else false
            }
        }
        browserInput = input
        bar.addView(input, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
            .apply { marginStart = dp(6); marginEnd = dp(4) })
        // 不再放「前往」钮（2026-11-13 用户定：输入法右下角回车就能提交），
        // 这一格宽度还给地址栏。
        // 主页：关掉当前网页回书签列表（2026-11-13 用户定：等同退出浏览器）
        bar.addView(browserBarButton(R.drawable.ic_home, "书签首页") { showBrowserHome() })
        val addBtn = browserBarButton(R.drawable.ic_plus, "加入书签") {
            if (browserCurrentUrl.isEmpty()) { iconlessToast("先打开一个网页", Toast.LENGTH_SHORT); return@browserBarButton }
            saveBrowserBookmark(browserCurrentUrl, browserWeb?.title.orEmpty())
        }
        browserBookmarkBtn = addBtn
        bar.addView(addBtn)

        // 电脑版按钮改图标（2026-11-13 用户定：手机上不展示"电脑版"字样）；
        // 开着时图标亮成主题色，关着是常态色
        val desk = browserBarButton(R.drawable.ic_desktop, "桌面模式") { toggleBrowserDesktop() }
        browserDesktopBtn = desk
        bar.addView(desk)
        box.addView(bar)

        // 内容区：WebView 与书签页叠着放（不是 GONE/VISIBLE 抢权重）。
        // 2026-11-13 实测：WebView 从 GONE 变 VISIBLE 那一下常常拿不到测量，出来是一片空白。
        val stage = FrameLayout(this)
        val web = newWebView(WebMode.WEB)
        browserWeb = web
        browserMobileUa = web.settings.userAgentString
        web.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView?, req: android.webkit.WebResourceRequest?): Boolean {
                val url = req?.url?.toString() ?: return false
                val scheme = try { Uri.parse(url).scheme?.lowercase() } catch (_: Exception) { null }
                if (scheme == "http" || scheme == "https") return false   // 留在本页
                openUrl(url)   // mailto/tel/intent… 交系统
                return true
            }

            override fun onPageStarted(view: WebView?, url: String?, favicon: android.graphics.Bitmap?) {
                browserError?.visibility = View.GONE
                url?.let { browserCurrentUrl = it; paintBrowserAddress(it) }
            }

            override fun onPageFinished(view: WebView?, url: String?) {
                url?.let { browserCurrentUrl = it; paintBrowserAddress(it); browserAutoFill(it) }
                applyBrowserDark(view)
                applyBrowserDesktopViewport(view)
                installBrowserSaveHook(view)   // 提交登录表单时把账号密码带回 App（双向的"存"）
            }

            override fun onReceivedError(view: WebView?, req: android.webkit.WebResourceRequest?,
                                         err: android.webkit.WebResourceError?) {
                // 只报主框架失败，子资源失败是常态、不拿它吓人；错误留在页面里而不是一闪而过的提示，
                // 打不开时要能看清是哪一步挂了（用户 2026-11-13 报"网页打不开"但看不到原因）。
                if (req?.isForMainFrame != true) return
                android.util.Log.w("BROWSER", "load failed: ${req.url} ${err?.description}")
                val why = err?.description?.toString().orEmpty()
                val hint = if (why.contains("ERR_CONNECTION") || why.contains("ERR_NAME") ||
                    why.contains("ERR_TIMED_OUT") || why.contains("ERR_ADDRESS")) {
                    "\n这条网络到不了这个站点（境外站点多半需要代理），不是浏览器的问题。"
                } else ""
                browserErrorText?.text = "打不开：${why.ifBlank { "网络错误" }}\n${req.url}$hint"
                browserError?.visibility = View.VISIBLE
            }
        }
        web.webChromeClient = object : android.webkit.WebChromeClient() {
            /** 新窗口（window.open / target=_blank）：开成真正的子窗口，而不是把地址搬到本页。
             *  2026-11-13 踩的坑：Google 一类 OAuth 弹窗靠 `window.opener.postMessage` 把结果交回
             *  原页面；把地址搬到本页等于把 opener 关系拆了，授权完成后弹窗那侧永远等不到回执，
             *  用户看到的就是"授权完了不跳回"。子窗口挂在 Dialog 里，opener 才成立。 */
            override fun onCreateWindow(view: WebView?, isDialog: Boolean, isUserGesture: Boolean,
                                        resultMsg: android.os.Message?): Boolean {
                // 只认真人点出来的弹窗；页面自己偷偷弹的（广告、追踪）直接丢掉，
                // 否则一个空弹层盖上来，用户会觉得"点哪都没反应"
                if (!isUserGesture) return false
                val transport = resultMsg?.obj as? WebView.WebViewTransport ?: return false
                val child = newWebView(WebMode.WEB)
                child.webViewClient = object : WebViewClient() {
                    override fun shouldOverrideUrlLoading(v: WebView?, req: android.webkit.WebResourceRequest?): Boolean {
                        val url = req?.url?.toString() ?: return false
                        val scheme = try { Uri.parse(url).scheme?.lowercase() } catch (_: Exception) { null }
                        if (scheme == "http" || scheme == "https") return false   // 弹窗自己走
                        openUrl(url)
                        return true
                    }
                }
                child.webChromeClient = object : android.webkit.WebChromeClient() {
                    override fun onCloseWindow(window: WebView?) { dismissBrowserPopup(window) }
                }
                transport.webView = child
                resultMsg.sendToTarget()
                showBrowserPopup(child)
                return true
            }

            /** 表单提交钩子会把账号密码塞进 prompt 的私有前缀送回 App。
             *  不用 @JavascriptInterface：那样等于给网页开原生调用口；prompt 只是一次单向取值，
             *  而且这里必弹原生确认框，用户不点"保存"就不落库。 */
            override fun onJsPrompt(view: WebView?, url: String?, message: String?,
                                    defaultValue: String?, result: android.webkit.JsPromptResult?): Boolean {
                result?.confirm("")            // 先放行页面：别把用户的登录提交卡住
                val msg = message.orEmpty()
                if (!msg.startsWith(SAVE_PROMPT_PREFIX)) return true
                if (savePromptOpen) return true
                val payload = try { JSONObject(msg.removePrefix(SAVE_PROMPT_PREFIX)) }
                catch (_: Exception) { return true }
                val host = browserHost(url.orEmpty()) ?: return true
                val account = payload.optString("u")
                val secret = payload.optString("p")
                if (secret.isEmpty()) return true
                if (savePromptOpen) return true
                savePromptOpen = true
                // 先跟密钥库里已有的比对：账号密码都一样就当作已保存，不再问一遍
                executor.execute {
                    var same = savedSignatures.contains(signatureOf(host, account, secret))
                    if (!same) {
                        try {
                            val token = vaultToken()
                            if (token != null) {
                                val list = ControlLink.get(this@MainActivity, "/api/v1/vault/items")
                                    .optJSONArray("items") ?: org.json.JSONArray()
                                vaultItems = list
                                val meta = vaultFindItem(host)
                                if (meta != null) {
                                    val full = ControlLink.post(this@MainActivity, "/api/v1/vault/item",
                                        JSONObject().put("id", meta.optString("id")).put("token", token)
                                    ).optJSONObject("item")
                                    same = full != null &&
                                        full.optString("account") == account &&
                                        full.optString("secret") == secret
                                }
                            }
                        } catch (_: Exception) {}
                    }
                    if (same) {
                        savedSignatures.add(signatureOf(host, account, secret))
                        runOnUiThread { savePromptOpen = false }
                        return@execute
                    }
                    runOnUiThread { confirmBrowserSave(host, account, secret) }
                }
                return true
            }

            override fun onReceivedTitle(view: WebView?, title: String?) {
                // 标题只做无障碍说明，不往输入框里写内容：输入期间任何 setText 都可能打断组合态
                (title ?: "").takeIf { it.isNotBlank() && !it.startsWith("http") }?.let { t ->
                    view?.contentDescription = t
                }
            }
        }
        // 下载交电脑：走 /api/v1/browser/download（守护侧限公网 80/443、128MB/60s），落 ~/AI/.tmp/
        web.setDownloadListener { url, _, contentDisposition, mimeType, _ ->
            if (url.startsWith("blob:") || url.startsWith("data:")) {
                iconlessToast("这类链接（blob/data）没法交给电脑下载", Toast.LENGTH_LONG)
                return@setDownloadListener
            }
            if (mimeType?.startsWith("text/html") == true && contentDisposition == null) {
                return@setDownloadListener   // 网页自己打开的内容不当下载
            }
            iconlessToast("已交给电脑下载…", Toast.LENGTH_SHORT)
            executor.execute {
                try {
                    val r = ControlLink.post(this@MainActivity, "/api/v1/browser/download",
                        JSONObject().put("url", url), 75000)
                    val name = r.optString("name").ifBlank { "文件" }
                    val days = r.optInt("expiresDays", 0)
                    runOnUiThread {
                        iconlessToast("已存到电脑 .tmp/$name" + if (days > 0) "（$days 天后自动清理）" else "",
                            Toast.LENGTH_LONG)
                    }
                } catch (e: Exception) {
                    runOnUiThread { iconlessToast("下载失败：${e.message ?: "网络错误"}", Toast.LENGTH_LONG) }
                }
            }
        }
        stage.addView(web, FrameLayout.LayoutParams(
            FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT))

        // 书签页盖在 WebView 上：没有起始地址时它就是首页（点一条或直接在输入框打字都行）
        val home = browserHomeView()
        browserHome = home
        stage.addView(home, FrameLayout.LayoutParams(
            FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT))

        // 打不开时把原因写在页面里，别只闪一个 Toast
        val errBox = TextView(this).apply {
            visibility = View.GONE
            textSize = 12f
            setTextColor(getColor(R.color.muted))
            setLineSpacing(dp(3).toFloat(), 1f)
            setPadding(dp(18), dp(24), dp(18), dp(24))
            setBackgroundColor(getColor(R.color.bg))
            contentDescription = "网页错误"
        }
        browserErrorText = errBox
        browserError = errBox
        stage.addView(errBox, FrameLayout.LayoutParams(
            FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.WRAP_CONTENT))

        box.addView(stage, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f))

        loadBrowserBookmarks()
        startUrl?.takeIf { it.isNotBlank() }?.let { showBrowserUrl(it) }
            ?: run { browserCurrentUrl = ""; paintBrowserAddress("") }

        openPage("browser", box, onLeave = {
            if (browserWeb === web) browserWeb = null
            browserInput = null
            browserBookmarkBtn = null
            browserDesktopBtn = null
            browserHome = null
            browserHomeList = null
            browserError = null
            browserErrorText = null
            browserCurrentUrl = ""
            dismissBrowserPopup(null)
            hideBrowserKeyboard()
            (web.parent as? ViewGroup)?.removeView(web)
            try { web.stopLoading(); web.loadUrl("about:blank") } catch (_: Exception) {}
            // 退出即清历史：单标签用完不留档（书签另存服务端，不受影响）
            try { web.clearHistory(); web.clearFormData() } catch (_: Exception) {}
            try { web.destroy() } catch (_: Exception) {}
        })
    }

    // ---- 密钥：浏览器的主动填充（2026-11-13 用户定）----
    // 只有宿主域名跟条目对上才动作：cookie 条目注登录态，账号密码条目填表单；填完不提交、不点登录。
    // 令牌 10 分钟、绑设备，隧道来源守护侧 403，这里静默降级（不拿"未连接"吓人）。
    private var vaultSession: String? = null
    private var vaultSessionAt = 0L
    private var vaultItems: org.json.JSONArray = org.json.JSONArray()
    private val vaultFilledHosts = HashSet<String>()

    private fun browserHost(url: String): String? = try {
        Uri.parse(url).host?.lowercase()?.removePrefix("www.")
    } catch (_: Exception) { null }

    /** 会话令牌：8 分钟内复用（服务端 10 分钟过期）。必须在后台线程调用。 */
    private fun vaultToken(): String? {
        val now = System.currentTimeMillis()
        vaultSession?.let { if (now - vaultSessionAt < 8 * 60_000) return it }
        val tok = try {
            ControlLink.post(this, "/api/v1/vault/token", JSONObject()).optString("token")
        } catch (_: Exception) { "" }
        if (tok.isEmpty()) { vaultSession = null; return null }
        vaultSession = tok
        vaultSessionAt = now
        return tok
    }

    /** host 字段支持多个域名（逗号/分号/空格/竖线分隔）：同站不同域名只存一条密码。
     *  匹配是"相等或后缀"，所以 `meta-api.com` 也能匹配 `api.meta-api.com`。 */
    private fun vaultFindItem(host: String): JSONObject? {
        for (i in 0 until vaultItems.length()) {
            val it = vaultItems.optJSONObject(i) ?: continue
            val names = it.optString("host").lowercase()
                .split(',', ';', '|', ' ', '\n')
                .map { h -> h.trim().removePrefix("www.") }
                .filter { h -> h.isNotEmpty() }
            if (names.any { h -> host == h || host.endsWith(".$h") }) return it
        }
        return null
    }

    /** 页面加载完自动填；点钥匙钮 force=true 再填一次。 */
    private fun browserAutoFill(url: String, force: Boolean = false) {
        val host = browserHost(url) ?: return
        if (!force && host in vaultFilledHosts) return
        val web = browserWeb ?: return
        executor.execute {
            try {
                val token = vaultToken() ?: return@execute
                vaultItems = ControlLink.get(this, "/api/v1/vault/items")
                    .optJSONArray("items") ?: org.json.JSONArray()
                val meta = vaultFindItem(host) ?: return@execute   // 这个站点密钥库里没有条目：什么都不做
                val item = ControlLink.post(this, "/api/v1/vault/item",
                    JSONObject().put("id", meta.optString("id")).put("token", token)
                ).optJSONObject("item") ?: return@execute
                vaultFilledHosts.add(host)
                applyVaultItem(web, meta, item, host)
            } catch (_: Exception) {
                // 未连接 / 隧道来源被拒（密钥面只走局域网）：静默跳过，不打扰看网页
            }
        }
    }

    private fun applyVaultItem(web: WebView, meta: JSONObject, item: JSONObject, host: String) {
        val host = host
        val kind = item.optString("kind").lowercase()
        val secret = item.optString("secret").trim()
        val account = item.optString("account")
        if (secret.isEmpty()) {
            runOnUiThread { iconlessToast("「${meta.optString("name")}」还没存密码", Toast.LENGTH_LONG) }
            return
        }
        runOnUiThread {
            if (kind == "cookie") {
                // 已经有同样的 cookie 就别再刷一次：点了也只是原地刷新，没有意义
                if (injectVaultCookies(host, secret)) {
                    web.reload()
                    iconlessToast("已注入 $host 的登录态，正在刷新", Toast.LENGTH_SHORT)
                } else {
                    iconlessToast("$host 的登录态已经在里面了，不用重复注入", Toast.LENGTH_SHORT)
                }
            } else {
                web.evaluateJavascript(browserFillJs(account, secret)) { r ->
                    // pending = 表单还没渲染出来，页面里自己会重试，不用打扰用户
                    when {
                        r?.contains("ok") == true -> iconlessToast("已填入 $host 的账号密码", Toast.LENGTH_SHORT)
                        r?.contains("pending") == true -> Unit
                        else -> iconlessToast("这个页面没找到密码框", Toast.LENGTH_SHORT)
                    }
                }
            }
        }
    }

    /** 填表：只赋值 + 派发 input/change（框架表单才认），绝不 submit。
     *  页面是 SPA 时表单晚于 onPageFinished 才渲染，所以没找到密码框就每 0.5 秒重试、最多 8 秒；
     *  已经填过的（value 非空）不再覆盖，免得盖掉用户自己刚敲的字。 */
    private fun browserFillJs(account: String, secret: String): String {
        val u = org.json.JSONObject.quote(account)
        val p = org.json.JSONObject.quote(secret)
        return "(function(u,p){try{" +
            "function set(el,v){var d=Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value');" +
            "if(d&&d.set)d.set.call(el,v);else el.value=v;" +
            "el.dispatchEvent(new Event('input',{bubbles:true}));el.dispatchEvent(new Event('change',{bubbles:true}));}" +
            "function fill(){var pw=document.querySelector('input[type=password]');if(!pw)return 'nopw';" +
            "if(pw.value)return 'ok';" +   // 已经有内容：不覆盖
            "var f=pw.form||document;" +
            "var list=[].slice.call(f.querySelectorAll('input')).filter(function(e){" +
            "return e.type!=='password'&&e.offsetParent!==null&&(e.type==='text'||e.type==='email'||e.type==='tel'||e.type==='');});" +
            "if(u&&list.length&&!list[0].value)set(list[0],u);set(pw,p);return 'ok';}" +
            "if(fill()==='ok')return 'ok';" +
            "var n=0;var t=setInterval(function(){n++;if(fill()==='ok'||n>=16)clearInterval(t);},500);" +
            "return 'pending';}catch(e){return 'err';}})($u,$p)"
    }

    /** cookie 条目：把登录态写进 CookieManager（很多站点只认会话，不认密码框）。
     *  返回 true 表示这次确实写进了新 cookie，调用方据此决定要不要刷新。 */
    private fun injectVaultCookies(host: String, cookie: String): Boolean {
        val cm = android.webkit.CookieManager.getInstance()
        val base = "https://$host/"
        val existing = try { cm.getCookie(base).orEmpty() } catch (_: Exception) { "" }
        var changed = false
        for (piece in cookie.split(';')) {
            val kv = piece.trim()
            val eq = kv.indexOf('=')
            if (eq <= 0) continue                 // 没有名或没有值的一律跳过
            if (kv.length > 4000) continue
            if (existing.contains(kv)) continue   // 已经有，不重复写
            cm.setCookie(base, "$kv; path=/")
            changed = true
        }
        if (changed) cm.flush()
        return changed
    }

    /** 输入框口径（2026-11-13 用户定）：像地址就直接跳，否则用必应搜。
     *  域名/IP/localhost 后面带端口也认；补协议时内网地址用 http（https 多半连不上）。 */
    private fun browserUrlFor(raw: String): String {
        val s = raw.trim()
        if (s.isEmpty()) return ""
        if (s.startsWith("https://") || s.startsWith("http://")) return s
        // 其它 scheme（file:/javascript:/intent:）一律不当地址，走搜索，避免网页被本地协议带跑
        val ip = Regex("^\\d{1,3}(\\.\\d{1,3}){3}(:\\d+)?(/.*)?$")
        val local = Regex("^localhost(:\\d+)?(/.*)?$", RegexOption.IGNORE_CASE)
        val host = Regex("^([a-zA-Z0-9-]+\\.)+[a-zA-Z]{2,}(:\\d+)?(/.*)?$")
        return when {
            ip.matches(s) || local.matches(s) -> "http://$s"
            host.matches(s) -> "https://$s"
            else -> "https://www.bing.com/search?q=" + java.net.URLEncoder.encode(s, "UTF-8")
        }
    }

    private fun doBrowserGo() {
        val raw = browserInput?.text?.toString().orEmpty()
        val url = browserUrlFor(raw)
        if (url.isEmpty()) { iconlessToast("先输入网址或要搜的内容", Toast.LENGTH_SHORT); return }
        showBrowserUrl(url)
    }

    /** 收键盘只针对地址栏自己（2026-11-13 用户报"网页里输入一个字就被清空"）：
     *  守护这边一调 hideSoftInputFromWindow，收的是整个窗口的输入法，网页输入框正连着同一份
     *  输入法，组合态被打断就成了"敲一个字母断一次"。所以地址栏没焦点时一律什么都不做。 */
    private fun hideBrowserKeyboard() {
        val v = browserInput ?: return
        if (!v.hasFocus()) return
        try {
            (getSystemService(INPUT_METHOD_SERVICE) as android.view.inputmethod.InputMethodManager)
                .hideSoftInputFromWindow(v.windowToken, 0)
            v.clearFocus()
        } catch (_: Exception) {}
    }

    /** 地址栏回填：输入框有焦点时不动它（用户正在打字）。
     *  已经收藏过的页面不再露「加书签」——重复添加只会多一条同样的书签。 */
    private fun paintBrowserAddress(url: String) {
        val input = browserInput
        if (input != null && !input.hasFocus()) {
            input.setText(url)
            input.setSelection(0)
        }
        val marked = url.isNotEmpty() && browserBookmarked(url)
        browserBookmarkBtn?.visibility = if (url.isEmpty() || marked) View.GONE else View.VISIBLE
    }

    private fun browserBarButton(iconRes: Int, desc: String, rotate: Float = 0f,
                                 onClick: () -> Unit): ImageView = ImageView(this).apply {
        setImageResource(iconRes)
        setColorFilter(getColor(R.color.fg_soft))
        contentDescription = desc
        rotation = rotate
        setPadding(dp(9), dp(9), dp(9), dp(9))
        pressScale(this)
        tapOnly(this) { onClick() }
        layoutParams = LinearLayout.LayoutParams(dp(34), dp(34))
    }

    private var browserPopup: android.app.Dialog? = null

    /** 子窗口：满屏 Dialog + 右上角关闭；关闭即销毁，不留在内存里。
     *  用真窗口是为了保住 `window.opener`（OAuth 回执靠它回来）。 */
    private fun showBrowserPopup(child: WebView) {
        dismissBrowserPopup(null)
        val root = FrameLayout(this).apply { setBackgroundColor(getColor(R.color.bg)) }
        root.addView(child, FrameLayout.LayoutParams(
            FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT))
        val close = ImageView(this).apply {
            setImageResource(R.drawable.ic_close)
            setColorFilter(getColor(R.color.fg_soft))
            contentDescription = "关闭"
            setPadding(dp(8), dp(8), dp(8), dp(8))
            setBackgroundColor(getColor(R.color.card))
            setOnClickListener { dismissBrowserPopup(child) }
        }
        root.addView(close, FrameLayout.LayoutParams(dp(36), dp(36)).apply {
            gravity = Gravity.TOP or Gravity.END
            topMargin = dp(6); marginEnd = dp(6)
        })
        val d = android.app.Dialog(this, android.R.style.Theme_DeviceDefault_NoActionBar)
        d.setContentView(root)
        d.setCanceledOnTouchOutside(false)
        d.setOnDismissListener { try { child.destroy() } catch (_: Exception) {} }
        d.show()
        d.window?.setLayout(android.view.ViewGroup.LayoutParams.MATCH_PARENT,
            android.view.ViewGroup.LayoutParams.MATCH_PARENT)
        browserPopup = d
    }

    private fun dismissBrowserPopup(child: WebView?) {
        val d = browserPopup ?: return
        browserPopup = null
        try { d.dismiss() } catch (_: Exception) {}
        if (child != null) { try { child.destroy() } catch (_: Exception) {} }
    }

    private var savePromptOpen = false
    /** 本会话刚存过的「域名+账号+密码」签名：页面自动重提交时别再弹第二遍。 */
    private val savedSignatures = HashSet<String>()

    private fun signatureOf(host: String, account: String, secret: String): String =
        "$host|$account|$secret" 

    /** 给页面装一次性的"提交时抓账号密码"钩子：只装在含密码框的表单上，
     *  提交那一刻通过 prompt 私有前缀送回 App，再由用户点确认才入库。 */
    private fun installBrowserSaveHook(web: WebView?) {
        if (web == null) return
        web.evaluateJavascript(
            "(function(){try{if(window.__guardSaveHook)return;window.__guardSaveHook=true;" +
                "document.addEventListener('submit',function(ev){" +
                "try{var f=ev.target;if(!f||f.tagName!=='FORM')return;" +
                "var p=f.querySelector('input[type=password]');if(!p||!p.value)return;" +
                "if(window.__guardSaveSent)return;window.__guardSaveSent=true;" +
                "var u='';var c=[].slice.call(f.querySelectorAll('input')).filter(function(e){" +
                "return e.type!=='password'&&e.offsetParent!==null&&(e.type==='text'||e.type==='email'||e.type==='tel');});" +
                "if(c.length)u=c[0].value||'';" +
                "prompt('__guard_save__'+JSON.stringify({u:u,p:p.value}));" +
                "}catch(e){}},true);}catch(e){}})()", null)
    }

    /** 保存确认：主机名+账号给用户看一眼，点「保存」才写进密钥库（同站点覆盖更新）。 */
    private fun confirmBrowserSave(host: String, account: String, secret: String) {
        val root = LayoutInflater.from(this).inflate(R.layout.dialog_confirm, null)
        val d = showDialog(root)
        root.findViewById<TextView>(R.id.dg_title).text =
            "保存 $host 的登录密码？" + if (account.isNotBlank()) "\n账号：$account" else ""
        root.findViewById<TextView>(R.id.dg_cancel).apply {
            text = "不保存"
            setOnClickListener { d.dismiss() }
        }
        root.findViewById<TextView>(R.id.dg_ok).apply {
            text = "保存"
            setOnClickListener {
                d.dismiss()
                executor.execute {
                    try {
                        val token = vaultToken() ?: return@execute
                        val list = ControlLink.get(this@MainActivity, "/api/v1/vault/items")
                            .optJSONArray("items") ?: org.json.JSONArray()
                        // 命中已有条目就沿用它的名字/域名/种类：一条密码可能绑着多个域名
                        // （如 cn.meta-api.vip,meta-api.com），不能被这次登录的 host 覆盖掉
                        var meta: JSONObject? = null
                        for (i in 0 until list.length()) {
                            val it = list.optJSONObject(i) ?: continue
                            val names = it.optString("host").lowercase().split(',', ';', '|', ' ', '\n')
                                .map { h -> h.trim().removePrefix("www.") }
                            if (names.any { h -> h == host || host.endsWith(".$h") }) { meta = it; break }
                        }
                        val body = JSONObject()
                            .put("token", token)
                            .put("name", meta?.optString("name")?.ifBlank { host } ?: host)
                            .put("kind", meta?.optString("kind")?.ifBlank { "password" } ?: "password")
                            .put("host", meta?.optString("host")?.ifBlank { host } ?: host)
                            .put("account", account).put("secret", secret)
                            .put("note", meta?.optString("note")?.ifBlank { "浏览器登录时记住" } ?: "浏览器登录时记住")
                        meta?.optString("id")?.takeIf { it.isNotEmpty() }?.let { body.put("id", it) }
                        ControlLink.post(this@MainActivity, "/api/v1/vault/item/save", body)
                        savedSignatures.add(signatureOf(host, account, secret))
                        vaultFilledHosts.remove(host)
                        runOnUiThread { iconlessToast("已保存 $host 的账号密码", Toast.LENGTH_SHORT) }
                    } catch (e: Exception) {
                        runOnUiThread { iconlessToast("保存失败：${e.message ?: "网络错误"}", Toast.LENGTH_LONG) }
                    }
                }
            }
        }
        d.setOnDismissListener { savePromptOpen = false }
        d.show()
    }

    /** 主页（2026-11-13 用户定）：把当前网页清掉再回书签列表——
     *  载空白、清历史、清表单，页面本身留着当书签容器，效果等同退出这次浏览。 */
    private fun showBrowserHome() {
        browserWeb?.let { w ->
            try {
                w.stopLoading()
                w.loadUrl("about:blank")
                w.clearHistory()
                w.clearFormData()
            } catch (_: Exception) {}
        }
        browserCurrentUrl = ""
        browserError?.visibility = View.GONE
        browserHome?.visibility = View.VISIBLE
        browserInput?.setText("")
        browserBookmarkBtn?.visibility = View.GONE
        vaultFilledHosts.clear()   // 关掉网页等于重开，下次进同一站点还要再填一次
        hideBrowserKeyboard()
    }

    private fun showBrowserUrl(url: String) {
        val web = browserWeb ?: return
        browserHome?.visibility = View.GONE
        browserError?.visibility = View.GONE
        web.visibility = View.VISIBLE
        hideBrowserKeyboard()
        web.loadUrl(url)
    }

    private fun toggleBrowserDesktop() {
        browserDesktop = !browserDesktop
        val web = browserWeb ?: return
        web.settings.userAgentString = if (browserDesktop) browserDesktopUa else browserMobileUa
        web.settings.useWideViewPort = true
        web.settings.loadWithOverviewMode = browserDesktop
        browserDesktopBtn?.let {
            it.setColorFilter(getColor(if (browserDesktop) R.color.accent else R.color.fg_soft))
            it.contentDescription = if (browserDesktop) "手机版" else "桌面模式"
        }
        web.reload()
    }

    /** 桌面模式补一刀 viewport：光改 UA 很多站点仍是移动布局。 */
    private fun applyBrowserDesktopViewport(web: WebView?) {
        if (web == null || !browserDesktop) return
        web.evaluateJavascript(
            "(function(){try{var m=document.querySelector('meta[name=viewport]');" +
                "if(!m){m=document.createElement('meta');m.name='viewport';document.head.appendChild(m);}" +
                "m.setAttribute('content','width=1280');}catch(e){}})()", null)
    }

    /** 暗色兜底：只对白底页面反色，已自带暗色的站点不重复处理（否则会把暗色翻成亮的）。 */
    private fun applyBrowserDark(web: WebView?) {
        if (web == null) return
        web.evaluateJavascript(
            "(function(){try{" +
                "var el=document.body||document.documentElement;" +
                "var bg=getComputedStyle(el).backgroundColor||'';" +
                "var m=bg.match(/(\\d+)[,\\s]+(\\d+)[,\\s]+(\\d+)/);" +
                "var lum=m?(0.299*+m[1]+0.587*+m[2]+0.114*+m[3])/255:1;" +
                "if(lum<0.5)return;" +
                "var s=document.getElementById('__guard_dark');" +
                "if(!s){s=document.createElement('style');s.id='__guard_dark';" +
                "(document.head||document.documentElement).appendChild(s);}" +
                "s.textContent='html{filter:invert(1) hue-rotate(180deg)!important;background:#000!important}" +
                "img,video,picture,canvas,iframe,[style*=\"background-image\"]{filter:invert(1) hue-rotate(180deg)!important}';" +
                "}catch(e){}})()", null)
    }

    // ---- 书签：服务端一份、多设备共用；浏览器首页就是这张表 ----
    private var browserBookmarks: org.json.JSONArray = org.json.JSONArray()

    private fun browserBookmarked(url: String): Boolean {
        for (i in 0 until browserBookmarks.length()) {
            if (browserBookmarks.optJSONObject(i)?.optString("url") == url) return true
        }
        return false
    }

    private fun loadBrowserBookmarks() {
        browserHomeList?.let { host ->
            host.removeAllViews()
            host.addView(TextView(this).apply {
                text = "正在读取书签…"; textSize = 12f; setTextColor(getColor(R.color.muted_dim))
                setPadding(dp(4), dp(10), dp(4), dp(10))
            })
        }
        executor.execute {
            try {
                val r = ControlLink.get(this, "/api/v1/browser/bookmarks")
                val arr = r.optJSONArray("items") ?: org.json.JSONArray()
                runOnUiThread {
                    browserBookmarks = arr
                    paintBrowserBookmarks()
                }
            } catch (e: Exception) {
                runOnUiThread {
                    browserHomeList?.let { host ->
                        host.removeAllViews()
                        host.addView(TextView(this).apply {
                            text = "书签读取失败：${e.message ?: "网络错误"}"
                            textSize = 12f; setTextColor(getColor(R.color.muted_dim))
                            setPadding(dp(4), dp(10), dp(4), dp(10))
                        })
                    }
                }
            }
        }
    }

    private fun paintBrowserBookmarks() {
        val host = browserHomeList ?: return
        host.removeAllViews()
        if (browserBookmarks.length() == 0) {
            host.addView(TextView(this).apply {
                text = "还没有书签。打开网页后点右上角「＋」把当前页存进来，书签存在电脑上、多设备共用。"
                textSize = 12f; setTextColor(getColor(R.color.muted_dim)); setLineSpacing(dp(3).toFloat(), 1f)
                setPadding(dp(4), dp(10), dp(4), dp(10))
            })
            return
        }
        for (i in 0 until browserBookmarks.length()) {
            val b = browserBookmarks.optJSONObject(i) ?: continue
            val url = b.optString("url")
            val title = b.optString("title").ifBlank { url }
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                background = getDrawable(R.drawable.bg_card)
                setPadding(dp(14), dp(10), dp(14), dp(10))
                contentDescription = title
                tapOnly(this) { showBrowserUrl(url) }
                setOnLongClickListener { confirmBrowserBookmarkDelete(b.optString("id"), title); true }
            }
            row.addView(TextView(this).apply {
                text = title; textSize = 14.5f; setTextColor(getColor(R.color.white))
                maxLines = 1; ellipsize = android.text.TextUtils.TruncateAt.END
            })
            row.addView(TextView(this).apply {
                text = try { Uri.parse(url).host ?: url } catch (_: Exception) { url }
                textSize = 10f; setTextColor(getColor(R.color.muted_dim))
                maxLines = 1; ellipsize = android.text.TextUtils.TruncateAt.END
                setPadding(0, dp(2), 0, 0)
            })
            host.addView(row, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT).apply { bottomMargin = dp(6) })
        }
    }

    private fun browserHomeView(): View {
        val scroll = ScrollView(this).apply { isFillViewport = true; clipToPadding = false }
        // 书签页只放列表（2026-11-13 用户定：不要任何标题/说明文字）
        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(12), dp(8), dp(12), dp(12))
        }
        val list = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        browserHomeList = list
        col.addView(list)
        scroll.addView(col)
        return scroll
    }

    private fun saveBrowserBookmark(url: String, title: String) {
        executor.execute {
            try {
                val body = JSONObject().put("url", url).put("title", title.take(120))
                ControlLink.post(this, "/api/v1/browser/bookmarks/save", body)
                runOnUiThread { iconlessToast("已加入书签", Toast.LENGTH_SHORT); loadBrowserBookmarks() }
            } catch (e: Exception) {
                runOnUiThread { iconlessToast("加书签失败：${e.message ?: "网络错误"}", Toast.LENGTH_LONG) }
            }
        }
    }

    private fun confirmBrowserBookmarkDelete(id: String, title: String) {
        if (id.isEmpty()) return
        val root = LayoutInflater.from(this).inflate(R.layout.dialog_confirm, null)
        val d = showDialog(root)
        root.findViewById<TextView>(R.id.dg_title).text = "删除书签「$title」？"
        root.findViewById<TextView>(R.id.dg_cancel).apply { text = "取消"; setOnClickListener { d.dismiss() } }
        root.findViewById<TextView>(R.id.dg_ok).apply {
            text = "删除"
            setOnClickListener {
                d.dismiss()
                executor.execute {
                    try {
                        ControlLink.post(this@MainActivity, "/api/v1/browser/bookmarks/delete",
                            JSONObject().put("id", id))
                        runOnUiThread { loadBrowserBookmarks() }
                    } catch (e: Exception) {
                        runOnUiThread { iconlessToast("删除失败：${e.message ?: "网络错误"}", Toast.LENGTH_LONG) }
                    }
                }
            }
        }
        d.show()
    }

    private fun h5RequestCamera(front: Boolean) {
        if (h5CameraOn && h5CameraFront == front) return
        h5StopCamera()   // 前后切换必须重新绑定
        h5CameraFront = front
        if (ContextCompat.checkSelfPermission(this@MainActivity, android.Manifest.permission.CAMERA)
            == PackageManager.PERMISSION_GRANTED) h5BindCamera(front)
        else h5CameraPermission.launch(android.Manifest.permission.CAMERA)
    }

    private fun h5BindCamera(front: Boolean) {
        if (h5CameraOn) return
        val future = androidx.camera.lifecycle.ProcessCameraProvider.getInstance(this)
        future.addListener({
            try {
                val provider = future.get()
                val analysis = androidx.camera.core.ImageAnalysis.Builder()
                    .setBackpressureStrategy(androidx.camera.core.ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
                    .setTargetResolution(android.util.Size(640, 360))
                    .build()
                analysis.setAnalyzer(h5FrameExecutor) { image ->
                    try {
                        if (!h5CameraOn) return@setAnalyzer
                        // 前置传感器方向相反：后置顺时针 90° 出正像，前置要逆时针（270）
                        val enc = FrameEncoder.encode(image, 55, rotate = if (front) 270 else 90)
                        val now = System.currentTimeMillis()
                        // 约 11fps 注入：预览够顺，推帧上限 8fps 由页面自己节流
                        if (enc != null && now - h5LastInjectAt >= 90) {
                            h5LastInjectAt = now
                            val fid = h5FrameId.incrementAndGet()
                            val json = JSONObject()
                                .put("jpeg", Base64.encodeToString(enc.jpeg, Base64.NO_WRAP))
                                .put("w", enc.width).put("h", enc.height)
                                .put("frameId", fid).put("captureNs", image.imageInfo.timestamp)
                            val js = "window.onNativeFrame&&onNativeFrame($json)"
                            runOnUiThread { h5Web?.evaluateJavascript(js, null) }
                        }
                    } catch (_: Exception) {
                    } finally { image.close() }
                }
                provider.unbindAll()
                val selector = if (front) androidx.camera.core.CameraSelector.DEFAULT_FRONT_CAMERA
                               else androidx.camera.core.CameraSelector.DEFAULT_BACK_CAMERA
                val owner = h5CamOwner ?: H5CamOwner().also { h5CamOwner = it }
                provider.bindToLifecycle(owner, selector, analysis)
                h5CameraProvider = provider
                h5CameraOn = true
                // 相机权限此刻已授予，可以安全地以 camera 型前台服务保活（退后台继续出帧）
                H5ToolService.start(this@MainActivity, h5ToolName)
            } catch (e: Throwable) {
                iconlessToast("相机绑定失败：${e.message}",Toast.LENGTH_LONG)
            }
        }, ContextCompat.getMainExecutor(this))
    }

    private fun h5StopCamera() {
        h5CameraOn = false
        try { h5CameraProvider?.unbindAll() } catch (_: Exception) {}
    }

    /** 通用表单：控件按清单声明生成、默认值预填；提交调该工具端点，结果就地诚实显示。 */
    private fun showToolForm(name: String, ep: JSONObject, params: JSONArray) {
        val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(20), dp(4), dp(20), dp(8)) }
        val collect = ArrayList<() -> Pair<String, Any?>>()
        val requiredOk = ArrayList<() -> Boolean>()
        for (i in 0 until params.length()) {
            val p = params.optJSONObject(i) ?: continue
            val key = p.optString("key")
            val label = p.optString("label").ifBlank { key }
            val required = p.optBoolean("required")
            box.addView(TextView(this).apply { text = if (required) "$label（必填）" else label; textSize = 12f; setTextColor(getColor(R.color.muted_dim)); setPadding(0, dp(6), 0, dp(4)) })
            when (p.optString("type")) {
                "select" -> {
                    val options = p.optJSONArray("options") ?: JSONArray()
                    val labels = (0 until options.length()).map { options.optJSONObject(it)?.optString("label") ?: "" }
                    val spinner = Spinner(this)
                    spinner.adapter = ArrayAdapter(this@MainActivity, android.R.layout.simple_spinner_dropdown_item, labels)
                    val def = p.optString("default")
                    for (j in 0 until options.length()) if (options.optJSONObject(j)?.optString("value") == def) spinner.setSelection(j)
                    box.addView(spinner)
                    collect.add { key to options.optJSONObject(spinner.selectedItemPosition)?.optString("value") }
                }
                "slider" -> {
                    val lo = p.optDouble("min", 0.0)
                    val hi = p.optDouble("max", 1.0)
                    val step = p.optDouble("step", 0.1).takeIf { it > 0 } ?: 0.1
                    val steps = ((hi - lo) / step).toInt().coerceAtLeast(1)
                    val value = TextView(this).apply { textSize = 13f; setTextColor(getColor(R.color.white)) }
                    val bar = SeekBar(this).apply { max = steps }
                    fun cur(): Double = lo + bar.progress * step
                    bar.setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
                        override fun onProgressChanged(s: SeekBar?, v: Int, fromUser: Boolean) { value.text = fmtSlider(cur()) }
                        override fun onStartTrackingTouch(s: SeekBar?) {}
                        override fun onStopTrackingTouch(s: SeekBar?) {}
                    })
                    bar.progress = ((p.optDouble("default", lo) - lo) / step).toInt().coerceIn(0, steps)
                    value.text = fmtSlider(cur())
                    box.addView(value)
                    box.addView(bar)
                    collect.add { key to cur() }
                }
                "textarea" -> {
                    val et = EditText(this).apply {
                        setText(p.optString("default")); minLines = 3; gravity = Gravity.TOP or Gravity.START
                        textSize = 14f; setTextColor(getColor(R.color.white))
                        background = getDrawable(R.drawable.bg_input); setPadding(dp(10), dp(8), dp(10), dp(8))
                    }
                    box.addView(et, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT))
                    collect.add { key to et.text.toString().trim() }
                    if (required) requiredOk.add { et.text.toString().isNotBlank() }
                }
                else -> {  // text
                    val et = EditText(this).apply {
                        setText(p.optString("default")); maxLines = 1
                        textSize = 14f; setTextColor(getColor(R.color.white))
                        background = getDrawable(R.drawable.bg_input); setPadding(dp(10), dp(8), dp(10), dp(8))
                    }
                    box.addView(et, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT))
                    collect.add { key to et.text.toString().trim() }
                    if (required) requiredOk.add { et.text.toString().isNotBlank() }
                }
            }
        }
        val result = ToolResultView(box)
        val dialog = AlertDialog.Builder(this, R.style.AppDialog).setTitle(name)
            .setView(ScrollView(this).apply { addView(box) })
            .setPositiveButton("执行", null).setNegativeButton("关闭", null).create()
        dialog.setOnShowListener {
            dialog.window?.setBackgroundDrawableResource(R.drawable.bg_dialog)
            dialog.getButton(AlertDialog.BUTTON_POSITIVE)?.apply { setTextColor(getColor(R.color.accent)); isAllCaps = false }
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                if (requiredOk.any { check -> !check() }) { result.fail("必填项还没填"); return@setOnClickListener }
                val body = JSONObject()
                collect.forEach { val (k, v) = it(); if (v != null) body.put(k, v) }
                dialog.getButton(AlertDialog.BUTTON_POSITIVE).isEnabled = false
                result.busy()
                submitTool(ep, body, result) { dialog.getButton(AlertDialog.BUTTON_POSITIVE).isEnabled = true }
            }
        }
        dialog.setOnDismissListener { stopToolAudio() }
        dialog.show()
    }

    /** 提交执行：读超时给足 130 秒（音色合成实测 10-30 秒、守护侧硬上限 120 秒）。 */
    private fun submitTool(ep: JSONObject, body: JSONObject, result: ToolResultView, onDone: (() -> Unit)? = null) {
        val method = ep.optString("method", "POST").uppercase()
        val path = ep.optString("path")
        if (path.isEmpty()) { result.fail("清单缺少执行端点"); onDone?.invoke(); return }
        request(method, path, if (method == "GET") null else body.toString(), 130_000) { resp, error -> runOnUiThread {
            onDone?.invoke()
            if (error != null) { result.fail(error); return@runOnUiThread }
            result.success(try { JSONObject(resp ?: "") } catch (e: Exception) { null })
        } }
    }

    /** 结果区：执行中→完成（回包带 url 就出播放器）/失败；状态一律以真实回包为准，不猜。 */
    private inner class ToolResultView(private val box: LinearLayout) {
        private val status = TextView(this@MainActivity).apply { textSize = 13f; setTextColor(getColor(R.color.white)); setPadding(0, dp(10), 0, 0) }
        private val player = LinearLayout(this@MainActivity).apply { orientation = LinearLayout.HORIZONTAL; setPadding(0, dp(8), 0, 0); visibility = View.GONE }
        private val playBtn = TextView(this@MainActivity).apply { text = "▶ 播放"; textSize = 13f; setTextColor(getColor(R.color.white)); gravity = Gravity.CENTER; background = getDrawable(R.drawable.btn_primary); setPadding(dp(14), dp(8), dp(14), dp(8)) }
        private val stopBtn = TextView(this@MainActivity).apply { text = "⏹ 停止"; textSize = 13f; setTextColor(getColor(R.color.muted)); gravity = Gravity.CENTER; background = getDrawable(R.drawable.btn_quiet); setPadding(dp(14), dp(8), dp(14), dp(8)) }
        private var url = ""
        init {
            box.addView(status)
            player.addView(playBtn, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = dp(6) })
            player.addView(stopBtn, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
            box.addView(player)
            playBtn.setOnClickListener { playToolAudio(url, playBtn) }
            stopBtn.setOnClickListener { stopToolAudio(); playBtn.text = "▶ 播放" }
        }
        fun busy() { player.visibility = View.GONE; status.setTextColor(getColor(R.color.white)); status.text = "执行中…（可能要等一会儿）" }
        fun fail(msg: String) { player.visibility = View.GONE; status.setTextColor(getColor(R.color.red)); status.text = "✗ 失败：$msg" }
        fun success(json: JSONObject?) {
            status.setTextColor(getColor(R.color.green))
            var text = "✓ 完成"
            val seconds = json?.opt("seconds")
            if (seconds != null && seconds != JSONObject.NULL) text += " · ${seconds}s"
            status.text = text
            val u = json?.optString("url").orEmpty()
            if (u.isNotEmpty()) { url = u; player.visibility = View.VISIBLE }
        }
    }

    /** 播放音频：回包 url 是相对路径，按 App 手上的守护基址（局域网/隧道同一机制）拼绝对地址，MediaPlayer 播 wav。 */
    private fun playToolAudio(url: String, playBtn: TextView) {
        stopToolAudio()
        if (url.isEmpty()) return
        val base = resolvedBase ?: run { playBtn.text = "守护地址未就绪"; return }
        val p = MediaPlayer()
        toolPlayer = p
        playBtn.text = "缓冲…"
        p.setOnPreparedListener { it.start(); playBtn.text = "播放中" }
        p.setOnCompletionListener { playBtn.text = "▶ 播放" }
        p.setOnErrorListener { _, _, _ -> playBtn.text = "播放失败"; true }
        // 播声请求必须带 X-Android-ID：管理面对非回环来源按设备白名单校验，裸 URL 会被 401 拦下
        try { p.setDataSource(this, android.net.Uri.parse(base + url), mapOf("X-Android-ID" to deviceId())) } catch (e: Exception) { playBtn.text = "播放失败"; stopToolAudio(); return }
        p.prepareAsync()
    }

    private fun stopToolAudio() {
        toolPlayer?.let { try { it.stop() } catch (_: Exception) {}; it.release() }
        toolPlayer = null
    }

    /** 滑条当前值展示：去掉浮点长尾（0.5 / 1 / 2）。 */
    private fun fmtSlider(v: Double): String =
        String.format(Locale.US, "%.4f", v).trimEnd('0').trimEnd('.').ifBlank { "0" }

    /** 自动拉起行渲染：开关与副文案跟随守护真相；开启时服务卡隐藏启停按钮（由 addCard 判定）。还没读到真相时开关禁用+呼吸动画，绝不谎称"关"。 */
    private fun paintAutoRelaunch() {
        val on = autoRelaunch
        val sw = autoRelaunchSwitch
        if (on == null) {
            // Switch 没有真正的第三态：未知时隐藏开关本体，只显示加载文案，绝不让默认 false 冒充“关”。
            sw?.visibility = View.INVISIBLE
            sw?.isEnabled = false
            sw?.contentDescription = "保活状态读取中"
            sw?.startAnimation(android.view.animation.AnimationUtils.loadAnimation(this, R.anim.skeleton_pulse))
            autoRelaunchDetail?.text = "读取守护保活状态…"
            autoRelaunchDetail?.startAnimation(android.view.animation.AnimationUtils.loadAnimation(this, R.anim.skeleton_pulse))
            return
        }
        sw?.visibility = View.VISIBLE
        autoRelaunchDetail?.clearAnimation()
        sw?.clearAnimation(); sw?.alpha = 1f
        sw?.isEnabled = !autoRelaunchBusy
        sw?.isChecked = on
        autoRelaunchDetail?.text = if (on) "开 · 退出即拉回 · 禁手动停" else "关 · 手动停止会保持"
    }

    /** 切守护侧保活总开关；进行中防重入，结果一律以回包后的 /status 重画为准。 */
    private fun postAutoRelaunch(on: Boolean) {
        if (autoRelaunchBusy) return
        autoRelaunchBusy = true
        autoRelaunchSwitch?.isEnabled = false
        request("POST", "/api/v1/services/auto-relaunch", JSONObject().put("enabled", on).toString()) { _, error -> runOnUiThread {
            autoRelaunchBusy = false
            autoRelaunchSwitch?.isEnabled = true
            if (error != null) iconlessToast("切换失败：$error",Toast.LENGTH_SHORT)
            refresh()
        } }
    }

    /**
     * 首页设备组：平板/手机一排两半，繁忙态为只读展示（开=空闲、关=繁忙），
     * 繁忙的设备构建安装与落设备测试一律止步。渲染真相始终来自守护 /status
     * （devices[]：busy/self 由守护按请求令牌与繁忙清单判定），App 不自行猜测
     * 繁忙态、也不自行判定「本机」；繁忙切换接口已由守护侧删除，
     * 卡片不再发任何切换指令。
     */
    private fun paintDeviceCards(root: View) {
        deviceStates.forEach { renderDeviceCard(root, it) }
    }

    /** 指标值提取：没加载出来时是"读取中…"（配呼吸动画），只有守护真实回过失败才允许"不可用"。 */
    private fun metricValue(metrics: String, key: String): String {
        val value = when (key) {
            "cpu" -> Regex("CPU\\s+([^ ·]+)").find(metrics)?.groupValues?.get(1)
            "temp" -> Regex("温度\\s+([^ ·]+)").find(metrics)?.groupValues?.get(1)
            "memory" -> Regex("内存\\s+([^ ·]+)").find(metrics)?.groupValues?.get(1)
            else -> Regex("电量\\s+([^ ·]+)").find(metrics)?.groupValues?.get(1)
        } ?: if (metrics.startsWith("正在")) "读取中…" else "不可用"
        return value
    }

    private fun metricLabel(label: String, metrics: String, key: String): String {
        val value = when (key) {
            "cpu" -> Regex("CPU\\s+([^ ·]+)").find(metrics)?.groupValues?.get(1)
            "temp" -> Regex("温度\\s+([^ ·]+)").find(metrics)?.groupValues?.get(1)
            "memory" -> Regex("内存\\s+([^ ·]+)").find(metrics)?.groupValues?.get(1)
            else -> Regex("电量\\s+([^ ·]+)").find(metrics)?.groupValues?.get(1)
        } ?: if (metrics.startsWith("正在")) "读取中…" else "不可用"
        return "$label\\n$value"
    }

    private fun renderDeviceCard(root: View, state: DeviceCardState) {
        val box = root.findViewById<ViewGroup>(when (state.key) { "tablet" -> R.id.device_card_tablet; "phone" -> R.id.device_card_phone; else -> R.id.mac_card }) ?: return
        box.removeAllViews()
        if (state.key == "mac") {
            val card = LayoutInflater.from(this).inflate(R.layout.view_mac_device_card, box, false)
            // 仪表格：手机 2×2；分栏后栏内仍是 2×2；单列宽屏平板一行铺开（每格至少 260dp，最多 4 格）
            card.findViewById<GridLayout>(R.id.mac_metrics)?.let { reflowExistingCards(it, 260, 4, narrowCols = 2, span = if (homeThreeCol) 3 else 1) }
            card.findViewById<TextView>(R.id.mac_name).text = state.name
            val metrics = state.metrics
            // 值带"读取中…"的挂呼吸骨架动画，真数据/真失败静止显示
            fun setMetric(idRes: Int, v: String) {
                val tv = card.findViewById<TextView>(idRes); tv.text = v
                if (v == "读取中…") tv.startAnimation(android.view.animation.AnimationUtils.loadAnimation(this, R.anim.skeleton_pulse)) else tv.clearAnimation()
            }
            val cpu = metricValue(metrics, "cpu")
            setMetric(R.id.mac_cpu, cpu)
            setMetric(R.id.mac_temperature, metricValue(metrics, "temp"))
            setMetric(R.id.mac_power, metricValue(metrics, "memory"))
            setMetric(R.id.mac_battery, metricValue(metrics, "battery"))
            card.findViewById<ProgressBar>(R.id.mac_battery_bar)?.progress = metricValue(metrics, "battery").removeSuffix("%").toFloatOrNull()?.toInt()?.coerceIn(0, 100) ?: 0
            card.findViewById<ProgressBar>(R.id.mac_cpu_bar)?.progress = cpu.removeSuffix("%").toFloatOrNull()?.toInt()?.coerceIn(0, 100) ?: 0
            card.findViewById<ProgressBar>(R.id.mac_temp_bar)?.progress = metricValue(metrics, "temp").removeSuffix("°C").toFloatOrNull()?.toInt()?.coerceIn(0, 100) ?: 0
            card.findViewById<ProgressBar>(R.id.mac_mem_bar)?.progress = metricValue(metrics, "memory").removeSuffix("%").toFloatOrNull()?.toInt()?.coerceIn(0, 100) ?: 0
            card.findViewById<TextView>(R.id.mac_online).text = "在线"
            // 2026-10-28 用户定：指标区页眉整行撤掉（聊天入口图标、「MAC指标」文字、右上角刷新钮）。
            // 指标只靠首页统一的下拉刷新更新（/status 回包带 devices[].metrics），不再有单点刷新钮。
                box.addView(card)
            pressScale(box)
             box.setOnClickListener { showMacProcesses() }
             return
        }
        val card = LayoutInflater.from(this).inflate(R.layout.view_device_card, box, false)
        card.findViewById<TextView>(R.id.device_name).text = state.name
        // 2026-11-04 改版：行首加设备类型图标，光看名字认不出是平板还是手机
        card.findViewById<ImageView>(R.id.device_icon)?.apply {
            setImageResource(if (state.key == "phone") R.drawable.ic_phone else R.drawable.ic_tablet)
            imageTintList = android.content.res.ColorStateList.valueOf(getColor(if (state.key == "phone") R.color.muted else R.color.muted_dim))
        }
        card.findViewById<View>(R.id.device_local).visibility = if (state.self) View.VISIBLE else View.GONE
         card.findViewById<View>(R.id.device_debug).visibility = if (state.discovered == false) View.VISIBLE else View.GONE
        card.findViewById<TextView>(R.id.device_detail).text = listOf(state.statusText, state.hint).filter { it.isNotBlank() }.joinToString(" · ").ifBlank { state.token }
        val sw = card.findViewById<Switch>(R.id.device_switch)
        // discovered=null 表示守护还没回话，开关禁用+呼吸；回话后开关=繁忙保护位（2026-10-29 用户定：
        // 与连接/无线调试无关，只反映 busy 清单）：开=空闲、关=繁忙（关时轨道淡红），可直接点按切换。
        if (state.discovered == null) {
            sw.isEnabled = false
            sw.contentDescription = "状态读取中"
            sw.startAnimation(android.view.animation.AnimationUtils.loadAnimation(this, R.anim.skeleton_pulse))
        } else {
            sw.clearAnimation(); sw.alpha = 1f
            sw.isChecked = !state.busy
            sw.isEnabled = true
            sw.contentDescription = if (state.busy) "繁忙 · 点击解除" else "空闲 · 点击标记繁忙"
            sw.setOnClickListener {
                val wantBusy = !sw.isChecked   // 拨到关=标记繁忙（拒绝安装/调试）；拨到开=解除
                request("POST", "/v1/android/busy",
                    JSONObject().put("deviceSerial", state.key).put("busy", wantBusy).toString()) { _, e -> runOnUiThread {
                    if (e != null) { iconlessToast("切换失败：$e",Toast.LENGTH_LONG); renderDeviceCard(root, state) }
                    else refresh()
                } }
            }
        }
        box.addView(card)
        pressScale(box)
        box.setOnClickListener {
             when (state.discovered) {
                 false -> if (state.self) openWirelessDebugSettings() else {
                     // 未发现的远端设备：点卡片让守护重连一次（mDNS→last-good→全端口扫描），结果以 /status 重画为准
                     iconlessToast("正在尝试重连 ${state.name}…",Toast.LENGTH_SHORT)
                     request("POST", "/v1/android/reconnect", JSONObject().put("force", true).toString(), 120_000) { _, e -> runOnUiThread {
                         if (e != null) iconlessToast("${state.name} 重连失败：$e（也可能无线调试确实没开）",Toast.LENGTH_LONG)
                         refresh()
                     } }
                 }
                 else -> {}  // 读取中或已发现：繁忙为只读展示，切换接口已删，不发指令
             }
         }
    }

    /** 打开本机无线调试页：HyperOS 实测无直达（SubSettings 重映射、show_fragment 与搜索 query 参数都被吞），
     *  走用户实际路径：打开设置搜索页，"无线"预先放进剪贴板，粘贴即出结果、第一条就是无线调试。 */
    private fun openWirelessDebugSettings() {
        runCatching {
            (getSystemService(android.content.Context.CLIPBOARD_SERVICE) as android.content.ClipboardManager)
                .setPrimaryClip(android.content.ClipData.newPlainText("sa", "无线"))
        }
        val search = Intent(android.content.Intent.ACTION_SEARCH)
            .setClassName("com.android.settings", "com.android.settings.Settings")
        if (runCatching { startActivity(search); true }.getOrDefault(false)) {
            iconlessToast("在搜索框粘贴「无线」，第一条就是无线调试（已复制到剪贴板）",Toast.LENGTH_LONG)
            return
        }
        val dev = Intent(Settings.ACTION_APPLICATION_DEVELOPMENT_SETTINGS)
        if (runCatching { startActivity(dev); true }.getOrDefault(false)) return
        startActivity(Intent(Settings.ACTION_SETTINGS))
    }

    /** 守护 devices[] → 卡片状态并重画（/status 刷新路径）。 */
    private fun applyDeviceCards(root: View, devices: JSONArray) {
        val next = mutableListOf<DeviceCardState>()
        for (i in 0 until devices.length()) {
            val d = devices.optJSONObject(i) ?: continue
            val key = d.optString("key")
            if (key != "tablet" && key != "phone" && key != "mac") continue
            val old = deviceStates.firstOrNull { it.key == key }
            next += DeviceCardState(
                key = key,
                name = d.optString("name").ifBlank { old?.name ?: "" },
                token = d.optString("deviceId").ifBlank { old?.token ?: "" },
                busy = d.optBoolean("busy"),
                // 守护回了 devices[] 但缺 discovered=旧守护不报该字段，按"未调试"落实，不许永远假呼吸
                discovered = if (d.has("discovered")) d.optBoolean("discovered") else (old?.discovered ?: false),
                // 回包缺 self 时沿用已有本机判定，避免“本机”标志消失。
                self = if (d.has("self")) d.optBoolean("self") else (old?.self ?: false),
                metrics = macMetricsText(d.optJSONObject("metrics")).ifBlank { "CPU 不可用 · 温度 不可用 · 内存 不可用 · 电量 不可用" },
                statusText = d.optString("statusText").ifBlank { old?.statusText ?: "" },
                hint = d.optString("hint").ifBlank { old?.hint ?: "" }
            )
        }
        if (next.isEmpty()) return
        deviceStates = next

        next.forEach { renderDeviceCard(root, it) }
        rewireHomeLongPress(message.rootView)
    }
    /** 设备卡指标串的唯一格式化出口：devices[].metrics 是对象，直接 optString 会塞进原始 JSON，
     *  下游正则不认就整卡"不可用"（2026-10-07 实录：2 秒轮询路把全量路的成品字符串冲掉）。缺哪个字段单独点不可用。 */
    private fun macMetricsText(m: JSONObject?): String {
        if (m == null) return ""
        val parts = listOf<Pair<String, Any?>>("CPU" to m.opt("cpuPercent"), "温度" to m.opt("temperatureC"),
            "内存" to m.opt("memoryPercent"), "电量" to m.opt("batteryPercent"))
        return parts.joinToString(" · ") { (label, v) -> "$label ${if (v == null || v == JSONObject.NULL) "不可用" else v.toString()}" }
    }

    /** forceBalance=true 只给"用户主动下拉"用：额度卡必须真重读一遍。
     *  其它触发（切页、onResume、状态回包）走默认，不重开直连。 */
    private fun refresh(forceBalance: Boolean = false) {
        loadTools()
        // 下拉的收尾要等两件都回来：服务状态 + 额度卡（直连最慢 20 多秒）。
        // 否则 spinner 先收、额度后到，用户会以为下拉没生效。
        val pull = message.rootView.findViewById<PullRefreshLayout>(R.id.page_pull_refresh)
        var statusDone = false
        var balanceDone = !forceBalance
        // 只有下拉那一次刷新有资格收 spinner。后台刷新（切页/onResume/状态回包）也走这个函数，
        // 它们回包时若看见 isRefreshing 就收，会把用户正在看的下拉态提前收掉——
        // 表现就是"下拉根本没进入加载状态"。
        val ownsPull = forceBalance
        fun maybeFinishPull() { if (ownsPull && statusDone && balanceDone) pull?.finishRefresh() }
        val card = balanceCard
        if (card == null) balanceDone = true
        else refreshBalanceCard(force = forceBalance) { balanceDone = true; maybeFinishPull() }
        if (list.childCount == 0) setLoading(servicesLoading, true, "正在同步服务状态…"); message.visibility = View.GONE; request("GET", "/status") { body, error -> runOnUiThread {
        statusDone = true; maybeFinishPull()
        setLoading(servicesLoading, false)
        // 连不上守护时 Mac 卡与所有开关不许永远"读取中…"假象：连接失败就是真实不可用
        fun markMacUnavailable() {
            deviceStates = deviceStates.map { if (it.key == "mac") it.copy(metrics = "CPU 不可用 · 温度 不可用 · 内存 不可用 · 电量 不可用") else it }
            deviceStates.firstOrNull { it.key == "mac" }?.let { renderDeviceCard(message.rootView, it) }
            if (autoRelaunch == null) { autoRelaunchSwitch?.clearAnimation(); autoRelaunchSwitch?.alpha = 0.4f; autoRelaunchDetail?.text = "保活状态读取失败" }
            listOf(R.id.device_card_tablet, R.id.device_card_phone).forEach { id ->
                (message.rootView.findViewById<ViewGroup?>(id))?.findViewById<Switch>(R.id.device_switch)?.let { it.clearAnimation(); it.alpha = 0.4f; it.contentDescription = "状态读取失败" }
            }
        }
        if (error != null) { message.text = "连接失败：$error"; message.setTextColor(getColor(R.color.red)); message.visibility = View.VISIBLE; markMacUnavailable(); return@runOnUiThread }
        try { val snapshot = JSONObject(body!!); val services = snapshot.optJSONObject("services") ?: JSONObject(); var running=0; var bad=0
            // 只清服务行，不清守护行容器：daemon_slot 已并进 list 同一张"服务整体"卡，
            // 它由 paintDaemonCard 自己重画；服务行＋行间分隔线在这里清了重来。
            // daemon_slot 没搬走：只摘服务行与分隔线（id 无 daemon_slot 的都摘）
            for (i in list.childCount - 1 downTo 0) if (list.getChildAt(i).id != R.id.daemon_slot) list.removeViewAt(i)
            // 保活总开关跟守护真相走；守护在线但回包缺该字段=旧守护无保活，落实为关，不许永远假呼吸
            // 缺字段代表这次没有拿到真相，不得把未知状态落成“关闭”。
            if (snapshot.has("autoRelaunch")) autoRelaunch = snapshot.optBoolean("autoRelaunch")
            paintAutoRelaunch()
            paintDaemonCard(snapshot)
            // 设备组（繁忙只读展示）跟 /status 同步重画：busy/self 全按守护判定
            snapshot.optJSONArray("devices")?.let { applyDeviceCards(message.rootView, it) }
            fixed.forEach { (id,name,port) -> val s=services.optJSONObject(id); if(s?.optBoolean("running")==true) running++; if(s?.optBoolean("healthy")!=true) bad++; addCard(id,name,port,s) }
            val t=services.optJSONObject("tool-service"); if(t?.optBoolean("running")==true) running++; if(t?.optBoolean("healthy")!=true) bad++
            // 「最近检查」摘要挪到页眉 kicker；守护本体单独成卡（回包成功即运行中），计数含它
            message.rootView.findViewById<TextView>(resources.getIdentifier("daemon_kicker", "id", packageName))?.text="最近检查：刚刚 · ${running+1}/${fixed.size+2} 个服务运行中" + if (bad>0) " · $bad 个需关注" else ""
            message.visibility = View.GONE
            loadTunnelOverview()
            rewireHomeLongPress(message.rootView)
        } catch(e:Exception) { message.text="返回数据格式错误：${e.message}"; message.setTextColor(getColor(R.color.red)); message.visibility = View.VISIBLE; markMacUnavailable() }
    } } }
    /** 首页隧道服务行的流量详情：只来自 /api/v1/tunnel/overview，不编造（详情=已用/总量 GB）。 */
    private fun loadTunnelOverview() {
        request("GET", "/api/v1/tunnel/overview") { body, error -> runOnUiThread {
            val d = if (error != null || body == null) null else try { JSONObject(body) } catch (_: Exception) { null }
            tunnelOverview = d?.takeIf { it.optBoolean("ok") }
            tunnelOverview?.let { _ ->
                serviceRows["tunnel"]?.let { rowTunnel ->
                    rowTunnel.findViewById<TextView>(R.id.service_detail)?.text = tunnelDetailText()
                }
            }
        }}
    }

    /** 隧道行详情：有流量快照就显示已用/总量 GB，快照没到就沿用 /status 快照给的进程文案。 */
    private fun tunnelDetailText(base: String = serviceRowDetail["tunnel"].orEmpty().ifEmpty { "读取流量中…" }): String {
        val d = tunnelOverview ?: return base
        if (!d.optBoolean("ok")) return base
        val used = d.optDouble("usedGb", 0.0); val limit = d.optDouble("limitGb", 0.0)
        return "已用 " + "%.3f".format(used) + " / " + (if (limit > 0) "%.0f".format(limit) else "--") + " GB"
    }

    /**
     * 卡片列数：宽屏按可用宽度自适应（每列至少 minDp，最多 maxCols 封顶），窄屏（手机）用 narrowCols。
     * 只有仪表盘那种"手机也要两列"的容器才传 narrowCols > 1，其余一律单列。
     * span = 容器只占屏宽的几分之一（首页分三栏时栏内是 3），栏内不能按整屏宽算列数。
     */
    private fun flowColumns(minDp: Int = 230, maxCols: Int = 4, narrowCols: Int = 1, span: Int = 1): Int {
        val widthDp = resources.displayMetrics.widthPixels / resources.displayMetrics.density / span.coerceAtLeast(1)
        return if (widthDp >= 600) (widthDp / minDp).toInt().coerceIn(1, maxCols) else narrowCols.coerceAtLeast(1)
    }

    /** 卡片列数：手机单列；平板按宽度自适应，每列至少 minDp，最宽 maxCols 封顶。 */
    private fun cardColumns(minDp: Int = 230, maxCols: Int = 4): Int = flowColumns(minDp, maxCols, 1)

    /** 服务卡列数：手机单列；平板每列至少 230dp、最多 4 列（首页分三栏时栏内只有一列）。 */
    private fun serviceColumns(): Int = flowColumns(230, 4, 1, span = if (homeThreeCol) 3 else 1)

    /**
     * 卡片流容器：宽屏把卡片横向铺开、手机单列。容器在 XML 里就是 GridLayout（columnCount 归这里定），
     * 子卡一律走 addFlowCard 落位——GridLayout 只认自己的布局参数，直接 addView 会参数不匹配。
     */
    private fun applyCardFlow(container: ViewGroup, minDp: Int, maxCols: Int, narrowCols: Int = 1, span: Int = 1): Int {
        val cols = flowColumns(minDp, maxCols, narrowCols, span)
        (container as? GridLayout)?.columnCount = cols
        return cols
    }

    /**
     * 卡片流的统一卡间距（左右 5dp、底下 10dp）：走卡片流的列表全共用这一处，卡片 XML 里不再各写一遍。
     * 卡片自己写了间距就听卡片的——仪表格那种 5dp 紧凑格不被这里的默认值顶开。
     *
     * 多列（平板分栏）时左右用更大的 12dp：手机上 5dp 挨着屏边看不出来，平板上几张卡并排，
     * 5dp 只相当于每张卡各让 5dp，看着还是粘在一起（用户 2026-09-22 反馈）。手机单列仍是 5dp，观感不变。
     */
    private fun flowGutter(params: GridLayout.LayoutParams, old: ViewGroup.LayoutParams?, cols: Int) {
        val m = old as? ViewGroup.MarginLayoutParams
        // 横距与首页各栏卡片同口径（多列格子不再单独放宽，否则宫格与上方卡片左右对不齐）
        val side = resources.getDimensionPixelSize(R.dimen.card_gap_side)
        val bottom = resources.getDimensionPixelSize(R.dimen.card_gap_bottom)
        fun keep(v: Int, fallback: Int) = if (v > 0) v else fallback
        params.setMargins(
            side,
            m?.topMargin ?: 0,
            side,
            bottom)
    }

    /** 一格卡片流的落位参数：卡片高度始终由实际内容决定，不按同行或屏幕高度拉伸。 */
    private fun flowCardParams(old: ViewGroup.LayoutParams?, stretch: Boolean, cols: Int = 1): GridLayout.LayoutParams =
        GridLayout.LayoutParams(
            GridLayout.spec(GridLayout.UNDEFINED), GridLayout.spec(GridLayout.UNDEFINED, 1f)).apply {
            width = 0
            height = ViewGroup.LayoutParams.WRAP_CONTENT
            flowGutter(this, old, cols)
            // Width is allocated by the GridLayout column; children fill that slot.
            setGravity(android.view.Gravity.FILL_HORIZONTAL or android.view.Gravity.TOP)
        }

    /** 往卡片流容器里放一张卡：宽屏等宽分列（间距按容器当前列数取，多列才用宽间距）。 */
    private fun addFlowCard(container: ViewGroup, card: View, stretch: Boolean = false) {
        val grid = container as? GridLayout
        if (grid == null) { container.addView(card); return }
        card.layoutParams = flowCardParams(card.layoutParams, stretch, grid.columnCount)
        grid.addView(card)
    }

    /** 把 XML 里写死的子项按当前列数重排（仪表格这种格数固定、不动态增删的容器用）。 */
    private fun reflowExistingCards(container: ViewGroup, minDp: Int, maxCols: Int, narrowCols: Int = 1, span: Int = 1) {
        val grid = container as? GridLayout ?: return
        applyCardFlow(grid, minDp, maxCols, narrowCols, span)
        for (i in 0 until grid.childCount) {
            val child = grid.getChildAt(i)
            // Fixed metric grids are not a card flow: do not inherit the outer
            // card-flow gutters, which create large gaps around each small tile.
            child.layoutParams = GridLayout.LayoutParams(
                GridLayout.spec(GridLayout.UNDEFINED), GridLayout.spec(GridLayout.UNDEFINED, 1f)
            ).apply {
                width = 0
                height = ViewGroup.LayoutParams.WRAP_CONTENT
                val gap = dp(1)
                setMargins(gap, gap, gap, gap)
                setGravity(android.view.Gravity.FILL_HORIZONTAL or android.view.Gravity.TOP)
            }
        }
    }

    // ===== 首页卡片顺序（2026-11-09 用户定：长按卡片进编辑态、全部卡片抖动、拖动换序，像桌面重排图标）=====
    // 顺序数据＝[{id, col}]：col 1..3 对应平板三栏，手机上把同一条顺序按栏拼成单列，两端共用一份顺序。
    // 存端上 SharedPreferences("home_order")——这是这台设备的显示偏好，不动守护的工具清单本身。
    // 抖动是用户点名的桌面式反馈，属于「运行中不跑无限动画」口径的明确例外：只在编辑态存在，退出即停。
    private val homeOrderPrefs by lazy { getSharedPreferences("home_order", MODE_PRIVATE) }
    private data class HomeSlot(val id: String, val col: Int)
    private val homeDefaultOrder = listOf(
        HomeSlot("mac_card", 1), HomeSlot("core_tools_dock", 1),
        HomeSlot("model_balance_group", 2), HomeSlot("device_group", 2),   // 模型＋余额一张卡组（组内模型上、余额下），排序整组走
        HomeSlot("h5_tools_entry", 2), HomeSlot("browser_entry", 2),
        HomeSlot("service_list", 3))   // 服务整体一张卡：守护＋服务＋隧道都画在 service_list 里（XML 已合并）
    /** 附属控件不单独排序，插在宿主卡片前面（标题、加载态、已退役的开关行）。 */
    private val homeAttachBefore = mapOf(
        "device_group" to listOf("device_title"),
        "service_list" to listOf("service_title", "auto_relaunch_row", "servicesLoading"))
    private var homeOrder: List<HomeSlot> = homeDefaultOrder
    private var homeEditing = false
    private var homeEditOverlay: View? = null
    private var homeEditRoot: View? = null
    private var homeRow: View? = null
    /** 平板三栏的栏容器（手机单列为空）：抬手按"x 落在哪一栏"决定归属，别让最近卡把列认串。 */
    private var homeColViews: List<View> = emptyList()
    private val homeShakers = ArrayList<Pair<String, View>>()
    private val homeShakes = HashMap<View, android.animation.ObjectAnimator>()
    private var dragId: String? = null
    private var dragDownX = 0f
    private var dragDownY = 0f
    private var dragMoved = false

    private fun homeViewId(name: String): Int = when (name) {
        "mac_card" -> R.id.mac_card
        "core_tools_dock" -> R.id.core_tools_dock
        "model_entry" -> R.id.model_entry
        "model_balance_group" -> R.id.model_balance_group
        "balance_card" -> R.id.balance_card
        "device_title" -> R.id.device_title
        "device_group" -> R.id.device_group
        "h5_tools_entry" -> R.id.h5_tools_entry
        "browser_entry" -> R.id.browser_entry
        "service_title" -> R.id.service_title
        "daemon_slot" -> R.id.daemon_slot
        "auto_relaunch_row" -> R.id.auto_relaunch_row
        "service_list" -> R.id.service_list
        "servicesLoading" -> R.id.servicesLoading
        else -> 0
    }

    /** 读端上顺序：认不出的 id 丢掉（清单改过名），新增的卡按默认栏补到末尾，绝不因为存过旧格式就白屏。 */
    private fun loadHomeOrder() {
        val raw = homeOrderPrefs.getString("order", "").orEmpty()
        if (raw.isBlank()) { homeOrder = homeDefaultOrder; return }
        val parsed = raw.split("|").mapNotNull { piece ->
            val bits = piece.split(":")
            val id = bits.getOrElse(0) { "" }
            if (homeDefaultOrder.none { it.id == id }) return@mapNotNull null
            HomeSlot(id, bits.getOrElse(1) { "1" }.toIntOrNull()?.coerceIn(1, 3) ?: 1)
        }
        homeOrder = parsed + homeDefaultOrder.filter { d -> parsed.none { it.id == d.id } }
    }

    private fun saveHomeOrder() {
        homeOrderPrefs.edit()
            .putString("order", homeOrder.joinToString("|") { it.id + ":" + it.col }).apply()
    }

    /** 按 homeOrder 重建首页：平板三栏各占 1/3、手机把同一份顺序摊成单列；
     *  工具区（分区标题＋加载位＋宫格）永远钉在所有卡片之后。拖动换序后整体重排一次，
     *  卡片实例不变，所以抖动动画不用重启。 */
    /** 卡片左右边距全站接管（2026-11-09 用户定"宽度与左右间距要统一"）：
     *  XML 里各卡原生横距不一致——service_list 干脆没写，第三栏的服务整卡就比同栏其他卡宽一圈；
     *  底部工具宫格还单独用 12dp 宽间距，与上方卡片左右对不齐。现在统一由布局代码设同一个值：
     *  每卡左右 5dp（＝栏间 10dp、离页边 25dp），宫格格子同口径。顶距仍走「首个 0、其余 10dp」。 */
    private val homeCardSidePx get() = resources.getDimensionPixelSize(R.dimen.card_gap_side)

    private fun normalizeHomeMargins(v: View, top: Int) {
        (v.layoutParams as? ViewGroup.MarginLayoutParams)?.let { lp ->
            lp.topMargin = top
            lp.marginStart = homeCardSidePx
            lp.marginEnd = homeCardSidePx
            v.layoutParams = lp
        }
    }

    private fun applyHomeLayout(root: View): Boolean {
        val page = root.findViewById<ViewGroup>(R.id.services_page) ?: return false
        page.clipChildren = false   // 手机单列时卡片直接排在 page 下，拖动出界也不能被裁
        val views = HashMap<String, View>()
        for (id in (homeOrder.map { it.id } + homeAttachBefore.values.flatten()).distinct()) {
            page.findViewById<View>(homeViewId(id))?.let { views[id] = it }
        }
        // 摘干净：参与排序的视图从各自的父容器取下，旧的三栏行整条拆掉
        views.values.forEach { v -> (v.parent as? ViewGroup)?.removeView(v) }
        homeRow?.let { (it.parent as? ViewGroup)?.removeView(it) }
        homeRow = null
        // 插入点要等摘完再认：卡片全摘走后 page 只剩提示条与工具区，按摘之前的下标回插必然越界
        // （2026-11-09 平板上 IndexOutOfBoundsException: index=16 count=4 就是这么来的）
        val anchor = page.findViewById<View>(R.id.tools_section_title)
        val insertAt = (if (anchor != null) page.indexOfChild(anchor) else page.childCount)
            .coerceIn(0, page.childCount)
        // 平板一律三列（2026-11-09 用户定：平板只允许三列展示，一列到底算错误）：
        // 门槛从每列 320dp 降到 250dp，8 寸平板竖屏 776dp 也能分三栏；手机（<600dp）保持单列
        val threeCol = flowColumns(250, 3, 1) >= 3
        if (threeCol) {
            // clipChildren=false（2026-11-09 用户报"跨列拖的时候卡片在其他列看不见"）：
            // Android 默认把子视图裁在父容器里，拖动换序时卡片一跨出自家栏就被整段裁掉不画。
            // 中间三层（col / row / page）横向都包住整页，真正裁人的是 col；行与页面也一并关掉兜底。
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                isBaselineAligned = false
                clipChildren = false
                layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
                    .apply { topMargin = dp(10) }
            }
            val cols = (1..3).map { _ ->
                LinearLayout(this).apply {
                    orientation = LinearLayout.VERTICAL
                    clipChildren = false
                    layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
                }
            }
            for (slot in homeOrder) {
                val host = views[slot.id] ?: continue
                val col = cols[(slot.col - 1).coerceIn(0, 2)]
                homeAttachBefore[slot.id]?.forEach { aux -> views[aux]?.let { col.addView(it) } }
                col.addView(host)
            }
            val spacers = ArrayList<View>()
            cols.forEach { c ->
                // 统一上下边距（2026-11-09 用户定：每张卡上下的边距要一致）：各卡 XML 自带的 topMargin
                // 4/10/12/16/22dp 混着用，重排换列后就参差、甚至贴上上一张卡。布局代码接管——
                // 每栏第一个可见子项顶距 0，其余一律 10dp，横距同时统一（每卡左右 5dp）；顶线同线（2026-11-06）由"第一个顶距 0"保证
                var firstVisible = true
                for (i in 0 until c.childCount) {
                    val ch = c.getChildAt(i)
                    if (ch.visibility == View.GONE) continue
                    normalizeHomeMargins(ch, if (firstVisible) 0 else dp(10))
                    firstVisible = false
                }
                // 栏底 spacer：三栏内容长短不同，矮栏靠它撑到与最高栏等高
                val spacer = View(this).apply {
                    layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0)
                }
                c.addView(spacer); spacers.add(spacer); row.addView(c)
            }
            page.addView(row, insertAt.coerceAtMost(page.childCount))
            row.viewTreeObserver.addOnGlobalLayoutListener { alignHomeColumns() }
            homeColSpacers = spacers
            homeColViews = cols
            homeRow = row
            homeThreeCol = true
        } else {
            homeColSpacers = null
            homeColViews = emptyList()
            var idx = insertAt
            // 与三栏同口径：第一个可见块顶距 0，其余一律 10dp（各卡 XML 自带的 topMargin 参差，重排后就乱）
            var firstSingle = true
            for (slot in (1..3).flatMap { c -> homeOrder.filter { it.col == c } }) {
                val host = views[slot.id] ?: continue
                homeAttachBefore[slot.id]?.forEach { aux ->
                    views[aux]?.let {
                        if (it.visibility != View.GONE) {
                            normalizeHomeMargins(it, if (firstSingle) 0 else dp(10))
                            firstSingle = false
                        }
                        page.addView(it, idx.coerceAtMost(page.childCount)); idx++
                    }
                }
                if (host.visibility != View.GONE) {
                    normalizeHomeMargins(host, if (firstSingle) 0 else dp(10))
                    firstSingle = false
                }
                page.addView(host, idx.coerceAtMost(page.childCount)); idx++
            }
            homeThreeCol = false
        }
        // 每张可排序卡都挂长按：进顺序编辑态（卡自身的点击在编辑态被浮层吃掉，不会误开页面）
        homeShakers.clear()
        for (slot in homeOrder) views[slot.id]?.let { v ->
            homeShakers.add(slot.id to v)
            wireHomeLongPress(v, root, true)
        }
        return threeCol
    }

    /** 长按要铺满整张卡。挂的位置有讲究（2026-11-09 三修，用户报"只有卡的左右边缘点得动"）：
     * 任何被挂 OnLongClickListener 的 View 都会消费整条触摸，所以中间层容器（行内的 LinearLayout）
     * 绝不能挂——挂了就掐断冒泡，点按只有直接命中卡本体（左右 padding 边缘）才活着。
     * 最终规则：①排序卡根必挂（它是空区落点的最后一站，吞了也无点按副作用）；
     * ②本来就消费触摸的节点（clickable/longClickable 的行、开关、宫格格）挂——它们本来
     *   就接 DOWN，长按由它自己触发，行为与点按互不相干；平淡叶子与中间容器一律不碰，
     *   长按与点按都原路冒泡到最近的可点祖先。 */
    private fun wireHomeLongPress(node: View, root: View, isRoot: Boolean = false) {
        if (isRoot || node.isClickable || node.isLongClickable) {
            node.isLongClickable = true
            node.setOnLongClickListener { enterHomeEdit(root); true }
        }
        if (node is ViewGroup) for (i in 0 until node.childCount) wireHomeLongPress(node.getChildAt(i), root)
    }

    /** 长按重铺（2026-11-09 用户报"卡内小选项摁住不触发排序"）：服务行、设备行、股票行、开关这些
     *  都在数据回包后才画进卡里，布局时铺的长按盖不到后来的子级——每条刷新路径画完就整卡重铺一遍。 */
    private fun rewireHomeLongPress(root: View) {
        for ((_, v) in homeShakers) wireHomeLongPress(v, root, true)
    }

    /** 进编辑态：盖一层透明浮层接管全部触摸，所有卡片原地抖动（±1.1°，无缩放、不加速）。 */
    private fun enterHomeEdit(root: View): Boolean {
        if (homeEditing) return false
        // 浮层挂在页面根（PullRefreshLayout 是 FrameLayout）最上层，才能盖住全部卡片的点击
        val host = root as? ViewGroup ?: return false
        homeEditing = true
        val ov = View(this).apply { elevation = dp(30).toFloat() }
        ov.setOnTouchListener { _, e -> handleHomeEditTouch(e, root) }
        host.addView(ov, android.widget.FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        homeEditOverlay = ov
        homeEditRoot = root
        (root as? PullRefreshLayout)?.refreshEnabled = false   // 竖着拖换序，别让下拉刷新抢手势
        updatePagerInput()
        for ((_, v) in homeShakers) {
            if (homeShakes.containsKey(v)) continue
            val a = android.animation.ObjectAnimator.ofFloat(v, View.ROTATION, -1.1f, 1.1f).apply {
                duration = 90
                repeatCount = android.animation.ValueAnimator.INFINITE
                repeatMode = android.animation.ValueAnimator.REVERSE
                start()
            }
            homeShakes[v] = a
        }
        return true
    }

    /** 退出编辑态：停抖动、清手移位与高度、拆浮层、存顺序（点空白即完成，不设「完成」按钮）。 */
    private fun exitHomeEdit() {
        if (!homeEditing) return
        homeEditing = false
        homeShakes.values.forEach { it.cancel() }
        homeShakes.clear()
        for ((_, v) in homeShakers) {
            v.rotation = 0f; v.translationX = 0f; v.translationY = 0f
            v.translationZ = 0f; v.elevation = 0f
        }
        homeEditOverlay?.let { (it.parent as? ViewGroup)?.removeView(it) }
        homeEditOverlay = null
        (homeEditRoot as? PullRefreshLayout)?.refreshEnabled = true
        homeEditRoot = null
        dragId = null; dragMoved = false
        updatePagerInput()
        saveHomeOrder()
    }

    /** 编辑态触摸：按住卡就跟手抬起换位；点空白退出；点卡不动（避免误当成"打开"）。 */
    private fun handleHomeEditTouch(e: MotionEvent, root: View): Boolean {
        when (e.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                val hit = cardAt(e.rawX, e.rawY)
                dragId = hit?.first
                dragDownX = e.rawX; dragDownY = e.rawY; dragMoved = false
                hit?.second?.let { v ->
                    v.translationZ = dp(14).toFloat(); v.elevation = dp(14).toFloat()
                }
            }
            MotionEvent.ACTION_MOVE -> {
                val id = dragId ?: return true
                val v = homeShakers.firstOrNull { it.first == id }?.second ?: return true
                val dx = e.rawX - dragDownX
                val dy = e.rawY - dragDownY
                if (abs(dx) > dp(4) || abs(dy) > dp(4)) dragMoved = true
                v.translationX = dx; v.translationY = dy
                applyGapPreview(id, e.rawX, e.rawY)   // 跟手开洞：让位的卡片当场挪出空位
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                clearGapPreview()
                val id = dragId
                val v = id?.let { want -> homeShakers.firstOrNull { it.first == want }?.second }
                if (v == null) {
                    exitHomeEdit()          // 点空白＝排好了
                } else {
                    v.translationX = 0f; v.translationY = 0f
                    v.translationZ = 0f; v.elevation = 0f
                    clearGapPreview()   // 落位前先把洞收回，applyHomeLayout 重建才是唯一一次位移
                    if (dragMoved) {
                        // 落位只看松手点在哪：压住卡＝上半插前、下半插后；没压住（空白/栏尾/跨列半空）
                        // 就按 x 认栏、按 y 在栏内找插入点。不做「换栏一律置顶」：第一版这么做过，
                        // 用户实测卡片会飘到栏首第一张，甚至落在滚动后的视口外面，看起来就是挪走了却看不见。
                        dropTarget(e.rawX, e.rawY, exclude = id!!)?.let { (placeId, before) ->
                            moveHomeCard(id!!, placeId, before)
                            applyHomeLayout(root)
                        }
                    }
                }
                dragId = null; dragMoved = false
            }
        }
        return true
    }

    /** 拖拽中的「开洞让位」预览（2026-11-09 用户要求）：手指此刻会落在哪，就给那儿腾出一格——
     *  目标插入点「这一张卡＋它下面全部」当一个整体往下挪一格，被拖卡原位置之后的卡往上收一格。
     *  位移是**每张卡一次算清的最终值**（HashMap 累积，不逐次叠加动画）：同栏换位时
     *  「插入点之后」的卡收一格又让一格＝净 0，正好待在原位，洞只开在插入点那一个位置；
     *  早先按调用瞬间的 translationY 逐次 animate，同一批卡被两个循环各加一次，
     *  结果每张卡上方都空出一格（2026-11-09 用户报「开洞开的有问题」）。
     *  只改 translationY 做视觉预留，homeOrder 不动；落位判定复用 dropSpec（纯查询），与 dropTarget 同口径。 */
    private val gapDeltas = HashMap<View, Int>()
    private var gapLastSpec: Pair<String, Boolean>? = null
    private var gapLastNone = false

    private fun applyGapPreview(dragId: String, x: Float, y: Float) {
        val spec = dropSpec(x, y, dragId)
        if (spec == gapLastSpec && (spec != null || gapLastNone)) return
        val dragged = shakerView(dragId) ?: return
        val step = dragged.height + dp(10)
        val from = homeOrder.indexOfFirst { it.id == dragId }
        if (from < 0) return
        val fromCol = homeOrder[from].col
        val target = HashMap<View, Int>()
        fun add(id: String, d: Int) {
            val v = shakerView(id) ?: return
            target[v] = (target[v] ?: 0) + d
        }
        // ① 源栏收口：同栏（手机单列即同一条列表）里排在被拖卡后面的，往上收一格
        for (i in from + 1 until homeOrder.size) {
            val slot = homeOrder[i]
            if (slot.id == dragId) continue
            if (homeThreeCol && slot.col != fromCol) continue
            add(slot.id, -step)
        }
        // ② 目标处开洞：从插入点那张卡起，连同它下面的整组一起往下让一格
        if (spec != null) {
            val (tid, before) = spec
            val ti = homeOrder.indexOfFirst { it.id == tid }
            if (ti >= 0) {
                val cut = if (before) ti else ti + 1
                val targetCol = homeOrder[ti].col
                for (i in cut until homeOrder.size) {
                    val slot = homeOrder[i]
                    if (slot.id == dragId) continue
                    if (homeThreeCol && slot.col != targetCol) continue
                    add(slot.id, step)
                }
            }
        }
        gapLastSpec = spec
        gapLastNone = spec == null
        if (target == gapDeltas) return
        val moved = HashSet<View>(target.keys); moved.addAll(gapDeltas.keys)
        for (v in moved) {
            val to = (target[v] ?: 0).toFloat()
            if (v.translationY == to && (target[v] ?: 0) == (gapDeltas[v] ?: 0)) continue
            v.animate().translationY(to).setDuration(130).setInterpolator(DecelerateInterpolator(1.2f)).start()
        }
        gapDeltas.clear(); gapDeltas.putAll(target)
    }

    private fun shakerView(id: String): View? =
        homeShakers.firstOrNull { it.first == id }?.second?.takeIf { it.visibility == View.VISIBLE }

    /** 收洞：所有让过位的卡回到原位（松手、退出编辑态都要清，否则偏移会带进重建）。 */
    private fun clearGapPreview() {
        gapLastSpec = null; gapLastNone = false
        for (v in gapDeltas.keys) {
            v.animate().translationY(0f).setDuration(120).setInterpolator(DecelerateInterpolator(1.2f)).start()
        }
        gapDeltas.clear()
    }

    private fun cardAt(x: Float, y: Float, exclude: String? = null): Pair<String, View>? {
        val loc = IntArray(2)
        for ((id, v) in homeShakers) {
            if (id == exclude || v.visibility != View.VISIBLE) continue
            v.getLocationOnScreen(loc)
            if (x >= loc[0] && x <= loc[0] + v.width && y >= loc[1] && y <= loc[1] + v.height) return id to v
        }
        return null
    }

    /** 离这一点最近的卡（矩形距离，压住＝0）：抬手落在空白/栏尾时用它兜底，
     *  跨列拖到别栏的空处也能落位——列跟着这张卡走。 */
    private fun nearestCard(x: Float, y: Float, exclude: String? = null): Pair<String, View>? {
        var best: Pair<String, View>? = null
        var bestD = Double.MAX_VALUE
        val loc = IntArray(2)
        for ((id, v) in homeShakers) {
            if (id == exclude || v.visibility != View.VISIBLE) continue
            v.getLocationOnScreen(loc)
            val dx = when {
                x < loc[0] -> loc[0] - x
                x > loc[0] + v.width -> x - (loc[0] + v.width)
                else -> 0f
            }
            val dy = when {
                y < loc[1] -> loc[1] - y
                y > loc[1] + v.height -> y - (loc[1] + v.height)
                else -> 0f
            }
            val d = (dx * dx + dy * dy).toDouble()
            if (d < bestD) { bestD = d; best = id to v }
        }
        return best
    }

    /** 抬手落在某一栏里（哪怕那栏此刻没有卡压住手指）：就在这栏内找纵向最近的卡落位——
     *  只按全页最近卡来认，跨列拖到空白时容易被邻栏的卡拐走。 */
    private fun nearestCardInColumn(x: Float, y: Float, exclude: String? = null): Pair<String, View>? {
        if (homeColViews.isEmpty()) return null
        val loc = IntArray(2)
        val col = homeColViews.firstOrNull { c ->
            c.getLocationOnScreen(loc)
            x >= loc[0] && x <= loc[0] + c.width
        } ?: return null
        val inCol = HashSet<View>()
        for (i in 0 until (col as android.view.ViewGroup).childCount) inCol.add(col.getChildAt(i))
        var best: Pair<String, View>? = null
        var bestD = Double.MAX_VALUE
        for ((id, v) in homeShakers) {
            if (id == exclude || v.visibility != View.VISIBLE) continue
            if (v !in inCol) continue
            v.getLocationOnScreen(loc)
            val d = abs(loc[1] + v.height / 2f - y).toDouble()
            if (d < bestD) { bestD = d; best = id to v }
        }
        return best
    }

    /** 把卡挪到扁列表任意位置并同时改栏号：空栏接卡用（栏里没卡，只能按栏号落）。 */
    private fun moveHomeCardFlat(id: String, insertIdx: Int, col: Int) {
        val cur = homeOrder.toMutableList()
        val from = cur.indexOfFirst { it.id == id }
        if (from < 0) return
        val slot = cur.removeAt(from)
        val at = (if (from < insertIdx) insertIdx - 1 else insertIdx).coerceIn(0, cur.size)
        cur.add(at, slot.copy(col = col))
        homeOrder = cur
    }

    /** 松手点 →（插到谁的前面，前/后）：压住卡按上下半；没压住（空白/栏尾/跨列半空）先按 x 认栏，
     *  再在该栏的卡里找「第一个中心在松手点下面的卡」插到它前面，全在下面就排到该栏最后一张后面；
     *  x 不在任何栏里才退化成全页最近卡。核心口径：松手在哪儿，卡就落在哪儿——不跳顶、不掉底。 */
    private fun dropTarget(x: Float, y: Float, exclude: String): Pair<String, Boolean>? {
        dropSpec(x, y, exclude)?.let { return it }
        // 空栏接卡（2026-11-09 用户报：一栏拖空后拖不回去）：栏里一张卡都没有，"最近卡"无从谈起，
        // 照旧退化成全页最近卡会把卡插进别的栏——直接按栏号插扁列表里"上一栏之后/下一栏之前"。
        val colIdx = homeColViews.indexOfFirst { c ->
            val loc = IntArray(2); c.getLocationOnScreen(loc)
            x >= loc[0] && x <= loc[0] + c.width
        }
        if (colIdx >= 0) {
            val colNum = colIdx + 1
            if (homeOrder.none { it.col == colNum }) {
                val insertIdx = homeOrder.indexOfFirst { it.col > colNum }.let { if (it < 0) homeOrder.size else it }
                moveHomeCardFlat(exclude, insertIdx, colNum)
            }
        }
        return null
    }

    /** 纯查询版落位判定（不改任何状态）：拖拽中的「开洞预览」每帧都要问一次"这会儿会落在哪"，
     *  所以必须能把落位判断和落位动作分开。 */
    private fun dropSpec(x: Float, y: Float, exclude: String): Pair<String, Boolean>? {
        cardAt(x, y, exclude)?.let { (tid, tv) ->
            val loc = IntArray(2); tv.getLocationOnScreen(loc)
            return tid to (y < loc[1] + tv.height / 2f)
        }
        val colIdx = homeColViews.indexOfFirst { c ->
            val loc = IntArray(2); c.getLocationOnScreen(loc)
            x >= loc[0] && x <= loc[0] + c.width
        }
        if (colIdx >= 0) {
            val loc = IntArray(2)
            val colNum = colIdx + 1
            val colCards = homeOrder.filter { it.col == colNum }
            if (colCards.isEmpty()) return null   // 空栏：预览开不了洞，落位交给 dropTarget 按栏号插
            colCards.firstOrNull { slot ->
                homeShakers.firstOrNull { it.first == slot.id }?.second?.let { v ->
                    if (v.visibility == View.VISIBLE) {
                        v.getLocationOnScreen(loc)
                        y < loc[1] + v.height / 2f
                    } else false
                } ?: false
            }?.let { return it.id to true }
            colCards.lastOrNull()?.let { return it.id to false }
        }
        nearestCard(x, y, exclude)?.let { (tid, tv) ->
            val loc = IntArray(2); tv.getLocationOnScreen(loc)
            return tid to (y < loc[1] + tv.height / 2f)
        }
        return null
    }

    /** 把拖走的卡插到目标卡前/后，并落到目标卡所在栏（平板三栏之间可以互相拖）。 */
    private fun moveHomeCard(id: String, targetId: String, before: Boolean) {
        val cur = homeOrder.toMutableList()
        val from = cur.indexOfFirst { it.id == id }
        if (from < 0) return
        val slot = cur.removeAt(from)
        val ti = cur.indexOfFirst { it.id == targetId }
        if (ti < 0) { cur.add(slot); homeOrder = cur; return }
        cur.add(if (before) ti else ti + 1, slot.copy(col = cur[ti].col))
        homeOrder = cur
    }

    private var homeColSpacers: List<View>? = null

    /** 三栏底部等高收敛：矮栏的 spacer 撑到与最高栏平齐；只在有差值时写入，不反复触发布局。 */
    private fun alignHomeColumns() {
        val sp = homeColSpacers ?: return
        val cols = sp.map { it.parent as? ViewGroup }
        if (cols.any { it == null }) return
        val maxH = cols.maxOf { it!!.height.coerceAtLeast(0) }
        for (i in sp.indices) {
            val col = cols[i]!!; val spacer = sp[i]
            val target = (maxH - (col.height - spacer.height)).coerceAtLeast(0)
            if (spacer.layoutParams.height != target) {
                spacer.layoutParams.height = target
                spacer.requestLayout()
            }
        }
    }

    /**
     * 跨满整行的卡片（加载卡专用）：GridLayout 里从第 0 列起占满当前所有列。
     * 列表加载态只有一张卡，不能只占一格。
     */
    private fun addWideFlowCard(container: ViewGroup, card: View) {
        val grid = container as? GridLayout
        if (grid == null) { container.addView(card); return }
        val old = card.layoutParams
        card.layoutParams = GridLayout.LayoutParams(
            GridLayout.spec(0, grid.columnCount.coerceAtLeast(1), 1f), GridLayout.spec(GridLayout.UNDEFINED, 1f)).apply {
            width = 0
            height = old?.height ?: ViewGroup.LayoutParams.WRAP_CONTENT
            // 跨满整行，左右没有邻卡：用窄间距（5dp），别把整行卡从页边往里缩一圈
            flowGutter(this, old, 1)
            setGravity(android.view.Gravity.FILL_HORIZONTAL)
        }
        grid.addView(card)
    }

    /**
     * 全局加载组件：全 App 唯一的加载态外观（转圈 + 一句文案），骨架块/裸转圈一律不用了。
     * 列表占位走 showLoading()（整行一张卡），单点占位用页面里 <include> 的那个 + setLoading()。
     */
    private fun loadingBlock(label: CharSequence?): View {
        val v = LayoutInflater.from(this).inflate(R.layout.view_loading, null)
        v.setBackgroundResource(R.drawable.bg_card)
        if (!label.isNullOrBlank()) v.findViewById<TextView>(R.id.loading_label).text = label
        return v
    }

    /** 列表加载态：清空容器后放一张跨满所有列的加载卡（高度贴近真卡，数据回来时页面不跳）。 */
    private fun showLoading(container: ViewGroup, label: CharSequence?, minHeightDp: Int = 132) {
        container.removeAllViews()
        val v = loadingBlock(label)
        v.minimumHeight = dp(minHeightDp)
        addWideFlowCard(container, v)
    }

    /** 单点加载态：开关页面里 <include> 出来的加载组件，顺带换文案。 */
    private fun setLoading(view: View?, on: Boolean, label: CharSequence? = null) {
        val v = view ?: return
        if (!label.isNullOrBlank()) v.findViewById<TextView>(R.id.loading_label)?.text = label
        v.visibility = if (on) View.VISIBLE else View.GONE
    }

    /**
     * 设备区排布：手机上下两块（同一张卡里一条横线分隔），平板左右两块各自成卡（中间留空隙）。
     * 平板不能再把两块塞进一张卡里——并排的同一张卡看着就是两块粘在一起，得各是一张自己的卡。
     */
    private fun layoutDeviceGroup(root: View) {
        val group = root.findViewById<GridLayout>(R.id.device_group) ?: return
        val wide = flowColumns(360, 2, 1, span = if (homeThreeCol) 3 else 1) > 1
        group.columnCount = if (wide) 3 else 1
        // 平板：整组退成透明容器（外沿交给两张卡各自的 5dp 边距，和上下其它卡片对齐）
        group.setBackgroundResource(if (wide) 0 else R.drawable.bg_card)
        group.setPadding(0, if (wide) 0 else dp(4), 0, if (wide) 0 else dp(4))
        (group.layoutParams as? ViewGroup.MarginLayoutParams)?.let { gm ->
            gm.setMargins(if (wide) 0 else dp(5), gm.topMargin, if (wide) 0 else dp(5), gm.bottomMargin)
            group.layoutParams = gm
        }
        listOf(R.id.device_card_tablet, R.id.device_card_phone).forEach { id ->
            val box = group.findViewById<View>(id) ?: return@forEach
            box.setBackgroundResource(if (wide) R.drawable.bg_card else 0)
            box.layoutParams =
                GridLayout.LayoutParams(GridLayout.spec(GridLayout.UNDEFINED, 1f), GridLayout.spec(GridLayout.UNDEFINED, 1f)).apply {
                    width = 0
                    height = ViewGroup.LayoutParams.WRAP_CONTENT
                    setGravity(android.view.Gravity.FILL)
                    if (wide) setMargins(dp(5), 0, dp(5), 0)
                }
        }
        val divider = group.findViewById<View>(R.id.device_group_divider)
        divider?.visibility = if (wide) View.INVISIBLE else View.VISIBLE   // 两张独立卡之间不画分隔线
        divider?.layoutParams = if (wide) {
            // 竖线位：只占 1dp 不显示（保持三格顺序，两块各拿一半宽）
            GridLayout.LayoutParams(GridLayout.spec(GridLayout.UNDEFINED), GridLayout.spec(GridLayout.UNDEFINED, 1f)).apply {
                width = dp(1)
                height = 0
                setGravity(android.view.Gravity.FILL)
            }
        } else {
            GridLayout.LayoutParams(GridLayout.spec(GridLayout.UNDEFINED), GridLayout.spec(GridLayout.UNDEFINED, 1f)).apply {
                width = ViewGroup.LayoutParams.MATCH_PARENT
                height = dp(1)
                setMargins(dp(14), 0, dp(14), 0)
            }
        }
    }

    /** 守护本体卡：只读展示（版本/pid）+ 点进其控制日志；不提供启停——守护生命周期归 launchd。 */
    private fun paintDaemonCard(snap: JSONObject) {
        val slot = daemonSlot ?: return
        slot.removeAllViews()
        val v = LayoutInflater.from(this).inflate(R.layout.service_card, slot, false)
        val pid = snap.optJSONObject("control")?.optInt("pid") ?: 0
        v.findViewById<TextView>(R.id.service_name).text = "守护"
        v.findViewById<TextView>(R.id.service_tag).text = "8888"
        v.findViewById<TextView>(R.id.service_detail).text = "v${snap.optString("version", "?")} · pid $pid · launchd 常驻"
        val pill = v.findViewById<TextView>(R.id.service_status)
        pill.text = "运行中"; pill.setTextColor(getColor(R.color.green)); pill.setBackgroundResource(R.drawable.pill_soft_green)
        // 2026-11-04 改版：行首状态竖条，与状态胶囊同色，一眼分清好坏
        v.findViewById<View>(R.id.service_status_bar)?.setBackgroundColor(getColor(R.color.green))
        v.also { pressScale(it) }.setOnClickListener { showLogs("daemon", "守护程序", 8888, true) }
        // 自动拉起开关挪到守护卡右侧（2026-10-25 用户点名）：守护本身不给启停，这颗开关只管保活总开关。
        val sw = v.findViewById<Switch>(R.id.sw_power)
        sw.visibility = View.VISIBLE
        sw.contentDescription = "自动拉起"
        sw.setOnClickListener { autoRelaunch?.let { postAutoRelaunch(!it) } }
        autoRelaunchSwitch = sw
        autoRelaunchDetail = null   // 保活状态由开关本身表达，不再单挂一行文案
        paintAutoRelaunch()
        v.layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
            .apply { setMargins(0, 0, 0, 0) }   // 行卡进同一张"服务整体"，间隙归外层容器与分隔线
        slot.addView(v)
    }

    private fun addCard(id:String,name:String,port:Int,s:JSONObject?) {
        val serviceKnown = s != null && s.has("running")
        val running = s?.optBoolean("running") == true
        val detail=listOfNotNull(s?.optString("process","")?.takeIf{it.isNotBlank()}, s?.optString("lifecycle","")?.takeIf{it.isNotBlank()}).joinToString(" · ").ifEmpty { if (serviceKnown) "内置服 · 守护自有" else "读取服务状态…" }
        val cols = serviceColumns()
        // 2026-11-09 修（用户报服务行点不进日志/隧道点不动）：守护行并进 service_list 后它就是
        // 最后一个子项、tag 又为空，旧逻辑把服务行全追加进 daemon_slot——每次 /status 重画守护
        // removeAllViews 连服务行一起端走，手指按着的行被拆掉重建，点击永远落空。
        // 挑行容器要跳过 daemon_slot；分隔线只在新开一行时插（复用行时插会插进行与行之间）
        val lastRow = (0 until list.childCount)
            .map { list.getChildAt(it) }
            .lastOrNull { it.id != R.id.daemon_slot } as? LinearLayout
        val row: LinearLayout
        if (cols > 1 && lastRow != null && (lastRow.tag as? Int) != 1) {   // 多列：往未满的行里塞
            row = lastRow
        } else {                                                     // 单列：每张卡独占一行
            // 新开一行：行间 1dp 分隔线画在上一行之后（daemon 之后的第一行也插一条）
            if (list.childCount > 0) list.addView(View(this).apply {
                layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(1)).apply { setMargins(dp(12), 0, dp(12), 0) }
                setBackgroundColor(getColor(R.color.card_border))
            })
            row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
            list.addView(row, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT))
        }
        val v=LayoutInflater.from(this).inflate(R.layout.service_card,list,false)
        serviceRowDetail[id] = detail
        serviceRows[id] = v   // 登记：隧道行要在流量回包后单独重画详情
        v.findViewById<TextView>(R.id.service_name).text=name
        v.findViewById<TextView>(R.id.service_tag).text="$port"
        v.findViewById<TextView>(R.id.service_detail).text=detail
        val pill=v.findViewById<TextView>(R.id.service_status)
        pill.text=if(!serviceKnown)"读取中…" else if(running)"运行中" else "已停止"
        pill.setTextColor(getColor(if(!serviceKnown)R.color.muted else if(running)R.color.green else R.color.red))
        pill.setBackgroundResource(if(!serviceKnown)R.drawable.tag_chip else if(running)R.drawable.pill_soft_green else R.drawable.pill_soft_red)
        // 2026-11-04 改版：行首 3dp 状态竖条，颜色跟状态胶囊一致（绿=运行中、红=已停止、灰=状态未知）
        v.findViewById<View>(R.id.service_status_bar)?.setBackgroundColor(getColor(if(!serviceKnown)R.color.track else if(running)R.color.green else R.color.red))
         if(!serviceKnown) pill.startAnimation(android.view.animation.AnimationUtils.loadAnimation(this, R.anim.skeleton_pulse)) else pill.clearAnimation()
        // 整卡可点=进该服务日志（替代原「日志」按钮），按压反馈与设备行一致
        v.also{ pressScale(it) }.setOnClickListener{ showLogs(id,name,port,running) }
        // 操作换成开关：开=运行中、关=已停止。保活开着时手动停会被守护 409 拒绝，所以只在确认保活关闭时才给开关
        val swPower = v.findViewById<Switch>(R.id.sw_power)
        // 服务状态未随本次快照确认前，不显示“已停止”开关，避免把 null 当 false。
        val hasServiceState = s != null
        swPower.visibility = if (autoRelaunch == false && hasServiceState) View.VISIBLE else View.GONE
        swPower.isEnabled = hasServiceState
        swPower.isChecked = running
        swPower.contentDescription = if (!hasServiceState) "服务状态读取中" else if (running) "停止 $name" else "启动 $name"
        if (id == "tunnel") {
            // 隧道也是服务（2026-11-09 用户定）：与其它服务同一张行卡，点开隧道页；不给启停开关（启停走隧道页）
            v.findViewById<TextView>(R.id.service_tag).text = "88FRP"
            v.findViewById<TextView>(R.id.service_detail).text = tunnelDetailText(detail)
            swPower.visibility = View.GONE
            v.setOnClickListener { showTunnel() }
        }
        var syncing = false   // 失败回弹时程序改开关不算用户操作，不再发一次指令
        swPower.setOnCheckedChangeListener { _, on ->
            if (syncing) return@setOnCheckedChangeListener
            syncing = true; swPower.isEnabled = false; swPower.alpha = 0.45f
            pill.text = if (on) "正在启动…" else "正在停止…"
            pill.setTextColor(getColor(R.color.amber)); pill.setBackgroundResource(R.drawable.pill_soft_gold)
            request("POST", "/api/v1/services/$id/${if (on) "start" else "stop"}") { body, e -> runOnUiThread {
                val ok = e == null && try { JSONObject(body ?: "").optBoolean("ok", true) } catch (_: Exception) { false }
                if (!ok) {   // 守护没认账就回弹到原状态，界面不撒谎
                    syncing = true
                    swPower.isChecked = !on; swPower.isEnabled = true; swPower.alpha = 1f
                    pill.text = if (running) "运行中" else "已停止"
                    pill.setTextColor(getColor(if (running) R.color.green else R.color.red))
                    pill.setBackgroundResource(if (running) R.drawable.pill_soft_green else R.drawable.pill_soft_red)
                    syncing = false
                    iconlessToast("操作失败：${e ?: "后端未确认状态"}",Toast.LENGTH_SHORT)
                    return@runOnUiThread
                }
                iconlessToast(if (on) "服务已启动" else "服务已停止",Toast.LENGTH_SHORT)
                refresh()   // 结果以 /status 回包为准，重画整页（卡片重建，不必再复位开关）
            }}
        }
        // 行卡进"服务整体"外层卡：不自带边距（行间分隔线在开新行时插）
        val lp = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
        if (cols > 1) { lp.width = 0; lp.weight = 1f }
        lp.setMargins(0, 0, 0, 0)
        v.layoutParams = lp; v.tag = 0
        row.addView(v)
        enterStagger(v, list.childCount)
        if (row.childCount >= cols) row.tag = 1  // 本行已满，下张卡开新行
    }
    private fun showMacProcesses() {
        val root = LayoutInflater.from(this).inflate(R.layout.page_mac_processes, null)
        val list = root.findViewById<ViewGroup>(R.id.mac_process_list)
        val count = TextView(this)
        val tabApps = root.findViewById<TextView>(R.id.mac_tab_apps)
        val tabProcs = root.findViewById<TextView>(R.id.mac_tab_procs)
        // 两种粒度并存：apps=程序级（后台挂起程序也看得见），processes=旧的高占用进程级。
        var mode = "apps"; var apps = listOf<JSONObject>(); var procs = listOf<JSONObject>()
        // render 里关闭后要刷新，但本地函数不能前向引用 load，用变量兜一下。
        var reload: () -> Unit = {}
        fun paintTab() {
            tabApps.setBackgroundResource(if (mode == "apps") R.drawable.chip_bg else 0)
            tabApps.setTextColor(getColor(if (mode == "apps") R.color.accent else R.color.muted))
            tabApps.setTypeface(null, if (mode == "apps") android.graphics.Typeface.BOLD else android.graphics.Typeface.NORMAL)
            tabProcs.setBackgroundResource(if (mode == "procs") R.drawable.chip_bg else 0)
            tabProcs.setTextColor(getColor(if (mode == "procs") R.color.accent else R.color.muted))
            tabProcs.setTypeface(null, if (mode == "procs") android.graphics.Typeface.BOLD else android.graphics.Typeface.NORMAL)
        }
        fun render() {
            list.removeAllViews()
            val rows = if (mode == "apps") apps else procs
            applyCardFlow(list, 320, 3)   // 平板三列并排；手机列数为 1
            count.text = if (mode == "apps") "${apps.size} 个程序 · CPU+内存合计降序" else "${procs.size} 个进程 · CPU+内存合计降序"
            for (p in rows) {
                val row = LayoutInflater.from(this).inflate(R.layout.mac_process_row, list, false)
                row.findViewById<TextView>(R.id.process_name).text = p.optString("name", "未知程序")
                val pid = p.optInt("pid")
                row.findViewById<TextView>(R.id.process_pid).text = if (mode == "apps") {
                    val sub = if (p.optBoolean("background")) "后台挂起" else "前台"
                    val extra = if (p.optInt("processCount", 1) > 1) " · ${p.optInt("processCount")} 进程" else ""
                    "pid $pid · $sub$extra"
                } else "pid $pid"
                row.findViewById<TextView>(R.id.process_cpu).text = "${p.optDouble("cpuPercent", 0.0)}%"
                row.findViewById<TextView>(R.id.process_memory).text = "内存 ${p.optDouble("memoryPercent", 0.0)}%"
                val close = row.findViewById<Button>(R.id.process_close)
                close.visibility = if (p.optBoolean("closable", false)) View.VISIBLE else View.GONE
                close.setOnClickListener {
                    AlertDialog.Builder(this).setTitle("关闭后台程序？").setMessage("关闭该程序可能导致未保存内容丢失。")
                        .setNegativeButton("取消", null).setPositiveButton("确认关闭") { _, _ ->
                            request("POST", "/api/v1/mac/processes/close", JSONObject().put("pid", pid).toString()) { _, e -> runOnUiThread {
                                if (e != null) iconlessToast("关闭失败：$e",Toast.LENGTH_SHORT) else reload()
                            } }
                        }.show()
                }; addFlowCard(list, row)
            }
        }
        fun load() {
            val wasRefreshing = root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).isRefreshing
            request("GET", "/api/v1/mac/processes") { body, error -> runOnUiThread {
                if (wasRefreshing) root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).finishRefresh()
                if (error != null || body == null) { count.text = "读取失败"; list.removeAllViews(); return@runOnUiThread }
                val data = JSONObject(body)
                // 占用列表口径（2026-10-07 用户定）：CPU+内存合计占用高→低；没有关闭入口的系统进程（closable=false）整行隐藏。
                apps = (data.optJSONArray("apps") ?: JSONArray()).let { a -> (0 until a.length()).map { i -> a.getJSONObject(i) } }
                    .filter { it.optBoolean("closable", false) }
                    .sortedByDescending { it.optDouble("cpuPercent", 0.0) + it.optDouble("memoryPercent", 0.0) }
                procs = (data.optJSONArray("processes") ?: JSONArray()).let { a -> (0 until a.length()).map { i -> a.getJSONObject(i) } }
                    .filter { it.optBoolean("closable", false) }
                    .sortedByDescending { it.optDouble("usagePercent", 0.0) }
                render()
            } }
        }
        reload = { load() }
        tabApps.setOnClickListener { if (mode != "apps") { mode = "apps"; paintTab(); render() } }
        tabProcs.setOnClickListener { if (mode != "procs") { mode = "procs"; paintTab(); render() } }
        paintTab()
        root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).onRefresh = { load() }
        openPage("mac_processes", root); load()
    }

    private fun showLogs(id:String,name:String,port:Int,running:Boolean) {
        val root=LayoutInflater.from(this).inflate(R.layout.page_logs,null)
        root.tag=port
        paintStatePill(root.findViewById(R.id.log_state), running, if(running)"运行中" else "已停止"); loadServiceState(root, id)
        root.findViewById<Button>(R.id.log_update).visibility = View.GONE
         // 启停挪到首页服务卡按钮，日志页只看流
        val scroll=root.findViewById<ScrollView>(R.id.log_scroll); val logs=root.findViewById<LinearLayout>(R.id.log_list); var before=Int.MAX_VALUE; var loading=false; var earlier=true
        // 历史接口和实时流有短暂重叠；按守护端行号去重，老日志没有行号时按原文去重。
        val shownLineNos=HashSet<Int>(); val shownLegacy=HashSet<String>()
        fun afterLayout(action:()->Unit){scroll.viewTreeObserver.addOnGlobalLayoutListener(object:ViewTreeObserver.OnGlobalLayoutListener{override fun onGlobalLayout(){scroll.viewTreeObserver.removeOnGlobalLayoutListener(this);action()}})}
        fun atBottom() = scroll.height == 0 || scroll.getChildAt(0).height - scroll.height - scroll.scrollY < dp(40)
        fun appendUnique(line:String, detail:JSONObject?, atTop:Boolean=false):Boolean {
            val n=detail?.optInt("n",-1) ?: -1
            if(n>=0 && !shownLineNos.add(n)) return false
            if(n<0 && !shownLegacy.add(line)) return false
            val row=logRow(line,detail,root.tag as Int,n)
            if(atTop) logs.addView(row,0) else logs.addView(row)
            return true
        }
        fun liveAppend(line:String, detail:JSONObject? = null) { val stick = atBottom(); if(appendUnique(line,detail) && stick) afterLayout{scroll.fullScroll(ScrollView.FOCUS_DOWN)} }
        fun load(old:Boolean){if(loading||(old&&!earlier))return;loading=true;val wasRefreshing=root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).isRefreshing;val logLoad=root.findViewById<View>(R.id.log_loading);if(before==Int.MAX_VALUE)setLoading(logLoad,true,"正在读取日志…");val c=if(before==Int.MAX_VALUE)"" else "&before=$before";request("GET","/api/v1/logs?port=$port&limit=20$c"){body,error->runOnUiThread{loading=false;setLoading(logLoad,false);if(wasRefreshing)root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).finishRefresh();if(error!=null){logs.addView(logRow("日志加载失败：$error",null,port,-1),0);return@runOnUiThread};try{val d=JSONObject(body!!);val a=d.optJSONArray("lines")?:JSONArray();val det=d.optJSONArray("details");val h=logs.height;before=d.optInt("nextBefore",0);earlier=d.optBoolean("hasEarlier",false);for(i in a.length()-1 downTo 0){val detail=if(det!=null&&i<det.length())det.optJSONObject(i) else null;appendUnique(a.getString(i),detail,true)};if(!old)afterLayout{scroll.fullScroll(ScrollView.FOCUS_DOWN)}else afterLayout{scroll.scrollTo(0,(logs.height-h).coerceAtLeast(0))}}catch(e:Exception){logs.addView(logRow("日志解析失败：${e.message}",null,port,-1),0)}}}}
        // 上拉刷新：拉最新一页日志（SSE 断流时的手动兜底），按行号去重、不动历史分页指针
        val pull = root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh)
        fun refreshLatest() {
            val stick = atBottom()
            request("GET", "/api/v1/logs?port=$port&limit=50") { body, error -> runOnUiThread {
                pull.finishRefresh()
                if (error != null || body == null) { iconlessToast("刷新日志失败：${error ?: "无响应"}",Toast.LENGTH_SHORT); return@runOnUiThread }
                try {
                    val d = JSONObject(body!!); val a = d.optJSONArray("lines") ?: JSONArray(); val det = d.optJSONArray("details")
                    for (i in 0 until a.length()) { val detail = if (det != null && i < det.length()) det.optJSONObject(i) else null; appendUnique(a.getString(i), detail) }
                    if (stick) afterLayout { scroll.fullScroll(ScrollView.FOCUS_DOWN) }
                } catch (e: Exception) { logs.addView(logRow("日志解析失败：${e.message}", null, port, -1)) }
            } }
        }
        scroll.setOnScrollChangeListener{_:View, _:Int,y:Int, _:Int, _:Int->if(y<60)load(true)}
        pull.onRefresh = { before=Int.MAX_VALUE; earlier=true; load(false) }
        pull.onRefreshUp = { refreshLatest() }
        // 实时流只在日志页活着，退到父页即断流（断流动作跟着这一层登记，不再由退场函数猜页面）
        // 日志页是沉浸页：藏底栏、返回走页头右上角按钮或系统返回
        openPage("logs", root, onLeave = { stopLogStream() })
        load(false)
        startLogStream(port){line,detail->runOnUiThread{if(pageName=="logs")liveAppend(line,detail)}}
    }

    // ---- AI 聊天页（Bridge）：会话选择 + 历史 + SSE 流式对话；数据只来自守护 /api/v1/bridge/*，拉不到就诚实空态 ----
    /** 聊天加号上传的一条待传附件（2026-11-10）：本机已备好缓存文件，macPath 是上传成功后
     *  守护回包里的电脑侧绝对路径（发送时挂进 prompt 的 files）；err 非空就是失败了。 */
    private data class ChatAttach(val name: String, val image: Boolean,
                                  var macPath: String? = null, var uploading: Boolean = false,
                                  var err: String? = null)
    /** 当前待传附件 + 附件条视图（聊天加号上传，2026-11-10）：放类字段——
     *  send() 定义在附件态代码之前，局部变量挂不住；chatPage 是单例，随页同寿就是作用域。 */
    private val chatAttach = ArrayList<ChatAttach>()
    private var chatAttachStrip: LinearLayout? = null
    private var chatAttachStripScroll: View? = null

    /** 把消息文本里的 [附件 名字] 行拆出来：返回（剩余正文, 附件名清单）。
     *  活动气泡（send 拼的）与历史回放（守护 _messages_v1 补的 part）同款格式，两端共用这一个拆法。 */
    private fun splitAttTags(text: String): Pair<String, List<String>> {
        if (!text.contains("[附件 ")) return Pair(text, emptyList())
        val body = StringBuilder(); val names = ArrayList<String>()
        for (ln in text.split("\n")) {
            val t = ln.trim()
            if (t.startsWith("[附件 ") && t.endsWith("]") && t.length > 6) names.add(t.removePrefix("[附件 ").removeSuffix("]"))
            else body.append(ln).append("\n")
        }
        return Pair(body.toString().trimEnd('\n'), names)
    }

    /** 已发消息下方的图片附件 chip（2026-11-10 用户定）：「引用」附件条同款样式——
     *  bg_input 实底 + ic_file_image accent 图标 + 名字（超 168dp 中间截断）；不带叉，发出去的不可摘。 */
    private fun makeSentAttChip(name: String): View = LinearLayout(this).apply {
        orientation = LinearLayout.HORIZONTAL
        gravity = Gravity.CENTER_VERTICAL
        setBackgroundResource(R.drawable.bg_input)
        setPadding(dp(10), dp(7), dp(8), dp(7))
        val iv = android.widget.ImageView(this@MainActivity).apply {
            setImageResource(R.drawable.ic_file_image)
            imageTintList = ColorStateList.valueOf(getColor(R.color.accent))
        }
        addView(iv, LinearLayout.LayoutParams(dp(15), dp(15)).apply { marginEnd = dp(6) })
        val name1 = TextView(this@MainActivity).apply {
            text = name; textSize = 11.5f; maxLines = 1; setSingleLine(true)
            ellipsize = android.text.TextUtils.TruncateAt.MIDDLE
            setTextColor(getColor(R.color.muted))
            maxWidth = dp(168)
        }
        addView(name1, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT))
    }

    /** 附件条重画：每一项一条 chip（图标＋名字＋叉），上传中只给名字，失败给红字失败原因 */
    private fun renderAttachStripNow() {
        val strip = chatAttachStrip ?: return
        val scroll = chatAttachStripScroll ?: return
        strip.removeAllViews()
        if (chatAttach.isEmpty()) {
            scroll.visibility = View.GONE
            return
        }
        scroll.visibility = View.VISIBLE
        for ((idx, item) in chatAttach.withIndex()) {
            val chip = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setBackgroundResource(R.drawable.bg_input)
                setPadding(dp(10), dp(7), dp(8), dp(7))
            }
            val iv = android.widget.ImageView(this).apply {
                setImageResource(if (item.image) R.drawable.ic_file_image else R.drawable.ic_file_doc)
                imageTintList = ColorStateList.valueOf(getColor(R.color.accent))
            }
            chip.addView(iv, LinearLayout.LayoutParams(dp(15), dp(15)).apply { marginEnd = dp(6) })
            val name = TextView(this).apply {
                text = when {
                    item.uploading -> "${item.name} · 上传中…"
                    item.err != null -> "${item.name} · ${item.err}"
                    else -> item.name
                }
                textSize = 11.5f
                maxLines = 1
                ellipsize = android.text.TextUtils.TruncateAt.MIDDLE
                setTextColor(getColor(if (item.err != null) R.color.red else R.color.muted))
                setSingleLine(true)
            }
            chip.addView(name, LinearLayout.LayoutParams(dp(168), ViewGroup.LayoutParams.WRAP_CONTENT))
            val rm = android.widget.ImageView(this).apply {
                setImageResource(R.drawable.ic_close)
                imageTintList = ColorStateList.valueOf(getColor(R.color.muted))
                layoutParams = LinearLayout.LayoutParams(dp(20), dp(20)).apply { marginStart = dp(8) }
            }
            chip.addView(rm, rm.layoutParams)
            pressScale(rm)
            tapOnly(rm) {
                val at = chatAttach.indexOf(item)
                if (at >= 0) { chatAttach.removeAt(at); renderAttachStripNow() }
            }
            strip.addView(chip, LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT
            ).apply { marginStart = dp(if (idx == 0) 0 else 6) })
        }
    }
    private data class ChatMsg(val role: String, var text: String, var collapsed: Boolean = false,
                               /** 「工作过程」抽屉里每个分组（思考 / 各工具动作）的展开状态：分组名 → 是否展开 */
                               val procOpen: MutableMap<String, Boolean> = mutableMapOf(),
                               /** 分组解析缓存（2026-10-29 卡顿修复）：文本没变就不重解析，滚动回看不再逐条重算 */
                               var procCacheKey: String? = null,
                               var procGroupsCache: List<ProcGroup>? = null,
                               /** Markdown 渲染缓存（2026-10-29 掉帧修复）：成熟信息流做法——
                                *  解析一次存成 Spanned，滚动回看直接贴缓存，绝不在绑定里重解析 */
                               var mdRendered: CharSequence? = null,
                               var mdSrc: String? = null,
                               /** 抽屉视图版本号：折叠/展开才 +1；版本没变绑定时直接复用已建好的视图 */
                               var procVersion: Int = 0,
                               /** 问题卡片（role=question）：守护 question 事件的结构数据（requestID + questions） */
                               var qPayload: org.json.JSONObject? = null,
                               /** 卡片状态：0 待回答 / 1 已回答 / 2 已拒绝 */
                               var qState: Int = 0,
                               /** 已提交的回答（逐题录入文本）：question_closed 时回填，滚动回看有结果可读 */
                               var qAnswers: List<String> = emptyList(),
                               /** 每题已点选的选项 label 集合（与 questions 同序对齐） */
                               val qSelected: MutableList<LinkedHashSet<String>> = mutableListOf(),
                               /** 每题自定义输入的草稿（TextWatcher 实时同步，重绑不丢） */
                               val qCustom: MutableList<android.text.Editable?> = mutableListOf(),
                               /** 卡片视图版本号：选择/提交/终态变化 +1，绑定复用走抽屉同款规则 */
                               var qVersion: Int = 0)
    /** OpenCode 原生事件流连接（GET /api/v1/bridge/events）：聊天输出与状态同步的唯一通道，
     *  页面生命周期常驻——比收发每轮开一条流简单可靠，断线自动 5 秒重连（startPageEvents）。 */
    private var bridgeEventStream: ControlLink.SseStream? = null
    private var chatGen = 0
    /** 「工作过程」抽屉的一个分组：标题（思考 / 某个工具动作）+ 组内条目 */
    private class ProcGroup(val title: String) { val items = mutableListOf<String>() }

    /** 本轮更早几步的正文在抽屉里的组名（2026-11-10 用户定：除最后的结论，中间产物全收进过程） */
    private val MID_GROUP = "✍ 中间正文"

    /** 用户按停止后的终态标记行（红字，与"—— 已结束 ——"同款形态） */
    private val ABORT_MARK = "—— 已打断 ——"

    /** 抽屉里的中间正文只留一行摘要：原文可能几百字，抽屉是"看一眼干了啥"的地方，
     *  与守护侧思考记录截 200 字同一口径（2026-10-30 历史过长把 App 卡死过的教训） */
    private fun procDigest(text: String): String =
        text.replace('\n', ' ').replace(Regex("\\s+"), " ").trim().take(200)

    /** 抽屉原文 → 分组：💭 行归「思考」，⚙ 行按动作名归组（同名合并，同一动作调多次算多次），
     *  ✍ 行是本轮更早几步的正文（中间产物，2026-11-10 用户定收进过程）归「中间正文」 */
    private fun parseProcGroups(text: String): List<ProcGroup> {
        val groups = LinkedHashMap<String, ProcGroup>()
        for (raw in text.split("\n")) {
            val line = raw.trim()
            if (line.isEmpty()) continue
            val g: ProcGroup
            val item: String
            if (line.startsWith("💭")) {
                g = groups.getOrPut("💭 思考") { ProcGroup("💭 思考") }
                item = line.removePrefix("💭").trim()
            } else if (line.startsWith("✍")) {
                g = groups.getOrPut(MID_GROUP) { ProcGroup(MID_GROUP) }
                item = line.removePrefix("✍").trim()
            } else if (line.startsWith("⚙")) {
                val body = line.removePrefix("⚙").trim()
                val sep = body.indexOf("：")
                val title = if (sep > 0) body.substring(0, sep).trim() else body.substringBefore(" · ").trim()
                g = groups.getOrPut(title) { ProcGroup(title) }
                item = body
            } else {
                g = groups.getOrPut("其他") { ProcGroup("其他") }
                item = line
            }
            g.items.add(item)
        }
        return groups.values.toList()
    }

    /** 计数档（思考/读取/执行三档为主，2026-11-08 用户定）；「中间」只在真的折进过中间正文时才露，
     *  没折就不显示，别在标题里挂个 0 制造噪音。
     *  「执行」只统计工具执行：未识别的杂行（「其他」组）不算进去，别搞错口径 */
    private fun bucketSummary(groups: List<ProcGroup>): String {
        var think = 0; var reads = 0; var execs = 0; var mids = 0
        for (g in groups) when {
            g.title.contains("思考") -> think += g.items.size
            g.title == MID_GROUP -> mids += g.items.size
            g.title == "其他" -> {}   // 杂行不是工具执行，不计
            isReadAction(g.title) -> reads += g.items.size
            else -> execs += g.items.size
        }
        val parts = mutableListOf("思考 $think", "读取 $reads", "执行 $execs")
        if (mids > 0) parts.add("中间 $mids")
        return parts.joinToString(" · ")
    }

    /** 计数分桶（2026-10-29 用户定三档显示）：读查类动作归「读取」，其余动作归「执行」 */
    private fun isReadAction(title: String): Boolean =
        listOf("读", "检索", "查", "搜索", "找", "列", "取", "摘要", "提取", "核对").any { title.contains(it) }

    /** 只保留最近 rounds 轮（以用户消息为轮头），更早的收成一行提示：
     *  列表条目少、滚动不卡（2026-10-29 用户定） */
    /** 聊天页是 pager 的独立主页，只建一次并缓存：重建会丢会话上下文与流式状态。 */
    private var chatPage: View? = null
    /** 回前台时刷新会话清单的钩子（聊天页建好时挂上）：退出 APP 后回来，状态得重新认一次。 */
    private var chatRefreshSessions: (() -> Unit)? = null
    /** 是否真的离开过 APP（onStop 置位）：区分"刚启动的 onResume"与"从后台回来"，
     *  只有后者才需要重建事件流——后台被系统冻结时，连 5 秒重连定时器都会停摆。 */
    private var wasBackgrounded = false

    /** 把输入框的光标滚进可视区：光标已在可视区（含 8dp 右余量）就不动，出界才最小量滚进来。
     *  旧版对任何光标变动都按「光标贴右边 20dp」滚——点选文字中段也会把光标前一两个字顶到最右
     *  （2026-11-07 用户报）；现在只有真出界才滚，点在哪儿就停在哪儿。 */
    private fun scrollCaretIntoView(et: EditText, sv: HorizontalScrollView) {
        val l = et.layout ?: return
        val view = sv.width - sv.paddingLeft - sv.paddingRight
        if (view <= 0 || l.width <= view) return
        val idx = et.selectionStart.coerceAtLeast(0)
        val caret = (et.paddingLeft + l.getPrimaryHorizontal(idx)).toInt()
        val margin = dp(8)
        val leftEdge = sv.scrollX + sv.paddingLeft
        val rightEdge = sv.scrollX + view - margin
        if (caret >= leftEdge && caret <= rightEdge) return
        val target = if (caret < leftEdge) caret - dp(20) else caret - view + dp(20)
        val max = (l.width + et.paddingLeft + et.paddingRight - view).coerceAtLeast(0)
        sv.post { sv.scrollTo(target.coerceIn(0, max), 0) }
    }

    /** 手动唤起输入法（点输入框空白处时用）。 */
    private fun showSoftKeyboard(v: View) {
        v.requestFocus()
        val imm = getSystemService(InputMethodManager::class.java) ?: return
        imm.showSoftInput(v, InputMethodManager.SHOW_IMPLICIT)
    }

    private fun buildChatPage(): View {
        chatPage?.let { return it }
        val gen = ++chatGen
        bridgeEventStream?.cancel(); bridgeEventStream = null
        val root = LayoutInflater.from(this).inflate(R.layout.page_chat, null)
        val list = root.findViewById<RecyclerView>(R.id.chat_list)
        val loading = root.findViewById<View>(R.id.chat_loading)
        val empty = root.findViewById<View>(R.id.chat_empty)
        val sessionsBox = root.findViewById<LinearLayout>(R.id.chat_sessions)
        val sessionsScroll = root.findViewById<View>(R.id.chat_sessions_scroll)
        // 滚动冻结水位动画（2026-11-08 掉帧教训的护栏）：滚动回调置 paused，
        // 静止 120ms 自动恢复——滚动帧预算不让给波浪重绘
        val waveResumeTick = Runnable { WaveFillDrawable.scrollPaused = false }
        sessionsScroll.setOnScrollChangeListener { _, _, _, _, _ ->
            WaveFillDrawable.scrollPaused = true
            sessionsScroll.removeCallbacks(waveResumeTick)
            sessionsScroll.postDelayed(waveResumeTick, 120)
        }
        val input = root.findViewById<ChatInput>(R.id.chat_input)
        val inputScroll = root.findViewById<HorizontalScrollView>(R.id.chat_input_scroll)
        // 输入框左右滑动＝滚动输入框里的文字（InputScrollView 接管，光标不跟着跑）；
        // 光标自己动了（打字/点选）就把光标滚进可视区，别让它跑出屏幕。
        input.onCaretMoved = { scrollCaretIntoView(input, inputScroll) }
        inputScroll.setOnClickListener {
            input.requestFocus(); showSoftKeyboard(input)
            scrollCaretIntoView(input, inputScroll)   // 光标可能在可视区外，一并滚进来
        }
        val sendBtn = root.findViewById<ImageButton>(R.id.chat_send)
        val newBubble = root.findViewById<TextView>(R.id.chat_new_bubble)

        val messages = ArrayList<ChatMsg>()
        var currentSessionId: String? = null
        var streaming = false
        var streamMsg: ChatMsg? = null   // 本轮正在续写的回复气泡：抽屉可能插在它前面，不能只认最后一条
        var procMsg: ChatMsg? = null     // 本轮大抽屉：连续的思考+工具活动合并成一条，默认折叠
        /** 气泡正在写的是本轮哪一步（伪 partID 的 assistant 消息前缀）：前缀一变，前一步的正文
         *  就定性成中间产物，折进抽屉（2026-11-10 用户定「除最后的结论都收进过程」） */
        var streamStepKey = ""
        var chatMarkwon: io.noties.markwon.Markwon? = null   // AI 回复按 Markdown 渲染
        val chatLinkMovement = ChatLinkMovement()            // 聊天气泡可点链接的路由器（整页共用一个）
        // Markdown 渲染备忘录（2026-11-08 用户报"任务结束还闪"）：缓存挂在消息对象上会被收尾/
        // 静默回填的整表重建抹掉——新对象滚入视口要重新渲染，先贴纯文本、渲染完一帧突换成成稿，
        // 这就是滑动时的文字闪烁。改按全文指纹（长度+hash）跨重建记档，滚入即成稿不换体。
        // accessOrder=true 变访问序 LRU，超龄条目剔除旧档；渲染失败档原文，不再反复重试突换。
        val mdMemo = LinkedHashMap<String, CharSequence>(64, 0.75f, true)
        fun mdMemoKey(src: String): String = "${src.length}:${src.hashCode()}"
        fun mdMemoPut(key: String, s: CharSequence) {
            mdMemo[key] = s
            val it = mdMemo.keys.iterator()
            while (mdMemo.size > 60) { it.next(); it.remove() }
        }
        var procLastThought = false      // 抽屉里最后写入的是否为思考段：连续思考增量并进同一段
        var streamToken = 0               // 流式归属令牌：切会话时递增作废旧流回调，防止旧事件写进新会话界面
        var turnErrored = false           // 本轮是否已向用户显示过错误提示：收尾时不再补"没有回复"这类废话
        var turnAborted = false           // 本轮是不是用户自己按的停止：abort 的终态事件不再重复报错刷屏
        var curWasNew = false             // 本轮是不是新会话（收尾时决定要不要重拉会话清单）
        /** 本轮发起的时刻：开局那零点几秒引擎还没登记 busy，快照此时说"空闲"不算数 */
        var streamStartedAt = 0L
        /** 只有"真从后台回来"才允许快照把正在流式的轮次判为结束：前台运行时终态一律由事件驱动 */
        var trustSnapshotEnd = false
        var lastSentText = ""             // 本轮发送的原文：新会话拿到 id 时先拿它占位标题
        var sessionList: List<JSONObject> = emptyList()
        var compactThreshold = 10   // 压缩入口的用量阈值（2026-11-11 用户定：超 10% 即放出，不再对齐自动压缩触发点）
        var sessionsError: String? = null
        var sessionsLoaded = false
        // 首次成功拿到会话清单前，若用户主动选了新会话/其他会话，不能再覆盖他的选择。
        var userSelectedSession = false
        // 当前会话被外部删掉（定时提炼任务会删掉自己那条会话）时的确认计数：
        // 连续两次清单里都找不到它，才认定真被删了（避免刚建好的会话被误判）
        var missingSid: String? = null
        var missingCount = 0
        var sessionGonePending = false   // 正在流式时先记下，等这轮收完再清，不打断界面
        var initialSessionDecisionMade = false

        // 输入框暂存跟会话走（2026-11-11 用户定）：切换会话时暂存内容同步切换——
        // 每个会话（含"新对话"态，键用空串）各记一份草稿，切走前存、切入即还；
        // 发送即清掉该会话那份（发出去的话不再回填）。LRU 上限 40 份防长内存积
        val draftBySession = LinkedHashMap<String, String>(16, 0.75f, true)
        fun saveDraft() {
            draftBySession[currentSessionId ?: ""] = input.text.toString()
            val dit = draftBySession.keys.iterator()
            while (draftBySession.size > 40) { dit.next(); dit.remove() }
        }
        fun restoreDraft() {
            input.setText(draftBySession[currentSessionId ?: ""] ?: "")
            input.setSelection(input.text.length)
        }
        fun clearDraft() { draftBySession.remove(currentSessionId ?: "") }

        // 空态占位（2026-11-02 用户要求）：聊天页没有会话、没有内容时显示一张插画，
        // 出现即代表"消息区真的空"，不是装饰；加载中不显示，免得跟骨架打架。
        var chatLoadingOn = false
        fun refreshChatEmpty() {
            val v = empty
            v.visibility = if (messages.isEmpty() && !chatLoadingOn) View.VISIBLE else View.GONE
        }
        // 聊天页的加载态统一走这里：顺带把空态占位一起开关
        fun setChatLoading(on: Boolean, label: CharSequence? = null) {
            chatLoadingOn = on
            setLoading(loading, on, label)
            refreshChatEmpty()
        }

        val lm = LinearLayoutManager(this)
        list.layoutManager = lm
        list.itemAnimator = null   // 流式高频刷新时关掉增删动画：动画本身是滚动卡顿的一大来源
        list.setItemViewCacheSize(16)   // 多缓存 16 条已绑好的行：往回滑直接贴现成的，不重新绑定重建
        val wide = (resources.displayMetrics.widthPixels * 0.78f).toInt()
        // 过程抽屉的限宽：页根 LinearLayout 自带左右 20dp 内边距，能用的整行宽＝屏宽−40dp；
        // bg_inner 盒子再吃 10dp 横向内边距，逐条 TextView 再让 14dp 缩进＋4dp 余量。
        // 旧版按"屏宽 94%"算上限（0.94×屏宽 > 可用行宽），手机上整条抽屉伸出屏幕右缘
        // （2026-11-10 用户报"超出了屏幕宽度"）——先扣页级 padding 再谈百分比。
        // 头部条、分组行、磨砂盒都用 MATCH_PARENT 撑满行，这里只给逐条 TextView 兜底。
        val procWide = resources.displayMetrics.widthPixels - dp(68)
        val density = resources.displayMetrics.density

        // 抽屉分组解析缓存：文本没变直接复用上次结果，滚动回看/重绘不再整段重解析
        fun groupsOf(m: ChatMsg): List<ProcGroup> {
            val c = m.procGroupsCache
            if (c != null && m.procCacheKey === m.text) return c
            val g = parseProcGroups(m.text)
            m.procCacheKey = m.text; m.procGroupsCache = g
            return g
        }

        // 执行中摊开的过程信息流（2026-11-07 用户定）：思考/执行/接口到达什么就往下追加什么，
        // 全文展示不折叠不截断，窗口定高、内容在里面持续滚——新内容一到自动滚到最底下。
        // 行视图追加式增量（tag 记已画条数）：本轮内容只增不减，不整列重建（120ms 流式刷新扛得住）；
        // 条数变少（新轮次/回滚）才整列重画。
        // 窗高=6 排信息展示（2026-11-07 用户定）：6 行行高 + 每行 2dp 上距，行高按下样式实测，只量一次
        var flowRowH = -1
        fun flowWindowH(): Int {
            if (flowRowH < 0) {
                val probe = TextView(this)
                probe.text = "· 测"
                probe.textSize = 10.5f
                probe.typeface = android.graphics.Typeface.MONOSPACE
                probe.setLineSpacing(0f, 1.2f)
                probe.measure(View.MeasureSpec.AT_MOST or procWide, View.MeasureSpec.UNSPECIFIED)
                flowRowH = probe.measuredHeight.coerceAtLeast(dp(12))
            }
            return flowRowH * 6 + (2 * density).toInt() * 6
        }
        fun fillProcTail(box: android.widget.ScrollView, groups: List<ProcGroup>) {
            // 窗参数（定高信息流窗）由建窗处定，这里只管往里灌内容
            val col = box.getChildAt(0) as LinearLayout
            val items = groups.flatMap { g -> g.items }
            val drawn = box.tag as? Int ?: 0
            fun line(it: String): TextView = TextView(this).apply {
                text = "· $it"
                textSize = 10.5f
                setTextColor(getColor(R.color.muted_dim))
                typeface = android.graphics.Typeface.MONOSPACE
                maxWidth = procWide
                setLineSpacing(0f, 1.2f)
                val lp = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT)
                lp.marginStart = (12 * density).toInt()
                lp.topMargin = (2 * density).toInt()
                layoutParams = lp
            }
            if (items.size >= drawn) col.let { c -> for (it in items.drop(c.childCount)) c.addView(line(it)) }
            else { col.removeAllViews(); for (it in items) col.addView(line(it)) }
            box.tag = items.size
            // 有新内容才跟滚（默认始终看最新）；滚走旧位置这件事交给下一次拉回，不打断用户回看
            if (items.size != drawn) box.post {
                if (box.isAttachedToWindow) box.fullScroll(View.FOCUS_DOWN)
            }
        }

        // 「工作过程」抽屉：标题行是整个抽屉的开关。2026-11-10 用户定「控制器做大」——旧版是
        // 一颗小图标 + 11sp 灰字，看着不像能点的地方；改成一整块带底描边的实心条（≥46dp 触达高，
        // 主标题＋计数副标题两行，尾部矢量尖角表明开合方向）。展开后每个分组再单独折叠。
        // 视图复用（2026-10-29 掉帧修复）：这条消息这个版本已经建好就直接返回，
        // 滚动回看不再整段重建几十个 TextView；只有折叠状态变了（版本号 +1）才重建
        fun renderProc(box: LinearLayout, m: ChatMsg, holder: RecyclerView.ViewHolder) {
            val prev = box.tag as? Triple<*, *, *>
            if (prev != null && prev.first === m && prev.second == m.procVersion &&
                prev.third == m.text && box.childCount > 0) return
            box.removeAllViews()
            box.tag = Triple(m, m.procVersion, m.text)
            fun toggle(action: () -> Unit) {
                action()
                m.procVersion++
                val pos = holder.bindingAdapterPosition
                if (pos != RecyclerView.NO_POSITION) list.adapter?.notifyItemChanged(pos)
            }
            fun line(text: String, size: Float, color: Int, indentDp: Int = 0, topDp: Int = 0): TextView {
                val t = TextView(this)
                t.text = text
                t.textSize = size
                t.setTextColor(getColor(color))
                t.typeface = android.graphics.Typeface.MONOSPACE
                t.maxWidth = procWide
                t.setLineSpacing(0f, 1.2f)
                val lp = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT)
                if (indentDp > 0) lp.marginStart = (indentDp * density).toInt()
                if (topDp > 0) lp.topMargin = (topDp * density).toInt()
                t.layoutParams = lp
                return t
            }
            /** 尖角：展开朝下、收起朝右（矢量图标转 90°，不用字符冒充图标） */
            fun chevron(sizeDp: Int, open: Boolean, tint: Int): ImageView {
                val iv = ImageView(this)
                val lp = LinearLayout.LayoutParams(dp(sizeDp), dp(sizeDp))
                lp.marginStart = dp(6)
                iv.layoutParams = lp
                iv.setImageResource(R.drawable.ic_arrow_down)
                iv.imageTintList = ColorStateList.valueOf(getColor(tint))
                iv.rotation = if (open) 0f else -90f
                return iv
            }
            val groups = groupsOf(m)
            // 开始执行还没拿到任何事件：如实显示"思考中…"，不摆一排 0 次
            val summary = if (groups.isEmpty()) "思考中…" else bucketSummary(groups)
            val open = !m.collapsed
            // 底盘盒子（2026-11-10 用户定，同日"雾面/透明"撤回）：过程不走描边卡片——
            // 用共享的 bg_inner 实底（card_inner 暗色、无描边、10dp 圆角），开关行和
            // 展开后的分组/条目全落在这同一个盒子里；收起时盒子里只剩一行开关。
            val dock = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                setBackgroundResource(R.drawable.bg_inner)
                setPadding(dp(10), dp(6), dp(10), dp(6))
            }
            val dlp = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT)
            dlp.topMargin = dp(2); dlp.bottomMargin = dp(2)
            dock.layoutParams = dlp
            val head = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                minimumHeight = dp(38)
                contentDescription = "工作过程"
            }
            val brain = ImageView(this).apply {
                setImageResource(R.drawable.ic_brain)
                imageTintList = ColorStateList.valueOf(getColor(R.color.accent))
            }
            // 标题行只有图标＋计数（2026-11-11 用户定："过程"两个字删掉，图标本身就说明是什么）
            val blp = LinearLayout.LayoutParams(dp(18), dp(18))
            blp.marginEnd = dp(8)
            brain.layoutParams = blp
            val subTv = TextView(this).apply {
                text = summary
                textSize = 11f
                setTextColor(getColor(R.color.muted))
                typeface = android.graphics.Typeface.MONOSPACE
                setLineSpacing(0f, 1.15f)
                maxLines = 1
                ellipsize = android.text.TextUtils.TruncateAt.END
            }
            val slp = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT)
            slp.marginStart = dp(8); slp.marginEnd = dp(8)
            slp.width = 0; slp.weight = 1f    // 计数占满中段：尖角自然顶到行尾，向上翻时不再顶着标题挤
            subTv.layoutParams = slp
            head.addView(brain); head.addView(subTv)
            head.addView(chevron(18, open, R.color.muted))
            tapOnly(head) { toggle { m.collapsed = !m.collapsed } }
            dock.addView(head)
            if (!m.collapsed) {
                // 展开后的分组与条目同住一个磨砂盒（不再散在盒外）
                for (g in groups) {
                    val unit = if (g.title == "💭 思考" || g.title == MID_GROUP) "段" else "次"
                    val gOpen = m.procOpen[g.title] == true
                    val gRow = LinearLayout(this).apply {
                        orientation = LinearLayout.HORIZONTAL
                        gravity = Gravity.CENTER_VERTICAL
                        minimumHeight = dp(36)
                        setPadding(dp(2), dp(4), dp(2), dp(4))
                    }
                    val glp = LinearLayout.LayoutParams(
                        LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT)
                    glp.topMargin = dp(4)
                    gRow.layoutParams = glp
                    val gTitle = TextView(this).apply {
                        text = "${g.title}（${g.items.size}$unit）"
                        textSize = 12f
                        setTextColor(getColor(if (gOpen) R.color.accent else R.color.fg_soft))
                        typeface = android.graphics.Typeface.MONOSPACE
                    }
                    gTitle.layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
                    gRow.addView(chevron(16, gOpen, if (gOpen) R.color.accent else R.color.muted_dim))
                    gRow.addView(gTitle)
                    tapOnly(gRow) { toggle { m.procOpen[g.title] = !gOpen } }
                    dock.addView(gRow)
                    if (!gOpen) continue
                    for (it in g.items) dock.addView(line("• $it", 10.5f, R.color.muted_dim, indentDp = 14, topDp = 2))
                }
            }
            box.addView(dock)
        }

        // 「AI 问题」卡片：守护 question 事件的题组 → 每题题干+选项（multiple 可多选）
        // +custom 自定义输入；底部「回答 / 拒绝」。回答经守护 POST /api/v1/bridge/question/reply
        // 透传 serve（answers 与题一一对应）。header 短标签不再上卡（2026-11-06 用户定：左上角那行
        // 文案是噪声）；终态不落卡上——question_closed 把整行收进「工作过程」抽屉，卡片随即移除。
        // 视图复用与抽屉同款规则：tag 记 (消息, 版本号, 状态)，三者在才复用已建好的整卡。
        fun renderQuestion(box: LinearLayout, m: ChatMsg, holder: RecyclerView.ViewHolder) {
            val payload = m.qPayload
            val questions = payload?.optJSONArray("questions")
            if (questions == null || questions.length() == 0) {
                box.visibility = View.GONE; box.tag = null
                return
            }
            // 草稿容器对齐（重进/重放补齐场景）：qSelected/qCustom 与题目同序
            if (m.qSelected.size != questions.length()) {
                m.qSelected.clear(); m.qCustom.clear()
                for (k in 0 until questions.length()) {
                    m.qSelected.add(LinkedHashSet()); m.qCustom.add(null)
                }
            }
            val prev = box.tag as? Triple<*, *, *>
            if (prev != null && prev.first === m && prev.second == m.qVersion &&
                prev.third == m.qState && box.childCount > 0) return
            box.removeAllViews()
            box.visibility = View.VISIBLE
            box.tag = Triple(m, m.qVersion, m.qState)

            fun refresh() {
                m.qVersion++
                val pos = holder.bindingAdapterPosition
                if (pos != RecyclerView.NO_POSITION) list.adapter?.notifyItemChanged(pos)
            }

            val card = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                setBackgroundResource(R.drawable.bg_card)
                setPadding(dp(12), dp(11), dp(12), dp(12))
            }
            val clp = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT)
            clp.marginStart = dp(4); clp.marginEnd = dp(60); clp.topMargin = dp(2); clp.bottomMargin = dp(2)
            card.layoutParams = clp
            box.addView(card)

            fun lbl(text: String, size: Float, color: Int, topDp: Int = 0, indentDp: Int = 0): TextView {
                val t = TextView(this)
                t.text = text
                t.textSize = size
                t.setTextColor(getColor(color))
                t.maxWidth = wide
                t.setLineSpacing(0f, 1.2f)
                val lp = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT)
                if (topDp > 0) lp.topMargin = dp(topDp)
                if (indentDp > 0) lp.marginStart = dp(indentDp)
                t.layoutParams = lp
                return t
            }

            for (i in 0 until questions.length()) {
                val q = questions.optJSONObject(i) ?: continue
                val idx = i
                card.addView(lbl(q.optString("question"), 13.5f, R.color.white, topDp = 2))
                if (q.optBoolean("multiple")) card.addView(lbl("可多选", 10f, R.color.muted_dim, topDp = 1))
                val opts = q.optJSONArray("options") ?: JSONArray()
                for (j in 0 until opts.length()) {
                    val o = opts.optJSONObject(j) ?: continue
                    val label = o.optString("label").trim()
                    if (label.isEmpty()) continue
                    val desc = o.optString("description").trim()
                    val t = lbl(if (desc.isEmpty()) label else "$label · $desc", 12f, R.color.fg_soft, topDp = 5)
                    t.setBackgroundResource(R.drawable.chip_bg)
                    t.setPadding(dp(10), dp(7), dp(10), dp(7))
                    val lp = t.layoutParams as LinearLayout.LayoutParams
                    lp.marginStart = 0
                    t.layoutParams = lp
                    t.isSelected = label in m.qSelected[idx]
                    t.setTextColor(getColor(if (label in m.qSelected[idx]) R.color.accent_ink else R.color.fg_soft))
                    if (m.qState == 0) {
                        t.isClickable = true
                        pressScale(t)
                        t.setOnClickListener {
                            if (q.optBoolean("multiple")) {
                                if (!m.qSelected[idx].remove(label)) m.qSelected[idx].add(label)
                            } else {
                                m.qSelected[idx].clear(); m.qSelected[idx].add(label)
                            }
                            refresh()
                        }
                    }
                    card.addView(t)
                }
                if (q.optBoolean("custom")) {
                    val et = android.widget.EditText(this)
                    et.hint = "补充说明（可选）"
                    et.setBackgroundResource(R.drawable.bg_input)
                    et.setPadding(dp(10), dp(8), dp(10), dp(8))
                    et.textSize = 12.5f
                    et.setTextColor(getColor(R.color.white))
                    et.setHintTextColor(getColor(R.color.muted_dim))
                    et.maxLines = 3
                    m.qCustom[idx]?.let { et.text = it }
                    et.addTextChangedListener(object : android.text.TextWatcher {
                        override fun beforeTextChanged(s: CharSequence?, st: Int, c: Int, a: Int) {}
                        override fun onTextChanged(s: CharSequence?, st: Int, c: Int, a: Int) {}
                        override fun afterTextChanged(s: android.text.Editable?) { m.qCustom[idx] = s }
                    })
                    val lp = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT)
                    lp.topMargin = dp(6)
                    et.layoutParams = lp
                    card.addView(et)
                }
            }
            when (m.qState) {
                0 -> {
                    val foot = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
                    val flp = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT)
                    flp.topMargin = dp(9)
                    foot.layoutParams = flp
                    val answersOf = {
                        val answers = JSONArray()
                        var incomplete = false
                        for (k in 0 until questions.length()) {
                            val q = questions.optJSONObject(k) ?: continue
                            val arr = JSONArray()
                            for (label in m.qSelected.getOrNull(k) ?: LinkedHashSet()) arr.put(label)
                            m.qCustom.getOrNull(k)?.toString()?.trim()?.takeIf { it.isNotEmpty() }?.let { arr.put(it) }
                            if (arr.length() == 0 && (q.optJSONArray("options")?.length() ?: 0) > 0) incomplete = true
                            answers.put(arr)
                        }
                        answers to incomplete
                    }
                    val reply = Button(this).apply {
                        text = "回答"
                        textSize = 13f
                        setTextColor(getColor(R.color.accent_ink))
                        setBackgroundResource(R.drawable.btn_primary)
                        minimumWidth = dp(64)
                    }
                    reply.setOnClickListener {
                        if (m.qState != 0) return@setOnClickListener
                        val (answers, incomplete) = answersOf()
                        if (incomplete) {
                            iconlessToast("还有问题没有作答",Toast.LENGTH_SHORT)
                            return@setOnClickListener
                        }
                        reply.buttonLoading(true)
                        val body = JSONObject()
                            .put("requestID", payload.optString("requestID"))
                            .put("answers", answers)
                        request("POST", "/api/v1/bridge/question/reply", body.toString()) { _, e ->
                            runOnUiThread {
                                reply.buttonLoading(false)
                                if (gen != chatGen) return@runOnUiThread
                                if (e != null) iconlessToast("提交失败：$e",Toast.LENGTH_SHORT)
                                // 终态由 question_closed 事件落：整行收起进抽屉，不本地预判
                            }
                        }
                    }
                    val reject = Button(this).apply {
                        text = "拒绝"
                        textSize = 13f
                        setTextColor(getColor(R.color.muted))
                        setBackgroundResource(R.drawable.btn_quiet)
                        minimumWidth = dp(64)
                    }
                    reject.setOnClickListener {
                        if (m.qState != 0) return@setOnClickListener
                        reject.buttonLoading(true)
                        val body = JSONObject().put("requestID", payload.optString("requestID"))
                        request("POST", "/api/v1/bridge/question/reject", body.toString()) { _, e ->
                            runOnUiThread {
                                reject.buttonLoading(false)
                                if (gen != chatGen) return@runOnUiThread
                                if (e != null) iconlessToast("提交失败：$e",Toast.LENGTH_SHORT)
                            }
                        }
                    }
                    val rlp = reply.layoutParams as? LinearLayout.LayoutParams ?: LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT)
                    rlp.marginEnd = dp(8)
                    reply.layoutParams = rlp
                    pressScale(reply); pressScale(reject)
                    foot.addView(reply); foot.addView(reject)
                    card.addView(foot)
                }
                2 -> card.addView(lbl("已拒绝，这轮提问没有回答", 12f, R.color.red, topDp = 6, indentDp = 2))
                else -> card.addView(lbl("已回答", 11f, R.color.muted_dim, topDp = 6, indentDp = 2))
            }
        }

        // 「权限确认」卡片（2026-11-07）：serve 在等人工放行（permission.asked），端上弹卡代答。
        // 三个动作经守护 POST /api/v1/bridge/permission/reply 透传 serve：
        // 允许一次=once / 总是允许=always / 拒绝=reject。终态由 permission.replied 落：整行收进
        // 「工作过程」抽屉，卡片移除——与 question 卡同款收尾。
        fun renderPermission(box: LinearLayout, m: ChatMsg, holder: RecyclerView.ViewHolder) {
            val payload = m.qPayload
            val perId = payload?.optString("requestID").orEmpty()
            if (payload == null || perId.isBlank()) {
                box.visibility = View.GONE; box.tag = null
                return
            }
            val prev = box.tag as? Triple<*, *, *>
            if (prev != null && prev.first === m && prev.second == m.qVersion &&
                prev.third == m.qState && box.childCount > 0) return
            box.removeAllViews()
            box.visibility = View.VISIBLE
            box.tag = Triple(m, m.qVersion, m.qState)

            fun refresh() {
                m.qVersion++
                val pos = holder.bindingAdapterPosition
                if (pos != RecyclerView.NO_POSITION) list.adapter?.notifyItemChanged(pos)
            }

            val card = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                setBackgroundResource(R.drawable.bg_card)
                setPadding(dp(12), dp(11), dp(12), dp(12))
            }
            val clp = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT)
            clp.marginStart = dp(4); clp.marginEnd = dp(60); clp.topMargin = dp(2); clp.bottomMargin = dp(2)
            card.layoutParams = clp
            box.addView(card)

            fun lbl(text: String, size: Float, color: Int, topDp: Int = 0, indentDp: Int = 0): TextView {
                val t = TextView(this)
                t.text = text
                t.textSize = size
                t.setTextColor(getColor(color))
                t.maxWidth = wide
                t.setLineSpacing(0f, 1.2f)
                val lp = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT)
                if (topDp > 0) lp.topMargin = dp(topDp)
                if (indentDp > 0) lp.marginStart = dp(indentDp)
                t.layoutParams = lp
                return t
            }

            val kind = payload.optString("permission")
            card.addView(lbl(when (kind) {
                "external_directory" -> "需要允许访问项目外的目录"
                "bash" -> "需要允许执行命令"
                "edit" -> "需要允许修改文件"
                "webfetch" -> "需要允许访问网页"
                else -> if (kind.isBlank()) "需要你的确认" else "需要允许：$kind"
            }, 13.5f, R.color.white, topDp = 2))
            val pats = payload.optJSONArray("patterns") ?: JSONArray()
            val patStrs = (0 until pats.length()).mapNotNull { pats.optString(it).takeIf { s -> s.isNotBlank() } }
            if (patStrs.isNotEmpty()) card.addView(lbl(patStrs.joinToString(" · "), 12f, R.color.fg_soft, topDp = 5))
            val action = payload.optString("action")
            if (action.isNotBlank()) {
                // 命令/路径摘要：首行太长截断，点开可复制完整内容（长命令不挤死卡片）
                val t = lbl(if (action.length > 220) action.take(220) + "…" else action,
                    11f, R.color.muted, topDp = 6, indentDp = 2)
                t.typeface = android.graphics.Typeface.MONOSPACE
                t.maxLines = 4
                t.setOnClickListener {
                    val cm = getSystemService(android.content.Context.CLIPBOARD_SERVICE) as android.content.ClipboardManager
                    cm.setPrimaryClip(android.content.ClipData.newPlainText("action", action))
                    iconlessToast("已复制完整内容",Toast.LENGTH_SHORT)
                }
                card.addView(t)
            }
            when (m.qState) {
                0 -> {
                    val foot = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
                    val flp = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT)
                    flp.topMargin = dp(9)
                    foot.layoutParams = flp
                    fun act(text: String, style: Int, color: Int, resp: String) {
                        if (m.qState != 0) return
                        val b = Button(this).apply {
                            this.text = text
                            textSize = 13f
                            setTextColor(getColor(color))
                            setBackgroundResource(style)
                            minimumWidth = dp(56)
                        }
                        b.setOnClickListener {
                            m.qState = -1   // 提交中：按钮全区卡住，等 permission.replied 收尾
                            refresh()
                            val body = JSONObject()
                                .put("sessionId", currentSessionId)
                                .put("permissionID", perId)
                                .put("response", resp)
                            request("POST", "/api/v1/bridge/permission/reply", body.toString()) { _, e ->
                                runOnUiThread {
                                    if (gen != chatGen) return@runOnUiThread
                                    if (e != null) {
                                        // 应答失败把卡片放回来重试（终态以 permission.replied 为准，本地不预判）
                                        if (m.qState == -1) { m.qState = 0; refresh() }
                                        iconlessToast("提交失败：$e",Toast.LENGTH_SHORT)
                                    }
                                }
                            }
                        }
                        pressScale(b)
                        val lp = b.layoutParams as? LinearLayout.LayoutParams
                            ?: LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT)
                        lp.marginEnd = dp(8)
                        b.layoutParams = lp
                        foot.addView(b)
                    }
                    act("允许一次", R.drawable.btn_primary, R.color.accent_ink, "once")
                    act("总是允许", R.drawable.btn_quiet, R.color.fg_soft, "always")
                    act("拒绝", R.drawable.btn_quiet, R.color.muted, "reject")
                    card.addView(foot)
                }
                2 -> card.addView(lbl("已拒绝，AI 会停止这个动作", 12f, R.color.red, topDp = 6, indentDp = 2))
                -1 -> card.addView(lbl("提交中…", 11f, R.color.muted_dim, topDp = 6, indentDp = 2))
                else -> card.addView(lbl("已处理", 11f, R.color.muted_dim, topDp = 6, indentDp = 2))
            }
        }

        // 不用 setHasStableIds：行 id 曾取 System.identityHashCode，旧消息对象被回收后，
        // 新对象会复用同一地址哈希，RecyclerView 的稳定 id 缓存把整列误判为"已有视图"跳过绑定，
        // 导致 13 条历史只渲染最后一行、其余全黑（2026-11-02 根因修复）。
        // 成熟聊天列表的做法：全量替换=一次 notifyDataSetChanged，追加=notifyItemInserted，
        // 原地更新=notifyItemChanged，位置通知本身就只重绑受影响行，不需要对象哈希兜底。

        // 「加载更早」状态（2026-11-08 用户定落地）：histRounds=当前已装下的轮数（3 轮一页，
        // 初载最近 3 轮）；点击代理放 adapter 之前声明，「加载更早」函式在其后才定义再赋值，
        // 规避局部函数前向引用（updateToBottom 同款坑）
        var loadMoreClick: () -> Unit = {}
        var histRounds = 3
        var histLoading = false
        var histToken = 0
        val adapter = object : RecyclerView.Adapter<RecyclerView.ViewHolder>() {
            override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): RecyclerView.ViewHolder {
                val v = LayoutInflater.from(parent.context).inflate(R.layout.chat_bubble, parent, false)
                return object : RecyclerView.ViewHolder(v) {}
            }
            override fun getItemCount() = messages.size
            // 流式局部绑定（2026-11-08 用户令落地）：带 payload 的变更通知走这条——
            // 每 120ms 一次的流式刷新只更新正文一格文本，头像/行布局/抽屉结构不重绑，
            // 重绘开销不再随长回复变长线性上涨（性能审查①）
            override fun onBindViewHolder(holder: RecyclerView.ViewHolder, position: Int, payloads: MutableList<Any>) {
                val m = messages.getOrNull(position) ?: return
                if (payloads.isEmpty()) { onBindViewHolder(holder, position); return }
                // process 行（工作过程抽屉）的计数与信息流追加靠整行绑定推进，回退整行——
                // 它的分组解析有缓存、行高定窗，重绑是廉价的；真正贵的是 assistant 长正文
                if (m.role == "process") { onBindViewHolder(holder, position); return }
                val tv = (holder.itemView as LinearLayout).findViewById<TextView>(R.id.chat_text) ?: return
                // 流式中的 assistant 行本来就是纯文本形态（收尾后整行绑定切换渲染）
                tv.text = m.text
                // 整行绑定里那条"空气泡收起"的规则同样要在这跟上：折完中间正文的下一拍
                // 走的是这条廉价路径，不重算可见性就会把刚来的正文一直藏着（2026-11-10）
                if (m.role == "assistant") tv.visibility = if (m.text.isBlank()) View.GONE else View.VISIBLE
            }
            override fun onBindViewHolder(holder: RecyclerView.ViewHolder, position: Int) {
                val m = messages[position]
                val row = holder.itemView as LinearLayout
                val tv = row.findViewById<TextView>(R.id.chat_text)
                val procBox = row.findViewById<LinearLayout>(R.id.chat_proc_box)
                val qBox = row.findViewById<LinearLayout>(R.id.chat_question_box)
                val attBox = row.findViewById<LinearLayout>(R.id.chat_att_box)
                row.orientation = if (m.role == "question" || m.role == "permission" || m.role == "user") LinearLayout.VERTICAL else LinearLayout.HORIZONTAL
                // 附件 chip 容器回收复用安全：每次绑定先清空收起，只有 user 行有图片附件才点亮
                attBox.removeAllViews(); attBox.visibility = View.GONE
                tv.setTextIsSelectable(true)
                // 字距回收复用安全：先归零，正文行再单独放宽（2026-11-11 用户令：正文字间距调大）
                tv.letterSpacing = 0f
                // 气泡样式（2026-10-29 用户定）：AI 的回答不要气泡，直接铺正文；
                // 我的发言保留圆角气泡，四边留出边距，不贴屏幕边缘
                val lp = tv.layoutParams as LinearLayout.LayoutParams
                fun edges(start: Int, end: Int, top: Int, bottom: Int) {
                    lp.marginStart = dp(start); lp.marginEnd = dp(end)
                    lp.topMargin = dp(top); lp.bottomMargin = dp(bottom)
                    tv.layoutParams = lp
                }
                // 回收复用安全：清干净上一role可能的行点击（加载更早行带监听，别的 role 不该有）
                tv.setOnClickListener(null)
                when (m.role) {
                    "loadmore" -> {
                        // 「加载更早」行（2026-11-08 用户定）：取代纯提示的 note 行，可点，
                        // 点击向守护翻一页更早的轮次；文字带剩余未展示条数
                        row.gravity = Gravity.CENTER_HORIZONTAL
                        tv.background = null
                        tv.setPaddingRelative(0, dp(6), 0, dp(2))
                        edges(0, 0, 0, 0)
                        tv.setTextColor(getColor(R.color.accent)); tv.textSize = 12f
                        tv.typeface = null
                        tv.maxWidth = Int.MAX_VALUE
                        tv.setOnClickListener { loadMoreClick() }
                    }
                    "user" -> {
                        row.gravity = Gravity.END
                        tv.setBackgroundResource(R.drawable.bubble_user)
                        tv.setPaddingRelative(dp(12), dp(8), dp(12), dp(8))
                        edges(40, 4, 2, 2)
                        tv.setTextColor(getColor(R.color.white)); tv.textSize = 14.5f; tv.typeface = null
                        tv.maxWidth = wide
                    }
                    "assistant" -> {
                        row.gravity = Gravity.START
                        tv.background = null
                        tv.setPaddingRelative(dp(2), dp(6), dp(2), dp(6))
                        edges(0, 8, 2, 2)
                        tv.setTextColor(getColor(R.color.fg_soft)); tv.textSize = 14.5f; tv.typeface = null
                        // 正文放宽字间距：0.05em（em 随字号自动缩放，2026-11-11 用户令）
                        tv.letterSpacing = 0.05f
                        // AI 正文按屏幕宽度自适应铺满（2026-10-30 用户定）：不设 78% 上限。
                        // 2026-11-02 全黑根因：TextView.setMaxWidth(0) 不是"取消限宽"，
                        // 而是"最大宽度 0 像素"——文本被压成 0 宽、逐字换行撑出几万像素高的空行，
                        // 收尾后唯一可见的 assistant 行因此整屏黑。取消上限要用 Int.MAX_VALUE。
                        tv.maxWidth = Int.MAX_VALUE
                    }
                    "process" -> {
                        row.gravity = Gravity.START
                        tv.background = null
                        tv.setPaddingRelative(0, dp(2), 0, dp(2))
                        edges(0, 0, 0, 0)
                        tv.setTextColor(getColor(R.color.muted)); tv.textSize = 11f
                        tv.typeface = android.graphics.Typeface.MONOSPACE
                    }
                    "error" -> {
                        // 错误提示给普通用户看：一句话说清出了什么事，不是日志行。
                        // 之前是 11.5f 等宽居中小字，长句（"额度用完了…换一个模型"）挤成一条细线，
                        // 看上去像系统噪声，用户反而当没看见（2026-11-03 用户报"报错却不显示"）。
                        row.gravity = Gravity.START
                        tv.setBackgroundResource(R.drawable.bg_chat_error)
                        tv.setPaddingRelative(dp(12), dp(9), dp(12), dp(9))
                        edges(0, 8, 4, 2)
                        tv.setTextColor(getColor(R.color.red_ink)); tv.textSize = 13.5f
                        tv.typeface = null
                        tv.maxWidth = wide
                    }
                    "permission" -> {
                        // 权限卡片铺正文区：与 question 同款，行转竖排，tv 只当占位
                        row.gravity = Gravity.START
                        tv.background = null
                        tv.setPaddingRelative(0, dp(2), 0, dp(2))
                        edges(0, 8, 2, 2)
                        tv.setTextColor(getColor(R.color.muted)); tv.textSize = 12f
                        tv.typeface = null
                        tv.maxWidth = Int.MAX_VALUE
                    }
                    "question" -> {
                        // 问题卡片铺正文区：行转竖排，tv 只当占位（可见性在下方分支统一关）
                        row.gravity = Gravity.START
                        tv.background = null
                        tv.setPaddingRelative(0, dp(2), 0, dp(2))
                        edges(0, 8, 2, 2)
                        tv.setTextColor(getColor(R.color.muted)); tv.textSize = 12f
                        tv.typeface = null
                        tv.maxWidth = Int.MAX_VALUE
                    }
                    else -> {  // note：居中灰字提示；"已打断"那条终态标记例外（红字，2026-11-10 用户定）
                        row.gravity = Gravity.CENTER_HORIZONTAL
                        tv.background = null
                        tv.setPaddingRelative(0, dp(2), 0, dp(2))
                        edges(0, 0, 0, 0)
                        tv.setTextColor(getColor(if (m.text == ABORT_MARK) R.color.red_ink else R.color.muted_dim))
                        tv.textSize = 11f
                        tv.typeface = android.graphics.Typeface.MONOSPACE
                        tv.maxWidth = Int.MAX_VALUE
                    }
                }
                // 气泡层从不建空壳：进行中的"工作"指示统一由抽屉呼吸行承担，
                // 旧的 pending 脑花占位是已废架构的遗留，从未生效（2026-11-01 根因修复）
                tv.clearAnimation(); tv.alpha = 1f
                tv.setCompoundDrawablesRelativeWithIntrinsicBounds(0, 0, 0, 0)
                if (m.role == "assistant" && m.text.isNotEmpty() && !(streaming && streamMsg === m)) {
                    // AI 回复按 Markdown 渲染：标题/加粗/列表/代码块都能显出来。
                    // 正在续写的气泡除外：每 120ms 全量重解析 Markdown 是流式时卡顿大头，
                    // 流式中先纯文本，收尾后自动切回 Markdown 渲染。
                    // 渲染结果按消息缓存（成熟信息流做法）：滚动回看直接贴缓存；
                    // 没缓存时先贴纯文本秒显，后台解析完再替换——绝不在主线程绑定里重解析
                    val src = m.text
                    val key0 = mdMemoKey(src)
                    val hit = m.mdRendered ?: mdMemo[key0]
                    // Markwon 实例整页共用一份，两条路径都要它（表格要靠 TextView 宿主量宽）
                    val mw = chatMarkwon ?: io.noties.markwon.Markwon.builder(tv.context)
                        .usePlugin(object : io.noties.markwon.AbstractMarkwonPlugin() {
                            // 链接走主题蓝不画下划线：在深色正文里一眼认出可点（2026-11-06）
                            override fun configureTheme(builder: io.noties.markwon.core.MarkwonTheme.Builder) {
                                builder.linkColor(getColor(R.color.accent)).isLinkUnderlined(false)
                            }
                        })
                        // GFM 表格：core 不解析表格语法，缺这个插件整张表原样吐竖线（2026-11-09 用户报）
                        .usePlugin(io.noties.markwon.ext.tables.TablePlugin.create(tv.context))
                        .build()
                        .also { chatMarkwon = it }
                    // 成稿一律走 setParsedMarkdown：它把 spanned attach 到本 TextView 并触发插件
                    // afterRender，表格行在这一步才量宽成形；单纯 setText 表格展不开
                    fun postMd(md: CharSequence, expect: String?): Boolean {
                        if (expect != null && tv.tag !== expect) return false
                        val sp = md as? android.text.Spanned
                        if (sp != null) mw.setParsedMarkdown(tv, sp) else tv.text = md
                        tv.movementMethod = chatLinkMovement   // 可点链接（file://、http://）路由到预览
                        return true
                    }
                    if (hit != null) {
                        m.mdRendered = hit; m.mdSrc = src
                        tv.tag = null
                        postMd(hit, null)
                    } else {
                        // 2026-11-08 用户报"渲染完成的还在重复渲染"：渲染提交按 mdSrc 身份先占位——
                        // 同一条消息在渲染排队/在跑期间再滚入视口，直接贴纯文本、不再重复提交
                        // executor 重解析（旧版每次绑定都重新排队，长文反复解析是掉帧大头）
                        tv.text = src
                        tv.tag = src
                        if (m.mdSrc !== src) {
                            m.mdSrc = src
                            executor.execute {
                                val md = try { mw.toMarkdown(src) } catch (_: Exception) { null }
                                runOnUiThread {
                                    if (md == null) {
                                        // 解析失败档原文（同分段渲染的口径）：语义等价纯文本，
                                        // 不清占位重试——反复重试就是反复"纯文本→成稿"的突换闪烁
                                        mdMemoPut(key0, src)
                                        return@runOnUiThread
                                    }
                                    mdMemoPut(key0, md)
                                    m.mdRendered = md; m.mdSrc = src
                                    postMd(md, src)
                                }
                            }
                        }
                    }
                } else {
                    tv.tag = null
                    if (m.role == "user") {
                        // 图片附件不走正文气泡（2026-11-10 用户定"图片和消息气泡不要用同一个"）：
                        // [附件 名字] 行拆出来，图片名转「引用」条同款 chip 摆在气泡下面，
                        // 文件名维持文本标记；正文只剩真实文字（发给引擎的原文不受影响）
                        val (body, ics) = splitAttTags(m.text)
                        val imgIcs = ics.filter { it.substringAfterLast('.', "").lowercase() in IMAGE_EXTS }
                        val fileLines = ics.filter { it.substringAfterLast('.', "").lowercase() !in IMAGE_EXTS }
                            .map { "[附件 $it]" }
                        tv.text = (listOf(body) + fileLines).filter { it.isNotEmpty() }.joinToString("\n")
                        tv.visibility = if (tv.text.isEmpty()) View.GONE else View.VISIBLE
                        for (n in imgIcs) attBox.addView(makeSentAttChip(n),
                            LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT)
                                .apply { topMargin = dp(3) })
                        if (imgIcs.isNotEmpty()) attBox.visibility = View.VISIBLE
                    } else tv.text = m.text
                }
                // 大抽屉「工作过程」：干活时显四档计数呼吸行；跑完是「计数标题 + 可再折叠的分组」
                if (m.role == "process") {
                    tv.maxWidth = procWide
                    // 复用显式重置（2026-11-02 重影根因修复）：呼吸动画是无限循环（repeat=-1），
                    // 行视图被回收复用时旧头部即使已 removeAllViews 移除，动画对象仍可能被视图树
                    // 持有驱动重绘；绑定时无条件清掉 procBox 及其所有子视图上的残留动画。
                    procBox.clearAnimation()
                    for (ci in 0 until procBox.childCount) procBox.getChildAt(ci).clearAnimation()
                    if (streaming && procMsg === m) {
                        // 运行中（2026-10-29 用户定）：计数行脑花呼吸 + 过程信息流窗口，
                        // 思考/执行/接口到达即追加、全文展示持续滚（2026-11-07 用户定）；
                        // 跑完由收尾机制收起为计数标题。同一轮重绘只改计数与追加行，
                        // 不重建头部、不重启呼吸动画（卡顿+闪烁修复）
                        tv.visibility = View.GONE
                        procBox.visibility = View.VISIBLE
                        val groups = groupsOf(m)
                        val s = if (groups.isEmpty()) "思考中…" else bucketSummary(groups)
                        val cached = procBox.tag as? Triple<*, *, *>
                        // tag 被两个分支共用：renderProc 写 (m, 版本号Int, 原文String)，流式写
                        // (m, tail, cnt)。只查 first===m 会误命中 renderProc 的 tag——second/third
                        // 类型对不上时更新全部静默丢失，行冻结在旧形态（重影/不更新的根因之二）：
                        // 类型不符必须走重建。
                        val cachedTail = cached?.second as? android.widget.ScrollView
                        val cachedCnt = cached?.third as? TextView
                        if (cached != null && cached.first === m && cachedTail != null && cachedCnt != null) {
                            if (cachedCnt.text != s) cachedCnt.text = s
                            fillProcTail(cachedTail, groups)
                        } else {
                            procBox.removeAllViews()
                            // 底盘盒子（2026-11-10 用户定，同日"雾面/透明"撤回）：bg_inner 实底
                            // 不描边，运行中摊开的头行与信息流窗全落进同一个盒子；tag 契约不变：
                            // (m, 信息流窗 ScrollView, 计数 TextView)，重绘只改计数与增量追加行
                            val dock = LinearLayout(this@MainActivity).apply {
                                orientation = LinearLayout.VERTICAL
                                setBackgroundResource(R.drawable.bg_inner)
                                setPadding(dp(10), dp(6), dp(10), dp(6))
                            }
                            val head = LinearLayout(this@MainActivity)
                            head.orientation = LinearLayout.HORIZONTAL
                            head.gravity = Gravity.CENTER_VERTICAL
                            head.setPadding(dp(2), dp(4), dp(2), dp(4))
                            val brain = android.widget.ImageView(this@MainActivity)
                            val blp = LinearLayout.LayoutParams(dp(18), dp(18))
                            blp.marginEnd = dp(8)
                            brain.layoutParams = blp
                            brain.setImageResource(R.drawable.ic_brain)
                            val cnt = TextView(this@MainActivity)
                            cnt.text = s
                            cnt.textSize = 12f
                            cnt.setTextColor(getColor(R.color.accent))
                            head.addView(brain); head.addView(cnt)
                            // 2026-11-08 方案5：抽屉计数行静态显示，不再跑无限呼吸动画（同方案注释）
                            // 过程信息流窗：定高（约屏高36%，180~360dp，内容多也不顶气泡）、内部自滚
                            val tail = android.widget.ScrollView(this@MainActivity).apply {
                                isVerticalScrollBarEnabled = false
                                clipToPadding = false
                                layoutParams = LinearLayout.LayoutParams(
                                    LinearLayout.LayoutParams.MATCH_PARENT, flowWindowH())
                                addView(LinearLayout(this@MainActivity).apply {
                                    orientation = LinearLayout.VERTICAL
                                })
                            }
                            dock.addView(head); dock.addView(tail)
                            procBox.addView(dock)
                            fillProcTail(tail, groups)
                            procBox.tag = Triple(m, tail, cnt)
                        }
                    } else {
                        tv.visibility = View.GONE
                        procBox.visibility = View.VISIBLE
                        renderProc(procBox, m, holder)
                    }
                } else if (m.role == "question" || m.role == "permission") {
                    // 卡片（AI 提问 / 权限确认）：正文 tv 让位，整卡挂 question_box；
                    // 两个 render 各管选中/提交/终态（2026-11-07 权限确认上卡）
                    tv.visibility = View.GONE
                    procBox.visibility = View.GONE
                    procBox.removeAllViews(); procBox.tag = null
                    qBox.visibility = View.VISIBLE
                    if (m.role == "permission") renderPermission(qBox, m, holder)
                    else renderQuestion(qBox, m, holder)
                } else {
                    // 空正文的回复气泡不给它留一行白：折进过程后、下一步第一个字还没到的那零点几秒，
                    // 列表里会剩一条空气泡（2026-11-10「中间产物收进过程」带来的中间态）。
                    // user 同口径：纯图片发送正文为空，只露 chip 不露空气泡
                    tv.visibility = if ((m.role == "assistant" || m.role == "user") && tv.text.isBlank()) View.GONE else View.VISIBLE
                    procBox.visibility = View.GONE
                    procBox.removeAllViews()
                    procBox.tag = null
                    qBox.visibility = View.GONE
                    qBox.removeAllViews()
                    qBox.tag = null
                    tv.setOnClickListener(null)
                }
            }
        }
        list.adapter = adapter
        // 2026-11-08 用户报告"上下滑动文字轻微闪烁"：notifyItemChanged 默认带 change 交叉
        // 淡出淡入动画（DefaultItemAnimator.supportsChangeAnimations），流式每 120ms 一层旧
        // 画一层新，看得见的是叠影闪烁。关掉 change 动画，插入/移除动画照留。
        (list.itemAnimator as? androidx.recyclerview.widget.DefaultItemAnimator)?.apply {
            supportsChangeAnimations = false
            changeDuration = 0
        }
        // 消息列表一变就重算空态占位：不用在每个增删改点上手动摆插画
        adapter.registerAdapterDataObserver(object : RecyclerView.AdapterDataObserver() {
            override fun onChanged() { refreshChatEmpty() }
            override fun onItemRangeChanged(positionStart: Int, itemCount: Int) { refreshChatEmpty() }
            override fun onItemRangeInserted(positionStart: Int, itemCount: Int) { refreshChatEmpty() }
            override fun onItemRangeRemoved(positionStart: Int, itemCount: Int) { refreshChatEmpty() }
            override fun onItemRangeMoved(from: Int, to: Int, count: Int) { refreshChatEmpty() }
        })
        // 跟随开关（2026-11-08 用户定稿为"机制"）：锁存语义——只要列表到了最底部
        // （canScrollVertically(1) 再无向下残量）就打开；只有用户手动向上滑（dy<0）才关。
        // 贴底动作一律大幅度 scrollBy 自钳到该帧滚动范围的最底：不再量气泡底缘 gap——
        // 旧做法在量 gap 与落滚之间内容又长了一截，量到的差值永远落后一步，钳位总差一截
        // 到不了真底（canScroll 老是残留 true），后续每班被误判"用户不在最底"而停摆，
        // 表现为只有第一次跟得上（2026-11-08 用户报"只有第一次成功跟随"）
        var followOn = true
        fun scrollToBottom(force: Boolean = false) {
            if (messages.isEmpty()) return
            if (!force && !followOn) return
            list.scrollBy(0, Int.MAX_VALUE)   // 大幅度自钳：一次落底，无测量竞态
            // 收尾时列表尾部补「已结束」标记行，该行的新高度要等下一轮 layout 才进滚动范围，
            // 本帧钳位会差一行——post 一跳再钳一次，把标记行也落满（2026-11-08 用户报）
            list.post { if (messages.isNotEmpty()) list.scrollBy(0, Int.MAX_VALUE) }
        }

        // 滚到底部浮标：内容没贴底就亮着，点一下直接落到底（2026-10-30 用户要求）
        val toBottom = root.findViewById<ImageView>(R.id.chat_to_bottom)
        fun updateToBottom() {
            toBottom.visibility = if (messages.isNotEmpty() && list.canScrollVertically(1)) View.VISIBLE else View.GONE
        }
        list.addOnScrollListener(object : RecyclerView.OnScrollListener() {
            override fun onScrolled(rv: RecyclerView, dx: Int, dy: Int) {
                updateToBottom()
                // 2026-11-08 用户定稿（跟随=开关）：只要到达最底部（再无向下残量）就打开；
                // 只有用户手动向上滑（dy<0，我们自己贴底的 scrollBy 只向下）才关
                if (dy < 0) followOn = false
                if (streaming && list.canScrollVertically(1) == false) {
                    followOn = true
                    scrollToBottom()
                }
            }
        })
        // 流式续写会让最后一条长高但不产生滚动事件，靠布局变化兜底
        list.viewTreeObserver.addOnGlobalLayoutListener { updateToBottom() }
        pressScale(toBottom)
        toBottom.setOnClickListener { followOn = true; list.scrollBy(0, Int.MAX_VALUE) }

        // chip 点击要跳 selectSession，而 selectSession 反过来要重画 chips：局部函数不能前向引用，用 var 接住
        var selectSession: (String?) -> Unit = {}
        // 流式中切走会话：只断本地流不abort轮次（要用到 setStreamingUi，定义在后面，先用 var 接住）
        var detachStream: () -> Unit = {}
        // 静默回填要按在跑形态刷按钮态：setStreamingUi 定义在后面，同款 var 前向接住
        var applyStreamingUi: (Boolean) -> Unit = {}
        // 删除会话：loadSessions 定义在后面，用 var 前向接住
        var deleteSession: (String) -> Unit = {}
        var forkSession: (String) -> Unit = {}
        var compactSession: (String) -> Unit = {}
        val compactInFlight = HashSet<String>()
        val forkInFlight = HashSet<String>()

        // OpenCode 原生事件流的会话 busy/idle 快照（/bridge/events 实时驱动，单一真相源）：
        // chips 的"进行中"圆点只认这里，不再读会话清单里的二手 working/state 字段
        val liveWorking = HashMap<String, Boolean>()
        // 等用户回答的会话（2026-11-08 用户定：标记"等待"、黄色）：sid → 挂着的提问 requestID 集合。
        // question.asked 加、replied/rejected 减、轮次终态整条撤；快照带 pending 时整体覆盖
        //（在别处答完/超时作废都靠这一次校正），字段缺失＝未知、不动旧集合
        val waitingReqs = HashMap<String, HashSet<String>>()
        // 等人工放行的权限框（permission.asked 同样是一次性事件、快照不带）：单独一张表记，
        // 不能让快照的 pending 回写把它抹掉；replied 与轮次终态清
        val waitingPerms = HashMap<String, HashSet<String>>()
        fun waitingMark(sid: String): Boolean =
            (waitingReqs[sid]?.size ?: 0) > 0 || (waitingPerms[sid]?.size ?: 0) > 0

        fun paintSessionChips() {
            sessionsBox.removeAllViews()
            // 新对话小气泡高亮：当前没有活动会话时点亮（原「＋ 新会话」chip 的选中态搬过来）
            newBubble.isSelected = currentSessionId == null
            // 选中态是浅色实底，文字跟着换成深色，否则浅底浅字看不清
            newBubble.setTextColor(getColor(if (newBubble.isSelected) R.color.accent_ink else R.color.accent))
            // 水位读数与判据（2026-11-11 用户定）：守护只在模型窗口已知时回 contextPct，
            // 没登记窗口的会话没有百分比，画不了水位就保持原底
            fun ctxPctOf(sid: String): Int? {
                val o = sessionList.firstOrNull { it.optString("id") == sid } ?: return null
                return if (o.has("contextPct")) o.optInt("contextPct") else null
            }
            fun compactPct(sid: String): Int? {
                // 压缩已在跑（或已受理）的会话不再给入口，避免叠着发第二次；
                // 回包值直接当菜单文字用（"压缩42%"）
                if (sid in compactInFlight) return null
                val pct = ctxPctOf(sid) ?: return null
                return pct.takeIf { it >= compactThreshold }
            }

            fun chip(label: String, sid: String?, enabled: Boolean, forceColor: Int? = null): TextView {
                val chip = TextView(this)
                chip.text = label
                chip.textSize = 12f
                val active = enabled && sid == currentSessionId
                chip.isSelected = active
                // 选中态是浅色实底，文字一律用深色才看得清（浅底白字看不清）；
                // 未选中才按状态上色（进行中/已完成/被打断/出错）
                chip.setTextColor(when {
                    active -> getColor(R.color.accent_ink)
                    forceColor != null -> getColor(forceColor)
                    enabled -> getColor(R.color.muted)
                    else -> getColor(R.color.muted_dim)
                })
                chip.setBackgroundResource(R.drawable.chip_bg)
                chip.setPadding(dp(12), dp(6), dp(12), dp(6))
                val lp = LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT)
                lp.marginEnd = dp(8)
                chip.layoutParams = lp
                chip.isClickable = enabled
                chip.maxLines = 1
                chip.ellipsize = android.text.TextUtils.TruncateAt.END
                if (enabled) pressScale(chip)
                chip.setOnClickListener { if (enabled) selectSession(sid) }
                if (enabled && sid != null) {
                    // 长按弹删除小气泡：点一下就删，不做二次确认
                    chip.setOnLongClickListener {
                        showSessionDeleteBubble(chip, compactPct(sid), { forkSession(sid) },
                            { compactSession(sid) }) { deleteSession(sid) }
                        true
                    }
                }
                sessionsBox.addView(chip)
                return chip
            }
            // 加载态与会话清单互斥：读取中整行收起，读态由页面统一的加载组件承担，不混进 chip 行
            if (!sessionsLoaded) { sessionsScroll.visibility = View.GONE; return }
            sessionsScroll.visibility = View.VISIBLE
            val err = sessionsError
            if (err != null) { chip("会话读取失败：$err，自动重试中", null, false); return }
            if (sessionList.isEmpty()) { chip("暂无会话", null, false); return }
            sessionList.forEach { o ->
                val sid = o.optString("id")
                if (sid.isNotBlank()) {
                    // 气泡上的标题最多 8 个字，超出的用省略号收尾（2026-10-30 用户要求）
                    val raw = o.optString("name").ifBlank { sid }
                    val short = if (raw.length > 8) raw.take(8) + "…" else raw
                    // SUB 标志（2026-11-11 用户定）：subagent 子会话（守护回包 sub=true、排序整体垫底）
                    // 名字前挂"SUB·"；普通会话不带该字段，不挂标
                    val shortTagged = if (o.optBoolean("sub")) "SUB·" + short else short
                    // 压缩中标记（2026-11-11 用户定）：started→ended 事件驱动 compactInFlight，
                    // 压缩执行期在名字前挂"压缩中…"，主动压缩与引擎自动压缩都算
                    val label = if (sid in compactInFlight) "压缩中…" + shortTagged else shortTagged
                    // "进行中"只认事件流的 liveWorking 快照（busy 忙 = 有轮次在跑）：
                    // 圆点标记 + 边框同节奏呼吸，文字静止；状态翻转会话由事件流即时驱动重绘
                    // 等回答优先于在跑（2026-11-08 用户定）：轮次挂在提问/权限框上时，
                    // 黄色"等待"才是用户要看的信息，蓝点"在跑"不是
                    val waiting = waitingMark(sid)
                    if (waiting || liveWorking[sid] == true) {
                        val ac = getColor(if (waiting) R.color.amber else R.color.accent)
                        val active = sid == currentSessionId
                        val stroke = android.graphics.drawable.GradientDrawable().apply {
                            shape = android.graphics.drawable.GradientDrawable.RECTANGLE
                            cornerRadius = dp(14).toFloat()
                            setColor(if (active) (ac and 0x00FFFFFF) or 0x2E000000.toInt() else 0)
                            setStroke(dp(1), ac)
                        }
                        val wrap = LinearLayout(this)
                        wrap.orientation = LinearLayout.HORIZONTAL
                        wrap.gravity = Gravity.CENTER_VERTICAL
                        // 水位罐（2026-11-11 用户定）：进行中的会话同样带水位，滚动冻结期间为静帧；
                        // 水面按 55% 压缩点拉满显示（waterLevelPct），配色跟着水位走
                        wrap.background = ctxPctOf(sid)?.let { pct ->
                            val lv = waterLevelPct(pct)
                            WaveFillDrawable(dp(14).toFloat(), lv / 100f, gaugeColor(lv),
                                selected = active, accent = getColor(R.color.accent),
                                border = getColor(R.color.border),
                                borderWidth = dp(1).toFloat())
                        } ?: stroke
                        wrap.setPadding(dp(12), dp(6), dp(12), dp(6))
                        val wlp = LinearLayout.LayoutParams(
                            LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT)
                        wlp.marginEnd = dp(8)
                        wrap.layoutParams = wlp
                        val dot = View(this)
                        val dlp = LinearLayout.LayoutParams(dp(7), dp(7))
                        dlp.marginEnd = dp(6)
                        dot.layoutParams = dlp
                        dot.setBackgroundResource(if (waiting) R.drawable.dot_waiting else R.drawable.dot_running)
                        val tv = TextView(this)
                        tv.text = label
                        tv.textSize = 12f
                        tv.setTextColor(ac)
                        tv.maxLines = 1
                        tv.ellipsize = android.text.TextUtils.TruncateAt.END
                        wrap.addView(dot); wrap.addView(tv)
                        wrap.isClickable = true
                        pressScale(wrap)
                        wrap.setOnClickListener { selectSession(sid) }
                        wrap.setOnLongClickListener { showSessionDeleteBubble(wrap, compactPct(sid), { forkSession(sid) }, { compactSession(sid) }) { deleteSession(sid) }; true }
                        sessionsBox.addView(wrap)
                        // 2026-11-08 方案5（用户定）：进行中一律不跑无限循环动画——
                        // 呼吸点/描边色变每帧 invalidate，进行中滚动时与滚动帧抢预算正是
                        // "无新内容也掉帧"的头号嫌疑；圆点常亮、描边恒色，视觉语义不变
                        return@forEach
                    }
                    // 不在跑：纯名字气泡（上一轮跑完/被打断的结果，点开看历史，不在 chip 上标 ✓✕）
                    // 水位罐（2026-11-11 用户定）：气泡当罐子，水位=上下文用量，水色随用量无级渐变；
                    // 模型库没登记窗口的会话没有百分比，保持原底
                    val c = chip(label, sid, true)
                    val ctxPct = ctxPctOf(sid)
                    if (ctxPct != null) {
                        // 水面按 55% 压缩点拉满显示（与进行分支同款）
                        val lv = waterLevelPct(ctxPct)
                        c.background = WaveFillDrawable(dp(14).toFloat(), lv / 100f,
                            gaugeColor(lv), selected = sid == currentSessionId,
                            accent = getColor(R.color.accent), border = getColor(R.color.border),
                            borderWidth = dp(1).toFloat())
                        // 选中态不再铺 accent 实底，深色 accent_ink 字在黑洞底上会看不见，
                        // 改成 accent 亮字跟描边同色（2026-11-11 用户定）
                        if (sid == currentSessionId) c.setTextColor(getColor(R.color.accent))
                    }
                    c.clearAnimation()  // View 复用坑：非运行项必须清掉可能带过来的旧动画
                }
            }
        }

        // 等待标记的增删（定义在 paintSessionChips 之后：局部函数不能前向引用，实测踩过）
        fun markWaiting(sid: String, bucket: HashMap<String, HashSet<String>>, rid: String) {
            if (sid.isBlank() || rid.isBlank()) return
            bucket.getOrPut(sid) { HashSet() }.add(rid)
            paintSessionChips()
        }
        fun unmarkWaiting(sid: String, rid: String) {
            if (sid.isBlank()) return
            var changed = false
            listOf(waitingReqs, waitingPerms).forEach { b ->
                val set = b[sid] ?: return@forEach
                if (set.remove(rid)) changed = true
                if (set.isEmpty()) b.remove(sid)
            }
            if (changed) paintSessionChips()
        }
        // 轮次终态（idle/error/deleted）：挂在半空的提问与权限框一起作废，标记必须跟着撤
        fun dropWaiting(sid: String) {
            if (sid.isBlank()) return
            val had = waitingReqs.remove(sid) != null || waitingPerms.remove(sid) != null
            if (had) paintSessionChips()
        }

        // 待答提问补卡（2026-11-08 用户报"点进等回答的会话，弹窗过了很久才出"）：
        // 提问是一次性事件、不在消息历史里，旧口径只能等下一份快照 ticker（最长 15 秒）才补卡。
        // 守护已把待答清单挂进会话历史回包（pendingQuestions），打开会话与静默回读都走这里，
        // 卡片与历史同一拍落地；同 requestID 已有未答卡就不重复叠。
        fun applyPendingQuestions(sid: String, pend: JSONArray?) {
            if (sid.isBlank() || pend == null) return
            val rids = HashSet<String>()
            for (i in 0 until pend.length()) {
                val o = pend.optJSONObject(i) ?: continue
                val prid = o.optString("requestID")
                val pqs = o.optJSONArray("questions") ?: continue
                if (prid.isBlank() || pqs.length() == 0) continue
                rids.add(prid)
                if (!messages.any { it.role == "question" && it.qState == 0 &&
                        it.qPayload?.optString("requestID") == prid }) {
                    messages.add(ChatMsg("question", "", qPayload =
                        JSONObject().put("requestID", prid).put("questions", pqs)))
                    adapter.notifyItemInserted(messages.size - 1)
                }
            }
            // 历史回包就是这个会话的权威清单：整表替换（空数组＝确认没有，黄标一并撤）
            if (rids.isEmpty()) waitingReqs.remove(sid) else waitingReqs[sid] = rids
            paintSessionChips()
        }

        // 清空上下文回到"新会话"状态：本地删除和外部删除（定时提炼删掉自己那条会话）走同一套
        fun resetToNewSession() {
            saveDraft()   // 记下当前会话的暂存（按会话 id 归档，删了的会话那份不会再被翻出来）
            currentSessionId = null
            messages.clear(); adapter.notifyDataSetChanged()
            streamMsg = null; procMsg = null; procLastThought = false; streamStepKey = ""
            histRounds = 3
            followOn = true
            restoreDraft()   // 回"新对话"态：换成"新对话"自己的暂存（2026-11-11 用户定）
            setChatLoading(false)
        }

        fun loadSessions(onDone: (() -> Unit)? = null, after: (() -> Unit)? = null) {
            executor.execute {
                val r = try { ControlLink.get(this, "/api/v1/bridge/sessions", 12000) } catch (e: Exception) { null }
                runOnUiThread {
                    onDone?.invoke()
                    if (gen != chatGen) return@runOnUiThread
                    val wasFirstLoad = !sessionsLoaded
                    if (r == null) {
                        // 刷新失败：手里已有清单就保住旧列表（数据是真的，只是可能过时），
                        // 不把整行抹成失败提示；从没加载出来过才如实报"未连接守护"
                        if (sessionList.isEmpty()) sessionsError = "未连接守护"
                        sessionsLoaded = true
                    }
                    else {
                        val arr = r.optJSONObject("data")?.optJSONArray("sessions") ?: JSONArray()
                        sessionList = (0 until arr.length()).mapNotNull { arr.optJSONObject(it) }
                        compactThreshold = r.optJSONObject("data")?.optInt("compactThreshold", 10) ?: 10
                        sessionsError = null; sessionsLoaded = true
                        // 当前会话被外部删掉了（定时提炼任务会删掉自己那条会话）：清单里已经没有它 →
                        // 清空回到"新会话"状态，别把已删掉的记录继续挂在界面上。
                        // 连续两次都找不到才动手：刚建好的会话可能还没落进清单，误判一次就白丢上下文。
                        val cur = currentSessionId
                        if (cur != null && sessionList.none { it.optString("id") == cur }) {
                            if (missingSid != cur) { missingSid = cur; missingCount = 0 }
                            missingCount++
                            if (missingCount >= 2) {
                                if (streaming) sessionGonePending = true   // 流式中：等这轮收完再清
                                else { resetToNewSession(); missingSid = null; missingCount = 0 }
                            }
                        } else { missingSid = null; missingCount = 0 }
                    }
                    paintSessionChips()
                    // 首读落地就把统一的加载组件交还给页面：之后的读态是"会话记录"的，不是会话清单的。
                    if (wasFirstLoad) setChatLoading(false)
                    // 首次成功拿到清单后默认打开最近会话。若启动时请求失败，保留决定权直到后续重试成功；
                    // 但用户已主动选了新会话/其他会话时不覆盖。
                    if (r != null && (pendingOpenSession != null || !initialSessionDecisionMade)) {
                        initialSessionDecisionMade = true
                        // AI 提问通知点进来指定了会话：优先落它（视为主动选择），否则默认打开最近会话
                        val forced = pendingOpenSession
                        pendingOpenSession = null
                        val wanted = forced
                            ?: sessionList.firstOrNull()?.optString("id")?.takeIf { it.isNotBlank() }
                        if ((forced != null || !userSelectedSession) && wanted != null) selectSession(wanted)
                    }
                    after?.invoke()   // 清单已更新后的钩子（如回前台时判断那一轮还在不在跑）
                }
            }
        }

        // 删除去重：同一 sid 只允许一发在途；删掉的 id 本地先摘除，杜绝旧气泡/连点补第二发
        val deleteInFlight = HashSet<String>()
        deleteSession = deleteSession@{ sid ->
            if (sid in deleteInFlight) return@deleteSession
            deleteInFlight.add(sid)
            executor.execute {
                val err = try {
                    ControlLink.post(this, "/api/v1/bridge/session/delete",
                        JSONObject().put("id", sid), 15000)
                    null
                } catch (e: Exception) { e.message ?: "删除失败" }
                runOnUiThread {
                    deleteInFlight.remove(sid)
                    if (gen != chatGen) return@runOnUiThread
                    val e = err
                    if (e != null) {
                        iconlessToast("删除失败：$e")
                        return@runOnUiThread
                    }
                    sessionList = sessionList.filterNot { it.optString("id") == sid }
                    paintSessionChips()
                    if (currentSessionId == sid) {
                        // 删掉的正是当前会话：清空上下文，回到"新会话"状态
                        resetToNewSession()
                        missingSid = null; missingCount = 0
                    }
                    loadSessions()
                    // 不再弹"已删除"提示（2026-11-10 用户定）：气泡从清单里消失就是 feedback 本身
                }
            }
        }

        // 会话分支（2026-11-10 用户定）：serve 原生分身——新会话带与被分叉会话同一段上下文，
        // 之后两边各自对话互不影响；守护侧只透传。成功后刷新会话清单并切到分身，原会话原地不动。
        forkSession = forkSession@{ sid ->
            if (sid in forkInFlight) return@forkSession
            forkInFlight.add(sid)
            executor.execute {
                val resp = try {
                    ControlLink.post(this, "/api/v1/bridge/session/fork",
                        JSONObject().put("id", sid), 20000)
                } catch (e: Exception) { null }
                runOnUiThread {
                    forkInFlight.remove(sid)
                    if (gen != chatGen) return@runOnUiThread
                    if (resp == null) {
                        iconlessToast("创建分支失败：守护没回应")
                        return@runOnUiThread
                    }
                    val newSid = resp.optString("sessionID").orEmpty().ifBlank {
                        resp.optJSONObject("data")?.optString("sessionID").orEmpty() }
                    if (newSid.isBlank()) {
                        iconlessToast("创建分支失败：${resp.optString("error", "?")}")
                        loadSessions()
                        return@runOnUiThread
                    }
                    loadSessions()
                    selectSession(newSid)
                    iconlessToast("已创建分支会话，上下文一致")
                }
            }
        }

        // 主动压缩上下文（2026-11-11 用户定）：长按会话、用量到阈值才出的入口；
        // 回包只代表受理（serve 在下一个安全点执行）。进度与完成以 serve 的
        // session.compaction.started / .ended / .failed 事件为准（v2.2.6 实测事件名，
        // 旧 "session.compaction" 是 v1 名，升级后收不到）。
        compactSession = compactSession@{ sid ->
            if (sid in compactInFlight) return@compactSession
            compactInFlight.add(sid)
            executor.execute {
                val resp = try {
                    ControlLink.post(this, "/api/v1/bridge/compact",
                        JSONObject().put("id", sid), 20000)
                } catch (e: Exception) { null }
                runOnUiThread {
                    compactInFlight.remove(sid)
                    if (gen != chatGen) return@runOnUiThread
                    if (resp == null) iconlessToast("压缩请求失败：守护没回应")
                    else if (resp.optBoolean("ok", true)) iconlessToast("已请求压缩，完成后消息流里会提示")
                    else iconlessToast("压缩请求失败：${resp.optString("error", "?")}")
                }
            }
        }

        // "工作中"会话的静默轮询令牌：selectSession 每次进入都作废旧轮询
        var workingPollToken = 0

        // 会话历史 JSON → 消息列表：一轮（user 提问到下一条 user 提问）里的中间产物——思考、工具动态、
        // 以及更早几步写完的 assistant 正文——合并成一个大抽屉，只有本轮最后那条 assistant 正文
        // 当结论上气泡（2026-11-10 用户定「除最后的结论，其它中间产物都收进过程」），
        // 和流式展示同一套格式。
        // dropAfterLastUser=true 时最后一条用户消息之后的 assistant 正文丢掉——那一段属于
        // "正在跑的这一轮"，由轮次事件流重放，否则历史与实时流会叠出两份；但同段的 thought/tool
        // 与已写完的中间步正文收进 procTail 返回（2026-11-06 修"点进进行中的会话只剩思考中"：事件流只续写切入
        // 之后的增量，切入前的思考与工具动态必须靠历史种子带进抽屉）。
        // 返回 Pair(消息列表, 进行轮过程尾料)
        fun buildHistory(arr: JSONArray, dropAfterLastUser: Boolean = false):
                Pair<ArrayList<ChatMsg>, String> {
            val out = ArrayList<ChatMsg>()
            val procTail = StringBuilder()
            var proc: ChatMsg? = null
            fun flushProc() { proc?.let { out.add(it) }; proc = null }
            fun appendProc(line: String) {
                val p = proc ?: ChatMsg("process", "", collapsed = true).also { proc = it }
                // 与流式同一道闸（2026-10-30 卡死修复）：抽屉总长超 3 万字不再并条目
                if (p.text.length >= 30000) return
                p.text = if (p.text.isEmpty()) line else p.text + "\n" + line
            }
            fun appendProcTail(line: String) {
                if (procTail.isNotEmpty()) procTail.append('\n')
                procTail.append(line)
            }
            // 每轮里"哪一条是结论"＝该轮最后一条 assistant 正文，其余 assistant 正文都是中间产物
            val finalIdx = HashSet<Int>()
            run {
                var lastAssistant = -1
                for (i in 0 until arr.length()) {
                    val o = arr.optJSONObject(i) ?: continue
                    when (o.optString("role")) {
                        "user" -> { if (lastAssistant >= 0) finalIdx.add(lastAssistant); lastAssistant = -1 }
                        "assistant" -> lastAssistant = i
                    }
                }
                if (lastAssistant >= 0) finalIdx.add(lastAssistant)
            }
            var lastUser = -1
            if (dropAfterLastUser) {
                for (i in 0 until arr.length()) {
                    val o = arr.optJSONObject(i) ?: continue
                    if (o.optString("role") == "user") lastUser = i
                }
            }
            for (i in 0 until arr.length()) {
                val inRunRound = dropAfterLastUser && i > lastUser
                val o = arr.optJSONObject(i) ?: continue
                val role = o.optString("role")
                val text = o.optString("text")
                if (text.isBlank()) continue
                when (role) {
                    "user" -> { flushProc(); out.add(ChatMsg("user", text)) }
                    "tool" -> {
                        if (inRunRound) appendProcTail(text) else appendProc(text)
                    }
                    "thought" -> {
                        // 与流式同一道闸（2026-10-30 卡死修复）：抽屉总长超 3 万字不再并思考
                        if (inRunRound) appendProcTail("💭 $text") else appendProc("💭 $text")
                    }
                    // 失败轮次：守护端把 stopReason='error' 的那一轮按 role:'error' 回填，
                    // 里面已经是给普通用户看的大白话。这里单独成条（不当正文），保证出错时聊天页真有提示
                    "error" -> { flushProc(); if (!inRunRound) out.add(ChatMsg("error", text.trim())) }
                    // 被打断的轮次：守护按 role:'note' 回"—— 已打断 ——"（2026-11-11 用户定：
                    // 中断不甩说明气泡，与"已结束"同款标记行，note 渲染例外已是红字）
                    "note" -> { flushProc(); if (!inRunRound) out.add(ChatMsg("note", text.trim())) }
                    else -> {
                        if (i in finalIdx) {
                            flushProc()
                            if (!inRunRound) out.add(ChatMsg("assistant", text.trim()))
                        } else {
                            // 本轮更早几步的正文：中间产物，折一行摘要进过程抽屉
                            val line = "✍ ${procDigest(text)}"
                            if (inRunRound) appendProcTail(line) else appendProc(line)
                        }
                    }
                }
            }
            flushProc()
            // 空会话不塞"该会话暂无消息"这种占位文字了：改由页面中央的空态插画承担
            // 已收尾的会话在结尾补"已结束"标志（2026-11-06 用户定）：必须在这里挂——
            // 它要随历史重建存活，finishStream 追加的那条会被收尾后的静默回填整表重建抹掉
            if (!dropAfterLastUser && out.isNotEmpty() && out.last().role != "note")
                out.add(ChatMsg("note", "—— 已结束 ——"))
            return Pair(out, procTail.toString())
        }

        // 历史只取最近 3 轮（2026-10-30 用户定："不需要把所有聊天记录全拉出来"）：
        // 守护按 rounds=3 只回最近三轮，更早的条数用 totalMessages 说明，不为这个再拉一次全量
        fun historyWithNote(arr: JSONArray, total: Int, dropAfterLastUser: Boolean = false):
                Pair<ArrayList<ChatMsg>, String> {
            val (hist, tail) = buildHistory(arr, dropAfterLastUser)
            val older = (total - arr.length()).coerceAtLeast(0)
            // 2026-11-08 用户定落地：纯提示行换成可点的「加载更早」，点一下向守护翻一页更早轮次
            if (older > 0) hist.add(0, ChatMsg("loadmore", "加载更早（还有 $older 条）"))
            return Pair(hist, tail)
        }

        // 加载更早（2026-11-08 用户定落地）：守护 rounds=N&roundPage=K 回往前第 K 页 N 轮切片
        // （olderMessages=切片前还剩多少条、hasMore=更早还有没有完整轮），端上把切片整块
        // 前插进列表——用 notifyItemRangeInserted，当前阅读位置不跳变。流式中不打扰。
        fun loadEarlier() {
            val sid = currentSessionId ?: return
            // 入口只有「加载更早」行点击（该行只在已装载过历史时存在），无需再验历史快照
            if (streaming || histLoading) return
            val tok = ++histToken
            histLoading = true
            executor.execute {
                val r = try {
                    ControlLink.get(this, "/api/v1/bridge/session?id=${URLEncoder.encode(sid, "UTF-8")}&rounds=3&roundPage=${histRounds / 3}&limit=500", 12000)
                } catch (e: Exception) { null }
                runOnUiThread {
                    histLoading = false
                    if (tok != histToken || gen != chatGen) return@runOnUiThread
                    if (currentSessionId != sid || streaming) return@runOnUiThread
                    val data = r?.optJSONObject("data") ?: run {
                        iconlessToast("更早记录加载失败",Toast.LENGTH_SHORT)
                        return@runOnUiThread
                    }
                    val arr = data.optJSONArray("messages") ?: return@runOnUiThread
                    if (arr.length() == 0) return@runOnUiThread
                    val (page, _) = buildHistory(arr, dropAfterLastUser = false)
                    // 更早的轮次都是完整收尾的，「已结束」标志只在最新一页该有，前插时剥掉
                    while (page.isNotEmpty() && page.last().role == "note" && page.last().text == "—— 已结束 ——")
                        page.removeAt(page.size - 1)
                    if (data.optBoolean("hasMore", false)) {
                        val older = data.optInt("olderMessages", 0)
                        if (older > 0) page.add(0, ChatMsg("loadmore", "加载更早（还有 $older 条）"))
                    }
                    val hadNote = messages.isNotEmpty() && messages[0].role == "loadmore"
                    if (hadNote) messages.removeAt(0)
                    messages.addAll(0, page)
                    // 先插新页再摘旧提示行：位置通知按序处理，锚点保持
                    adapter.notifyItemRangeInserted(0, page.size)
                    if (hadNote) adapter.notifyItemRemoved(page.size)
                    histRounds += 3
                }
            }
        }
        loadMoreClick = { loadEarlier() }

        // 历史快照指纹：静默回填只在内容真的变了时才重建列表（内容没变不重绘防闪）
        var lastHistoryJson = ""

        // 静默回填一次会话历史（不显加载骨架）：事件流说"该会话收尾了"时把最终结果
        // 装进列表——这是 OpenCode 原生机制里"补齐错过的输出"的唯一路径，没有轮询循环。
        fun refreshHistoryQuietly(sid: String) {
            if (sid.isBlank() || sid != currentSessionId || streaming) return
            val tok = ++workingPollToken
            executor.execute {
                val r = try {
                    ControlLink.get(this, "/api/v1/bridge/session?id=${URLEncoder.encode(sid, "UTF-8")}&rounds=$histRounds", 12000)
                } catch (e: Exception) { null }
                runOnUiThread {
                    if (tok != workingPollToken || gen != chatGen) return@runOnUiThread
                    if (currentSessionId != sid || streaming) return@runOnUiThread
                    val data = r?.optJSONObject("data")
                    val arr = data?.optJSONArray("messages") ?: return@runOnUiThread
                    // 待答提问不进消息历史：不能排在"内容没变就不重绘"的闸门后面，
                    // 否则回填时提问永远补不上（2026-11-08 用户报"弹窗过了很久才出"）
                    applyPendingQuestions(sid, data?.optJSONArray("pendingQuestions"))
                    val js = arr.toString()
                    if (js == lastHistoryJson) return@runOnUiThread   // 内容没变：不动列表，零闪烁
                    lastHistoryJson = js
                    messages.clear()
                    // 该会话可能又开始跑新一轮（回填不守在进行中，靠 liveWorking 现况判定）：
                    // 进行中就按在跑形态重建，未完成的轮不挂"已结束"（2026-11-06 状态错修复）
                    val run = liveWorking[sid] == true
                    val (hist, tail) = historyWithNote(arr, data?.optInt("totalMessages", 0) ?: 0, dropAfterLastUser = run)
                    if (run) {
                        val pm = ChatMsg("process", tail, collapsed = false)
                        procMsg = pm
                        // 整表重建后旧的 streamMsg 已经不在列表里了：不摘引用，后续增量会写进一条
                        // 脱管的对象（字看不见、也不报错）；正文一律由事件流重新落一条气泡
                        streamMsg = null; streamStepKey = ""
                        messages.addAll(hist); messages.add(pm)
                        streaming = true; applyStreamingUi(true)
                    } else {
                        messages.addAll(hist)
                    }
                    adapter.notifyDataSetChanged()
                    applyPendingQuestions(sid, data?.optJSONArray("pendingQuestions"))
                    scrollToBottom()
                }
            }
        }

        fun setStreamingUi(on: Boolean) {
            // 图标圆钮（2026-11-06 用户定）：发送=蓝圆+墨色上箭头，停止=红圈深底+红方块；
            // 不再用文字"发送"和裸字符 ■ 充门面。ImageButton 图标真居中，
            // Button 的空文本行会把图标顶出上边界（2026-11-06 裁切反馈）
            if (on) {
                sendBtn.setBackgroundResource(R.drawable.btn_chat_stop)
                // 停止=脉冲图标（2026-11-07 用户定）：Lucide circle-stop 形态打底 +
                // 回声圈向外扩散淡出循环，流式期间一直呼吸；收尾时整个图标换成发送箭头，动画自然停
                sendBtn.setImageResource(R.drawable.ic_stop_pulse)
                sendBtn.imageTintList = null
                // 2026-11-08 方案5（用户定）：停止按钮动画改静态——运行中会话独有的无限
                // AnimatedVectorDrawable 是"无新内容也掉帧"的独占嫌疑之一，先杀掉这条逐帧动画
                // (sendBtn.drawable as? android.graphics.drawable.AnimatedVectorDrawable)?.start()
                // 停止图标与按钮等大：零内边距，图标圆圈正好压在按钮圆边上（2026-11-06 用户定）
                sendBtn.setPadding(0, 0, 0, 0)
                sendBtn.isEnabled = true
                sendBtn.contentDescription = "停止"
            } else {
                sendBtn.setBackgroundResource(R.drawable.btn_chat_send)
                sendBtn.setImageResource(R.drawable.ic_send_arrow)
                sendBtn.imageTintList = ColorStateList.valueOf(getColor(R.color.accent_ink))
                sendBtn.setPadding(dp(9), dp(9), dp(9), dp(9))
                sendBtn.isEnabled = true
                sendBtn.contentDescription = "发送"
            }
        }
        applyStreamingUi = { setStreamingUi(it) }

        selectSession = selectSession@{ sid ->
            userSelectedSession = true
            // 允许流式中切换（2026-10-29 用户定）：切走只清本地渲染态，电脑侧照跑；
            // 点回正在跑的会话本身则原样保留，不重载
            if (streaming) {
                if (sid != null && sid == currentSessionId) return@selectSession
                detachStream()
            }
            val token = ++workingPollToken  // 作废上一个静默回填
            saveDraft()   // 切走前把输入框暂存记到旧会话名下
            currentSessionId = sid
            lastHistoryJson = ""
            histRounds = 3   // 每次打开会话重新只装最近 3 轮，「加载更早」翻页从下一页起步
            followOn = true  // 打开会话直接落最新一条并把跟随打开（同次改版的锁存开关）
            restoreDraft()   // 切入即还该会话自己的暂存（2026-11-11 用户定：草稿跟会话走）
            // 先切到"加载中"再清消息：不然空态插画会闪一下再被加载骨架盖掉
            if (sid != null) setChatLoading(true, "正在读取会话记录…")
            messages.clear(); adapter.notifyDataSetChanged()
            streamMsg = null; procMsg = null; procLastThought = false; streamStepKey = ""
            paintSessionChips()
            if (sid == null) { setChatLoading(false); return@selectSession }
            // 该会话在跑（事件流的 liveWorking 快照）：历史只画到最近一条用户消息为止，
            // 在跑的这一轮由事件流续写，不重复叠一份；追加 partTypes 重放需要在最近的 user 行
            val runNow = liveWorking[sid] == true
            executor.execute {
                // keepRunning 只在"确信在跑"时带（2026-11-08 用户定，根源口径）：这参数意味着
                // "允许守护删掉进行轮的未完成正文当抽屉种子"。写死成常带的结果是刚跑完的
                // 总结在另一端回放时被当未完成正文吞掉——端上不再把每条请求都当"这轮没跑完"
                // 的自白，服务端另按引擎完成标记兜底防快照过期的竞态。
                val keepPart = if (runNow) "&keepRunning=1" else ""
                val result = try {
                    Pair<JSONObject?, String?>(ControlLink.get(this, "/api/v1/bridge/session?id=${URLEncoder.encode(sid, "UTF-8")}&rounds=3$keepPart", 12000), null)
                } catch (e: Exception) { Pair(null, e.message ?: "读取失败") }
                runOnUiThread {
                    if (gen != chatGen || currentSessionId != sid) return@runOnUiThread
                    setChatLoading(false)
                    val err = result.second
                    if (err != null) {
                        // 会话已经被别处删掉（定时提炼会删掉自己那条会话）：这不是故障，
                        // 直接回到"新会话"状态，不要在聊天里摆一个红色报错（2026-10-30 用户定）
                        if (err.contains("会话不存在")) {
                            resetToNewSession()
                            paintSessionChips()
                            loadSessions()
                            iconlessToast("该会话已被删除，已切到新对话",Toast.LENGTH_SHORT)
                            return@runOnUiThread
                        }
                        messages.add(ChatMsg("error", "会话记录读取失败：$err")); adapter.notifyItemInserted(0); return@runOnUiThread
                    }
                    val data = result.first?.optJSONObject("data")
                    val arr = data?.optJSONArray("messages") ?: JSONArray()
                    val (hist, procTail) = historyWithNote(arr, data?.optInt("totalMessages", 0) ?: 0, dropAfterLastUser = runNow)
                    if (runNow) {
                        // 正在跑的会话：预挂「工作过程」抽屉让事件流续写（与 send 同款形态），
                        // 切入前的思考与工具动态用历史种子垫底——事件流只推切入之后的增量，
                        // 空抽屉会让进行中的会话看起来只剩"思考中…"（2026-11-06 用户报）
                        val pm = ChatMsg("process", procTail, collapsed = false)
                        procMsg = pm
                        procLastThought = procTail.substringAfterLast('\n').startsWith("💭")
                        messages.addAll(hist); messages.add(pm)
                        adapter.notifyDataSetChanged()
                        streaming = true; setStreamingUi(true)
                        // 进行中的轮挂在该会话上的待答提问同样要补卡（抽屉之后、滚动之前）
                        applyPendingQuestions(sid, data?.optJSONArray("pendingQuestions"))
                    } else {
                        messages.addAll(hist)
                        adapter.notifyDataSetChanged()
                        applyPendingQuestions(sid, data?.optJSONArray("pendingQuestions"))
                    }
                    scrollToBottom(force = true)
                }
            }
        }

        // 流式中切走会话的收尾：只清本地渲染态，电脑侧轮次照跑（事件流连接不动），
        // 结果照常落进会话历史，收尾事件到时该会话自动重开会话历史回填
        detachStream = {
            streamToken++
            streaming = false
            setStreamingUi(false)
            // 复用显式重置（2026-11-02 重影/呼吸不停根因之一）：清引用前先把抽屉/气泡行
            // 重绑一遍。否则行永远停在带无限呼吸动画的流式形态——detachStream 之后
            // 紧跟 selectSession 会被 clear+notifyDataSetChanged 掩盖，但单独调用时没人补刀。
            val pi = procMsg?.let { messages.indexOf(it) } ?: -1
            val si = streamMsg?.let { messages.indexOf(it) } ?: -1
            streamMsg = null; procMsg = null; procLastThought = false; streamStepKey = ""
            curWasNew = false
            if (pi >= 0) adapter.notifyItemChanged(pi)
            if (si >= 0) adapter.notifyItemChanged(si)
        }

        fun finishStream(reloadSessions: Boolean, reason: String = "") {
            // 收尾的唯一出口：谁把它收的、因为什么收的，日志里必须能对上（2026-11-07 排查"没跑完就显示已结束"）
            android.util.Log.d("CHATEV", "finishStream reason=$reason sid=$currentSessionId")
            streaming = false
            setStreamingUi(false)
            // 气泡收尾（唯一出口，无条件执行）：模型常带的首尾空行必须在这里剪掉——
            // 旧版把这段挂在 pending 门上，而 pending 从未被置真，trim 从没跑过，
            // 回复末尾的空行就永远留在气泡里（2026-11-01 根因修复）
            val m = streamMsg
            var hasReply = false
            if (m != null) {
                m.text = m.text.trim()
                val idx = messages.indexOf(m)
                if (m.text.isEmpty()) {
                    if (idx >= 0) { messages.removeAt(idx); adapter.notifyItemRemoved(idx) }
                } else {
                    hasReply = true
                    if (idx >= 0) adapter.notifyItemChanged(idx)
                }
            }
            // 抽屉收尾：执行中摊开的最后三排收起，留下带精细计数的「工作过程」标题
            val pm = procMsg
            if (pm != null) {
                if (pm.text.isBlank()) {
                    // 整轮没有任何思考/工具记录：空壳抽屉撤掉，不留永远杵着的占位
                    val pi = messages.indexOf(pm)
                    if (pi >= 0) { messages.removeAt(pi); adapter.notifyItemRemoved(pi) }
                    // 已经显示过错误提示时不再补"（本轮没有回复）"：报错本身就是结论，
                    // 追加一句"没有回复"只会让人以为又漏了一次（2026-11-03）
                    if (!hasReply && !turnErrored) {
                        messages.add(ChatMsg("note", "（本轮没有回复）"))
                        adapter.notifyItemInserted(messages.size - 1)
                    }
                } else {
                    pm.collapsed = true; pm.procVersion++
                    val pi = messages.indexOf(pm)
                    if (pi >= 0) adapter.notifyItemChanged(pi)
                }
            } else if (!hasReply && m != null && !turnErrored) {
                // 气泡被摘掉且没有抽屉：同样如实说一句
                messages.add(ChatMsg("note", "（本轮没有回复）"))
                adapter.notifyItemInserted(messages.size - 1)
            }
            // 轮次终了的明确标志（2026-11-06 用户定）：结尾一条"已结束"，报错轮不叠（红字已说明）
            if (!turnErrored) {
                messages.add(ChatMsg("note", "—— 已结束 ——"))
                adapter.notifyItemInserted(messages.size - 1)
            }
            streamMsg = null; procMsg = null; procLastThought = false; streamStepKey = ""
            // 轮次收尾时若发现当前会话已被外部删掉（定时提炼），这时清最稳：不打断正在写的界面
            if (sessionGonePending) {
                sessionGonePending = false
                resetToNewSession()
                missingSid = null; missingCount = 0
                loadSessions()
                return
            }
            // 新建会话跑完一轮：守护那边已有了名字，重拉清单让它出现在选择条里
            if (reloadSessions && currentSessionId != null) loadSessions()
        }

        // “—— 已结束 ——”/“—— 已打断 ——”只描述“此刻没有轮次在跑”：上一轮收尾留在列表末尾的那条，
        // 新一轮开跑时要退场，不然它卡在旧内容和新动态中间，看上去就是这个进行中的
        // 任务被标了已结束/已打断（2026-11-06 用户报）。新一轮收尾时终态回填会再补一条到真正的结尾
        fun dropTrailingEndNote() {
            val last = messages.lastOrNull() ?: return
            if (last.role == "note" && (last.text == "—— 已结束 ——" || last.text == ABORT_MARK)) {
                val idx = messages.size - 1
                messages.removeAt(idx)
                adapter.notifyItemRemoved(idx)
            }
        }

        // 打断当前这一轮：叫守护给 serve 发 abort（按会话打断，挂死的命令随轮次一起终止）
        fun abortCurrentTurn() {
            if (!streaming) return
            val tok = streamToken
            val body = JSONObject()
            currentSessionId?.let { body.put("sessionId", it) }
            sendBtn.isEnabled = false
            request("POST", "/api/v1/bridge/abort", body.toString()) { _, e ->
                runOnUiThread {
                    if (gen != chatGen) return@runOnUiThread
                    sendBtn.isEnabled = true
                    if (e != null) {
                        iconlessToast("打断失败：$e")
                    } else {
                        turnAborted = true
                        turnErrored = true   // 收尾时不再叠"已结束/没有回复"：这条红标记本身就是终态（2026-11-10 用户定）
                        // 不再用"已打断这一轮"气泡说话：像"已结束"那样落一条终态标记行，红字
                        messages.add(ChatMsg("note", ABORT_MARK))
                        adapter.notifyItemInserted(messages.size - 1)
                        scrollToBottom()
                        // 终态事件多半随后就到；万一不来（连接已断），5 秒后自己收尾
                        root.postDelayed({
                            if (gen == chatGen && streaming && tok == streamToken) finishStream(false, "abort-timeout")
                        }, 5000)
                    }
                }
            }
        }

        // 打断不再二次确认（2026-11-10 用户定）：按一次停止就停，误触的代价（半轮没结论）用
        // 一条红色"已打断"终态标记呈现，比每次都弹框轻。原"这一轮还在跑"确认框整段删除。

        // 流式刷新合并（2026-10-29 卡顿修复）：事件逐条到达不立刻重绘，攒到最多每 120ms 刷一次，
        // 滚动和渲染不再被逐字刷新拖垮
        var flushQueued = false
        // 2026-11-08 用户报"任务进行中上下滑动卡顿"：刷新不再无差别画全部——不在视口里的
        // 流式行不通知（滚回来重绑那一刻，正文取的就是最新值）；工作过程抽屉整行绑定贵，
        // 隔一班才算（240ms）、也只在视口里刷。信息流窗按 tag 增量补行，错过一两班不丢内容
        var flushTick = 0
        fun requestFlush() {
            if (flushQueued) return
            flushQueued = true
            root.postDelayed({
                flushQueued = false
                if (gen != chatGen || !streaming) return@postDelayed
                // 2026-11-08 根因定案（用户实锤：停止按钮脉冲动画）：掉帧不在渲染管线，
                // 也与流式内容的更新节奏无关——滚动让位闸整条撤销，恢复恒刷（每 120ms
                // 一次的局部 payload 绑定），行高变化走正常聊天流式的自然形态
                val tick = ++flushTick
                val sm = streamMsg
                if (sm != null) {
                    val i = messages.indexOf(sm)
                    if (i >= 0 && lm.findViewByPosition(i) != null) adapter.notifyItemChanged(i, "stream")
                }
                val pm = procMsg
                if (pm != null) {
                    val i = messages.indexOf(pm)
                    if (i >= 0 && lm.findViewByPosition(i) != null && tick % 2 == 0) adapter.notifyItemChanged(i, "stream")
                }
                scrollToBottom()
            }, 120)
        }

        // ---- OpenCode 原生事件解析：/bridge/events 的 raw 事件 → 界面 ----
        // 守护零加工转发 serve /event；这里按 type 手写映射（partID 类型登记、未归属增量
        // 缓存、工具状态去重、按 assistant 消息清零空白过滤），状态翻转（busy/idle/deleted）
        // 与展示（delta/thought/tool/question）一套全收。
        val partTypes = HashMap<String, String>()            // partID → text/reasoning/tool
        val pendingDeltas = HashMap<String, StringBuilder>() // 映射未到前的 delta 缓存（保序补发）
        val toolSeen = HashSet<String>()                     // "(partID|状态)"：同一 part 同态只发一条
        var lastAssistantId = ""

        // 流式文本空白过滤（守护 _TextStream 的端上实现）：消息内纯空白先扣着等下一段正文补发（保序），首部空白直接丢
        var wsEmitted = false
        var wsPending = ""
        var lastEventAt = 0L      // 最近一次收到任何原生事件的时刻：发送后 45 秒还一条都没有 = 引擎没启动的疑检信号
        fun resetWs() { wsEmitted = false; wsPending = "" }
        fun feedText(raw: String): String {
            if (raw.isEmpty()) return ""
            var text = raw
            if (!wsEmitted) {
                val body = text.trimStart()
                if (body.isEmpty()) { wsPending += text; return "" }
                wsEmitted = true; wsPending = ""; text = body
            }
            val body = text.trimEnd()
            if (body.isEmpty()) { wsPending += text; return "" }
            val out = wsPending + body
            wsPending = text.substring(body.length)
            return out
        }

        // 引擎工具 → 中文动作（守护同表的端上镜像）；未知工具原样显示
        val toolZh = mapOf("bash" to "执行命令", "shell" to "执行命令", "execute" to "调用守护工具",
            "powershell" to "执行命令", "read" to "读取文件",
            "write" to "写入文件", "edit" to "修改文件", "grep" to "搜索内容",
            "find" to "查找文件", "glob" to "查找文件", "ls" to "列目录", "list" to "列目录",
            "webfetch" to "抓取网页", "websearch" to "网页搜索", "task" to "派发子任务",
            "subagent" to "派发子任务", "todowrite" to "更新任务清单",
            "skill" to "加载技能", "codemode" to "调用守护工具")
        val guardToolZh = mapOf("guard_memory_search" to "检索记忆", "guard_memory_dupcheck" to "记忆查重",
            "guard_memory_verify" to "核对记忆原文", "guard_market_query" to "查行情",
            "guard_bili_extract" to "提取视频文案", "guard_archive_digest" to "归档摘要",
            "guard_archive_ledger_get" to "读提炼台账", "guard_archive_ledger_set" to "写提炼台账",
            "guard_android_build_install" to "构建装机", "guard_android_busy_list" to "查设备占用",
            "guard_android_reconnect" to "重连设备", "guard_android_busy_set" to "标记设备占用",
            "guard_git_sync" to "同步资产仓库", "guard_secret_list" to "列密钥名",
            "guard_secret_get" to "取密钥", "guard_secret_set" to "写密钥",
            "guard_system_help" to "查守护自述", "guard_system_catalog" to "查能力清单",
            "guard_schedule_tasks_list" to "读定时任务", "guard_schedule_tasks_detail" to "查定时任务",
            "guard_skill_list" to "列技能", "guard_skill_get" to "读技能",
            "guard_skill_set" to "写技能", "guard_skill_delete" to "删技能",
            "guard_opencode_sessions_list" to "列引擎会话",
            "guard_opencode_session_digest" to "读引擎会话摘要",
            "guard_opencode_session_delete" to "删引擎会话")
        fun toolTitle(name: String): String {
            val pfx = "mcp__guard_hub__"
            if (name.startsWith(pfx)) {
                val short = name.substring(pfx.length)
                return guardToolZh[short]?.let { "$it（$short）" } ?: short
            }
            guardToolZh.forEach { (k, zh) -> if (name.endsWith(k)) return "$zh（$k）" }
            return toolZh[name] ?: name
        }
        fun toolDetail(args: JSONObject?, tool: String): String {
            if (args == null || args.length() == 0) return ""
            // 2026-11-08 细节扩展：Code Mode 的接口名两种写法都提——tools.fn(...) 点取式与
            // tools["ns"].fn(...) 括号取式（旧正则提不到括号式，看不出调的是哪个守护接口）；
            // 已知守护接口翻中文。参数键扩展：grep 类搜索词排在目录前，补 query/id/description 等。
            if (tool == "execute" || tool == "codemode") {
                val code = args.optString("code")
                if (code.isNotBlank()) {
                    val names = LinkedHashSet<String>()
                    val rePlain = Regex("tools\\.([A-Za-z0-9_]+)(?:\\s*\\.\\s*([A-Za-z0-9_]+))?")
                    val reBracket = Regex("tools\\[[\"'][^\"\']+[\"']]\\.([A-Za-z0-9_]+)")
                    val reFetch = Regex("fetch\\([\"'](https?://[^\"']+)[\"']")
                    val prefixes = listOf("mcp__guard_hub__", "guard-hub_", "guard_hub_")
                    fun push(n0: String) {
                        var n = n0
                        for (pfx in prefixes) if (n.startsWith(pfx)) n = n.substring(pfx.length)
                        if (n.isNotBlank()) names.add(n)
                    }
                    for (m in reBracket.findAll(code)) push(m.groupValues[1])
                    for (m in rePlain.findAll(code)) {
                        val ns = m.groupValues[1]; val member = m.groupValues[2]
                        push(if (member.isNotBlank()) "$ns.$member" else ns)
                    }
                    if (names.isNotEmpty()) {
                        val shown = names.map { guardToolZh[it] ?: it }.take(3)
                        return shown.joinToString("、") + if (names.size > 3) "…" else ""
                    }
                    reFetch.find(code)?.let { m ->
                        // tools.* 一步都提不出时退一步：fetch() 直连的接口路径（掐协议与主机）
                        val url = m.groupValues[1].take(120)
                        val reHost = Regex("://[^/\\s]+/(.+)$")
                        val tail = reHost.find(url)?.groupValues?.get(1) ?: url.substringAfter("//")
                        var path = tail.substringBefore('?').trimEnd('/')
                        if (path.startsWith("api/v1/")) path = path.substring(7)
                        if (path.isNotBlank()) return path.take(80)
                    }
                }
                return ""
            }
            for (key in listOf("command", "filePath", "pattern", "q", "query", "url", "path",
                    "kind", "symbol", "file", "project", "description", "agent", "name", "id", "title")) {
                val v = args.optString(key)
                if (v.isNotBlank()) return v.replace("\n", " ").take(100)
            }
            val nested = args.optJSONObject("search")
            if (nested != null) return toolDetail(nested, "")
            return ""
        }

        // 本轮的过程抽屉：没有就建一条，位置钉在回复气泡前面（过程在上、结论在下）
        fun ensureProc(): ChatMsg {
            procMsg?.let { return it }
            val pm = ChatMsg("process", "", collapsed = false)
            procMsg = pm
            val at = messages.indexOf(streamMsg).let { i -> if (i >= 0) i else messages.size }
            messages.add(at, pm); adapter.notifyItemInserted(at)
            return pm
        }

        // 工具行进抽屉：同标题的「进行中」行原地并入——第一次只到工具名，第二次（带 input）来时
        // 把内容（命令/文件/关键词）补进同一行；终态就地翻状态，内容保留。同态重复事件无新内容时直接返回。
        fun addToolLine(title: String, detail: String, rawStatus: String) {
            val statusZh = when (rawStatus) {
                "completed" -> "完成"; "error" -> "出错"; else -> "进行中"
            }
            val pm = ensureProc()
            val lines = if (pm.text.isEmpty()) ArrayList<String>()
            else ArrayList(pm.text.split("\n"))
            fun makeLine(t: String, d: String, s: String) =
                "⚙ $t" + (if (d.isNotBlank()) "：$d" else "") + " · $s"
            if (statusZh == "进行中") {
                val idx = lines.indexOfLast { it.startsWith("⚙ $title") && it.endsWith("· 进行中") }
                when {
                    idx < 0 -> lines.add(makeLine(title, detail, statusZh))
                    detail.isNotBlank() -> lines[idx] = makeLine(title, detail, statusZh)
                    else -> return   // 同一进行中行已在，本条没有新内容，不重绘
                }
            } else {
                val idx = lines.indexOfLast { it.startsWith("⚙ $title") && it.endsWith("· 进行中") }
                if (idx >= 0) {
                    var base = lines[idx].removeSuffix("· 进行中").trimEnd()
                    if (detail.isNotBlank() && !base.substringAfter("⚙ $title", "").startsWith("："))
                        base = "$base：$detail"
                    lines[idx] = "$base · $statusZh"
                } else {
                    lines.add(makeLine(title, detail, statusZh))
                }
            }
            pm.text = lines.joinToString("\n")
            procLastThought = false
            requestFlush()
        }

        // 思考增量进抽屉（连续并段、3 万字封顶）
        fun addThought(text: String) {
            if (text.isEmpty()) return
            val pm = ensureProc()
            if (pm.text.length >= 30000) {
                if (!pm.text.endsWith("后续省略）"))
                    pm.text = pm.text + "\n…（思考记录过长，后续省略）"
            } else {
                pm.text = if (procLastThought) pm.text + text
                    else if (pm.text.isEmpty()) "💭 $text" else pm.text + "\n💭 $text"
            }
            procLastThought = true
            requestFlush()
        }

        // 中间正文进抽屉（2026-11-10 用户定「除最后的结论，其余中间产物都收进过程」）：
        // 本轮更早几步写完的正文不是结论，压成一行摘要折进过程，气泡只留给正在写的这一步
        fun addMidLine(text: String) {
            val d = procDigest(text)
            if (d.isBlank()) return
            val pm = ensureProc()
            if (pm.text.length < 30000)
                pm.text = if (pm.text.isEmpty()) "✍ $d" else pm.text + "\n✍ $d"
            procLastThought = false
            requestFlush()
        }

        // 压缩提示行是本地临时条目（会话历史里没有它）：压缩不改可见历史，
        // refreshHistoryQuietly 的"内容没变就不重绘"闸门会直接 return，这条提示永远清不掉
        // （2026-11-11 用户报"压缩完成后还显示正在压缩上下文"）。结束时显式摘掉。
        fun dropCompactNote() {
            val i = messages.indexOfLast { it.role == "note" && it.text.startsWith("正在压缩上下文") }
            if (i >= 0) { messages.removeAt(i); adapter.notifyItemRemoved(i) }
        }

        /** 上一步的正文折进抽屉、气泡清空让位给新的一步 */
        fun foldStepIntoProc() {
            val sm = streamMsg ?: return
            if (sm.text.isBlank()) return
            addMidLine(sm.text)
            sm.text = ""
            sm.mdRendered = null; sm.mdSrc = null
            resetWs()   // 新的一步从头开始过滤空白，别把上一步的尾随换行带进气泡
            val i = messages.indexOf(sm)
            if (i >= 0) adapter.notifyItemChanged(i)
        }

        // 正文增量进回复气泡（首个可见字符才建气泡，一轮只有一个回复气泡）
        fun addDelta(text: String) {
            val t = streamMsg
            if (t == null) {
                val first = text.trimStart('\n', '\r')
                if (first.isNotBlank()) {
                    val fresh = ChatMsg("assistant", first)
                    messages.add(fresh); adapter.notifyItemInserted(messages.size - 1)
                    streamMsg = fresh
                    requestFlush()
                }
            } else {
                t.text += text
                if (messages.lastOrNull() !== t) {
                    val idx = messages.indexOf(t)
                    if (idx >= 0) {
                        messages.removeAt(idx); adapter.notifyItemRemoved(idx)
                        messages.add(t); adapter.notifyItemInserted(messages.size - 1)
                    }
                }
                requestFlush()
            }
        }

        /** 伪 partID 里的消息段：桥把文本增量挂在 `<assistant消息ID>:text`、思考增量挂在
         *  `…:reasoning` 上（opencode_bridge.py），前缀一变＝引擎开出了本轮的新一步。
         *  判据取 delta 自带的前缀，比猜 `message.updated` 的时序稳——快照与 delta 会交错，
         *  等 updated 到了再折，新步骤已经吐出的字会被当中间产物吞掉。 */
        fun stepKeyOf(pid: String): String {
            val i = pid.lastIndexOf(':')
            if (i <= 0) return ""
            val tail = pid.substring(i + 1)
            return if (tail == "text" || tail == "reasoning") pid.substring(0, i) else ""
        }

        fun routeDelta(pid: String, ptype: String, text: String) {
            // 换了 assistant 消息 id＝上一步已经写完，它那几行不是本轮结论：折进过程抽屉，
            // 气泡让给正在写的这一步（2026-11-10 用户定「除最后的结论都收进过程」）
            val key = stepKeyOf(pid)
            if (key.isNotBlank()) {
                if (streamStepKey.isNotBlank() && key != streamStepKey) foldStepIntoProc()
                streamStepKey = key
            }
            if (ptype == "reasoning") addThought(text)
            else {
                val out = feedText(text)
                if (out.isNotEmpty()) addDelta(out)
            }
        }

        fun handleRaw(o: JSONObject) {
            lastEventAt = System.currentTimeMillis()
            val t = o.optString("type")
            val p = o.optJSONObject("properties") ?: JSONObject()
            val sid = p.optString("sessionID")
            when (t) {
                // ---- 快照自愈：守护读流每次（重）连 serve 先给一次真实忙闲，谁错过的终态都补得上 ----
                "bridge.status.snapshot" -> {
                    val arr = p.optJSONArray("active")
                    // 快照没带 active＝忙闲未知（桥探测 serve 失败时不给假答案）：未知就不动状态，
                    // 更不能据此收尾在跑的轮次（2026-11-07 用户报"任务没跑完就显示已结束"）
                    if (arr == null) {
                        android.util.Log.d("CHATEV", "snapshot unknown (no active)")
                        return
                    }
                    val active = HashSet<String>()
                    for (i in 0 until arr.length()) active.add(arr.optString(i))
                    val cur = currentSessionId
                    // 只有"真从后台回来"的头一份快照，且本轮不是刚发出（20 秒内引擎可能还没登记 busy），
                    // 才允许它在没有终态事件的情况下替我们把轮次收尾；前台运行时一律等引擎的 idle
                    val canEnd = trustSnapshotEnd && streaming && cur != null &&
                        System.currentTimeMillis() - streamStartedAt > 20_000
                    android.util.Log.d("CHATEV", "snapshot active=$active streaming=$streaming canEnd=$canEnd")
                    if (canEnd) trustSnapshotEnd = false   // 回前台这一份授权只用一次，否则前台空闲快照会误杀新一轮
                    var flipped = false
                    (liveWorking.keys + active).forEach { sid ->
                        val busy = sid in active
                        // 正在流式且此刻不允许被快照收尾的会话：只升不降——刚发送时引擎还没登记 busy，
                        // "快照里没有它"不等于它跑完了（2026-11-06 用户报、2026-11-07 复现）
                        val keepBusy = sid == cur && streaming && !canEnd
                        val next = busy || keepBusy
                        if (liveWorking[sid] != next) { liveWorking[sid] = next; flipped = true }
                    }
                    // pending 自愈补卡（2026-11-08"提问不弹"修复）：question.asked 无重放，
                    // 错过（会话不在前台/SSE 断开/APP 重启）就永远等不到答案。守护快照现在
                    // 带上 serve 上挂着的待答提问：当前会话按 requestID 去重补卡；
                    // 别的会话改弹系统通知直达。
                    // 同一份清单还是"等待"标记的权威来源：带 pending 字段（含空数组＝确认没有）
                    // 就整体重建集合，别在旧值上叠——在电脑侧答完/提问作废都靠这一次校正
                    val pend = p.optJSONArray("pending")
                    if (pend != null) {
                        val fresh = HashMap<String, HashSet<String>>()
                        for (i in 0 until pend.length()) {
                            val o = pend.optJSONObject(i) ?: continue
                            val psid = o.optString("sessionID")
                            val prid = o.optString("requestID")
                            val pqs = o.optJSONArray("questions") ?: continue
                            if (prid.isBlank() || pqs.length() == 0) continue
                            if (psid.isNotBlank()) fresh.getOrPut(psid) { HashSet() }.add(prid)
                            if (psid == cur) {
                                val exists = messages.any { it.role == "question" && it.qState == 0 &&
                                    it.qPayload?.optString("requestID") == prid }
                                if (!exists) {
                                    messages.add(ChatMsg("question", "", qPayload =
                                        JSONObject().put("requestID", prid).put("questions", pqs)))
                                    adapter.notifyItemInserted(messages.size - 1)
                                    scrollToBottom()
                                }
                            } else {
                                notifyQuestionPending(psid, prid, pqs)
                            }
                        }
                        if (fresh != waitingReqs) {
                            waitingReqs.clear(); waitingReqs.putAll(fresh)
                            flipped = true
                        }
                    }
                    if (flipped) paintSessionChips()
                    // 当前会话快照说已空闲而渲染态还在"流式中"：终态事件被错过，就地收尾+回填
                    if (canEnd && cur != null && liveWorking[cur] == false) {
                        finishStream(curWasNew, "snapshot-idle-after-background")
                        refreshHistoryQuietly(cur)
                    }
                }
                // ---- 会话状态翻转（busy/idle/deleted）：chips 唯一驱动 ----
                "session.status" -> {
                    val st = p.optJSONObject("status")?.optString("type") ?: return
                    if (sid.isBlank()) return
                    // retry（引擎报错后退避重试）轮次没停：已结束标志同样要退场（2026-11-06 用户报）
                    if (st == "retry") {
                        if (sid == currentSessionId) dropTrailingEndNote()
                        return
                    }
                    if (st != "busy" && st != "idle") return
                    val busy = st == "busy"
                    if (liveWorking[sid] != busy) { liveWorking[sid] = busy; paintSessionChips() }
                    // 当前会话跑完了：立即收尾渲染并把最终结果静默回填（无轮询，事件一到就动）
                    if (!busy && sid == currentSessionId && streaming) {
                        finishStream(curWasNew, "status-idle")
                        refreshHistoryQuietly(sid)
                    } else if (busy && sid == currentSessionId) {
                        // 新一轮开跑：上一轮收尾留的那条“—— 已结束 ——”退场（2026-11-06 用户报）
                        dropTrailingEndNote()
                    }
                }
                // ---- 引擎报终错（abort/模型报错等，官方动作序：session.error → status idle → session.idle）：
                // 必须显示异常信息并当轮收尾——收到 session.error 时若只等 idle，一旦 idle 缺席
                // 这轮就永远"呼吸"下去（2026-11-06 用户报"任务还在正常呼吸"）
                "session.error" -> {
                    if (sid.isBlank()) return
                    // 异常收尾与正常收尾同权：chip 圆点一样要翻面
                    if (liveWorking[sid] != false) { liveWorking[sid] = false; paintSessionChips() }
                    dropWaiting(sid)
                    if (sid != currentSessionId || !streaming) return
                    val err = p.optJSONObject("error")
                    if (err != null && !turnAborted) {
                        // 用户自己按的停止已落过"—— 已打断 ——"标记（事件常比 POST 回包先到，
                        // 靠 turnAborted 区分），不再叠；其余异常如实显示
                        val name = err.optString("name").ifBlank { "" }
                        val etype = err.optString("type").ifBlank { "" }
                        val msg = err.optJSONObject("data")?.optString("message").orEmpty()
                            .ifBlank { err.optString("message") }
                        // 被打断的终错：v2 引擎给的是 type="aborted" / message="Step interrupted"
                        // （name 字段是旧契约，v2 没有），认不出会把英文原样甩给用户
                        // （2026-11-07 用户报"这轮以思考结尾、没有总结"）
                        val aborted = name.contains("MessageAborted", true)
                            || etype.equals("aborted", true)
                            || msg.equals("Aborted", true)
                            || msg.contains("Step interrupted", true)
                        // 供应商网关转发模型厂失败（原文 "Upstream request failed: …"）：按错误码给人话，
                        // 别把英文原文甩给用户。地区被拒（unsupported_country_region_territory）是
                        // 服务商中转出口的问题，原样重试多半没用，提示换模型（2026-11-10 用户报）
                        val upstream = msg.contains("Upstream", true)
                        val line = if (upstream && msg.contains("unsupported_country_region_territory", true)) {
                            "模型服务商的中转出口被对方按地区拒收了（重试多半没用），换一个模型更实际"
                        } else if (upstream) {
                            "模型服务商那边临时出错了，稍后再试一次；反复出现就换个模型"
                        } else when {
                            msg.isBlank() -> if (name.isBlank()) "本轮异常中断" else "本轮异常中断：$name"
                            name.isBlank() -> "本轮异常中断：$msg"
                            msg == name -> "本轮异常中断：$name"
                            else -> "本轮异常中断：$msg（$name）"
                        }
                        turnErrored = true
                        if (aborted) {
                            // 被打断不用气泡解释"中断了什么"（2026-11-11 用户定，含别处打断——
                            // 电脑端/接口触发的 abort）：落一条与"已结束"同款形态的红字标记行，
                            // 与手按停止的口径一致
                            messages.add(ChatMsg("note", ABORT_MARK))
                        } else {
                            messages.add(ChatMsg("error", line))
                        }
                        adapter.notifyItemInserted(messages.size - 1)
                        scrollToBottom()
                    }
                    turnErrored = true
                    finishStream(curWasNew, "error")
                }
                "session.idle" -> {
                    if (sid.isBlank()) return
                    if (liveWorking[sid] != false) { liveWorking[sid] = false; paintSessionChips() }
                    // 轮次收尾＝挂在半空的提问/权限框一起作废，"等待"标记必须跟着撤
                    dropWaiting(sid)
                    // 兜底：ended 事件漏收时（重连丢事件），轮次收尾顺手清掉压缩提示行
                    if (sid == currentSessionId && sid !in compactInFlight) dropCompactNote()
                    if (sid == currentSessionId && streaming) {
                        finishStream(curWasNew, "idle-event")
                        refreshHistoryQuietly(sid)
                    } else if (sid == currentSessionId && !streaming) {
                        // 电脑侧/定时任务跑的新一轮收尾（本页 idle 时没收走）：静默回填，
                        // 把“—— 已结束 ——”补到真正的结尾（2026-11-06 用户报）
                        refreshHistoryQuietly(sid)
                    }
                }
                "session.deleted" -> {
                    if (sid.isBlank()) return
                    liveWorking.remove(sid)
                    dropWaiting(sid)
                    if (sid == currentSessionId) {
                        resetToNewSession()
                        loadSessions()
                        iconlessToast("该会话已被删除，已切到新对话",Toast.LENGTH_SHORT)
                    } else loadSessions()
                }
                "session.compaction.started" -> {
                    // 压缩开始（主动请求或引擎到阈值自动触发都走这里）：chip 挂"压缩中…"，
                    // 正在看的会话顺带在消息流里插一条提示——压缩没有百分比进度，
                    // serve 只给 开始→摘要流式→结束 三态，进度就是"压缩中"这一态
                    if (sid.isBlank() || sid in compactInFlight) return
                    compactInFlight.add(sid)
                    paintSessionChips()
                    if (sid == currentSessionId) {
                        dropCompactNote()   // 上一轮漏收 ended 时留下的旧提示先清掉，免得叠两条
                        messages.add(ChatMsg("note", "正在压缩上下文…"))
                        adapter.notifyItemInserted(messages.size - 1)
                    }
                }
                "session.compaction.ended" -> {
                    // 压缩完成：水位回落、清单重画；正在看的会话静默回填历史，
                    // 压缩后的摘要起点直接可见
                    compactInFlight.remove(sid)
                    paintSessionChips()
                    if (sid == currentSessionId) {
                        dropCompactNote()
                        iconlessToast("上下文已压缩", Toast.LENGTH_SHORT)
                        refreshHistoryQuietly(sid)
                    }
                    loadSessions()
                }
                "session.compaction.failed" -> {
                    // 压缩失败：状态撤掉，如实报错（引擎自动压缩失败同样到这）
                    compactInFlight.remove(sid)
                    paintSessionChips()
                    if (sid == currentSessionId) {
                        dropCompactNote()
                        val err = p.optJSONObject("error")
                        val msg = err?.optString("message").orEmpty()
                            .ifBlank { err?.optString("name").orEmpty() }.ifBlank { "未知错误" }
                        iconlessToast("上下文压缩失败：$msg", Toast.LENGTH_SHORT)
                        refreshHistoryQuietly(sid)
                    }
                    loadSessions()
                }
                // ---- 展示事件 ----
                "message.updated" -> {
                    if (sid != currentSessionId) return
                    val info = p.optJSONObject("info") ?: return
                    if (info.optString("role") == "assistant") {
                        val mid = info.optString("id")
                        if (mid.isNotBlank() && mid != lastAssistantId) { lastAssistantId = mid; resetWs() }
                    }
                }
                "message.part.updated" -> {
                    if (sid != currentSessionId) return
                    val part = p.optJSONObject("part") ?: return
                    val pid = part.optString("id")
                    val ptype = part.optString("type")
                    if (ptype == "tool") {
                        val st = part.optJSONObject("state") ?: return
                        val mark = when (st.optString("status")) {
                            "running" -> "started"; "completed" -> "completed"
                            "error" -> "error"; else -> return
                        }
                        if (mark != "started" && !toolSeen.add("$pid|$mark")) return
                        val name = part.optString("tool").ifBlank { "工具" }
                        // started 会来两次（input.started 无 input、tool.called 才带 input）：
                        // 详细内容随第一次到就画上，第二次靠 addToolLine 原地并入同一行，不因去重丢内容
                        val detail = toolDetail(st.optJSONObject("input"), name)
                        addToolLine(toolTitle(name), detail, st.optString("status"))
                        return
                    }
                    if (ptype == "text" || ptype == "reasoning") {
                        // part.updated 的 part.text 是全量快照，不是增量——增量只从 delta 来，
                        // 这里只登记类型与补发早到的 delta，绝不贴快照（重复渲染的病根）
                        if (pid.isNotBlank()) partTypes[pid] = ptype
                        val buffered = pendingDeltas.remove(pid)
                        if (pid.isNotBlank() && buffered != null && buffered.isNotEmpty()) {
                            routeDelta(pid, ptype, buffered.toString())
                        }
                    }
                }
                "message.part.delta" -> {
                    if (sid != currentSessionId) return
                    if (p.optString("field") !in listOf("", "text")) return
                    val d = p.optString("delta")
                    if (d.isEmpty()) return
                    val pid = p.optString("partID")
                    val ptype = partTypes[pid]
                    if (ptype == null) {
                        if (pid.isNotBlank()) pendingDeltas.getOrPut(pid) { StringBuilder() }.append(d)
                    } else routeDelta(pid, ptype, d)
                }
                "question.asked" -> {
                    val rid = p.optString("id")
                    val qs = p.optJSONArray("questions")
                    if (rid.isNotBlank() && qs != null && qs.length() > 0) {
                        // 会话进"等待"（黄色）：不管人在不在这个会话页都要标（2026-11-08 用户定）
                        markWaiting(sid, waitingReqs, rid)
                        // 人不在那个会话页：弹系统通知直达会话，别让提问石沉大海（2026-11-08"提问不弹"）
                        if (sid != currentSessionId) { notifyQuestionPending(sid, rid, qs); return }
                        val fresh = ChatMsg("question", "",
                            qPayload = JSONObject().put("requestID", rid).put("questions", qs))
                        messages.add(fresh)
                        adapter.notifyItemInserted(messages.size - 1)
                        scrollToBottom()
                    }
                }
                "question.replied", "question.rejected" -> {
                    val rid = p.optString("requestID").ifBlank { p.optString("id") }
                    if (rid.isBlank()) return
                    // 提问已到收尾：提醒通知与去重台账一起撤（不分会话——在别处答完同样要撤）
                    pendingNotified.remove(rid)
                    runCatching { getSystemService(NotificationManager::class.java)?.cancel(rid.hashCode()) }
                    // 撤"等待"标记：在电脑侧答完、被跳过，同样要撤（不能只清当前会话的卡）
                    unmarkWaiting(sid, rid)
                    if (sid.isNotBlank() && sid != currentSessionId) return
                    val idx = messages.indexOfFirst {
                        it.role == "question" && it.qState == 0 &&
                            it.qPayload?.optString("requestID") == rid
                    }
                    if (idx >= 0) {
                        val m = messages[idx]
                        m.qState = if (t.endsWith("rejected")) 2 else 1
                        // 终态不落卡上：整行从消息流移除，问答结果折进「工作过程」抽屉的「思考」组
                        // （2026-11-06 用户定）——答完卡片不再留在流里跟着滚，回看时进抽屉找。
                        val qs = m.qPayload?.optJSONArray("questions") ?: JSONArray()
                        val answers = p.optJSONArray("answers") ?: JSONArray()
                        for (k in 0 until qs.length()) {
                            val stem = qs.optJSONObject(k)?.optString("question")?.trim() ?: ""
                            val aArr = answers.optJSONArray(k) ?: JSONArray()
                            val parts = ArrayList<String>()
                            for (j in 0 until aArr.length()) aArr.optString(j).takeIf { it.isNotBlank() }?.let { parts.add(it) }
                            val line = when {
                                t.endsWith("rejected") -> "提问已跳过：$stem"
                                parts.isEmpty() -> "提问已回答：$stem"
                                else -> "提问已回答：$stem → ${parts.joinToString(" · ")}"
                            }
                            addThought("\n$line")
                        }
                        messages.removeAt(idx)
                        adapter.notifyItemRemoved(idx)
                        val pi = messages.indexOf(procMsg)
                        if (pi >= 0) adapter.notifyItemChanged(pi)
                    }
                }
                // ---- 权限确认框（2026-11-07）：APP 收到 permission.asked 弹卡片代答，
                //     解决 serve 等人工放行、端上只见"呼吸"不知情的问题（无可视框是根因）
                "permission.asked" -> {
                    val pidForMark = p.optString("id")
                    // 等放行的框同样标"等待"（别的会话看不到卡片，标记照样要给）
                    markWaiting(sid, waitingPerms, pidForMark)
                    if (sid != currentSessionId) return
                    val pid = p.optString("id")
                    if (pid.isBlank()) return
                    // 已在等待就忽略重发（卡片去重靠 requestID，同一框只挂一张卡）
                    if (messages.any { it.role == "permission" && it.qState == 0 &&
                            it.qPayload?.optString("requestID") == pid }) return
                    // v2.2.6 起事件字段改名：permission→action、patterns→resources；旧形状兜底
                    val kind = p.optString("action").takeIf { it.isNotBlank() }
                        ?: p.optString("permission")
                    val patterns = p.optJSONArray("resources")
                        ?: p.optJSONArray("patterns") ?: JSONArray()
                    val meta = p.optJSONObject("metadata")
                    val fresh = ChatMsg("permission", "",
                        qPayload = JSONObject()
                            .put("kind", "permission")
                            .put("requestID", pid)
                            .put("permission", kind)
                            .put("patterns", patterns)
                            .put("action", (meta?.optString("command")
                                ?: meta?.optString("file")
                                ?: meta?.optString("path").orEmpty()).trim()))
                    messages.add(fresh)
                    adapter.notifyItemInserted(messages.size - 1)
                    scrollToBottom()
                }
                "permission.replied" -> {
                    val pid = p.optString("requestID")
                    // 撤"等待"标记要不分当前会话：在电脑侧放行/拒绝同样算答完
                    unmarkWaiting(sid, pid)
                    if (sid.isNotBlank() && sid != currentSessionId) return
                    if (pid.isBlank()) return
                    val idx = messages.indexOfFirst {
                        it.role == "permission" && (it.qState == 0 || it.qState == -1) &&
                            it.qPayload?.optString("requestID") == pid
                    }
                    if (idx >= 0) {
                        val m = messages[idx]
                        val reply = p.optString("reply")
                        m.qState = if (reply == "reject") 2 else 1
                        // 终态与 question 同款：卡片从流里收走，结果折进「工作过程」抽屉
                        val kind = m.qPayload?.optString("permission").orEmpty()
                        val pats = m.qPayload?.optJSONArray("patterns") ?: JSONArray()
                        val patStr = (0 until pats.length()).mapNotNull { pats.optString(it).takeIf { s -> s.isNotBlank() } }
                            .joinToString(" · ").ifBlank { kind }
                        val line = when (reply) {
                            "reject" -> "权限已拒绝：$patStr"
                            "always" -> "权限已记住：$patStr"
                            else -> "权限已允许（一次）：$patStr"
                        }
                        addThought("\n$line")
                        messages.removeAt(idx)
                        adapter.notifyItemRemoved(idx)
                        val pi = messages.indexOf(procMsg)
                        if (pi >= 0) adapter.notifyItemChanged(pi)
                    }
                }
            }
        }

        // 常驻原生事件流：页面级一条 SSE，busy/idle/deleted 与输出全走这里；
        // 断了如实记 5 秒后自动重连（守护原样转发，不重放）
        fun startPageEvents() {
            bridgeEventStream?.cancel()
            bridgeEventStream = ControlLink.sseGet(this, "/api/v1/bridge/events",
                onEvent = { ev, data -> runOnUiThread {
                    android.util.Log.d("CHATEV", "event ev=$ev type=${try { JSONObject(data).optString("type") } catch (_: Exception) { "?" }}")
                    if (gen != chatGen || ev != "raw") return@runOnUiThread
                    val o = try { JSONObject(data) } catch (_: Exception) { return@runOnUiThread }
                    handleRaw(o)
                } },
                onError = { msg -> runOnUiThread {
                    android.util.Log.w("CHATEV", "events stream DOWN: $msg")
                    if (gen != chatGen) return@runOnUiThread
                    bridgeEventStream = null
                    root.postDelayed({ if (gen == chatGen) { android.util.Log.d("CHATEV", "events reconnecting..."); startPageEvents() } }, 5000)
                } })
        }

        fun send(preset: String? = null) {
            if (streaming) return
            val text = (preset ?: input.text.toString()).trim()
            // 加号上传（2026-11-10）：带附件时可不打字；还在上传的先拦一下，失败的不管（只送成好的）
            if (chatAttach.any { it.uploading }) {
                iconlessToast("附件还在上传，稍候"); return
            }
            val ready = chatAttach.filter { it.macPath != null }
            if (text.isEmpty() && ready.isEmpty()) return
            // 上一轮收尾的“—— 已结束 ——”不能压在新发言下面继续呆着（2026-11-06 用户报）
            dropTrailingEndNote()
            val bubble = run {
                // 附件名必须跟着气泡走（2026-11-10 用户报"不展示名字以为没引用成功"）：
                // 带字没带字都把 [附件 名字] 摆出来，一行一个，与历史回放（守护 _messages_v1）同款；
                // 只是本地展示——发给引擎的 text 仍是原文，不含这些标记
                val attTag = ready.joinToString("\n") { "[附件 ${it.name}]" }
                when {
                    ready.isEmpty() -> text
                    text.isEmpty() -> attTag
                    else -> text + "\n" + attTag
                }
            }
            messages.add(ChatMsg("user", bubble))
            lastSentText = bubble
            // 发起即挂「工作过程」抽屉：全程只有抽屉这一颗呼吸脑花（空抽屉头部自带"思考中…"文字），
            // 不再先摆一个无文字的空脑花气泡——旧版抽屉一出现就叠成两颗呼吸脑花（2026-10-30 用户定）
            procMsg = null; procLastThought = false
            streamMsg = null
            streamStepKey = ""   // 新一轮从第一条 assistant 消息重新认步
            val pm = ChatMsg("process", "", collapsed = false)
            procMsg = pm
            messages.add(pm)
            // 一次插了两条（我的发言 + 工作过程抽屉），必须按 range 通知，
            // 只报一条会让 RecyclerView 计数差 1，滚动时可能崩（2026-11-03 修）
            adapter.notifyItemRangeInserted(messages.size - 2, 2)
            input.setText("")
            clearDraft()   // 发出去的话不再当暂存：清掉该会话那份草稿
            // 发送是用户主动行为：无条件滚到底，让自己刚发的内容可见。
            // 不能走默认 scrollToBottom——它"往上翻就不硬拽"的判断用的是旧布局位置，
            // 刚插入的两条还没参与布局，永远被判成"不在底部"而直接 return（2026-11-03 用户定）
            // 同时把"内容跟随"打开（2026-11-11 用户定）：发送后「工作过程」抽屉每 120ms
            // 长高一截，靠的就是这批滚动各自 clamp 到底；上一轮用户往上翻让开关处于关闭时，
            // 抽屉下半部分会被顶到可视区外，看着就像被输入框挡住
            followOn = true
            scrollToBottom(force = true)
            streaming = true
            setStreamingUi(true)
            // 发起时刻 + 关掉"快照收尾"授权：刚发送这几秒引擎还没登记 busy，
            // 快照看不到会话不能当成已结束（2026-11-07 用户报"没跑完就显示已结束"）
            streamStartedAt = System.currentTimeMillis()
            trustSnapshotEnd = false
            currentSessionId?.let { liveWorking[it] = true }   // chips 立刻按在跑显示
            val body = JSONObject().put("text", text)
            if (ready.isNotEmpty()) {
                val fs = JSONArray()
                for (a in ready) fs.put(JSONObject().put("uri", "file://" + a.macPath).put("name", a.name))
                body.put("files", fs)
            }
            currentSessionId?.let { body.put("sessionId", it) }
            // 选中的模型跟着请求走（模型库口径：额度页同一份清单）；守护按别名表翻成 Bridge 侧的 provider。
            // 选哪个就是哪个：不再有"不传就跟随默认"这档，列表里选中的永远会被带上去。
            val selP = chatSelectedProvider()
            val selM = chatSelectedModel()
            if (selP != null && selM != null) {
                val known = chatEnabledModels().any { it.first == selP && it.second.optString("id") == selM }
                if (known) { body.put("provider", selP); body.put("model", selM) }
            }
            val wasNew = currentSessionId == null
            curWasNew = wasNew
            turnErrored = false
            turnAborted = false
            val tok = ++streamToken  // 本轮归属令牌：中途切走会话即作废，旧事件不再写进新会话界面

            // 发消息=一次普通 JSON POST（守护转发 serve 的 prompt_async，立刻回 sessionId）；
            // 输出与状态全走常驻原生事件流，这里没有任何流连接。同会话已在跑：409 直接拒绝
            executor.execute {
                var sendErr: String? = null
                val resp = try {
                    ControlLink.post(this, "/api/v1/bridge/prompt", body, 15000)
                } catch (e: Exception) {
                    sendErr = e.message ?: "连接失败"
                    null
                }
                runOnUiThread {
                    if (gen != chatGen || tok != streamToken) return@runOnUiThread
                    // Envelope 约定 data 平铺进顶层：sessionId 优先读顶层，data 嵌套兜底
                    val sid = resp?.optString("sessionId").orEmpty().ifBlank {
                        resp?.optJSONObject("data")?.optString("sessionId").orEmpty()
                    }
                    if (!sid.isBlank()) {
                        if (wasNew) currentSessionId = sid   // 新会话就此定型，事件流从这里开始归属
                        // 附件已随消息上路：发送成功才清空附件条，失败留着好重发（2026-11-10 加号上传）
                        if (ready.isNotEmpty()) {
                            chatAttach.removeAll(ready.toSet())
                            renderAttachStripNow()
                        }
                        liveWorking[sid] = true             // 新会话同样是"在跑"，别让快照空档把它判成空闲
                        // 补看一眼历史：覆盖 POST 返回前事件流里已发生的头几拍（新会话 id 未定时到不了的）
                        refreshHistoryQuietly(sid)
                        loadSessions()
                        // 引擎没启动的疑检（一次性，不轮询）：45 秒无任何事件，开一条一次性事件流探针，
                        // 新订阅者第一条必是忙闲快照——快照说不忙，本轮即被引擎悄悄吞了，如实收尾
                        root.postDelayed({
                            if (gen != chatGen || !streaming || lastEventAt > System.currentTimeMillis() - 40_000) return@postDelayed
                            val holder = arrayOfNulls<ControlLink.SseStream>(1)
                            holder[0] = ControlLink.sseGet(this, "/api/v1/bridge/events",
                                onEvent = { ev, data -> runOnUiThread {
                                    holder[0]?.cancel()
                                    if (gen != chatGen || !streaming) return@runOnUiThread
                                    val o = try { JSONObject(data) } catch (_: Exception) { return@runOnUiThread }
                                    if (o.optString("type") != "bridge.status.snapshot") return@runOnUiThread
                                    val act = o.optJSONObject("properties")?.optJSONArray("active") ?: return@runOnUiThread
                                    var busy = false
                                    for (i in 0 until act.length()) if (act.optString(i) == currentSessionId) busy = true
                                    if (!busy) {
                                        messages.add(ChatMsg("note", "引擎这轮没有跑起来（已按未回复收尾），按发送键重发即可"))
                                        adapter.notifyItemInserted(messages.size - 1)
                                        scrollToBottom()
                                        finishStream(curWasNew)
                                        currentSessionId?.let { refreshHistoryQuietly(it) }
                                    }
                                } },
                                onError = { _e -> })
                        }, 45_000)
                        // 长静默提示（一次性，不轮询打扰）：60 秒无任何事件，探测快照——
                        // 引擎说还在跑就如实提醒"长时间无输出可按停止"，说没跑则就地收尾
                        root.postDelayed({
                            if (gen != chatGen || !streaming || lastEventAt > System.currentTimeMillis() - 55_000) return@postDelayed
                            val holder = arrayOfNulls<ControlLink.SseStream>(1)
                            holder[0] = ControlLink.sseGet(this, "/api/v1/bridge/events",
                                onEvent = { ev, data -> runOnUiThread {
                                    holder[0]?.cancel()
                                    if (gen != chatGen || !streaming) return@runOnUiThread
                                    val o = try { JSONObject(data) } catch (_: Exception) { return@runOnUiThread }
                                    if (o.optString("type") != "bridge.status.snapshot") return@runOnUiThread
                                    val act = o.optJSONObject("properties")?.optJSONArray("active") ?: return@runOnUiThread
                                    var busy = false
                                    for (i in 0 until act.length()) if (act.optString(i) == currentSessionId) busy = true
                                    if (!busy) {
                                        finishStream(curWasNew, "silent-probe-idle")
                                        currentSessionId?.let { refreshHistoryQuietly(it) }
                                    } else {
                                        messages.add(ChatMsg("note", "引擎 60 秒没有任何输出（可能模型卡住）：可按停止打断后重发"))
                                        adapter.notifyItemInserted(messages.size - 1)
                                        scrollToBottom()
                                    }
                                } },
                                onError = { _e -> })
                        }, 90_000)
                        return@runOnUiThread
                    }
                    streaming = false
                    setStreamingUi(false)
                    // 优先守护翻好的大白话（Envelope error.message / HTTP 层抛出的 message），
                    // 都没有才给泛话；忙拒绝（409 BRIDGE_SESSION_BUSY）这类能直接看出原因
                    val errText = resp?.optJSONObject("error")?.optString("message").orEmpty()
                        .ifBlank { sendErr.orEmpty() }
                        .ifBlank { "连接失败，请稍后再试" }
                    turnErrored = true
                    messages.add(ChatMsg("error", errText))
                    adapter.notifyItemInserted(messages.size - 1)
                    scrollToBottom()
                    finishStream(wasNew, "send-failed")
                    // 兜底拉一次清单：万一 POST 其实已被守护受理（网络断在回包路上），
                    // 新会话也能立刻出现在 chips 里，不会变成看不见的流浪轮次
                    loadSessions()
                }
            }
        }

        sendBtn.setOnClickListener { if (streaming) abortCurrentTurn() else send() }
        setStreamingUi(false)   // 建页即上色：箭头墨色与圆底，不吃 XML 里的白色初值
        pressScale(newBubble)
        newBubble.setOnClickListener { selectSession(null) }

        // ---- 加号上传（2026-11-10）：附件态在类字段（见 ChatAttach 注释），这里接视图与选择入口 ----
        chatAttachStrip = root.findViewById(R.id.chat_attached)
        chatAttachStripScroll = root.findViewById(R.id.chat_attached_scroll)
        renderAttachStripNow()  // 页面（重）建好就把已挂的附件条画回来——文件页「引用」来的附件此刻可能已经在了
        val attachBtn = root.findViewById<ImageButton>(R.id.chat_attach)
        pressScale(attachBtn)

        // 加号弹出菜单（两行：图片＝系统相册选择器；文件＝任意 content:// 文档）。
        // 走共享组件 showPopupMenu（无框实底 + 行间横线），入口贴屏幕底所以要往上弹。
        fun showAttachMenu() = showPopupMenu(attachBtn, listOf(
            PopupRow("图片", R.drawable.ic_file_image) { pickChatImage() },
            PopupRow("文件", R.drawable.ic_file_doc) { pickChatDoc() },
        ), above = true)

        // 附件选择落地：选完先备本机缓存（引擎不收的图重编码 JPEG），再流式上传守护；
        // 上传回包里的 path 就是发送时 prompt.files 里的 file:// 绝对路径
        chatAttachSink = onChatPicked@{ uri, wantImage ->
            if (gen != chatGen) return@onChatPicked
            prepareChatAttach(uri, wantImage, null) { file, display, looksImage ->
                if (gen != chatGen) { file?.delete(); return@prepareChatAttach }
                if (file == null) {
                    iconlessToast("附件读不出来：${display ?: "?"}"); return@prepareChatAttach
                }
                if (file.length() > 128L * 1024 * 1024) {
                    iconlessToast("文件超过 128 MB 上传上限")
                    file.delete(); return@prepareChatAttach
                }
                val item = ChatAttach(display ?: file.name, looksImage)
                item.uploading = true
                chatAttach.add(item)
                renderAttachStripNow()
                // 上传名加毫秒戳：分享两回同一文件名会落在同一秒里（守护重名后缀只到 HHMMSS）
                val stem = (display ?: file.name).substringBeforeLast('.')
                val dot = (display ?: file.name).substringAfterLast('.', "").takeIf { it.isNotBlank() }
                    ?.let { ".$it" } ?: ""
                val uploadName = "$stem-${java.text.SimpleDateFormat("HHmmssSSS", java.util.Locale.US).format(java.util.Date())}$dot"
                uploadFileToGuard(file, uploadName) { macPath, err ->
                    runOnUiThread {
                        item.uploading = false
                        if (macPath == null) item.err = err ?: "上传失败" else item.macPath = macPath
                        file.delete()   // 内容已在守护侧，本机缓存不留
                        renderAttachStripNow()
                    }
                }
            }
        }

        tapOnly(attachBtn) { showAttachMenu() }

        input.setOnEditorActionListener { _, actionId, _ ->
            if (actionId == EditorInfo.IME_ACTION_SEND) { send(); true } else false
        }
        // 聊天页禁用下拉刷新（2026-10-30 用户定）：会话清单由进页首读、发送/收尾即时刷新，
        // 对话流自己就是加载入口
        root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).refreshEnabled = false
        // 聊天页不再放模型切换 chip（2026-11-02 用户定）：模型改到工具页的「模型」页里选择，
        // 这里只把模型清单拉起来，保证"当前选择"始终落在库里真实存在且启用的模型上；
        // 发起对话时按本地记录下发 provider/model（send() 里）。
        loadChatModelList()

        // 首读会话清单：读态用全 App 统一的加载组件（消息区居中），会话 chip 行整行收起，互不重叠
        setChatLoading(true, "正在读取会话…")
        paintSessionChips()
        loadSessions()
        // 起常驻原生事件流（OpenCode 原生机制）：busy/idle/deleted 与输出实时到，
        // 没有任何定时轮询——没有看门狗，就没有周期性整页重载，也就没有闪烁
        startPageEvents()
        // 回前台：重拉一次会话清单（名字/时间会变）；真的离开过 APP 的话——后台冻结期间
        // 事件流会僵死且重连定时器也停摆（只能杀掉重开），所以必须重建一条流，
        // 并立刻拉一次当前会话的最新历史。不靠任何定时任务，回来只抓这一次。
        chatRefreshSessions = {
            loadSessions()
            if (wasBackgrounded) {
                wasBackgrounded = false
                android.util.Log.d("CHATEV", "app foreground: rebuild events + fetch latest")
                trustSnapshotEnd = true   // 后台期间终态事件全丢了：这一次允许快照替我们补收尾
                startPageEvents()
                currentSessionId?.let { refreshHistoryQuietly(it) }
            }
        }
        chatPage = root
        return root
    }

    // ---- 隧道配额页（v2 的 cover-tunnel）：独立整页浮层，dock 藏起；数据只来自 /api/v1/tunnel/overview，不编造 ----
    // ---- 「模型」页 / 「余额」页（2026-11-05 拆分）：模型页只选模型（分组 → 弹窗），余额页只看供应商额度 ----
    private var quotaPage: View? = null    // 余额页（沿用旧布局与单卡渲染）
    private var modelsPage: View? = null   // 模型页

    private fun buildBalancePage(): View {
        val root = LayoutInflater.from(this).inflate(R.layout.page_tokenhub_quota, null)
        root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).onRefresh = { loadQuotaInto(root) }
        quotaPage = root
        loadQuotaInto(root)
        return root
    }

    /** 「模型」页：分组清单来自 GET /api/v1/models（OpenCode Go 按厂商分组 + 模型库分组）。 */
    private fun buildModelsPage(): View {
        val root = LayoutInflater.from(this).inflate(R.layout.page_models, null)
        root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).onRefresh = { loadModelsInto(root) }
        modelsPage = root
        loadModelsInto(root)
        return root
    }

    /** 模型页取数：先画已有清单（秒开），再后台刷新；刷新失败保留旧清单并注明。 */
    private fun loadModelsInto(root: View) {
        val list = root.findViewById<ViewGroup>(R.id.models_list)
        val msg = root.findViewById<TextView>(R.id.models_message)
        val refresh = root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh)
        applyCardFlow(list, 260, 4)
        if (modelsConfig != null) paintModelGroups(list)
        msg.text = "正在读取模型分组…"
        request("GET", "/api/v1/models") { body, error ->
            runOnUiThread {
                val parsed = try { JSONObject(body ?: "") } catch (e: Exception) { null }
                refresh.finishRefresh()
                if (error != null || parsed?.optJSONArray("providers") == null) {
                    if (modelsConfig == null) {
                        list.removeAllViews()
                        msg.text = "读不到模型清单：${error ?: "回包异常"}"
                    } else {
                        msg.text = "已显示上次清单 · 刷新失败：${error ?: "回包异常"}"
                    }
                    return@runOnUiThread
                }
                modelsConfig = parsed
                ensureChatModelSelection()
                paintModelEntry()
                paintModelGroups(list)
                val engineError = parsed.optString("engineError")
                val notes = parsed.optJSONArray("notes")
                val noteText = (0 until (notes?.length() ?: 0))
                    .mapNotNull { notes?.optString(it)?.takeIf { t -> t.isNotBlank() } }
                    .joinToString(" · ")
                msg.text = "点分组选模型 · 下一发聊天即用新模型" +
                        (if (engineError.isNotBlank()) " · 部分来源异常：$engineError" else "") +
                        (if (noteText.isNotBlank()) " · $noteText" else "")
            }
        }
    }

    /** 分组卡：组名 + 可选模型数/未连接标；点卡进这组的模型弹窗。 */
    private fun paintModelGroups(list: ViewGroup) {
        list.removeAllViews()
        val providers = modelsConfig?.optJSONArray("providers") ?: return
        for (i in 0 until providers.length()) {
            val group = providers.optJSONObject(i) ?: continue
            val id = group.optString("id")
            if (id.isBlank()) continue
            val name = group.optString("name").ifBlank { id }
            val models = group.optJSONArray("models") ?: JSONArray()
            val enabledCount = (0 until models.length()).count {
                models.optJSONObject(it)?.optBoolean("enabled") == true
            }
            val configured = group.optBoolean("configured", true)
            val card = LayoutInflater.from(this).inflate(R.layout.view_model_group, list, false)
            card.findViewById<TextView>(R.id.group_name).text = name
            val pill = card.findViewById<TextView>(R.id.group_pill)
            when {
                !configured -> {
                    pill.text = "未连接"
                    pill.setTextColor(getColor(R.color.amber))
                    pill.setBackgroundResource(R.drawable.pill_soft_gold)
                }
                enabledCount > 0 -> {
                    pill.text = "$enabledCount 个"
                    pill.setTextColor(getColor(R.color.green))
                    pill.setBackgroundResource(R.drawable.pill_soft_green)
                }
                else -> {
                    pill.text = "无可用"
                    pill.setTextColor(getColor(R.color.muted))
                    pill.setBackgroundResource(R.drawable.pill_soft_muted)
                }
            }
            val current = chatSelectedProvider() == id
            card.isSelected = current                      // 选中组：亮蓝底+描边（model_group_bg）
            card.findViewById<TextView>(R.id.group_name).apply {
                setTextColor(getColor(if (current) R.color.accent_hi else R.color.white))
            }
            card.findViewById<TextView>(R.id.group_sub).text = when {
                !configured -> "未连接 · 配好密钥即可选"
                current -> "当前使用 · ${chatSelectedModel()?.let { chatModelName(id, it) } ?: ""}".trim()
                else -> "$enabledCount 个可选模型 · 点选进入"
            }
            card.contentDescription = "$name 分组"
            tapOnly(card) { showModelPickerDialog(id, name) }
            addFlowCard(list, card)
        }
    }

    /** 回包上的真实抓取时间（UTC）换成本地时刻：页面上写的是"什么时候抓的"，不再是"刚刚更新"这种无法核对的话。 */
    private fun quotaStampText(updatedAt: String, note: String, count: Int): String {
        val base = "$count 家服务"
        if (updatedAt.isBlank()) return if (note.isBlank()) base else "$note · $base"
        val t = try {
            val src = java.text.SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss'Z'", java.util.Locale.US)
            src.timeZone = java.util.TimeZone.getTimeZone("UTC")
            src.parse(updatedAt)
        } catch (e: Exception) { null } ?: return if (note.isBlank()) base else "$note · $base"
        val local = java.text.SimpleDateFormat("HH:mm:ss", java.util.Locale.getDefault()).format(t)
        val age = (System.currentTimeMillis() - t.time) / 1000
        val stamp = if (age < 30) "刚刚抓取 · $local" else if (age < 300) "半分钟内抓取 · $local" else "抓取于 $local（点右上刷新重取）"
        val text = if (note.isBlank()) "$stamp · $base" else "$note · $stamp"
        return text
    }

    private var quotaLoadSerial = 0L
    private var quotaLoading = false
    // 进额度页时一次性摆出四张骨架卡；按到账顺序填真数据。
    // 旧实现整页发 latch 等三屏齐才回包，最慢的一家把其他已到的卡也卡住一起闪——把 list 整个 removeAllViews 再渲染。
    // 现在每家一回包 paintQuotaRow 单独刷新那一卡的余额部分，其他卡的骨架呼吸不被中断。
    private val quotaRowMap = HashMap<String, View>()    // id → row 视图（用于单卡重渲染，不动其他卡）
    private var quotaProvidersPending = 0                 // 还在等回包的供应商数；减到 0 才释放 quotaLoading
    private var quotaUpdatedAt: String = ""               // 第一家回包时的 ISO 时间，stampText 锚定
    private var quotaMsgOverridden = false                // 错误信息已写出后，回包再回也盖不过
    // 各家密钥与元衡网页账号（含 OpenCode Go，deepseek 只发 key 不做卡）：首次进额度页向守护取一次，只留在内存，
    // 之后每一发读取都由手机自己直连供应商——守护不再有额度缓存，也没有任何定时预取。
    @Volatile private var quotaCreds: JSONObject? = null
    // 模型清单（守护侧模型库，也就是现有 Harness 配置的整理结果）：进页面后台取一次留内存。
    // 它不来自供应商上游，所以卡片名与模型弹窗都用它，也不为它打加载态。
    @Volatile private var modelsConfig: JSONObject? = null

    /** 模型清单只在守护侧配置里，读它是本地操作：进页面后台取一次，失败就沿用上次的。 */
    private fun loadChatModelList(onReady: (() -> Unit)? = null) {
        request("GET", "/api/v1/models") { body, error ->
            if (error != null || body == null) { runOnUiThread { onReady?.invoke() }; return@request }
            val parsed = try { JSONObject(body) } catch (e: Exception) { null }
            if (parsed?.optJSONArray("providers") != null) modelsConfig = parsed
            runOnUiThread {
                ensureChatModelSelection()   // 选择永远落在清单里真实存在的模型上
                paintModelEntry()            // 首页模型长条：模型名 + 分组
                refreshBalanceCard()         // 分组名与归属要等清单才定得准
                onReady?.invoke()
            }
        }
    }

    /** 卡片与弹窗上的供应商名字取配置里的（displayName 那类），配置里没有才退回额度回包的名字。 */
    private fun configuredProviderName(quotaId: String, fallback: String): String {
        val groups = modelsConfig?.optJSONArray("providers") ?: return fallback
        val target = modelProviderId(quotaId)
        for (i in 0 until groups.length()) {
            val group = groups.getJSONObject(i)
            if (group.optString("id") == target) return group.optString("name").ifBlank { fallback }
        }
        return fallback
    }

    /** 这家供应商在配置里的模型清单；还没取到返回 null（与"配置里没有模型"的空数组区分开）。 */
    private fun configuredModels(quotaId: String): JSONArray? {
        val groups = modelsConfig?.optJSONArray("providers") ?: return null
        val target = modelProviderId(quotaId)
        for (i in 0 until groups.length()) {
            val group = groups.getJSONObject(i)
            if (group.optString("id") == target) return group.optJSONArray("models")
        }
        return null
    }

    /** 分组自身（取 configured 等字段）：OpenCode Go 未连接时弹窗要如实说明。 */
    private fun configuredProvider(quotaId: String): JSONObject? {
        val groups = modelsConfig?.optJSONArray("providers") ?: return null
        val target = modelProviderId(quotaId)
        for (i in 0 until groups.length()) {
            val group = groups.getJSONObject(i)
            if (group.optString("id") == target) return group
        }
        return null
    }

    /** 「模型」页唯一取数入口：进页面第一帧打一次、点刷新再打一次，不轮询、不读缓存。
     *
     * 旧版：整页 latch 等三屏齐才回包，已到的供应商也要陪最慢的一家一起等；UI 是「一张跨整行的加载卡」
     * 占满直到全齐——视觉与真并发相反（其实早就一家一家回，只是 UI 不显示）。
     *
     * 新版：四张卡同时摆出来，每张骨架呼吸态；fetchEach 每回包一家就 paintQuotaRow 单卡填数，
     * 全到齐才释放 loading。形态 = 真正并发。错误凭证/读不到就拉绝对不要任何全局卡。 */
    private fun loadQuotaInto(root: View) {
        if (quotaLoading) {                 // 直连最慢要 20 多秒，连点只会叠请求，不放行
            // 已经在拉：本次下拉手势立刻收，不许把刷新态挂到 30 秒兜底才消失
            root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh)?.finishRefresh()
            return
        }
        val list = root.findViewById<ViewGroup>(R.id.tokenhub_list)
        val msg = root.findViewById<TextView>(R.id.tokenhub_message)
        val refresh = root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh)
        val serial = ++quotaLoadSerial
        quotaLoading = true
        refresh.isEnabled = false
        loadChatModelList()               // 配置清单不等额度：额度照旧直连各家，这里只把名字与模型备好
        msg.text = "正在读取供应商额度…"
        applyCardFlow(list, 260, 4)       // 平板一行四列，四张卡正好排满；手机列数为 1，照旧上下排
        list.removeAllViews()
        quotaRowMap.clear()
        // 四张卡全部摆出来 + 骨架呼吸态：先到先展示，进度一眼能看
        for (id in arrayOf("tokenhub", "bai", "meta", "opencode-go")) addQuotaRowSkeleton(list, id)
        quotaProvidersPending = quotaRowMap.size
        quotaUpdatedAt = ""
        quotaMsgOverridden = false
        val finish: () -> Unit = {
            quotaLoading = false
            refresh.finishRefresh()
            refresh.isEnabled = true
        }
        val onOne: (JSONObject) -> Unit = { p -> runOnUiThread {
            if (serial != quotaLoadSerial) return@runOnUiThread
            paintQuotaRow(root, list, msg, p)
            quotaProvidersPending -= 1
            // 计数在 paint 里是"减之前"算的，全到齐时会少报一家；减完再覆写一次真实家数
            if (!quotaMsgOverridden && quotaUpdatedAt.isNotEmpty())
                msg.text = quotaStampText(quotaUpdatedAt, "", quotaRowMap.size - quotaProvidersPending)
            if (quotaProvidersPending <= 0) finish()
        } }
        val onAll: (Boolean) -> Unit = { _ -> runOnUiThread {
            if (serial != quotaLoadSerial) return@runOnUiThread
            // latch 超时回包（剩余家停在骨架）：主动给它们发「读取超时」标记
            for ((id, row) in quotaRowMap) {
                if (row.findViewById<View>(R.id.quota_skeleton)?.visibility != View.VISIBLE) continue
                val pending = JSONObject().put("id", id).put("name", id).put("ok", false)
                    .put("message", "读取超时")
                paintQuotaRow(root, list, msg, pending)
            }
            if (quotaProvidersPending > 0) quotaProvidersPending = 0
            finish()
        } }
        val goDirect = { QuotaDirect.fetchEach(quotaCreds ?: JSONObject(), onOne, onAll) }
        val credsFailed: (String) -> Unit = { why -> runOnUiThread {
            if (serial != quotaLoadSerial) return@runOnUiThread
            list.removeAllViews(); quotaRowMap.clear()
            msg.text = why; quotaMsgOverridden = true
            finish()
        } }
        if (quotaCreds != null) {
            goDirect()
            return
        }
        // 密钥还没拿到（App 冷启动后第一次进这个页面）：先向守护要一次，再直连。
        request("GET", "/api/v1/providers/credentials") { body, error ->
            if (error != null || body == null) { credsFailed("拿不到额度密钥（守护未响应）：${error ?: "无响应"}"); return@request }
            quotaCreds = try { JSONObject(body) } catch (e: Exception) { null }
            if (quotaCreds == null) credsFailed("额度密钥回包解析失败") else goDirect()
        }
    }

    private fun modelProviderId(provider: String): String = when (provider) {
        "tokenhub" -> "tokenhub-gpt"
        "deepseek" -> "deepseek-official"
        else -> provider
    }

    // ---- 聊天页模型：数据源＝守护模型库（GET /api/v1/models）----
    // 2026-11-02 用户定：聊天页左上角的模型切换按钮与弹窗撤掉，改由工具页的「模型」页选择；
    // 选中项记在本地，聊天页发送时直接带上；首页的模型入口长条展示当前模型与分组。
    // 2026-10-30 定：不再有「默认/跟随默认」这一档——选哪个模型就是哪个模型，清单与模型库一致。
    private val chatModelPrefs by lazy { getSharedPreferences("chat_model", MODE_PRIVATE) }

    private fun chatSelectedProvider(): String? =
        chatModelPrefs.getString("provider", null)?.takeIf { it.isNotBlank() }
    private fun chatSelectedModel(): String? =
        chatModelPrefs.getString("model", null)?.takeIf { it.isNotBlank() }

    /** 当前聊天模型是不是免费档（2026-11-08 定案）：OpenCode 通道免费档只认 id 的 -free 后缀，
     *  Free 分组（provider=opencode-free）选出来的也必然带该后缀；其余不判免费、不猜。 */
    private fun isFreeChatModel(): Boolean {
        val m = chatSelectedModel() ?: return false
        return m.endsWith("-free") || chatSelectedProvider() == "opencode-free"
    }

    /** 模型库里的启用模型：[(供应商 id, 模型对象)]，分组与顺序跟模型库一致。 */
    private fun chatEnabledModels(): List<Pair<String, JSONObject>> {
        val groups = modelsConfig?.optJSONArray("providers") ?: return emptyList()
        val out = ArrayList<Pair<String, JSONObject>>()
        for (i in 0 until groups.length()) {
            val g = groups.optJSONObject(i) ?: continue
            val pid = g.optString("id")
            val ms = g.optJSONArray("models") ?: continue
            for (j in 0 until ms.length()) {
                val m = ms.optJSONObject(j) ?: continue
                if (m.optBoolean("enabled")) out.add(pid to m)
            }
        }
        return out
    }

    /** 模型库里某个模型的显示名；不在库里（已关/已删）返回 null。 */
    private fun chatModelName(provider: String, modelId: String): String? {
        for ((pid, m) in chatEnabledModels())
            if (pid == provider && m.optString("id") == modelId) return m.optString("name").ifBlank { modelId }
        return null
    }

    /** 模型库给的默认（Bridge 当前默认模型翻成库口径）：没有有效选择时用它顶上。 */
    private fun chatDefaultModel(): Pair<String, String>? {
        val d = modelsConfig?.optJSONObject("default") ?: return null
        val p = d.optString("provider").takeIf { it.isNotBlank() } ?: return null
        val m = d.optString("model").takeIf { it.isNotBlank() } ?: return null
        return p to m
    }

    /** 保证"当前选择"永远是一个真实存在的模型：旧选择不在库里就换成默认/第一个可用模型。 */
    private fun ensureChatModelSelection() {
        val p = chatSelectedProvider()
        val m = chatSelectedModel()
        if (p != null && m != null && chatModelName(p, m) != null) return
        val def = chatDefaultModel()
        val pick = if (def != null && chatModelName(def.first, def.second) != null) def
        else chatEnabledModels().firstOrNull()?.let { it.first to it.second.optString("id") }
        if (pick != null) {
            chatModelPrefs.edit().putString("provider", pick.first).putString("model", pick.second).apply()
            syncModelToGuard(pick.first, pick.second)
        }
    }

    /** 把当前选择推给守护（POST /api/v1/bridge/model）：提炼等定时任务跟着它执行。失败不提示，聊天请求会顺手补记。 */
    private fun syncModelToGuard(provider: String, modelId: String) {
        val body = JSONObject().put("provider", provider).put("model", modelId).toString()
        request("POST", "/api/v1/bridge/model", body) { _, _ -> }
    }

    /** 选中一个模型：写本地偏好，聊天页下一发请求直接用它；首页长条与模型弹窗同步重绘。 */
    private fun selectChatModel(provider: String, modelId: String) {
        chatModelPrefs.edit().putString("provider", provider).putString("model", modelId).apply()
        syncModelToGuard(provider, modelId)
        paintModelEntry()
        refreshBalanceCard()   // 换分组：余额卡跟着换成新一家的形态
        // 模型页分组卡的「当前使用 · X」与亮底要跟着这次选择立即变色，不能等下一次进页面重取
        //（2026-11-09 用户报：选完模型分组上的已选择还是旧的那家）
        modelsPage?.findViewById<ViewGroup>(R.id.models_list)?.let { paintModelGroups(it) }
        val label = chatModelName(provider, modelId) ?: modelId
        iconlessToast("已选择 $label",Toast.LENGTH_SHORT)
    }

    /** 首页 Mac 指标下方的模型长条：只报当前模型名与分组；清单没到就如实显示读取中。
     *  2026-11-04 方案A：长条已并入核心坞，这里只当数据源；名字变了顺带刷新坞里的模型格。 */
    private fun paintModelEntry() {
        paintModelEntryContent()
        refreshCoreTools()
    }

    private fun paintModelEntryContent() {
        val entry = modelEntry ?: return
        val name = entry.findViewById<TextView>(R.id.model_entry_name)
        val group = entry.findViewById<TextView>(R.id.model_entry_group)
        if (modelsConfig == null) {
            name.text = "读取中…"
            name.setTextColor(getColor(R.color.muted))
            group.text = "模型 · 读取清单"
            entry.contentDescription = "选择模型 · 读取清单"
            return
        }
        ensureChatModelSelection()
        val p = chatSelectedProvider()
        val m = chatSelectedModel()
        if (p == null || m == null) {
            name.text = "未选择"
            name.setTextColor(getColor(R.color.muted))
            group.text = "模型 · 点按选择"
            entry.contentDescription = "选择模型 · 未选择"
            return
        }
        val modelName = chatModelName(p, m)
        if (modelName == null) {
            name.text = "未选择"
            name.setTextColor(getColor(R.color.muted))
            group.text = "模型 · 点按选择"
            entry.contentDescription = "选择模型 · 未选择"
            return
        }
        name.text = modelName
        name.setTextColor(getColor(R.color.white))
        val groupName = configuredProviderName(p, p)
        group.text = "模型 · $groupName 分组"
        entry.contentDescription = "选择模型 · 当前 $modelName · $groupName 分组"
    }

    /** 模型弹窗：只列这家、名字用配置里的。清单是本地读，没有加载态。 */
    private fun showModelPickerDialog(provider: String, providerName: String) {
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20), dp(4), dp(20), dp(8))
        }
        val dialog = AlertDialog.Builder(this, R.style.AppDialog)
            .setTitle("$providerName · 模型")
            .setView(box)
            .setNegativeButton("关闭", null)
            .create()
        dialog.setOnShowListener {
            dialog.window?.setBackgroundDrawableResource(R.drawable.bg_dialog)
            dialog.getButton(AlertDialog.BUTTON_NEGATIVE)?.apply {
                setTextColor(getColor(R.color.accent))
                isAllCaps = false
            }
            loadPickerModelsForProvider(provider, box, dialog)
        }
        dialog.show()
    }

    private fun loadPickerModelsForProvider(provider: String, box: LinearLayout, dialog: Dialog? = null) {
        box.removeAllViews()
        val cached = configuredModels(provider)
        if (cached != null) { paintPickerModels(provider, box, cached); return }
        // 冷启动后清单可能还没回来：补取一次（仍是本地读守护），期间不留加载占位。
        request("GET", "/api/v1/models") { body, error -> runOnUiThread {
            if (dialog?.isShowing == false) return@runOnUiThread
            val parsed = try { JSONObject(body ?: "") } catch (e: Exception) { null }
            box.removeAllViews()
            if (error != null || parsed?.optJSONArray("providers") == null) {
                box.addView(TextView(this).apply {
                    text = "读不到模型清单：${error ?: "回包异常"}"
                    setTextColor(getColor(R.color.muted_dim)); textSize = 12f; setPadding(0, dp(10), 0, dp(10))
                })
                return@runOnUiThread
            }
            modelsConfig = parsed
            paintModelEntry()
            paintPickerModels(provider, box, configuredModels(provider) ?: JSONArray())
        } }
    }

    /** 模型行：不再给开关，点一行即选中（2026-11-02 用户定）；只列库里启用的模型，关掉的不可能被聊天用。 */
    private fun paintPickerModels(provider: String, box: LinearLayout, models: JSONArray) {
        val modelProvider = modelProviderId(provider)
        box.removeAllViews()   // 选中后原地重绘这份清单，不留旧行
        val enabled = (0 until models.length()).mapNotNull { models.optJSONObject(it) }
            .filter { it.optBoolean("enabled") }
        if (enabled.isEmpty()) {
            // 分组未连接（如未配 OpenCode Go 密钥）与"库里全关掉"要分开说，不把连接问题说成没模型
            val connected = configuredProvider(provider)?.optBoolean("configured", true) ?: true
            box.addView(TextView(this).apply {
                text = if (!connected) "这条分组未连接：配好密钥后模型才可选" else "这家没有可选模型"
                setTextColor(getColor(R.color.muted_dim)); textSize = 12f; setPadding(0, dp(10), 0, dp(10))
            })
            return
        }
        box.addView(TextView(this).apply {
            text = "可选模型 · ${enabled.size} 个 · 点选即用于聊天"
            setTextColor(getColor(R.color.muted)); textSize = 11f
        })
        // OpenCode Go 分组（source=opengo）不显示那句英文用途说明：模型多、说明长，用户定（2026-11-06）；
        // 模型库分组照旧显示 description。
        val opengoGroup = configuredProvider(provider)?.optString("source") == "opengo"
        for (item in enabled) {
            val mid = item.optString("id")
            if (mid.isBlank()) continue
            val label = item.optString("name").ifBlank { mid }
            val picked = chatSelectedProvider() == modelProvider && chatSelectedModel() == mid
            val option = LayoutInflater.from(this).inflate(R.layout.view_model_option, box, false)
            option.isSelected = picked
            option.findViewById<View>(R.id.model_option_rail).visibility =
                if (picked) View.VISIBLE else View.GONE
            option.findViewById<TextView>(R.id.model_option_name).apply {
                text = label
                setTextColor(getColor(if (picked) R.color.accent_hi else R.color.white))
            }
            // 2026-11-04 改版：未选中时右侧显示一句用途说明，选中时换成勾选圆图标
            option.findViewById<TextView>(R.id.model_option_desc).apply {
                val desc = item.optString("description")
                text = desc
                visibility = if (picked || opengoGroup || desc.isBlank()) View.GONE else View.VISIBLE
            }
            // 计费标注：只标上游清单实际带回 pricing 的模型，没有就整行留空，绝不按名字猜价
            option.findViewById<TextView>(R.id.model_option_price).apply {
                val t = modelPriceText(item)
                text = t
                visibility = if (t.isBlank()) View.GONE else View.VISIBLE
            }
            option.findViewById<ImageView>(R.id.model_option_mark).apply {
                visibility = if (picked) View.VISIBLE else View.GONE
                setImageTintList(android.content.res.ColorStateList.valueOf(getColor(R.color.accent_hi)))
            }
            option.contentDescription = (if (picked) "已选模型 " else "选择模型 ") + label
            pressScale(option)
            option.setOnClickListener {
                selectChatModel(modelProvider, mid)
                paintPickerModels(provider, box, models)
            }
            box.addView(option)
        }
    }

    /**
      * 模型行上的计费标注：数据源是守护 /api/v1/models 透出的上游 cost（pricing 字段，USD / 百万 token）。
      * 只显示「输入-输出」两个数（如 0.15-0.6，横线不是斜杠，用户定 2026-11-06），不带单位与文字；
      * 上游没给价格的模型返回空串，那一行不出现。
      */
    private fun modelPriceText(item: JSONObject): String {
        val pr = item.optJSONObject("pricing") ?: return ""
        val i = if (pr.has("inputPerMillion")) pr.optDouble("inputPerMillion", -1.0) else -1.0
        val o = if (pr.has("outputPerMillion")) pr.optDouble("outputPerMillion", -1.0) else -1.0
        if (i < 0 && o < 0) return ""
        fun money(v: Double): String = if (v == v.toLong().toDouble()) "${v.toLong()}" else "$v"
        return if (i >= 0 && o >= 0) "${money(i)}-${money(o)}"
        else if (i >= 0) "${money(i)}-"
        else "-${money(o)}"
    }

    /** 四家结果渲染：字段口径与守护旧回包完全一致，只是数据源换成手机直连，这段不用动。 */
    /**
     * 骨架卡：进额度页即把四张占位卡都摆出来，名字走配置（已就绪），余额区是呼吸态；
     * paintQuotaRow 拿到真值就单卡替换。其他家还在等时，本卡已可展示。
     */
    private fun addQuotaRowSkeleton(list: ViewGroup, id: String) {
        val row = LayoutInflater.from(this).inflate(R.layout.tokenhub_quota_row, list, false)
        // 名字以配置为准（与真卡命名同口径）：配置没回来用 id 兜底，至少不空
        val name = configuredProviderName(id, id)
        row.findViewById<TextView>(R.id.quota_name).text = name
        val pill = row.findViewById<TextView>(R.id.quota_pill)
        pill.text = "读取中…"
        pill.setTextColor(getColor(R.color.muted))
        pill.setBackgroundResource(R.drawable.pill_soft_muted)
        // 余额/套餐块先全隐：骨架块显示对应唯一的呼吸态
        row.findViewById<View>(R.id.quota_balance_block).visibility = View.GONE
        row.findViewById<View>(R.id.quota_token_block).visibility = View.GONE
        row.findViewById<View>(R.id.quota_skeleton).visibility = View.VISIBLE
        val model = row.findViewById<TextView>(R.id.quota_model)
        // b.ai / Meta 只报余额，不再重复一行「余额 / 控制台余额」小字（2026-11-02 用户定）
        model.visibility = if (id == "bai" || id == "meta") View.GONE else View.VISIBLE
        if (model.visibility == View.VISIBLE) model.text = "套餐额度"
        // 余额页只报额度，不弹模型选择（2026-11-05 拆分：选模型走「模型」页）
        addFlowCard(list, row)
        quotaRowMap[id] = row
    }

    /**
     * 单卡填数：找到 row 后只更新那一行的字段，不动其他卡；其他三家继续呼吸骨架。
     * 第一家回包时把 stampText 锚定到它的时间，避免用 latch 整组的 timeout 模糊时间。
     */
    private fun paintQuotaRow(root: View, list: ViewGroup, msg: TextView, p: JSONObject) {
        try {
            val id = p.optString("id"); val ok = p.optBoolean("ok")
            val row = quotaRowMap[id] ?: return
            val skeleton = row.findViewById<View>(R.id.quota_skeleton)
            val balance = row.findViewById<View>(R.id.quota_balance_block)
            val token = row.findViewById<View>(R.id.quota_token_block)
            // 名字以配置为准：配置没回就用回包里的（与旧版一致）
            val name = configuredProviderName(id, p.optString("name", id))
            row.findViewById<TextView>(R.id.quota_name).text = name
            val pill = row.findViewById<TextView>(R.id.quota_pill)
            val unproxied = !ok && p.optBoolean("proxyUnavailable")
            pill.text = if (ok) "正常" else if (unproxied) "未代理" else "不可用"
            pill.setTextColor(getColor(if (ok) R.color.green else if (unproxied) R.color.amber else R.color.red))
            pill.setBackgroundResource(if (ok) R.drawable.pill_soft_green else if (unproxied) R.drawable.pill_soft_gold else if (!ok) R.drawable.pill_soft_red else R.drawable.pill_soft_muted)
            fun fmt(n: Long): String = java.text.DecimalFormat("#,###").format(n)
            val model = row.findViewById<TextView>(R.id.quota_model)
            // b.ai / Meta 的额度标题下不再显示「余额 / 控制台余额」这排小字
            model.visibility = if (id == "bai" || id == "meta") View.GONE else View.VISIBLE
            val numbers = row.findViewById<TextView>(R.id.quota_numbers)
            val expire = row.findViewById<TextView>(R.id.quota_expire)
            val tokenExpire = row.findViewById<TextView>(R.id.quota_week_expire)
            // 骨架先收：拿到真值无论成功失败都收，呼吸停
            skeleton.visibility = View.GONE
            if (id == "meta") {
                balance.visibility = View.VISIBLE; token.visibility = View.GONE
                if (ok && p.has("quota") && !p.isNull("quota")) {
                    val q = p.optLong("quota"); numbers.text = "¥${String.format("%.2f", p.optDouble("cny", 0.0))}"
                    expire.text = "${fmt(q)} 点 · 调用 ${fmt(p.optLong("requestCount"))} 次"
                } else { numbers.text = "--"; expire.text = p.optString("message", "余额读取失败") }
            } else if (id == "bai") {
                balance.visibility = View.VISIBLE; token.visibility = View.GONE
                val baiBar = row.findViewById<ProgressBar>(R.id.quota_bai_balance_bar)
                val baiRatio = row.findViewById<TextView>(R.id.quota_bai_balance_ratio)
                if (ok && p.has("credits") && !p.isNull("credits")) {
                    val c = p.optLong("credits").coerceAtLeast(0)
                    // 进度条基准＝首充实付那笔：¥75.10 按正常汇率＝10,000,000 Credits（首月赠送的 1.5 倍不计入）
                    val total = 10_000_000L
                    numbers.text = "余额 ¥${String.format("%.2f", baiRmb(c))}"
                    row.findViewById<TextView>(R.id.quota_bai_total).text = "总额 ¥${String.format("%.2f", baiRmb(total))}"
                        baiBar.visibility = View.VISIBLE; baiBar.progress = (c * 100 / total).toInt().coerceIn(0, 100)
                    baiRatio.visibility = View.VISIBLE; baiRatio.text = "总消耗 ¥${String.format("%.2f", baiRmb((total - c).coerceAtLeast(0)))}"
                    expire.visibility = View.GONE
                } else { numbers.text = "余额 --"; row.findViewById<TextView>(R.id.quota_bai_total).text = "总额 --"; expire.visibility = View.GONE; baiBar.visibility = View.GONE; baiRatio.visibility = View.GONE }
            } else if (id == "opencode-go") {
                // OpenCode Go 是订阅制：上游只给三个周期的已用百分比与重置时间，没有"余额"这个数
                balance.visibility = View.GONE; token.visibility = View.VISIBLE
                val r = row.findViewById<TextView>(R.id.quota_remaining); val ratio = row.findViewById<TextView>(R.id.quota_ratio); val bar = row.findViewById<ProgressBar>(R.id.quota_total_bar)
                val wv = row.findViewById<TextView>(R.id.quota_week_value); val wb = row.findViewById<ProgressBar>(R.id.quota_week_bar); val wr = row.findViewById<TextView>(R.id.quota_week_ratio)
                val monthExpire = row.findViewById<TextView>(R.id.quota_month_expire)
                val bars = row.findViewById<View>(R.id.quota_bars)
                val rv = row.findViewById<TextView>(R.id.quota_rolling_value); val rb = row.findViewById<ProgressBar>(R.id.quota_rolling_bar); val rr = row.findViewById<TextView>(R.id.quota_rolling_reset)
                // resetsAt 是 UTC ISO 串，换成手机本地时刻；解析不动就截原始串兜底，不猜
                fun cycle(o: JSONObject): Pair<Int?, String> {
                    val pct = if (o.has("percent")) o.optInt("percent").coerceIn(0, 100) else null
                    val iso = o.optString("resetsAt")
                    val reset = if (iso.isBlank()) "" else try {
                        val src = java.text.SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss.SSS'Z'", java.util.Locale.US)
                        src.timeZone = java.util.TimeZone.getTimeZone("UTC")
                        java.text.SimpleDateFormat("MM-dd HH:mm", java.util.Locale.getDefault()).format(src.parse(iso))
                    } catch (e: Exception) { iso.take(10) }
                    return pct to reset
                }
                val (mo, moReset) = cycle(p.optJSONObject("monthly") ?: JSONObject())
                val (we, weReset) = cycle(p.optJSONObject("weekly") ?: JSONObject())
                val (ro, roReset) = cycle(p.optJSONObject("rolling") ?: JSONObject())
                model.text = "Go 订阅 · 百分比为已用量"
                if (ok && (mo != null || we != null)) {
                    r.text = if (mo != null) "$mo% 已用" else "--"; bar.progress = mo ?: 0
                    ratio.text = if (mo != null) "${100 - mo}% 剩余" else "--"
                    monthExpire.text = if (moReset.isNotBlank()) "月重置 · $moReset" else "月重置 · --"
                    wv.text = if (we != null) "$we% 已用" else "--"; wb.progress = we ?: 0
                    wr.text = if (we != null) "${100 - we}% 剩余" else "--"
                    tokenExpire.text = if (weReset.isNotBlank()) "周重置 · $weReset" else "周重置 · --"
                    if (ro != null) {
                        bars.visibility = View.VISIBLE
                        rv.text = "滚动窗口 $ro% 已用"; rb.progress = ro
                        rr.text = if (roReset.isNotBlank()) "重置 · $roReset" else "重置 · --"
                    } else bars.visibility = View.GONE
                } else {
                    r.text = "--"; wv.text = "--"; bar.progress = 0; wb.progress = 0
                    ratio.text = "--"; wr.text = "--"
                    tokenExpire.text = ""; monthExpire.text = p.optString("message", "用量读取失败")
                    bars.visibility = View.GONE
                }
            } else {
                balance.visibility = View.GONE; token.visibility = View.VISIBLE
                val a = p.optJSONArray("packages")
                val r = row.findViewById<TextView>(R.id.quota_remaining); val ratio = row.findViewById<TextView>(R.id.quota_ratio); val bar = row.findViewById<ProgressBar>(R.id.quota_total_bar); val wv = row.findViewById<TextView>(R.id.quota_week_value); val wb = row.findViewById<ProgressBar>(R.id.quota_week_bar); val wr = row.findViewById<TextView>(R.id.quota_week_ratio)
                val pkg = if (ok && a != null) (0 until a.length()).map { a.getJSONObject(it) }.firstOrNull { it.optString("status") == "active" } else null
                model.text = if (pkg == null) "套餐额度" else ((pkg.optString("plan_display_name").ifBlank { pkg.optJSONArray("supported_models")?.optString(0) ?: "" }).ifBlank { "套餐" } + " · 请求额度")
                if (pkg != null) {
                    val total = pkg.optLong("total_quota").coerceAtLeast(0); val left = pkg.optLong("remaining_quota").coerceIn(0, total); val used = total - left; val wl = maxOf(pkg.optLong("weekly_limit"), pkg.optLong("wall_week_limit")); val wu = if (pkg.has("used_weekly")) pkg.optLong("used_weekly") else pkg.optLong("used_week")
                    r.text = "${fmt(used)} / ${fmt(total)}"; ratio.text = if (total > 0) "${String.format("%.1f", used * 100.0 / total)}% 已用" else "--"; bar.progress = if (total > 0) (used * 100 / total).toInt().coerceIn(0, 100) else 0
                    if (wl > 0) { wv.text = "${fmt(wu.coerceIn(0, wl))} / ${fmt(wl)}"; wb.progress = (wu * 100 / wl).toInt().coerceIn(0, 100); wr.text = "${String.format("%.1f", (wl - wu.coerceIn(0, wl)) * 100.0 / wl)}% 剩余" } else { wv.text = "暂无上限"; wb.progress = 0; wr.text = "--" }
                    tokenExpire.text = "周截止 · ${pkg.optLong("weekly_reset_after_hours")} 小时后"
                    val totalExpire = row.findViewById<TextView>(R.id.quota_month_expire); totalExpire.text = "月截止 · ${pkg.optString("absolute_expire_at", "--").take(10)}"
                } else { r.text = "--"; ratio.text = "暂无有效套餐"; tokenExpire.text = p.optString("message", "额度读取失败") }
            }
            // stampText：第一家回包时间作锚，后续每家 paint 时刷新
            if (quotaUpdatedAt.isEmpty()) quotaUpdatedAt = java.text.SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss'Z'", java.util.Locale.US).apply { timeZone = java.util.TimeZone.getTimeZone("UTC") }.format(java.util.Date())
            if (!quotaMsgOverridden) {
                msg.text = quotaStampText(quotaUpdatedAt, "", quotaRowMap.size - quotaProvidersPending)
            }
        } catch (e: Exception) { /* 单卡失败不影响其他家 */ }
    }

    /** b.ai 的 Credits → 人民币：官方 1 USD = 1,000,000 Credits（首充 1.5 倍是首月优惠，不算汇率），
     *  按实际汇率 ¥7.51 / $1 折算。 */
    private fun baiRmb(credits: Long): Double = credits / 1_000_000.0 * 7.51

    // ---- 首页「余额」卡（2026-11-06 用户定）：只报正在使用分组的额度，形态随分组：
    //      OpenCode Go 三条（滚动/周/月），TokenHub 两条（周/总），b.ai·元衡一行余额。
    //      右上角分组名取代时间；点整卡进「余额」页看全部供应商。直连只拉正在用的一家。 ----
    private var balanceCard: View? = null
    private var balanceBody: LinearLayout? = null
    private var balanceGroup: TextView? = null
    private var balanceSerial = 0
    private var balanceLoading = false
    /** 正在直连的是哪一家：换分组时不能被"在飞"这条短路误吞（不同家要各读各的） */
    private var balanceLoadingQid: String? = null
    /** 下拉撞上"在飞"的那次读时，挂起的强制重读（等在飞那次落地后再补读一遍） */
    private var balanceForceQueue = false
    private var balanceForceQueueQid: String? = null
    private var balanceForceQueueDone: (() -> Unit)? = null
    private var balanceShownProvider: String? = null

    private fun setupBalanceCard(root: View) {
        balanceCard = root.findViewById(R.id.balance_card)
        balanceBody = root.findViewById(R.id.balance_body)
        balanceGroup = root.findViewById(R.id.balance_group)
        balanceCard?.let { pressScale(it); it.setOnClickListener { openBalancePage() } }
        refreshBalanceCard()
    }

    /** 模型分组的额度归属：opengo-* 三家共享 OpenCode Go 订阅；deepseek 官方没有额度卡。 */
    private fun quotaIdOfModelProvider(pid: String?): String? = when {
        pid == null || pid.isBlank() -> null
        pid.startsWith("opengo-") -> "opencode-go"
        pid == "tokenhub-gpt" -> "tokenhub"
        pid == "deepseek-official" -> "deepseek"
        else -> pid
    }

    private fun modelProviderDisplayName(pid: String): String {
        val groups = modelsConfig?.optJSONArray("providers")
        if (groups != null) for (i in 0 until groups.length()) {
            val g = groups.optJSONObject(i) ?: continue
            if (g.optString("id") == pid) return g.optString("name").ifBlank { pid }
        }
        return pid
    }

    private fun refreshBalanceCard(force: Boolean = false, onDone: (() -> Unit)? = null) {
        // onDone 只许触发一次：等外部的"刷新收尾"计数不被重复回调带偏
        var doneCalled = false
        val done = { if (!doneCalled) { doneCalled = true; onDone?.invoke() } }
        val body = balanceBody ?: run { done(); return }
        val pid = (chatSelectedProvider() ?: chatDefaultModel()?.first)?.takeIf { it.isNotBlank() }
        balanceGroup?.text = pid?.let { modelProviderDisplayName(it) } ?: "未选择"
        val qid = quotaIdOfModelProvider(pid)
        balanceCard?.clearAnimation()
        if (pid != null && isFreeChatModel()) {
            // 2026-11-08 用户定案：免费档没有额度口径——不进各家余额数据流
            // （走 QuotaDirect 会回「没有这家的额度口径」），卡面只标「免费」两个字。
            balanceShownProvider = null
            body.removeAllViews()
            body.addView(balanceNote("免费"))
            body.tag = "ok"
            done()
            return
        }
        when {
            pid == null -> {
                balanceShownProvider = null
                body.removeAllViews()
                body.addView(balanceNote(if (modelsConfig == null) "读取中…" else "还没选好模型分组"), 0)
                done()
            }
            qid == "deepseek" -> {
                balanceShownProvider = pid
                body.removeAllViews()
                body.addView(balanceNote("这组没有额度口径"))
                done()
            }
            qid == null -> { balanceShownProvider = null; body.removeAllViews(); done() }
            // 同一家的那次直连还在飞：不叠并发请求（叠了只会多打一遍供应商接口）。
            // 但用户主动下拉（force）不能在这里短路掉——短路掉就等于下拉没触发。
            // 做法：挂一个补读，等在飞这次落地后再串一次真读，期间下拉态一直开着。
            balanceLoading && balanceLoadingQid == qid -> {
                if (force) {
                    balanceForceQueue = true
                    balanceForceQueueQid = qid
                    balanceForceQueueDone = done
                } else done()
            }
            // 同一家且已有真数：默认不重开。force=true 是"用户主动下拉"，必须真重读一遍——
            // 2026-11-12 用户报"主页额度下拉不刷新"就是卡在这条短路里。
            qid == balanceShownProvider && body.tag == "ok" && !force -> done()
            else -> startBalanceRead(qid, pid, done)
        }
    }

    /**
     * 真正发一次额度直连读。抽成独立函数是为了能"等在飞那次落地后再补一次强制重读"：
     * 下拉撞上正在飞的请求时不能并发叠一个，但也不能就此把下拉吞掉。
     */
    private fun startBalanceRead(qid: String, pid: String?, done: () -> Unit) {
            val body = balanceBody
            val serial = ++balanceSerial
            val prevShown = balanceShownProvider
            val hadData = body?.tag == "ok" && prevShown == qid
            balanceShownProvider = qid
            balanceLoadingQid = qid
            // 强制重读时保留旧值，等新回包再替换：下拉刷新不该先把卡面清空
            if (!hadData) {
                body?.removeAllViews()
                body?.addView(balanceNote("读取中…"))
                if (body != null) body.tag = null
                balanceCard?.startAnimation(android.view.animation.AnimationUtils.loadAnimation(this, R.anim.skeleton_pulse))
            } else {
                // 旧值还在，但得告诉用户正在重读——不然下拉后数值不动，像没刷新
                balanceGroup?.text = (pid?.let { modelProviderDisplayName(it) } ?: "未选择") + " · 更新中…"
                // 条形同时切成不确定态：正在重取（读回来会重建条形）
                body?.let { markBarsReloading(it) }
            }
            balanceLoading = true
            val finish: (JSONObject) -> Unit = { p -> runOnUiThread {
                if (serial == balanceSerial) {
                    balanceLoading = false
                    balanceLoadingQid = null
                    balanceCard?.clearAnimation()
                    paintBalanceCard(qid, p)
                    balanceGroup?.text = pid?.let { modelProviderDisplayName(it) } ?: "未选择"
                    // 在飞这次落地了：期间用户下拉过 → 补一次强制重读（串在后面，不并发）
                    if (balanceForceQueue) {
                        val queuedQid = balanceForceQueueQid
                        val queuedDone = balanceForceQueueDone
                        balanceForceQueue = false
                        balanceForceQueueQid = null
                        balanceForceQueueDone = null
                        if (queuedQid == qid && queuedDone != null) {
                            // 补读期间不收尾：下拉态要等这次真读完才收
                            startBalanceRead(qid, pid, queuedDone)
                            return@runOnUiThread
                        }
                        // 分组已经换掉了：挂起的下拉没意义，直接放行收尾（别白等兜底 75 秒）
                        queuedDone?.invoke()
                    }
                }
                done()
            } }
            val goDirect = {
                QuotaDirect.fetchOne(qid, quotaCreds ?: JSONObject()) { p -> finish(p) }
            }
            if (quotaCreds != null) goDirect()
            else request("GET", "/api/v1/providers/credentials") { credsBody, err -> runOnUiThread {
                if (serial != balanceSerial) { done(); return@runOnUiThread }
                if (err != null || credsBody == null) {
                    balanceLoading = false; balanceLoadingQid = null; balanceCard?.clearAnimation()
                    body?.removeAllViews(); body?.addView(balanceNote("额度密钥没拿到", red = true))
                    balanceGroup?.text = pid?.let { modelProviderDisplayName(it) } ?: "未选择"
                    done(); return@runOnUiThread
                }
                quotaCreds = try { JSONObject(credsBody) } catch (e: Exception) { null }
                if (quotaCreds == null) {
                    balanceLoading = false; balanceLoadingQid = null; balanceCard?.clearAnimation()
                    body?.removeAllViews(); body?.addView(balanceNote("额度密钥解析失败", red = true))
                    balanceGroup?.text = pid?.let { modelProviderDisplayName(it) } ?: "未选择"
                    done()
                } else goDirect()
            } }
    }

    /**
     * 强制重读期间，把卡里的额度条切成不确定态（转圈）：旧值保留，但用户一眼能看出正在重取。
     * 读回来的回包会整块重建条形，这里只需把现有条形标记一遍。
     */
    private fun markBarsReloading(root: View) {
        if (root is android.view.ViewGroup) {
            for (i in 0 until root.childCount) {
                val c = root.getChildAt(i)
                if (c is ProgressBar) c.isIndeterminate = true
                else markBarsReloading(c)
            }
        }
    }

    private fun balanceNote(text: String, red: Boolean = false): TextView =
        TextView(this).apply {
            this.text = text
            textSize = 11.5f
            setTextColor(getColor(if (red) R.color.red else R.color.muted))
            if (!red) typeface = android.graphics.Typeface.MONOSPACE
            maxLines = 2
        }

    /** 一条紧凑指标行：左标签 · 中间进度条 · 右百分比（只有数字，"已用"字样不进卡）。 */
    private fun balanceBarRow(label: String, pct: Int?): View {
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { topMargin = dp(4) }
        }
        row.addView(TextView(this).apply {
            text = label; textSize = 10f; setTextColor(getColor(R.color.muted_dim))
            layoutParams = LinearLayout.LayoutParams(dp(48), LinearLayout.LayoutParams.WRAP_CONTENT)
        })
        // 顺序有讲究：先给 progressDrawable 再设 progress。
        // 反过来（先 progress 后 drawable）时，新 drawable 拿不到已设的进度层级，
        // 条形会画成空槽或满槽——看着就像"下拉了但进度条没跟着变"。
        val bar = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
            progressDrawable = resources.getDrawable(
                when { pct == null || pct < 60 -> R.drawable.progress_quota
                    pct < 85 -> R.drawable.progress_quota_amber
                    else -> R.drawable.progress_quota_red }, null)
            max = 100
            progress = pct ?: 0
        }
        // 百分比也写进无障碍描述：uiautomator dump 看得到这条，验证条形跟着刷新不用靠截图
        bar.contentDescription = "$label ${pct ?: "--"}%"
        bar.layoutParams = LinearLayout.LayoutParams(0, dp(5), 1f)
        row.addView(bar)
        row.addView(TextView(this).apply {
            text = if (pct == null) "--" else "$pct%"
            textSize = 10.5f; setTextColor(getColor(R.color.fg_soft)); setTypeface(android.graphics.Typeface.MONOSPACE, android.graphics.Typeface.BOLD)
            gravity = Gravity.END
            layoutParams = LinearLayout.LayoutParams(dp(40), LinearLayout.LayoutParams.WRAP_CONTENT).apply { marginStart = dp(8) }
        })
        return row
    }

    private fun paintBalanceCard(qid: String, p: JSONObject) {
        val body = balanceBody ?: return
        body.removeAllViews()
        val ok = p.optBoolean("ok")
        if (!ok) {
            body.addView(balanceNote(p.optString("message").ifBlank { "额度读取失败" }, red = true))
            body.tag = null
            return
        }
        fun fmt(n: Long): String = java.text.DecimalFormat("#,###").format(n)
        when (qid) {
            "opencode-go" -> {
                // 2026-11-08 用户定案：当前聊天用免费模型（Free 分组，走 Personal/OpenCode 通道）
                // 时，这家没有统计口径——卡面直接标「免费」，不再显示周/月/滚动用量。
                if (isFreeChatModel()) {
                    body.addView(balanceNote("免费"))
                    body.tag = "ok"
                } else {
                fun pctOf(key: String): Int? =
                    p.optJSONObject(key)?.takeIf { it.has("percent") }?.let { it.optInt("percent").coerceIn(0, 100) }
                body.addView(balanceBarRow("滚动窗口", pctOf("rolling")))
                body.addView(balanceBarRow("本周", pctOf("weekly")))
                body.addView(balanceBarRow("本月", pctOf("monthly")))
                }
            }
            "tokenhub" -> {
                val a = p.optJSONArray("packages")
                val pkg = if (a != null) (0 until a.length()).mapNotNull { a.optJSONObject(it) }
                    .firstOrNull { it.optString("status") == "active" } else null
                if (pkg == null) body.addView(balanceNote("暂无有效套餐"))
                else {
                    val total = pkg.optLong("total_quota").coerceAtLeast(0)
                    val used = total - pkg.optLong("remaining_quota").coerceIn(0, total)
                    val wl = maxOf(pkg.optLong("weekly_limit"), pkg.optLong("wall_week_limit"))
                    val wu = (if (pkg.has("used_weekly")) pkg.optLong("used_weekly") else pkg.optLong("used_week"))
                        .coerceIn(0, wl.coerceAtLeast(1))
                    body.addView(balanceBarRow("本周", if (wl > 0) (wu * 100 / wl).toInt().coerceIn(0, 100) else null))
                    body.addView(balanceBarRow("总额", if (total > 0) (used * 100 / total).toInt().coerceIn(0, 100) else null))
                }
            }
            "bai" -> {
                if (!p.has("credits") || p.isNull("credits")) { body.addView(balanceNote("额度字段缺失", red = true)); body.tag = null; return }
                val c = p.optLong("credits").coerceAtLeast(0)
                body.addView(TextView(this).apply {
                    text = "余额 ¥${String.format("%.2f", baiRmb(c))}"
                    textSize = 15f; setTextColor(getColor(R.color.white)); setTypeface(android.graphics.Typeface.MONOSPACE, android.graphics.Typeface.BOLD)
                })
            }
            "meta" -> {
                val cny = p.opt("cny")
                if (cny == null || cny == JSONObject.NULL) { body.addView(balanceNote("额度字段缺失", red = true)); body.tag = null; return }
                body.addView(TextView(this).apply {
                    text = "余额 ¥${String.format("%.2f", p.optDouble("cny", 0.0))} · ${fmt(p.optLong("quota"))} 点"
                    textSize = 15f; setTextColor(getColor(R.color.white)); setTypeface(android.graphics.Typeface.MONOSPACE, android.graphics.Typeface.BOLD)
                    maxLines = 1; ellipsize = android.text.TextUtils.TruncateAt.END
                })
            }
        }
        body.tag = "ok"
    }

    /**
     * b.ai 今日消耗：守护每天 0 点读一次余额记成当天基线，这里拿基线与当前余额做差。
     *
     * 上游只给余额、没有"今日用量"（/v1/usage、/v1/dashboard/billing/usage 等一律 403），所以只能做差值。
     * 0 点那一班没跑成（Mac 睡了、代理不通、任务被停用）时，这次读数会被守护记成当天基线，那时起算——
     * 基线时刻不是 0 点就在行里标出来，不拿它冒充"一整天"。折算走 QuotaDirect.creditsOf：与读实时余额同一套口径。
     * 守护没响应就不显示这一行，绝不编数。
     */
    /** 基线不是 0 点记的（守护补锚、或 Mac 睡到早上才跑）时标明起算时刻：那个数只从那时算起。 */
    private fun baiBaselineNote(at: Long): String {
        if (at <= 0) return ""
        val midnight = java.util.Calendar.getInstance().apply {
            set(java.util.Calendar.HOUR_OF_DAY, 0); set(java.util.Calendar.MINUTE, 0)
            set(java.util.Calendar.SECOND, 0); set(java.util.Calendar.MILLISECOND, 0)
        }.timeInMillis / 1000
        if (at - midnight <= 1800) return ""   // 半小时内算"0 点记的"，不啰嗦
        return " · 自 ${SimpleDateFormat("HH:mm", java.util.Locale.getDefault()).format(Date(at * 1000))} 起算"
    }


    private fun showTunnel() {
        val root=LayoutInflater.from(this).inflate(R.layout.page_tunnel,null)
        root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).onRefresh = { loadTunnel(root) }
        openPage("tunnel", root)
        loadTunnel(root)
    }

    /** 手指跟踪：独立页面（相机推流 + 指尖标记），从工具页直接进入。 */
    private fun openFingerTrack() {
        startActivity(Intent(this, FingerTrackActivity::class.java))
    }

    // ===== 接口文档：守护全部接口按功能模块分组，每条带调用热度（蓝=冷清、红=红温）。
    //       数据源 GET /api/v1/api-docs（守护侧聚合两面清单+计数），App 只渲染。 =====
    private var apiDocsCache: JSONObject? = null

    private fun openApiDocsPage() {
        val root = LayoutInflater.from(this).inflate(R.layout.page_api_docs, null)
        root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).onRefresh = { loadApiDocs(root, null) }
        openPage("api-docs", root)
        loadApiDocs(root, null)
    }

    /** 第二级：单模块接口清单。同一份布局，标题与内容按模块名换。 */
    private fun openApiDocsModule(name: String) {
        val root = LayoutInflater.from(this).inflate(R.layout.page_api_docs, null)
        root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).onRefresh = { loadApiDocs(root, name) }
        openPage("api-docs-$name", root)
        loadApiDocs(root, name)
    }

    /** 模块名=null 渲染模块宫格；否则渲染该模块的接口清单。缓存先上屏，网络回来再覆盖。 */
    private fun loadApiDocs(root: View, moduleName: String?) {
        val list = root.findViewById<GridLayout>(R.id.apidocs_list)
        val err = root.findViewById<TextView>(R.id.apidocs_error)
        err.visibility = View.GONE; err.text = ""
        if (apiDocsCache == null) showLoading(list, "正在读取接口清单…", 132) else renderApiDocs(root, moduleName)
        request("GET", "/api/v1/api-docs", null, 20000) { body, e -> runOnUiThread {
            root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).finishRefresh()
            if (e != null) {
                if (apiDocsCache == null) list.removeAllViews()
                err.text = "接口文档加载失败：$e"; err.visibility = View.VISIBLE
                return@runOnUiThread
            }
            try {
                val d = JSONObject(body ?: "")
                if (!d.optBoolean("ok")) throw Exception("回包 ok=false")
                apiDocsCache = d
                renderApiDocs(root, moduleName)
            } catch (ex: Exception) { err.text = "返回解析失败：${ex.message}"; err.visibility = View.VISIBLE }
        } }
    }

    private fun renderApiDocs(root: View, moduleName: String?) {
        val list = root.findViewById<GridLayout>(R.id.apidocs_list)
        val mods = apiDocsCache?.optJSONArray("modules") ?: JSONArray()
        list.removeAllViews()
        if (moduleName == null) {
            root.findViewById<TextView>(R.id.apidocs_title).text = "接口文档"
            var total = 0
            for (i in 0 until mods.length()) total += mods.optJSONObject(i)?.optJSONArray("routes")?.length() ?: 0
            root.findViewById<TextView>(R.id.apidocs_sub).text = "${mods.length()} 个模块 · $total 条接口"
            applyCardFlow(list, 300, 2)
            for (i in 0 until mods.length()) {
                val m = mods.optJSONObject(i) ?: continue
                addFlowCard(list, apiDocsModuleCard(m))
            }
        } else {
            val m = (0 until mods.length()).mapNotNull { mods.optJSONObject(it) }
                .firstOrNull { it.optString("name") == moduleName }
            val routes = m?.optJSONArray("routes") ?: JSONArray()
            root.findViewById<TextView>(R.id.apidocs_title).text = moduleName
            root.findViewById<TextView>(R.id.apidocs_sub).text = "${routes.length()} 条接口"
            applyCardFlow(list, 330, 1)
            for (i in 0 until routes.length()) {
                val r = routes.optJSONObject(i) ?: continue
                addFlowCard(list, apiDocsRouteCard(r))
            }
            if (routes.length() == 0) line(list, "这个模块下没有接口", R.color.muted, 12.5f, padTop = 8)
        }
    }

    private fun apiDocsModuleCard(m: JSONObject): View {
        val routes = m.optJSONArray("routes") ?: JSONArray()
        var maxHeat = 0.0
        for (i in 0 until routes.length()) maxHeat = maxOf(maxHeat, routes.optJSONObject(i)?.optDouble("heat") ?: 0.0)
        val card = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL
            background = getDrawable(R.drawable.bg_card)
            setPadding(dp(14), dp(12), dp(14), dp(12))
            isClickable = true; isFocusable = true; contentDescription = m.optString("name")
            setOnClickListener { openApiDocsModule(m.optString("name")) }
            pressScale(this)
        }
        card.addView(moduleIconBlock())
        val right = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(10), 0, dp(10), 0) }
        right.addView(TextView(this@MainActivity).apply { text = m.optString("name"); textSize = 14f; setTextColor(getColor(R.color.white)); setTypeface(typeface, android.graphics.Typeface.BOLD) })
        right.addView(TextView(this@MainActivity).apply { text = "${routes.length()} 条接口 · ${heatLabel(maxHeat.toFloat())}"; textSize = 10.5f; setTextColor(heatColor(maxHeat.toFloat())); setPadding(0, dp(3), 0, 0) })
        card.addView(right, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        card.addView(heatDot(maxHeat.toFloat()))
        return card
    }

    /** 2026-11-04 改版：模块卡行首加 28dp 图标块，让一列模块靠图标就能分清。 */
    private fun moduleIconBlock(): View {
        val box = FrameLayout(this).apply {
            background = getDrawable(R.drawable.bg_inner)
            val p = dp(28); layoutParams = LinearLayout.LayoutParams(p, p)
        }
        val icon = ImageView(this).apply {
            setImageResource(R.drawable.ic_tools_docs)
            imageTintList = android.content.res.ColorStateList.valueOf(getColor(R.color.accent))
            scaleType = ImageView.ScaleType.CENTER_INSIDE
            val p = dp(6)
            setPadding(p, p, p, p)
        }
        box.addView(icon, FrameLayout.LayoutParams(dp(28), dp(28)))
        return box
    }

    /** 2026-11-04 改版：method 从纯文字变徽章（GET 蓝、POST 绿、DELETE 红），扫一眼就知道调法。 */
    private fun methodBadge(method: String): TextView {
        val m = method.uppercase()
        val (bg, fg) = when {
            m == "GET" -> R.color.accent to R.color.accent_ink
            m == "POST" -> R.color.green to R.color.green_ink
            m == "DELETE" || m == "PUT" || m == "PATCH" -> R.color.red to R.color.red_ink
            else -> R.color.muted to R.color.bg
        }
        return TextView(this).apply {
            text = m
            textSize = 9.5f
            setTextColor(getColor(fg))
            setTypeface(typeface, android.graphics.Typeface.BOLD)
            gravity = android.view.Gravity.CENTER
            setPadding(dp(7), dp(2), dp(7), dp(2))
            background = android.graphics.drawable.GradientDrawable().apply {
                cornerRadius = dp(5).toFloat()
                setColor(getColor(bg))
            }
        }
    }

    private fun apiDocsRouteCard(r: JSONObject): View {
        val heat = r.optDouble("heat").toFloat()
        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = getDrawable(R.drawable.bg_card)
            setPadding(dp(14), dp(11), dp(14), dp(11))
            isClickable = true; isFocusable = true
            pressScale(this)
            setOnClickListener { showApiCallsDialog(r) }
        }
        val head = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        head.addView(heatDot(heat))
        head.addView(methodBadge(r.optString("method")))
        head.addView(TextView(this@MainActivity).apply { text = r.optString("path"); textSize = 12.5f; setTextColor(getColor(R.color.white)); typeface = android.graphics.Typeface.MONOSPACE; setPadding(dp(8), 0, 0, 0) })
        card.addView(head)
        val purpose = r.optString("purpose")
        if (purpose.isNotBlank()) card.addView(TextView(this@MainActivity).apply { text = purpose; textSize = 10.5f; setTextColor(getColor(R.color.muted_dim)); maxLines = 2; ellipsize = android.text.TextUtils.TruncateAt.END; setPadding(0, dp(6), 0, 0) })
        val plane = if (r.optString("plane") == "tools") "工具面" else "管理面"
        val last = if (r.isNull("lastUsed")) "从没调过" else r.optString("lastUsed")
        val stat = line(card, "$plane · 累计 ${r.optInt("total")} · 近7天 ${r.optInt("recent7")} · 最近 $last · ${heatLabel(heat)}", R.color.muted_dim, 10.5f, padTop = 6)
        stat.setTextColor(heatColor(heat))
        return card
    }

    /** 热度点：圆点本体 10dp，与后面的方法徽标之间留 6dp 空隙（点贴着标签看不出是独立信息）。 */
    private fun heatDot(heat: Float): View {
        val dot = View(this)
        dot.background = android.graphics.drawable.GradientDrawable().apply {
            shape = android.graphics.drawable.GradientDrawable.OVAL
            setColor(heatColor(heat))
        }
        dot.layoutParams = LinearLayout.LayoutParams(dp(10), dp(10)).apply {
            marginEnd = dp(6)
        }
        return dot
    }

    /** 热度六档（股市口径）：冰点/过冷/微冷/微热/过热/沸点，颜色从深蓝渐变到红。 */
    private fun heatLevel(heat: Float): Int = when {
        heat < 0.12f -> 0
        heat < 0.30f -> 1
        heat < 0.50f -> 2
        heat < 0.70f -> 3
        heat < 0.86f -> 4
        else -> 5
    }

    private val heatNames = arrayOf("冰点", "过冷", "微冷", "微热", "过热", "沸点")
    private val heatStops = arrayOf(
        intArrayOf(43, 76, 140), intArrayOf(61, 126, 244), intArrayOf(131, 201, 244),
        intArrayOf(229, 189, 113), intArrayOf(240, 138, 95), intArrayOf(240, 106, 117))

    private fun heatColor(heat: Float): Int {
        val c = heatStops[heatLevel(heat)]
        return Color.rgb(c[0], c[1], c[2])
    }

    private fun heatLabel(heat: Float): String = heatNames[heatLevel(heat)]

    /** 点接口卡看最近调用记录（守护侧每条留最近 10 笔：时间+来源）。 */
    private fun showApiCallsDialog(r: JSONObject) {
        val arr = r.optJSONArray("recent") ?: JSONArray()
        val sb = StringBuilder()
        if (arr.length() == 0) {
            sb.append("还没有调用记录\n（守护重启后开始计数，调用过就会出现在这里）")
        } else {
            for (i in 0 until arr.length()) {
                val o = arr.optJSONObject(i) ?: continue
                sb.append("${o.optString("at")} · ${o.optString("src")}\n")
            }
            val total = r.optInt("total")
            if (total > arr.length()) sb.append("… 累计 $total 次，只展示最近 ${arr.length()} 笔")
        }
        val dialog = AlertDialog.Builder(this, R.style.AppDialog)
            .setTitle("${r.optString("method")} ${r.optString("path")}")
            .setMessage(sb.toString())
            .setNegativeButton("关闭", null)
            .create()
        dialog.setOnShowListener {
            dialog.window?.setBackgroundDrawableResource(R.drawable.bg_dialog)
            dialog.getButton(AlertDialog.BUTTON_NEGATIVE)?.apply {
                setTextColor(getColor(R.color.accent)); isAllCaps = false
            }
        }
        dialog.show()
    }

    // ---- APK 下载：从守护程序拉二进制流 → FileProvider → 系统安装器 ----
    private data class ApkItem(val key: String, val name: String, val packageName: String, val size: Long)

    private fun openApkDownloadDialog() {
        request("GET", "/api/v1/apks") { body, err -> runOnUiThread {
            if (err != null || body == null) {
                AlertDialog.Builder(this).setTitle("APK 下载").setMessage("获取项目列表失败：${err ?: body}").show()
                return@runOnUiThread
            }
            val items = try {
                val arr = JSONObject(body).optJSONArray("items") ?: JSONArray()
                (0 until arr.length()).mapNotNull { i ->
                    val o = arr.optJSONObject(i) ?: return@mapNotNull null
                    ApkItem(
                        o.optString("key"),
                        o.optString("name").ifBlank { o.optString("key") },
                        o.optString("packageName"),
                        o.optLong("size", 0L))
                }
            } catch (_: Exception) { emptyList() }
            if (items.isEmpty()) {
                AlertDialog.Builder(this).setTitle("APK 下载").setMessage("守护程序没有登记可下载的 Android 项目").show()
                return@runOnUiThread
            }
            val labels = items.map { "${it.name} · ${it.size / 1024}KB" }.toTypedArray()
            AlertDialog.Builder(this).setTitle("APK 下载").setItems(labels) { _, i -> downloadAndInstallApk(items[i]) }.show()
        } }
    }

    private fun downloadAndInstallApk(item: ApkItem) {
        iconlessToast("正在下载 ${item.name}…",Toast.LENGTH_SHORT)
        executor.execute {
            try {
                val base = resolvedBase ?: run {
                    runOnUiThread { iconlessToast("未连接守护程序",Toast.LENGTH_SHORT) }
                    return@execute
                }
                val urlStr = "$base/api/v1/apk?project=${java.net.URLEncoder.encode(item.key, "UTF-8")}"
                val c = URL(urlStr).openConnection() as HttpURLConnection
                c.requestMethod = "GET"
                c.connectTimeout = 3000; c.readTimeout = 60000
                c.setRequestProperty("X-Android-ID", deviceId())
                val code = c.responseCode
                if (code !in 200..299) {
                    val msg = try { JSONObject(c.errorStream?.bufferedReader()?.use { it.readText() } ?: "").optString("message", "HTTP $code") } catch (_: Exception) { "HTTP $code" }
                    runOnUiThread { AlertDialog.Builder(this).setTitle("下载失败").setMessage(msg).show() }
                    return@execute
                }
                val fileName = "${item.packageName}.apk"
                val outDir = cacheDir  // FileProvider cache-path 暴露
                if (!outDir.exists()) outDir.mkdirs()
                val outFile = java.io.File(outDir, fileName)
                c.inputStream.use { input ->
                    java.io.FileOutputStream(outFile).use { output ->
                        input.copyTo(output, 8192)
                    }
                }
                runOnUiThread {
                    try {
                        val apkUri = androidx.core.content.FileProvider.getUriForFile(
                            this, "${packageName}.fileprovider", outFile)
                        val pkgUri = Uri.parse("package:${item.packageName}")
                        val existing = packageManager.getPackageInfo(item.packageName, 0)
                        val isInstalled = existing != null
                        val intent = Intent(Intent.ACTION_VIEW).apply {
                            setDataAndType(apkUri, "application/vnd.android.package-archive")
                            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                        }
                        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
                            && !packageManager.canRequestPackageInstalls()) {
                            intent.data = pkgUri
                            startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES).apply { data = pkgUri })
                            iconlessToast("请先允许本应用安装未知来源，返回后再次点击 APK 下载",Toast.LENGTH_LONG)
                            return@runOnUiThread
                        }
                        startActivity(intent)
                        iconlessToast(if (isInstalled) "已打开安装器覆盖安装" else "已打开安装器",Toast.LENGTH_SHORT)
                    } catch (e: Exception) {
                        AlertDialog.Builder(this).setTitle("无法安装").setMessage(e.message ?: e.javaClass.simpleName).show()
                    }
                }
            } catch (e: Exception) {
                runOnUiThread { AlertDialog.Builder(this).setTitle("下载失败").setMessage(e.message ?: "未知错误").show() }
            }
        }
    }

    /** 文件页点开 .apk：走守护 /api/v1/files/raw 拉原始字节 → FileProvider → 系统安装器。 */
    private fun installApkFromFilesPage(path: String, name: String) {
        iconlessToast("正在下载 $name…",Toast.LENGTH_SHORT)
        executor.execute {
            try {
                val base = resolvedBase ?: run {
                    runOnUiThread { iconlessToast("未连接守护程序",Toast.LENGTH_SHORT) }
                    return@execute
                }
                val c = URL("$base/api/v1/files/raw?path=" + enc(path)).openConnection() as HttpURLConnection
                c.requestMethod = "GET"
                c.connectTimeout = 3000; c.readTimeout = 120000   // 大 APK 走长超时
                c.setRequestProperty("X-Android-ID", deviceId())
                val code = c.responseCode
                if (code !in 200..299) {
                    val msg = try { JSONObject(c.errorStream?.bufferedReader()?.use { it.readText() } ?: "").optString("message", "HTTP $code") } catch (_: Exception) { "HTTP $code" }
                    runOnUiThread { iconlessToast("下载失败：$msg",Toast.LENGTH_LONG) }
                    return@execute
                }
                val outFile = java.io.File(cacheDir, name)   // FileProvider cache-path 已覆盖 cacheDir
                c.inputStream.use { input -> java.io.FileOutputStream(outFile).use { input.copyTo(it, 8192) } }
                runOnUiThread {
                    try {
                        val apkUri = androidx.core.content.FileProvider.getUriForFile(
                            this, "${packageName}.fileprovider", outFile)
                        val intent = Intent(Intent.ACTION_VIEW).apply {
                            setDataAndType(apkUri, "application/vnd.android.package-archive")
                            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                        }
                        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && !packageManager.canRequestPackageInstalls()) {
                            startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES).apply { data = Uri.parse("package:$packageName") })
                            iconlessToast("请先允许本应用安装未知来源应用，返回后再次点开 APK",Toast.LENGTH_LONG)
                            return@runOnUiThread
                        }
                        startActivity(intent)
                    } catch (e: Exception) {
                        iconlessToast("无法安装：${e.message ?: e.javaClass.simpleName}",Toast.LENGTH_LONG)
                    }
                }
            } catch (e: Exception) {
                runOnUiThread { iconlessToast("下载失败：${e.message ?: "未知错误"}",Toast.LENGTH_LONG) }
            }
        }
    }

    /** zip 预览：拉全部条目后按目录逐层浏览，点文本条目在线看正文。 */
    private fun openZipPreview(path: String, name: String) {
        request("GET", "/api/v1/files/zip-list?path=" + enc(path)) { body, err -> runOnUiThread {
            val data = try { JSONObject(body ?: "") } catch (_: Exception) { null }
            if (data?.optBoolean("ok") != true) {
                iconlessToast("打不开 zip：${data?.optString("message").orEmpty().ifBlank { err ?: "回包异常" }}",Toast.LENGTH_LONG)
                return@runOnUiThread
            }
            val arr = data.optJSONArray("entries") ?: JSONArray()
            if (arr.length() == 0) { iconlessToast("这个 zip 里没有文件",Toast.LENGTH_SHORT); return@runOnUiThread }
            if (data.optBoolean("truncated")) iconlessToast("条目太多，只能浏览前 2000 条",Toast.LENGTH_SHORT)
            browseZipLevel(path, name, arr, "")
        } }
    }

    /** zip 内的一层：prefix 之后的下一段是目录就进目录，是文件就预览；有上级时第一行是「↑ 上一级」。 */
    private fun browseZipLevel(zipPath: String, zipName: String, all: JSONArray, prefix: String) {
        val dirs = sortedSetOf(String.CASE_INSENSITIVE_ORDER)
        val files = ArrayList<Triple<String, String, String>>()   // 完整条目名、显示名、大小
        for (i in 0 until all.length()) {
            val e = all.optJSONObject(i) ?: continue
            val full = e.optString("name")
            if (!full.startsWith(prefix)) continue
            val rest = full.removePrefix(prefix).trimStart('/')
            if (rest.isEmpty()) continue
            val head = rest.substringBefore('/')
            if (rest.contains('/') || e.optBoolean("dir")) dirs.add(head) else files.add(Triple(full, head, e.optString("sizeText")))
        }
        val dirList = dirs.toList()
        val up = if (prefix.isEmpty()) 0 else 1
        val labels = ArrayList<String>()
        if (up == 1) labels.add("↑ 上一级")
        dirList.forEach { labels.add("▸ $it/") }
        files.forEach { labels.add("${it.second}  ${it.third}") }
        if (labels.size == up) { iconlessToast("这一层没有可看的内容",Toast.LENGTH_SHORT); return }
        AlertDialog.Builder(this, R.style.AppDialog)
            .setTitle(if (prefix.isEmpty()) zipName else "$zipName · ${prefix.trimEnd('/').substringAfterLast('/')}")
            .setItems(labels.toTypedArray()) { _, i ->
                when {
                    i == 0 && up == 1 -> {
                        val p = prefix.trimEnd('/').substringBeforeLast('/', "")
                        browseZipLevel(zipPath, zipName, all, if (p.isEmpty()) "" else "$p/")
                    }
                    i < up + dirList.size -> browseZipLevel(zipPath, zipName, all, prefix + dirList[i - up] + "/")
                    else -> { val f = files[i - up - dirList.size]; readZipEntryText(zipPath, f.first, f.second) }
                }
            }
            .show()
    }

    private fun readZipEntryText(zipPath: String, entry: String, label: String) {
        request("GET", "/api/v1/files/zip-entry?path=" + enc(zipPath) + "&entry=" + java.net.URLEncoder.encode(entry, "UTF-8")) { body, err -> runOnUiThread {
            val data = try { JSONObject(body ?: "") } catch (_: Exception) { null }
            if (data?.optBoolean("ok") != true) {
                iconlessToast("读取失败：${data?.optString("message").orEmpty().ifBlank { err ?: "回包异常" }}",Toast.LENGTH_LONG)
                return@runOnUiThread
            }
            if (data.optString("kind") !in listOf("text", "html")) {
                iconlessToast(data.optString("message", "这个文件不是文本，暂不显示内容"),Toast.LENGTH_SHORT)
                return@runOnUiThread
            }
            val area = TextView(this).apply {
                text = data.optString("text") + if (data.optBoolean("truncated")) "\n\n…（超过 40 万字节已截断）" else ""
                setTextColor(getColor(R.color.fg_soft)); textSize = 12f
                setPadding(dp(16), dp(12), dp(16), dp(12))
                setTextIsSelectable(true)
            }
            AlertDialog.Builder(this, R.style.AppDialog).setTitle(label)
                .setView(ScrollView(this).apply { addView(area) })
                .setNegativeButton("关闭", null).show()
        } }
    }

    private fun openRepairDialog() {
        val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(8), dp(4), dp(8), 0) }
        val status = TextView(this).apply { text = "正在读取可用模型…"; setTextColor(getColor(R.color.muted)); textSize = 12f }
        val spinner = Spinner(this)
        box.addView(status); box.addView(spinner, LinearLayout.LayoutParams(-1, dp(48)))
        val dialog = AlertDialog.Builder(this).setTitle("修复连接").setMessage("由守护调用 Bridge 进行自我诊断与最小修复；不选则用 Bridge 默认模型。")
            .setView(box).setNegativeButton("取消", null).setPositiveButton("开始修复", null).create()
        dialog.setOnShowListener {
            val button = dialog.getButton(AlertDialog.BUTTON_POSITIVE)
            button.isEnabled = false
            request("GET", "/api/v1/repair/models") { body, err -> runOnUiThread {
                if (err != null || body == null) { status.text = "模型读取失败，将使用默认模型"; button.isEnabled = true; return@runOnUiThread }
                try {
                    val raw = JSONObject(body).optJSONArray("models") ?: JSONArray()
                    val labels = ArrayList<String>(); val ids = ArrayList<String>(); labels.add("自动选择"); ids.add("")
                    for (i in 0 until raw.length()) { val m = raw.optJSONObject(i) ?: continue; if (m.optBoolean("enabled", true)) { ids.add(m.optString("id")); labels.add(m.optString("name").ifBlank { m.optString("id") }) } }
                    spinner.adapter = ArrayAdapter(this, android.R.layout.simple_spinner_dropdown_item, labels)
                    status.text = "已读取 ${ids.size - 1} 个可用模型"; button.isEnabled = true
                    button.setOnClickListener { button.buttonLoading(true); status.text = "正在诊断连接…"; request("POST", "/api/v1/repair/run", JSONObject().put("model", ids[spinner.selectedItemPosition]).toString()) { result, failure -> runOnUiThread {
                        button.buttonLoading(false); dialog.dismiss()
                        val msg = if (failure != null && result == null) "修复失败：$failure" else try { val o = JSONObject(result ?: ""); if (o.optBoolean("ok")) o.optString("message", "修复已开始") else "修复失败：${o.optString("message", o.optString("error", "未知错误"))}" } catch (_: Exception) { "修复结果无法解析" }
                        iconlessToast(msg,Toast.LENGTH_LONG)
                    } } }
                } catch (_: Exception) { status.text = "模型列表解析失败，将使用默认模型"; button.isEnabled = true }
            } }
        }
        dialog.show()
    }

    /** 股票工具页：清单驱动，渲染 GET /api/v1/tools 里 group=stocks 的工具卡，点卡进对应子页。
     *  新增个股算法工具只需在守护登记表加一条带 group 的数据，App 零改动。 */
    private fun paintStockToolList(list: LinearLayout) {
        list.removeAllViews()
        val tools = toolManifest
        if (tools == null) {
            val err = toolManifestError
            if (err == null) {
                // 读取中：全 App 统一的加载组件（转圈+文案），清单一到就整块收掉
                list.addView(loadingBlock("正在读取股票工具清单…"),
                    LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT))
            } else {
                list.addView(toolStateRow("股票工具清单读取失败：$err"),
                    LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT))
            }
            return
        }
        var count = 0
        for (i in 0 until tools.length()) {
            val t = tools.optJSONObject(i) ?: continue
            if (t.optString("group") != "stocks") continue
            list.addView(toolCard(t, compact = true), LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT).apply { bottomMargin = dp(10) })
            count += 1
        }
        if (count == 0) list.addView(TextView(this).apply {
            text = "股票组暂无工具"
            textSize = 12f; setTextColor(getColor(R.color.muted_dim))
            setPadding(dp(12), dp(12), dp(12), dp(12))
        })
    }

    private fun openStocksPage() {
        val list = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(12), dp(8), dp(12), dp(16))
        }
        stockToolList = list
        paintStockToolList(list)
        openPage("stocks", ScrollView(this).apply { addView(list) }, onLeave = {
            if (stockToolList === list) stockToolList = null
        })
    }

    /** 个股综合分析页（清单 reportKind 驱动，恒力/牧原及后续新增个股共用同一页）：
     *  一次拉 /v1/market?kind=<reportKind>，后端把三档+产业链价差全部算法数据加权合成，
     *  页面只展示机构五档评级（买入/增持/持有/减持/卖出）；评级是算法状态描述，非买卖指令。 */
    private var stockReportLoading = false

    private fun openStockReportPage(t: JSONObject) {
        val kind = t.optString("reportKind").ifBlank { t.optString("id").ifBlank { "hengli" } }
        val name = t.optString("name").ifBlank { "个股" }
        val root = LayoutInflater.from(this).inflate(R.layout.page_hengli, null)
        root.findViewById<TextView>(R.id.stock_report_title).text = name
        root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).onRefresh = { loadStockReport(root, kind, name) }
        openPage("stock-$kind", root)
        loadStockReport(root, kind, name)
    }

    private fun loadStockReport(root: View, kind: String, name: String) {
        if (stockReportLoading) { root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).finishRefresh(); return }
        stockReportLoading = true
        val body = root.findViewById<LinearLayout>(R.id.hengli_body)
        val status = root.findViewById<TextView>(R.id.hengli_status)
        status.text = "正在综合全部算法数据生成评级：三档 + 威克夫分时 + 产业链价差，稍候…"
        showLoading(body, "正在读取${name}综合分析…", 200)
        request("GET", "/v1/market?kind=${kind}", null, 180000) { resp, err -> runOnUiThread {
            stockReportLoading = false
            val pr = root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh)
            if (pr.isRefreshing) pr.finishRefresh()
            if (err != null && resp == null) { body.removeAllViews(); status.text = "读取失败：$err"; return@runOnUiThread }
            try {
                val top = JSONObject(resp ?: "")
                val d = top.optJSONObject("data") ?: top
                if (!d.optBoolean("ok")) { body.removeAllViews(); status.text = "分析失败：${d.optString("message", "无数据")}"; return@runOnUiThread }
                val rt = d.optJSONObject("quote") ?: JSONObject()
                val price = rt.optDouble("price", Double.NaN)
                val pct = rt.optDouble("pct", Double.NaN)
                root.findViewById<TextView>(R.id.stock_report_code).text = d.optString("symbol", "")
                root.findViewById<TextView>(R.id.hengli_price).text = if (price.isNaN()) "--" else String.format("%.2f", price)
                root.findViewById<TextView>(R.id.hengli_pct).apply {
                    text = if (pct.isNaN()) "" else (if (pct > 0) "+" else "") + String.format("%.2f%%", pct)
                    setTextColor(getColor(if (pct >= 0) R.color.red else R.color.green))
                }
                status.text = "数据时点 ${d.optString("fetchedAt", "-").take(19)}"
                body.removeAllViews()
                val c = d.optJSONObject("conclusion") ?: JSONObject()
                val rating = c.optString("rating", "持有")
                val score = c.optDouble("score", 0.0)
                val ratingColor = when (rating) {
                    "买入", "增持" -> R.color.red
                    "减持", "卖出" -> R.color.green
                    else -> R.color.white
                }
                val card = LinearLayout(this).apply {
                    orientation = LinearLayout.VERTICAL
                    setBackgroundResource(R.drawable.bg_section)
                    setPadding(dp(12), dp(20), dp(12), dp(14))
                    layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = dp(8) }
                }
                card.addView(TextView(this).apply {
                    text = rating
                    setTextColor(getColor(ratingColor))
                    textSize = 44f
                    gravity = Gravity.CENTER
                    setTypeface(typeface, android.graphics.Typeface.BOLD)
                })
                val pts = c.optJSONArray("points") ?: JSONArray()
                for (i in 0 until pts.length()) {
                    line(card, pts.optString(i), R.color.fg_soft, 12f, padTop = 6)
                }
                line(card, "综合评分 ${if (score >= 0) "+" else ""}${String.format("%.2f", score)}（+1 最强，-1 最弱）", R.color.muted, 10.5f, mono = true, padTop = 12)
                line(card, "以上是算法对当前状态的描述，不是买卖建议", R.color.muted_dim, 9.5f, padTop = 6)
                body.addView(card)
            } catch (e: Exception) { body.removeAllViews(); status.text = "解析失败：${e.message}" }
        } }
    }

    // 工具页入口：全部作为「工具」的子页面挂上覆盖层，页头 ‹ 一律回工具页

    /** 「模型」页：分组清单（OpenCode Go 按厂商分组 / 模型库分组），点分组卡选模型。 */
    private fun openModelsPage() {
        val view = buildModelsPage()
        openPage("models", view, onLeave = { if (modelsPage === view) modelsPage = null })
    }

    /** 「余额」页：TokenHub / b.ai / 元衡 / OpenCode Go，只看额度，不选模型（2026-11-05 用户定）。 */
    private fun openBalancePage() {
        val view = buildBalancePage()
        openPage("balance", view, onLeave = { if (quotaPage === view) quotaPage = null })
    }

    private fun openSchedulePage() {
        val view = buildSchedulePage()
        openPage("schedule", view)
        schedulePage?.let { loadSchedule(it) }
    }

    // ===== 番茄钟：本地前台服务，UI 通过 bindService 同步状态；离开页面只解绑、不停服。
    //      start 顺带会拉起服务（如果之前已经停过）；reset 不停服、仅清状态。 =====
    private var pomodoroPage: View? = null
    private var pomodoroService: PomodoroService? = null
    private var pomodoroBound = false
    private val pomodoroStateListener: (PomodoroService.State) -> Unit = { paintPomodoroState(it) }
    private val pomodoroConn = object : ServiceConnection {
        override fun onServiceConnected(name: ComponentName?, service: IBinder?) {
            val s = (service as? PomodoroService.LocalBinder)?.getService() ?: return
            pomodoroService = s
            s.addListener(pomodoroStateListener)
            paintPomodoroState(s.snapshot())
        }
        override fun onServiceDisconnected(name: ComponentName?) {
            pomodoroService?.removeListener(pomodoroStateListener)
            pomodoroService = null
        }
    }
    /** Android 13+ 需要运行时通知权限；先请求再启动服务，否则前台通知被屏蔽就没人会响应。 */
    private val pomodoroNotifPermLauncher = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (granted) actuallyStartPomodoro()
        else pomodoroPage?.let { showPomoError(it, "未授予通知权限，开始会失败") }
    }

    private fun openPomodoroPage() {
        val view = buildPomodoroPage()
        openPage("pomodoro", view, onLeave = { unbindPomodoroService(); pomodoroPage = null })
        pomodoroPage = view
        bindPomodoroService()
    }

    private fun bindPomodoroService() {
        if (pomodoroBound) return
        bindService(Intent(this, PomodoroService::class.java), pomodoroConn, BIND_AUTO_CREATE)
        pomodoroBound = true
    }

    private fun unbindPomodoroService() {
        if (!pomodoroBound) return
        pomodoroService?.removeListener(pomodoroStateListener)
        pomodoroService = null
        runCatching { unbindService(pomodoroConn) }
        pomodoroBound = false
    }

    /** 用户点「开始 / 继续」入口：先校验通知权限（Android 13+），拿到权限再真发 start。 */
    private fun onPomodoroStartClicked() {
        val ps = pomodoroService
        val s = ps?.snapshot()
        if (s != null && s.running) return  // 已经在跑，按钮就该被禁用
        if (Build.VERSION.SDK_INT >= 33) {
            val granted = ContextCompat.checkSelfPermission(this, android.Manifest.permission.POST_NOTIFICATIONS) == android.content.pm.PackageManager.PERMISSION_GRANTED
            if (!granted) { pomodoroNotifPermLauncher.launch(android.Manifest.permission.POST_NOTIFICATIONS); return }
        }
        actuallyStartPomodoro()
    }

    private fun actuallyStartPomodoro() {
        val view = pomodoroPage ?: return
        val workMin = view.findViewById<EditText>(R.id.pomo_work).text.toString().toIntOrNull() ?: 25
        val shortMin = view.findViewById<EditText>(R.id.pomo_short).text.toString().toIntOrNull() ?: 5
        val longMin = view.findViewById<EditText>(R.id.pomo_long).text.toString().toIntOrNull() ?: 15
        val longEvery = view.findViewById<EditText>(R.id.pomo_long_every).text.toString().toIntOrNull() ?: 4
        if (workMin < 1 || shortMin < 1 || longMin < 1 || longEvery < 1) { showPomoError(view, "时长都得是正整数"); return }
        val svc = pomodoroService
        if (svc == null) {
            // 服务还没起（第一次进入页面时按了开始）：先 start 再 startService.ACTION_START
            startService(Intent(this, PomodoroService::class.java).setAction(PomodoroService.ACTION_START)
                .putExtra(PomodoroService.EXTRA_WORK_SEC, workMin * 60)
                .putExtra(PomodoroService.EXTRA_SHORT_SEC, shortMin * 60)
                .putExtra(PomodoroService.EXTRA_LONG_SEC, longMin * 60)
                .putExtra(PomodoroService.EXTRA_LONG_EVERY, longEvery))
            bindPomodoroService()
        } else {
            // 服务已起：把新配置 + ACTION_START 一起塞进去；服务内部会决定开始 vs 继续
            svc.configureFromActivity(workMin * 60, shortMin * 60, longMin * 60, longEvery)
            svc.resumeFromActivity()
        }
    }

    private fun onPomodoroPauseClicked() {
        pomodoroService?.pauseFromActivity()
    }
    private fun onPomodoroResetClicked() {
        pomodoroService?.resetFromActivity()
    }
    private fun onPomodoroSkipClicked() {
        pomodoroService?.skipFromActivity()
    }

    /** EditText 失焦时把当前四个时长写回服务；运行中也写，只是不影响当前阶段的剩余秒数。 */
    private fun pushPomodoroConfig() {
        val view = pomodoroPage ?: return
        val workMin = view.findViewById<EditText>(R.id.pomo_work).text.toString().toIntOrNull() ?: return
        val shortMin = view.findViewById<EditText>(R.id.pomo_short).text.toString().toIntOrNull() ?: return
        val longMin = view.findViewById<EditText>(R.id.pomo_long).text.toString().toIntOrNull() ?: return
        val longEvery = view.findViewById<EditText>(R.id.pomo_long_every).text.toString().toIntOrNull() ?: return
        if (workMin < 1 || shortMin < 1 || longMin < 1 || longEvery < 1) return
        pomodoroService?.configureFromActivity(workMin * 60, shortMin * 60, longMin * 60, longEvery)
    }

    private fun showPomoError(view: View, msg: String) {
        val e = view.findViewById<TextView>(R.id.pomo_error) ?: return
        e.text = msg; e.visibility = View.VISIBLE
        view.postDelayed({ e.visibility = View.GONE }, 2500)
    }

    private fun buildPomodoroPage(): View {
        val root = LayoutInflater.from(this).inflate(R.layout.page_pomodoro, null)
        // 番茄钟无远端数据，但下拉手势仍走全 App 统一节奏：立刻收（组件层统一补足 0.25 秒最短可见）
        root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).onRefresh = {
            root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).finishRefresh()
        }
        val ring = root.findViewById<PomodoroRingView>(R.id.pomo_ring)
        val work = root.findViewById<EditText>(R.id.pomo_work)
        val short = root.findViewById<EditText>(R.id.pomo_short)
        val long = root.findViewById<EditText>(R.id.pomo_long)
        val longEvery = root.findViewById<EditText>(R.id.pomo_long_every)
        val start = root.findViewById<Button>(R.id.pomo_start)
        val pause = root.findViewById<Button>(R.id.pomo_pause)
        val reset = root.findViewById<Button>(R.id.pomo_reset)
        val skip = root.findViewById<Button>(R.id.pomo_skip)
        listOf(start, pause, reset, skip).forEach { pressScale(it) }
        // 失焦时同步到服务，避免每次按键都触发一次重配
        listOf(work, short, long, longEvery).forEach { et ->
            et.setOnFocusChangeListener { _, hasFocus -> if (!hasFocus) pushPomodoroConfig() }
        }
        start.setOnClickListener { onPomodoroStartClicked() }
        pause.setOnClickListener { onPomodoroPauseClicked() }
        reset.setOnClickListener { onPomodoroResetClicked() }
        skip.setOnClickListener { onPomodoroSkipClicked() }
        // 默认填 25/5/15/4；服务连上后 paintPomodoroState 会用真相覆盖
        work.setText("25"); short.setText("5"); long.setText("15"); longEvery.setText("4")
        // 给 ringView 提前放一个静态值，避免首帧空白
        ring.centerText = "25:00"; ring.centerSub = "工作中"
        return root
    }

    /** 唯一状态落点：服务推一次、Activity 画一次；UI 上所有数字/按钮可用度都从这里走。 */
    private fun paintPomodoroState(s: PomodoroService.State) {
        val view = pomodoroPage ?: return
        val ring = view.findViewById<PomodoroRingView>(R.id.pomo_ring)
        val work = view.findViewById<EditText>(R.id.pomo_work)
        val short = view.findViewById<EditText>(R.id.pomo_short)
        val long = view.findViewById<EditText>(R.id.pomo_long)
        val longEvery = view.findViewById<EditText>(R.id.pomo_long_every)
        val phaseTv = view.findViewById<TextView>(R.id.pomo_phase)
        val cycleTv = view.findViewById<TextView>(R.id.pomo_cycle)
        val runningTv = view.findViewById<TextView>(R.id.pomo_running_chip)
        val stateTv = view.findViewById<TextView>(R.id.pomo_state_chip)
        val start = view.findViewById<Button>(R.id.pomo_start)
        val pause = view.findViewById<Button>(R.id.pomo_pause)
        val reset = view.findViewById<Button>(R.id.pomo_reset)
        val skip = view.findViewById<Button>(R.id.pomo_skip)
        val doneTv = view.findViewById<TextView>(R.id.pomo_today_done)
        val minTv = view.findViewById<TextView>(R.id.pomo_today_min)
        // 计时环：剩余 / 阶段总 → 进度 + 颜色 + 中心字
        val total = s.phaseTotalSec.coerceAtLeast(1)
        val elapsed = (total - s.remainingSec).coerceAtLeast(0)
        ring.progress = elapsed.toFloat() / total
        ring.centerText = fmtClock(s.remainingSec)
        ring.centerSub = when (s.phase) { PomodoroService.Phase.WORK -> "工作中"; PomodoroService.Phase.SHORT -> "短休中"; PomodoroService.Phase.LONG -> "长休中" }
        ring.valueColor = when (s.phase) {
            PomodoroService.Phase.WORK -> getColor(R.color.red)
            PomodoroService.Phase.SHORT -> getColor(R.color.green)
            PomodoroService.Phase.LONG -> getColor(R.color.purple)
        }
        // 阶段徽章 + 周期
        when (s.phase) {
            PomodoroService.Phase.WORK -> { phaseTv.text = "工作"; phaseTv.setBackgroundResource(R.drawable.pill_soft_red); phaseTv.setTextColor(getColor(R.color.red_ink)) }
            PomodoroService.Phase.SHORT -> { phaseTv.text = "短休"; phaseTv.setBackgroundResource(R.drawable.pill_soft_green); phaseTv.setTextColor(getColor(R.color.green_ink)) }
            PomodoroService.Phase.LONG -> { phaseTv.text = "长休"; phaseTv.setBackgroundResource(R.drawable.pill_soft_muted); phaseTv.setTextColor(getColor(R.color.purple)) }
        }
        cycleTv.text = when (s.phase) {
            PomodoroService.Phase.WORK -> "第 ${s.roundCount + 1}/${s.longEvery} 个"
            PomodoroService.Phase.SHORT -> "已完成 ${s.roundCount}/${s.longEvery} · 短休"
            PomodoroService.Phase.LONG -> "已完成 ${s.longEvery}/${s.longEvery} · 长休"
        }
        // 顶栏状态徽章
        stateTv.text = when {
            s.running -> "运行中"
            s.remainingSec in 1 until s.phaseTotalSec -> "已暂停"
            else -> "未启动"
        }
        stateTv.setTextColor(getColor(when {
            s.running -> R.color.green
            s.remainingSec in 1 until s.phaseTotalSec -> R.color.amber
            else -> R.color.muted
        }))
        // 右下角小徽章
        runningTv.text = when {
            s.running -> "运行"
            s.remainingSec in 1 until s.phaseTotalSec -> "暂停"
            else -> "待机"
        }
        // 四个时长：只填一次（服务刚连上、用户没动过输入框时）；焦点在输入框里绝不去覆盖
        if (!work.hasFocus()) work.setText((s.workSec / 60).toString())
        if (!short.hasFocus()) short.setText((s.shortSec / 60).toString())
        if (!long.hasFocus()) long.setText((s.longSec / 60).toString())
        if (!longEvery.hasFocus()) longEvery.setText(s.longEvery.toString())
        // 按钮可用度：运行中只能暂停/重置/跳过，待机才能开始
        start.isEnabled = !s.running
        pause.isEnabled = s.running
        reset.isEnabled = true
        skip.isEnabled = true
        start.text = when {
            s.running -> "运行中"
            s.remainingSec in 1 until s.phaseTotalSec -> "继续"
            else -> "开始"
        }
        // 今日统计
        doneTv.text = s.todayDone.toString()
        minTv.text = s.todayMinutes.toString()
    }

    private fun line(parent: ViewGroup, text: String, color: Int, size: Float, bold: Boolean = false, mono: Boolean = false, padTop: Int = 3): TextView {
        val tv = TextView(this)
        tv.text = text; tv.setTextColor(getColor(color)); tv.textSize = size
        if (mono) tv.typeface = android.graphics.Typeface.MONOSPACE
        if (bold) tv.setTypeface(tv.typeface, android.graphics.Typeface.BOLD)
        tv.setPadding(0, dp(padTop), 0, 0)
        parent.addView(tv)
        return tv
    }

    private fun section(parent: LinearLayout, title: String): LinearLayout {
        line(parent, title, R.color.muted_dim, 10.5f, padTop = 16)
        val box = LinearLayout(this); box.orientation = LinearLayout.VERTICAL
        box.setBackgroundResource(R.drawable.bg_section)
        box.setPadding(dp(12), dp(10), dp(12), dp(10))
        parent.addView(box)
        return box
    }

    /** 信号状态 → 文案+颜色（三色语义：触发=绿、警戒/计数=琥珀、等待=灰）。 */
    private fun stateLabel(o: JSONObject?): Pair<String, Int> {
        return when (o?.optString("state")) {
            "fired" -> "已触发" to R.color.green
            "counting" -> "计数中" to R.color.amber
            "stale" -> "结构过期" to R.color.amber
            else -> "等待结构" to R.color.muted
        }
    }

    private fun loadTunnel(root: View) {
        val leftV=root.findViewById<TextView>(R.id.quota_left)
        val statToday=root.findViewById<TextView>(R.id.stat_today)
        val statWeek=root.findViewById<TextView>(R.id.stat_week)
        val statMonth=root.findViewById<TextView>(R.id.stat_month)
        val pctV=root.findViewById<TextView>(R.id.quota_pct)
        val bar=root.findViewById<ProgressBar>(R.id.quota_bar)
        val detail=root.findViewById<TextView>(R.id.quota_detail)
        val list=root.findViewById<ViewGroup>(R.id.quota_tunnel_list)
        val statePill=root.findViewById<TextView>(R.id.checkin_state)
        val remainingV=root.findViewById<TextView>(R.id.quota_remaining)
        var latencyBusy=false
        leftV.setOnClickListener {
            if (latencyBusy) return@setOnClickListener
            latencyBusy=true; leftV.text="延迟 测试中…"; leftV.isEnabled=false
            val started=System.nanoTime()
            request("GET","/api/v1/tunnel/overview?refresh=1"){_,error->runOnUiThread{
                latencyBusy=false; leftV.isEnabled=true
                leftV.text=if(error!=null) "延迟 失败 · 点击重试" else "延迟 ${((System.nanoTime()-started)/1_000_000).coerceAtLeast(1)} ms · 点击刷新"
            }}
        }
        val overviewStarted=System.nanoTime()
        val wasRefreshing = root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).isRefreshing
        leftV.text="延迟 测试中…"; leftV.isEnabled=false
        request("GET","/api/v1/tunnel/overview"){body,error->runOnUiThread{
            if (wasRefreshing) root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).finishRefresh()
            leftV.isEnabled=true
            leftV.text=if(error!=null) "延迟 失败 · 点击重试" else "延迟 ${((System.nanoTime()-overviewStarted)/1_000_000).coerceAtLeast(1)} ms · 点击刷新"
            if(error!=null){statToday.text="--";statWeek.text="--";statMonth.text="--";pctV.text="--%";bar.progress=0;detail.text="获取失败：$error";detail.visibility=View.VISIBLE;list.removeAllViews();statePill.text="读取失败";statePill.setTextColor(getColor(R.color.muted));statePill.setBackgroundResource(R.drawable.tag_chip);remainingV.text="剩余流量 读取失败";return@runOnUiThread}
            val d=try{JSONObject(body!!)}catch(_:Exception){detail.text="返回数据格式错误";detail.visibility=View.VISIBLE;return@runOnUiThread}
            if(!d.optBoolean("ok")){detail.text=d.optString("message","读取失败");detail.visibility=View.VISIBLE;return@runOnUiThread}
            val used=d.optDouble("usedGb",0.0); val limit=d.optDouble("limitGb",0.0)
            val remaining=(limit-used).coerceAtLeast(0.0)
            fun gb(v:Long):String{val m=v/1048576.0;return if(m>=1024)"%.2f".format(m/1024.0)+" GB" else "%.1f".format(m)+" MB"}
            fun gbValue(v:Double):String = if (v >= 1.0) "%.2f GB".format(v) else "%.0f MB".format(v * 1024.0)
            val tr=d.optJSONObject("traffic")
            remainingV.text=if(limit>0) "剩余流量 ${gbValue(remaining)}" else "剩余流量 --"
            val giftPend=d.optDouble("giftTrafficGb",Double.NaN)
            // 「今日签到加了 X」那行下架（2026-11-07 用户定）：口径天生拧巴（守护签到后即时
            // 自动兑换进套餐，面板余额实时归零，永远显示不出真实值）；只在真有未兑换余额时提醒。
            val giftDetailV=root.findViewById<TextView>(R.id.quota_gift_detail)
            if(!giftPend.isNaN()&&giftPend>0.0001){
                giftDetailV.text="赠送余额 ${gbValue(giftPend)} · 点签到自动兑换进套餐"
                giftDetailV.visibility=View.VISIBLE
            } else giftDetailV.visibility=View.GONE
            statToday.text=tr?.let{gb(it.optLong("today"))} ?: "--"
            statWeek.text=tr?.let{gb(it.optLong("sevenDays"))} ?: "--"
            statMonth.text=tr?.let{gb(it.optLong("thirtyDays"))} ?: "--"
            if(!limit.isNaN()&&limit>0){val p=(used/limit*100).toInt().coerceIn(0,100);pctV.text="$p%";bar.progress=p}else{pctV.text="--%";bar.progress=0}
            if(!giftPend.isNaN()&&giftPend>0.0001){detail.text="赠送余额 ${gbValue(giftPend)} 未兑换，签到后自动并入套餐";detail.visibility=View.VISIBLE}else detail.visibility=View.GONE
            list.removeAllViews()
            applyCardFlow(list, 300, 3)   // 平板通道卡横向铺开；手机列数为 1
            val arr=d.optJSONArray("tunnels")
            if(arr!=null)for(i in 0 until arr.length()){val o=arr.optJSONObject(i)?:continue
                val row=LayoutInflater.from(this).inflate(R.layout.view_tunnel_row,list,false)
                val status=o.optString("status","状态未知")
                val okRun=status=="运行中"   // 面板 is_active 常年 null，运行与否只认真连探测结果（2026-10-25 用户点名：运行中必须绿色）
                row.findViewById<TextView>(R.id.tunnel_name).text=o.optString("name")
                row.findViewById<TextView>(R.id.tunnel_port).text="远端 :${o.optInt("remotePort")}"
                val st=row.findViewById<TextView>(R.id.tunnel_status)
                st.text=if(okRun)"在线" else if(status=="已断开")"离线" else if(status=="未知"||status=="状态未知")"未知" else if(status.length>4)status.take(3)+"…" else status
                st.setTextColor(getColor(if(okRun)R.color.green else if(status=="未知"||status=="状态未知")R.color.muted else R.color.red))
                st.setBackgroundResource(if(okRun)R.drawable.pill_soft_green else if(status=="未知"||status=="状态未知")R.drawable.tag_chip else R.drawable.pill_soft_red)
                row.alpha=0f;row.animate().alpha(1f).setStartDelay(i*40L).setDuration(200).start()
                addFlowCard(list, row)
            }
            val signed=d.optBoolean("signedInToday",false)
            statePill.text=if(signed)"已签到" else "未签到"
            statePill.setTextColor(getColor(if(signed)R.color.green else R.color.red))
            statePill.setBackgroundResource(if(signed)R.drawable.pill_soft_green else R.drawable.pill_soft_red)
        }}
    }

    /** 右上角状态胶囊：实心底 + 墨色字，颜色必须一起切，避免"字红了底还是绿的"。 */
    private fun paintStatePill(pill: TextView, running: Boolean, text: String) {
        pill.text = text
        pill.setTextColor(getColor(if (running) R.color.green else R.color.red))
        pill.setBackgroundResource(if (running) R.drawable.pill_soft_green else R.drawable.pill_soft_red)
    }
    /** 操作回包里就带着最新 services 快照：直接用，不再重新 GET /status（15s 健康缓存会让旧状态多挂 15 秒）。 */
    private fun applyStateSnapshot(root: View, id: String?, body: String?) {
        if (id == null) return
        val state = root.findViewById<TextView>(R.id.log_state)
        val port = root.tag as? Int ?: 0
        val s = try { JSONObject(body ?: return).optJSONObject("services")?.optJSONObject(id) } catch (_: Exception) { null }
        if (s == null) { loadServiceState(root, id); return }  // 回包没带快照才走旧路兜底
        paintStatePill(state, s.optBoolean("running"), if (s.optBoolean("running")) "运行中" else "已停止")
    }
    private fun loadServiceState(root: View, id: String) { request("GET", "/status") { body, _ -> runOnUiThread { val state=root.findViewById<TextView>(R.id.log_state); val running = if (id == "daemon") body != null else { val s=try { JSONObject(body!!).optJSONObject("services")?.optJSONObject(id) } catch(_:Exception) { null }; s?.optBoolean("running")==true }; paintStatePill(state, running, if(running) "运行中" else "已停止") } } }
    /** 日志行：详情面板不在构建时渲染——接口行点开时才按行号向守护查完整输入/输出。 */
    private fun logRow(raw:String, detail:JSONObject?, port:Int, lineNo:Int):View {
        val view=LayoutInflater.from(this).inflate(R.layout.log_row_expandable,null)
        val timestamp=view.findViewById<TextView>(R.id.log_timestamp)
        val type=view.findViewById<TextView>(R.id.log_type)
        val message=view.findViewById<TextView>(R.id.log_message)
        val parsed=Regex("^(\\d{4}-\\d{2}-\\d{2}[T ]\\d{2}:\\d{2}:\\d{2}(?:\\.\\d+)?Z?)\\s+(.*)$").find(raw)
        val instant=parsed?.groupValues?.get(1)
        val body=parsed?.groupValues?.get(2) ?: raw
        timestamp.text=formatTimestamp(instant)
        val method=Regex("\\b(GET|POST|PUT|PATCH|DELETE|OPTIONS|HEAD)\\b").find(body)?.groupValues?.get(1)
        val endpoint=method?.let { Regex("\\b$it\\s+([^\\s]+)").find(body)?.groupValues?.get(1)?.substringBefore('?')?.ifBlank { "/" } }?.let { translatePath(it) }
        val kind=when {
            method != null -> method
            body.startsWith("[错误]") || body.contains(" ERROR ", ignoreCase=true) -> "错误"
            body.startsWith("[警告]") || body.startsWith("[W]") || body.contains(" WARN ", ignoreCase=true) -> "警告"
            body.startsWith("[E]") -> "错误"
            body.startsWith("[I]") -> "连接"
            body.startsWith("[守护程序]") -> "守护"
            else -> "信息"
        }
        // 来源通道：局域网=绿、隧道=琥珀、本机=灰——接口类型后面同一行内双色标注（老记录无 via 不标）
        val typeColor=getColor(when(kind){"GET"->R.color.green;"POST"->R.color.accent;"PUT","PATCH"->R.color.amber;"DELETE"->R.color.red;"OPTIONS","HEAD"->R.color.muted;"错误"->R.color.red;"警告"->R.color.amber;"守护"->R.color.purple;"连接"->R.color.green;else->R.color.muted})
        val via=detail?.optString("via")
        // 调用来源设备（守护按 X-Android-ID 标的型号，如 Redmi K80 Ultra）：拼在通道前，老记录无 src 不标
        val src=detail?.optString("src")?.takeIf{it.isNotBlank()&&it!="null"}
        val viaLabel=when(via){"tunnel"->"隧道";"lan"->"局域网";"local"->"本机";else->null}?.let{ if(src!=null)"$src · $it" else it }
        val viaColor=via?.let{getColor(when(it){"tunnel"->R.color.amber;"lan"->R.color.green;else->R.color.muted})}
        if (viaLabel!=null && viaColor!=null) {
            val span=android.text.SpannableString("$kind · $viaLabel")
            span.setSpan(android.text.style.ForegroundColorSpan(typeColor),0,kind.length,android.text.Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
            span.setSpan(android.text.style.ForegroundColorSpan(viaColor),kind.length+3,span.length,android.text.Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
            type.text=span
        } else { type.text=kind; type.setTextColor(typeColor) }
        message.setTextColor(getColor(when(kind){"错误"->R.color.red;"警告"->R.color.amber;"GET","POST","PUT","PATCH","DELETE"->R.color.fg_soft;else->R.color.fg_soft}))
        val cleaned=if(endpoint==null){ val stripped=Regex("^\\[[IWE]\\] \\[[^\\]]*\\]\\s*").replace(body,"").replace(Regex("\\[[0-9a-f]{16}\\]\\s*"),"").trim(); stripped.ifBlank { body.trim() } } else endpoint
        message.text=(cleaned.removePrefix("[错误] ").removePrefix("[警告] ").trim())
        if (detail != null) {
            val panel=view.findViewById<View>(R.id.log_detail)
            val tree=view.findViewById<LinearLayout>(R.id.log_detail_tree)
            var loaded=false
            view.setOnClickListener {
                if (panel.visibility==View.VISIBLE) { panel.visibility=View.GONE; return@setOnClickListener }
                panel.visibility=View.VISIBLE
                if (loaded) return@setOnClickListener
                loaded=true
                tree.removeAllViews()
                val hint=TextView(this); hint.text="正在加载详情…"; hint.setTextColor(getColor(R.color.muted)); hint.textSize=11f; tree.addView(hint)
                request("GET","/api/v1/logs/detail?port=$port&n=$lineNo"){body,error->runOnUiThread{
                    val d=try{JSONObject(body!!)}catch(_:Exception){null}
                    val det=d?.optJSONObject("detail")
                    tree.removeAllViews()
                    if(error!=null||det==null){hint.text=if(error!=null)"详情加载失败：$error" else "这条日志没有接口详情";hint.visibility=View.VISIBLE}
                    else{hint.visibility=View.GONE
                        det.optString("via")?.takeIf{it.isNotBlank()}?.let{v->
                            val viaRow=TextView(this); viaRow.textSize=12f; viaRow.setPadding(dp(6),dp(6),dp(6),dp(2))
                            val dsrc=det.optString("src").takeIf{it.isNotBlank()&&it!="null"}
                            val label=when(v){"tunnel"->"隧道";"lan"->"局域网";"local"->"本机";else->v}.let{ if(dsrc!=null)"$dsrc · $it" else it }
                            val viaRowSpan=android.text.SpannableString("接口类型 · $label")
                            viaRowSpan.setSpan(android.text.style.ForegroundColorSpan(getColor(R.color.muted)),0,4,android.text.Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
                            viaRowSpan.setSpan(android.text.style.ForegroundColorSpan(getColor(when(v){"tunnel"->R.color.amber;"lan"->R.color.green;else->R.color.muted})),5,viaRowSpan.length,android.text.Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
                            viaRow.text=viaRowSpan; tree.addView(viaRow)}
                        renderDetailField(tree,"输入",det.opt("in"));renderDetailField(tree,"输出",det.opt("out"))}
                }}
            }
        }
        return view
    }

    // ---- 定时任务页：pager 第 3 页。清单来自守护 GET /api/v1/schedule/tasks（只读本地排班与运行记录，秒回）；
    // 点整张任务卡弹运行流水（GET /api/v1/schedule/tasks/{id}）。管理四件事——开关（点开关本身）、
    // 改时刻、立即运行、删除（删除=从排班里摘掉并且这条不再出现在列表里；任务本体仍归守护代码，要找回只能走守护侧 restore 接口）。 ----
    private var schedulePage: View? = null
    private val scheduleBusy = java.util.concurrent.ConcurrentHashMap<String, Boolean>()  // "id:动作" 在飞，防同任务重复点

    private fun buildSchedulePage(): View {
        val root = LayoutInflater.from(this).inflate(R.layout.page_schedule, null)
        root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).onRefresh = { loadSchedule(root) }
        schedulePage = root
        loadSchedule(root)   // 建页即查：接口不碰上游，慢不了
        return root
    }

    /** 拉排班清单。首帧先挂加载卡，拿到回包才换内容，绝不提前下"没有任务"的结论。 */
    private fun loadSchedule(root: View) {
        val wasRefreshing = root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).isRefreshing
        val list = root.findViewById<ViewGroup>(R.id.schedule_list)
        val err = root.findViewById<TextView>(R.id.schedule_error)
        err.visibility = View.GONE; err.text = ""
        applyCardFlow(list, 330, 4)   // 平板任务卡横向铺开（内容多，每列至少 330dp）；手机列数为 1
        if (list.childCount == 0) showLoading(list, "正在读取排班…", 132)
        request("GET", "/api/v1/schedule/tasks") { body, e -> runOnUiThread {
            if (wasRefreshing) root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).finishRefresh()
            if (e != null) {   // 清单读取失败：旧行留着比清空更稳，只在顶部说明这次没刷上
                if (list.childCount == 0) list.removeAllViews()
                err.text = "定时任务加载失败：$e"; err.visibility = View.VISIBLE; return@runOnUiThread
            }
            try {
                val tasks = JSONObject(body ?: "").optJSONArray("tasks") ?: JSONArray()
                list.removeAllViews()
                // 清单接口=排班本身：已删除的任务守护侧就不返回了，App 不再自己过滤（2026-09-27 两边对齐）
                for (i in 0 until tasks.length()) {
                    val t = tasks.optJSONObject(i) ?: continue
                    addFlowCard(list, scheduleRow(t, list))
                }
                if (tasks.length() == 0) line(list, "守护里没有排班任务", R.color.muted, 12.5f, padTop = 8)
            } catch (ex: Exception) { err.text = "返回解析失败：${ex.message}"; err.visibility = View.VISIBLE }
        } }
    }

    /** 一任务一卡：开关、改时刻、立即运行、删除。清单只feedFile未删除的任务，这里不再分支判断已删除。 */
    private fun scheduleRow(t: JSONObject, list: ViewGroup): View {
        val row = LayoutInflater.from(this).inflate(R.layout.view_schedule_row, list, false)
        val id = t.optString("id")
        val name = t.optString("name", id)
        val enabled = t.optBoolean("enabled")
        val sw = row.findViewById<Switch>(R.id.sch_switch)
        // 卡片上的标题最多 8 个字，超出的用省略号收尾（2026-10-30 用户要求）；弹窗与提示里仍用全名
        row.findViewById<TextView>(R.id.sch_name).text = if (name.length > 8) name.take(8) + "…" else name
        val tag = t.optString("tag")
        val tagTv = row.findViewById<TextView>(R.id.sch_tag)
        if (tag.isNotBlank()) { tagTv.text = tag; tagTv.visibility = View.VISIBLE }
        else tagTv.visibility = View.GONE
        // 有 AI 参与的班次（守护接口 ai=true）打「AI」角标；没有就不占位
        val aiTv = row.findViewById<TextView>(R.id.sch_ai)
        if (t.optBoolean("ai")) aiTv.visibility = View.VISIBLE else aiTv.visibility = View.GONE
        row.findViewById<TextView>(R.id.sch_purpose).text = t.optString("purpose")
        sw.isChecked = enabled
        sw.alpha = if (enabled) 1f else 0.45f
        sw.isEnabled = !scheduleBusy.containsKey("$id:enabled")
        // 点击分工：开关本身=启用/停用，「改时刻」那颗字样按钮=改时刻，卡片其余地方（含时刻那一格）=跳执行情况
        sw.isClickable = true
        sw.setOnClickListener { postScheduleEnabled(row, id, name, sw.isChecked) }
        row.findViewById<TextView>(R.id.sch_time).text = t.optString("time", "--:--")
        row.findViewById<TextView>(R.id.sch_time).alpha = if (enabled) 1f else 0.45f
        row.findViewById<TextView>(R.id.sch_next).text = scheduleNextText(t)
        val editable = t.optBoolean("timeEditable")
        val editChip = row.findViewById<ImageView>(R.id.sch_time_edit)
        editChip.visibility = if (editable) View.VISIBLE else View.GONE
        if (editable) editChip.also { pressScale(it) }.setOnClickListener {
            if (swipeLocked()) return@setOnClickListener
            promptScheduleTime(t)
        }
        else editChip.setOnClickListener(null)
        // 滑动隔离：滑走时落在定时任务行上的那一下不许把详情窗口弹出来
        tapOnly(row) { showScheduleDetail(id, name) }
        val lastTv = row.findViewById<TextView>(R.id.sch_last)
        val lastAt = if (t.isNull("lastRunAt")) 0L else t.optLong("lastRunAt")
        if (lastAt <= 0L) {
            lastTv.text = "还没有跑过 · 可点下面立即运行试一次"; lastTv.setTextColor(getColor(R.color.muted_dim))
        } else {
            val ok = t.optBoolean("lastOk")
            lastTv.text = "上次 ${fmtTs(lastAt)} · ${triggerText(t.optString("lastTrigger"))} · ${if (ok) "成功" else "失败"}"
            lastTv.setTextColor(getColor(if (ok) R.color.green else R.color.amber))
        }
        val resTv = row.findViewById<TextView>(R.id.sch_result)
        val res = t.optString("lastResult")
        resTv.text = res
        resTv.visibility = if (res.isBlank()) View.GONE else View.VISIBLE
        resTv.setTextColor(getColor(if (lastAt <= 0L || t.optBoolean("lastOk")) R.color.muted_dim else R.color.amber))
        val btn = row.findViewById<ImageView>(R.id.sch_run)
        val runBusy = scheduleBusy.containsKey("$id:run")
        btn.alpha = if (runBusy) 0.45f else 1f; btn.isEnabled = !runBusy
        btn.setOnClickListener { postScheduleRun(btn, id, name) }
        return row
    }

    /** 下次运行那一行：停用与未知两种情况分开说，null（未知）不许当成 false 渲染。 */
    private fun scheduleNextText(t: JSONObject): String {
        if (!t.optBoolean("enabled")) return "已停用 · 到点也不会跑"
        val label = t.optString("scheduleLabel")
        if (t.isNull("nextRunAt")) return label
        val next = t.optLong("nextRunAt")
        val tail = if (!t.isNull("doneToday") && t.optBoolean("doneToday")) " · 今天已跑过" else ""
        return "$label · 下次 ${fmtTs(next)}（${fmtIn(next)}）$tail"
    }

    /** 这一班是谁触发的：守护给的英文口径，App 翻成人话，未知值不猜。 */
    private fun triggerText(trig: String): String = when (trig) {
        "manual" -> "手动"; "startup" -> "启动补跑"; "retry" -> "失败重试"; "schedule" -> "到点"; else -> trig
    }

    /**
     * 点任务卡看执行情况：清单只带最后一次，完整流水走 GET /api/v1/schedule/tasks/{id}。
     * 打开即先挂"正在读"，回包前不给任何结论。
     */
    private fun showScheduleDetail(id: String, name: String) {
        val root = LayoutInflater.from(this).inflate(R.layout.dialog_schedule_detail, null)
        val d = showDialog(root)
        val state = root.findViewById<TextView>(R.id.schd_state)
        val runsBox = root.findViewById<LinearLayout>(R.id.schd_runs)
        val scroll = root.findViewById<View>(R.id.schd_scroll)
        val empty = root.findViewById<TextView>(R.id.schd_empty)
        root.findViewById<TextView>(R.id.dg_title).text = name
        state.text = "正在读这台守护的运行记录…"
        scroll.visibility = View.GONE; empty.visibility = View.GONE
        root.findViewById<TextView>(R.id.schd_close).also { pressScale(it) }.setOnClickListener { d.dismiss() }
        d.show()   // showDialog 只造不显示，忘了这句就是"点了没反应"
        request("GET", "/api/v1/schedule/tasks/$id") { body, e -> runOnUiThread {
            if (!d.isShowing) return@runOnUiThread   // 已经关掉的弹窗不回头改已脱离的视图
            if (e != null) { state.text = "读不到执行情况：$e"; return@runOnUiThread }
            try {
                paintScheduleDetail(JSONObject(body ?: ""), state, runsBox, scroll, empty)
            } catch (ex: Exception) { state.text = "返回解析失败：${ex.message}" }
        } }
    }

    private fun paintScheduleDetail(o: JSONObject, state: TextView, runsBox: LinearLayout, scroll: View, empty: TextView) {
        val t = o.optJSONObject("task") ?: JSONObject()
        val sb = StringBuilder()
        sb.append(if (t.optBoolean("enabled")) t.optString("scheduleLabel") else "已停用 · " + t.optString("scheduleLabel"))
        if (!t.isNull("nextRunAt")) {
            val next = t.optLong("nextRunAt")
            sb.append(" · 下次 ").append(fmtTs(next)).append("（").append(fmtIn(next)).append("）")
        }
        if (!t.isNull("doneToday")) sb.append(if (t.optBoolean("doneToday")) " · 今天已交差" else " · 今天还没跑")
        val stats = o.optJSONObject("runStats")
        if (stats != null && stats.optInt("kept") > 0) {
            sb.append("\n最近 ").append(stats.optInt("kept")).append(" 次：成功 ").append(stats.optInt("ok"))
                .append(" · 失败 ").append(stats.optInt("fail"))
        }
        // 记忆提炼这类任务还会带自己的身份（专用会话），没有流水时至少知道该去哪看后续
        val scratch = t.optJSONObject("detail")?.optString("scratchSessionId").orEmpty()
        if (scratch.isNotBlank()) sb.append("\n提炼会话：").append(scratch)
        state.text = sb.toString()
        runsBox.removeAllViews()
        val runs = o.optJSONArray("runs") ?: JSONArray()
        if (runs.length() == 0) {
            empty.text = "这台守护还没留它的运行记录：刚登记、刚被删除过，或还没到点。可点「立即运行」试一次。"
            empty.visibility = View.VISIBLE; scroll.visibility = View.GONE
            return
        }
        empty.visibility = View.GONE; scroll.visibility = View.VISIBLE
        for (i in 0 until runs.length()) {
            val r = runs.optJSONObject(i) ?: continue
            val ok = r.optBoolean("ok")
            val secs = if (r.isNull("seconds")) "" else " · ${r.optDouble("seconds")}s"
            line(runsBox, "${fmtTs(r.optLong("at"))} · ${triggerText(r.optString("trigger"))} · ${if (ok) "成功" else "失败"}$secs",
                if (ok) R.color.green else R.color.red, 11.5f, mono = true, padTop = if (i == 0) 0 else 10)
            val res = r.optString("result")
            if (res.isNotBlank()) line(runsBox, res, if (ok) R.color.muted_dim else R.color.amber, 10.5f, padTop = 2)
        }
    }

    private fun fmtTs(ms: Long): String =
        if (ms <= 0L) "--" else SimpleDateFormat("MM-dd HH:mm", Locale.CHINA).format(Date(ms))

    /** 秒 → "MM:SS"，番茄钟中心数字专用。 */
    private fun fmtClock(sec: Int): String {
        val s = sec.coerceAtLeast(0)
        return "%d:%02d".format(s / 60, s % 60)
    }

    private fun fmtIn(ms: Long): String {
        var left = ((ms - System.currentTimeMillis()) / 1000L).coerceAtLeast(0L)
        val d = left / 86400; left %= 86400
        val h = left / 3600; left %= 3600
        val m = left / 60
        return if (d > 0L) "${d}天${h}小时后" else if (h > 0L) "${h}小时${m}分后" else if (m > 0L) "${m}分后" else "不到 1 分钟后"
    }

    /** 开关：写守护侧持久化排班，回包后重读清单——真相永远来自守护，App 不留本地影子状态。 */
    private fun postScheduleEnabled(row: View, id: String, name: String, on: Boolean) {
        if (scheduleBusy.putIfAbsent("$id:enabled", true) != null) return
        val sw = row.findViewById<Switch>(R.id.sch_switch)
        sw.isEnabled = false
        request("POST", "/api/v1/schedule/tasks/$id/enabled", JSONObject().put("enabled", on).toString()) { _, e -> runOnUiThread {
            scheduleBusy.remove("$id:enabled")
            if (e != null) { sw.isEnabled = true; iconlessToast("「$name」开关没改成：$e",Toast.LENGTH_LONG) }
            schedulePage?.let { loadSchedule(it) }
        } }
    }

    /** 改时刻：校验交给守护（它才知道这个任务能不能改时刻），失败原因原样上屏。 */
    private fun promptScheduleTime(t: JSONObject) {
        val root = LayoutInflater.from(this).inflate(R.layout.dialog_form, null)
        val d = showDialog(root)
        root.findViewById<TextView>(R.id.dg_title).text = "运行时刻 · ${t.optString("name", t.optString("id"))}"
        val input = root.findViewById<EditText>(R.id.dg_input)
        input.filters = arrayOf(android.text.InputFilter.LengthFilter(5))
        input.setText(t.optString("time"))
        input.hint = "HH:MM，24 小时制，例如 03:30"
        input.setSelection(input.text.length)
        input.requestFocus()
        root.findViewById<TextView>(R.id.dg_cancel).apply { text = "取消"; setOnClickListener { d.dismiss() } }
        root.findViewById<TextView>(R.id.dg_ok).apply {
            text = "保存"
            setOnClickListener {
                val v = input.text.toString().trim()
                if (v.isEmpty()) iconlessToast("先填上时刻，例如 03:30",Toast.LENGTH_SHORT)
                else { d.dismiss(); postScheduleTime(t.optString("id"), v) }
            }
        }
        d.window?.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE)
        d.show()
    }

    private fun postScheduleTime(id: String, value: String) {
        if (scheduleBusy.putIfAbsent("$id:time", true) != null) return
        request("POST", "/api/v1/schedule/tasks/$id/time", JSONObject().put("time", value).toString()) { body, e -> runOnUiThread {
            scheduleBusy.remove("$id:time")
            val why = e ?: try { JSONObject(body ?: "").optString("message") } catch (_: Exception) { "" }
            if (why.isNotBlank()) iconlessToast("时刻没改成：$why",Toast.LENGTH_LONG)
            schedulePage?.let { loadSchedule(it) }
        } }
    }

    /**
     * 立即运行：守护当场跑一次并同步等结果，HTTP 200 只代表"跑完了"，成败看 task.lastOk；
     * 与定时那一路共用同一把任务锁，绝不双跑。客户端读超时给到 320 秒——情绪面抓取实测
     * 十几到几十秒，守护侧硬上限 300 秒，短了会把还在跑的任务误报成失败。
     */
    private fun postScheduleRun(btn: ImageView, id: String, name: String) {
        if (scheduleBusy.putIfAbsent("$id:run", true) != null) return
        btn.alpha = 0.45f; btn.isEnabled = false
        request("POST", "/api/v1/schedule/tasks/$id/run", "{}", 320000) { body, e -> runOnUiThread {
            scheduleBusy.remove("$id:run")
            btn.alpha = 1f; btn.isEnabled = true
            if (e != null) {
                iconlessToast("「$name」没跑起来：$e",Toast.LENGTH_LONG)
            } else {
                val resp = try { JSONObject(body ?: "") } catch (_: Exception) { null }
                val task = resp?.optJSONObject("task")
                val secs = if (resp != null && !resp.isNull("seconds")) resp.optDouble("seconds") else 0.0
                if (task == null) iconlessToast("「$name」跑完了，但回包没有任务状态",Toast.LENGTH_LONG)
                else if (task.optBoolean("lastOk")) iconlessToast("「$name」跑完了（${fmtSeconds(secs)}）",Toast.LENGTH_SHORT)
                else iconlessToast("「$name」跑失败了：${task.optString("lastResult", "无原因")}",Toast.LENGTH_LONG)
            }
            schedulePage?.let { loadSchedule(it) }
        } }
    }

    private fun fmtSeconds(sec: Double): String =
        if (sec.isNaN() || sec <= 0.0) "--" else if (sec >= 60.0) "%.1f 分钟".format(sec / 60.0) else "%.1f 秒".format(sec)

    // ---- 接口详情树渲染（草稿 api-detail-draft.html 的原生实现） ----
    private fun detailColor(v:Any?):Int = when {
        v==null -> getColor(R.color.muted)
        v is Boolean -> getColor(R.color.amber)
        v is Number -> getColor(R.color.purple)
        v is String -> getColor(R.color.green)
        else -> getColor(R.color.white)
    }
    private fun detailValueText(v:Any?):String = when {
        v==null -> "null"
        v is String -> { val s=v; if(s.isEmpty()) "\"\"" else s }
        v is Double -> if(v==v.toLong().toDouble() && kotlin.math.abs(v)<1e15) v.toLong().toString() else v.toString()
        else -> v.toString()
    }
    private fun detailSummary(key:String, v:Any?):String = when {
        v is JSONObject -> if(v.length()==0) "$key · 对象{}" else "$key · 对象{${v.length()}}"
        v is JSONArray -> "$key · 数组[${v.length()}]"
        else -> key
    }
    /** 一个字段行：对象/数组是可点折叠的父行，其余是键值叶行。 */
    private fun detailRow(key:String, v:Any?, depth:Int):View {
        val row=TextView(this)
        row.setPadding(dp(6+depth*12), dp(2), dp(6), dp(2))
        row.textSize=12f
        row.typeface=android.graphics.Typeface.MONOSPACE
        if(v is JSONObject || v is JSONArray) {
            val empty=(v is JSONObject && v.length()==0)||(v is JSONArray && v.length()==0)
            if(empty) { row.text="${detailSummary(key,v)} （空）"; row.setTextColor(getColor(R.color.muted)); return row }
            row.setTextColor(getColor(R.color.accent))
            row.setOnClickListener {
                val tag=row.tag as? View ?: return@setOnClickListener
                val open=tag.visibility==View.VISIBLE
                tag.visibility=if(open) View.GONE else View.VISIBLE
                row.text=(if(open) "▸ " else "▾ ")+detailSummary(key,v)
            }
            row.text="▾ "+detailSummary(key,v)
            val container=LinearLayout(this).apply{orientation=LinearLayout.VERTICAL}
            if(v is JSONObject) { for(k in v.keys()) container.addView(detailRow(k, v.opt(k), depth+1)) }
            else if(v is JSONArray) { for(i in 0 until v.length()) container.addView(detailRow("[$i]", v.opt(i), depth+1)) }
            row.tag=container
            val wrap=LinearLayout(this).apply{orientation=LinearLayout.VERTICAL; addView(row); addView(container)}
            // 默认只展开最外层：depth 0 展开，更深一律折叠
            if(depth>0) { container.visibility=View.GONE; row.text="▸ "+detailSummary(key,v) }
            return wrap
        }
        // 截断标记按草稿样式提示
        if(key=="_truncated" && v==true) { row.text="⚠ 内容过大，已截断"; row.setTextColor(getColor(R.color.amber)); return row }
        if(key=="_bytes") { row.text="$key · ${detailValueText(v)} 字节"; row.setTextColor(detailColor(v)); return row }
        if(key=="_text") { row.text="原文前段："+detailValueText(v); row.setTextColor(getColor(R.color.white)); return row }
        if(key=="_hint") { row.text="（静态资源 "+detailValueText(v)+"）"; row.setTextColor(getColor(R.color.muted)); return row }
        row.text="$key  "+detailValueText(v)
        row.setTextColor(detailColor(v))
        row.setTextIsSelectable(true)
        return row
    }
    /** 输入/输出两段：值非空时渲染成树，空值显示占位。 */
    private fun renderDetailField(parent:LinearLayout, title:String, value:Any?) {
        val head=TextView(this)
        head.text=title
        head.textSize=12f
        head.typeface=android.graphics.Typeface.DEFAULT_BOLD
        head.setTextColor(getColor(R.color.muted))
        head.setPadding(dp(6), dp(6), dp(6), dp(2))
        parent.addView(head)
        if(value==null || (value is JSONObject && value.length()==0)) {
            val empty=TextView(this)
            empty.text="（无）"
            empty.textSize=12f
            empty.setTextColor(getColor(R.color.muted))
            empty.setPadding(dp(12), dp(2), dp(6), dp(2))
            parent.addView(empty)
            return
        }
        parent.addView(detailRow("请求", value, 0))
    }
    private fun formatTimestamp(value:String?):String { if(value.isNullOrBlank()) return "—"; return try {
        if(value.endsWith("Z")) { val parser=SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss.SSSX",Locale.US); parser.timeZone=TimeZone.getTimeZone("UTC"); val date=try { parser.parse(value) } catch(_:Exception) { val p2=SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ssX",Locale.US); p2.timeZone=TimeZone.getTimeZone("UTC"); p2.parse(value) }; SimpleDateFormat("MM-dd HH:mm",Locale.US).format(date ?: Date()) }
        else { val norm=value.replace('T',' '); val date=try { SimpleDateFormat("yyyy-MM-dd HH:mm:ss.SSS",Locale.US).parse(norm) } catch(_:Exception) { SimpleDateFormat("yyyy-MM-dd HH:mm:ss",Locale.US).parse(norm) }; SimpleDateFormat("MM-dd HH:mm",Locale.US).format(date ?: Date()) }
    } catch(_:Exception) { value.take(19).replace('T',' ') } }
    private fun control(path:String, root: View? = null, id: String? = null, opView: TextView? = null){request("POST",path){body,e->runOnUiThread{opView?.buttonLoading(false);val operation=path.substringAfterLast('/');val ok=e==null&&(try{JSONObject(body?:"").optBoolean("ok",true)}catch(_:Exception){false});iconlessToast(if(ok)(if(operation=="stop")"服务已停止" else "服务已启动") else "操作失败：${e ?: "后端未确认状态"}",Toast.LENGTH_SHORT); if(e==null && root!=null) applyStateSnapshot(root,id,body)}}}

    // ---- 日志页实时流（SSE）：一条长连接挂在日志页上，新请求亚秒级出现，替代手动刷新 ----
    private fun startLogStream(port: Int, onLine: (String, JSONObject?) -> Unit) {
        val gen = ++logStreamGen
        executor.execute {
            try { baseReady.await(3, TimeUnit.SECONDS) } catch (_: InterruptedException) {}
            val base = resolvedBase ?: return@execute
            val c = try { URL("$base/api/v1/logs/stream?port=$port&tail=0").openConnection() as HttpURLConnection } catch (_: Exception) { return@execute }
            synchronized(logStreamLock) { if (gen != logStreamGen) { c.disconnect(); return@execute }; logStreamConn = c }
            var rejected = false  // 4xx=守护明确不供这个口的流（如临时服务不在清单），重连只会每 2 秒刷一次 400
            try {
                c.connectTimeout = 8000
                c.readTimeout = 35000   // 守护每 15 秒推一条心跳；35 秒无数据才算断流
                c.setRequestProperty("Accept", "text/event-stream")
                c.setRequestProperty("X-Android-ID", deviceId())
                val code = c.responseCode
                if (code !in 200..299) { rejected = code in 400..499; throw java.io.IOException("HTTP $code") }
                val reader = c.inputStream.bufferedReader(Charsets.UTF_8)
                val data = StringBuilder()
                while (gen == logStreamGen) {
                    val line = reader.readLine() ?: break
                    if (line.startsWith("data:")) { data.append(line.removePrefix("data:").trimStart()); continue }
                    if (line.isNotEmpty()) continue  // ": ping" 心跳等注释行
                    if (data.isEmpty()) continue
                    val payload = data.toString(); data.setLength(0)
                    var raw = ""; var det: JSONObject? = null
                    try { val o = JSONObject(payload); raw = o.optString("line"); det = o.optJSONObject("detail") } catch (_: Exception) {}
                    if (raw.isNotEmpty()) onLine(raw, det)
                }
            } catch (_: Exception) {
            } finally {
                synchronized(logStreamLock) { if (logStreamConn === c) logStreamConn = null }
                try { c.disconnect() } catch (_: Exception) {}
            }
            if (gen != logStreamGen) return@execute
            if (rejected) {  // 守护不供这个端口的流：说清楚，不再重连轰炸
                onLine("— 该服务没有实时日志流（端口不在守护服务清单内）—", null)
                return@execute
            }
            onLine("— 实时连接断开，2 秒后重连 —", null)
            try { Thread.sleep(2000) } catch (_: InterruptedException) { return@execute }
            startLogStream(port, onLine)
        }
    }

    private fun stopLogStream() {
        logStreamGen++
        synchronized(logStreamLock) { try { logStreamConn?.disconnect() } catch (_: Exception) {}; logStreamConn = null }
    }

    private fun request(method:String,path:String,done:(String?,String?)->Unit) = request(method, path, null, 15000, done)

    /** JSONObject → String Map（词典缓存用）。 */
    private fun JSONObject?.strMap(): Map<String, String> {
        if (this == null) return emptyMap()
        val m = LinkedHashMap<String, String>(); val it = keys()
        while (it.hasNext()) { val k = it.next(); m[k] = optString(k) }
        return m
    }

    // body 非空时按 JSON 提交（改名、删除这类写操作要用）
    // 开屏探测定下的 resolvedBase 直接用，不再逐请求试地址——这也是点目录卡 3 秒的根因。
    // readTimeoutMs：默认 15 秒；额度页实时刷新要等各家供应商接口（实测 5~25 秒），单独放到 30 秒。
    private fun request(method:String,path:String,body:String?=null,readTimeoutMs:Int=15000,done:(String?,String?)->Unit){executor.execute{
        // 开屏探测还没出结果就等它（最多 3 秒），保证第一批请求也用上已选定的地址
        try { baseReady.await(3, TimeUnit.SECONDS) } catch (_: InterruptedException) {}
        var base = resolvedBase
        // 冷启动探测失败（局域网、公网同时不可达）时在请求路径上补探一次，之后仍失败才报未连接
        if (base == null) { synchronized(baseRetryLock) { if (resolvedBase == null) { resolvedBase = probeBase(); baseReady.countDown() }; base = resolvedBase } }
        if (base == null) { done(null, "未连接守护程序"); return@execute }
        try{val c=URL("$base$path").openConnection() as HttpURLConnection;c.requestMethod=method;c.connectTimeout=2500;c.readTimeout=readTimeoutMs;c.setRequestProperty("Accept","application/json");c.setRequestProperty("X-Android-ID",deviceId());if(body!=null){c.doOutput=true;c.setRequestProperty("Content-Type","application/json");c.outputStream.use{it.write(body.toByteArray(Charsets.UTF_8))}};val code=c.responseCode;val st=if(code in 200..299)c.inputStream else c.errorStream;val resp=st?.bufferedReader()?.use{it.readText()};if(code in 200..299){done(resp,null);return@execute};val msg=try{if(resp!=null)JSONObject(resp).optString("message").ifBlank{"HTTP $code"}else"HTTP $code"}catch(_:Exception){"HTTP $code"};if(resp!=null){done(resp,msg);return@execute};done(null,msg)}catch(e:Exception){if(base==tunnelBase) executor.execute{reprobeLan()};done(null,e.message?:"网络错误")}}}
    // ===== TTS 页（script_audio）：文案逐句合成、按句序连续播放 =====
    // 真相源是守护 GET /api/v1/script-audio：每句独立音频（url + seconds），不预拼整轨；
    // 播放按句序推进、高亮=正在播的那句；点句=从该句开始往后播；导出时才按序合并成整轨。
    private var scriptAudioPage: View? = null
    private var saPlayer: ExoPlayer? = null          // 单播放器整句列表：一条管线播到底，句间无缝
    private var saPlaying = false
    private var saData: JSONObject? = null
    private var saIds: List<Int> = emptyList()       // 本次播放的句序（已合成句的 id）
    private var saIdx = -1                           // saIds 里正在播的下标
    private var saHighlight = -1
    private val saBusy = java.util.concurrent.ConcurrentHashMap<Int, Boolean>()

    private fun openScriptAudioPage() {
        val view = buildScriptAudioPage()
        openPage("script_audio", view, onLeave = { stopSaPlayer() })
    }

    private fun buildScriptAudioPage(): View {
        val root = LayoutInflater.from(this).inflate(R.layout.page_script_audio, null)
        root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).onRefresh = { loadScriptAudio(root) }
        scriptAudioPage = root
        loadScriptAudio(root)
        return root
    }

    /** 拉整包状态；批量任务在跑时每 3 秒自动再拉一次（进度只认守护回包，不自己数）。 */
    private fun loadScriptAudio(root: View) {
        val pull = root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh)
        val wasRefreshing = pull.isRefreshing
        request("GET", "/api/v1/script-audio") { body, e -> runOnUiThread {
            if (wasRefreshing) pull.finishRefresh()
            if (scriptAudioPage !== root) return@runOnUiThread
            if (e != null) {
                if (saData == null) {
                    val err = root.findViewById<TextView>(R.id.sa_error)
                    err.text = "TTS 加载失败：$e"; err.visibility = View.VISIBLE
                    showLoading(root.findViewById(R.id.sa_list) as ViewGroup, "正在读取 TTS…", 132)
                }
                return@runOnUiThread
            }
            try {
                saData = JSONObject(body ?: "")
                renderScriptAudio(root)
            } catch (ex: Exception) {
                val err = root.findViewById<TextView>(R.id.sa_error)
                err.text = "返回解析失败：${ex.message}"; err.visibility = View.VISIBLE
            }
            if (saData?.optJSONObject("job")?.optBoolean("running") == true)
                root.postDelayed({ if (scriptAudioPage === root) loadScriptAudio(root) }, 3000)
        } }
    }

    private fun renderScriptAudio(root: View) {
        val d = saData ?: return
        val scroll = root.findViewById<ScrollView>(R.id.sa_scroll)
        val savedScroll = scroll?.scrollY ?: 0
        root.findViewById<TextView>(R.id.sa_error).visibility = View.GONE
        // 总体基调（每一句都生效）：最上面一张卡，值直接显示，右侧图标进设置
        val toneTv = root.findViewById<TextView>(R.id.sa_tone_value)
        val tone = d.optString("tone")
        toneTv.text = tone.ifBlank { "未设置 · 点右侧设置" }
        root.findViewById<ImageView>(R.id.sa_tone_edit).also { pressScale(it) }.setOnClickListener { saToneDialog(root) }
        val list = root.findViewById<LinearLayout>(R.id.sa_list)
        list.removeAllViews()
        // 播放条：有已合成句就挂出来（每句独立音频，按句序连续播）
        val arrAll = d.optJSONArray("sentences") ?: JSONArray()
        val readyCount = (0 until arrAll.length()).count { arrAll.optJSONObject(it)?.optString("status") == "ready" }
        val player = root.findViewById<View>(R.id.sa_player)
        player.visibility = if (readyCount > 0) View.VISIBLE else View.GONE
        if (readyCount > 0) {
            val playBtn = root.findViewById<ImageView>(R.id.sa_play)
            playBtn.setImageResource(if (saPlaying) R.drawable.ic_sa_pause else R.drawable.ic_sa_play)
            playBtn.setOnClickListener { if (saPlaying) pauseSaTrack(root) else startSaTrack(root, null) }
            root.findViewById<ImageView>(R.id.sa_export).also { pressScale(it) }.setOnClickListener { saExport(root) }
            val missing = arrAll.length() - readyCount
            val fill = root.findViewById<ImageView>(R.id.sa_fill)
            fill.visibility = if (missing > 0) View.VISIBLE else View.GONE
            fill.setOnClickListener {
                request("POST", "/api/v1/script-audio/generate-all", "{}", 15000) { _, e -> runOnUiThread {
                    if (e != null) iconlessToast("批量生成启动失败：$e",Toast.LENGTH_SHORT)
                    loadScriptAudio(root)
                } }
            }
            updateSaTime(root)
        }
        // 批量进度行
        val job = d.optJSONObject("job")
        val jobTv = root.findViewById<TextView>(R.id.sa_job)
        if (job != null && job.optBoolean("running")) {
            jobTv.visibility = View.VISIBLE
            jobTv.text = if (job.optBoolean("stop")) "正在取消：当前句跑完即停…"
                else "批量合成中：第 ${job.optInt("current")} 句（已完成 ${job.optInt("done")}/${job.optInt("total")}）· 点击取消"
            jobTv.setOnClickListener {
                if (job.optBoolean("stop")) return@setOnClickListener
                request("POST", "/api/v1/script-audio/stop", "{}", 10000) { _, e -> runOnUiThread {
                    if (e != null) iconlessToast("取消失败：$e",Toast.LENGTH_SHORT)
                    else iconlessToast("已请求取消，当前句跑完即停",Toast.LENGTH_SHORT)
                    loadScriptAudio(root)
                } }
            }
        } else jobTv.visibility = View.GONE
        val sentences = d.optJSONArray("sentences") ?: JSONArray()
        if (sentences.length() == 0) line(list, "还没有文案：在守护侧导入朗读稿后即可逐句合成", R.color.muted, 12.5f, padTop = 8)
        for (i in 0 until sentences.length()) {
            val s = sentences.optJSONObject(i) ?: continue
            list.addView(saRow(root, s))
        }
        if (sentences.length() > 0) {
            val lastId = sentences.optJSONObject(sentences.length() - 1)?.optInt("id") ?: 0
            val addBtn = TextView(this).apply {
                text = "＋ 在末尾插入文案"; textSize = 12f; setTextColor(getColor(R.color.accent))
                gravity = Gravity.CENTER; background = getDrawable(R.drawable.btn_quiet)
                setPadding(dp(10), dp(10), dp(10), dp(10))
                layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = dp(6) }
            }
            addBtn.setOnClickListener { saInsertDialog(root, lastId) }
            list.addView(addBtn)
        }
        scroll?.post { scroll.scrollTo(0, savedScroll) }
    }

    /** 总体基调：拼在每句语气指令前一起合成；保存后可选立刻全部重生成。 */
    private fun saToneDialog(root: View) {
        val d = saData ?: return
        val et = EditText(this).apply {
            setText(d.optString("tone")); minLines = 2; gravity = Gravity.TOP or Gravity.START
            textSize = 13f; setTextColor(getColor(R.color.white)); setHintTextColor(getColor(R.color.muted_dim))
            background = getDrawable(R.drawable.bg_input); setPadding(dp(10), dp(8), dp(10), dp(8))
        }
        val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(20), dp(4), dp(20), dp(8)) }
        box.addView(TextView(this).apply { setText("音色（整篇统一，只在顶部选这一处；下面的句子不再单独改音色）"); textSize = 11.5f; setTextColor(getColor(R.color.muted_dim)); setPadding(0, 0, 0, dp(4)) })
        val voicesObj = d.optJSONObject("voices") ?: JSONObject()
        val voiceKeys = ArrayList<String>(); val voiceLabels = ArrayList<String>()
        val vit = voicesObj.keys()
        while (vit.hasNext()) { val k = vit.next(); voiceKeys.add(k); voiceLabels.add("$k · ${voicesObj.optString(k)}") }
        val voiceSpinner = Spinner(this)
        voiceSpinner.adapter = ArrayAdapter(this@MainActivity, android.R.layout.simple_spinner_dropdown_item, voiceLabels)
        val curVoiceIdx = voiceKeys.indexOf(d.optJSONObject("defaults")?.optString("voice", "eric"))
        if (curVoiceIdx >= 0) voiceSpinner.setSelection(curVoiceIdx)
        box.addView(voiceSpinner)
        box.addView(TextView(this).apply { setText("总体基调：只保留你输入并保存的这一句（存在守护侧），合成时拼在每句语气前面，对每一句都生效"); textSize = 11.5f; setTextColor(getColor(R.color.muted_dim)); setPadding(0, dp(8), 0, dp(4)) })
        box.addView(et, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT))
        fun saveTone(text: String, regen: Boolean) {
            if (text.isEmpty()) { iconlessToast("基调不能为空",Toast.LENGTH_SHORT); return }
            request("POST", "/api/v1/script-audio/tone",
                JSONObject().put("tone", text)
                    .put("voice", voiceKeys.getOrElse(voiceSpinner.selectedItemPosition) { "eric" })
                    .put("regenerate", regen).toString(), 30_000) { b, e -> runOnUiThread {
                    if (scriptAudioPage !== root) return@runOnUiThread
                    if (e != null) { iconlessToast("基调保存失败：$e",Toast.LENGTH_LONG); return@runOnUiThread }
                    try { saData = JSONObject(b ?: ""); renderScriptAudio(root) }
                    catch (ex: Exception) { loadScriptAudio(root) }
                    iconlessToast(if (regen) "基调已保存，正在按新基调重生成全部句子" else "基调已保存（重生成后生效）",Toast.LENGTH_LONG)
                } }
        }
        val dialog = AlertDialog.Builder(this, R.style.AppDialog).setTitle("总体基调")
            .setView(ScrollView(this).apply { addView(box) })
            .setPositiveButton("保存并重生成全部", null).setNeutralButton("仅保存", null)
            .setNegativeButton("取消", null).create()
        dialog.setOnShowListener {
            dialog.window?.setBackgroundDrawableResource(R.drawable.bg_dialog)
            dialog.getButton(AlertDialog.BUTTON_POSITIVE)?.apply { setTextColor(getColor(R.color.accent)); isAllCaps = false }
            dialog.getButton(AlertDialog.BUTTON_NEUTRAL)?.apply { setTextColor(getColor(R.color.muted)); isAllCaps = false }
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                val t = et.text.toString().trim()
                if (t.isEmpty()) { iconlessToast("基调不能为空",Toast.LENGTH_SHORT); return@setOnClickListener }
                dialog.dismiss(); saveTone(t, true)
            }
            dialog.getButton(AlertDialog.BUTTON_NEUTRAL).setOnClickListener {
                val t = et.text.toString().trim()
                if (t.isEmpty()) { iconlessToast("基调不能为空",Toast.LENGTH_SHORT); return@setOnClickListener }
                dialog.dismiss(); saveTone(t, false)
            }
        }
        dialog.show()
    }

    /** 一句一行：正文可点击跳转播放；状态行如实给时长/缺句/失败原因；右侧按钮=生成（或重生成）+ 语气。 */
    private fun saRow(root: View, s: JSONObject): View {
        val id = s.optInt("id")
        val status = s.optString("status")
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(10), dp(8), dp(10), dp(8))
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { bottomMargin = dp(4) }
        }
        val bodyTv = TextView(this).apply {
            text = s.optString("text"); textSize = 14f; setTextColor(getColor(R.color.white))
            setLineSpacing(0f, 1.12f)
        }
        row.addView(bodyTv, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT))
        val meta = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL; setPadding(0, dp(4), 0, 0) }
        val info = TextView(this).apply { textSize = 11f; setTextColor(getColor(R.color.muted_dim)) }
        info.text = when {
            saBusy.containsKey(id) -> "合成中…（约 10-30 秒）"
            status == "ready" -> "${fmtSec(s.optDouble("seconds"))} · 第 $id 句"
            status == "failed" -> "失败：${s.optString("error").take(40)}"
            else -> "未合成 · 第 $id 句"
        }
        info.setTextColor(getColor(if (status == "failed" && !saBusy.containsKey(id)) R.color.amber else R.color.muted_dim))
        meta.addView(info, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        val genBtn = saIconBtn(R.drawable.ic_sa_regen, if (status == "ready") R.color.accent else R.color.muted) { saSynth(root, id, null) }
        genBtn.isEnabled = !saBusy.containsKey(id)
        genBtn.alpha = if (saBusy.containsKey(id)) 0.4f else 1f
        val tuneBtn = saIconBtn(R.drawable.ic_sa_tune, R.color.muted) { saTuneDialog(root, s) }
        val editBtn = saIconBtn(R.drawable.ic_sa_edit, R.color.muted) { saEditTextDialog(root, id, s.optString("text")) }
        val insBtn = saIconBtn(R.drawable.ic_sa_add, R.color.muted) { saInsertDialog(root, id) }
        val delBtn = saIconBtn(R.drawable.ic_sa_delete, R.color.red) { saDeleteDialog(root, id, s.optString("text")) }
        meta.addView(genBtn); meta.addView(tuneBtn); meta.addView(editBtn); meta.addView(insBtn); meta.addView(delBtn)
        row.addView(meta)
        // 点击正文=从这句开始往后播；再点正在播的这句=停止（2026-11-07 用户报：只能开不能停）。
        // 未合成的句点了就直接合成。
        row.isClickable = true
        row.setOnClickListener {
            if (status != "ready") { saSynth(root, id, null); return@setOnClickListener }
            val curIdx = saPlayer?.currentMediaItemIndex ?: -1
            if (saPlaying && saIds.isNotEmpty() && curIdx in saIds.indices && saIds[curIdx] == id) {
                stopSaPlayer(); saSetPlayIcon(root, false); saSetHighlight(root, -1); updateSaTime(root)
            } else startSaTrack(root, id)
        }
        applySaHighlight(row, id)
        row.tag = id
        return row
    }

    /** 句子行的图标按钮：统一 30dp 方形、简约矢量图标，颜色按用途给（删除=红）。 */
    private fun saIconBtn(icon: Int, tint: Int, onClick: () -> Unit): ImageView = ImageView(this).apply {
        setImageResource(icon)
        imageTintList = android.content.res.ColorStateList.valueOf(getColor(tint))
        scaleType = ImageView.ScaleType.CENTER_INSIDE
        setPadding(dp(6), dp(6), dp(6), dp(6))
        background = getDrawable(R.drawable.btn_quiet)
        layoutParams = LinearLayout.LayoutParams(dp(30), dp(30)).apply { leftMargin = dp(5) }
        setOnClickListener { onClick() }
    }

    /** 编辑这句文案：改完自动按原语气重合成（文本变了音频必然要重跑）。 */
    private fun saEditTextDialog(root: View, id: Int, text: String) {
        val et = EditText(this).apply {
            setText(text); minLines = 2; gravity = Gravity.TOP or Gravity.START
            textSize = 13f; setTextColor(getColor(R.color.white)); setHintTextColor(getColor(R.color.muted_dim))
            background = getDrawable(R.drawable.bg_input); setPadding(dp(10), dp(8), dp(10), dp(8))
        }
        val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(20), dp(4), dp(20), dp(8)) }
        box.addView(TextView(this).apply { setText("编辑第 $id 句文案"); textSize = 12f; setTextColor(getColor(R.color.muted_dim)); setPadding(0, 0, 0, dp(6)) })
        box.addView(et, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT))
        val dialog = AlertDialog.Builder(this, R.style.AppDialog).setTitle("编辑文案")
            .setView(box).setPositiveButton("保存并重生成", null).setNegativeButton("取消", null).create()
        dialog.setOnShowListener {
            dialog.window?.setBackgroundDrawableResource(R.drawable.bg_dialog)
            dialog.getButton(AlertDialog.BUTTON_POSITIVE)?.apply { setTextColor(getColor(R.color.accent)); isAllCaps = false }
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                val t = et.text.toString().trim()
                if (t.isEmpty()) { iconlessToast("文案不能为空",Toast.LENGTH_SHORT); return@setOnClickListener }
                if (saBusy.containsKey(id)) { iconlessToast("这一句正在合成",Toast.LENGTH_SHORT); return@setOnClickListener }
                dialog.dismiss()
                saSynth(root, id, JSONObject().put("text", t))
            }
        }
        dialog.show()
    }

    private fun applySaHighlight(row: View, id: Int) {
        row.background = if (id == saHighlight) android.graphics.drawable.GradientDrawable().apply {
            cornerRadius = dp(10).toFloat()
            setColor((getColor(R.color.accent) and 0x00FFFFFF) or 0x33000000)
        } else null
    }

    private fun saSetHighlight(root: View, id: Int) {
        if (id == saHighlight) return
        saHighlight = id
        val list = root.findViewById<LinearLayout>(R.id.sa_list)
        var target: View? = null
        for (i in 0 until list.childCount) {
            val child = list.getChildAt(i)
            if (child.tag == id) { target = child; applySaHighlight(child, id) }
            else applySaHighlight(child, -1)
        }
        val scroll = root.findViewById<ScrollView>(R.id.sa_scroll)
        if (target != null && scroll != null) {
            val top = target.top; val bottom = target.bottom
            if (top < scroll.scrollY || bottom > scroll.scrollY + scroll.height)
                scroll.smoothScrollTo(0, (top - dp(60)).coerceAtLeast(0))
        }
    }

    /** 播放：所有已合成句装进同一个 ExoPlayer 的播放列表，一条管线播到底。
     *  旧实现是每句一个 MediaPlayer 再链式衔接——setNextMediaPlayer 对网络流不生效，
     *  句尾全落到手动兜底，每句都要重连重缓冲，这就是卡顿断档的根源（成熟播客/有声书
     *  应用都是单播放器 + 列表 + 预取，这里对齐）。startId 非空=从该句开始往后播。 */
    private fun startSaTrack(root: View, startId: Int?) {
        val p0 = saPlayer
        if (startId == null) {   // 播放键：暂停中就直接续播，不从第一句重开
            if (p0 != null && !saPlaying) { p0.play(); return }
            if (p0 != null) return   // 正在播，什么都不用做
        }
        if (startId != null && p0 != null && saIds.isNotEmpty()) {
            val idx = saIds.indexOf(startId)
            if (idx >= 0) { p0.seekTo(idx, 0); p0.play(); return }
        }
        val arr = saData?.optJSONArray("sentences") ?: JSONArray()
        val base = resolvedBase
        val ver = saData?.optLong("updatedAt") ?: 0L   // 带上版本：重生成后不会命中旧流
        val ids = ArrayList<Int>(); val items = ArrayList<MediaItem>()
        for (i in 0 until arr.length()) {
            val s = arr.optJSONObject(i) ?: continue
            if (s.optString("status") != "ready") continue
            val rel = s.optString("url")
            if (rel.isEmpty() || base == null) continue
            val url = base + rel + (if (rel.contains('?')) "&v=$ver" else "?v=$ver")
            ids.add(s.optInt("id"))
            items.add(MediaItem.fromUri(android.net.Uri.parse(url)))
        }
        if (ids.isEmpty()) { iconlessToast("还没有已合成的句子",Toast.LENGTH_SHORT); return }
        stopSaPlayer()
        saIds = ids
        val http = DefaultHttpDataSource.Factory()
            .setUserAgent("DSHServiceManager")
            .setDefaultRequestProperties(mapOf("X-Android-ID" to deviceId()))
        val p = ExoPlayer.Builder(this)
            .setMediaSourceFactory(DefaultMediaSourceFactory(http))
            .build()
        saPlayer = p
        p.addListener(object : Player.Listener {
            override fun onMediaItemTransition(item: MediaItem?, reason: Int) {
                val i = p.currentMediaItemIndex
                saIdx = i
                runOnUiThread {
                    if (i in saIds.indices) saSetHighlight(root, saIds[i])
                    updateSaTime(root)
                }
            }
            override fun onIsPlayingChanged(playing: Boolean) {
                saPlaying = playing
                runOnUiThread { saSetPlayIcon(root, playing) }
            }
            override fun onPlaybackStateChanged(state: Int) {
                if (state == Player.STATE_ENDED) runOnUiThread { finishSaPlayback(root) }
            }
            override fun onPlayerError(error: PlaybackException) {
                runOnUiThread {
                    iconlessToast("播放失败：${error.errorCodeName}",Toast.LENGTH_SHORT)
                    finishSaPlayback(root)
                }
            }
        })
        p.setMediaItems(items, (if (startId != null) ids.indexOf(startId).coerceAtLeast(0) else 0), 0)
        p.prepare()
        p.play()
    }

    private fun finishSaPlayback(root: View) {
        stopSaPlayer()
        saIdx = -1
        saSetPlayIcon(root, false)
        saSetHighlight(root, -1)
        updateSaTime(root)
    }

    private fun saSetPlayIcon(root: View, playing: Boolean) {
        root.findViewById<ImageView>(R.id.sa_play).setImageResource(if (playing) R.drawable.ic_sa_pause else R.drawable.ic_sa_play)
    }

    private fun pauseSaTrack(root: View) {
        saPlayer?.pause()
        saPlaying = false
        saSetPlayIcon(root, false)
    }

    private fun stopSaPlayer() {
        saPlaying = false
        saPlayer?.let { try { it.stop() } catch (_: Exception) {}; try { it.release() } catch (_: Exception) {} }
        saPlayer = null
    }

    private fun updateSaTime(root: View) {
        val tv = root.findViewById<TextView>(R.id.sa_time)
        val all = saData?.optDouble("duration") ?: 0.0
        if (saIds.isEmpty()) {
            val ready = saData?.optInt("ready") ?: 0
            tv.text = "$ready 句已就绪 · 共 ${fmtSec(all)}"
            return
        }
        val k = (saIdx + 1).coerceAtLeast(1)
        tv.text = "第 $k/${saIds.size} 句 · 共 ${fmtSec(all)}"
    }

    private fun fmtSec(v: Double): String = "%d:%02d".format(v.toInt() / 60, v.toInt() % 60)

    /** 单句合成/重生成：可带语气覆盖参数；完成即重画整页（回包就是最新整包状态）。 */
    private fun saSynth(root: View, id: Int, overrides: JSONObject?) {
        if (saBusy.putIfAbsent(id, true) != null) return
        // 换了这句的音频：旧播放器立刻释放，避免继续播着上一版（听起来像"没换音色"）
        stopSaPlayer(); saHighlight = -1; saSetPlayIcon(root, false)
        renderScriptAudio(root)
        val body = JSONObject().put("id", id)
        overrides?.let { o -> val kit = o.keys(); while (kit.hasNext()) { val k = kit.next(); body.put(k, o.get(k)) } }
        request("POST", "/api/v1/script-audio/sentence", body.toString(), 160_000) { b, e -> runOnUiThread {
            saBusy.remove(id)
            if (scriptAudioPage !== root) return@runOnUiThread
            if (e != null) {
                iconlessToast("第 $id 句合成失败：$e",Toast.LENGTH_LONG)
                loadScriptAudio(root)   // 失败详情以守护状态为准，重拉一次把 error 落到行上
                return@runOnUiThread
            }
            stopSaPlayer()   // 这句音频已换新，下次播放重新拉流
            try { saData = JSONObject(b ?: ""); renderScriptAudio(root) }
            catch (ex: Exception) { loadScriptAudio(root) }
        } }
    }

    /** 语气调试：这句的语气指令/语速预填，改完按「按此语气合成」重生成这一句；音色走全局，不在这里改。 */
    private fun saTuneDialog(root: View, s: JSONObject) {
        val id = s.optInt("id")
        val defaults = saData?.optJSONObject("defaults") ?: JSONObject()
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL; setPadding(dp(20), dp(4), dp(20), dp(8))
        }
        box.addView(TextView(this).apply { text = "第 $id 句：${s.optString("text")}"; textSize = 12.5f; setTextColor(getColor(R.color.white)); setPadding(0, 0, 0, dp(8)) })
        box.addView(TextView(this).apply { text = "语气指令"; textSize = 12f; setTextColor(getColor(R.color.muted_dim)); setPadding(0, dp(6), 0, dp(4)) })
        val instructEt = EditText(this).apply {
            setText(if (s.optString("instruct").isNotBlank()) s.optString("instruct") else defaults.optString("instruct"))
            minLines = 2; gravity = Gravity.TOP or Gravity.START; textSize = 13f; setTextColor(getColor(R.color.white))
            background = getDrawable(R.drawable.bg_input); setPadding(dp(10), dp(8), dp(10), dp(8))
        }
        box.addView(instructEt, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT))
        box.addView(TextView(this).apply { text = "语速"; textSize = 12f; setTextColor(getColor(R.color.muted_dim)); setPadding(0, dp(6), 0, dp(4)) })
        val speedValue = TextView(this).apply { textSize = 13f; setTextColor(getColor(R.color.white)) }
        val speedBar = SeekBar(this).apply { max = 15 }
        fun curSpeed(): Double = 0.5 + speedBar.progress * 0.1
        speedBar.setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
            override fun onProgressChanged(sb: SeekBar?, v: Int, fromUser: Boolean) { speedValue.text = fmtSlider(curSpeed()) }
            override fun onStartTrackingTouch(sb: SeekBar?) {}
            override fun onStopTrackingTouch(sb: SeekBar?) {}
        })
        val curSpd = if (s.has("speed") && !s.isNull("speed")) s.optDouble("speed") else defaults.optDouble("speed", 1.0)
        speedBar.progress = (((curSpd - 0.5) / 0.1).toInt()).coerceIn(0, 15)
        speedValue.text = fmtSlider(curSpeed())
        box.addView(speedValue); box.addView(speedBar)
        val dialog = AlertDialog.Builder(this, R.style.AppDialog).setTitle("语气调试")
            .setView(ScrollView(this).apply { addView(box) })
            .setPositiveButton("按此语气合成", null).setNegativeButton("关闭", null).create()
        dialog.setOnShowListener {
            dialog.window?.setBackgroundDrawableResource(R.drawable.bg_dialog)
            dialog.getButton(AlertDialog.BUTTON_POSITIVE)?.apply { setTextColor(getColor(R.color.accent)); isAllCaps = false }
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                if (saBusy.containsKey(id)) { iconlessToast("这一句正在合成",Toast.LENGTH_SHORT); return@setOnClickListener }
                val over = JSONObject()
                    .put("instruct", instructEt.text.toString().trim())
                    .put("speed", curSpeed())
                dialog.dismiss()
                saSynth(root, id, over)
            }
        }
        dialog.show()
    }

    /** 插入文案：在第 afterId 句之后插入（0=最前；最后一句 id=末尾追加）；文本按句读可一次多句。 */
    private fun saInsertDialog(root: View, afterId: Int) {
        val posLabel = if (afterId == 0) "最前面" else "第 $afterId 句之后"
        val et = EditText(this).apply {
            hint = "要插入的文案（按句号自动分句）"; minLines = 2; gravity = Gravity.TOP or Gravity.START
            textSize = 13f; setTextColor(getColor(R.color.white)); setHintTextColor(getColor(R.color.muted_dim))
            background = getDrawable(R.drawable.bg_input); setPadding(dp(10), dp(8), dp(10), dp(8))
        }
        val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(20), dp(4), dp(20), dp(8)) }
        box.addView(TextView(this).apply { text = "插入到$posLabel"; textSize = 12f; setTextColor(getColor(R.color.muted_dim)); setPadding(0, 0, 0, dp(6)) })
        box.addView(et, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT))
        val dialog = AlertDialog.Builder(this, R.style.AppDialog).setTitle("插入文案")
            .setView(box).setPositiveButton("插入", null).setNegativeButton("取消", null).create()
        dialog.setOnShowListener {
            dialog.window?.setBackgroundDrawableResource(R.drawable.bg_dialog)
            dialog.getButton(AlertDialog.BUTTON_POSITIVE)?.apply { setTextColor(getColor(R.color.accent)); isAllCaps = false }
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                val t = et.text.toString().trim()
                if (t.isEmpty()) { iconlessToast("先写要插入的文案",Toast.LENGTH_SHORT); return@setOnClickListener }
                dialog.dismiss()
                saEditScript(root, "/api/v1/script-audio/insert",
                    JSONObject().put("afterId", afterId).put("text", t), "插入")
            }
        }
        dialog.show()
    }

    /** 删除一句：确认后删；靠后句子自动向上补位。 */
    private fun saDeleteDialog(root: View, id: Int, text: String) {
        AlertDialog.Builder(this, R.style.AppDialog).setTitle("删除第 $id 句")
            .setMessage(text + "\n\n删除后靠后的句子会自动向上补位。")
            .setPositiveButton("删除", null).setNegativeButton("取消", null)
            .create().apply {
                setOnShowListener {
                    window?.setBackgroundDrawableResource(R.drawable.bg_dialog)
                    getButton(AlertDialog.BUTTON_POSITIVE)?.apply { setTextColor(getColor(R.color.red)); isAllCaps = false }
                    getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                        dismiss()
                        saEditScript(root, "/api/v1/script-audio/delete", JSONObject().put("id", id), "删除")
                    }
                }
                show()
            }
    }

    /** 改文案清单（插入/删除）共用：改完时间轴就变了，先停播放器，回包即最新整包状态直接重画。 */
    private fun saEditScript(root: View, path: String, body: JSONObject, verb: String) {
        stopSaPlayer(); saHighlight = -1; saSetPlayIcon(root, false)
        request("POST", path, body.toString(), 60_000) { b, e -> runOnUiThread {
            if (scriptAudioPage !== root) return@runOnUiThread
            if (e != null) { iconlessToast("${verb}失败：$e",Toast.LENGTH_LONG); loadScriptAudio(root); return@runOnUiThread }
            try { saData = JSONObject(b ?: ""); renderScriptAudio(root) }
            catch (ex: Exception) { loadScriptAudio(root) }
        } }
    }

    /** 导出整轨：守护现场按句序合并一份，直接覆盖定时任务在播的 ~/AI/output/时政早听.mp3，成功提示落点路径。 */
    private fun saExport(root: View) {
        request("POST", "/api/v1/script-audio/export", "{}", 30_000) { b, e -> runOnUiThread {
            if (e != null) { iconlessToast("导出失败：$e",Toast.LENGTH_LONG); return@runOnUiThread }
            val r = try { JSONObject(b ?: "") } catch (ex: Exception) { null }
            if (r?.optBoolean("ok") == true)
                iconlessToast("已导出：${r.optString("path")}",Toast.LENGTH_LONG)
            else iconlessToast("导出失败：${r?.optString("message") ?: "回包异常"}",Toast.LENGTH_LONG)
        } }
    }

    // ---- 文件页（走控制面 /api/v1/files*：列目录、读文件、改名、删除） ----
    private data class Row(val name: String, val path: String, val dir: Boolean, val meta: String, val icon: Int)
    private var filePath = ""
    private var fileParent: String? = null
    private var homePath = ""
    private var showHidden = false
    private var fileSortByName = false  // 同一排序图标：时间（默认）↔名称
    private lateinit var filePrefs: android.content.SharedPreferences
    private var fileGrid = false  // false=列表排布（一行一项），true=图标排布（一行多格，平板默认）
    // v2 编辑操作栏：选中数>0 才滑入；fileSelectMode 由长按进入、清空选择退出
    private var fileSelectMode = false
    private val selectedPaths = LinkedHashSet<String>()
    private lateinit var fileEditBar: View
    private lateinit var fileList: ListView
    private lateinit var fileGridView: GridView
    private lateinit var fileModeToggleBtn: ImageView
    private lateinit var fileSortToggleBtn: ImageView
    private var fileRows = ArrayList<Row>()
    private var fileAdapter: BaseAdapter? = null   // 当前列表/网格适配器：勾选变化靠它重绘行，不整套重建
    private lateinit var fileLoading: View
    private var pendingDirPath: String? = null  // 文件页视图未创建时到来的目录加载，就绪后补执行
    private var filesLoadedOnce = false         // 是否成功发起过目录加载（首次打开兜底用）
    private lateinit var fileSummary: TextView      // 左上角：当前多少项、藏了多少项（读取失败也写这里）
    private lateinit var filePathStrip: View        // 底部地址条整体（浮在列表上，列表和编辑栏要为它让位）
    private lateinit var filePathScroll: HorizontalScrollView
    private lateinit var filePathParts: LinearLayout  // 地址条：逐级可点的目录节点
    private lateinit var fileUp: ImageView
    private lateinit var rootsBar: LinearLayout
    private var filePullRefresh: PullRefreshLayout? = null

    // 阅读页编辑态：editTarget 非空 = 正在编辑；草稿只活在输入框里，不保存退出即丢
    private var editTarget: String? = null
    private var editName = ""
    private var editMarkdown = false
    private var editDirty = false
    private lateinit var editArea: EditText

    /** 文件页常驻视图：pager 的一页，只建一次。 */
    private fun buildFilesPage(): View {
        val root = LayoutInflater.from(this).inflate(R.layout.page_files, null)
        if (!::filePrefs.isInitialized) filePrefs = getSharedPreferences("file_view", MODE_PRIVATE)
        fileSortByName = filePrefs.getBoolean("sort_by_name", false)
        showHidden = filePrefs.getBoolean("show_hidden", false)
        filePullRefresh = root.findViewById(R.id.page_pull_refresh)
        filePullRefresh?.onRefresh = { loadDir(filePath) }
        fileSummary = root.findViewById(R.id.file_summary)
        filePathStrip = root.findViewById(R.id.file_path_bar); filePathScroll = root.findViewById(R.id.file_path_scroll)
        filePathParts = root.findViewById(R.id.file_path_parts)
        fileList = root.findViewById(R.id.file_list)
        rootsBar = root.findViewById(R.id.roots)
        fileLoading = root.findViewById(R.id.file_loading)
        fileGridView = root.findViewById(R.id.file_grid)
        fileModeToggleBtn = root.findViewById(R.id.file_mode_toggle)
        fileSortToggleBtn = root.findViewById(R.id.file_sort_toggle)
        fileEditBar = root.findViewById(R.id.file_editbar)
        // 所有文件控件先完成绑定，再安装布局和触摸回调；避免子页面首次布局时访问未初始化控件。
        enablePathDrag()
        // 底部地址条是浮在列表上的，给列表留出它自身高度的内边距，最后一行才不会被压住
        filePathStrip.addOnLayoutChangeListener { _, _, top, _, bottom, _, _, _, _ ->
            val h = bottom - top
            val inset = h + dp(6)
            if (fileList.paddingBottom != inset) fileList.setPadding(fileList.paddingLeft, fileList.paddingTop, fileList.paddingRight, inset)
            if (fileGridView.paddingBottom != inset) fileGridView.setPadding(dp(10), dp(10), dp(10), inset)
            // 编辑栏紧贴地址条上方：地址条自身 8dp 底距 + 高度 + 10dp 间距；地址条撑高也不重叠（2026-10-16 用户点名位置）
            if (::fileEditBar.isInitialized) {
                val lp = fileEditBar.layoutParams as FrameLayout.LayoutParams
                val m = h + dp(18)
                if (lp.bottomMargin != m) { lp.bottomMargin = m; fileEditBar.layoutParams = lp }
            }
            syncPathScroll()   // 宽度变化（转屏、分栏）后重算滚动边界
        }
        // 节点是动态加的，量出真实宽度后才能判断是否可拖，所以挂在容器自己的布局回调上
        filePathParts.addOnLayoutChangeListener { _, l, _, r, _, _, _, _, _ -> if (r - l > 0) syncPathScroll() }
        // 平板默认图标排布，手机默认列表排布；单按钮每次点击切换布局
        // 按设备最小宽度判断是否为平板，避免手机横屏时误切成网格导致首次看不到列表。
        fileGrid = resources.configuration.smallestScreenWidthDp >= 600
        val paintModeToggle: () -> Unit = {
            // 图标随当前布局走：网格态显示网格图标，列表态显示列表图标（Lucide 矢量，不再用字符代替）
            fileModeToggleBtn.setImageResource(if (fileGrid) R.drawable.ic_layout_grid else R.drawable.ic_layout_list)
            fileModeToggleBtn.contentDescription = if (fileGrid) "切换到列表布局" else "切换到网格布局"
            fileModeToggleBtn.imageTintList = android.content.res.ColorStateList.valueOf(getColor(R.color.accent))
        }
        fileModeToggleBtn.setOnClickListener { fileGrid = !fileGrid; paintFileRows(); paintModeToggle() }
        val paintSortToggle: () -> Unit = {
            fileSortToggleBtn.setImageResource(R.drawable.ic_sort)
            fileSortToggleBtn.contentDescription = if (fileSortByName) "当前按名称排序，点击切换为时间排序" else "当前按时间排序，点击切换为名称排序"
            fileSortToggleBtn.imageTintList = android.content.res.ColorStateList.valueOf(getColor(if (fileSortByName) R.color.green else R.color.accent))
        }
        fileSortToggleBtn.setOnClickListener { fileSortByName = !fileSortByName; filePrefs.edit().putBoolean("sort_by_name", fileSortByName).apply(); sortFileRows(); paintFileRows(); paintSortToggle() }
        paintModeToggle(); paintSortToggle()
        fileGridView.setOnItemClickListener { _, _, pos, _ -> val r = fileRows[pos]; if (fileSelectMode) toggleSelect(r) else if (r.dir) loadDir(r.path) else openFile(r.path, r.name) }
        fileGridView.setOnItemLongClickListener { _, _, pos, _ -> enterSelectMode(fileRows[pos]); true }
        fileUp = root.findViewById(R.id.file_up)
        pressScale(fileUp)
        fileUp.setOnClickListener { fileParent?.let { loadDir(it) } }
        root.findViewById<ImageView>(R.id.file_hidden).also { button ->
            pressScale(button)
            // 隐藏文件开关：eye = 当前显示中，eye-off = 当前未显示（Lucide 矢量）
            button.setImageResource(if (showHidden) R.drawable.ic_eye else R.drawable.ic_eye_off)
            button.contentDescription = if (showHidden) "隐藏隐藏文件" else "显示隐藏文件"
            button.imageTintList = android.content.res.ColorStateList.valueOf(getColor(if (showHidden) R.color.green else R.color.muted))
            button.setOnClickListener {
                showHidden = !showHidden
                filePrefs.edit().putBoolean("show_hidden", showHidden).apply()
                button.setImageResource(if (showHidden) R.drawable.ic_eye else R.drawable.ic_eye_off)
                button.contentDescription = if (showHidden) "隐藏隐藏文件" else "显示隐藏文件"
                button.imageTintList = android.content.res.ColorStateList.valueOf(getColor(if (showHidden) R.color.green else R.color.muted))
                loadDir(filePath)
            }
        }
        fileList.setOnItemClickListener { _, _, pos, _ -> val r = fileRows[pos]; if (fileSelectMode) toggleSelect(r) else if (r.dir) loadDir(r.path) else openFile(r.path, r.name) }
        fileList.setOnItemLongClickListener { _, _, pos, _ -> enterSelectMode(fileRows[pos]); true }
        root.findViewById<View>(R.id.edit_select_all).also{pressScale(it)}.setOnClickListener {
            // 全选/取消全选改完必须重绘行，否则勾选框不刷新，看起来"点了没反应"
            if (selectedPaths.size == fileRows.size) clearSelection()
            else { selectedPaths.clear(); fileRows.forEach { selectedPaths.add(it.path) }; paintSelection(); repaintRows() }
        }
        root.findViewById<View>(R.id.edit_refer).also{pressScale(it)}.setOnClickListener { referSelectedFilesToChat() }
        root.findViewById<View>(R.id.edit_rename).also{pressScale(it)}.setOnClickListener {
            if (selectedPaths.size == 1) fileRows.firstOrNull { it.path == selectedPaths.first() }?.let { clearSelection(); promptRename(it) } else iconlessToast("重命名只能选中一项",Toast.LENGTH_SHORT)
        }
        root.findViewById<View>(R.id.edit_share).also{pressScale(it)}.setOnClickListener { shareSelectedFiles() }
        root.findViewById<View>(R.id.edit_download).also{pressScale(it)}.setOnClickListener { downloadSelectedFiles() }
        root.findViewById<View>(R.id.edit_compress).also{pressScale(it)}.setOnClickListener {
            val targets = fileRows.filter { it.path in selectedPaths }
            if (targets.isEmpty()) return@setOnClickListener
            // 大目录压缩可能耗时，读超时给 2 分钟；全部回包后统一刷新，成功不弹提示，只有失败才报原因
            var pending = targets.size
            val failed = ArrayList<String>()
            targets.forEach { t -> request("POST", "/api/v1/files/compress", JSONObject().put("path", t.path).toString(), 120000) { _, err -> runOnUiThread {
                if (err != null) failed.add("${t.name}：$err")
                pending--
                if (pending == 0) {
                    loadDir(filePath)
                    if (failed.isNotEmpty()) iconlessToast("压缩失败：${failed.joinToString("、")}",Toast.LENGTH_LONG)
                }
            } } }
        }
        root.findViewById<View>(R.id.edit_delete).also{pressScale(it)}.setOnClickListener {
            val targets = fileRows.filter { it.path in selectedPaths }
            if (targets.isEmpty()) return@setOnClickListener
            val root2 = LayoutInflater.from(this).inflate(R.layout.dialog_confirm, null)
            val d = showDialog(root2)
            root2.findViewById<TextView>(R.id.dg_title).text = "删除 ${targets.size} 项？"
            root2.findViewById<TextView>(R.id.dg_cancel).apply { text = "取消"; setOnClickListener { d.dismiss() } }
            root2.findViewById<TextView>(R.id.dg_ok).apply { text = "删除"; setOnClickListener { d.dismiss()
                // 等每一项都删完再刷新；成功不弹提示，只有失败才报原因（2026-10-16 用户点名）
                var pending = targets.size
                val failed = ArrayList<String>()
                targets.forEach { t -> request("POST", "/api/v1/files/delete", JSONObject().put("path", t.path).toString()) { _, err -> runOnUiThread {
                    if (err != null) failed.add("${t.name}：$err")
                    pending--
                    if (pending == 0) {
                        loadDir(filePath)
                        if (failed.isNotEmpty()) iconlessToast("删除失败：${failed.joinToString("、")}",Toast.LENGTH_LONG)
                    }
                } } }
            } }
            d.show()  // showDialog 只构造不显示，漏了这句点删除就毫无反应（2026-10-16 用户点名）
        }
        root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).onRefresh = { loadDir(filePath) }
        val pend = pendingDirPath; pendingDirPath = null
        if (fileRows.isNotEmpty()) paintFileRows()
        paintPathBar()   // 页面被回收重建后，先把上次的地址补回底部地址条
        if (pend != null) loadDir(pend) else if (!filesLoadedOnce) loadDir(filePath)  // 仅在没有已有数据时首次加载
        return root
    }

    /** 地址条左右拖动：先判方向，横向才拦住外层翻页，纵向仍交给列表滚动；路径没超宽时不抢手势。 */
    private fun enablePathDrag() {
        val slop = ViewConfiguration.get(this).scaledTouchSlop
        var downX = 0f; var downY = 0f; var decided = false
        filePathScroll.setOnTouchListener { _, ev ->
            when (ev.actionMasked) {
                MotionEvent.ACTION_DOWN -> { downX = ev.rawX; downY = ev.rawY; decided = false }
                MotionEvent.ACTION_MOVE -> {
                    val dx = ev.rawX - downX; val dy = ev.rawY - downY
                    if (!decided && dx * dx + dy * dy >= slop * slop) {
                        decided = true
                        filePathScroll.requestDisallowInterceptTouchEvent(filePathParts.width > filePathScroll.width && abs(dx) > abs(dy))
                    }
                }
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> { decided = false; filePathScroll.requestDisallowInterceptTouchEvent(false) }
            }
            false
        }
    }

    /** 底部地址条：路径拆成逐级节点（家目录收成 ~），每段可点直接跳到该层；换目录后先露出最深一段。 */
    private fun paintPathBar() {
        if (!::filePathParts.isInitialized) return
        filePathParts.removeAllViews()
        val segs = filePath.split('/').filter { it.isNotEmpty() }
        val homeSegs = homePath.split('/').filter { it.isNotEmpty() }
        val underHome = homeSegs.isNotEmpty() && segs.size >= homeSegs.size && segs.subList(0, homeSegs.size) == homeSegs
        val nodes = ArrayList<Pair<String, String>>()   // 显示名 → 该层绝对路径，由外到内
        if (underHome) { nodes.add("~" to homePath); for (i in homeSegs.size until segs.size) nodes.add(segs[i] to "/" + segs.subList(0, i + 1).joinToString("/")) }
        else { nodes.add("/" to "/"); for (i in segs.indices) nodes.add(segs[i] to "/" + segs.subList(0, i + 1).joinToString("/")) }
        for ((i, n) in nodes.withIndex()) {
            if (i > 0) {
                val sep = TextView(this)
                sep.text = "/"; sep.textSize = 11f; sep.setTextColor(getColor(R.color.border)); sep.setPadding(dp(1), 0, dp(1), 0)
                filePathParts.addView(sep)
            }
            filePathParts.addView(pathNode(n.first, n.second, i == nodes.lastIndex))
        }
        syncPathScroll(toEnd = true)
    }

    /** 一个可点的目录节点：当前层亮、上级层压暗，两级都能点，按下有缩放反馈。 */
    private fun pathNode(label: String, target: String, current: Boolean): TextView {
        val t = TextView(this)
        t.text = label
        t.textSize = 11f
        t.typeface = android.graphics.Typeface.MONOSPACE
        t.setTextColor(getColor(if (current) R.color.fg_soft else R.color.muted))
        t.gravity = android.view.Gravity.CENTER_VERTICAL
        t.setPadding(dp(7), 0, dp(7), 0)
        t.minimumHeight = dp(32)
        t.isClickable = true
        t.contentDescription = "跳到 $target"
        pressScale(t)
        t.setOnClickListener { loadDir(target) }
        return t
    }

    /** 地址条滚动收在有效区间内（转屏、换目录后边界会变）。 */
    private fun syncPathScroll(toEnd: Boolean = false) {
        if (!::filePathScroll.isInitialized) return
        filePathScroll.post {
            if (!::filePathScroll.isInitialized) return@post
            val over = (filePathParts.width - filePathScroll.width).coerceAtLeast(0)
            if (toEnd) filePathScroll.scrollTo(over, 0)
            else if (filePathScroll.scrollX > over) filePathScroll.scrollTo(over, 0)
        }
    }

    // ---- 文件选择态（v2 编辑操作栏）：长按进入，点行勾选，操作栏由选中数驱动 ----
    private fun enterSelectMode(first: Row) {
        fileSelectMode = true; selectedPaths.clear(); selectedPaths.add(first.path)
        paintSelection(); repaintRows()
    }
    private fun toggleSelect(r: Row) {
        if (!selectedPaths.add(r.path)) selectedPaths.remove(r.path)
        if (selectedPaths.isEmpty()) clearSelection() else { paintSelection(); repaintRows() }
    }
    private fun clearSelection() {
        fileSelectMode = false; selectedPaths.clear()
        paintSelection(); repaintRows()
    }
    private fun paintSelection() {
        if (!::fileEditBar.isInitialized) return
        fileEditBar.visibility = if (fileSelectMode) View.VISIBLE else View.GONE
        fileEditBar.findViewById<TextView>(R.id.edit_count).text = "已选 ${selectedPaths.size} 项"
    }
    /** 勾选变化只重绘可见行：notifyDataChanged 比整套重建 adapter 稳，不丢滚动位置。 */
    private fun repaintRows() {
        if (fileAdapter != null) fileAdapter?.notifyDataSetChanged() else paintFileRows()
    }

    /**
     * 打开文件页（工具的子页面）。栈里已经有文件页时不再往上叠第二个自己：
     * 阅读器压在上面就从阅读器退回去，要求重载就原地刷新当前目录。
     */
    private fun showFiles(reload: Boolean = false) {
        val at = overlays.indexOfLast { it.name == "files" }
        if (at >= 0) {
            while (overlays.size - 1 > at) popOverlay()
            if (reload) loadDir(filePath)
            return
        }
        val view = buildFilesPage()
        // 底下那页也要落在首页上（工具段在首页里），否则退一层露出的不是工具所在页
        if (pager.currentItem != IDX_HOME) pager.setCurrentItem(IDX_HOME, false)
        openPage("files", view)
        view.post { loadDir(filePath) }
    }

    /** 文件排序：时间按最近修改在前；名称按目录优先后名称升序。排序只在本地调整当前目录，不改变服务端数据。 */
    private fun sortFileRows() {
        val cmp = Comparator<Row> { a, b ->
            if (a.dir != b.dir) return@Comparator if (a.dir) -1 else 1
            if (fileSortByName) return@Comparator a.name.compareTo(b.name, ignoreCase = true)
            b.meta.substringAfter("· ", "").compareTo(a.meta.substringAfter("· ", ""))
        }
        fileRows.sortWith(cmp)
    }

    /** 文件排布：列表（一行一项，ListView）或图标（一行多格，GridView）。模式切换与目录刷新都从这里重建。 */
    private fun paintFileRows() {
        if (!::fileSummary.isInitialized) return
        fileList.visibility = if (fileGrid) View.GONE else View.VISIBLE
        fileGridView.visibility = if (fileGrid) View.VISIBLE else View.GONE
        if (fileGrid) {
            fileGridView.adapter = object : ArrayAdapter<Row>(this, R.layout.file_cell, R.id.row_name, fileRows) {
                override fun getView(pos: Int, convertView: View?, parent: ViewGroup): View {
                    val cell = convertView ?: LayoutInflater.from(this@MainActivity).inflate(R.layout.file_cell, parent, false)
                    val r = fileRows[pos]
                    cell.findViewById<ImageView>(R.id.row_icon).setImageResource(r.icon)
                    cell.findViewById<TextView>(R.id.row_name).text = r.name
                    paintSelect(cell, r)
                    return cell
                }
            }
        } else {
            fileList.adapter = object : ArrayAdapter<Row>(this, R.layout.file_row, R.id.row_name, fileRows) {
                override fun getView(pos: Int, convertView: View?, parent: ViewGroup): View {
                    val v = convertView ?: LayoutInflater.from(this@MainActivity).inflate(R.layout.file_row, parent, false)
                    val r = fileRows[pos]
                    v.findViewById<ImageView>(R.id.row_icon).setImageResource(r.icon)
                    v.findViewById<TextView>(R.id.row_name).text = r.name
                    v.findViewById<TextView>(R.id.row_meta).text = r.meta
                    // 2026-11-04：row_chevron 从字符 TextView 改成矢量 ImageView，这里必须按 View 取，
                    // 否则 findViewById<TextView> 的 checkcast 会抛 ClassCastException，文件页一渲染就闪退
                    v.findViewById<View>(R.id.row_chevron).visibility = if (r.dir) View.VISIBLE else View.INVISIBLE
                    paintSelect(v, r)
                    return v
                }
            }
            fileList.setSelection(0)
        }
        fileAdapter = (if (fileGrid) fileGridView.adapter else fileList.adapter) as? BaseAdapter  // 实际就是 ArrayAdapter，取 notify 用
    }
    /** 选择态上色：勾选框只在选择模式出现，选中行加中性淡底（选中态禁 accent）。 */
    private fun paintSelect(v: View, r: Row) {
        val on = r.path in selectedPaths
        val check = v.findViewById<CheckBox>(R.id.row_check)
        check.visibility = if (fileSelectMode) View.VISIBLE else View.GONE
        check.isChecked = on
        v.setBackgroundResource(if (on) R.drawable.seg_bg else 0)
    }

    /** 图标排布交给 GridView 的 auto_fit 自适应宽度，无需手算列数。 */

    private fun loadDir(path: String) {
        if (!::fileSummary.isInitialized) { pendingDirPath = path; return }  // 首切到文件页时视图还没绑定，先挂起
        filesLoadedOnce = true
        fileSelectMode = false; selectedPaths.clear()  // 换目录即退出选择态，操作栏收回
        if (::fileEditBar.isInitialized) { fileEditBar.visibility = View.GONE }
        setLoading(fileLoading, true, "正在读取目录…")
        fileSummary.text = "正在读取…"
        fileSummary.setTextColor(getColor(R.color.muted))
        val query = if (path.isEmpty()) "" else "&path=" + enc(path)
        val wasRefreshing = filePullRefresh?.isRefreshing == true
        request("GET", "/api/v1/files?hidden=${if (showHidden) 1 else 0}$query") { body, error -> runOnUiThread {
            // 文件页现在始终作为覆盖层实例持有；不再按 pager 的旧索引重绑，避免把工具页当成文件页。
            if (wasRefreshing) filePullRefresh?.finishRefresh()
            setLoading(fileLoading, false)
            if (error != null) { fileSummary.text = "读取失败：$error"; fileSummary.setTextColor(getColor(R.color.red)); return@runOnUiThread }
            val data = try { JSONObject(body!!) } catch (e: Exception) { fileSummary.text = "返回数据格式错误：${e.message}"; return@runOnUiThread }
            if (!data.optBoolean("ok")) { fileSummary.text = data.optString("message", "读取失败"); fileSummary.setTextColor(getColor(R.color.red)); return@runOnUiThread }
            filePath = data.optString("path"); homePath = data.optString("home")
            refreshCoreTools()   // 核心坞「文件」格的副标题跟着当前目录变
            fileParent = if (data.isNull("parent")) null else data.optString("parent")
            // 已经在最外层（没有上级）就把回退箭头整枚收起，标签行顶到左边，返回键直接退出应用
            fileUp.visibility = if (fileParent == null) View.GONE else View.VISIBLE
            // 底部地址条：逐级可点，点哪段就跳到哪层目录
            paintPathBar()
            paintRoots(data.optJSONArray("roots"))
            fileRows = ArrayList()
            val entries = data.optJSONArray("entries") ?: JSONArray()
            for (i in 0 until entries.length()) {
                val e = entries.getJSONObject(i)
                val meta = if (e.optBoolean("dir")) "目录 · " + e.optString("mtime") else e.optString("sizeText") + " · " + e.optString("mtime")
                fileRows.add(Row(e.optString("name"), e.optString("path"), e.optBoolean("dir"), meta, iconFor(e)))
            }
            sortFileRows()
            paintFileRows()
            val extra = ArrayList<String>()
            val hiddenCount = data.optInt("hiddenCount")
            if (hiddenCount > 0) extra.add(if (showHidden) "含 $hiddenCount 个隐藏项" else "已藏 $hiddenCount 个隐藏项")
            if (data.optBoolean("truncated")) extra.add("条目过多，只显示前 ${data.optInt("count")} 个")
            if (data.optInt("denied") > 0) extra.add("${data.optInt("denied")} 个读不了")
            fileSummary.text = (if (fileRows.isEmpty()) "这个目录是空的" else "${fileRows.size} 项") + if (extra.isEmpty()) "" else " · " + extra.joinToString(" · "); fileSummary.setTextColor(getColor(R.color.muted))
        } }
    }

    /** 弹框统一用页面同一套深色圆角面板样式。注意：它只**构造**不显示，调用方接完控件必须自己 `d.show()`。 */
    private fun showDialog(content: View): Dialog {
        val d = Dialog(this, R.style.AppDialog)
        d.setContentView(content)
        d.window?.setLayout((resources.displayMetrics.widthPixels * 0.86).toInt(), ViewGroup.LayoutParams.WRAP_CONTENT)
        return d
    }

    /** 空闲时的单文件菜单：长按进选择态，点击行直达；改名/删除收进编辑操作栏。 */
    private fun showRowMenu(r: Row) {
        enterSelectMode(r)
    }

    private fun promptRename(r: Row) {
        val root = LayoutInflater.from(this).inflate(R.layout.dialog_form, null)
        root.findViewById<TextView>(R.id.dg_title).text = "重命名"
        val input = root.findViewById<EditText>(R.id.dg_input)
        input.setText(r.name); input.setSelection(r.name.length)
        val d = showDialog(root)
        root.findViewById<TextView>(R.id.dg_cancel).apply { text = "取消"; setOnClickListener { d.dismiss() } }
        root.findViewById<TextView>(R.id.dg_ok).apply {
            text = "确定"
            setOnClickListener {
                val name = input.text.toString().trim()
                d.dismiss()
                if (name.isNotEmpty() && name != r.name)
                    mutate("/api/v1/files/rename", JSONObject().put("path", r.path).put("name", name).toString())
            }
        }
        d.window?.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE)
        d.show()
    }

    private fun confirmDelete(r: Row) {
        val root = LayoutInflater.from(this).inflate(R.layout.dialog_confirm, null)
        val d = showDialog(root)
        root.findViewById<TextView>(R.id.dg_title).text = "删除「${r.name}」？"
        root.findViewById<TextView>(R.id.dg_cancel).apply { text = "取消"; setOnClickListener { d.dismiss() } }
        root.findViewById<TextView>(R.id.dg_ok).apply {
            text = "删除"
            setOnClickListener { d.dismiss(); mutate("/api/v1/files/delete", JSONObject().put("path", r.path).toString()) }
        }
        d.show()
    }

    /** 下载选中文件到手机：守护 `/api/v1/files/raw` 拉原始字节，直接落进手机「下载」目录。
     *  与「分享」的分工：分享是把字节交给系统面板（微信等作接收方），下载只落成本机文件、不弹面板。
     *  落点走 MediaStore.Downloads（Android 10+ 免存储权限，同名冲突由系统自动改名）；
     *  Android 9 及以下没这套接口，落 App 外部私有目录并在 Toast 里报真实路径，不为此申请权限。 */
    private fun downloadSelectedFiles() {
        val targets = fileRows.filter { it.path in selectedPaths }
        if (targets.isEmpty()) return
        if (targets.any { it.dir }) { iconlessToast("目录不能下载，请选中文件",Toast.LENGTH_SHORT); return }
        iconlessToast(if (targets.size == 1) "正在下载「${targets[0].name}」…"
        else "正在下载 ${targets.size} 个文件…",Toast.LENGTH_SHORT)
        executor.execute {
            val base = resolvedBase
            if (base == null) { runOnUiThread { iconlessToast("未连接守护程序",Toast.LENGTH_LONG) }; return@execute }
            var done = 0
            var loc = ""
            var fail: String? = null
            for (t in targets) {
                try {
                    val c = URL("$base/api/v1/files/raw?path=" + enc(t.path)).openConnection() as HttpURLConnection
                    c.requestMethod = "GET"; c.connectTimeout = 3000; c.readTimeout = 120000
                    c.setRequestProperty("X-Android-ID", deviceId())
                    val code = c.responseCode
                    if (code !in 200..299) { fail = "「${t.name}」下载失败：HTTP $code"; break }
                    loc = c.inputStream.use { saveToPhoneDownloads(t.name, it) }
                    done++
                } catch (e: Exception) {
                    fail = "「${t.name}」下载失败：${e.message ?: "网络错误"}"; break
                }
            }
            runOnUiThread {
                if (fail != null) iconlessToast(fail,Toast.LENGTH_LONG)
                else iconlessToast(if (done == 1) "已下载到手机：$loc"
                else "已下载 $done 个文件到手机的下载目录",Toast.LENGTH_LONG)
                if (done > 0) clearSelection()
            }
        }
    }

    /** 引用到聊天（2026-11-10）：文件页选中项直接挂进聊天附件条——文件本来就在电脑上，
     *  不走上传，macPath 就是它自己的绝对路径，发送时照旧按 prompt.files 传 file://；
     *  多选一次全带上（一批上限 8 个，与守护 _validate_attach_files 同口径，超限拦截在人话）。
     *  挂完滑到聊天页：子页面栈不拆，往左滑还能回文件页（2026-10-30 导航契约）。 */
    private fun referSelectedFilesToChat() {
        val targets = fileRows.filter { it.path in selectedPaths && !it.dir }
        if (targets.isEmpty()) { iconlessToast("目录不能引用，请选中文件", Toast.LENGTH_SHORT); return }
        if (targets.size > 8) { iconlessToast("一次最多引用 8 个文件", Toast.LENGTH_SHORT); return }
        var added = 0
        for (t in targets) {
            if (chatAttach.any { it.macPath == t.path }) continue  // 已经挂过的不再重复挂
            chatAttach.add(ChatAttach(name = t.name, image = t.name.substringAfterLast('.', "").lowercase() in IMAGE_EXTS, macPath = t.path))
            added++
        }
        clearSelection()
        if (added == 0) { iconlessToast("已挂在聊天附件里", Toast.LENGTH_SHORT); return }
        renderAttachStripNow()
        openChatOverStack()
    }

    /** 一条流写进手机下载目录，回给用户看的落点描述；写不进就抛，由调用方如实报原因。 */
    private fun saveToPhoneDownloads(name: String, input: java.io.InputStream): String {
        // 后缀直接从名字切：MimeTypeMap.getFileExtensionFromUrl 遇到中文/空格文件名会返回空
        val mime = android.webkit.MimeTypeMap.getSingleton().getMimeTypeFromExtension(
            name.substringAfterLast('.', "").lowercase()
        ) ?: "application/octet-stream"
        if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.Q) {
            val values = android.content.ContentValues().apply {
                put(android.provider.MediaStore.Downloads.DISPLAY_NAME, name)
                put(android.provider.MediaStore.Downloads.MIME_TYPE, mime)
                put(android.provider.MediaStore.Downloads.RELATIVE_PATH, android.os.Environment.DIRECTORY_DOWNLOADS)
            }
            val uri = contentResolver.insert(android.provider.MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                ?: throw Exception("手机不允许写入下载目录")
            contentResolver.openOutputStream(uri)?.use { input.copyTo(it, 8192) }
                ?: throw Exception("打不开下载目录的写入流")
            return "下载/$name"
        }
        val dir = java.io.File(getExternalFilesDir(android.os.Environment.DIRECTORY_DOWNLOADS) ?: filesDir, name)
        java.io.FileOutputStream(dir).use { input.copyTo(it, 8192) }
        return dir.absolutePath
    }

    /** 每日缓存清扫：内置在 App，不挂服务端定时任务。回前台查一次，按「今天是否已清过」幂等
     *  （先读标记再扫目录，onResume 反复触发也不白跑）。
     *  清什么：一次性副本——分享接收残留 `share-in-*`、图片预览 `reader-img-*`、PDF 预览 `preview-*.pdf`、
     *  以及分享导出副本 `cacheDir/share/` 里的全部；APK 只删 7 天前的旧包，保留还能重试安装的那份。
     *  不碰什么：公共下载目录（「下载」写的是用户文件，不归缓存管）；最近 30 分钟改过的文件一律跳过——
     *  正在预览的 PDF、正在上传的副本都还被人拿着，删了就是假成功真坏事。 */
    /** 一次性清掉 WebView 的历史 HTTP 缓存（2026-11-11 用户定）：扩展改为"未下载不给用"后
     *  容器已 LOAD_NO_CACHE 不再写缓存，这里把改造前攒下的旧副本一次清干净，每次安装只跑一遍。 */
    private fun purgeWebViewCacheOnce() {
        val prefs = getSharedPreferences("cache-cleaner", MODE_PRIVATE)
        if (prefs.getBoolean("webview-cache-purged-v1", false)) return
        prefs.edit().putBoolean("webview-cache-purged-v1", true).apply()
        // WebView 的 HTTP 缓存全 App 共享一个目录，拿任意实例清即可；必须在 UI 线程建实例
        try {
            val w = android.webkit.WebView(this)
            w.clearCache(true)
            w.destroy()
            android.util.Log.d("H5CACHE", "WebView HTTP 缓存已一次性清理")
        } catch (e: Exception) {
            android.util.Log.d("H5CACHE", "WebView 缓存清理失败：${e.message}")
        }
    }

    private fun maybeCleanCache() {
        val today = java.text.SimpleDateFormat("yyyy-MM-dd", java.util.Locale.US).format(java.util.Date())
        val prefs = getSharedPreferences("cache-cleaner", MODE_PRIVATE)
        if (prefs.getString("lastCleanDay", "") == today) return
        val freshCutoff = System.currentTimeMillis() - 30 * 60 * 1000L
        val apkCutoff = System.currentTimeMillis() - 7L * 24 * 3600 * 1000
        executor.execute {
            var files = 0
            var bytes = 0L
            val dirs = ArrayList<java.io.File>()
            dirs.add(cacheDir)
            java.io.File(cacheDir, "share").let { if (it.isDirectory) dirs.add(it) }
            for (dir in dirs) {
                val list = dir.listFiles() ?: continue
                for (f in list) {
                    if (!f.isFile) continue
                    val n = f.name
                    val once = n.startsWith("share-in-") || n.startsWith("reader-img-") ||
                        (n.startsWith("preview-") && n.endsWith(".pdf"))
                    val shareCopy = f.parentFile != cacheDir   // cacheDir/share/ 下都是分享导出副本
                    val oldApk = n.endsWith(".apk") && f.lastModified() < apkCutoff
                    if (!(once || shareCopy || oldApk)) continue
                    if (f.lastModified() > freshCutoff) continue
                    val size = f.length()
                    if (f.delete()) { files++; bytes += size }
                }
            }
            prefs.edit().putString("lastCleanDay", today).apply()
            // 静默清扫：不弹 Toast 打扰用户，只在日志留一行可回查的痕迹
            if (files > 0) android.util.Log.i("cache-clean", "清理 $files 个文件，释放 ${fmtBytes(bytes)}")
        }
    }

    /** 清扫结果里那句体积：按 KB/MB 说人话，不甩字节数。 */
    private fun fmtBytes(b: Long): String = when {
        b >= 1024 * 1024 -> "%.1fMB".format(b / 1024.0 / 1024.0)
        b >= 1024 -> "%.0fKB".format(b / 1024.0)
        else -> "${b}B"
    }

    /** 分享选中文件：微信没有可直接调用的第三方发文件接口，走系统分享面板（微信在面板里作为接收方）。
     *  链路：守护 /api/v1/files/raw 拉原始字节 → cacheDir/share（FileProvider cache-path 已覆盖）→ ACTION_SEND。 */
    private fun shareSelectedFiles() {
        val targets = fileRows.filter { it.path in selectedPaths }
        if (targets.isEmpty()) return
        if (targets.any { it.dir }) { iconlessToast("目录不能分享，请选中文件",Toast.LENGTH_SHORT); return }
        iconlessToast("正在准备 ${targets.size} 个文件…",Toast.LENGTH_SHORT)
        executor.execute {
            val base = resolvedBase
            if (base == null) { runOnUiThread { iconlessToast("未连接守护程序",Toast.LENGTH_SHORT) }; return@execute }
            val outDir = java.io.File(cacheDir, "share"); if (!outDir.exists()) outDir.mkdirs()
            val got = ArrayList<java.io.File>()
            var fail: String? = null
            for (t in targets) {
                try {
                    val c = URL("$base/api/v1/files/raw?path=" + enc(t.path)).openConnection() as HttpURLConnection
                    c.requestMethod = "GET"; c.connectTimeout = 3000; c.readTimeout = 120000
                    c.setRequestProperty("X-Android-ID", deviceId())
                    val code = c.responseCode
                    if (code !in 200..299) {
                        fail = "「${t.name}」取文件失败：HTTP $code"
                        break
                    }
                    val outFile = java.io.File(outDir, t.name)
                    c.inputStream.use { input -> java.io.FileOutputStream(outFile).use { out -> input.copyTo(out, 8192) } }
                    got.add(outFile)
                } catch (e: Exception) {
                    fail = "「${t.name}」取文件失败：${e.message ?: "网络错误"}"
                    break
                }
            }
            runOnUiThread {
                if (fail != null) { iconlessToast(fail,Toast.LENGTH_LONG); return@runOnUiThread }
                try {
                    val authority = "$packageName.fileprovider"
                    val uris = got.map { androidx.core.content.FileProvider.getUriForFile(this, authority, it) }
                    // 后缀直接从名字切：MimeTypeMap.getFileExtensionFromUrl 遇到中文/空格文件名会返回空
                    val mime = if (uris.size == 1)
                        android.webkit.MimeTypeMap.getSingleton().getMimeTypeFromExtension(
                            got[0].name.substringAfterLast('.', "").lowercase()
                        ) ?: "application/octet-stream"
                    else "*/*"
                    val send = Intent(if (uris.size == 1) Intent.ACTION_SEND else Intent.ACTION_SEND_MULTIPLE)
                        .setType(mime)
                        .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                    if (uris.size == 1) send.putExtra(Intent.EXTRA_STREAM, uris[0])
                    else send.putParcelableArrayListExtra(Intent.EXTRA_STREAM, ArrayList(uris))
                    startActivity(Intent.createChooser(send, "分享 ${got.size} 个文件"))
                } catch (e: Exception) {
                    iconlessToast("打开分享面板失败：${e.message}",Toast.LENGTH_LONG)
                }
            }
        }
    }

    /** 发一次写请求，成功后刷新当前目录，失败把原因写在底部状态条。 */
    private fun mutate(api: String, body: String) {
        fileSummary.text = "正在处理…"
        request("POST", api, body) { _, error -> runOnUiThread {
            if (error != null) { fileSummary.text = "失败：$error"; fileSummary.setTextColor(getColor(R.color.red)); return@runOnUiThread }
            loadDir(filePath)
        } }
    }

    private fun paintRoots(roots: JSONArray?) {
        rootsBar.removeAllViews()
        if (roots == null) return
        for (i in 0 until roots.length()) {
            val r = roots.getJSONObject(i)
            val on = r.optString("path") == filePath
            val chip = TextView(this)
            chip.text = r.optString("name"); chip.textSize = 12.5f; chip.isSelected = on
            chip.gravity = android.view.Gravity.CENTER
            chip.setTextColor(getColor(if (on) R.color.accent_ink else R.color.muted))
            chip.setBackgroundResource(R.drawable.chip_bg)
            chip.setPadding(dp(12), 0, dp(12), 0)
            val lp = LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, dp(28))
            lp.marginStart = if (i == 0) 0 else dp(8); chip.layoutParams = lp
            val target = r.optString("path")
            chip.setOnClickListener { loadDir(target) }
            rootsBar.addView(chip)
        }
    }

    /** 文件页可播放的音频后缀（MediaPlayer 系统解码器支持的常见格式）。 */
    private val AUDIO_EXTS = setOf("mp3", "wav", "m4a", "aac", "flac", "ogg", "opus", "amr", "wma")

    /** 文件页可预览的图片后缀。 */
    /** 图片预览清单（2026-11-09 盘点补齐，不止 PNG）：
     *  BitmapFactory 通吃——jpg/jpeg/png/bmp/gif/webp/ico（gif 静态预览只显首帧）；
     *  ImageDecoder 兜底——heic/heif/avif/tif/tiff 这类要新解码器的格式（API 28+，26/27 解不出走失败文案）；
     *  svg 不算位图，单走 WebView 矢量渲染（SVG_EXTS）。 */
    private val IMAGE_EXTS = setOf("jpg", "jpeg", "png", "bmp", "gif", "webp", "ico", "heic", "heif", "avif", "tif", "tiff")
    private val SVG_EXTS = setOf("svg")

    private fun fmtMs(ms: Int): String {
        val s = ms / 1000
        return if (s >= 3600) "%d:%02d:%02d".format(s / 3600, (s % 3600) / 60, s % 60)
        else "%d:%02d".format(s / 60, s % 60)
    }

    /** 音频阅读页：不走文本接口，直接流式播守护 /api/v1/files/raw（MediaPlayer 自带 HTTP 客户端，
     *  发不了 X-Android-ID 头，设备标识改用守护支持的 android_id 查询参数）。退场即停即释放。 */
    private fun openAudioFile(root: View, path: String, name: String) {
        root.findViewById<ScrollView>(R.id.reader_scroll).visibility = View.GONE
        root.findViewById<EditText>(R.id.reader_edit).visibility = View.GONE
        root.findViewById<WebView>(R.id.reader_web).visibility = View.GONE
        root.findViewById<com.lbzz.servicemanager.PdfPageView>(R.id.reader_pdf).visibility = View.GONE
        root.findViewById<Button>(R.id.reader_raw).visibility = View.GONE
        root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).refreshEnabled = false
        val panel = root.findViewById<View>(R.id.reader_audio); panel.visibility = View.VISIBLE
        val title = root.findViewById<TextView>(R.id.reader_audio_name)
        val play = root.findViewById<ImageButton>(R.id.reader_audio_play)
        val seek = root.findViewById<SeekBar>(R.id.reader_audio_seek)
        val time = root.findViewById<TextView>(R.id.reader_audio_time)
        title.text = name
        var alive = true
        val h = android.os.Handler(android.os.Looper.getMainLooper())
        val mp = MediaPlayer()
        val tick = object : Runnable {
            override fun run() {
                if (!alive) return
                try {
                    if (mp.isPlaying) {
                        seek.progress = mp.currentPosition
                        time.text = fmtMs(mp.currentPosition) + " / " + fmtMs(mp.duration)
                    }
                } catch (_: Exception) {}
                h.postDelayed(this, 500)
            }
        }
        play.setOnClickListener {
            try {
                if (mp.isPlaying) { mp.pause(); play.setImageResource(R.drawable.ic_sa_play) }
                else { mp.start(); play.setImageResource(R.drawable.ic_sa_pause) }
            } catch (_: Exception) {}
        }
        seek.setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
            override fun onProgressChanged(s: SeekBar, p: Int, fromUser: Boolean) {
                if (fromUser) try { mp.seekTo(p) } catch (_: Exception) {}
            }
            override fun onStartTrackingTouch(s: SeekBar) {}
            override fun onStopTrackingTouch(s: SeekBar) {}
        })
        val base = resolvedBase
        if (base == null) {
            time.text = "未连接守护程序，无法播放"
        } else {
            try {
                val url = "$base/api/v1/files/raw?path=" + enc(path) + "&android_id=" + enc(deviceId())
                mp.setDataSource(url)
                mp.setOnPreparedListener { m ->
                    if (!alive) return@setOnPreparedListener
                    seek.max = m.duration
                    m.start(); play.setImageResource(R.drawable.ic_sa_pause)
                    time.text = "0:00 / " + fmtMs(m.duration)
                }
                mp.setOnCompletionListener {
                    play.setImageResource(R.drawable.ic_sa_play)
                    try { seek.progress = 0 } catch (_: Exception) {}
                }
                mp.setOnErrorListener { _, what, _ ->
                    alive = false
                    time.text = "播放失败（解码器错误 $what）"; true
                }
                mp.prepareAsync()
                h.postDelayed(tick, 500)
            } catch (e: Exception) {
                time.text = "无法播放：${e.message}"
            }
        }
        openPage("reader", root, onLeave = {
            alive = false
            h.removeCallbacksAndMessages(null)
            try { mp.reset(); mp.release() } catch (_: Exception) {}
        })
    }

    /** 图片阅读页：不走文本接口，用 raw 拉原始字节落缓存，按视口采样解码后进 ImageView。
     *  与 openAudioFile 同套路：先收起其余视图、禁下拉刷新，退场即删缓存文件。
     *  连接失败时若当前走的是局域网，顺手重探一次路由（下次打开自动走隧道），本页只给如实错误。 */
    /** BitmapFactory 认不认得这个文件（能读出宽高就认得）：认得就直接feedFile分块解码器，不必整张解进内存。 */
    private fun bitmapDecodable(tmp: java.io.File): Boolean {
        val o = android.graphics.BitmapFactory.Options().apply { inJustDecodeBounds = true }
        android.graphics.BitmapFactory.decodeFile(tmp.path, o)
        return o.outWidth > 0 && o.outHeight > 0
    }

    /** 图片解码两条腿（2026-11-09 盘点）：BitmapFactory 先按视口上限 2048px 采样（原图不进内存）；
     *  读不出宽高或解不出再交给 ImageDecoder——heic/heif/avif/tif/tiff 这类要新系统解码器的格式走这条路，
     *  API 28+ 才有；26/27 上它直接缺席，调用方按失败文案处理。 */
    private fun decodePreviewBitmap(tmp: java.io.File): Bitmap? {
        val bounds = android.graphics.BitmapFactory.Options().apply { inJustDecodeBounds = true }
        android.graphics.BitmapFactory.decodeFile(tmp.path, bounds)
        if (bounds.outWidth > 0 && bounds.outHeight > 0) {
            var sample = 1
            while (bounds.outWidth / (sample * 2) >= 2048 || bounds.outHeight / (sample * 2) >= 2048) sample *= 2
            val bmp = android.graphics.BitmapFactory.decodeFile(tmp.path, android.graphics.BitmapFactory.Options().apply { inSampleSize = sample })
            if (bmp != null) return bmp
        }
        if (android.os.Build.VERSION.SDK_INT < 28) return null
        return try {
            // decodeBitmap(Source, OnHeaderDecodedListener)：回调里按 2048px 上限缩着解，与 BitmapFactory 同口径
            val src = android.graphics.ImageDecoder.createSource(tmp)
            android.graphics.ImageDecoder.decodeBitmap(src, object : android.graphics.ImageDecoder.OnHeaderDecodedListener {
                override fun onHeaderDecoded(decoder: android.graphics.ImageDecoder,
                                             info: android.graphics.ImageDecoder.ImageInfo,
                                             source: android.graphics.ImageDecoder.Source) {
                    val iw = info.size.width; val ih = info.size.height
                    val scale = minOf(1f, 2048f / maxOf(iw, ih).toFloat())
                    decoder.setTargetSize((iw * scale).toInt().coerceAtLeast(1), (ih * scale).toInt().coerceAtLeast(1))
                    decoder.setAllocator(android.graphics.ImageDecoder.ALLOCATOR_DEFAULT)
                }
            })
        } catch (_: Exception) { null }
    }

    /** SVG 预览（2026-11-09 盘点）：系统位图解码器不吃矢量格式，raw 拉原文本交给 WebView 画；
     *  与阅读页 WebView 同一套设置（横向可滑、viewport 生效），退场即删缓存副本。 */
    private fun openSvgFile(root: View, path: String, name: String, shownPath: String) {
        root.findViewById<ScrollView>(R.id.reader_scroll).visibility = View.GONE
        root.findViewById<EditText>(R.id.reader_edit).visibility = View.GONE
        root.findViewById<View>(R.id.reader_image).visibility = View.GONE
        root.findViewById<com.lbzz.servicemanager.PdfPageView>(R.id.reader_pdf).visibility = View.GONE
        root.findViewById<Button>(R.id.reader_raw).visibility = View.GONE
        root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).refreshEnabled = false
        val web = root.findViewById<WebView>(R.id.reader_web)
        val area = root.findViewById<TextView>(R.id.reader_text)
        web.visibility = View.VISIBLE
        web.settings.javaScriptEnabled = false   // 预览本地矢量图，不给脚本
        web.settings.allowFileAccess = false
        web.settings.allowContentAccess = false
        web.settings.builtInZoomControls = true
        web.settings.displayZoomControls = false
        web.settings.useWideViewPort = true
        web.settings.loadWithOverviewMode = false
        web.isHorizontalScrollBarEnabled = true
        web.webViewClient = WebViewClient()
        var alive = true
        var networkFailed = false
        executor.execute {
            try {
                val base = resolvedBase ?: run { networkFailed = true; throw Exception("未连接守护程序") }
                val c = URL("$base/api/v1/files/raw?path=" + enc(path)).openConnection() as HttpURLConnection
                c.requestMethod = "GET"; c.connectTimeout = 3000; c.readTimeout = 60000
                c.setRequestProperty("X-Android-ID", deviceId())
                val code = c.responseCode
                if (code !in 200..299) {
                    val msg = try { JSONObject(c.errorStream?.bufferedReader()?.use { it.readText() } ?: "").optString("message", "HTTP $code") } catch (_: Exception) { "HTTP $code" }
                    throw Exception(msg)
                }
                val text = c.inputStream.use { it.readBytes().toString(Charsets.UTF_8) }
                if (!alive) return@execute
                runOnUiThread { web.loadDataWithBaseURL(null, text, "image/svg+xml", "utf-8", null) }
            } catch (e: Exception) {
                if (!alive) return@execute
                networkFailed = true
                runOnUiThread {
                    web.visibility = View.GONE
                    area.text = "图片加载失败：${e.message ?: "未知错误"}"
                    root.findViewById<ScrollView>(R.id.reader_scroll).visibility = View.VISIBLE
                }
            }
        }
        openPage("reader", root, onLeave = {
            alive = false
            web.loadUrl("about:blank")
            if (networkFailed) executor.execute { reprobeLan() }
        })
    }

    private fun openImageFile(root: View, path: String, name: String, shownPath: String) {
        root.findViewById<ScrollView>(R.id.reader_scroll).visibility = View.GONE
        root.findViewById<EditText>(R.id.reader_edit).visibility = View.GONE
        root.findViewById<WebView>(R.id.reader_web).visibility = View.GONE
        root.findViewById<com.lbzz.servicemanager.PdfPageView>(R.id.reader_pdf).visibility = View.GONE
        root.findViewById<Button>(R.id.reader_raw).visibility = View.GONE
        root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).refreshEnabled = false
        val image = root.findViewById<ImageZoomView>(R.id.reader_image); image.visibility = View.VISIBLE   // 捏合缩放/双击放大/拖拽平移（SubsamplingScaleImageView）
        val scroll = root.findViewById<ScrollView>(R.id.reader_scroll)
        val area = root.findViewById<TextView>(R.id.reader_text)
        var cacheFile: java.io.File? = null
        var convFile: java.io.File? = null      // 系统位图解码器读不出的格式（heic/avif/tif）转出的 PNG 副本
        var alive = true
        var networkFailed = false
        executor.execute {
            try {
                val base = resolvedBase ?: run { networkFailed = true; throw Exception("未连接守护程序") }
                val tmp = java.io.File.createTempFile("reader-img-", "." + name.substringAfterLast('.', "jpg"), cacheDir)
                val c = URL("$base/api/v1/files/raw?path=" + enc(path)).openConnection() as HttpURLConnection
                c.requestMethod = "GET"
                c.connectTimeout = 3000; c.readTimeout = 60000
                c.setRequestProperty("X-Android-ID", deviceId())
                val code = c.responseCode
                if (code !in 200..299) {
                    val msg = try { JSONObject(c.errorStream?.bufferedReader()?.use { it.readText() } ?: "").optString("message", "HTTP $code") } catch (_: Exception) { "HTTP $code" }
                    throw Exception(msg)
                }
                c.inputStream.use { input -> java.io.FileOutputStream(tmp).use { input.copyTo(it, 8192) } }
                cacheFile = tmp
                // 分块解码器自己会读宽高：BitmapFactory 认得的格式直接喂原文件；
                // 认不出的（heic/heif/avif/tif/tiff）先用 ImageDecoder 转成 PNG 副本再喂，缩放照样能用
                val feedFile = if (bitmapDecodable(tmp)) tmp else decodePreviewBitmap(tmp)?.let { bmp ->
                    val conv = java.io.File(cacheDir, "reader-img-conv-${System.currentTimeMillis()}.png")
                    try { java.io.FileOutputStream(conv).use { bmp.compress(Bitmap.CompressFormat.PNG, 100, it) }; conv } catch (_: Exception) { null }
                }
                if (feedFile != null && feedFile !== tmp) convFile = feedFile
                if (!alive) return@execute
                runOnUiThread {
                    if (feedFile != null) {
                        image.showFile(feedFile)   // 分块解码＋捏合缩放（边界已放开，见 ImageZoomView）
                    } else {
                        area.text = "无法解码这张图片（文件损坏，或这台设备的系统解码器不支持该格式）"
                        image.visibility = View.GONE; scroll.visibility = View.VISIBLE
                    }
                }
            } catch (e: Exception) {
                if (!alive) return@execute
                networkFailed = true
                runOnUiThread {
                    area.text = "图片加载失败：${e.message ?: "未知错误"}"
                    image.visibility = View.GONE; scroll.visibility = View.VISIBLE
                }
            }
        }
        openPage("reader", root, onLeave = {
            alive = false
            cacheFile?.let { try { it.delete() } catch (_: Exception) {} }
            convFile?.let { try { it.delete() } catch (_: Exception) {} }
            // 隧道兜底：局域网请求挂了就在后台重探路由，平台不阻塞离开页面的手势
            if (networkFailed) executor.execute { reprobeLan() }
        })
    }

    /** 聊天正文里的链接路由：file:// 与守护文件预览链接（files/content?path=…）直接进阅读页预览，
     *  其余 http(s) 交系统浏览器。配 ArrowKeyMovementMethod 子类，不抢长按选择文本的手势。 */
    fun openChatLink(link: String) {
        when {
            link.startsWith("file://") -> {
                val path = link.removePrefix("file://")
                if (path.isBlank()) return
                openFile(path, path.substringAfterLast('/'))
            }
            link.contains("/api/v1/files/content") -> {
                val path = Uri.parse(link).getQueryParameter("path")
                if (path.isNullOrBlank()) return
                openFile(path, path.substringAfterLast('/'))
            }
            link.startsWith("http://") || link.startsWith("https://") -> openUrl(link)
        }
    }

    private class ChatLinkMovement : android.text.method.ArrowKeyMovementMethod() {
        override fun onTouchEvent(widget: TextView, buffer: android.text.Spannable, event: MotionEvent): Boolean {
            if (event.action == MotionEvent.ACTION_UP) {
                // 点击落点 → 字符偏移 → 该位置有没有 URLSpan（Markdown 链接由 Markwon 贴上去）。
                // getOffsetForPosition 比"先查选区起点"准：纯单击（无长按选择）时选区不在手指下。
                val off = widget.getOffsetForPosition(event.x, event.y)
                val span = if (off >= 0 && off < buffer.length)
                    buffer.getSpans(off, off, android.text.style.URLSpan::class.java).firstOrNull() else null
                if (span != null) {
                    (widget.context as? MainActivity)?.openChatLink(span.url ?: return true)
                    return true
                }
            }
            return super.onTouchEvent(widget, buffer, event)
        }
    }

    /** 读文件页：默认渲染阅读；右上「编辑」进入编辑态（按钮变「保存」），保存后原地回到阅读态。 */
    private fun openFile(path: String, name: String) {
        // zip 不进阅读器：弹内部条目列表，点文本条目在线预览
        if (name.substringAfterLast('.', "").lowercase() == "zip") { openZipPreview(path, name); return }
        // APK 不进阅读器：拉原始字节下载后直接调起系统安装器
        if (name.substringAfterLast('.', "").lowercase() == "apk") { installApkFromFilesPage(path, name); return }
        val root = LayoutInflater.from(this).inflate(R.layout.page_reader, null)
        // 音频类文件不进文本阅读器，直接进播放页
        if (name.substringAfterLast('.', "").lowercase() in AUDIO_EXTS) { openAudioFile(root, path, name); return }
        // 图片类文件不进文本阅读器：raw 拉原始字节落缓存再解码预览；svg 走 WebView 矢量渲染
        if (name.substringAfterLast('.', "").lowercase() in IMAGE_EXTS) { openImageFile(root, path, name, pretty(path)); return }
        if (name.substringAfterLast('.', "").lowercase() in SVG_EXTS) { openSvgFile(root, path, name, pretty(path)); return }
        val area = root.findViewById<TextView>(R.id.reader_text)
        val web = root.findViewById<WebView>(R.id.reader_web)
        val pdf = root.findViewById<com.lbzz.servicemanager.PdfPageView>(R.id.reader_pdf)
        val pullRefresh = root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh)
        pullRefresh.onRefresh = {
            if (web.visibility == View.VISIBLE) { web.reload(); pullRefresh.finishRefresh() }
            else request("GET", "/api/v1/files/content?path=" + enc(path)) { text, error -> runOnUiThread {
                if (error != null) area.text = "读取失败：$error" else try { val fresh = JSONObject(text ?: ""); val source = fresh.optString("text"); area.text = if (editMarkdown) renderMarkdown(source) else source } catch (e: Exception) { area.text = "读取失败：${e.message}" }
                pullRefresh.finishRefresh()
            } }
        }
        val meta = TextView(this).apply { visibility = View.GONE }
        val rawBtn = root.findViewById<Button>(R.id.reader_raw)
        val scroll = root.findViewById<ScrollView>(R.id.reader_scroll)
        val editor = root.findViewById<EditText>(R.id.reader_edit)
        editArea = editor
        web.settings.javaScriptEnabled = true
        web.settings.allowFileAccess = false
        web.settings.allowContentAccess = false
        web.settings.builtInZoomControls = true
        web.settings.displayZoomControls = false
        // 宽内容横向可滑：让页面自己的 viewport 生效，且不自动缩到屏宽（缩完就没有可滑距离了）
        web.settings.useWideViewPort = true
        web.settings.loadWithOverviewMode = false
        web.isHorizontalScrollBarEnabled = true
        web.webViewClient = WebViewClient()
        meta.text = pretty(path); area.text = "正在读取…"
        // PDF cache 文件路径：异步接口返回后赋值，离开阅读页时删掉（renderer/fd 由每页 lambda 自管，不在此处持有）
        val pdfHolder = arrayOfNulls<java.io.File>(1)
        // 阅读器叠在打开它的那一页之上（文件页；从壳跳转也是先落文件页），页头 ‹ 退一层就回到那一页
        openPage("reader", root, onLeave = {
            if (editTarget != null && ::editArea.isInitialized) {
                val kb = getSystemService(INPUT_METHOD_SERVICE) as InputMethodManager
                kb.hideSoftInputFromWindow(editArea.windowToken, 0)
            }
            editTarget = null; editDirty = false   // 退场即丢草稿，编辑态不跨页留存
            pdfHolder[0]?.let { try { it.delete() } catch (_: Exception) {} }
            pdfHolder[0] = null
        })
        request("GET", "/api/v1/files/content?path=" + enc(path)) { text, error -> runOnUiThread {
            if (error != null) {
                val why = try { if (text != null) JSONObject(text).optString("error") else "" } catch (_: Exception) { "" }
                if (why == "not-a-file") { filePath = path; showFiles(reload = true); return@runOnUiThread }
                area.text = "读取失败：$error"; return@runOnUiThread
            }
            val data = try { JSONObject(text!!) } catch (e: Exception) { area.text = "返回数据格式错误：${e.message}"; return@runOnUiThread }
            if (!data.optBoolean("ok")) {
                if (data.optString("error") == "not-a-file") { filePath = path; showFiles(reload = true); return@runOnUiThread }
                area.text = data.optString("message", "读取失败"); return@runOnUiThread
            }
            val kind = data.optString("kind")
            if (kind == "pdf") {
                area.visibility = View.GONE; scroll.visibility = View.GONE; web.visibility = View.GONE
                pdf.visibility = View.VISIBLE; rawBtn.visibility = View.GONE; pullRefresh.refreshEnabled = false
                pdf.reset()
                val bytes = try { Base64.decode(data.optString("data"), Base64.DEFAULT) } catch (_: Exception) { null }
                if (bytes == null || bytes.isEmpty()) { area.text = data.optString("message", "PDF 暂不支持预览"); area.visibility = View.VISIBLE; pdf.visibility = View.GONE; pullRefresh.refreshEnabled = true; return@runOnUiThread }
                val file = java.io.File(cacheDir, "preview-${System.currentTimeMillis()}.pdf")
                try {
                    file.writeBytes(bytes)
                    // 复用 PdfRenderer：仅用于读 pageCount / 第一页尺寸后关闭；PageSource 内每页独立 renderer+fd，避免单 renderer 与多页并发 openPage 冲突导致 native 抛异常卡在"加载中"
                    val descriptor = ParcelFileDescriptor.open(file, ParcelFileDescriptor.MODE_READ_ONLY)
                    val measureRenderer = PdfRenderer(descriptor)
                    val pageCount = measureRenderer.pageCount
                    val first = measureRenderer.openPage(0)
                    val pageW = first.width; val pageH = first.height; first.close()
                    measureRenderer.close(); descriptor.close()
                    meta.text = pretty(path) + " · " + data.optString("sizeText") + " · $pageCount 页"
                    pdf.setSource(PdfPageView.PageSource { index, targetWidth, callback ->
                        var d2: ParcelFileDescriptor? = null
                        var r2: PdfRenderer? = null
                        var p: PdfRenderer.Page? = null
                        try {
                            d2 = ParcelFileDescriptor.open(file, ParcelFileDescriptor.MODE_READ_ONLY)
                            r2 = PdfRenderer(d2)
                            p = r2.openPage(index)
                            // 限制目标宽度 ≤ 1080，避免大屏扫描版 PDF 一次性吃 GB 级 bitmap；PdfRenderer 仅支持 ARGB_8888（RGB_565 会抛 Unsupported pixel format）
                            val target = targetWidth.coerceAtMost(1080).coerceAtLeast(360)
                            val scale = target.toFloat() / p.width
                            val w = (p.width * scale).toInt().coerceAtLeast(1)
                            val h = (p.height * scale).toInt().coerceAtLeast(1)
                            val bmp = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888)
                            bmp.eraseColor(Color.WHITE)
                            p.render(bmp, null, null, PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY)
                            callback(bmp)
                        } catch (e: Exception) {
                            android.util.Log.e("PdfPreview", "render page=$index failed: ${e.javaClass.simpleName}: ${e.message}", e)
                            callback(null)
                        } finally {
                            try { p?.close() } catch (_: Exception) {}
                            try { r2?.close() } catch (_: Exception) {}
                            try { d2?.close() } catch (_: Exception) {}
                        }
                    }, pageCount, pageW, pageH)
                    pdfHolder[0] = file   // 留给 onLeave 统一删 cache 文件（renderer/fd 由每页 lambda 自管）
                    return@runOnUiThread
                } catch (e: Exception) { try { file.delete() } catch (_: Exception) {}; pdf.reset(); pdf.visibility = View.GONE; area.visibility = View.VISIBLE; area.text = "PDF 预览失败：${e.message}"; pullRefresh.refreshEnabled = true }
                return@runOnUiThread
            }
            if (kind != "text" && kind != "html") { area.text = data.optString("message", "这个文件不是文本"); rawBtn.visibility = View.GONE; return@runOnUiThread }
            var raw = data.optString("text")
            editTarget = path; editName = name; editMarkdown = data.optBoolean("markdown"); editDirty = false
            val note = ArrayList<String>(); note.add(data.optString("sizeText"))
            if (data.optBoolean("truncated")) note.add("只读到前 ${data.optInt("shownBytes")} 字节")
            val noteText = note.joinToString(" · ")
            meta.text = pretty(path) + " · " + noteText
            val imm = getSystemService(INPUT_METHOD_SERVICE) as InputMethodManager
            var readingOffset = 0   // 进编辑前阅读视图的滚动位置，保存后原位恢复，不跳回页顶
            var goEditor: (() -> Unit)? = null   // 两个视图函数互相引用，用变量解开先后声明顺序
            fun showReading() {
                imm.hideSoftInputFromWindow(editor.windowToken, 0)
                editor.visibility = View.GONE; area.visibility = View.VISIBLE
                if (kind == "html") {
                    web.visibility = View.VISIBLE; scroll.visibility = View.GONE
                    web.loadDataWithBaseURL(null, raw, "text/html", "utf-8", null)
                } else {
                    web.visibility = View.GONE; scroll.visibility = View.VISIBLE
                    area.text = if (editMarkdown) renderMarkdown(raw) else raw
                }
                meta.text = pretty(path) + " · " + noteText
                rawBtn.text = "编辑"; rawBtn.setTextColor(getColor(R.color.accent))
                rawBtn.setOnClickListener { goEditor?.invoke() }
                if (readingOffset > 0) scroll.post { scroll.scrollTo(0, readingOffset) }
            }
            fun showEditor() {
                readingOffset = scroll.scrollY
                web.visibility = View.GONE; scroll.visibility = View.GONE
                editor.setText(raw); editor.visibility = View.VISIBLE
                editor.setTextColor(getColor(R.color.white))
                editor.requestFocus(); editor.setSelection(editor.text.length)
                meta.text = pretty(path) + " · 编辑中"
                rawBtn.text = "保存"; rawBtn.setTextColor(getColor(R.color.green))
                rawBtn.setOnClickListener {
                    val content = editor.text.toString()
                    rawBtn.text = "…"; rawBtn.isEnabled = false
                    request("POST", "/api/v1/files/write", JSONObject().put("path", path).put("content", content).toString()) { resp, error -> runOnUiThread {
                        rawBtn.isEnabled = true
                        if (error != null) {
                            val why = try { if (resp != null) JSONObject(resp).optString("error") else "" } catch (_: Exception) { "" }
                            val msg = try { if (resp != null) JSONObject(resp).optString("message") else "" } catch (_: Exception) { "" }
                            rawBtn.text = "保存"
                            iconlessToast(if (why == "too-large-to-save") "文件太大，不能在这里保存" else (if (msg.isNotEmpty()) msg else "保存失败：$error"),Toast.LENGTH_LONG)
                            return@runOnUiThread
                        }
                        raw = content   // 保存成功：不重建页面，直接切回阅读态并恢复滚动位置
                        iconlessToast("已保存",Toast.LENGTH_SHORT)
                        showReading()
                    } }
                }
                imm.showSoftInput(editor, InputMethodManager.SHOW_IMPLICIT)
            }
            goEditor = { showEditor() }
            showReading()
        } }
    }

    private fun deviceId(): String = Settings.Secure.getString(contentResolver, Settings.Secure.ANDROID_ID) ?: "unknown"
    private fun pretty(path: String): String {
        if (homePath.isNotEmpty() && (path == homePath || path.startsWith("$homePath/"))) return "~" + path.substring(homePath.length)
        return path
    }
    private fun enc(value: String): String = URLEncoder.encode(value, "UTF-8")
    private fun dp(value: Int): Int = (value * resources.displayMetrics.density).toInt()
    private fun iconFor(e: JSONObject): Int {
        if (e.optBoolean("dir")) return R.drawable.ic_file_dir
        return when (e.optString("suffix")) {
            ".md", ".markdown" -> R.drawable.ic_file_doc
            ".png", ".jpg", ".jpeg", ".gif", ".webp", ".heic", ".heif", ".avif", ".bmp", ".tif", ".tiff", ".ico", ".svg" -> R.drawable.ic_file_image
            ".mp4", ".mov", ".m4a" -> R.drawable.ic_file_media
            ".mp3", ".wav", ".flac" -> R.drawable.ic_file_media
            ".zip", ".tar", ".gz", ".dmg", ".apk", ".pkg" -> R.drawable.ic_file_zip
            ".json", ".yaml", ".yml", ".toml", ".py", ".js", ".ts", ".kt", ".java", ".sh", ".html", ".css" -> R.drawable.ic_file_code
            else -> R.drawable.ic_file_doc
        }
    }

    // ---- 极简 Markdown 排版：标题加粗放大、代码等宽、列表加圆点、引用变灰 ----
    private val mdInline = Regex("\\*\\*(.+?)\\*\\*|`([^`]+)`|\\[([^\\]]+)\\]\\(([^)]+)\\)")

    private fun emit(sb: SpannableStringBuilder, text: String, color: Int, bold: Boolean = false, mono: Boolean = false, italic: Boolean = false, scale: Float = 1f) {
        if (text.isEmpty()) return
        val start = sb.length; sb.append(text); val end = sb.length
        val flag = Spanned.SPAN_EXCLUSIVE_EXCLUSIVE
        sb.setSpan(ForegroundColorSpan(color), start, end, flag)
        if (bold) sb.setSpan(StyleSpan(android.graphics.Typeface.BOLD), start, end, flag)
        if (italic) sb.setSpan(StyleSpan(android.graphics.Typeface.ITALIC), start, end, flag)
        if (mono) sb.setSpan(TypefaceSpan("monospace"), start, end, flag)
        if (scale != 1f) sb.setSpan(RelativeSizeSpan(scale), start, end, flag)
    }

    private fun inlineMd(sb: SpannableStringBuilder, text: String, color: Int, bold: Boolean = false, italic: Boolean = false, scale: Float = 1f) {
        var last = 0
        for (m in mdInline.findAll(text)) {
            if (m.range.first > last) emit(sb, text.substring(last, m.range.first), color, bold = bold, italic = italic, scale = scale)
            val g = m.groupValues
            when {
                g[1].isNotEmpty() -> emit(sb, g[1], color, bold = true, scale = scale)
                g[2].isNotEmpty() -> emit(sb, g[2], getColor(R.color.accent), mono = true, scale = scale * 0.94f)
                else -> { emit(sb, g[3], getColor(R.color.accent), bold = bold, scale = scale); emit(sb, " (" + g[4] + ")", getColor(R.color.muted), mono = true, scale = scale * 0.8f) }
            }
            last = m.range.last + 1
        }
        if (last < text.length) emit(sb, text.substring(last), color, bold = bold, italic = italic, scale = scale)
    }

    private fun renderMarkdown(src: String): CharSequence {
        val sb = SpannableStringBuilder()
        val white = getColor(R.color.white); val muted = getColor(R.color.muted); val accent = getColor(R.color.accent)
        var inCode = false
        for (line in src.split("\n")) {
            val t = line.trimEnd()
            if (t.startsWith("```")) { inCode = !inCode; emit(sb, t, muted, mono = true, scale = 0.85f); sb.append("\n"); continue }
            if (inCode) { emit(sb, if (t.isEmpty()) " " else "   " + t, muted, mono = true, scale = 0.92f); sb.append("\n"); continue }
            val heading = Regex("^(#{1,6})\\s+(.*)$").find(t)
            if (heading != null) {
                if (sb.isNotEmpty()) sb.append("\n")
                val scale = when (heading.groupValues[1].length) { 1 -> 1.45f; 2 -> 1.25f; 3 -> 1.12f; else -> 1.0f }
                inlineMd(sb, heading.groupValues[2], white, bold = true, scale = scale); sb.append("\n"); continue
            }
            if (Regex("^\\s*[-*]{3,}\\s*$").matches(t)) { emit(sb, "────────────────────", muted); sb.append("\n"); continue }
            val quote = Regex("^>\\s?(.*)$").find(t)
            if (quote != null) { emit(sb, "▏ ", accent); inlineMd(sb, quote.groupValues[1], muted, italic = true); sb.append("\n"); continue }
            val bullet = Regex("^(\\s*)([-*+]|\\d+\\.)\\s+(.*)$").find(t)
            if (bullet != null) {
                val mark = bullet.groupValues[2]
                emit(sb, "  ".repeat(bullet.groupValues[1].length.coerceAtMost(3) + 1) + (if (mark.length == 1) "•" else mark) + " ", muted)
                inlineMd(sb, bullet.groupValues[3], white); sb.append("\n"); continue
            }
            if (t.startsWith("|")) { emit(sb, t, white, mono = true, scale = 0.86f); sb.append("\n"); continue }
            inlineMd(sb, t, white); sb.append("\n")
        }
        return sb
    }

    /** 服务页/文件页回到前台即自动刷新（原手动刷新按钮移除后的替代路径）。 */
    override fun onResume() {
        super.onResume()
        WaterMotion.register(applicationContext)   // 水位罐运动引擎：回前台注册加速度计
        if (h5TiltWanted && h5TiltListener == null) h5StartTilt()  // 游戏页感应：回前台续绑
        NetAnnouncer.onFront(applicationContext)  // 回前台=正要操作设备的时刻，顺手发一次上线信号
        // 回前台先补一次 LAN 重探：人在家回到 Wi-Fi 时，下一次刷新就走局域网（隧道失败历史不再锁定路由）
        if (resolvedBase == tunnelBase) executor.execute { reprobeLan() }
        when (pageName) {
            "services" -> if (::message.isInitialized) refresh()
            "files" -> if (::fileSummary.isInitialized) loadDir(filePath)
            "schedule" -> schedulePage?.let { loadSchedule(it) }   // 回前台重读排班，「还有几小时」才不会被旧值糊住
            else -> {}
        }
        // 聊天页：回前台重拉会话清单（名字/时间会变）；真的离开过 APP 还要重建事件流
        // 并拉一次最新历史——后台冻结期间流已僵死，重连定时器也停摆（2026-11-07 用户报"必须杀掉重开"）
        chatRefreshSessions?.invoke()
        purgeWebViewCacheOnce()   // 扩展改"未下载不给用"后，把改造前的 WebView 旧缓存清一次
        maybeCleanCache()   // 每日一次的缓存清扫（本机幂等标记，不依赖守护排班）
    }

    override fun onPause() {
        WaterMotion.unregister(applicationContext)   // 离开前台即停传感器，不白耗电
        if (h5TiltWanted) h5UnbindTilt()             // 游戏页的感应同理：留意愿，回前台再绑
        super.onPause()
    }

    /** 离开 APP 即记一笔：只有真离开过（onStop）才需要在回前台时重建事件流。 */
    override fun onStop() {
        wasBackgrounded = true
        super.onStop()
    }

    override fun onDestroy(){
        stopLogStream()
        // 聊天页是常驻主页，SSE 连接不随页面切换断开，只在 Activity 销毁时收尾
        chatGen++
        bridgeEventStream?.cancel(); bridgeEventStream = null
        executor.shutdownNow()
        super.onDestroy()
    }
}
