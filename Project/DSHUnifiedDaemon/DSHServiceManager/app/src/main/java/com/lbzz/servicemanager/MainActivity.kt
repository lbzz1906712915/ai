package com.lbzz.servicemanager

import android.animation.ValueAnimator
import android.content.Intent
import android.app.Dialog
import android.app.AlertDialog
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
import android.view.ViewConfiguration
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
    private val fixed = listOf(Triple("practice", "Practice", 19531), Triple("harness", "Harness", 3080), Triple("tunnel", "隧道", 10585))
    private lateinit var message: TextView
    private lateinit var list: LinearLayout
    private lateinit var servicesLoading: View
    private lateinit var pager: ViewPager2
    private lateinit var overlay: FrameLayout
    private lateinit var tabsBar: View
    private lateinit var tabServices: View
    private lateinit var tabFiles: View
    private lateinit var tabSchedule: View
    private lateinit var tabQuota: View
    private lateinit var tabBottom: View
    private var page: View? = null
    private var underPage: View? = null  // 覆盖页之下被遮住的上一层（reader←logs），退场时滑回
    private var pageName = ""
    // pager 五个主页面的身份，dock 直达与页面切换回调共用一份（别再两处各写一遍）
    private val pageNames = arrayOf("services", "files", "schedule", "tokenhub_quota", "bottom")

    /** 设备卡状态（守护 /status devices[] 的本地镜像）；busy/self 一律以守护判定为准，这里的清单只做首帧占位。 */
    private data class DeviceCardState(
        val key: String, val name: String, val token: String,
        val busy: Boolean, val self: Boolean, val discovered: Boolean? = null, val metrics: String = "",
        val statusText: String = "", val hint: String = "",
    )
    private var deviceStates = listOf(
        DeviceCardState("mac", "我的 Mac", "", busy = false, self = false, metrics = "正在读取监控指标…"),
        DeviceCardState("tablet", "Xiaomi Pad 7", "6b8f0f5ac0c7c504", busy = false, self = false),
        DeviceCardState("phone", "Redmi K80 Ultra", "7a5162abc530f941", busy = false, self = false),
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
        tabServices = shell.findViewById(R.id.tab_services); tabFiles = shell.findViewById(R.id.tab_files); tabSchedule = shell.findViewById(R.id.tab_schedule); tabQuota = shell.findViewById(R.id.tab_quota); tabBottom = shell.findViewById(R.id.tab_bottom)
        pager = shell.findViewById(R.id.pager); overlay = shell.findViewById(R.id.overlay)
        listOf(tabServices, tabFiles, tabSchedule, tabQuota, tabBottom).forEach { pressScale(it) }  // dock 五键同享按压缩放
        tabServices.setOnClickListener { goTab(0) }
        tabFiles.setOnClickListener { goTab(1) }
        tabSchedule.setOnClickListener { goTab(2) }
        tabQuota.setOnClickListener { goTab(3) }
        tabBottom.setOnClickListener { goTab(4) }
        // 五个主页面全部用真实滑动组件（ViewPager2）：跟手拖动、边界自然停、拖动中就近点亮 Tab
        pager.adapter = object : RecyclerView.Adapter<RecyclerView.ViewHolder>() {
            override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): RecyclerView.ViewHolder {
                val v = when (viewType) { 0 -> buildServicesPage(); 1 -> buildFilesPage(); 2 -> buildSchedulePage(); 3 -> buildQuotaPage(); else -> buildBottomPage() }
                // ViewPager2 要求每页严格 match_parent：null 父布局 inflate 出来的视图没有布局参数，会被当作 wrap_content 而崩溃
                v.layoutParams = ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
                return object : RecyclerView.ViewHolder(v) {}
            }
            override fun getItemViewType(position: Int) = position
            override fun getItemCount() = 5
            override fun onBindViewHolder(holder: RecyclerView.ViewHolder, position: Int) {}
            override fun onViewAttachedToWindow(holder: RecyclerView.ViewHolder) {
                // 文件页上屏而列表还是空的：补一次目录加载（首切时序的最后防线）
                if (holder.itemViewType == 1 && fileRows.isEmpty())
                    pager.post { if (pager.currentItem == 1 && fileRows.isEmpty()) loadDir(filePath) }
            }
        }
        pager.registerOnPageChangeCallback(object : ViewPager2.OnPageChangeCallback() {
            override fun onPageScrolled(position: Int, positionOffset: Float, offsetPx: Int) {
                if (page != null) return
                // 拖动中实时点亮：按最近一页高亮 dock，跟手切换
                paintTabs(pageNames[if (positionOffset > 0.5f) position + 1 else position])
            }
            override fun onPageSelected(position: Int) {
                if (page != null) return  // 日志/阅读器覆盖页在上层时，页面命名由它们自己负责
                pageName = pageNames[position]
                paintTabs(pageName)
                when (position) {
                    0 -> if (::message.isInitialized) refresh()
                    1 -> loadDir(filePath)
                    2 -> schedulePage?.let { loadSchedule(it) }   // 排班表读的是守护本地状态，每次进场重查
                    3 -> Unit   // 额度页只在首次进页面与点刷新时打接口，切回来不再重复请求
                    else -> bottomPage?.let { loadLowxiInto(it) }
                }
            }
        })
        setContentView(shell)
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                when {
                    pageName == "reader" -> handleReaderBack()
                    pageName == "logs" -> { showServices(); refresh() }
                    pageName == "mac_processes" -> { showServices(); refresh() }
                    pageName == "schedule" -> showServices()
                    pageName == "bottom" -> showServices()
                    pageName == "tunnel" -> showServices()
                    pageName == "tokenhub_quota" -> { showServices(); refresh() }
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

    /**
     * dock 直达某个主页面。必须先摘掉覆盖页：日志/隧道/进程/阅读器是浮在 pager 之上的整屏层，
     * 不退掉的话 setCurrentItem 只是在它背后换了一页，用户看到的就是"点了菜单没反应"。
     */
    private fun goTab(index: Int) {
        popOverlays()
        pageName = pageNames[index]
        paintTabs(pageName)
        if (pager.currentItem != index) pager.setCurrentItem(index, true)
    }

    /** 一次性摘掉挂着的全部覆盖页（正常只有一层，留叠层余量）；状态先落定，动画只负责好看。 */
    private fun popOverlays() {
        stopLogStream()   // 实时日志只在日志页开着，退页一律断流（幂等，没在推也无妨）
        if (overlay.childCount == 0) { page = null; underPage = null; return }
        val shift = if (overlay.width > 0) overlay.width.toFloat() else resources.displayMetrics.widthPixels.toFloat()
        for (i in overlay.childCount - 1 downTo 0) {
            val v = overlay.getChildAt(i)
            v.animate().translationX(shift).setDuration(200).setInterpolator(DecelerateInterpolator(1.3f))
                .withEndAction { overlay.removeView(v) }.start()
        }
        page = null
        underPage = null
        pager.isUserInputEnabled = true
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
        root.findViewById<View>(R.id.refresh_btn).also{pressScale(it)}.setOnClickListener { spin(it); refresh() }
        root.findViewById<View>(R.id.tunnel_entry).also{pressScale(it)}.setOnClickListener { showTunnel() }  // 首页懒创建，入口必须随页绑
        autoRelaunchSwitch = root.findViewById(R.id.auto_relaunch_switch)
        autoRelaunchDetail = root.findViewById(R.id.auto_relaunch_detail)
        daemonSlot = root.findViewById(R.id.daemon_slot)
        root.findViewById<View>(R.id.auto_relaunch_row).also{pressScale(it)}.setOnClickListener { autoRelaunch?.let { postAutoRelaunch(!it) } }  // 未读到真相前点击无效
        paintAutoRelaunch()
        paintDeviceCards(root)
        return root
    }

    /** 自动拉起行渲染：开关与副文案跟随守护真相；开启时服务卡隐藏启停按钮（由 addCard 判定）。还没读到真相时开关禁用+呼吸动画，绝不谎称"关"。 */
    private fun paintAutoRelaunch() {
        val on = autoRelaunch
        val sw = autoRelaunchSwitch
        if (on == null) {
            sw?.isEnabled = false
            sw?.contentDescription = "保活状态读取中"
            sw?.startAnimation(android.view.animation.AnimationUtils.loadAnimation(this, R.anim.skeleton_pulse))
            autoRelaunchDetail?.text = "读取守护保活状态…"
            return
        }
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
                metrics = d.optJSONObject("metrics")?.let { m -> listOf("CPU ${m.opt("cpuPercent").takeIf { it != JSONObject.NULL }?.toString() ?: "不可用"}", "温度 ${m.opt("temperatureC").takeIf { it != JSONObject.NULL }?.toString() ?: "不可用"}", "内存 ${m.opt("memoryPercent").takeIf { it != JSONObject.NULL }?.toString() ?: "不可用"}", "电量 ${m.opt("batteryPercent").takeIf { it != JSONObject.NULL }?.toString() ?: "不可用"}").joinToString(" · ") }.orEmpty().ifBlank { "CPU 不可用 · 温度 不可用 · 内存 不可用 · 电量 不可用" },
                statusText = d.optString("statusText").ifBlank { old?.statusText ?: "" },
                hint = d.optString("hint").ifBlank { old?.hint ?: "" }
            )
        }
        if (next.isEmpty()) return
        deviceStates = next
        next.forEach { renderDeviceCard(root, it) }
    }
    /** 切到服务页：从覆盖页退出，必要时真实滚动过去（onPageSelected 会刷新数据）。 */
    private fun showServices() = goTab(0)
    private fun paintTabs(active: String) {
        // 底部导航通栏常驻（草稿）：额度/行情/子页面点亮归属 Tab，不再隐藏 dock
        tabsBar.visibility = View.VISIBLE
        for ((v, on) in listOf(
            tabServices to (active == "services" || active == "logs" || active == "tunnel" || active == "mac_processes"),
            tabFiles to (active == "files"),
            tabSchedule to (active == "schedule"),
            tabQuota to (active == "quota" || active == "tokenhub_quota"),
            tabBottom to (active == "bottom"))) {
            v.setBackgroundResource(0)
            v.findViewById<ImageView>(R.id.dock_icon).setColorFilter(getColor(if (on) R.color.accent else R.color.muted))
            v.findViewById<TextView>(R.id.dock_label).setTextColor(getColor(if (on) R.color.accent else R.color.muted))
        }
    }
    private fun refresh() { if (list.childCount == 0) servicesLoading.visibility = View.VISIBLE; message.text = "正在同步服务状态…"; message.setTextColor(getColor(R.color.muted)); message.visibility = View.VISIBLE; request("GET", "/status") { body, error -> runOnUiThread {
        servicesLoading.visibility = View.GONE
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
            if (snapshot.has("autoRelaunch")) autoRelaunch = snapshot.optBoolean("autoRelaunch") else autoRelaunch = autoRelaunch ?: false
            paintAutoRelaunch()
            paintDaemonCard(snapshot)
            // 设备组（繁忙开关）跟 /status 同步重画：busy/self 全按守护判定
            snapshot.optJSONArray("devices")?.let { applyDeviceCards(message.rootView, it) }
            fixed.forEach { (id,name,port) -> val s=services.optJSONObject(id); if(s?.optBoolean("running")==true) running++; if(s?.optBoolean("healthy")!=true) bad++; if (id != "tunnel") addCard(id,name,port,s) }
            val t=services.optJSONObject("tool-service"); if(t?.optBoolean("running")==true) running++; if(t?.optBoolean("healthy")!=true) bad++
            // 「最近检查」摘要挪到页眉 kicker；守护本体单独成卡（回包成功即运行中），计数含它
            message.rootView.findViewById<TextView>(R.id.daemon_kicker)?.text="最近检查：刚刚 · ${running+1}/${fixed.size+2} 个服务运行中" + if (bad>0) " · $bad 个需关注" else ""
            message.visibility = View.GONE
            loadTunnelEntry()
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

    /** 服务卡列数：手机单列；平板按宽度自适应，每列至少 230dp，最宽 4 列封顶。 */
    private fun serviceColumns(): Int {
        val widthDp = resources.displayMetrics.widthPixels / resources.displayMetrics.density
        return if (widthDp >= 600) (widthDp / 230).toInt().coerceIn(1, 4) else 1
    }

    /** 守护本体卡：只读展示（版本/pid）+ 点进其控制日志；不提供启停——守护生命周期归 launchd。 */
    private fun paintDaemonCard(snap: JSONObject) {
        val slot = daemonSlot ?: return
        slot.removeAllViews()
        val v = LayoutInflater.from(this).inflate(R.layout.service_card, slot, false)
        val pid = snap.optJSONObject("control")?.optInt("pid") ?: 0
        v.findViewById<TextView>(R.id.service_name).text = "守护 · ${snap.optString("service", "dsh-gateway")}"
        v.findViewById<TextView>(R.id.service_tag).text = "8888"
        v.findViewById<TextView>(R.id.service_detail).text = "v${snap.optString("version", "?")} · pid $pid · launchd 常驻"
        val pill = v.findViewById<TextView>(R.id.service_status)
        pill.text = "运行中"; pill.setTextColor(getColor(R.color.green)); pill.setBackgroundResource(R.drawable.pill_soft_green)
        v.also { pressScale(it) }.setOnClickListener { showLogs("daemon", "守护程序", 8888, true) }
        v.findViewById<Switch>(R.id.sw_power).visibility = View.GONE   // 守护生命周期归 launchd，不给启停开关
        v.layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
            .apply { setMargins(dp(5), 0, dp(5), dp(8)) }
        slot.addView(v)
    }

    private fun addCard(id:String,name:String,port:Int,s:JSONObject?) {
        val running=s?.optBoolean("running")==true
        val detail=listOfNotNull(s?.optString("process","")?.takeIf{it.isNotBlank()}, s?.optString("lifecycle","")?.takeIf{it.isNotBlank()}).joinToString(" · ").ifEmpty { "内置服 · 守护自有" }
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
        pill.text=if(running)"运行中" else "已停止"
        pill.setTextColor(getColor(if(running)R.color.green else R.color.red))
        pill.setBackgroundResource(if(running)R.drawable.pill_soft_green else R.drawable.pill_soft_red)
        // 整卡可点=进该服务日志（替代原「日志」按钮），按压反馈与设备行一致
        v.also{ pressScale(it) }.setOnClickListener{ showLogs(id,name,port,running) }
        // 操作换成开关：开=运行中、关=已停止。保活开着时手动停会被守护 409 拒绝，所以只在确认保活关闭时才给开关
        val swPower = v.findViewById<Switch>(R.id.sw_power)
        swPower.visibility = if (autoRelaunch == false) View.VISIBLE else View.GONE
        swPower.isChecked = running
        swPower.contentDescription = if (running) "停止 $name" else "启动 $name"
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
        val list = root.findViewById<LinearLayout>(R.id.mac_process_list)
        val count = root.findViewById<TextView>(R.id.mac_process_count)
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
            count.text = if (mode == "apps") "${apps.size} 个程序 · 第三方挂起在前" else "${procs.size} 个进程 · 按占用率降序"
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
                }; list.addView(row)
            }
        }
        fun load() {
            request("GET", "/api/v1/mac/processes") { body, error -> runOnUiThread {
                if (error != null || body == null) { count.text = "读取失败"; list.removeAllViews(); return@runOnUiThread }
                val data = JSONObject(body)
                apps = (data.optJSONArray("apps") ?: JSONArray()).let { (0 until it.length()).map { i -> it.getJSONObject(i) } }
                procs = (data.optJSONArray("processes") ?: JSONArray()).let { a -> (0 until a.length()).map { i -> a.getJSONObject(i) } }.sortedByDescending { it.optDouble("usagePercent", 0.0) }
                render()
            } }
        }
        reload = { load() }
        tabApps.setOnClickListener { if (mode != "apps") { mode = "apps"; paintTab(); render() } }
        tabProcs.setOnClickListener { if (mode != "procs") { mode = "procs"; paintTab(); render() } }
        paintTab()
        root.findViewById<View>(R.id.mac_process_back).setOnClickListener { showServices(); refresh() }
        root.findViewById<View>(R.id.mac_process_refresh).setOnClickListener { load() }
        pageName = "mac_processes"; mount(root); load()
    }

    private fun showLogs(id:String,name:String,port:Int,running:Boolean) {
        val root=LayoutInflater.from(this).inflate(R.layout.page_logs,null)
        root.findViewById<TextView>(R.id.log_title).text=name; root.findViewById<TextView>(R.id.log_sub).text="$port · 实时流 · 新行自动进入"; root.tag=port
        paintStatePill(root.findViewById(R.id.log_state), running, if(running)"运行中" else "已停止"); loadServiceState(root, id)
        root.findViewById<View>(R.id.back).also{pressScale(it)}.setOnClickListener{showServices()}
        val updateButton = root.findViewById<Button>(R.id.log_update)
         val updateState = root.findViewById<TextView>(R.id.log_update_state)
         if (id == "harness") {
             updateButton.visibility = View.VISIBLE
             updateButton.also { pressScale(it) }.setOnClickListener {
                 updateButton.buttonLoading(true); updateState.visibility = View.VISIBLE; updateState.text = "正在更新 Harness，等待安装与重启确认…"
                 request("POST", "/v1/dsh", "{}") { body, error -> runOnUiThread {
                     updateButton.buttonLoading(false)
                     if (error != null) { updateState.text = "更新失败：$error"; updateState.setTextColor(getColor(R.color.red)); return@runOnUiThread }
                     val result = try { JSONObject(body ?: "") } catch (_: Exception) { JSONObject() }
                     val data = result.optJSONObject("data") ?: result
                     val after = data.optString("after", "")
                     updateState.text = if (data.optBoolean("changed", false)) "更新完成 · 当前版本 $after" else "已是最新版本 · 当前版本 ${after.ifBlank { data.optString("version", "未知") }}"
                     updateState.setTextColor(getColor(R.color.green)); loadServiceState(root, id)
                 }}
             }
         } else updateButton.visibility = View.GONE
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
        fun load(old:Boolean){if(loading||(old&&!earlier))return;loading=true;val logLoad=root.findViewById<View>(R.id.log_loading);if(before==Int.MAX_VALUE)logLoad.visibility=View.VISIBLE;val c=if(before==Int.MAX_VALUE)"" else "&before=$before";request("GET","/api/v1/logs?port=$port&limit=20$c"){body,error->runOnUiThread{loading=false;logLoad.visibility=View.GONE;if(error!=null){logs.addView(logRow("日志加载失败：$error",null,port,-1),0);return@runOnUiThread};try{val d=JSONObject(body!!);val a=d.optJSONArray("lines")?:JSONArray();val det=d.optJSONArray("details");val h=logs.height;before=d.optInt("nextBefore",0);earlier=d.optBoolean("hasEarlier",false);for(i in a.length()-1 downTo 0){val detail=if(det!=null&&i<det.length())det.optJSONObject(i) else null;appendUnique(a.getString(i),detail,true)};if(!old)afterLayout{scroll.fullScroll(ScrollView.FOCUS_DOWN)}else afterLayout{scroll.scrollTo(0,(logs.height-h).coerceAtLeast(0))}}catch(e:Exception){logs.addView(logRow("日志解析失败：${e.message}",null,port,-1),0)}}}}
        paintTabs("services");scroll.setOnScrollChangeListener{_:View, _:Int,y:Int, _:Int, _:Int->if(y<60)load(true)};pageName="logs";mount(root);load(false);startLogStream(port){line,detail->runOnUiThread{if(pageName=="logs")liveAppend(line,detail)}}
    }

    // ---- 隧道配额页（v2 的 cover-tunnel）：独立整页浮层，dock 藏起；数据只来自 /api/v1/tunnel/overview，不编造 ----
    // ---- 额度页：pager 第 4 页（随 dock 真实滑动切换），不再当覆盖层挂载 ----
    private var quotaPage: View? = null

    private fun buildQuotaPage(): View {
        val root = LayoutInflater.from(this).inflate(R.layout.page_tokenhub_quota, null)
        // 刷新按钮与首次进页面同一入口：都由手机直连四家供应商，现场取、现场显示
        root.findViewById<View>(R.id.tokenhub_refresh).also { pressScale(it) }.setOnClickListener { loadQuotaInto(root) }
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

    /** 额度骨架卡：数据没回来前占位用，与真卡同外框，整卡挂呼吸动画（代码里挂动画）。 */
    private fun quotaSkeletonRow(): View = LayoutInflater.from(this).inflate(R.layout.view_quota_skeleton, null)

    /** 骨架动画跟随占位 View 的生命周期；换成真实卡前必须清掉，避免旧请求/旧页面留下呼吸动画。 */
    private fun clearQuotaSkeletons(list: ViewGroup) {
        for (i in 0 until list.childCount) {
            list.getChildAt(i).clearAnimation()
            list.getChildAt(i).alpha = 1f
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
    // 四家供应商的密钥与元衡网页账号：首次进额度页向守护取一次，只留在内存，
    // 之后每一发读取都由手机自己直连供应商——守护不再有额度缓存，也没有任何定时预取。
    @Volatile private var quotaCreds: JSONObject? = null

    /** 额度页唯一取数入口：进页面第一帧打一次、点刷新再打一次，不轮询、不读缓存。 */
    private fun loadQuotaInto(root: View) {
        if (quotaLoading) return          // 直连最慢要 20 多秒，连点只会叠请求，不放行
        val list = root.findViewById<LinearLayout>(R.id.tokenhub_list)
        val msg = root.findViewById<TextView>(R.id.tokenhub_message)
        val refresh = root.findViewById<View>(R.id.tokenhub_refresh)
        val serial = ++quotaLoadSerial
        quotaLoading = true
        spinContinuous(refresh, true)
        msg.text = "正在直连四家供应商读取额度…"
        // 先上四张呼吸骨架（与四家一一对应），数据没回之前不下任何结论
        clearQuotaSkeletons(list)
        list.removeAllViews()
        for (i in 0 until 4) {
            val s = quotaSkeletonRow()
            s.startAnimation(android.view.animation.AnimationUtils.loadAnimation(this, R.anim.skeleton_pulse))
            list.addView(s)
        }
        val show: (JSONObject?, String?) -> Unit = { d, error -> runOnUiThread {
            quotaLoading = false
            spinContinuous(refresh, false)
            if (serial != quotaLoadSerial) return@runOnUiThread   // 只认最后一发，旧回包不许盖新页面
            clearQuotaSkeletons(list)
            list.removeAllViews()
            if (d == null) { msg.text = error ?: "四家额度获取失败"; return@runOnUiThread }
            renderQuotaProviders(root, list, msg, d)
        } }
        val goDirect = { QuotaDirect.fetchAll(quotaCreds ?: JSONObject()) { d -> show(d, null) } }
        val credsFailed: (String) -> Unit = { why -> runOnUiThread {
            quotaLoading = false
            spinContinuous(refresh, false)
            if (serial != quotaLoadSerial) return@runOnUiThread
            clearQuotaSkeletons(list)
            list.removeAllViews()
            msg.text = why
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
        request("POST", "/api/v1/harness/models/toggle", JSONObject().put("provider", provider).put("model", modelId).put("enabled", enabled).toString()) { _, err -> runOnUiThread {
            toggle.isEnabled = true
            if (err != null) {
                toggle.setOnCheckedChangeListener(null)
                toggle.isChecked = !enabled
                toggle.setOnCheckedChangeListener { _, value -> toggleHarnessModel(provider, modelId, toggle, value) }
                Toast.makeText(this, "模型开关未保存：$err", Toast.LENGTH_SHORT).show()
            }
        } }
    }

    private fun showHarnessModelsDialog(provider: String, providerName: String) {
        val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(20), dp(4), dp(20), dp(8)) }
        val loading = TextView(this).apply { text = "正在读取供应商全部模型…"; setTextColor(getColor(R.color.muted_dim)); textSize = 12f; setPadding(0, dp(10), 0, dp(10)) }
        box.addView(loading)
        val dialog = AlertDialog.Builder(this).setTitle("$providerName · 模型").setView(box).setNegativeButton("关闭", null).create()
        dialog.setOnShowListener { loadHarnessModelsForProvider(provider, box, dialog, loading) }
        dialog.show()
    }

    private fun loadHarnessModelsForProvider(provider: String, box: LinearLayout, dialog: Dialog? = null, loading: TextView? = null) {
        box.removeAllViews()
        loading?.let { box.addView(it) }
        val harnessProvider = harnessProviderId(provider)
        request("GET", "/api/v1/harness/models") { body, error -> runOnUiThread {
            if (error != null || body == null || dialog?.isShowing == false) return@runOnUiThread
            try {
                loading?.let { box.removeView(it) }
                val groups = JSONObject(body).optJSONArray("providers") ?: return@runOnUiThread
                for (i in 0 until groups.length()) {
                    val group = groups.getJSONObject(i)
                    if (group.optString("id") != harnessProvider) continue
                    val models = group.optJSONArray("models") ?: return@runOnUiThread
                    val title = TextView(this).apply { text = "供应商全部模型 · ${models.length()} 个"; setTextColor(getColor(R.color.muted)); textSize = 11f }
                    box.addView(title)
                    for (j in 0 until models.length()) {
                        val item = models.getJSONObject(j)
                        val line = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = android.view.Gravity.CENTER_VERTICAL; setPadding(0, dp(4), 0, dp(4)) }
                        val label = TextView(this).apply { text = item.optString("name", item.optString("id")); setTextColor(getColor(R.color.fg_soft)); textSize = 12f; layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f) }
                        val toggle = Switch(this).apply { isChecked = item.optBoolean("enabled", true); text = ""; scaleX = .8f; scaleY = .8f; contentDescription = "启用模型 ${item.optString("name", item.optString("id"))}" }
                        toggle.setOnCheckedChangeListener { _, checked -> toggleHarnessModel(harnessProvider, item.optString("id"), toggle, checked) }
                        line.addView(label); line.addView(toggle); box.addView(line)
                    }
                }
            } catch (_: Exception) { }
        } }
    }

    /** 四家结果渲染：字段口径与守护旧回包完全一致，只是数据源换成手机直连，这段不用动。 */
    private fun renderQuotaProviders(root: View, list: LinearLayout, msg: TextView, d: JSONObject) {
        try {
            val rawProviders = d.optJSONArray("providers") ?: JSONArray(); val providers = (0 until rawProviders.length()).map { rawProviders.getJSONObject(it) }.sortedWith(compareBy<JSONObject> { when (it.optString("id")) { "tokenhub" -> 0; "bai" -> 1; "meta" -> 2; "deepseek" -> 3; else -> 4 } }.thenBy { it.optString("id") }); msg.text = quotaStampText(d.optString("updatedAt"), d.optString("message"), providers.size)
                fun fmt(n: Long): String = java.text.DecimalFormat("#,###").format(n)
                for (p in providers) {
                    val id = p.optString("id"); val ok = p.optBoolean("ok")
                    val row = LayoutInflater.from(this).inflate(R.layout.tokenhub_quota_row, list, false)
                    row.findViewById<TextView>(R.id.quota_name).text = p.optString("name", id)
                    val pill = row.findViewById<TextView>(R.id.quota_pill)
                    // 三态：正常 / 未代理（该家手机直连不到，要经 Mac 代理而代理没开）/ 不可用（真失败）
                    val unproxied = !ok && p.optBoolean("proxyUnavailable")
                    pill.text = if (ok) "正常" else if (unproxied) "未代理" else "不可用"
                    pill.setTextColor(getColor(if (ok) R.color.green else if (unproxied) R.color.amber else R.color.red))
                    pill.setBackgroundResource(if (ok) R.drawable.pill_soft_green else if (unproxied) R.drawable.pill_soft_gold else R.drawable.pill_soft_red)
                    val model = row.findViewById<TextView>(R.id.quota_model); val numbers = row.findViewById<TextView>(R.id.quota_numbers); val expire = row.findViewById<TextView>(R.id.quota_expire); val balance = row.findViewById<View>(R.id.quota_balance_block); val token = row.findViewById<View>(R.id.quota_token_block); val tokenExpire = row.findViewById<TextView>(R.id.quota_token_expire)
                    row.findViewById<TextView>(R.id.quota_models_entry).setOnClickListener { showHarnessModelsDialog(id, p.optString("name", id)) }
                    if (id == "deepseek") { balance.visibility=View.VISIBLE; token.visibility=View.GONE; val x=p.optJSONArray("balance")?.optJSONObject(0); model.text="官方余额 · 可用 ${p.optBoolean("available")}"; numbers.text="余额 ¥${x?.optString("total_balance","--") ?: "--"}"; expire.text="充值 ${x?.optString("topped_up_balance","--") ?: "--"} · 赠送 ${x?.optString("granted_balance","--") ?: "--"}" }
                    else if (id == "meta") { balance.visibility=View.VISIBLE; token.visibility=View.GONE; model.text="控制台余额"; if(ok && p.has("quota") && !p.isNull("quota")){val q=p.optLong("quota");numbers.text="¥${String.format("%.2f",p.optDouble("cny",0.0))}";expire.text="${fmt(q)} 点 · 调用 ${fmt(p.optLong("requestCount"))} 次"}else{numbers.text="--";expire.text=p.optString("message","余额读取失败")}
                        // 右上角签到胶囊（与隧道页同规格）：守护每天 0 点自动签到，这里只留手动补签
                        // 三档：今日已签到（绿·不可点）/ 签到（琥珀·可点补签）/ 签到已关闭（灰·站点侧关了，不可点）
                        // 守护没给 checkin 字段 = 状态没读到，一律隐藏；未知不冒充关闭
                        val ck=row.findViewById<TextView>(R.id.quota_checkin); val ci=p.optJSONObject("checkin")
                        if(ci!=null&&ci.optBoolean("enabled")){ck.visibility=View.VISIBLE
                            if(ci.optBoolean("checkedInToday")){ck.text="今日已签到";ck.setTextColor(getColor(R.color.green));ck.setBackgroundResource(R.drawable.pill_soft_green);ck.isClickable=false;ck.setOnClickListener(null)}
                            else{ck.text="签到";ck.setTextColor(getColor(R.color.amber));ck.setBackgroundResource(R.drawable.pill_soft_gold);ck.isClickable=true;ck.also{pressScale(it)};ck.setOnClickListener{v->val btn=v as TextView;btn.buttonLoading(true);request("POST","/api/v1/providers/meta/checkin","{}"){body,err->runOnUiThread{btn.buttonLoading(false);if(err!=null&&body==null){Toast.makeText(this,"元衡签到失败：$err",Toast.LENGTH_SHORT).show()}else{try{val o=JSONObject(body?:"");Toast.makeText(this,"元衡签到：${o.optString("message","完成")}",Toast.LENGTH_SHORT).show()}catch(e:Exception){};loadQuotaInto(root)}}}}}
                        }else if(ci!=null){ck.visibility=View.VISIBLE;ck.text="签到已关闭";ck.setTextColor(getColor(R.color.muted));ck.setBackgroundResource(R.drawable.pill_soft_muted);ck.isClickable=false;ck.setOnClickListener(null)
                        }else ck.visibility=View.GONE }
                    else if (id == "bai") { balance.visibility=View.VISIBLE; token.visibility=View.GONE; model.text="剩余额度 · 人民币"; if(ok && p.has("credits") && !p.isNull("credits")){val c=p.optLong("credits"); val rmb = c / 1_500_000.0 * 7.51; numbers.text="¥${String.format("%.2f", rmb)}"; expire.text="充值 $10 · 实付 ¥75.10 · ${fmt(c)} Credits · ${if(p.optString("activeStatus","active")=="active")"Key 正常" else "状态 "+p.optString("activeStatus","未知")}"}else{numbers.text="--";expire.text=p.optString("message","余额读取失败")} }
                    else { balance.visibility=View.GONE; token.visibility=View.VISIBLE; val a=p.optJSONArray("packages"); val r=row.findViewById<TextView>(R.id.quota_remaining); val ratio=row.findViewById<TextView>(R.id.quota_ratio); val bar=row.findViewById<ProgressBar>(R.id.quota_total_bar); val usedV=row.findViewById<TextView>(R.id.quota_total_used); val limitV=row.findViewById<TextView>(R.id.quota_total_limit); val wv=row.findViewById<TextView>(R.id.quota_week_value); val wb=row.findViewById<ProgressBar>(R.id.quota_week_bar); val pkg=if(ok&&a!=null)(0 until a.length()).map{a.getJSONObject(it)}.firstOrNull{it.optString("status")=="active"}else null; model.text=if(pkg==null)"套餐额度" else ((pkg.optString("plan_display_name").ifBlank{pkg.optJSONArray("supported_models")?.optString(0)?:""}).ifBlank{"套餐"}+" · 请求额度"); if(pkg!=null){val total=pkg.optLong("total_quota").coerceAtLeast(0);val left=pkg.optLong("remaining_quota").coerceIn(0,total);val used=total-left;val wl=maxOf(pkg.optLong("weekly_limit"),pkg.optLong("wall_week_limit"));val wu=if(pkg.has("used_weekly"))pkg.optLong("used_weekly")else pkg.optLong("used_week");r.text=fmt(left);ratio.text=if(total>0)"${String.format("%.1f",left*100.0/total)}% 剩余" else "--";bar.progress=if(total>0)(used*100/total).toInt().coerceIn(0,100)else 0;usedV.text="已用 ${fmt(used)}";limitV.text="总额 ${fmt(total)}";if(wl>0){wv.text="${fmt(wu.coerceIn(0,wl))} / ${fmt(wl)}";wb.progress=(wu*100/wl).toInt().coerceIn(0,100)}else{wv.text="暂无上限";wb.progress=0};tokenExpire.text="周额度 ${pkg.optLong("weekly_reset_after_hours")} 小时后重置 · 到期 ${pkg.optString("absolute_expire_at","--").take(10)}"}else{r.text="--";ratio.text="暂无有效套餐";tokenExpire.text=p.optString("message","额度读取失败")} }
                    list.addView(row)
                }
        } catch (e: Exception) { msg.text = "额度数据解析失败：${e.message}" }
    }


    private fun showTunnel() {
        val root=LayoutInflater.from(this).inflate(R.layout.page_tunnel,null)
        root.findViewById<View>(R.id.tunnel_back).also{pressScale(it)}.setOnClickListener{showServices()}
        root.findViewById<View>(R.id.tunnel_refresh).also{pressScale(it)}.setOnClickListener{v->spin(v);loadTunnel(root)}
        paintTabs("services"); pageName="tunnel"; mount(root)
        loadTunnel(root)
    }

    // ---- 行情页：自选存守护侧 SQLite（/api/v1/lowxi/stocks 增删查），实时行情/量能分析抓 /v1/market ----
    private val lowxiNames = HashMap<String, String>()  // symbol → 名称（quote 回包缓存，列表回显用）

    // ---- 行情页：pager 第 5 页（随 dock 真实滑动切换） ----
    private var bottomPage: View? = null

    private fun buildBottomPage(): View {
        val root = LayoutInflater.from(this).inflate(R.layout.page_bottom, null)
        val symbolIn = root.findViewById<EditText>(R.id.bottom_symbol)
        val error = root.findViewById<TextView>(R.id.bottom_error)
        val result = root.findViewById<LinearLayout>(R.id.bottom_result)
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
        bottomPage = root
        loadLowxiInto(root)  // 首次创建即查列表
        return root
    }

    private fun loadLowxiInto(root: View) {
        val loading = root.findViewById<View>(R.id.bottom_loading)
        val result = root.findViewById<LinearLayout>(R.id.bottom_result)
        val error = root.findViewById<TextView>(R.id.bottom_error)
        // 进场即查列表（先给加载态不白屏）；每次进场重查，接口快照即时反映，无手动刷新
        loading.visibility = View.VISIBLE; error.text = ""
        request("GET", "/api/v1/lowxi/stocks") { body, err -> runOnUiThread {
            loading.visibility = View.GONE
            if (err != null && body == null) { error.text = "自选加载失败：$err"; return@runOnUiThread }
            try { paintLowxiList(result, error, JSONObject(body ?: "").optJSONArray("stocks") ?: JSONArray()) }
            catch (e: Exception) { error.text = "返回解析失败：${e.message}" }
        } }
    }

    private fun paintLowxiList(result: LinearLayout, error: TextView, stocks: JSONArray) {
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
                        paintLowxiList(result, error, o.optJSONArray("stocks") ?: JSONArray())  // 回包快照就地刷新
                    } catch (e: Exception) { error.text = "返回解析失败：${e.message}" }
                } }
            }
            result.addView(row)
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
                 row.findViewById<TextView>(R.id.lowxi_pct).text = pctTxt
                 row.findViewById<TextView>(R.id.lowxi_open).text = "开 ${String.format("%.2f", rt.optDouble("open"))}"
                 row.findViewById<TextView>(R.id.lowxi_preclose).text = "昨 ${String.format("%.2f", rt.optDouble("preClose"))}"
                 row.findViewById<TextView>(R.id.lowxi_high).text = "高 ${String.format("%.2f", rt.optDouble("high"))}"
                 row.findViewById<TextView>(R.id.lowxi_low).text = "低 ${String.format("%.2f", rt.optDouble("low"))}"
            } catch (e: Exception) { row.findViewById<TextView>(R.id.lowxi_price).text = "行情解析失败" }
        } }
        row.findViewById<Button>(R.id.lowxi_analyze).also { pressScale(it) }.setOnClickListener { v ->
            val abtn = v as Button
            abtn.buttonLoading(true)
            analysis.removeAllViews()
            val pending = line(analysis, "正在刷新行情并计算分析…", R.color.muted, 12f, padTop = 4)
            request("GET", "/v1/market?kind=quote&symbol=$sym&intraday=true") { quoteBody, quoteErr -> runOnUiThread {
                if (quoteErr == null && quoteBody != null) updateLowxiQuote(row, sym, quoteBody)
                request("GET", "/v1/market?kind=lowxi-analysis&symbol=$sym") { body, err -> runOnUiThread {
                    abtn.buttonLoading(false)
                    if (quoteErr != null && quoteBody == null) { pending.text = "行情刷新失败：$quoteErr"; return@runOnUiThread }
                    if (err != null && body == null) { pending.text = "分析失败：$err"; return@runOnUiThread }
                    try {
                        val top = JSONObject(body ?: "")
                        val d = top.optJSONObject("data")?.takeIf { it.has("verdict") } ?: top
                        val de = d.optJSONObject("error")
                        if (de != null) { pending.text = de.optString("message", "分析失败"); return@runOnUiThread }
                        paintLowxiAnalysis(d, analysis)
                        abtn.text = "刷新分析"
                    } catch (e: Exception) { pending.text = "分析解析失败：${e.message}" }
                } }
            } }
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
            row.findViewById<TextView>(R.id.lowxi_pct).text = pctTxt
            row.findViewById<TextView>(R.id.lowxi_open).text = "开 ${String.format("%.2f", rt.optDouble("open"))}"
            row.findViewById<TextView>(R.id.lowxi_preclose).text = "昨 ${String.format("%.2f", rt.optDouble("preClose"))}"
            row.findViewById<TextView>(R.id.lowxi_high).text = "高 ${String.format("%.2f", rt.optDouble("high"))}"
            row.findViewById<TextView>(R.id.lowxi_low).text = "低 ${String.format("%.2f", rt.optDouble("low"))}"
        }.onFailure { row.findViewById<TextView>(R.id.lowxi_price).text = "行情解析失败" }
    }

    /** 量能分析结果渲染：结论 + 分时依据 + 日线背景；现价只在上方行情区展示。 */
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
        val intra = d.optJSONObject("intraday")
        if (intra != null) {
            val sl = intra.optJSONObject("sessionLow")
            line(box, "分时依据 · 均价偏离 ${String.format("%+.2f", intra.optDouble("priceVsVwapPct"))}%", R.color.fg_soft, 11.5f, mono = true)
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
            line(box, "日线背景 · ${daily.optString("trendText")} · 量能$vsState ${vs?.optDouble("ratio") ?: "--"}× · MACD $mcText",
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
                line(box, "盘口细节 · ${details.optString(i)}", R.color.muted, 10.5f, mono = true, padTop = 6)
        }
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
        leftV.text="延迟 测试中…"; leftV.isEnabled=false
        request("GET","/api/v1/tunnel/overview"){body,error->runOnUiThread{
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
            val arr=d.optJSONArray("tunnels")
            if(arr!=null)for(i in 0 until arr.length()){val o=arr.optJSONObject(i)?:continue
                val row=LayoutInflater.from(this).inflate(R.layout.view_tunnel_row,list,false)
                val status=o.optString("status","状态未知")
                val okRun=status=="运行中"&&o.optBoolean("active")
                row.findViewById<TextView>(R.id.tunnel_name).text=o.optString("name")
                row.findViewById<TextView>(R.id.tunnel_port).text="远端 :${o.optInt("remotePort")}"
                val st=row.findViewById<TextView>(R.id.tunnel_status)
                st.text=if(okRun)"在线" else if(status=="已断开")"离线" else if(status=="未知"||status=="状态未知")"未知" else if(status.length>4)status.take(3)+"…" else status
                st.setTextColor(getColor(if(okRun)R.color.green else if(status=="未知"||status=="状态未知")R.color.muted else R.color.red))
                st.setBackgroundResource(if(okRun)R.drawable.pill_soft_green else if(status=="未知"||status=="状态未知")R.drawable.tag_chip else R.drawable.pill_soft_red)
                row.alpha=0f;row.animate().alpha(1f).setStartDelay(i*40L).setDuration(200).start()
                list.addView(row)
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

    // ---- 定时任务页：pager 第 3 页。清单来自守护 GET /api/v1/schedule/tasks（只读本地排班与运行记录，秒回）；
    // 点整张任务卡弹运行流水（GET /api/v1/schedule/tasks/{id}）。管理四件事——开关（点开关本身）、
    // 改时刻、立即运行、删除（删除=从排班里摘掉并且这条不再出现在列表里；任务本体仍归守护代码，要找回只能走守护侧 restore 接口）。 ----
    private var schedulePage: View? = null
    private val scheduleBusy = java.util.concurrent.ConcurrentHashMap<String, Boolean>()  // "id:动作" 在飞，防同任务重复点

    private fun buildSchedulePage(): View {
        val root = LayoutInflater.from(this).inflate(R.layout.page_schedule, null)
        root.findViewById<View>(R.id.schedule_refresh).also { pressScale(it) }.setOnClickListener { spin(it); loadSchedule(root) }
        schedulePage = root
        loadSchedule(root)   // 建页即查：接口不碰上游，慢不了
        return root
    }

    /** 拉排班清单。首帧先挂骨架（与真卡同外框），拿到回包才换内容，绝不提前下"没有任务"的结论。 */
    private fun loadSchedule(root: View) {
        val loading = root.findViewById<View>(R.id.schedule_loading)
        val list = root.findViewById<LinearLayout>(R.id.schedule_list)
        val err = root.findViewById<TextView>(R.id.schedule_error)
        err.visibility = View.GONE; err.text = ""
        if (list.childCount == 0) {
            for (i in 0 until 5) list.addView(LayoutInflater.from(this).inflate(R.layout.view_quota_skeleton, list, false))
            loading.visibility = View.VISIBLE
        }
        request("GET", "/api/v1/schedule/tasks") { body, e -> runOnUiThread {
            loading.visibility = View.GONE
            if (e != null) {   // 清单读取失败：旧行留着比清空更稳，只在顶部说明这次没刷上
                err.text = "定时任务加载失败：$e"; err.visibility = View.VISIBLE; return@runOnUiThread
            }
            try {
                val tasks = JSONObject(body ?: "").optJSONArray("tasks") ?: JSONArray()
                list.removeAllViews()
                var live = 0
                for (i in 0 until tasks.length()) {
                    val t = tasks.optJSONObject(i) ?: continue
                    // 删掉的任务不再出现在这张列表里：清单接口仍返回它（守护侧要留档），App 只排 in-schedule 的
                    if (t.optBoolean("removed")) continue
                    list.addView(scheduleRow(t, list)); live++
                }
                if (live == 0) line(list, "守护里没有排班任务", R.color.muted, 12.5f, padTop = 8)
            } catch (ex: Exception) { err.text = "返回解析失败：${ex.message}"; err.visibility = View.VISIBLE }
        } }
    }

    /** 一任务一卡：开关、改时刻、立即运行、删除。清单只喂未删除的任务，这里不再分支判断已删除。 */
    private fun scheduleRow(t: JSONObject, list: LinearLayout): View {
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
    private var fileGrid = false  // false=列表排布（一行一项），true=图标排布（一行多格，平板默认）
    // v2 编辑操作栏：选中数>0 才滑入；fileSelectMode 由长按进入、清空选择退出
    private var fileSelectMode = false
    private val selectedPaths = LinkedHashSet<String>()
    private lateinit var fileEditBar: View
    private lateinit var fileList: ListView
    private lateinit var fileGridView: GridView
    private lateinit var fileModeToggleBtn: TextView
    private var fileRows = ArrayList<Row>()
    private lateinit var fileLoading: View
    private var pendingDirPath: String? = null  // 文件页视图未创建时到来的目录加载，就绪后补执行
    private var filesLoadedOnce = false         // 是否成功发起过目录加载（首次打开兜底用）
    private lateinit var fileSummary: TextView      // 左上角：当前多少项、藏了多少项（读取失败也写这里）
    private lateinit var filePathStrip: View        // 底部地址条整体（浮在列表上，列表和编辑栏要为它让位）
    private lateinit var filePathScroll: HorizontalScrollView
    private lateinit var filePathParts: LinearLayout  // 地址条：逐级可点的目录节点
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
        fileSummary = root.findViewById(R.id.file_summary)
        filePathStrip = root.findViewById(R.id.file_path_bar); filePathScroll = root.findViewById(R.id.file_path_scroll)
        filePathParts = root.findViewById(R.id.file_path_parts)
        enablePathDrag()
        // 底部地址条是浮在列表上的，给列表留出它自身高度的内边距，最后一行才不会被压住
        filePathStrip.addOnLayoutChangeListener { _, _, top, _, bottom, _, _, _, _ ->
            val h = bottom - top
            val inset = h + dp(6)
            if (fileList.paddingBottom != inset) fileList.setPadding(fileList.paddingLeft, fileList.paddingTop, fileList.paddingRight, inset)
            if (fileGridView.paddingBottom != inset) fileGridView.setPadding(dp(10), dp(10), dp(10), inset)
            // 编辑栏永远压在地址条上方，字号或换行把条撑高也不重叠
            if (::fileEditBar.isInitialized) {
                val lp = fileEditBar.layoutParams as FrameLayout.LayoutParams
                val m = dp(84) + h + dp(8)
                if (lp.bottomMargin != m) { lp.bottomMargin = m; fileEditBar.layoutParams = lp }
            }
            syncPathScroll()   // 宽度变化（转屏、分栏）后重算滚动边界
        }
        // 节点是动态加的，量出真实宽度后才能判断是否可拖，所以挂在容器自己的布局回调上
        filePathParts.addOnLayoutChangeListener { _, l, _, r, _, _, _, _, _ -> if (r - l > 0) syncPathScroll() }
        fileList = root.findViewById(R.id.file_list); rootsBar = root.findViewById(R.id.roots); fileLoading = root.findViewById(R.id.file_loading)
        fileGridView = root.findViewById(R.id.file_grid)
        fileModeToggleBtn = root.findViewById(R.id.file_mode_toggle)
        fileEditBar = root.findViewById(R.id.file_editbar)
        // 平板默认图标排布，手机默认列表排布；单按钮每次点击切换布局
        // 按设备最小宽度判断是否为平板，避免手机横屏时误切成网格导致首次看不到列表。
        fileGrid = resources.configuration.smallestScreenWidthDp >= 600
        val paintModeToggle: () -> Unit = {
            fileModeToggleBtn.text = if (fileGrid) "☷" else "⊞"
            fileModeToggleBtn.contentDescription = if (fileGrid) "切换到列表布局" else "切换到网格布局"
            fileModeToggleBtn.setTextColor(getColor(R.color.accent))
        }
        fileModeToggleBtn.setOnClickListener { fileGrid = !fileGrid; paintFileRows(); paintModeToggle() }
        paintModeToggle()
        fileGridView.setOnItemClickListener { _, _, pos, _ -> val r = fileRows[pos]; if (fileSelectMode) toggleSelect(r) else if (r.dir) loadDir(r.path) else openFile(r.path, r.name) }
        fileGridView.setOnItemLongClickListener { _, _, pos, _ -> enterSelectMode(fileRows[pos]); true }
        fileUp = root.findViewById(R.id.file_up)
        pressScale(fileUp)
        fileUp.setOnClickListener { fileParent?.let { loadDir(it) } }
        root.findViewById<TextView>(R.id.file_hidden).also { button ->
            pressScale(button)
            button.setOnClickListener {
                showHidden = !showHidden
                button.text = if (showHidden) "◉" else "○"
                button.contentDescription = if (showHidden) "隐藏隐藏文件" else "显示隐藏文件"
                button.setTextColor(getColor(if (showHidden) R.color.green else R.color.muted))
                loadDir(filePath)
            }
        }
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
        // reload 只在"已经在文件页"时才有意义；从别的页过来本身就是一次整页加载
        val reloadHere = reload && pager.currentItem == 1
        goTab(1)
        if (reloadHere) loadDir(filePath)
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

    /** 渲染前把文件页视图引用重绑到当前挂载的那一份：RecyclerView 重建页面后，旧引用会指向已下屏的实例。 */
    private fun rebindFilesToAttached() {
        val rv = pager.getChildAt(0) as? RecyclerView ?: return
        val v = rv.findViewHolderForAdapterPosition(1)?.itemView ?: return
        fileSummary = v.findViewById(R.id.file_summary)
        filePathStrip = v.findViewById(R.id.file_path_bar); filePathScroll = v.findViewById(R.id.file_path_scroll)
        filePathParts = v.findViewById(R.id.file_path_parts)
        fileList = v.findViewById(R.id.file_list); fileGridView = v.findViewById(R.id.file_grid)
        fileLoading = v.findViewById(R.id.file_loading); rootsBar = v.findViewById(R.id.roots)
        fileUp = v.findViewById(R.id.file_up); fileModeToggleBtn = v.findViewById(R.id.file_mode_toggle)
        fileEditBar = v.findViewById(R.id.file_editbar)
    }

    private fun loadDir(path: String) {
        if (!::fileSummary.isInitialized) { pendingDirPath = path; return }  // 首切到文件页时视图还没绑定，先挂起
        filesLoadedOnce = true
        fileSelectMode = false; selectedPaths.clear()  // 换目录即退出选择态，操作栏收回
        if (::fileEditBar.isInitialized) { fileEditBar.visibility = View.GONE }
        fileLoading.visibility = View.VISIBLE
        fileSummary.text = "正在读取…"
        fileSummary.setTextColor(getColor(R.color.muted))
        val query = if (path.isEmpty()) "" else "&path=" + enc(path)
        request("GET", "/api/v1/files?hidden=${if (showHidden) 1 else 0}$query") { body, error -> runOnUiThread {
            rebindFilesToAttached()  // 回调落地前重绑，列表数据不会刷进已下屏的旧页面
            fileLoading.visibility = View.GONE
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
        // 宽内容横向可滑：让页面自己的 viewport 生效，且不自动缩到屏宽（缩完就没有可滑距离了）
        web.settings.useWideViewPort = true
        web.settings.loadWithOverviewMode = false
        web.isHorizontalScrollBarEnabled = true
        web.webViewClient = WebViewClient()
        paintTabs("files")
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
        // 回前台先补一次 LAN 重探：人在家回到 Wi-Fi 时，下一次刷新就走局域网（隧道失败历史不再锁定路由）
        if (resolvedBase == tunnelBase) executor.execute { reprobeLan() }
        when (pageName) {
            "services" -> if (::message.isInitialized) refresh()
            "files" -> if (::fileSummary.isInitialized) loadDir(filePath)
            "schedule" -> schedulePage?.let { loadSchedule(it) }   // 回前台重读排班，「还有几小时」才不会被旧值糊住
            else -> {}
        }
    }

    override fun onDestroy(){stopLogStream();executor.shutdownNow();super.onDestroy()}
}
