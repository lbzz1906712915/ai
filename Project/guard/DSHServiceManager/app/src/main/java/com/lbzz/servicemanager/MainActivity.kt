package com.lbzz.servicemanager

import android.animation.ValueAnimator
import android.content.ComponentName
import android.content.Intent
import android.content.ServiceConnection
import android.content.pm.PackageManager
import android.net.Uri
import android.app.Dialog
import android.app.AlertDialog
import android.os.Build
import android.os.Bundle
import android.os.IBinder
import android.os.ParcelFileDescriptor
import android.graphics.Bitmap
import android.graphics.Color
import android.graphics.pdf.PdfRenderer
import android.util.Base64
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.text.Editable
import android.text.SpannableStringBuilder
import android.text.Spanned
import android.text.TextWatcher
import android.text.style.ForegroundColorSpan
import android.text.style.RelativeSizeSpan
import android.text.style.StyleSpan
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

class MainActivity : ComponentActivity() {
    // 并发线程池：文件页点目录、隧道页、状态刷新可能同时发请求；单线程队列会让
    // 一个慢请求（如等局域网地址超时）把后面所有点击都堵上。
    private val executor = Executors.newFixedThreadPool(4)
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
    private val fixed = listOf(Triple("practice", "Practice", 19531), Triple("tunnel", "隧道", 10585))
    private lateinit var message: TextView
    private lateinit var list: LinearLayout
    private lateinit var servicesLoading: View
    /** 首页是否分了三栏（宽平板）：分栏后栏内可用宽度只剩屏宽 1/3，栏内卡片按 1/3 宽算列数。 */
    private var homeThreeCol = false
    private lateinit var pager: ViewPager2
    private lateinit var overlay: FrameLayout
    private lateinit var tabsBar: View
    private lateinit var tabServices: View
    private lateinit var tabTools: View
    private lateinit var tabBottom: View
    /** 浮在 pager 之上的一层子页面：页面视图 + 身份 + 归属底栏 Tab + 退场要做的清理。 */
    private class Overlay(val view: View, val name: String, val tab: String, val hideDock: Boolean = false, val onLeave: (() -> Unit)? = null)
    /** 子页面栈，栈顶就是用户当前看到的页；"返回"永远只退一层，回到它的父页。 */
    private val overlays = ArrayList<Overlay>()
    private var pageName = ""
    // pager 两个主页面的身份，dock 直达、页面切换回调与子页面归属底栏共用这一份（别再两处各写一遍）
    private val pageNames = arrayOf("services", "tools")

