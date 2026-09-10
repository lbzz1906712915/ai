package com.lbzz.servicemanager

import android.animation.ValueAnimator
import android.content.Intent
import android.app.Dialog
import android.os.Bundle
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
import android.view.ViewGroup
import android.view.WindowManager
import android.view.ViewTreeObserver
import android.view.animation.DecelerateInterpolator
import android.view.animation.LinearInterpolator
import android.view.animation.OvershootInterpolator
import android.widget.*
import androidx.activity.ComponentActivity
import androidx.activity.OnBackPressedCallback
import androidx.viewpager2.widget.ViewPager2
import androidx.recyclerview.widget.RecyclerView
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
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
    // 连接方式按冷启动优先级选择：先局域网，局域网不可达才用隧道；选定后复用，避免每次请求重复探测。
    @Volatile private var resolvedBase: String? = null
    private val baseReady = CountDownLatch(1)
    private val baseRetryLock = Any()

    /** 开屏按优先级选定连接方式：局域网成功时绝不被更快的隧道抢走；局域网失败才试公网。 */
    private fun probeBase(): String? {
        for (base in controlUrls) {
            try {
                val c = URL("$base/status").openConnection() as HttpURLConnection
                c.connectTimeout = 1200; c.readTimeout = 1800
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
    private val fixed = listOf(Triple("practice", "Practice", 19531), Triple("harness", "Harness", 3080), Triple("tunnel", "隧道", 10585))
    private lateinit var message: TextView
    private lateinit var list: LinearLayout
    private lateinit var servicesLoading: View
    private lateinit var pager: ViewPager2
    private lateinit var overlay: FrameLayout
    private lateinit var tabsBar: View
    private lateinit var tabServices: View
    private lateinit var tabFiles: View
    private lateinit var tabQuota: View
    private lateinit var tabBottom: View
    private var page: View? = null
    private var underPage: View? = null  // 覆盖页之下被遮住的上一层（reader←logs），退场时滑回
    private var pageName = ""

    /** 设备卡状态（守护 /status devices[] 的本地镜像）；busy/self 一律以守护判定为准，这里的清单只做首帧占位。 */
    private data class DeviceCardState(
        val key: String, val name: String, val token: String,
        val busy: Boolean, val self: Boolean, val metrics: String = "",
    )
    private var deviceStates = listOf(
        DeviceCardState("mac", "我的 Mac", "", busy = false, self = false, metrics = "正在读取监控指标…"),
        DeviceCardState("tablet", "Xiaomi Pad 7", "6b8f0f5ac0c7c504", busy = false, self = false),
        DeviceCardState("phone", "Redmi K80 Ultra", "7a5162abc530f941", busy = false, self = false),
    )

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
        tabServices = shell.findViewById(R.id.tab_services); tabFiles = shell.findViewById(R.id.tab_files); tabQuota = shell.findViewById(R.id.tab_quota); tabBottom = shell.findViewById(R.id.tab_bottom)
        pager = shell.findViewById(R.id.pager); overlay = shell.findViewById(R.id.overlay)
        listOf(tabServices, tabFiles, tabQuota, tabBottom).forEach { pressScale(it) }  // dock 四键同享按压缩放
        tabServices.setOnClickListener { showServices() }
        tabFiles.setOnClickListener { showFiles() }
        tabQuota.setOnClickListener { showTunnel() }
        tabBottom.setOnClickListener { showBottom() }
        // 服务/文件两页改用真实滑动组件（ViewPager2）：跟手拖动、边界自然停，替代 fling 触发的模拟滑动动画
        pager.adapter = object : RecyclerView.Adapter<RecyclerView.ViewHolder>() {
            override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): RecyclerView.ViewHolder {
                val v = if (viewType == 0) buildServicesPage() else buildFilesPage()
                // ViewPager2 要求每页严格 match_parent：null 父布局 inflate 出来的视图没有布局参数，会被当作 wrap_content 而崩溃
                v.layoutParams = ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
                return object : RecyclerView.ViewHolder(v) {}
            }
            override fun getItemViewType(position: Int) = position
            override fun getItemCount() = 2
            override fun onBindViewHolder(holder: RecyclerView.ViewHolder, position: Int) {}
        }
        pager.registerOnPageChangeCallback(object : ViewPager2.OnPageChangeCallback() {
            override fun onPageSelected(position: Int) {
                if (page != null) return  // 日志/阅读器覆盖页在上层时，页面命名由它们自己负责
                pageName = if (position == 0) "services" else "files"
                paintTabs(pageName)
                // ViewPager2 页面懒创建：首切到文件页时其视图可能还没绑定，loadDir 会把请求挂起，视图就绪后自动补载
                if (position == 0) { if (::message.isInitialized) refresh() } else loadDir(filePath)
            }
        })
        setContentView(shell)
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                when {
                    pageName == "reader" -> handleReaderBack()
                    pageName == "logs" -> { showServices(); refresh() }
                    pageName == "bottom" -> showServices()
                    pageName == "tunnel" -> showServices()
                    pageName == "files" && fileSelectMode -> clearSelection()   // 先退选择态，再退目录
                    pageName == "files" && fileParent != null -> loadDir(fileParent!!)
                    pageName == "files" -> finish()
                    else -> { isEnabled = false; onBackPressedDispatcher.onBackPressed() }
                }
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

    // 覆盖页只从右滑入（日志、配额、阅读器）；入场慢、出场快一档
    private fun mount(view: View) { view.isClickable = true  // 覆盖页吃掉空白处触摸，防止穿透到下层服务卡片误跳转
        val prev = page
        pager.isUserInputEnabled = false  // 覆盖页在上层时，别让横滑穿透到下面的 pager
        overlay.addView(view, FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT))
        val shift = if (overlay.width > 0) overlay.width.toFloat() else resources.displayMetrics.widthPixels.toFloat()
        view.translationX = shift
        if (prev == null) {
            view.translationX = 0f
        } else {
            view.animate().translationX(0f).setDuration(300).setInterpolator(DecelerateInterpolator(1.3f)).start()
            prev.animate().translationX(-shift * 0.25f).setDuration(300).setInterpolator(DecelerateInterpolator(1.3f)).start()  // 底层页让位但不清出屏
        }
        page = view
        underPage = prev
    }

    /** 关掉覆盖页：滑出屏幕右侧，恢复 pager 的真实滑动；出场比入场快一档（240ms）。 */
    private fun closeOverlay() {
        val v = page ?: return
        val shift = if (overlay.width > 0) overlay.width.toFloat() else resources.displayMetrics.widthPixels.toFloat()
        page = null
        if (pageName == "logs") stopLogStream()
        v.animate().translationX(shift).setDuration(240).setInterpolator(DecelerateInterpolator(1.3f))
            .withEndAction { overlay.removeView(v); pager.isUserInputEnabled = true }.start()
        val under = underPage
        underPage = null
        under?.animate()?.translationX(0f)?.setDuration(240)?.setInterpolator(DecelerateInterpolator(1.3f))?.start()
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
        message = root.findViewById(R.id.message); list = root.findViewById(R.id.service_list); servicesLoading = root.findViewById(R.id.services_loading)
        root.findViewById<View>(R.id.refresh_btn).also{pressScale(it)}.setOnClickListener { spin(it); refresh() }
        paintDeviceCards(root)
        return root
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

    private fun metricValue(metrics: String, key: String): String {
        val value = when (key) {
            "cpu" -> Regex("CPU\\s+([^ ·]+)").find(metrics)?.groupValues?.get(1)
            "temp" -> Regex("温度\\s+([^ ·]+)").find(metrics)?.groupValues?.get(1)
            "power" -> Regex("功耗\\s+([^ ·]+)").find(metrics)?.groupValues?.get(1)
            else -> Regex("电量\\s+([^ ·]+)").find(metrics)?.groupValues?.get(1)
        } ?: "不可用"
        return value
    }

    private fun metricLabel(label: String, metrics: String, key: String): String {
        val value = when (key) {
            "cpu" -> Regex("CPU\\s+([^ ·]+)").find(metrics)?.groupValues?.get(1)
            "temp" -> Regex("温度\\s+([^ ·]+)").find(metrics)?.groupValues?.get(1)
            "power" -> Regex("功耗\\s+([^ ·]+)").find(metrics)?.groupValues?.get(1)
            else -> Regex("电量\\s+([^ ·]+)").find(metrics)?.groupValues?.get(1)
        } ?: "不可用"
        return "$label\\n$value"
    }

    private fun renderDeviceCard(root: View, state: DeviceCardState) {
        val box = root.findViewById<ViewGroup>(when (state.key) { "tablet" -> R.id.device_card_tablet; "phone" -> R.id.device_card_phone; else -> R.id.device_card_mac }) ?: return
        box.removeAllViews()
        if (state.key == "mac") {
            val card = LayoutInflater.from(this).inflate(R.layout.view_mac_device_card, box, false)
            card.findViewById<TextView>(R.id.mac_name).text = state.name
            val metrics = state.metrics
            val cpu = metricValue(metrics, "cpu")
            card.findViewById<TextView>(R.id.mac_cpu).text = cpu
            card.findViewById<TextView>(R.id.mac_temperature).text = metricValue(metrics, "temp")
            card.findViewById<TextView>(R.id.mac_power).text = metricValue(metrics, "power")
            card.findViewById<TextView>(R.id.mac_battery).text = metricValue(metrics, "battery")
            card.findViewById<ProgressBar>(R.id.mac_cpu_bar)?.progress = cpu.removeSuffix("%").toFloatOrNull()?.toInt()?.coerceIn(0, 100) ?: 0
            box.setBackgroundResource(android.R.color.transparent)
            box.addView(card)
            pressScale(box)
            box.setOnClickListener { toggleDeviceBusy(state) }
            return
        }
        val card = LayoutInflater.from(this).inflate(R.layout.view_device_card, box, false)
        card.findViewById<TextView>(R.id.device_name).text = state.name
        card.findViewById<View>(R.id.device_local).visibility = if (state.self) View.VISIBLE else View.GONE
        card.findViewById<TextView>(R.id.device_detail).text = state.token
        val pill = card.findViewById<TextView>(R.id.device_switch)
        pill.text = if (state.busy) "繁忙" else "空闲"
        pill.setTextColor(getColor(if (state.busy) R.color.red else R.color.muted_dim))
        pill.setBackgroundResource(if (state.busy) R.drawable.tag_chip_red else R.drawable.tag_chip)
        box.setBackgroundResource(if (state.busy) R.drawable.bg_card_busy else R.drawable.bg_card)
        box.addView(card)
        pressScale(box)
        box.setOnClickListener { toggleDeviceBusy(state) }
    }

    /** 点卡片切繁忙（开关在守护侧，本机也能切另一台）；进行中徽标先给「切换中」，结果以守护回包为准。 */
    private fun toggleDeviceBusy(state: DeviceCardState) {
        if (state.key == "mac") return
        val root = message.rootView  // 首页在 pager 里，覆盖页惯例同理从 rootView 找元素
        val box = root.findViewById<ViewGroup>(if (state.key == "tablet") R.id.device_card_tablet else R.id.device_card_phone) ?: return
        box.findViewById<TextView>(R.id.device_switch)?.text = "切换中…"
        request("POST", "/api/v1/devices/${state.key}/busy", """{"busy": ${!state.busy}}""") { body, error -> runOnUiThread {
            val devices = body?.let { runCatching { JSONObject(it).optJSONArray("devices") }.getOrNull() }
            if (error != null || devices == null) {
                Toast.makeText(this, if (error != null) "切换失败：$error" else "切换失败", Toast.LENGTH_SHORT).show()
                renderDeviceCard(root, state)  // 失败恢复原状态，界面不撒谎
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
                self = d.optBoolean("self"),
                metrics = d.optJSONObject("metrics")?.let { m -> listOf("CPU ${m.opt("cpuPercent").takeIf { it != JSONObject.NULL }?.toString() ?: "不可用"}", "温度 ${m.opt("temperatureC").takeIf { it != JSONObject.NULL }?.toString() ?: "不可用"}", "功耗 ${m.opt("powerW").takeIf { it != JSONObject.NULL }?.toString() ?: "不可用"}", "电量 ${m.opt("batteryPercent").takeIf { it != JSONObject.NULL }?.toString() ?: "不可用"}").joinToString(" · ") }.orEmpty().ifBlank { "CPU 不可用 · 温度 不可用 · 功耗 不可用 · 电量 不可用" }
            )
        }
        if (next.isEmpty()) return
        deviceStates = next
        next.forEach { renderDeviceCard(root, it) }
    }
    /** 切到服务页：从覆盖页退出，必要时真实滚动过去（onPageSelected 会刷新数据）。 */
    private fun showServices() {
        val fromOverlay = page != null
        closeOverlay(); pageName = "services"
        paintTabs(if (fromOverlay) "" else "services")  // 覆盖页退场动画期间先不点亮 dock，落位后再亮
        if (fromOverlay) tabsBar.postDelayed({ if (pageName == "services") paintTabs("services") }, 120)
        if (pager.currentItem != 0) pager.setCurrentItem(0, true)
    }
    private fun paintTabs(active: String) {
        // 配额/低吸页是覆盖层、盖在 dock 上面，所以整个 dock 藏起来；总览/文件两态照常互斥高亮
        tabsBar.visibility = if (active == "services" || active == "files") View.VISIBLE else View.GONE
        for ((v, on) in listOf(tabServices to (active == "services"), tabFiles to (active == "files"), tabQuota to (active == "quota"), tabBottom to (active == "bottom"))) {
            v.setBackgroundResource(if (on) R.drawable.seg_btn_active else 0)
            v.findViewById<ImageView>(R.id.dock_icon).setColorFilter(getColor(if (on) R.color.accent else R.color.muted))
            v.findViewById<TextView>(R.id.dock_label).setTextColor(getColor(if (on) R.color.accent else R.color.muted))
        }
    }
    private fun refresh() { if (list.childCount == 0) servicesLoading.visibility = View.VISIBLE; message.text = "正在同步服务状态…"; message.setTextColor(getColor(R.color.muted)); request("GET", "/status") { body, error -> runOnUiThread {
        servicesLoading.visibility = View.GONE
        if (error != null) { paintBeacon(false, "连接失败：$error"); return@runOnUiThread }
        try { val services = JSONObject(body!!).optJSONObject("services") ?: JSONObject(); list.removeAllViews(); var running=0; var bad=0
            // 守护本体（8888）固定在顶部信标卡，不进下方列表；运行/健康计数把它算进去
            paintDaemonCard(services.optJSONObject("tool-service"))
            // 设备组（繁忙开关）跟 /status 同步重画：busy/self 全按守护判定
            JSONObject(body).optJSONArray("devices")?.let { applyDeviceCards(message.rootView, it) }
            fixed.forEach { (id,name,port) -> val s=services.optJSONObject(id); if(s?.optBoolean("running")==true) running++; if(s?.optBoolean("healthy")!=true) bad++; addCard(id,name,port,s) }
            val t=services.optJSONObject("tool-service"); if(t?.optBoolean("running")==true) running++; if(t?.optBoolean("healthy")!=true) bad++
            // 「最近检查」摘要挪到页眉 kicker；守护本体卡的详情行留给真实进程·生命周期
            message.rootView.findViewById<TextView>(R.id.daemon_kicker)?.text="最近检查：刚刚 · $running/${fixed.size+1} 个服务运行中" + if (bad>0) " · $bad 个需关注" else ""
            paintBeacon(true, "")
        } catch(e:Exception) { message.text="返回数据格式错误：${e.message}"; message.setTextColor(getColor(R.color.red)) }
    } } }
    /** 顶部守护本体卡：与其他卡同构（端口徽标+绿点在左，名称/详情在右），点开进 8888 日志页（无启停按钮）。 */
    private fun paintDaemonCard(s: JSONObject?) {
        val root = message.rootView
        val card = root.findViewById<View>(R.id.daemon_card) ?: return
        val running=s?.optBoolean("running")==true
        message.text = s?.optString("process","")?.takeIf{it.isNotBlank()} ?: "python3 · 守护自有"
        root.findViewById<View>(R.id.beacon_dot)?.setBackgroundResource(if (running) R.drawable.alive_dot else R.drawable.alive_dot_down)
        card.setBackgroundResource(if (running && s?.optBoolean("healthy")!=false) R.drawable.bg_card_ok else R.drawable.bg_card_bad)
        card.setOnClickListener { showLogs("tool-service", "守护本体", 8888, running) }
        pressScale(card)
    }
    /** 守护信标：绿点常亮 = 守护在线；连接失败摘要变红并显示在守护本体卡详情行。 */
    private fun paintBeacon(ok: Boolean, sub: String) {
        val dot = message.rootView.findViewById<View>(R.id.beacon_dot) ?: return
        dot.setBackgroundResource(if (ok) R.drawable.alive_dot else R.drawable.alive_dot_down)
        if (!ok) { message.text = sub; message.setTextColor(getColor(R.color.red)) }
    }
    /** 服务卡列数：手机单列（卡内容多，两列会挤掉名称）；平板按宽度自适应，每列至少 230dp，最宽 4 列封顶。 */
    private fun serviceColumns(): Int {
        val widthDp = resources.displayMetrics.widthPixels / resources.displayMetrics.density
        return if (widthDp >= 600) (widthDp / 230).toInt().coerceIn(1, 4) else 1
    }

    private fun addCard(id:String,name:String,port:Int,s:JSONObject?) {
        val running=s?.optBoolean("running")==true; val healthy=s?.optBoolean("healthy")==true
        val detail=when(id){
            // 副标题展示服务内部真实信息（进程 · 生命周期），来自 /status 原始字段，不编造
            "tunnel"->"已用 -- / -- GB"
            else-> listOfNotNull(s?.optString("process","")?.takeIf{it.isNotBlank()}, s?.optString("lifecycle","")?.takeIf{it.isNotBlank()}).joinToString(" · ").ifEmpty { "内置服 · 守护自有" }
        }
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
        val tag=v.findViewById<TextView>(R.id.service_tag)
        tag.text="$port"   // 徽标位直接放端口号
        v.findViewById<TextView>(R.id.service_name).text=name
        v.findViewById<TextView>(R.id.service_detail).text=detail
        val dot=v.findViewById<View>(R.id.service_dot)
        dot.setBackgroundResource(if(running) R.drawable.alive_dot else R.drawable.alive_dot_down)
        // 整卡描边即状态：健康=绿描边，断联=红描边；不再单独展示状态/健康文字列
        v.setBackgroundResource(if (running && healthy) R.drawable.bg_card_ok else R.drawable.bg_card_bad)
        val quotaBox=v.findViewById<View>(R.id.card_quota)
        if (id == "tunnel") {   // 隧道卡：副标题下挂真实流量进度（/api/v1/tunnel/overview）
            quotaBox.visibility = View.VISIBLE
            loadTunnelQuota(v.findViewById(R.id.card_quota_bar), v.findViewById(R.id.service_detail))
        } else quotaBox.visibility = View.GONE
        pressScale(v)
        v.setOnClickListener{
            if(id=="tunnel") showTunnel()   // 隧道卡直达配额页，不再挤日志页
            else showLogs(id,name,port,running)
        }
        // 单列卡片通栏铺满；多列时按权重均分，行间留 11dp
        val lp = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
        if (cols > 1) { lp.width = 0; lp.weight = 1f }
        lp.setMargins(dp(5), 0, dp(5), dp(11))
        v.layoutParams = lp; v.tag = 0
        row.addView(v)
        enterStagger(v, list.childCount)
        if (row.childCount >= cols) row.tag = 1  // 本行已满，下张卡开新行
    }

    /** 隧道卡上的真实流量进度：文字已用/总额 + 细条 scaleX 生长，只来自 tunnel/overview。 */
    private fun loadTunnelQuota(bar: View, detail: TextView) {
        request("GET","/api/v1/tunnel/overview"){body,error->runOnUiThread{
            if(error!=null){detail.text="流量获取失败";return@runOnUiThread}
            val d=try{JSONObject(body!!)}catch(_:Exception){return@runOnUiThread}
            if(!d.optBoolean("ok")){detail.text=d.optString("message","流量 -- / -- GB");return@runOnUiThread}
            val used=d.optDouble("usedGb",0.0); val limit=d.optDouble("limitGb",0.0)
            detail.text="已用 "+"%.3f".format(used)+" / "+(if(limit>0)"%.0f".format(limit) else "--")+" GB"
            if(limit>0){bar.pivotX=0f;bar.scaleX=0f;bar.background?.setTint(getColor(R.color.purple))
                bar.animate().scaleX((used/limit).toFloat().coerceIn(0.02f,1f)).setStartDelay(200).setDuration(500).setInterpolator(DecelerateInterpolator(1.2f)).start()}
        }}
    }
    private fun showLogs(id:String,name:String,port:Int,running:Boolean) {
        val root=LayoutInflater.from(this).inflate(R.layout.page_logs,null); root.findViewById<TextView>(R.id.log_title).visibility=View.GONE; root.tag=port
        paintStatePill(root.findViewById(R.id.log_state), running, "$port"); loadServiceState(root, id)
        root.findViewById<View>(R.id.back).also{pressScale(it)}.setOnClickListener{showServices()}
        if(id=="tool-service"){root.findViewById<View>(R.id.actions).visibility=View.GONE}else{
            fun op(idRes: Int, api: String) {
                val b = root.findViewById<Button>(idRes)
                b.setOnClickListener { b.buttonLoading(true); control(api, root, id, b) }
            }
            op(R.id.start, "/api/v1/services/$id/start"); op(R.id.stop, "/api/v1/services/$id/stop"); op(R.id.restart, "/api/v1/services/$id/restart")
        }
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
        fun load(old:Boolean){if(loading||(old&&!earlier))return;loading=true;val logLoad=root.findViewById<View>(R.id.log_loading);if(before==Int.MAX_VALUE)logLoad.visibility=View.VISIBLE;val c=if(before==Int.MAX_VALUE)"" else "&before=$before";request("GET","/api/v1/logs?port=$port&limit=20$c"){body,error->runOnUiThread{loading=false;logLoad.visibility=View.GONE;if(error!=null){logs.addView(logRow("日志加载失败：$error",null,port,-1),0);return@runOnUiThread};try{val d=JSONObject(body!!);val a=d.optJSONArray("lines")?:JSONArray();val det=d.optJSONArray("details");val h=logs.height;before=d.optInt("nextBefore",0);earlier=d.optBoolean("hasEarlier",false);for(i in a.length()-1 downTo 0){val detail=if(det!=null&&i<det.length())det.optJSONObject(i) else null;appendUnique(a.getString(i),detail,true)};if(!old)afterLayout{scroll.fullScroll(ScrollView.FOCUS_DOWN)}else afterLayout{scroll.scrollTo(0,(logs.height-h).coerceAtLeast(0))}}catch(e:Exception){logs.addView(logRow("日志解析失败：${e.message}",null,port,-1),0)}}}}
        paintTabs("logs");scroll.setOnScrollChangeListener{_:View, _:Int,y:Int, _:Int, _:Int->if(y<60)load(true)};pageName="logs";mount(root);load(false);startLogStream(port){line,detail->runOnUiThread{if(pageName=="logs")liveAppend(line,detail)}}
    }

    // ---- 隧道配额页（v2 的 cover-tunnel）：独立整页浮层，dock 藏起；数据只来自 /api/v1/tunnel/overview，不编造 ----
    private fun showTunnel() {
        val root=LayoutInflater.from(this).inflate(R.layout.page_tunnel,null)
        root.findViewById<View>(R.id.tunnel_back).also{pressScale(it)}.setOnClickListener{showServices()}
        paintTabs(""); pageName="tunnel"; mount(root)
        loadTunnel(root)
    }

    // ---- 低吸页：自选存守护侧 SQLite（/api/v1/lowxi/stocks 增删查），行情/量能实时抓 /v1/market ----
    private val lowxiNames = HashMap<String, String>()  // symbol → 名称（quote 回包缓存，列表回显用）

    private fun showBottom() {
        val root = LayoutInflater.from(this).inflate(R.layout.page_bottom, null)
        root.findViewById<View>(R.id.bottom_back).also { pressScale(it) }.setOnClickListener { showServices() }
        val symbolIn = root.findViewById<EditText>(R.id.bottom_symbol)
        val loading = root.findViewById<View>(R.id.bottom_loading)
        val result = root.findViewById<LinearLayout>(R.id.bottom_result)
        val error = root.findViewById<TextView>(R.id.bottom_error)
        symbolIn.setOnEditorActionListener { _, action, _ ->
            if (action == android.view.inputmethod.EditorInfo.IME_ACTION_DONE) {
                root.findViewById<View>(R.id.bottom_add).performClick(); true
            } else false
        }
        fun paintList(stocks: JSONArray) {
            result.removeAllViews()
            if (stocks.length() == 0) {
                line(result, "还没有自选 · 上方输入 6 位代码加入", R.color.muted, 12.5f, padTop = 8)
                return
            }
            for (i in 0 until stocks.length()) {
                val s = stocks.optJSONObject(i) ?: continue
                val sym = s.optString("symbol")
                val row = LayoutInflater.from(this).inflate(R.layout.view_lowxi_row, result, false)
                row.findViewById<TextView>(R.id.lowxi_symbol).text = sym
                row.findViewById<TextView>(R.id.lowxi_name).text = lowxiNames[sym] ?: "点击载入实时行情"
                row.findViewById<View>(R.id.lowxi_head).also { pressScale(it) }.setOnClickListener { toggleLowxiRow(sym, row) }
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
                            paintList(o.optJSONArray("stocks") ?: JSONArray())  // 回包快照就地刷新
                        } catch (e: Exception) { error.text = "返回解析失败：${e.message}" }
                    } }
                }
                result.addView(row)
            }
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
                    paintList(o.optJSONArray("stocks") ?: JSONArray())
                } catch (e: Exception) { error.text = "返回解析失败：${e.message}" }
            } }
        }
        paintTabs(""); pageName = "bottom"; mount(root)
        // 进场即查列表（先给加载态不白屏）；每次进场重查，接口快照即时反映，无手动刷新
        loading.visibility = View.VISIBLE; error.text = ""
        request("GET", "/api/v1/lowxi/stocks") { body, err -> runOnUiThread {
            loading.visibility = View.GONE
            if (err != null && body == null) { error.text = "自选加载失败：$err"; return@runOnUiThread }
            try { paintList(JSONObject(body ?: "").optJSONArray("stocks") ?: JSONArray()) }
            catch (e: Exception) { error.text = "返回解析失败：${e.message}" }
        } }
    }

    /** 点行展开/收起详情；首次展开自动抓实时行情，信息到位后「分析」可用。 */
    private fun toggleLowxiRow(sym: String, row: View) {
        val detail = row.findViewById<View>(R.id.lowxi_detail)
        val quote = row.findViewById<TextView>(R.id.lowxi_quote)
        val analysis = row.findViewById<LinearLayout>(R.id.lowxi_analysis)
        if (detail.visibility == View.VISIBLE) {
            detail.visibility = View.GONE
            return
        }
        detail.visibility = View.VISIBLE
        quote.text = "行情载入中…"
        analysis.removeAllViews()
        request("GET", "/v1/market?kind=quote&symbol=$sym&intraday=true") { body, err -> runOnUiThread {
            if (err != null && body == null) { quote.text = "行情获取失败"; return@runOnUiThread }
            try {
                val top = JSONObject(body ?: "")
                val d = top.optJSONObject("data")?.takeIf { it.has("realtime") } ?: top
                val rt = d.optJSONObject("realtime") ?: JSONObject()
                val name = rt.optString("name").ifBlank { sym }
                lowxiNames[sym] = name
                val pct = rt.optDouble("pct")
                val pctTxt = (if (pct > 0) "+" else "") + String.format("%.2f%%", pct)
                row.findViewById<TextView>(R.id.lowxi_name).text = name
                quote.text = "¥${String.format("%.2f", rt.optDouble("price"))}  $pctTxt   今开 ${String.format("%.2f", rt.optDouble("open"))} · 昨收 ${String.format("%.2f", rt.optDouble("preClose"))}\n最高 ${String.format("%.2f", rt.optDouble("high"))} · 最低 ${String.format("%.2f", rt.optDouble("low"))}"
            } catch (e: Exception) { quote.text = "行情解析失败" }
        } }
        row.findViewById<Button>(R.id.lowxi_analyze).also { pressScale(it) }.setOnClickListener { v ->
            val abtn = v as Button
            abtn.buttonLoading(true)
            analysis.removeAllViews()
            val pending = line(analysis, "实时量能计算中…", R.color.muted, 12f, padTop = 4)
            request("GET", "/v1/market?kind=lowxi-analysis&symbol=$sym") { body, err -> runOnUiThread {
                abtn.buttonLoading(false)
                if (err != null && body == null) { pending.text = "分析失败：$err"; return@runOnUiThread }
                try {
                    val top = JSONObject(body ?: "")
                    val d = top.optJSONObject("data")?.takeIf { it.has("verdict") } ?: top
                    val de = d.optJSONObject("error")
                    if (de != null) { pending.text = de.optString("message", "分析失败"); return@runOnUiThread }
                    paintLowxiAnalysis(d, analysis)
                } catch (e: Exception) { pending.text = "分析解析失败：${e.message}" }
            } }
        }
    }

    /** 量能分析结果渲染：结论一句话 + 现价/分时均价/日内低点/分钟量比。 */
    private fun paintLowxiAnalysis(d: JSONObject, box: LinearLayout) {
        box.removeAllViews()
        val v = d.optJSONObject("verdict") ?: JSONObject()
        val toneColor = when (v.optString("tone")) {
            "good" -> R.color.green
            "warn" -> R.color.amber
            "watch" -> R.color.white
            else -> R.color.muted
        }
        line(box, v.optString("text", "无结论"), toneColor, 14f, bold = true, padTop = 0)
        val rt = d.optJSONObject("realtime")
        if (rt != null) line(box, "现价 ${String.format("%.2f", rt.optDouble("price"))}（${String.format("%+.2f", rt.optDouble("pct"))}%） · 日内 ${String.format("%.2f", rt.optDouble("low"))}–${String.format("%.2f", rt.optDouble("high"))}", R.color.fg_soft, 11.5f, mono = true, padTop = 6)
        val intra = d.optJSONObject("intraday")
        if (intra != null) {
            val sl = intra.optJSONObject("sessionLow")
            line(box, "分时均价 ${String.format("%.2f", intra.optDouble("vwap"))} · 现价偏离 ${String.format("%+.2f", intra.optDouble("priceVsVwapPct"))}%", R.color.fg_soft, 11.5f, mono = true)
            line(box, "日内低点 ${String.format("%.2f", sl?.optDouble("price") ?: Double.NaN)}@${sl?.optString("time") ?: "--"} · 距低点 ${String.format("%+.2f", intra.optDouble("liftFromLowPct"))}%", R.color.fg_soft, 11.5f, mono = true)
        }
        val vol = d.optJSONObject("volume")
        if (vol != null) {
            val ratio = vol.optDouble("volumeRatio", Double.NaN)
            line(box, "量比 ${if (ratio.isNaN()) "--" else String.format("%.2f", ratio)}（近3分钟均量/全天分钟均量）", R.color.fg_soft, 11.5f, mono = true)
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
            line(box, "威氏盘口 · ${wk.optString("text", "")}", toneColor, 12f, bold = true, padTop = 6)
            val details = wk.optJSONArray("detail")
            if (details != null) for (i in 0 until details.length())
                line(box, details.optString(i), R.color.muted, 10.5f, mono = true)
        }
        line(box, v.optString("note", ""), R.color.muted_dim, 10f, padTop = 6)
    }

    private fun line(parent: LinearLayout, text: String, color: Int, size: Float, bold: Boolean = false, mono: Boolean = false, padTop: Int = 3): TextView {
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
        val ring=root.findViewById<RingView>(R.id.quota_ring)
        val bar=root.findViewById<ProgressBar>(R.id.quota_bar)
        val traffic=root.findViewById<TextView>(R.id.quota_traffic)
        val limitV=root.findViewById<TextView>(R.id.quota_limit)
        val leftV=root.findViewById<TextView>(R.id.quota_left)
        val recent=root.findViewById<View>(R.id.recent_section)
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
        val statToday=root.findViewById<TextView>(R.id.stat_today)
        val statWeek=root.findViewById<TextView>(R.id.stat_week)
        val statMonth=root.findViewById<TextView>(R.id.stat_month)
        val chart=root.findViewById<LineChartView>(R.id.traffic_chart)
        val detail=root.findViewById<TextView>(R.id.quota_detail)
        val list=root.findViewById<ViewGroup>(R.id.quota_tunnel_list)
        val btn=root.findViewById<Button>(R.id.checkin)
        pressScale(btn)   // v2 签到交互：按下即进"签到中…"，回包后按 signedInToday 定格
        btn.setOnClickListener {
            btn.buttonLoading(true)
            request("POST","/api/v1/tunnel/checkin"){body,error->runOnUiThread{
                btn.buttonLoading(false)
                var msg=if(error!=null)"签到失败：$error" else try{JSONObject(body!!).optString("message","签到完成")}catch(_:Exception){"签到完成"}
                val rd=try{JSONObject(body!!).optJSONObject("redeem")}catch(_:Exception){null}
                if(rd?.optBoolean("ok")==true&&rd.optBoolean("redeemed"))msg+="，赠送 ${rd.opt("addedTrafficGb")}GB 已转套餐"
                Toast.makeText(this,msg,Toast.LENGTH_SHORT).show()
                loadTunnel(root)
            }}
        }
        val overviewStarted=System.nanoTime()
        leftV.text="延迟 测试中…"; leftV.isEnabled=false
        request("GET","/api/v1/tunnel/overview"){body,error->runOnUiThread{
            leftV.isEnabled=true
            if(error==null) leftV.text="延迟 ${((System.nanoTime()-overviewStarted)/1_000_000).coerceAtLeast(1)} ms · 点击刷新"
            if(error!=null){traffic.text="-- GB";ring.centerText="--";ring.centerUnit="GB 已用";ring.centerSecondary="总量 -- GB";ring.progress=0f;bar.progress=0;limitV.text="总量 -- GB";leftV.text="延迟 未测 · 点击刷新";recent.visibility=View.GONE;detail.text="获取失败：$error";detail.visibility=View.VISIBLE;list.removeAllViews();btn.text="重试";btn.isEnabled=true;return@runOnUiThread}
            val d=try{JSONObject(body!!)}catch(_:Exception){traffic.text="-- GB";detail.text="返回数据格式错误";return@runOnUiThread}
            if(!d.optBoolean("ok")){traffic.text="-- GB";detail.text=d.optString("message","读取失败");detail.visibility=View.VISIBLE;return@runOnUiThread}
            val used=d.optDouble("usedGb",0.0); val limit=d.optDouble("limitGb",0.0)
            traffic.text="%.3f".format(used)+" GB"
            ring.centerText="%.2f".format(used); ring.centerUnit="GB 已用"; ring.centerSecondary="总量 %.2f GB".format(limit)
            if(!limit.isNaN()&&limit>0){val ratio=(used/limit).toFloat();ringGrow(ring,ratio);barGrow(bar,(used/limit*1000.0).toInt().coerceIn(0,1000));limitV.text="总量 %.2f GB".format(limit);leftV.text="延迟 未测 · 点击刷新"}else{ring.progress=0f;bar.progress=0;limitV.text="总量 -- GB";leftV.text="延迟 未测 · 点击刷新"}
            // 最近使用流量：今日/近7日/近1月 + 近30天每日折线（官方面板按天数据，无分通道口径）
            fun gb(v:Long):String{val m=v/1048576.0;return if(m>=1024)"%.2f".format(m/1024.0)+" GB" else "%.1f".format(m)+" MB"}
            val tr=d.optJSONObject("traffic")
            if(tr!=null){
                statToday.text=gb(tr.optLong("today")); statWeek.text=gb(tr.optLong("sevenDays")); statMonth.text=gb(tr.optLong("thirtyDays"))
                val days=tr.optJSONArray("days")
                if(days!=null&&days.length()>0){val data=(0 until days.length()).mapNotNull{i->val o=days.optJSONObject(i)?:return@mapNotNull null;Pair(o.optString("date").takeLast(5),o.optLong("bytes").toFloat())};chart.setData(data)}
                recent.visibility=View.VISIBLE
            } else recent.visibility=View.GONE
            val gift=d.optDouble("giftTrafficGb",Double.NaN)
            if(!gift.isNaN()&&gift>0){detail.text="已获赠 $gift GB 流量";detail.visibility=View.VISIBLE}else detail.visibility=View.GONE
            list.removeAllViews()
            val arr=d.optJSONArray("tunnels")
            if(arr!=null)for(i in 0 until arr.length()){val o=arr.optJSONObject(i)?:continue
                val row=LayoutInflater.from(this).inflate(R.layout.view_tunnel_row,list,false)
                val status=o.optString("status","状态未知")
                val okRun=status=="运行中"&&o.optBoolean("active")
                row.findViewById<View>(R.id.tunnel_dot).setBackgroundResource(if(okRun)R.drawable.alive_dot else R.drawable.alive_dot_down)
                row.findViewById<TextView>(R.id.tunnel_name).text=o.optString("name")
                row.findViewById<TextView>(R.id.tunnel_port).text="远端 :${o.optInt("remotePort")}"
                val st=row.findViewById<TextView>(R.id.tunnel_status)
                st.text=if(okRun)"运行中" else if(status=="已断开")"已断开" else if(status=="未知"||status=="状态未知")"状态未知" else if(status.length>14)status.take(13)+"…" else status
                st.setTextColor(getColor(if(okRun)R.color.green else if(status=="未知"||status=="状态未知")R.color.muted else R.color.red))
                row.isClickable=false;row.isLongClickable=false;row.isFocusable=false
                row.alpha=0f;row.animate().alpha(1f).setStartDelay(i*40L).setDuration(200).start()
                list.addView(row)
            }
            if(d.optBoolean("signedInToday",false)){btn.text="已签到";btn.isEnabled=false;btn.setTextColor(getColor(R.color.muted_dim))}else{btn.text="签到";btn.isEnabled=true;btn.setTextColor(getColor(R.color.green_ink))}
        }}
    }
    /** 右上角状态胶囊：实心底 + 墨色字，颜色必须一起切，避免"字红了底还是绿的"。 */
    private fun paintStatePill(pill: TextView, running: Boolean, text: String) {
        pill.text = text
        pill.setTextColor(getColor(if (running) R.color.green_ink else R.color.white))
        pill.setBackgroundResource(if (running) R.drawable.bg_pill else R.drawable.bg_pill_red)
    }
    /** 操作回包里就带着最新 services 快照：直接用，不再重新 GET /status（15s 健康缓存会让旧状态多挂 15 秒）。 */
    private fun applyStateSnapshot(root: View, id: String?, body: String?) {
        if (id == null) return
        val state = root.findViewById<TextView>(R.id.log_state)
        val port = root.tag as? Int ?: 0
        val s = try { JSONObject(body ?: return).optJSONObject("services")?.optJSONObject(id) } catch (_: Exception) { null }
        if (s == null) { loadServiceState(root, id); return }  // 回包没带快照才走旧路兜底
        paintStatePill(state, s.optBoolean("running"), if (s.optBoolean("running")) "$port" else "已停止")
    }
    private fun loadServiceState(root: View, id: String) { request("GET", "/status") { body, _ -> runOnUiThread { val state=root.findViewById<TextView>(R.id.log_state); val port=root.tag as? Int ?: 0; val s=try { JSONObject(body!!).optJSONObject("services")?.optJSONObject(id) } catch(_:Exception) { null }; val running=s?.optBoolean("running")==true; paintStatePill(state, running, if(running) "$port" else "已停止") } } }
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
        val viaLabel=when(via){"tunnel"->"隧道";"lan"->"局域网";"local"->"本机";else->null}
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
                            val label=when(v){"tunnel"->"隧道";"lan"->"局域网";"local"->"本机";else->v}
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
    private fun control(path:String, root: View? = null, id: String? = null, opView: TextView? = null){request("POST",path){body,e->runOnUiThread{opView?.buttonLoading(false);Toast.makeText(this,if(e==null)"操作已完成" else "操作失败：$e",Toast.LENGTH_SHORT).show(); if(e==null && root!=null) applyStateSnapshot(root,id,body)}}}

    // ---- 日志页实时流（SSE）：一条长连接挂在日志页上，新请求亚秒级出现，替代手动刷新 ----
    private fun startLogStream(port: Int, onLine: (String, JSONObject?) -> Unit) {
        val gen = ++logStreamGen
        executor.execute {
            try { baseReady.await(3, TimeUnit.SECONDS) } catch (_: InterruptedException) {}
            val base = resolvedBase ?: return@execute
            val c = try { URL("$base/api/v1/logs/stream?port=$port&tail=0").openConnection() as HttpURLConnection } catch (_: Exception) { return@execute }
            synchronized(logStreamLock) { if (gen != logStreamGen) { c.disconnect(); return@execute }; logStreamConn = c }
            try {
                c.connectTimeout = 8000
                c.readTimeout = 35000   // 守护每 15 秒推一条心跳；35 秒无数据才算断流
                c.setRequestProperty("Accept", "text/event-stream")
                c.setRequestProperty("X-Android-ID", deviceId())
                if (c.responseCode !in 200..299) throw java.io.IOException("HTTP ${c.responseCode}")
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
            if (gen == logStreamGen) {  // 页面还开着：提示后自动重连，不靠手动刷新
                onLine("— 实时连接断开，2 秒后重连 —", null)
                try { Thread.sleep(2000) } catch (_: InterruptedException) { return@execute }
                startLogStream(port, onLine)
            }
        }
    }

    private fun stopLogStream() {
        logStreamGen++
        synchronized(logStreamLock) { try { logStreamConn?.disconnect() } catch (_: Exception) {}; logStreamConn = null }
    }

    private fun request(method:String,path:String,done:(String?,String?)->Unit) = request(method,path,null,done)

    /** JSONObject → String Map（词典缓存用）。 */
    private fun JSONObject?.strMap(): Map<String, String> {
        if (this == null) return emptyMap()
        val m = LinkedHashMap<String, String>(); val it = keys()
        while (it.hasNext()) { val k = it.next(); m[k] = optString(k) }
        return m
    }

    // body 非空时按 JSON 提交（改名、删除这类写操作要用）
    // 开屏探测定下的 resolvedBase 直接用，不再逐请求试地址——这也是点目录卡 3 秒的根因。
    private fun request(method:String,path:String,body:String?,done:(String?,String?)->Unit){executor.execute{
        // 开屏探测还没出结果就等它（最多 3 秒），保证第一批请求也用上已选定的地址
        try { baseReady.await(3, TimeUnit.SECONDS) } catch (_: InterruptedException) {}
        var base = resolvedBase
        // 冷启动探测失败（局域网、公网同时不可达）时在请求路径上补探一次，之后仍失败才报未连接
        if (base == null) { synchronized(baseRetryLock) { if (resolvedBase == null) { resolvedBase = probeBase(); baseReady.countDown() }; base = resolvedBase } }
        if (base == null) { done(null, "未连接守护程序"); return@execute }
        try{val c=URL("$base$path").openConnection() as HttpURLConnection;c.requestMethod=method;c.connectTimeout=6000;c.readTimeout=10000;c.setRequestProperty("Accept","application/json");c.setRequestProperty("X-Android-ID",deviceId());if(body!=null){c.doOutput=true;c.setRequestProperty("Content-Type","application/json");c.outputStream.use{it.write(body.toByteArray(Charsets.UTF_8))}};val code=c.responseCode;val st=if(code in 200..299)c.inputStream else c.errorStream;val resp=st?.bufferedReader()?.use{it.readText()};if(code in 200..299){done(resp,null);return@execute};val msg=try{if(resp!=null)JSONObject(resp).optString("message").ifBlank{"HTTP $code"}else"HTTP $code"}catch(_:Exception){"HTTP $code"};if(resp!=null){done(resp,msg);return@execute};done(null,msg)}catch(e:Exception){done(null,e.message?:"网络错误")}}}
    // ---- 文件页（走控制面 /api/v1/files*：列目录、读文件、改名、删除） ----
    private data class Row(val name: String, val path: String, val dir: Boolean, val meta: String, val icon: Int)
    private var filePath = ""
    private var fileParent: String? = null
    private var homePath = ""
    private var showHidden = false
    private var fileGrid = false  // false=列表排布（一行一项），true=图标排布（一行多格，平板默认）
    // v2 编辑操作栏：选中数>0 才滑入；fileSelectMode 由长按进入、清空选择退出
    private var fileSelectMode = false
    private val selectedPaths = LinkedHashSet<String>()
    private lateinit var fileEditBar: View
    private lateinit var fileList: ListView
    private lateinit var fileGridView: GridView
    private lateinit var fileModeListBtn: TextView
    private lateinit var fileModeGridBtn: TextView
    private lateinit var fileRows: ArrayList<Row>
    private lateinit var fileLoading: View
    private var pendingDirPath: String? = null  // 文件页视图未创建时到来的目录加载，就绪后补执行
    private lateinit var fileMessage: TextView
    private lateinit var filePathBar: TextView
    private lateinit var fileUp: TextView
    private lateinit var rootsBar: LinearLayout

    // 阅读页编辑态：editTarget 非空 = 正在编辑；草稿只活在输入框里，不保存退出即丢
    private var editTarget: String? = null
    private var editName = ""
    private var editMarkdown = false
    private var editDirty = false
    private lateinit var editArea: EditText

    /** 文件页常驻视图：pager 的一页，只建一次。 */
    private fun buildFilesPage(): View {
        val root = LayoutInflater.from(this).inflate(R.layout.page_files, null)
        fileMessage = root.findViewById(R.id.file_message); filePathBar = root.findViewById(R.id.file_path)
        // 底部状态条是浮在列表上的，给列表留出它自身高度的内边距，最后一行才不会被压住
        fileMessage.addOnLayoutChangeListener { _, _, top, _, bottom, _, _, _, _ ->
            val inset = bottom - top + dp(6)
            if (fileList.paddingBottom != inset) fileList.setPadding(fileList.paddingLeft, fileList.paddingTop, fileList.paddingRight, inset)
            if (fileGridView.paddingBottom != inset) fileGridView.setPadding(dp(10), dp(10), dp(10), inset)
        }
        fileList = root.findViewById(R.id.file_list); rootsBar = root.findViewById(R.id.roots); fileLoading = root.findViewById(R.id.file_loading)
        fileGridView = root.findViewById(R.id.file_grid)
        fileModeListBtn = root.findViewById(R.id.file_mode_list); fileModeGridBtn = root.findViewById(R.id.file_mode_grid)
        fileEditBar = root.findViewById(R.id.file_editbar)
        // 平板默认图标排布，手机默认列表排布；分段控件「列表/图标」随时切换，选中项高亮
        fileGrid = resources.displayMetrics.widthPixels / resources.displayMetrics.density >= 600
        val segPaint: () -> Unit = {
            fileModeListBtn.setTextColor(getColor(if (!fileGrid) R.color.accent else R.color.muted))
            fileModeListBtn.setBackgroundResource(if (!fileGrid) R.drawable.seg_btn_active else 0)
            fileModeGridBtn.setTextColor(getColor(if (fileGrid) R.color.accent else R.color.muted))
            fileModeGridBtn.setBackgroundResource(if (fileGrid) R.drawable.seg_btn_active else 0)
        }
        fileModeListBtn.setOnClickListener { if (fileGrid) { fileGrid = false; paintFileRows(); segPaint() } }
        fileModeGridBtn.setOnClickListener { if (!fileGrid) { fileGrid = true; paintFileRows(); segPaint() } }
        segPaint()
        fileGridView.setOnItemClickListener { _, _, pos, _ -> val r = fileRows[pos]; if (fileSelectMode) toggleSelect(r) else if (r.dir) loadDir(r.path) else openFile(r.path, r.name) }
        fileGridView.setOnItemLongClickListener { _, _, pos, _ -> enterSelectMode(fileRows[pos]); true }
        fileRows = ArrayList()
        fileUp = root.findViewById(R.id.file_up)
        fileUp.setOnClickListener { fileParent?.let { loadDir(it) } }
        root.findViewById<TextView>(R.id.file_hidden).also { pressScale(it) }.setOnClickListener { spin(it); loadDir(filePath) }
        fileList.setOnItemClickListener { _, _, pos, _ -> val r = fileRows[pos]; if (fileSelectMode) toggleSelect(r) else if (r.dir) loadDir(r.path) else openFile(r.path, r.name) }
        fileList.setOnItemLongClickListener { _, _, pos, _ -> enterSelectMode(fileRows[pos]); true }
        root.findViewById<View>(R.id.edit_select_all).also{pressScale(it)}.setOnClickListener {
            if (selectedPaths.size == fileRows.size) clearSelection() else { fileRows.forEach { selectedPaths.add(it.path) }; paintSelection() }
        }
        root.findViewById<View>(R.id.edit_rename).also{pressScale(it)}.setOnClickListener {
            if (selectedPaths.size == 1) fileRows.firstOrNull { it.path == selectedPaths.first() }?.let { clearSelection(); promptRename(it) } else Toast.makeText(this, "重命名只能选中一项", Toast.LENGTH_SHORT).show()
        }
        root.findViewById<View>(R.id.edit_delete).also{pressScale(it)}.setOnClickListener {
            if (selectedPaths.isEmpty()) return@setOnClickListener
            val names = fileRows.filter { it.path in selectedPaths }.joinToString("、") { it.name }
            val root2 = LayoutInflater.from(this).inflate(R.layout.dialog_confirm, null)
            val d = showDialog(root2)
            root2.findViewById<TextView>(R.id.dg_title).text = "删除 ${selectedPaths.size} 项？"
            root2.findViewById<TextView>(R.id.dg_cancel).apply { text = "取消"; setOnClickListener { d.dismiss() } }
            root2.findViewById<TextView>(R.id.dg_ok).apply { text = "删除"; setOnClickListener { d.dismiss()
                selectedPaths.forEach { p -> request("POST", "/api/v1/files/delete", JSONObject().put("path", p).toString()) { _, _ -> } }
                Toast.makeText(this@MainActivity, "已删除：$names", Toast.LENGTH_SHORT).show()
                clearSelection(); loadDir(filePath)
            } }
        }
        pendingDirPath?.let { pendingDirPath = null; loadDir(it) }  // 补上视图就绪前错过的那次目录加载
        return root
    }

    // ---- 文件选择态（v2 编辑操作栏）：长按进入，点行勾选，操作栏由选中数驱动 ----
    private fun enterSelectMode(first: Row) {
        fileSelectMode = true; selectedPaths.clear(); selectedPaths.add(first.path)
        paintSelection(); paintFileRows()
    }
    private fun toggleSelect(r: Row) {
        if (!selectedPaths.add(r.path)) selectedPaths.remove(r.path)
        if (selectedPaths.isEmpty()) clearSelection() else paintSelection()
    }
    private fun clearSelection() {
        fileSelectMode = false; selectedPaths.clear()
        paintSelection(); paintFileRows()
    }
    private fun paintSelection() {
        fileEditBar.visibility = if (fileSelectMode) View.VISIBLE else View.GONE
        fileEditBar.findViewById<TextView>(R.id.edit_count).text = "已选 ${selectedPaths.size} 项"
    }

    /** 切到文件页：从覆盖页退出；已在同页且要求重载时刷新目录。 */
    private fun showFiles(reload: Boolean = false) {
        val fromOverlay = page != null
        closeOverlay(); pageName = "files"
        paintTabs(if (fromOverlay) "" else "files")  // 同 showServices：退场动画后再点亮 dock
        if (fromOverlay) tabsBar.postDelayed({ if (pageName == "files") paintTabs("files") }, 120)
        if (pager.currentItem != 1) pager.setCurrentItem(1, true) else if (reload) loadDir(filePath)
    }

    /** 文件排布：列表（一行一项，ListView）或图标（一行多格，GridView）。模式切换与目录刷新都从这里重建。 */
    private fun paintFileRows() {
        if (!::fileMessage.isInitialized) return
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
        if (!::fileMessage.isInitialized) { pendingDirPath = path; return }  // 首切到文件页时视图还没绑定，先挂起
        fileSelectMode = false; selectedPaths.clear()  // 换目录即退出选择态，操作栏收回
        if (::fileEditBar.isInitialized) { fileEditBar.visibility = View.GONE }
        fileLoading.visibility = View.VISIBLE
        fileMessage.text = "正在读取…"
        fileMessage.setTextColor(getColor(R.color.muted))
        val query = if (path.isEmpty()) "" else "&path=" + enc(path)
        request("GET", "/api/v1/files?hidden=${if (showHidden) 1 else 0}$query") { body, error -> runOnUiThread {
            fileLoading.visibility = View.GONE
            if (error != null) { fileMessage.text = "读取失败：$error"; fileMessage.setTextColor(getColor(R.color.red)); return@runOnUiThread }
            val data = try { JSONObject(body!!) } catch (e: Exception) { fileMessage.text = "返回数据格式错误：${e.message}"; return@runOnUiThread }
            if (!data.optBoolean("ok")) { fileMessage.text = data.optString("message", "读取失败"); fileMessage.setTextColor(getColor(R.color.red)); return@runOnUiThread }
            filePath = data.optString("path"); homePath = data.optString("home")
            fileParent = if (data.isNull("parent")) null else data.optString("parent")
            // 已经在最外层（没有上级）就把回退箭头藏掉，返回键直接退出应用
            fileUp.visibility = if (fileParent == null) View.INVISIBLE else View.VISIBLE
            filePathBar.text = pretty(filePath)
            paintRoots(data.optJSONArray("roots"))
            fileRows = ArrayList()
            val entries = data.optJSONArray("entries") ?: JSONArray()
            for (i in 0 until entries.length()) {
                val e = entries.getJSONObject(i)
                val meta = if (e.optBoolean("dir")) "目录 · " + e.optString("mtime") else e.optString("sizeText") + " · " + e.optString("mtime")
                fileRows.add(Row(e.optString("name"), e.optString("path"), e.optBoolean("dir"), meta, iconFor(e)))
            }
            paintFileRows()
            val extra = ArrayList<String>()
            val hiddenCount = data.optInt("hiddenCount")
            if (hiddenCount > 0) extra.add(if (showHidden) "含 $hiddenCount 个隐藏项" else "已藏 $hiddenCount 个隐藏项")
            if (data.optBoolean("truncated")) extra.add("条目过多，只显示前 ${data.optInt("count")} 个")
            if (data.optInt("denied") > 0) extra.add("${data.optInt("denied")} 个读不了")
            fileMessage.text = (if (fileRows.isEmpty()) "这个目录是空的" else "${fileRows.size} 项") + if (extra.isEmpty()) "" else " · " + extra.joinToString(" · "); fileMessage.setTextColor(getColor(R.color.muted))
        } }
    }

    /** 弹框统一用页面同一套深色圆角面板样式。 */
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
        fileMessage.text = "正在处理…"
        request("POST", api, body) { _, error -> runOnUiThread {
            if (error != null) { fileMessage.text = "失败：$error"; fileMessage.setTextColor(getColor(R.color.red)); return@runOnUiThread }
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
        val meta = root.findViewById<TextView>(R.id.reader_path)
        val rawBtn = root.findViewById<Button>(R.id.reader_raw)
        val scroll = root.findViewById<ScrollView>(R.id.reader_scroll)
        val web = root.findViewById<WebView>(R.id.reader_web)
        val editor = root.findViewById<EditText>(R.id.reader_edit)
        editArea = editor
        web.settings.javaScriptEnabled = true
        web.settings.allowFileAccess = false
        web.settings.allowContentAccess = false
        web.settings.builtInZoomControls = true
        web.settings.displayZoomControls = false
        web.webViewClient = WebViewClient()
        paintTabs("reader")
        root.findViewById<TextView>(R.id.reader_title).text = name
        meta.text = pretty(path); area.text = "正在读取…"
        root.findViewById<View>(R.id.reader_back).also{pressScale(it)}.setOnClickListener { handleReaderBack() }
        pageName = "reader"; mount(root)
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

    /** 从阅读页离开：编辑态直接丢草稿回列表；纯阅读照旧。 */
    private fun handleReaderBack() {
        if (pageName != "reader") { showFiles(); return }
        if (editTarget != null && ::editArea.isInitialized) {
            val imm = getSystemService(INPUT_METHOD_SERVICE) as InputMethodManager
            imm.hideSoftInputFromWindow(editArea.windowToken, 0)
        }
        editTarget = null; editDirty = false
        showFiles()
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
        when (pageName) {
            "services" -> if (::message.isInitialized) refresh()
            "files" -> if (::fileMessage.isInitialized) loadDir(filePath)
            else -> {}
        }
    }

    override fun onDestroy(){stopLogStream();executor.shutdownNow();super.onDestroy()}
}