    /** 设备卡状态（守护 /status devices[] 的本地镜像）；busy/self 一律以守护判定为准，这里的清单只做首帧占位。 */
    private data class DeviceCardState(
        val key: String, val name: String, val token: String,
        val busy: Boolean, val self: Boolean, val discovered: Boolean? = null, val metrics: String = "",
        val statusText: String = "", val hint: String = "",
    )
    private var tunnelEntryLoaded = false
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
        val shell = LayoutInflater.from(this).inflate(R.layout.page_shell, null)
        tabsBar = shell.findViewById(R.id.tabs)
        tabServices = shell.findViewById(R.id.tab_services); tabTools = shell.findViewById(R.id.tab_tools); tabBottom = tabTools
        pager = shell.findViewById(R.id.pager); overlay = shell.findViewById(R.id.overlay)
        listOf(tabServices, tabTools).forEach { pressScale(it) }
        tabServices.setOnClickListener { goTab(0) }
        tabTools.setOnClickListener { goTab(1) }
        // 五个主页面全部用真实滑动组件（ViewPager2）：跟手拖动、边界自然停、拖动中就近点亮 Tab
        pager.adapter = object : RecyclerView.Adapter<RecyclerView.ViewHolder>() {
            override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): RecyclerView.ViewHolder {
                val v = when (viewType) { 0 -> buildServicesPage(); else -> buildToolsPage() }
                // ViewPager2 要求每页严格 match_parent：null 父布局 inflate 出来的视图没有布局参数，会被当作 wrap_content 而崩溃
                v.layoutParams = ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
                return object : RecyclerView.ViewHolder(v) {}
            }
            override fun getItemViewType(position: Int) = position
            override fun getItemCount() = 2
            override fun onBindViewHolder(holder: RecyclerView.ViewHolder, position: Int) {}
            override fun onViewAttachedToWindow(holder: RecyclerView.ViewHolder) {
                // 工具页仅负责入口卡片，不触发旧行情页的数据加载。
            }
        }
        pager.registerOnPageChangeCallback(object : ViewPager2.OnPageChangeCallback() {
            override fun onPageScrolled(position: Int, positionOffset: Float, offsetPx: Int) {
                if (overlays.isNotEmpty()) return
                // 拖动中实时点亮：按最近一页高亮 dock，跟手切换
                paintTabs(pageNames[if (positionOffset > 0.5f) position + 1 else position])
            }
            override fun onPageSelected(position: Int) {
                if (overlays.isNotEmpty()) return  // 有子页面浮在上面时，页面命名由栈自己负责
                pageName = pageNames[position]
                paintTabs(pageName)
                when (position) {
                    0 -> if (::message.isInitialized) refresh()
                    1 -> Unit   // 工具入口页
                }
            }
        })
        setContentView(shell)
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                // 返回只有一个含义：回父页。有子页面浮着就先退一层（文件页正多选时先收选择态，不算一层），
                // 栈空了才在主页面之间退（工具页 → 服务页）；服务页是根，再退才退出应用。
                if (overlays.isNotEmpty()) {
                    if (pageName == "files" && fileSelectMode) clearSelection() else popOverlay()
                    return
                }
                if (pager.currentItem != 0) goTab(0) else finish()
            }
        })
        pageName = "services"; paintTabs("services")
        // 连接方式判定：冷启动只在这里做一次（并发探测局域网/公网，先回 200 的赢），
        // 之后全部请求直连选定地址、零判断；探测完成前的请求会在 executor 队列自然排队。
        executor.execute { resolvedBase = probeBase() }
        // 等 pager 首次布局、服务页视图真正建好（message 初始化）后再拉状态；顺手拉翻译词典
        pager.post { if (::message.isInitialized) { refresh(); loadDict() } }
        handleOpenIntent(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent); setIntent(intent); handleOpenIntent(intent)
    }

    /** 从 Harness 壳跳过来：直接落到该文件所在目录并打开阅读器。 */
    private fun handleOpenIntent(intent: Intent?) {
        val raw = intent?.getStringExtra("path")?.trim()?.takeIf { it.isNotEmpty() } ?: return
        filePath = raw.substringBeforeLast('/')
        showFiles()
        openFile(raw, raw.substringAfterLast('/'))
    }

    /**
     * 挂一层子页面（浮在 pager 之上，只从右滑入；入场慢、出场快一档）。
     * 页头那颗 `chip_back`（返回父页）在这里统一接线到 popOverlay()：
     * 以后新加子页面只要 include 这颗按钮就自动会返回，页面自己不再决定"返回该去哪"。
     */
    private fun mount(o: Overlay) {
        val view = o.view
        view.isClickable = true  // 覆盖页吃掉空白处触摸，防止穿透到下层卡片误跳转
        pager.isUserInputEnabled = false  // 覆盖页在上层时，别让横滑穿透到下面的 pager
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
        overlays.add(o)
        pageName = o.name
        paintTabs(o.tab)
        syncDock()
    }

    /**
     * 打开一个子页面。tab 省略时跟随父层归属（阅读器从文件页进算工具、从日志进算服务）；
     * 栈空时取 pager 当前页——子页面浮在哪一页上，底栏就点亮哪一页。
     */
    private fun openPage(name: String, view: View, tab: String? = null, hideDock: Boolean = false, onLeave: (() -> Unit)? = null) {
        val content = if (view.findViewById<View>(R.id.page_back) != null) view else withUnifiedBackBar(view, name)
        mount(Overlay(content, name, tab ?: overlays.lastOrNull()?.tab ?: pageNames[pager.currentItem], hideDock, onLeave))
    }

    /** 子页面一律摘底栏（2026-10-25 用户定）：底栏只服务主页面，子页面返回走页头。 */
    private fun syncDock() {
        tabsBar.visibility = if (overlays.isEmpty()) View.VISIBLE else View.GONE
    }

    /** 统一页头注入：没自带返回钮的子页面（隧道/定时任务/文件等）套一条「‹ + 标题」栏；已有页头的页面不动。 */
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
                "schedule" -> "定时任务"
                "files" -> "文件"
                "mac_processes" -> "Mac 进程"
                "tokenhub_quota" -> "额度"
                "reader" -> "阅读"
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
     * dock 直达某个主页面。必须先摘掉子页面：它们是浮在 pager 之上的整屏层，
     * 不退掉的话 setCurrentItem 只是在它背后换了一页，用户看到的就是"点了菜单没反应"。
     */
    private fun goTab(index: Int) {
        val changed = pager.currentItem != index
        popOverlays()
        pageName = pageNames[index]
        paintTabs(pageName)
        // 真切换由 onPageSelected 负责刷新；本来就在这一页时它不回调，这里补一次，否则落地看到的是旧数据
        if (changed) pager.setCurrentItem(index, true)
        else if (index == 0 && ::message.isInitialized) refresh()
    }

    /** 退一层子页面，回到它的父页：上一层子页面，或底下那页主页面。 */
    private fun popOverlay() {
        if (overlays.isEmpty()) return
        val top = overlays.removeAt(overlays.lastIndex)
        top.onLeave?.invoke()
        slideOut(top.view)
        revealParent(refreshUnderlying = true)
    }

    /** 一次性摘掉挂着的全部子页面（dock 直达主页面）；出栈逻辑仍只有 popOverlay 这一套。 */
    private fun popOverlays() {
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

    /** 退场后把页面身份与底栏高亮落到真正露出来的那一层；栈空才恢复 pager 横滑。 */
    private fun revealParent(refreshUnderlying: Boolean) {
        val under = overlays.lastOrNull()
        syncDock()
        if (under != null) {
            pageName = under.name
            paintTabs(under.tab)
            under.view.animate().translationX(0f).setDuration(220).setInterpolator(DecelerateInterpolator(1.3f)).start()
            return
        }
        pager.isUserInputEnabled = true   // 不退回可滑，横滑就永久失效了
        pageName = pageNames[pager.currentItem]
        paintTabs(pageName)
        if (refreshUnderlying && pageName == "services" && ::message.isInitialized) refresh()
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
            isEnabled = true
        }
    }

    // ---- 动效契约（v2）：按压反馈 / 入场级联 / 生长动画 ----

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
        root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).onRefresh = { refresh() }
        root.findViewById<View>(R.id.tunnel_entry).also{pressScale(it)}.setOnClickListener { showTunnel() }  // 首页服务入口
        autoRelaunchSwitch = root.findViewById(R.id.auto_relaunch_switch)
        autoRelaunchDetail = root.findViewById(R.id.auto_relaunch_detail)
        daemonSlot = root.findViewById(R.id.daemon_slot)
        // 开关已并入守护卡右侧（paintDaemonCard），原独立行退役不再显示
        root.findViewById<View>(R.id.auto_relaunch_row).visibility = View.GONE
        paintAutoRelaunch()
        layoutServicesPage(root)   // 平板：首页分三栏（仪表盘 / 设备 / 服务），各占 1/3 宽；手机保持一条线
        layoutDeviceGroup(root)   // 设备区按可用宽度定列：手机/分栏后上下两块，单列宽屏平板左右两块
        paintDeviceCards(root)
        return root
    }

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
            if (error != null) Toast.makeText(this, "切换失败：$error", Toast.LENGTH_SHORT).show()
            refresh()
        } }
    }

    /**
     * 首页设备组：平板/手机一排两半，定位是繁忙开关——点卡片=标记/解除繁忙，
     * 繁忙的设备构建安装与落设备测试一律止步。渲染真相始终来自守护 /status
     * （devices[]：busy/self 由守护按请求令牌与繁忙清单判定），App 不自行猜测
     * 繁忙态、也不自行判定「本机」；点按只发 POST /api/v1/devices/{key}/busy，
     * 拿回包的 devices[] 重画。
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
            // 右上角小刷新按钮：只拉指标（子 View 吃掉点击，不会误触整卡的进程列表）
            card.findViewById<ImageView>(R.id.mac_metrics_refresh)?.let { btn ->
                pressScale(btn)
                btn.setOnClickListener {
                    if (btn.animation != null) return@setOnClickListener   // 转着=在拉，不重复发
                    spinContinuous(btn, true)
                    refreshMacMetricsOnly { spinContinuous(btn, false) }
                }
            }
                box.addView(card)
            pressScale(box)
             box.setOnClickListener { showMacProcesses() }
             return
        }
        val card = LayoutInflater.from(this).inflate(R.layout.view_device_card, box, false)
        card.findViewById<TextView>(R.id.device_name).text = state.name
        card.findViewById<View>(R.id.device_local).visibility = if (state.self) View.VISIBLE else View.GONE
         card.findViewById<View>(R.id.device_debug).visibility = if (state.discovered == false) View.VISIBLE else View.GONE
        card.findViewById<TextView>(R.id.device_detail).text = listOf(state.statusText, state.hint).filter { it.isNotBlank() }.joinToString(" · ").ifBlank { state.token }
        val sw = card.findViewById<Switch>(R.id.device_switch)
        // 开=空闲、关=繁忙（关时轨道淡红）；discovered=null 表示守护还没回话，开关禁用+呼吸，绝不谎称"繁忙关"
        if (state.discovered == null) {
            sw.isEnabled = false
            sw.contentDescription = "状态读取中"
            sw.startAnimation(android.view.animation.AnimationUtils.loadAnimation(this, R.anim.skeleton_pulse))
        } else {
            sw.clearAnimation(); sw.alpha = 1f
            sw.isChecked = state.discovered && !state.busy
            sw.isEnabled = state.discovered
             sw.contentDescription = if (state.discovered) "切换繁忙" else "打开无线调试"
             sw.setOnCheckedChangeListener { _, _ -> if (state.discovered == true) toggleDeviceBusy(state, sw) }
        }
        box.addView(card)
        pressScale(box)
        box.setOnClickListener {
             when (state.discovered) {
                 null -> {}  // 读取中不响应，避免按猜测状态发指令
                 false -> if (state.self) openWirelessDebugSettings() else Toast.makeText(this, "请在 ${state.name} 上开启：设置 → 开发者选项 → 无线调试", Toast.LENGTH_LONG).show()  // 非本机设备跳本机设置页没有意义
                 true -> toggleDeviceBusy(state, box.findViewById(R.id.device_switch))
             }
         }
    }

    /** 打开本机无线调试页：无成熟直达入口（见 memory 实测），稳定跳开发者选项。 */
    private fun openWirelessDebugSettings() {
        // HyperOS/MIUI 实测：SubSettings+fragment 会被重映射（AOSP 类名落设置首页、HyperOS 类名落开发者列表），
        // 无导出组件/action 直达无线调试子页，社区也无成熟做法；只保留可靠路径：开发者选项。
        val dev = Intent(Settings.ACTION_APPLICATION_DEVELOPMENT_SETTINGS)
        if (runCatching { startActivity(dev); true }.getOrDefault(false)) return
        startActivity(Intent(Settings.ACTION_SETTINGS))
    }

    /** 点卡片切繁忙（开关在守护侧，本机也能切另一台）；结果以守护回包为准。 */
    private fun toggleDeviceBusy(state: DeviceCardState, sw: Switch? = null) {
        if (state.key == "mac") return
        val root = message.rootView  // 首页在 pager 里，覆盖页惯例同理从 rootView 找元素
        sw?.isEnabled = false
        request("POST", "/api/v1/devices/${state.key}/busy", """{"busy": ${!state.busy}}""") { body, error -> runOnUiThread {
            val devices = body?.let { runCatching { JSONObject(it).optJSONArray("devices") }.getOrNull() }
            if (error != null || devices == null) {
                Toast.makeText(this, if (error != null) "切换失败：$error" else "切换失败", Toast.LENGTH_SHORT).show()
                sw?.isEnabled = true; sw?.isChecked = !state.busy  // 失败恢复原状态，界面不撒谎
                return@runOnUiThread
            }
            applyDeviceCards(root, devices)
        } }
    }

    /** 守护 devices[] → 卡片状态并重画（/status 刷新与开关回包共用同一条路径）。 */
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
                // 开关回包可能只带 busy，不重复带 self；缺字段时沿用已有本机判定，避免关掉开关后“本机”标志消失。
                self = if (d.has("self")) d.optBoolean("self") else (old?.self ?: false),
                metrics = macMetricsText(d.optJSONObject("metrics")).ifBlank { "CPU 不可用 · 温度 不可用 · 内存 不可用 · 电量 不可用" },
                statusText = d.optString("statusText").ifBlank { old?.statusText ?: "" },
                hint = d.optString("hint").ifBlank { old?.hint ?: "" }
            )
        }
        if (next.isEmpty()) return
        deviceStates = next
        next.forEach { renderDeviceCard(root, it) }
    }
    /** 底栏高亮：只认主页身份（services / tools）。子页面挂上时传它归属的那一页，不再逐页写映射表。 */
    private fun paintTabs(tab: String) {
        // 底部导航通栏常驻（草稿）：额度/行情/子页面点亮归属 Tab，不再隐藏 dock
        tabsBar.visibility = View.VISIBLE
        for ((v, on) in listOf(tabServices to (tab == "services"), tabTools to (tab == "tools"))) {
            v.setBackgroundResource(0)
            v.findViewById<ImageView>(R.id.dock_icon).setColorFilter(getColor(if (on) R.color.accent else R.color.muted))
        }
    }
    /** 设备卡指标串的唯一格式化出口：devices[].metrics 是对象，直接 optString 会塞进原始 JSON，
     *  下游正则不认就整卡"不可用"（2026-10-07 实录：2 秒轮询路把全量路的成品字符串冲掉）。缺哪个字段单独点不可用。 */
    private fun macMetricsText(m: JSONObject?): String {
        if (m == null) return ""
        val parts = listOf<Pair<String, Any?>>("CPU" to m.opt("cpuPercent"), "温度" to m.opt("temperatureC"),
            "内存" to m.opt("memoryPercent"), "电量" to m.opt("batteryPercent"))
        return parts.joinToString(" · ") { (label, v) -> "$label ${if (v == null || v == JSONObject.NULL) "不可用" else v.toString()}" }
    }

    private fun refreshMacMetricsOnly(onDone: (() -> Unit)? = null) {
        request("GET", "/status") { body, error -> runOnUiThread {
            onDone?.invoke()
            if (error != null || body == null) { Toast.makeText(this, "指标刷新失败：${error ?: "无响应"}", Toast.LENGTH_SHORT).show(); return@runOnUiThread }
            try {
                val devices = JSONObject(body).optJSONArray("devices") ?: return@runOnUiThread
                val mac = (0 until devices.length()).map { devices.getJSONObject(it) }.firstOrNull { it.optString("key") == "mac" } ?: return@runOnUiThread
                val metrics = macMetricsText(mac.optJSONObject("metrics"))
                if (metrics.isBlank()) return@runOnUiThread   // 这次回包没有 metrics 对象：留着旧值，不许冲成"不可用"
                val old = deviceStates.firstOrNull { it.key == "mac" } ?: return@runOnUiThread
                val next = old.copy(metrics = metrics)
                deviceStates = deviceStates.map { if (it.key == "mac") next else it }
                renderDeviceCard(message.rootView, next)
            } catch (_: Exception) { }
        }}
    }

    private fun refresh() { if (list.childCount == 0) setLoading(servicesLoading, true, "正在同步服务状态…"); message.visibility = View.GONE; request("GET", "/status") { body, error -> runOnUiThread {
        message.rootView.findViewById<PullRefreshLayout>(R.id.page_pull_refresh)?.finishRefresh()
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
        try { val snapshot = JSONObject(body!!); val services = snapshot.optJSONObject("services") ?: JSONObject(); list.removeAllViews(); var running=0; var bad=0
            // 保活总开关跟守护真相走；守护在线但回包缺该字段=旧守护无保活，落实为关，不许永远假呼吸
            // 缺字段代表这次没有拿到真相，不得把未知状态落成“关闭”。
            if (snapshot.has("autoRelaunch")) autoRelaunch = snapshot.optBoolean("autoRelaunch")
            paintAutoRelaunch()
            paintDaemonCard(snapshot)
            // 设备组（繁忙开关）跟 /status 同步重画：busy/self 全按守护判定
            snapshot.optJSONArray("devices")?.let { applyDeviceCards(message.rootView, it) }
            fixed.forEach { (id,name,port) -> val s=services.optJSONObject(id); if(s?.optBoolean("running")==true) running++; if(s?.optBoolean("healthy")!=true) bad++; if (id != "tunnel") addCard(id,name,port,s) }
            val t=services.optJSONObject("tool-service"); if(t?.optBoolean("running")==true) running++; if(t?.optBoolean("healthy")!=true) bad++
            // 「最近检查」摘要挪到页眉 kicker；守护本体单独成卡（回包成功即运行中），计数含它
            message.rootView.findViewById<TextView>(resources.getIdentifier("daemon_kicker", "id", packageName))?.text="最近检查：刚刚 · ${running+1}/${fixed.size+2} 个服务运行中" + if (bad>0) " · $bad 个需关注" else ""
            message.visibility = View.GONE
            if (!tunnelEntryLoaded) { tunnelEntryLoaded = true; loadTunnelEntry() }
        } catch(e:Exception) { message.text="返回数据格式错误：${e.message}"; message.setTextColor(getColor(R.color.red)); message.visibility = View.VISIBLE; markMacUnavailable() }
    } } }
    /** 首页「常驻入口」卡的真实流量：已用/总额 + 百分比，只来自 /api/v1/tunnel/overview。 */
    private fun loadTunnelEntry() {
        val root = message.rootView
        val sub = root.findViewById<TextView>(R.id.tunnel_entry_sub) ?: return
        val pct = root.findViewById<TextView>(R.id.tunnel_entry_pct)
        request("GET", "/api/v1/tunnel/overview") { body, error -> runOnUiThread {
            if (error != null) { pct?.text = "--"; sub.text = "流量获取失败"; return@runOnUiThread }
            val d = try { JSONObject(body!!) } catch (_: Exception) { return@runOnUiThread }
            if (!d.optBoolean("ok")) { pct?.text = "--"; sub.text = d.optString("message", "流量 -- / -- GB"); return@runOnUiThread }
            val used = d.optDouble("usedGb", 0.0); val limit = d.optDouble("limitGb", 0.0)
            pct?.text = if (limit > 0) "${(used / limit * 100).toInt()}%" else "--"
            sub.text = "已用 " + "%.3f".format(used) + " / " + (if (limit > 0) "%.0f".format(limit) else "--") + " GB"
        }}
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
        val side = resources.getDimensionPixelSize(if (cols > 1) R.dimen.card_gap_side_wide else R.dimen.card_gap_side)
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

    /**
     * 首页排布：平板分三栏（仪表盘 / 设备 / 服务），各占可用宽度的 1/3、栏内竖着排；手机保持 XML 的一条线到底。
     * 返回是否分了三栏——栏内可用宽度只剩屏宽的 1/3，栏内卡片必须按 1/3 宽重算列数（flowColumns 的 span）。
     */
    private fun layoutServicesPage(root: View): Boolean {
        homeThreeCol = false
        val page = root.findViewById<ViewGroup>(R.id.services_page) ?: return false
        if (flowColumns(320, 3, 1) < 3) return false   // 宽度不够三栏（手机、小屏平板）：保持原样单列
        val macCard = page.findViewById<View>(R.id.mac_card) ?: return false
        val at = page.indexOfChild(macCard)
        if (at < 0) return false
        // 三栏内容：仪表盘 / 设备 / 服务（守护本体、自动拉起、服务列表、常驻入口都归服务栏）
        val groups = listOf(
            listOf<View>(macCard),
            listOfNotNull(
                root.findViewById<View>(R.id.device_title),
                root.findViewById<View>(R.id.device_group)),
            listOfNotNull(
                root.findViewById<View>(R.id.service_title),
                root.findViewById<View>(R.id.daemon_slot),
                root.findViewById<View>(R.id.auto_relaunch_row),
                root.findViewById<View>(R.id.service_list),
                root.findViewById<View>(R.id.tunnel_entry),
                root.findViewById<View>(R.id.servicesLoading)))
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            isBaselineAligned = false
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
        }
        groups.forEach { views ->
            val col = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
            }
            views.forEach { v -> (v.parent as? ViewGroup)?.removeView(v); col.addView(v) }
            row.addView(col)
        }
        page.addView(row, at)
        homeThreeCol = true
        return true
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
            .apply { setMargins(dp(5), 0, dp(5), dp(8)) }
        slot.addView(v)
    }

    private fun addCard(id:String,name:String,port:Int,s:JSONObject?) {
        val serviceKnown = s != null && s.has("running")
        val running = s?.optBoolean("running") == true
        val detail=listOfNotNull(s?.optString("process","")?.takeIf{it.isNotBlank()}, s?.optString("lifecycle","")?.takeIf{it.isNotBlank()}).joinToString(" · ").ifEmpty { if (serviceKnown) "内置服 · 守护自有" else "读取服务状态…" }
        val cols = serviceColumns()
        val last = if (list.childCount > 0) list.getChildAt(list.childCount - 1) as? LinearLayout else null
        val row: LinearLayout
        if (cols > 1 && last != null && (last.tag as? Int) != 1) {   // 多列：往未满的行里塞
            row = last
        } else {                                                     // 单列：每张卡独占一行
            row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
            list.addView(row, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT))
        }
        val v=LayoutInflater.from(this).inflate(R.layout.service_card,list,false)
        v.findViewById<TextView>(R.id.service_name).text=name
        v.findViewById<TextView>(R.id.service_tag).text="$port"
        v.findViewById<TextView>(R.id.service_detail).text=detail
        val pill=v.findViewById<TextView>(R.id.service_status)
        pill.text=if(!serviceKnown)"读取中…" else if(running)"运行中" else "已停止"
        pill.setTextColor(getColor(if(!serviceKnown)R.color.muted else if(running)R.color.green else R.color.red))
        pill.setBackgroundResource(if(!serviceKnown)R.drawable.tag_chip else if(running)R.drawable.pill_soft_green else R.drawable.pill_soft_red)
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
                    Toast.makeText(this, "操作失败：${e ?: "后端未确认状态"}", Toast.LENGTH_SHORT).show()
                    return@runOnUiThread
                }
                Toast.makeText(this, if (on) "服务已启动" else "服务已停止", Toast.LENGTH_SHORT).show()
                refresh()   // 结果以 /status 回包为准，重画整页（卡片重建，不必再复位开关）
            }}
        }
        // 单列卡片通栏铺满；多列时按权重均分，行间留 11dp
        val lp = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
        if (cols > 1) { lp.width = 0; lp.weight = 1f }
        lp.setMargins(dp(5), 0, dp(5), dp(8))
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
                                if (e != null) Toast.makeText(this, "关闭失败：$e", Toast.LENGTH_SHORT).show() else reload()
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
        openPage("mac_processes", root, "services"); load()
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
                if (error != null || body == null) { Toast.makeText(this, "刷新日志失败：${error ?: "无响应"}", Toast.LENGTH_SHORT).show(); return@runOnUiThread }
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
        openPage("logs", root, "services", hideDock = true, onLeave = { stopLogStream() })
        load(false)
        startLogStream(port){line,detail->runOnUiThread{if(pageName=="logs")liveAppend(line,detail)}}
    }

    // ---- 隧道配额页（v2 的 cover-tunnel）：独立整页浮层，dock 藏起；数据只来自 /api/v1/tunnel/overview，不编造 ----
    // ---- 额度页：pager 第 4 页（随 dock 真实滑动切换），不再当覆盖层挂载 ----
    private var quotaPage: View? = null

    private fun buildQuotaPage(): View {
        val root = LayoutInflater.from(this).inflate(R.layout.page_tokenhub_quota, null)
        root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).onRefresh = { loadQuotaInto(root) }
        quotaPage = root
        loadQuotaInto(root)
        return root
    }

    /** 常转刷新图标：直连四家供应商要等十几秒，一次性 650ms 假转会让用户以为没反应。 */
    private fun spinContinuous(v: View?, on: Boolean) {
        if (v == null) return
        if (!on) { v.clearAnimation(); return }
        val rot = android.view.animation.RotateAnimation(
            0f, 360f, android.view.animation.Animation.RELATIVE_TO_SELF, 0.5f,
            android.view.animation.Animation.RELATIVE_TO_SELF, 0.5f)
        rot.duration = 900
        rot.repeatMode = android.view.animation.Animation.RESTART
        rot.repeatCount = android.view.animation.Animation.INFINITE
        rot.interpolator = android.view.animation.LinearInterpolator()
        v.startAnimation(rot)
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
    // 四家供应商的密钥与元衡网页账号：首次进额度页向守护取一次，只留在内存，
    // 之后每一发读取都由手机自己直连供应商——守护不再有额度缓存，也没有任何定时预取。
    @Volatile private var quotaCreds: JSONObject? = null
    // 模型清单（守护侧模型库，也就是现有 Harness 配置的整理结果）：进页面后台取一次留内存。
    // 它不来自供应商上游，所以卡片名与模型弹窗都用它，也不为它打加载态。
    @Volatile private var harnessConfig: JSONObject? = null

    /** 模型清单只在守护侧配置里，读它是本地操作：进页面后台取一次，失败就沿用上次的。 */
    private fun loadHarnessConfig() {
        request("GET", "/api/v1/harness/models") { body, error ->
            if (error != null || body == null) return@request
            val parsed = try { JSONObject(body) } catch (e: Exception) { null } ?: return@request
            if (parsed.optJSONArray("providers") != null) harnessConfig = parsed
        }
    }

    /** 卡片与弹窗上的供应商名字取配置里的（displayName 那类），配置里没有才退回额度回包的名字。 */
    private fun configuredProviderName(quotaId: String, fallback: String): String {
        val groups = harnessConfig?.optJSONArray("providers") ?: return fallback
        val target = harnessProviderId(quotaId)
        for (i in 0 until groups.length()) {
            val group = groups.getJSONObject(i)
            if (group.optString("id") == target) return group.optString("name").ifBlank { fallback }
        }
        return fallback
    }

    /** 这家供应商在配置里的模型清单；还没取到返回 null（与"配置里没有模型"的空数组区分开）。 */
    private fun configuredModels(quotaId: String): JSONArray? {
        val groups = harnessConfig?.optJSONArray("providers") ?: return null
        val target = harnessProviderId(quotaId)
        for (i in 0 until groups.length()) {
            val group = groups.getJSONObject(i)
            if (group.optString("id") == target) return group.optJSONArray("models")
        }
        return null
    }

    /** 额度页唯一取数入口：进页面第一帧打一次、点刷新再打一次，不轮询、不读缓存。
     *
     * 旧版：整页 latch 等三屏齐才回包，已到的供应商也要陪最慢的一家一起等；UI 是「一张跨整行的加载卡」
     * 占满直到全齐——视觉与真并发相反（其实早就一家一家回，只是 UI 不显示）。
     *
     * 新版：四家卡同时摆出来，每张骨架呼吸态；fetchEach 每回包一家就 paintQuotaRow 单卡填数，
     * 全到齐才释放 loading。形态 = 真正并发。错误凭证/读不到就拉绝对不要任何全局卡。 */
    private fun loadQuotaInto(root: View) {
        if (quotaLoading) return          // 直连最慢要 20 多秒，连点只会叠请求，不放行
        val list = root.findViewById<ViewGroup>(R.id.tokenhub_list)
        val msg = root.findViewById<TextView>(R.id.tokenhub_message)
        val refresh = root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh)
        val serial = ++quotaLoadSerial
        quotaLoading = true
        refresh.isEnabled = false
        loadHarnessConfig()               // 配置清单不等额度：额度照旧直连四家，这里只把名字与模型备好
        msg.text = "正在直连四家供应商读取额度…"
        applyCardFlow(list, 260, 4)       // 平板四家并排一行；手机列数为 1，照旧上下排
        list.removeAllViews()
        quotaRowMap.clear()
        // 四家全部摆出来 + 骨架呼吸态：先到先展示，进度一眼能看
        for (id in arrayOf("tokenhub", "bai", "meta")) addQuotaRowSkeleton(list, id)
        quotaProvidersPending = quotaRowMap.size
        quotaUpdatedAt = ""
        quotaMsgOverridden = false
        val finish: () -> Unit = {
            quotaLoading = false
            refresh.finishRefresh()
            refresh.isEnabled = true
            refresh.finishRefresh()
        }
        val onOne: (JSONObject) -> Unit = { p -> runOnUiThread {
            if (serial != quotaLoadSerial) return@runOnUiThread
            paintQuotaRow(root, list, msg, p)
            quotaProvidersPending -= 1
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

    private fun harnessProviderId(provider: String): String = when (provider) {
        "tokenhub" -> "tokenhub-gpt"
        "deepseek" -> "deepseek-official"
        else -> provider
    }

    private fun toggleHarnessModel(provider: String, modelId: String, toggle: Switch, enabled: Boolean) {
        toggle.isEnabled = false
        request("POST", "/api/v1/harness/models/toggle", JSONObject().put("provider", provider).put("model", modelId).put("enabled", enabled).toString()) { body, err -> runOnUiThread {
            toggle.isEnabled = true
            if (err != null) {
                toggle.setOnCheckedChangeListener(null)
                toggle.isChecked = !enabled
                toggle.setOnCheckedChangeListener { _, value -> toggleHarnessModel(provider, modelId, toggle, value) }
                Toast.makeText(this, "模型开关未保存：$err", Toast.LENGTH_SHORT).show()
            } else {
                // 回包就是改后的整份清单：直接换成缓存，下次开弹窗不用再问守护。
                val parsed = try { JSONObject(body ?: "") } catch (e: Exception) { null }
                if (parsed?.optJSONArray("providers") != null) harnessConfig = parsed
            }
        } }
    }

    /** 模型弹窗：只列这家、名字用配置里的。清单是本地读，没有加载态。 */
    private fun showHarnessModelsDialog(provider: String, providerName: String) {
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
            loadHarnessModelsForProvider(provider, box, dialog)
        }
        dialog.show()
    }

    private fun loadHarnessModelsForProvider(provider: String, box: LinearLayout, dialog: Dialog? = null) {
        box.removeAllViews()
        val cached = configuredModels(provider)
        if (cached != null) { paintHarnessModels(provider, box, cached); return }
        // 冷启动后清单可能还没回来：补取一次（仍是本地读守护），期间不留加载占位。
        request("GET", "/api/v1/harness/models") { body, error -> runOnUiThread {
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
            harnessConfig = parsed
            paintHarnessModels(provider, box, configuredModels(provider) ?: JSONArray())
        } }
    }

    /** 模型行：库里启用状态就是开关状态，参数不在这里编辑（要改走 upsert）。 */
    private fun paintHarnessModels(provider: String, box: LinearLayout, models: JSONArray) {
        val harnessProvider = harnessProviderId(provider)
        if (models.length() == 0) {
            box.addView(TextView(this).apply {
                text = "当前配置里没有模型"
                setTextColor(getColor(R.color.muted_dim)); textSize = 12f; setPadding(0, dp(10), 0, dp(10))
            })
            return
        }
        box.addView(TextView(this).apply {
            text = "已配置模型 · ${models.length()} 个"
            setTextColor(getColor(R.color.muted)); textSize = 11f
        })
        for (j in 0 until models.length()) {
            val item = models.getJSONObject(j)
            val labelText = item.optString("name", item.optString("id"))
            val line = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = android.view.Gravity.CENTER_VERTICAL; setPadding(0, dp(4), 0, dp(4)) }
            val label = TextView(this).apply { text = labelText; setTextColor(getColor(R.color.fg_soft)); textSize = 12f; layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f) }
            val toggle = Switch(this).apply { isChecked = item.optBoolean("enabled", true); text = ""; scaleX = .8f; scaleY = .8f; contentDescription = "启用模型 $labelText" }
            toggle.setOnCheckedChangeListener { _, checked -> toggleHarnessModel(harnessProvider, item.optString("id"), toggle, checked) }
            line.addView(label); line.addView(toggle); box.addView(line)
        }
    }

    /** 四家结果渲染：字段口径与守护旧回包完全一致，只是数据源换成手机直连，这段不用动。 */
    /**
     * 骨架卡：进额度页即把四家占位卡都摆出来，名字走配置（已就绪），余额区是呼吸态；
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
        // 签到胶囊：读到真卡时由 paintQuotaRow 决定显隐；骨架一律 hidden
        row.findViewById<View>(R.id.quota_checkin).visibility = View.GONE
        // 余额/套餐块先全隐：骨架块显示对应唯一的呼吸态
        row.findViewById<View>(R.id.quota_balance_block).visibility = View.GONE
        row.findViewById<View>(R.id.quota_token_block).visibility = View.GONE
        row.findViewById<View>(R.id.quota_skeleton).visibility = View.VISIBLE
        row.findViewById<TextView>(R.id.quota_model).text = when (id) {
            "tokenhub" -> "套餐额度"
            "bai" -> "余额"
            "meta" -> "控制台余额"
            else -> "供应商余额"
        }
        // 点击进模型弹窗：和真卡同行为
        row.isClickable = true
        row.isFocusable = true
        row.setOnClickListener { showHarnessModelsDialog(id, name) }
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
            val numbers = row.findViewById<TextView>(R.id.quota_numbers)
            val expire = row.findViewById<TextView>(R.id.quota_expire)
            val tokenExpire = row.findViewById<TextView>(R.id.quota_week_expire)
            // 骨架先收：拿到真值无论成功失败都收，呼吸停
            skeleton.visibility = View.GONE
            if (id == "meta") {
                balance.visibility = View.VISIBLE; token.visibility = View.GONE
                model.text = "控制台余额"
                if (ok && p.has("quota") && !p.isNull("quota")) {
                    val q = p.optLong("quota"); numbers.text = "¥${String.format("%.2f", p.optDouble("cny", 0.0))}"
                    expire.text = "${fmt(q)} 点 · 调用 ${fmt(p.optLong("requestCount"))} 次"
                } else { numbers.text = "--"; expire.text = p.optString("message", "余额读取失败") }
                // 签到胶囊（与隧道页同规格）：守护每天 0 点自动签到，这里只留手动补签
                // 三档：今日已签到（绿·不可点）/ 签到（琥珀·可点补签）/ 签到已关闭（灰·站点侧关了，不可点）
                // 守护没给 checkin 字段 = 状态没读到，一律隐藏；未知不冒充关闭
                val ck = row.findViewById<TextView>(R.id.quota_checkin); val ci = p.optJSONObject("checkin")
                if (ci != null && ci.optBoolean("enabled")) {
                    ck.visibility = View.VISIBLE
                    if (ci.optBoolean("checkedInToday")) {
                        ck.text = "今日已签到"; ck.setTextColor(getColor(R.color.green)); ck.setBackgroundResource(R.drawable.pill_soft_green); ck.isClickable = false; ck.setOnClickListener(null)
                    } else {
                        ck.text = "签到"; ck.setTextColor(getColor(R.color.amber)); ck.setBackgroundResource(R.drawable.pill_soft_gold); ck.isClickable = true; ck.also { pressScale(it) }; ck.setOnClickListener { v -> val btn = v as TextView; btn.buttonLoading(true); request("POST", "/api/v1/providers/meta/checkin", "{}") { body, err -> runOnUiThread { btn.buttonLoading(false); if (err != null && body == null) { Toast.makeText(this, "元衡签到失败：$err", Toast.LENGTH_SHORT).show() } else { try { val o = JSONObject(body ?: ""); Toast.makeText(this, "元衡签到：${o.optString("message", "完成")}", Toast.LENGTH_SHORT).show() } catch (e: Exception) { }; loadQuotaInto(root) } } } }
                    }
                } else if (ci != null) {
                    ck.visibility = View.VISIBLE; ck.text = "签到已关闭"; ck.setTextColor(getColor(R.color.muted)); ck.setBackgroundResource(R.drawable.pill_soft_muted); ck.isClickable = false; ck.setOnClickListener(null)
                } else ck.visibility = View.GONE
            } else if (id == "bai") {
                balance.visibility = View.VISIBLE; token.visibility = View.GONE
                model.text = "余额"
                val baiBar = row.findViewById<ProgressBar>(R.id.quota_bai_balance_bar)
                val baiRatio = row.findViewById<TextView>(R.id.quota_bai_balance_ratio)
                if (ok && p.has("credits") && !p.isNull("credits")) {
                    val c = p.optLong("credits").coerceAtLeast(0); val total = 15_000_000L
                    numbers.text = "余额 ¥${String.format("%.2f", baiRmb(c))}"
                    row.findViewById<TextView>(R.id.quota_bai_total).text = "总额 ¥${String.format("%.2f", baiRmb(total))}"
                        baiBar.visibility = View.VISIBLE; baiBar.progress = (c * 100 / total).toInt().coerceIn(0, 100)
                    baiRatio.visibility = View.VISIBLE; baiRatio.text = "总消耗 ¥${String.format("%.2f", baiRmb((total - c).coerceAtLeast(0)))}"
                    expire.visibility = View.GONE
                } else { numbers.text = "余额 --"; row.findViewById<TextView>(R.id.quota_bai_total).text = "总额 --"; expire.visibility = View.GONE; baiBar.visibility = View.GONE; baiRatio.visibility = View.GONE }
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

    /** b.ai 的 Credits → 人民币：1 USD = 1,500,000 Credits，按本次实付 ¥75.10 / $10 = 7.51 折算。 */
    private fun baiRmb(credits: Long): Double = credits / 1_500_000.0 * 7.51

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
        openPage("tunnel", root, "services")
        loadTunnel(root)
    }

    // ---- 行情页：自选存守护侧 SQLite（/api/v1/lowxi/stocks 增删查），实时行情/量能分析抓 /v1/market ----
    private val lowxiNames = HashMap<String, String>()  // symbol → 名称（quote 回包缓存，列表回显用）

    // ---- 行情页：pager 第 5 页（随 dock 真实滑动切换） ----
    private var bottomPage: View? = null

    /** 工具页：5 个入口卡的密集布局。重新设计：
     *  - 单卡高度由 142 降到 96；padding 由 14/12 降到 12/14；卡间距沿用 5dp；
     *  - 行高用水平布局（左 icon container + 右 name/state）取代之前的 4 行纵向叠加；
     *  - 图标从 ASCII 替换为矢量 / ic_tools_stock|wallet|schedule|folder|repair（iconfont.svg style 自描 1.8 描边圆头，
     *    与已有 ic_dock_*.xml 同款；不用 ttf 字体即可在 ImageView srcCompat 渲染）。 */
    private fun buildToolsPage(): View {
        val root = LayoutInflater.from(this).inflate(R.layout.page_tools, null)
        root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).onRefresh = { loadHarnessConfig() }
        bottomPage = root
        val grid = root.findViewById<GridLayout>(R.id.tool_grid)
        val entries = listOf(
            ToolEntry("恒力石化", R.drawable.ic_tools_stock, "行情 · 链价差 · 综合结论", { openHengliPage() }),
            ToolEntry("额度", R.drawable.ic_tools_wallet, "供应商余额 · 隧道流量", { openQuotaPage() }),
            ToolEntry("接口文档", R.drawable.ic_tools_docs, "功能模块 · 接口 · 热度", { openApiDocsPage() }),
            ToolEntry("定时任务", R.drawable.ic_tools_schedule, "排班 · 开关 · 执行记录", { openSchedulePage() }),
            ToolEntry("手指跟踪", R.drawable.ic_tools_finger, "相机推流 · 指尖标记", { openFingerTrack() }),
            ToolEntry("文件", R.drawable.ic_tools_folder, "浏览 · 编辑 · 隐藏文件", { showFiles() })
        )
        entries.forEachIndexed { i, entry ->
            val card = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                background = getDrawable(R.drawable.bg_card)
                setPadding(dp(12), dp(12), dp(14), dp(12))
                minimumHeight = dp(96)
                isClickable = true; isFocusable = true; contentDescription = entry.name
                setOnClickListener { entry.action() }
                pressScale(this)
            }
            // 左侧图标方块：36dp 容器 + 22dp 矢量图标（描边 #000 由 tint 染成主题色，运行时 imageTintList 处理）
            val iconBg = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL; gravity = Gravity.CENTER
                background = getDrawable(R.drawable.bg_inner)
            }
            val icon = ImageView(this).apply {
                setImageResource(entry.iconRes)
                imageTintList = android.content.res.ColorStateList.valueOf(getColor(R.color.accent))
            }
            iconBg.addView(icon, LinearLayout.LayoutParams(dp(22), dp(22)))
            card.addView(iconBg, LinearLayout.LayoutParams(dp(36), dp(36)))
            // 右侧两行：name + 一行描述（颜色 muted_d，下划线保留单调）；name 用 bold 14sp 增权重
            val right = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; gravity = Gravity.CENTER_VERTICAL; setPadding(dp(10), dp(2), dp(0), dp(2)) }
            right.addView(TextView(this@MainActivity).apply { text = entry.name; textSize = 15f; setTextColor(getColor(R.color.white)); setTypeface(typeface, android.graphics.Typeface.BOLD) })
            right.addView(TextView(this@MainActivity).apply { text = entry.subtitle; textSize = 10.5f; setTextColor(getColor(R.color.muted_dim)); setPadding(0, dp(4), 0, dp(0)) })
            card.addView(right, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
            val lp = GridLayout.LayoutParams(GridLayout.spec(i / 2), GridLayout.spec(i % 2, 1f)).apply { width = 0; setMargins(dp(5), dp(5), dp(5), dp(5)) }
            grid.addView(card, lp)
        }
        return root
    }

    /** 工具入口描述（脱敏）。字段：name / 图标 drawable / 副文案 / 点击动作。 */
    private data class ToolEntry(val name: String, val iconRes: Int, val subtitle: String, val action: () -> Unit)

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
        openPage("api-docs", root, "tools")
        loadApiDocs(root, null)
    }

    /** 第二级：单模块接口清单。同一份布局，标题与内容按模块名换。 */
    private fun openApiDocsModule(name: String) {
        val root = LayoutInflater.from(this).inflate(R.layout.page_api_docs, null)
        root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).onRefresh = { loadApiDocs(root, name) }
        openPage("api-docs-$name", root, "tools")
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
        card.addView(heatDot(maxHeat.toFloat()))
        val right = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(10), 0, 0, 0) }
        right.addView(TextView(this@MainActivity).apply { text = m.optString("name"); textSize = 15f; setTextColor(getColor(R.color.white)); setTypeface(typeface, android.graphics.Typeface.BOLD) })
        right.addView(TextView(this@MainActivity).apply { text = "${routes.length()} 条接口 · ${heatLabel(maxHeat.toFloat())}"; textSize = 10.5f; setTextColor(heatColor(maxHeat.toFloat())); setPadding(0, dp(3), 0, 0) })
        card.addView(right, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        return card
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
        head.addView(TextView(this@MainActivity).apply { text = r.optString("method"); textSize = 10.5f; setTextColor(getColor(R.color.accent)); setTypeface(typeface, android.graphics.Typeface.BOLD); setPadding(dp(8), 0, dp(8), 0) })
        head.addView(TextView(this@MainActivity).apply { text = r.optString("path"); textSize = 12.5f; setTextColor(getColor(R.color.white)); typeface = android.graphics.Typeface.MONOSPACE })
        card.addView(head)
        val purpose = r.optString("purpose")
        if (purpose.isNotBlank()) card.addView(TextView(this@MainActivity).apply { text = purpose; textSize = 10.5f; setTextColor(getColor(R.color.muted_dim)); maxLines = 3; ellipsize = android.text.TextUtils.TruncateAt.END; setPadding(0, dp(6), 0, 0) })
        val plane = if (r.optString("plane") == "tools") "工具面" else "管理面"
        val last = if (r.isNull("lastUsed")) "从没调过" else r.optString("lastUsed")
        val stat = line(card, "$plane · 累计 ${r.optInt("total")} · 近7天 ${r.optInt("recent7")} · 最近 $last · ${heatLabel(heat)}", R.color.muted_dim, 10.5f, padTop = 6)
        stat.setTextColor(heatColor(heat))
        return card
    }

    private fun heatDot(heat: Float): View {
        val dot = View(this)
        dot.background = android.graphics.drawable.GradientDrawable().apply {
            shape = android.graphics.drawable.GradientDrawable.OVAL
            setColor(heatColor(heat))
        }
        dot.layoutParams = LinearLayout.LayoutParams(dp(10), dp(10))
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
        Toast.makeText(this, "正在下载 ${item.name}…", Toast.LENGTH_SHORT).show()
        executor.execute {
            try {
                val base = resolvedBase ?: run {
                    runOnUiThread { Toast.makeText(this, "未连接守护程序", Toast.LENGTH_SHORT).show() }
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
                            Toast.makeText(this, "请先允许本应用安装未知来源，返回后再次点击 APK 下载", Toast.LENGTH_LONG).show()
                            return@runOnUiThread
                        }
                        startActivity(intent)
                        Toast.makeText(this, if (isInstalled) "已打开安装器覆盖安装" else "已打开安装器", Toast.LENGTH_SHORT).show()
                    } catch (e: Exception) {
                        AlertDialog.Builder(this).setTitle("无法安装").setMessage(e.message ?: e.javaClass.simpleName).show()
                    }
                }
            } catch (e: Exception) {
                runOnUiThread { AlertDialog.Builder(this).setTitle("下载失败").setMessage(e.message ?: "未知错误").show() }
            }
        }
    }

    private fun openRepairDialog() {
        val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(8), dp(4), dp(8), 0) }
        val status = TextView(this).apply { text = "正在读取可用模型…"; setTextColor(getColor(R.color.muted)); textSize = 12f }
        val spinner = Spinner(this)
        box.addView(status); box.addView(spinner, LinearLayout.LayoutParams(-1, dp(48)))
        val dialog = AlertDialog.Builder(this).setTitle("修复连接").setMessage("优先新建 Harness 会话进行自我诊断；Harness 无法打开时自动使用 Goose。")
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
                        Toast.makeText(this, msg, Toast.LENGTH_LONG).show()
                    } } }
                } catch (_: Exception) { status.text = "模型列表解析失败，将使用默认模型"; button.isEnabled = true }
            } }
        }
        dialog.show()
    }

    /** 恒力石化页：一次拉 /v1/market?kind=hengli，后端把三档+链价差全部算法数据加权合成，
     *  页面只展示机构五档评级（买入/增持/持有/减持/卖出）；评级是算法状态描述，非买卖指令。 */
    private var hengliLoading = false

    private fun openHengliPage() {
        val root = LayoutInflater.from(this).inflate(R.layout.page_hengli, null)
        root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).onRefresh = { loadHengli(root) }
        openPage("hengli", root, "tools")
        loadHengli(root)
    }

    private fun loadHengli(root: View) {
        if (hengliLoading) { root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).finishRefresh(); return }
        hengliLoading = true
        val body = root.findViewById<LinearLayout>(R.id.hengli_body)
        val status = root.findViewById<TextView>(R.id.hengli_status)
        status.text = "正在综合全部算法数据生成评级：三档 + 威克夫分时 + 链价差，稍候…"
        showLoading(body, "正在读取恒力石化综合分析…", 200)
        request("GET", "/v1/market?kind=hengli", null, 180000) { resp, err -> runOnUiThread {
            hengliLoading = false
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

    private fun openQuotaPage() {
        openPage("tokenhub_quota", buildQuotaPage(), "tools")
    }

    private fun openSchedulePage() {
        val view = buildSchedulePage()
        openPage("schedule", view, "tools")
        schedulePage?.let { loadSchedule(it) }
    }

    // ===== 静默播放（音乐人任务自循环）：守护 App「静默播放」子页 =====
    // 输入接受：网易云 163cn.tv 短链 / music.163.com 直链 / 纯数字 ID；先调 /resolve 拿 kind+songs，
    // 再调 /start 启动引擎。状态轮询照旧走 /api/v1/loop/status（每 8 秒一次）。
    private var loopPage: View? = null
    private var loopPoll: Runnable? = null
    private var loopResolved: JSONObject? = null       // /resolve 回包：含 kind/name/songs[]；启动时直接取 playlist
    private var loopResolveBusy = false                  // 解析进行中防重入（最远 8 秒）

    private fun openLoopPage() {
        val view = buildLoopPage()
        openPage("loop", view, "tools", onLeave = { loopPage = null; stopLoopPolling() })
        loopPage = view
        loadLoopStatus(view, first = true)
        startLoopPolling()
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
        openPage("pomodoro", view, "tools", onLeave = { unbindPomodoroService(); pomodoroPage = null })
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
        root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).onRefresh = { /* 番茄钟无远端数据 */ }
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

    private fun startLoopPolling() {
        stopLoopPolling()
        val r = object : Runnable {
            override fun run() {
                val p = loopPage ?: return
                loadLoopStatus(p, first = false)
                p.postDelayed(this, 8000)
            }
        }
        loopPoll = r
        loopPage?.postDelayed(r, 8000)
    }

    private fun stopLoopPolling() {
        val p = loopPage
        if (p != null && loopPoll != null) p.removeCallbacks(loopPoll!!)
        loopPoll = null
    }

    private fun buildLoopPage(): View {
        val root = LayoutInflater.from(this).inflate(R.layout.page_loop, null)
        root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).onRefresh = { loadLoopStatus(root, first = false) }
        val err = root.findViewById<TextView>(R.id.loop_error)
        val resolve = root.findViewById<Button>(R.id.loop_resolve).also { pressScale(it) }
        val start = root.findViewById<Button>(R.id.loop_start).also { pressScale(it) }
        val login = root.findViewById<Button>(R.id.loop_login).also { pressScale(it) }
        val stop = root.findViewById<Button>(R.id.loop_stop).also { pressScale(it) }
        // 解析：把输入扔给 /resolve，回包后写入 loopResolved + 预览（任务标签 + 歌曲清单）
        resolve.setOnClickListener {
            if (loopResolveBusy) return@setOnClickListener
            val input = root.findViewById<EditText>(R.id.loop_input).text.toString().trim()
            if (input.isBlank()) { err.text = "粘贴一个网易云链接或输入数字 ID"; err.visibility = View.VISIBLE; return@setOnClickListener }
            err.visibility = View.GONE
            resolve.buttonLoading(true)
            loopResolveBusy = true
            request("POST", "/api/v1/loop/resolve", JSONObject().put("input", input).toString()) { body, e -> runOnUiThread {
                resolve.buttonLoading(false); loopResolveBusy = false
                val o = try { JSONObject(body ?: "") } catch (_: Exception) { null }
                if (o == null) { err.text = "解析失败：${e ?: "回包不是 JSON"}"; err.visibility = View.VISIBLE; paintLoopCardInvalidated(root); return@runOnUiThread }
                if (!o.optBoolean("ok")) {
                    err.text = o.optString("message", "解析失败")
                    err.visibility = View.VISIBLE
                    loopResolved = null
                    paintLoopCardInvalidated(root)
                    return@runOnUiThread
                }
                loopResolved = o
                err.visibility = View.GONE
                paintLoopResolvePreview(root, o)
                // 同步填一遍目标 / 间隔：歌手热歌一般有几十首，沿用用户输入；歌单超过 50 首时提示「会跑得久」
                val size = o.optJSONArray("songs")?.length() ?: 1
                val tg = root.findViewById<EditText>(R.id.loop_target).text.toString().trim().toIntOrNull() ?: 650
                root.findViewById<EditText>(R.id.loop_gap).text.toString().trim().toIntOrNull()  // 不动用户输入，只校验
            } }
        }
        start.setOnClickListener {
            val target = root.findViewById<EditText>(R.id.loop_target).text.toString().trim().toIntOrNull() ?: 650
            val gap = root.findViewById<EditText>(R.id.loop_gap).text.toString().trim().toIntOrNull() ?: 20
            if (target < 1 || target > 10000) { err.text = "目标遍数需要 1-10000"; err.visibility = View.VISIBLE; return@setOnClickListener }
            val resolved = loopResolved
            if (resolved == null) {
                err.text = "先点「解析」拿到清单再启动"; err.visibility = View.VISIBLE; return@setOnClickListener
            }
            val songs = resolved.optJSONArray("songs")
            if (songs == null || songs.length() == 0) { err.text = "清单是空的，无法启动"; err.visibility = View.VISIBLE; return@setOnClickListener }
            err.visibility = View.GONE
            start.buttonLoading(true)
            val playlist = JSONArray()
            for (i in 0 until songs.length()) {
                val s = songs.optJSONObject(i) ?: continue
                playlist.put(JSONObject().put("id", s.optString("id")).put("name", s.optString("name")))
            }
            val payload = JSONObject()
                .put("playlist", playlist)
                .put("name", resolved.optString("name"))
                .put("kind", resolved.optString("kind"))
                .put("target", target).put("gap", gap)
            request("POST", "/api/v1/loop/start", payload.toString()) { body, e -> runOnUiThread {
                start.buttonLoading(false)
                val o = try { JSONObject(body ?: "") } catch (_: Exception) { null }
                if (o == null) { err.text = "启动失败：${e ?: "无回包"}"; err.visibility = View.VISIBLE }
                else if (!o.optBoolean("ok")) { err.text = o.optString("message", e ?: "启动失败"); err.visibility = View.VISIBLE }
                loadLoopStatus(root, first = false)
            } }
        }
        login.setOnClickListener {
            login.buttonLoading(true)
            request("POST", "/api/v1/loop/login") { body, e -> runOnUiThread {
                login.buttonLoading(false)
                val o = try { JSONObject(body ?: "") } catch (_: Exception) { null }
                val msg = if (o == null) "打开登录窗口失败：${e ?: "无回包"}" else o.optString("message", "已处理")
                Toast.makeText(this, msg, Toast.LENGTH_LONG).show()
                loadLoopStatus(root, first = false)
            } }
        }
        stop.setOnClickListener {
            stop.buttonLoading(true)
            request("POST", "/api/v1/loop/stop") { body, e -> runOnUiThread {
                stop.buttonLoading(false)
                if (e != null && body == null) Toast.makeText(this, "停止失败：$e", Toast.LENGTH_SHORT).show()
                loadLoopStatus(root, first = false)
            } }
        }
        return root
    }

    /** 解析失败 / 用户重跑了一次：清掉旧预览，pill 回到「未解析」。启动循环里采集。 */
    private fun paintLoopCardInvalidated(root: View) {
        root.findViewById<TextView>(R.id.loop_resolve_kind).apply {
            text = "未解析"; setTextColor(getColor(R.color.muted)); setBackgroundResource(R.drawable.pill_soft_muted)
        }
        root.findViewById<TextView>(R.id.loop_resolve_name).text = "粘贴 163cn.tv 短链、music.163.com 直链或纯数字 ID"
        root.findViewById<TextView>(R.id.loop_resolve_songs).apply { text = ""; visibility = View.GONE }
    }

    /** 解析成功后填预览：任务标题（歌单/歌手/专辑名）、歌曲清单（最多 6 行 + 「还有 N 首」）。
     * 让用户启动前就看出来是单曲还是歌单——避免出现「以为挂了单曲结果是循环歌单」。 */
    private fun paintLoopResolvePreview(root: View, o: JSONObject) {
        val kindLabel = when (o.optString("kind")) {
            "playlist" -> "歌单"
            "artist" -> "歌手"
            "album" -> "专辑"
            "song" -> "单曲"
            else -> o.optString("kind").ifBlank { "未识别" }
        }
        val kindChip = root.findViewById<TextView>(R.id.loop_resolve_kind)
        kindChip.text = "$kindLabel · ${o.optJSONArray("songs")?.length() ?: 0} 首"
        kindChip.setTextColor(getColor(R.color.accent_ink))
        kindChip.setBackgroundResource(R.drawable.pill_soft_gold)
        root.findViewById<TextView>(R.id.loop_resolve_name).text = o.optString("name").ifBlank { "(未取到名字)" }
        val songs = o.optJSONArray("songs") ?: JSONArray()
        val preview = root.findViewById<TextView>(R.id.loop_resolve_songs)
        if (songs.length() == 0) {
            preview.text = ""; preview.visibility = View.GONE; return
        }
        val sb = StringBuilder()
        val head = songs.length().coerceAtMost(6)
        for (i in 0 until head) {
            val s = songs.optJSONObject(i) ?: continue
            if (sb.isNotEmpty()) sb.append('\n')
            sb.append("• ").append(s.optString("name").ifBlank { "(未命名)" })
        }
        if (songs.length() > head) sb.append('\n').append("…还有 ").append(songs.length() - head).append(" 首")
        preview.text = sb.toString()
        preview.visibility = View.VISIBLE
    }

    /** 拉一次进度：首帧挂骨架，回包才落真值；轮询失败留着旧数字，绝不闪回"未启动"。 */
    private fun loadLoopStatus(root: View, first: Boolean) {
        if (first) {
            val pulse = android.view.animation.AnimationUtils.loadAnimation(this, R.anim.skeleton_pulse)
            root.findViewById<TextView>(R.id.loop_count).startAnimation(pulse)
            root.findViewById<TextView>(R.id.loop_state_chip).startAnimation(android.view.animation.AnimationUtils.loadAnimation(this, R.anim.skeleton_pulse))
        }
        request("GET", "/api/v1/loop/status") { body, e -> runOnUiThread {
            root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).finishRefresh()
            val o = try { JSONObject(body ?: "") } catch (_: Exception) { null }
            if (o == null) {
                val le = root.findViewById<TextView>(R.id.loop_error)
                le.text = "状态读取失败：${e ?: "回包不是 JSON"}"; le.visibility = View.VISIBLE
                val chip = root.findViewById<TextView>(R.id.loop_state_chip)
                if (first) { chip.clearAnimation(); chip.text = "读取失败"; chip.setTextColor(getColor(R.color.muted)) }
                return@runOnUiThread
            }
            root.findViewById<TextView>(R.id.loop_error).visibility = View.GONE
            paintLoopCard(root, o)
        } }
    }

    private fun paintLoopCard(root: View, o: JSONObject) {
        val chip = root.findViewById<TextView>(R.id.loop_state_chip)
        val st = o.optString("state", "idle")
        val label: String; val color: Int
        when (st) {
            "running" -> { label = "播放中"; color = R.color.green }
            "starting" -> { label = "启动中…"; color = R.color.muted }
            "login-required" -> { label = "需登录"; color = R.color.amber }
            "done" -> { label = "已完成"; color = R.color.green }
            "stopped" -> { label = "已停止"; color = R.color.muted }
            "error", "stalled" -> { label = "异常"; color = R.color.red }
            else -> { label = "未启动"; color = R.color.muted }
        }
        chip.clearAnimation(); chip.text = label; chip.setTextColor(getColor(color))
        val target = o.optInt("target", 650).coerceAtLeast(1)
        val count = o.optInt("count", 0)
        val big = root.findViewById<TextView>(R.id.loop_count)
        big.clearAnimation(); big.text = "$count/$target"
        val bar = root.findViewById<ProgressBar>(R.id.loop_bar); bar.max = target; bar.progress = count
        val dur = o.optInt("progressDur", 0)
        val alive = o.optBoolean("engineAlive")
        val kind = o.optString("kind").ifBlank { if ((o.optInt("playlistSize") ?: 1) > 1) "playlist" else "song" }
        val playlistSize = o.optInt("playlistSize", 1)
        val playlistIndex = o.optInt("playlistIndex", 0)
        val playlistName = o.optString("name")
        val detail = root.findViewById<TextView>(R.id.loop_detail)
        detail.text = when {
            st == "running" && dur > 0 -> "本遍 " + fmtSeconds(o.optDouble("progressSec", 0.0)) + " / " + fmtSeconds(dur.toDouble())
            alive -> "引擎在 Mac 上静音播放中"
            else -> ""
        }
        // 「歌单 / 歌手 / 专辑」徽章；单曲时隐藏
        val badge = root.findViewById<TextView>(R.id.loop_playlist_badge)
        if (kind != "song" && playlistSize > 1) {
            badge.visibility = View.VISIBLE
            badge.text = when (kind) {
                "playlist" -> "歌单"
                "artist" -> "歌手热歌"
                "album" -> "专辑"
                else -> "清单"
            }
        } else {
            badge.visibility = View.GONE
        }
        // 标题：歌单/歌手/专辑 = 歌单名；单曲 = 歌名
        val songText = root.findViewById<TextView>(R.id.loop_song)
        val songName = o.optString("songName")
        songText.text = when {
            kind == "song" -> songName.ifBlank { o.optString("songId") }
            playlistName.isNotBlank() && playlistSize > 1 ->
                "$playlistName · 第 ${playlistIndex + 1} / $playlistSize 首 · ${songName.ifBlank { o.optString("songId") }}"
            else -> songName.ifBlank { o.optString("songId") }
        }
        root.findViewById<TextView>(R.id.loop_message).text = o.optString("message")
    }

    private fun buildBottomPage(): View {
        val root = LayoutInflater.from(this).inflate(R.layout.page_bottom, null)
        root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).onRefresh = { loadLowxiInto(root) }
        val symbolIn = root.findViewById<EditText>(R.id.bottom_symbol)
        val error = root.findViewById<TextView>(R.id.bottom_error)
        val result = root.findViewById<ViewGroup>(R.id.bottom_result)
        symbolIn.setOnEditorActionListener { _, action, _ ->
            if (action == android.view.inputmethod.EditorInfo.IME_ACTION_DONE) {
                root.findViewById<View>(R.id.bottom_add).performClick(); true
            } else false
        }
        root.findViewById<Button>(R.id.bottom_add).also { pressScale(it) }.setOnClickListener { v ->
            val btn = v as Button
            val sym = symbolIn.text.toString().trim()
            if (!Regex("^\\d{6}$").matches(sym)) { error.text = "代码必须是 6 位数字"; return@setOnClickListener }
            btn.buttonLoading(true); error.text = ""
            request("POST", "/api/v1/lowxi/stocks", JSONObject().put("symbol", sym).toString()) { body, err -> runOnUiThread {
                btn.buttonLoading(false)
                if (err != null && body == null) { error.text = "加入失败：$err"; return@runOnUiThread }
                try {
                    val o = JSONObject(body ?: "")
                    if (!o.optBoolean("ok")) { error.text = o.optString("message", "加入失败"); return@runOnUiThread }
                    symbolIn.setText("")
                    paintLowxiList(result, error, o.optJSONArray("stocks") ?: JSONArray())
                } catch (e: Exception) { error.text = "返回解析失败：${e.message}" }
            } }
        }
        root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).onRefresh = { loadLowxiInto(root) }
        return root
    }

    private fun loadLowxiInto(root: View) {
        val result = root.findViewById<ViewGroup>(R.id.bottom_result)
        val error = root.findViewById<TextView>(R.id.bottom_error)
        // 进场即查列表（先给加载卡不白屏）；每次进场重查，接口快照即时反映，无手动刷新
        error.text = ""
        showLoading(result, "正在读取自选…", 120)
        val wasRefreshing = root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).isRefreshing
        request("GET", "/api/v1/lowxi/stocks") { body, err -> runOnUiThread {
            if (wasRefreshing) root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh).finishRefresh()
            if (err != null && body == null) { result.removeAllViews(); error.text = "自选加载失败：$err"; return@runOnUiThread }
            try { paintLowxiList(result, error, JSONObject(body ?: "").optJSONArray("stocks") ?: JSONArray()) }
            catch (e: Exception) { result.removeAllViews(); error.text = "返回解析失败：${e.message}" }
        } }
    }

    private fun paintLowxiList(result: ViewGroup, error: TextView, stocks: JSONArray) {
        result.removeAllViews()
        if (stocks.length() == 0) {
            (result as? GridLayout)?.columnCount = 1   // 空态一句话，别挤在一格里
            line(result, "还没有自选 · 上方输入 6 位代码加入", R.color.muted, 12.5f, padTop = 8)
            return
        }
        applyCardFlow(result, 300, 3)   // 平板自选横向铺开；手机列数为 1
        for (i in 0 until stocks.length()) {
            val s = stocks.optJSONObject(i) ?: continue
            val sym = s.optString("symbol")
            val row = LayoutInflater.from(this).inflate(R.layout.view_lowxi_row, result, false)
            row.findViewById<TextView>(R.id.lowxi_symbol).text = sym
            row.findViewById<TextView>(R.id.lowxi_name).text = lowxiNames[sym] ?: "点击载入实时行情"
            row.findViewById<View>(R.id.lowxi_head).also { pressScale(it) }.setOnClickListener { toggleLowxiRow(sym, row) }
            // 三档 segment：点击单独拉该档并刷新本段；首次任意一段会触发 toggleLowxiRow 之外的行情抓取（如有需要）
            row.findViewById<TextView>(R.id.lowxi_h_short).also { pressScale(it) }.setOnClickListener { analyzeLowxi(sym, row, "short") }
            row.findViewById<TextView>(R.id.lowxi_h_mid).also { pressScale(it) }.setOnClickListener { analyzeLowxi(sym, row, "mid") }
            row.findViewById<TextView>(R.id.lowxi_h_long).also { pressScale(it) }.setOnClickListener { analyzeLowxi(sym, row, "long") }
            row.findViewById<View>(R.id.lowxi_remove).also { pressScale(it) }.setOnClickListener { v ->
                val del = v as TextView
                del.buttonLoading(true)
                request("DELETE", "/api/v1/lowxi/stocks/$sym") { body, err -> runOnUiThread {
                    del.buttonLoading(false)
                    if (err != null && body == null) { error.text = "删除失败：$err"; return@runOnUiThread }
                    try {
                        val o = JSONObject(body ?: "")
                        if (!o.optBoolean("ok")) { error.text = o.optString("message", "删除失败"); return@runOnUiThread }
                        error.text = ""
                        paintLowxiList(result, error, o.optJSONArray("stocks") ?: JSONArray())  // 回包快照就地刷新
                    } catch (e: Exception) { error.text = "返回解析失败：${e.message}" }
                } }
            }
            addFlowCard(result, row, stretch = false)   // 卡片可展开，各自保留高度、不跟着同行拉长
        }
    }

    /** 点行展开/收起详情；首次展开自动抓实时行情，信息到位后「分析」可用。 */
    private fun toggleLowxiRow(sym: String, row: View) {
        val detail = row.findViewById<View>(R.id.lowxi_detail)
        val quote = row.findViewById<View>(R.id.lowxi_quote)
        val analysis = row.findViewById<LinearLayout>(R.id.lowxi_analysis)
        if (detail.visibility == View.VISIBLE) {
            detail.visibility = View.GONE
            return
        }
        detail.visibility = View.VISIBLE
        row.findViewById<TextView>(R.id.lowxi_price).text = "行情载入中…"
        row.findViewById<TextView>(R.id.lowxi_pct).text = ""
        row.findViewById<TextView>(R.id.lowxi_open).text = ""
        row.findViewById<TextView>(R.id.lowxi_preclose).text = ""
        row.findViewById<TextView>(R.id.lowxi_high).text = ""
        row.findViewById<TextView>(R.id.lowxi_low).text = ""
        analysis.removeAllViews()
        request("GET", "/v1/market?kind=quote&symbol=$sym&intraday=true") { body, err -> runOnUiThread {
            if (err != null && body == null) { row.findViewById<TextView>(R.id.lowxi_price).text = "行情获取失败"; return@runOnUiThread }
            try {
                val top = JSONObject(body ?: "")
                val d = top.optJSONObject("data")?.takeIf { it.has("realtime") } ?: top
                val rt = d.optJSONObject("realtime") ?: JSONObject()
                val name = rt.optString("name").ifBlank { sym }
                lowxiNames[sym] = name
                val pct = rt.optDouble("pct")
                val pctTxt = (if (pct > 0) "+" else "") + String.format("%.2f%%", pct)
                row.findViewById<TextView>(R.id.lowxi_name).text = name
                row.findViewById<TextView>(R.id.lowxi_price).text = "¥${String.format("%.2f", rt.optDouble("price"))}"
                 row.findViewById<TextView>(R.id.lowxi_pct).apply {
                     text = pctTxt
                     setTextColor(getColor(if (pct >= 0) R.color.red else R.color.green))
                 }
                 row.findViewById<TextView>(R.id.lowxi_open).text = "开 ${String.format("%.2f", rt.optDouble("open"))}"
                 row.findViewById<TextView>(R.id.lowxi_preclose).text = "昨 ${String.format("%.2f", rt.optDouble("preClose"))}"
                 row.findViewById<TextView>(R.id.lowxi_high).text = "高 ${String.format("%.2f", rt.optDouble("high"))}"
                 row.findViewById<TextView>(R.id.lowxi_low).text = "低 ${String.format("%.2f", rt.optDouble("low"))}"
            } catch (e: Exception) { row.findViewById<TextView>(R.id.lowxi_price).text = "行情解析失败" }
        } }
    }

    /** 三档 segment 点击：拉该档数据并刷新对应段卡片。短路防抖避免同一档连点。 */
    private val analyzing = HashSet<String>()

    /** 三档分析：点行头部先展开详情；点 segment 拉对应 horizon。首次点 segment 自动抓实时行情。 */
    private fun analyzeLowxi(sym: String, row: View, horizon: String) {
        val detail = row.findViewById<View>(R.id.lowxi_detail)
        detail.visibility = View.VISIBLE
        val box = row.findViewById<LinearLayout>(R.id.lowxi_analysis)
        // 分析结果自带实时价格；分析按钮不再单独发 quote 请求。
        row.findViewById<View>(R.id.lowxi_quote).visibility = View.GONE
        if (!analyzing.add("$sym-$horizon")) return  // 同一档进行中
        ensureLowxiBox(row, horizon).also { body ->
            body.removeAllViews()
            line(body, "正在计算 $horizon 档…", R.color.muted, 11.5f, mono = true, padTop = 0)
        }
        paintHorizonSegment(row, horizon, true)
        request("GET", "/v1/market?kind=lowxi-analysis&symbol=$sym&horizon=$horizon") { body, err -> runOnUiThread {
            analyzing.remove("$sym-$horizon")
            paintHorizonSegment(row, horizon, false)
            val bodyView = ensureLowxiBox(row, horizon)
            bodyView.removeAllViews()
            if (err != null && body == null) { line(bodyView, "分析失败：$err", R.color.red, 11.5f); return@runOnUiThread }
            try {
                val top = JSONObject(body ?: "")
                val d = top.optJSONObject("data") ?: top
                val de = d.optJSONObject("error")
                if (de != null) { line(bodyView, de.optString("message", "分析失败"), R.color.red, 11.5f); return@runOnUiThread }
                paintLowxiPriceHeader(bodyView, d)
                when (horizon) {
                    "short" -> paintLowxiShort(bodyView, d)
                    "mid" -> paintLowxiMid(bodyView, d)
                    "long" -> paintLowxiLong(bodyView, d)
                }
            } catch (e: Exception) { line(bodyView, "分析解析失败：${e.message}", R.color.red, 11.5f) }
        } }
    }

    /** 给 row 内的分析容器添加/定位一个 horizon 对应的 section（id 命名 lowxi_box_<horizon>）。 */
    private fun ensureLowxiBox(row: View, horizon: String): LinearLayout {
        val parent = row.findViewById<LinearLayout>(R.id.lowxi_analysis)
        val tagId = "lowxi_box_$horizon"
        val existing = parent.findViewWithTag<View>(tagId)
        if (existing is LinearLayout) return existing
        val box = LinearLayout(this)
        box.tag = tagId
        box.orientation = LinearLayout.VERTICAL
        box.setBackgroundResource(R.drawable.bg_section)
        box.setPadding(dp(12), dp(10), dp(12), dp(10))
        parent.addView(box)
        return box
    }

    /** segment 按钮的视觉态：active=蓝底白字，idle=muted 底 muted 字。busy=琥珀。 */
    private fun paintHorizonSegment(row: View, horizon: String, busy: Boolean) {
        val map = mapOf("short" to R.id.lowxi_h_short, "mid" to R.id.lowxi_h_mid, "long" to R.id.lowxi_h_long)
        for ((h, id) in map) {
            val v = row.findViewById<TextView>(id) ?: continue
            val isCurrent = h == horizon
            v.setBackgroundResource(when {
                isCurrent && busy -> R.drawable.pill_soft_gold
                isCurrent -> R.drawable.seg_btn_active
                else -> R.drawable.pill_soft_muted
            })
            v.setTextColor(getColor(when {
                isCurrent && busy -> R.color.accent_ink
                isCurrent -> R.color.white
                else -> R.color.muted
            }))
        }
    }

    private fun updateLowxiQuote(row: View, sym: String, body: String) {
        runCatching {
            val top = JSONObject(body)
            val d = top.optJSONObject("data")?.takeIf { it.has("realtime") } ?: top
            val rt = d.optJSONObject("realtime") ?: JSONObject()
            val name = rt.optString("name").ifBlank { sym }
            lowxiNames[sym] = name
            val pct = rt.optDouble("pct")
            val pctTxt = (if (pct > 0) "+" else "") + String.format("%.2f%%", pct)
            row.findViewById<TextView>(R.id.lowxi_name).text = name
            row.findViewById<TextView>(R.id.lowxi_price).text = "¥${String.format("%.2f", rt.optDouble("price"))}"
            row.findViewById<TextView>(R.id.lowxi_pct).apply {
                text = pctTxt
                setTextColor(getColor(if (pct >= 0) R.color.red else R.color.green))
            }
            row.findViewById<TextView>(R.id.lowxi_open).text = "开 ${String.format("%.2f", rt.optDouble("open"))}"
            row.findViewById<TextView>(R.id.lowxi_preclose).text = "昨 ${String.format("%.2f", rt.optDouble("preClose"))}"
            row.findViewById<TextView>(R.id.lowxi_high).text = "高 ${String.format("%.2f", rt.optDouble("high"))}"
            row.findViewById<TextView>(R.id.lowxi_low).text = "低 ${String.format("%.2f", rt.optDouble("low"))}"
        }.onFailure { row.findViewById<TextView>(R.id.lowxi_price).text = "行情解析失败" }
    }

    /** 分析卡顶部现价：来自同一次分析请求，避免额外 quote 请求。 */
    private fun paintLowxiPriceHeader(box: LinearLayout, d: JSONObject) {
        val rt = d.optJSONObject("realtime") ?: JSONObject()
        val price = rt.optDouble("price", Double.NaN)
        val pct = rt.optDouble("pct", Double.NaN)
        val priceText = if (price.isNaN()) "现价 --" else "现价 ¥${String.format("%.2f", price)}"
        val pctText = if (pct.isNaN()) "涨跌幅 --" else "涨跌幅 ${if (pct >= 0) "+" else ""}${String.format("%.2f", pct)}%"
        val color = if (!pct.isNaN() && pct < 0) R.color.green else R.color.red
        line(box, "$priceText · $pctText", color, 12f, bold = true, mono = true, padTop = 0)
    }

    /** 三段 verdict 颜色（短/中/长共用）：good=绿, watch=白, warn=琥珀, neutral=灰。 */
    private fun toneColor(tone: String?): Int = when (tone) {
        "good" -> R.color.green
        "warn" -> R.color.amber
        "watch" -> R.color.white
        else -> R.color.muted
    }

    private fun toneLabel(tone: String?): String = when (tone) {
        "good" -> "提示"
        "warn" -> "警戒"
        "watch" -> "观察"
        else -> "中性"
    }

    /** 短线：分时均价/量能/日线趋势 + 威克夫盘口（沿用旧版内容）。 */
    private fun paintLowxiShort(box: LinearLayout, d: JSONObject) {
        val v = d.optJSONObject("verdict") ?: JSONObject()
        line(box, "短线 · " + v.optString("text", "无结论"), toneColor(v.optString("tone")), 13.5f, bold = true, padTop = 0)
        val intra = d.optJSONObject("intraday")
        if (intra != null) {
            val sl = intra.optJSONObject("sessionLow")
            line(box, "分时 · 均价偏离 ${String.format("%+.2f", intra.optDouble("priceVsVwapPct"))}%",
                R.color.fg_soft, 11.5f, mono = true, padTop = 6)
            line(box, "日内低点 ${String.format("%.2f", sl?.optDouble("price") ?: Double.NaN)}@${sl?.optString("time") ?: "--"} · 距低点 ${String.format("%+.2f", intra.optDouble("liftFromLowPct"))}%",
                R.color.fg_soft, 11.5f, mono = true)
        }
        val vol = d.optJSONObject("volume")
        if (vol != null) {
            val ratio = vol.optDouble("volumeRatio", Double.NaN)
            line(box, "量比 ${if (ratio.isNaN()) "--" else String.format("%.2f", ratio)}（近3分钟均量/全天分钟均量）",
                R.color.fg_soft, 11.5f, mono = true)
        }
        val zone = d.optJSONObject("zone")
        if (zone != null && zone.optDouble("high", 0.0) > 0) {
            val inside = zone.optBoolean("inside")
            val from = String.format("%.2f", zone.optDouble("low"))
            val to = String.format("%.2f", zone.optDouble("high"))
            line(box, "分时低吸带 ¥$from – ¥$to${if (inside) " · 现价带内" else " · 现价带外"}",
                if (inside) R.color.white else R.color.muted, 11.5f, mono = true, padTop = 6)
        }
        val daily = d.optJSONObject("daily")
        if (daily != null && daily.optBoolean("available")) {
            val vs = daily.optJSONObject("volShrink")
            val mc = daily.optJSONObject("macd")
            val vsState = when (vs?.optString("state")) {
                "extreme" -> "极致缩量"; "decaying" -> "缩量衰减"; else -> "量能正常"
            }
            val mcText = mc?.optString("text") ?: "--"
            line(box, "日线 · ${daily.optString("trendText")} · 量能$vsState ${vs?.optDouble("ratio") ?: "--"}× · MACD $mcText",
                R.color.fg_soft, 11.5f, mono = true, padTop = 6)
            if (zone != null && zone.has("dailyBandLow")) {
                val dl = String.format("%.2f", zone.optDouble("dailyBandLow"))
                val dh = String.format("%.2f", zone.optDouble("dailyBandHigh"))
                line(box, "日线低吸参考区 ¥$dl – ¥$dh（20日低点附近）",
                    if (daily.optBoolean("qualified")) R.color.green else R.color.muted, 11.5f, mono = true)
            }
        } else if (daily != null) {
            line(box, "日线 · ${daily.optString("note", "数据不足")}", R.color.muted, 10.5f, padTop = 6)
        }
        val wk = d.optJSONObject("wyckoff")
        if (wk != null && wk.optString("phase", "neutral") != "neutral") {
            val details = wk.optJSONArray("detail")
            if (details != null) for (i in 0 until details.length())
                line(box, "盘口 · ${details.optString(i)}", R.color.muted, 10.5f, mono = true, padTop = 6)
        }
        line(box, v.optString("note", "状态非指令"), R.color.muted_dim, 9.5f, padTop = 4)
    }

    /** 中线：周 K 趋势 + 威克夫阶段 + 形态 + 大盘相对强度。 */
    private fun paintLowxiMid(box: LinearLayout, d: JSONObject) {
        val v = d.optJSONObject("verdict") ?: JSONObject()
        val tone = v.optString("tone")
        line(box, "中线 · " + v.optString("text", "无结论"), toneColor(tone), 13.5f, bold = true, padTop = 0)
        val w = d.optJSONObject("weekly")
        if (w != null && w.optBoolean("available")) {
            val macd = w.optJSONObject("macd")
            line(box, "周 K · ${w.optString("trendText")} · MA5 ${w.optDouble("ma5")} MA10 ${w.optDouble("ma10")} · 现价 ${w.optDouble("last")}",
                R.color.fg_soft, 11.5f, mono = true, padTop = 6)
            if (macd != null) line(box, "周 MACD · DIF ${macd.optDouble("dif")} DEA ${macd.optDouble("dea")} · 绿柱连缩 ${macd.optInt("shortenWeeks")} 周",
                R.color.fg_soft, 11.5f, mono = true)
        }
        val wk = d.optJSONObject("wyckoff")
        if (wk != null) {
            val sub = wk.optJSONArray("sub")
            val subText = if (sub != null && sub.length() > 0) (0 until sub.length()).joinToString("；") { sub.optString(it) } else wk.optString("note", "")
            line(box, "威克夫阶段 · ${wk.optString("phase")} · 区间 ${wk.optDouble("rangeLow")}–${wk.optDouble("rangeHigh")} · 位置 ${wk.optDouble("rangePos")}%",
                R.color.fg_soft, 11.5f, mono = true, padTop = 6)
            if (subText.isNotBlank()) line(box, "量价 · $subText", R.color.muted, 11f, mono = true)
        }
        val pat = d.optJSONObject("patterns")
        if (pat != null && pat.optBoolean("available")) {
            val arr = pat.optJSONArray("patterns")
            val has = arr != null && arr.length() > 0
            if (has) {
                val txt = (0 until arr.length()).joinToString("；") { o ->
                    val p = arr.optJSONObject(o) ?: return@joinToString ""
                    buildString {
                        append(p.optString("pattern"))
                        p.optString("breakout", "").takeIf { it.isNotEmpty() }?.let { append(" · 突破 $it") }
                        p.optString("breakdown", "").takeIf { it.isNotEmpty() }?.let { append(" · 跌破 $it") }
                        p.optString("note", "").takeIf { it.isNotEmpty() && !it.startsWith("形态") }?.let { append(" · $it") }
                    }
                }
                line(box, "形态 · $txt", R.color.fg_soft, 11.5f, mono = true, padTop = 6)
            } else {
                line(box, "形态 · 未识别到典型形态", R.color.muted, 11f, mono = true, padTop = 6)
            }
        }
        val mkt = d.optJSONObject("market")
        if (mkt != null && mkt.optBoolean("available")) {
            val bm = mkt.optJSONObject("benchmark")
            val st = mkt.optJSONObject("stock")
            val rs = mkt.optJSONObject("relativeStrength")
            if (bm != null && st != null) {
                line(box, "大盘 vs 个股 · 大盘 ${bm.optJSONObject("returns")?.optDouble("r60")}% · 个股 ${st.optJSONObject("returns")?.optDouble("r60")}%",
                    R.color.fg_soft, 11.5f, mono = true, padTop = 6)
            }
            if (rs != null) {
                val r20 = rs.optString("r20VsIdx", "--")
                val r60 = rs.optString("r60VsIdx", "--")
                val r120 = rs.optString("r120VsIdx", "--")
                line(box, "相对强度 · 20d $r20% · 60d $r60% · 120d $r120%（vs 上证）",
                    R.color.fg_soft, 11.5f, mono = true)
            }
            val note = mkt.optString("note", "")
            if (note.isNotBlank()) line(box, note, R.color.muted, 11f, mono = true)
            val sec = mkt.optJSONObject("sector")
            if (sec != null && sec.optBoolean("available") == false) line(box, sec.optString("note"), R.color.muted_dim, 9.5f, mono = true, padTop = 2)
        }
        line(box, v.optString("note", "状态非指令"), R.color.muted_dim, 9.5f, padTop = 4)
    }

    /** 长线：长均线 + 长期威克夫阶段 + 估值分位 + 月 K 趋势。 */
    private fun paintLowxiLong(box: LinearLayout, d: JSONObject) {
        val v = d.optJSONObject("verdict") ?: JSONObject()
        val tone = v.optString("tone")
        line(box, "长线 · " + v.optString("text", "无结论"), toneColor(tone), 13.5f, bold = true, padTop = 0)
        val lt = d.optJSONObject("longTerm")
        if (lt != null && lt.optBoolean("available")) {
            line(box, "长均线 · ${lt.optString("trendText")} · MA60 ${lt.optDouble("ma60")} MA120 ${lt.optDouble("ma120")} MA250 ${lt.optDouble("ma250")} · 现价 ${lt.optDouble("last")}",
                R.color.fg_soft, 11.5f, mono = true, padTop = 6)
        }
        val m = d.optJSONObject("monthly")
        if (m != null && m.optBoolean("available")) {
            val macd = m.optJSONObject("macd")
            line(box, "月 K · ${m.optString("trendText")} · MA5 ${m.optDouble("ma5")} MA10 ${m.optDouble("ma10")} · 现价 ${m.optDouble("last")}",
                R.color.fg_soft, 11.5f, mono = true, padTop = 6)
            if (macd != null) line(box, "月 MACD · DIF ${macd.optDouble("dif")} DEA ${macd.optDouble("dea")} · 绿柱连缩 ${macd.optInt("shortenWeeks")} 月",
                R.color.fg_soft, 11.5f, mono = true)
        }
        val wk = d.optJSONObject("wyckoff")
        if (wk != null) {
            line(box, "长期威克夫 · ${wk.optString("phase")} · 区间 ${wk.optDouble("rangeLowPrev")}–${wk.optDouble("rangeHighPrev")} → ${wk.optDouble("rangeLowCur")}–${wk.optDouble("rangeHighCur")}",
                R.color.fg_soft, 11.5f, mono = true, padTop = 6)
            line(box, wk.optString("note", ""), R.color.muted, 11f, mono = true)
        }
        val val0 = d.optJSONObject("valuation")
        if (val0 != null && val0.optBoolean("available")) {
            val pe5 = val0.opt("peTtmPercentile5y")
            val pb10 = val0.opt("pbPercentile10y")
            val peStr = if (pe5 == null || pe5 == JSONObject.NULL) "--" else "%.1f".format(pe5.toString().toDoubleOrNull() ?: Double.NaN) + "%"
            val pbStr = if (pb10 == null || pb10 == JSONObject.NULL) "--" else "%.1f".format(pb10.toString().toDoubleOrNull() ?: Double.NaN) + "%"
            val pe = val0.opt("peTtm"); val pb = val0.opt("pb")
            line(box, "估值 · PE_TTM ${pe} · PE_5年分位 $peStr · PB ${pb} · PB_10年分位 $pbStr",
                R.color.fg_soft, 11.5f, mono = true, padTop = 6)
            val note = val0.optString("note", "")
            if (note.isNotBlank()) line(box, note, R.color.muted, 11f, mono = true)
        } else if (val0 != null) {
            line(box, "估值 · ${val0.optString("note", "渠道不可用")}", R.color.muted, 11f, mono = true, padTop = 6)
        }
        val mkt = d.optJSONObject("market")
        if (mkt != null && mkt.optBoolean("available")) {
            val rs = mkt.optJSONObject("relativeStrength")
            if (rs != null) {
                val r60 = rs.optString("r60VsIdx", "--")
                val r120 = rs.optString("r120VsIdx", "--")
                line(box, "相对强度（vs 上证） · 60d $r60% · 120d $r120%",
                    R.color.fg_soft, 11.5f, mono = true, padTop = 6)
            }
            val note = mkt.optString("note", "")
            if (note.isNotBlank()) line(box, note, R.color.muted, 11f, mono = true)
        }
        val vnotes = v.optJSONArray("valNote")
        if (vnotes != null && vnotes.length() > 0) line(box, "估值 · " + (0 until vnotes.length()).joinToString("；") { vnotes.optString(it) },
            R.color.muted, 11f, mono = true, padTop = 4)
        line(box, v.optString("note", "状态非指令"), R.color.muted_dim, 9.5f, padTop = 4)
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
        val giftDetailV=root.findViewById<TextView>(R.id.quota_gift_detail)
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
            val gift=d.optDouble("giftTrafficGb",Double.NaN)
            giftDetailV.text=if(!gift.isNaN()) "今日签到加了 ${gbValue(gift)} 流量" else "今日签到加了 -- 流量"
            statToday.text=tr?.let{gb(it.optLong("today"))} ?: "--"
            statWeek.text=tr?.let{gb(it.optLong("sevenDays"))} ?: "--"
            statMonth.text=tr?.let{gb(it.optLong("thirtyDays"))} ?: "--"
            if(!limit.isNaN()&&limit>0){val p=(used/limit*100).toInt().coerceIn(0,100);pctV.text="$p%";bar.progress=p}else{pctV.text="--%";bar.progress=0}
            if(!gift.isNaN()&&gift>0){detail.text="已获赠 $gift GB 流量";detail.visibility=View.VISIBLE}else detail.visibility=View.GONE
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

    /** 一任务一卡：开关、改时刻、立即运行、删除。清单只喂未删除的任务，这里不再分支判断已删除。 */
    private fun scheduleRow(t: JSONObject, list: ViewGroup): View {
        val row = LayoutInflater.from(this).inflate(R.layout.view_schedule_row, list, false)
        val id = t.optString("id")
        val name = t.optString("name", id)
        val enabled = t.optBoolean("enabled")
        val sw = row.findViewById<Switch>(R.id.sch_switch)
        row.findViewById<TextView>(R.id.sch_name).text = name
        row.findViewById<TextView>(R.id.sch_tag).text = id + if (t.optBoolean("runOnStart")) " · 启动补跑" else ""
        row.findViewById<TextView>(R.id.sch_purpose).text = t.optString("purpose")
        sw.isChecked = enabled
        sw.alpha = if (enabled) 1f else 0.45f
        sw.isEnabled = !scheduleBusy.containsKey("$id:enabled")
        // 点击分工：开关本身=启用/停用，「改时刻」那颗字样按钮=改时刻，卡片其余地方（含时刻那一格）=跳执行情况
        sw.isClickable = true
        sw.setOnClickListener { postScheduleEnabled(row, id, name, sw.isChecked) }
        val timeBox = row.findViewById<View>(R.id.sch_time_box)
        row.findViewById<TextView>(R.id.sch_time).text = t.optString("time", "--:--")
        row.findViewById<TextView>(R.id.sch_time).alpha = if (enabled) 1f else 0.45f
        row.findViewById<TextView>(R.id.sch_next).text = scheduleNextText(t)
        val editable = t.optBoolean("timeEditable")
        val editChip = row.findViewById<TextView>(R.id.sch_time_edit)
        editChip.visibility = if (editable) View.VISIBLE else View.GONE
        // 时刻框只是排版，不许它吞掉整卡的点击：改时刻收进「改时刻」按钮
        timeBox.isClickable = false
        if (editable) editChip.also { pressScale(it) }.setOnClickListener { promptScheduleTime(t) }
        else editChip.setOnClickListener(null)
        row.isClickable = true
        row.also { pressScale(it) }.setOnClickListener { showScheduleDetail(id, name) }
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
        val btn = row.findViewById<Button>(R.id.sch_run)
        val del = row.findViewById<Button>(R.id.sch_remove)
        btn.buttonLoading(scheduleBusy.containsKey("$id:run"))
        btn.setOnClickListener { postScheduleRun(btn, id, name) }
        del.buttonLoading(scheduleBusy.containsKey("$id:remove"))
        del.setOnClickListener { promptScheduleRemove(id, name) }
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
            if (e != null) { sw.isEnabled = true; Toast.makeText(this, "「$name」开关没改成：$e", Toast.LENGTH_LONG).show() }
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
                if (v.isEmpty()) Toast.makeText(this@MainActivity, "先填上时刻，例如 03:30", Toast.LENGTH_SHORT).show()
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
            if (why.isNotBlank()) Toast.makeText(this, "时刻没改成：$why", Toast.LENGTH_LONG).show()
            schedulePage?.let { loadSchedule(it) }
        } }
    }

    /**
     * 立即运行：守护当场跑一次并同步等结果，HTTP 200 只代表"跑完了"，成败看 task.lastOk；
     * 与定时那一路共用同一把任务锁，绝不双跑。客户端读超时给到 320 秒——情绪面抓取实测
     * 十几到几十秒，守护侧硬上限 300 秒，短了会把还在跑的任务误报成失败。
     */
    private fun postScheduleRun(btn: Button, id: String, name: String) {
        if (scheduleBusy.putIfAbsent("$id:run", true) != null) return
        btn.buttonLoading(true)
        request("POST", "/api/v1/schedule/tasks/$id/run", "{}", 320000) { body, e -> runOnUiThread {
            scheduleBusy.remove("$id:run")
            btn.buttonLoading(false)
            if (e != null) {
                Toast.makeText(this, "「$name」没跑起来：$e", Toast.LENGTH_LONG).show()
            } else {
                val resp = try { JSONObject(body ?: "") } catch (_: Exception) { null }
                val task = resp?.optJSONObject("task")
                val secs = if (resp != null && !resp.isNull("seconds")) resp.optDouble("seconds") else 0.0
                if (task == null) Toast.makeText(this, "「$name」跑完了，但回包没有任务状态", Toast.LENGTH_LONG).show()
                else if (task.optBoolean("lastOk")) Toast.makeText(this, "「$name」跑完了（${fmtSeconds(secs)}）", Toast.LENGTH_SHORT).show()
                else Toast.makeText(this, "「$name」跑失败了：${task.optString("lastResult", "无原因")}", Toast.LENGTH_LONG).show()
            }
            schedulePage?.let { loadSchedule(it) }
        } }
    }

    private fun fmtSeconds(sec: Double): String =
        if (sec.isNaN() || sec <= 0.0) "--" else if (sec >= 60.0) "%.1f 分钟".format(sec / 60.0) else "%.1f 秒".format(sec)

    /**
     * 删除确认：任务清单是守护代码登记的，删不掉定义本体——删的是"这台守护还认这条排班"。
     * 后果要在按钮前讲明白：停排班、清个性化与运行记录，恢复后回到代码里的默认时刻。
     */
    private fun promptScheduleRemove(id: String, name: String) {
        val root = LayoutInflater.from(this).inflate(R.layout.dialog_confirm, null)
        val d = showDialog(root)
        root.findViewById<TextView>(R.id.dg_title).text =
            "删除定时任务「$name」？\n删除后到点不再运行，改过的时刻和历史运行记录一并清空，这条也从列表里消失；这里没有撤销入口，要重新排班只能让守护侧恢复。"
        root.findViewById<TextView>(R.id.dg_cancel).apply { text = "取消"; setOnClickListener { d.dismiss() } }
        root.findViewById<TextView>(R.id.dg_ok).apply {
            text = "删除"
            setOnClickListener { d.dismiss(); postScheduleRemove(id, name) }
        }
        d.show()
    }

    /** 删除是瞬时的排班写操作，不带 320 秒读超时；守护回 409 时把中文原因直接上屏。 */
    private fun postScheduleRemove(id: String, name: String) {
        if (scheduleBusy.putIfAbsent("$id:remove", true) != null) return
        request("POST", "/api/v1/schedule/tasks/$id/remove", "{}") { body, e -> runOnUiThread {
            scheduleBusy.remove("$id:remove")
            val why = e ?: try { JSONObject(body ?: "").optString("message") } catch (_: Exception) { "" }
            Toast.makeText(this, if (why.isBlank()) "「$name」已从排班删除" else "删除失败：$why", Toast.LENGTH_LONG).show()
            schedulePage?.let { loadSchedule(it) }   // 删成功的标志就是这一行不再回来
        } }
    }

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
    private fun control(path:String, root: View? = null, id: String? = null, opView: TextView? = null){request("POST",path){body,e->runOnUiThread{opView?.buttonLoading(false);val operation=path.substringAfterLast('/');val ok=e==null&&(try{JSONObject(body?:"").optBoolean("ok",true)}catch(_:Exception){false});Toast.makeText(this,if(ok)(if(operation=="stop")"服务已停止" else "服务已启动") else "操作失败：${e ?: "后端未确认状态"}",Toast.LENGTH_SHORT).show(); if(e==null && root!=null) applyStateSnapshot(root,id,body)}}}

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
    // readTimeoutMs：默认 15 秒；额度页实时刷新要等四家供应商接口（实测 5~25 秒），单独放到 30 秒。
    private fun request(method:String,path:String,body:String?=null,readTimeoutMs:Int=15000,done:(String?,String?)->Unit){executor.execute{
        // 开屏探测还没出结果就等它（最多 3 秒），保证第一批请求也用上已选定的地址
        try { baseReady.await(3, TimeUnit.SECONDS) } catch (_: InterruptedException) {}
        var base = resolvedBase
        // 冷启动探测失败（局域网、公网同时不可达）时在请求路径上补探一次，之后仍失败才报未连接
        if (base == null) { synchronized(baseRetryLock) { if (resolvedBase == null) { resolvedBase = probeBase(); baseReady.countDown() }; base = resolvedBase } }
        if (base == null) { done(null, "未连接守护程序"); return@execute }
        try{val c=URL("$base$path").openConnection() as HttpURLConnection;c.requestMethod=method;c.connectTimeout=2500;c.readTimeout=readTimeoutMs;c.setRequestProperty("Accept","application/json");c.setRequestProperty("X-Android-ID",deviceId());if(body!=null){c.doOutput=true;c.setRequestProperty("Content-Type","application/json");c.outputStream.use{it.write(body.toByteArray(Charsets.UTF_8))}};val code=c.responseCode;val st=if(code in 200..299)c.inputStream else c.errorStream;val resp=st?.bufferedReader()?.use{it.readText()};if(code in 200..299){done(resp,null);return@execute};val msg=try{if(resp!=null)JSONObject(resp).optString("message").ifBlank{"HTTP $code"}else"HTTP $code"}catch(_:Exception){"HTTP $code"};if(resp!=null){done(resp,msg);return@execute};done(null,msg)}catch(e:Exception){if(base==tunnelBase) executor.execute{reprobeLan()};done(null,e.message?:"网络错误")}}}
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
    private lateinit var fileModeToggleBtn: TextView
    private lateinit var fileSortToggleBtn: TextView
    private var fileRows = ArrayList<Row>()
    private var fileAdapter: BaseAdapter? = null   // 当前列表/网格适配器：勾选变化靠它重绘行，不整套重建
    private lateinit var fileLoading: View
    private var pendingDirPath: String? = null  // 文件页视图未创建时到来的目录加载，就绪后补执行
    private var filesLoadedOnce = false         // 是否成功发起过目录加载（首次打开兜底用）
    private lateinit var fileSummary: TextView      // 左上角：当前多少项、藏了多少项（读取失败也写这里）
    private lateinit var filePathStrip: View        // 底部地址条整体（浮在列表上，列表和编辑栏要为它让位）
    private lateinit var filePathScroll: HorizontalScrollView
    private lateinit var filePathParts: LinearLayout  // 地址条：逐级可点的目录节点
    private lateinit var fileUp: TextView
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
            fileModeToggleBtn.text = if (fileGrid) "☷" else "⊞"
            fileModeToggleBtn.contentDescription = if (fileGrid) "切换到列表布局" else "切换到网格布局"
            fileModeToggleBtn.setTextColor(getColor(R.color.accent))
        }
        fileModeToggleBtn.setOnClickListener { fileGrid = !fileGrid; paintFileRows(); paintModeToggle() }
        val paintSortToggle: () -> Unit = {
            fileSortToggleBtn.text = "↕"
            fileSortToggleBtn.contentDescription = if (fileSortByName) "当前按名称排序，点击切换为时间排序" else "当前按时间排序，点击切换为名称排序"
            fileSortToggleBtn.setTextColor(getColor(if (fileSortByName) R.color.green else R.color.accent))
        }
        fileSortToggleBtn.setOnClickListener { fileSortByName = !fileSortByName; filePrefs.edit().putBoolean("sort_by_name", fileSortByName).apply(); sortFileRows(); paintFileRows(); paintSortToggle() }
        paintModeToggle(); paintSortToggle()
        fileGridView.setOnItemClickListener { _, _, pos, _ -> val r = fileRows[pos]; if (fileSelectMode) toggleSelect(r) else if (r.dir) loadDir(r.path) else openFile(r.path, r.name) }
        fileGridView.setOnItemLongClickListener { _, _, pos, _ -> enterSelectMode(fileRows[pos]); true }
        fileUp = root.findViewById(R.id.file_up)
        pressScale(fileUp)
        fileUp.setOnClickListener { fileParent?.let { loadDir(it) } }
        root.findViewById<TextView>(R.id.file_hidden).also { button ->
            pressScale(button)
            button.text = if (showHidden) "◉" else "○"
            button.contentDescription = if (showHidden) "隐藏隐藏文件" else "显示隐藏文件"
            button.setTextColor(getColor(if (showHidden) R.color.green else R.color.muted))
            button.setOnClickListener {
                showHidden = !showHidden
                filePrefs.edit().putBoolean("show_hidden", showHidden).apply()
                button.text = if (showHidden) "◉" else "○"
                button.contentDescription = if (showHidden) "隐藏隐藏文件" else "显示隐藏文件"
                button.setTextColor(getColor(if (showHidden) R.color.green else R.color.muted))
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
        root.findViewById<View>(R.id.edit_rename).also{pressScale(it)}.setOnClickListener {
            if (selectedPaths.size == 1) fileRows.firstOrNull { it.path == selectedPaths.first() }?.let { clearSelection(); promptRename(it) } else Toast.makeText(this, "重命名只能选中一项", Toast.LENGTH_SHORT).show()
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
                        if (failed.isNotEmpty()) Toast.makeText(this@MainActivity, "删除失败：${failed.joinToString("、")}", Toast.LENGTH_LONG).show()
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
        // 底下那页也要落在工具页上（从壳跳转进来时 pager 可能还停在服务页），否则退一层露出的是服务页
        if (pager.currentItem != 1) pager.setCurrentItem(1, false)
        openPage("files", view, "tools")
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
                    v.findViewById<TextView>(R.id.row_chevron).visibility = if (r.dir) View.VISIBLE else View.INVISIBLE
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
            chip.setTextColor(getColor(if (on) R.color.accent else R.color.muted))
            chip.setBackgroundResource(R.drawable.chip_bg)
            chip.setPadding(dp(12), 0, dp(12), 0)
            val lp = LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, dp(28))
            lp.marginStart = if (i == 0) 0 else dp(8); chip.layoutParams = lp
            val target = r.optString("path")
            chip.setOnClickListener { loadDir(target) }
            rootsBar.addView(chip)
        }
    }

    /** 读文件页：默认渲染阅读；右上「编辑」进入编辑态（按钮变「保存」），保存后原地回到阅读态。 */
    private fun openFile(path: String, name: String) {
        val root = LayoutInflater.from(this).inflate(R.layout.page_reader, null)
        val area = root.findViewById<TextView>(R.id.reader_text)
        val web = root.findViewById<WebView>(R.id.reader_web)
        val pdf = root.findViewById<com.lbzz.servicemanager.PdfPageView>(R.id.reader_pdf)
        val pullRefresh = root.findViewById<PullRefreshLayout>(R.id.page_pull_refresh)
        pullRefresh.onRefresh = {
            if (web.visibility == View.VISIBLE) web.reload() else request("GET", "/api/v1/files/content?path=" + enc(path)) { text, error -> runOnUiThread {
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
                            Toast.makeText(this, if (why == "too-large-to-save") "文件太大，不能在这里保存" else (if (msg.isNotEmpty()) msg else "保存失败：$error"), Toast.LENGTH_LONG).show()
                            return@runOnUiThread
                        }
                        raw = content   // 保存成功：不重建页面，直接切回阅读态并恢复滚动位置
                        Toast.makeText(this, "已保存", Toast.LENGTH_SHORT).show()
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
            ".png", ".jpg", ".jpeg", ".gif", ".webp", ".heic" -> R.drawable.ic_file_image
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
        // 回前台先补一次 LAN 重探：人在家回到 Wi-Fi 时，下一次刷新就走局域网（隧道失败历史不再锁定路由）
        if (resolvedBase == tunnelBase) executor.execute { reprobeLan() }
        when (pageName) {
            "services" -> if (::message.isInitialized) refresh()
            "files" -> if (::fileSummary.isInitialized) loadDir(filePath)
            "schedule" -> schedulePage?.let { loadSchedule(it) }   // 回前台重读排班，「还有几小时」才不会被旧值糊住
            "loop" -> loopPage?.let { loadLoopStatus(it, first = false); startLoopPolling() }
            else -> {}
        }
    }

    /** 退后台/关闭：所有前端节律全部摘钩（静默播放 8 秒轮询）；静默播放本身是后端长任务，不归 APP 生命周期管。 */
    override fun onPause() {
        stopLoopPolling()
        super.onPause()
    }

    override fun onDestroy(){stopLogStream();executor.shutdownNow();super.onDestroy()}
}
