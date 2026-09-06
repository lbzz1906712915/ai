package com.lbzz.harness

import android.annotation.SuppressLint
import android.Manifest
import android.app.Dialog
import android.app.NotificationChannel
import android.app.NotificationManager
import android.media.AudioAttributes
import android.media.RingtoneManager
import android.os.Build
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.PowerManager
import android.provider.Settings
import android.graphics.Color
import android.util.Log
import android.graphics.Paint
import android.graphics.drawable.ColorDrawable
import android.graphics.drawable.GradientDrawable
import android.os.Bundle
import org.json.JSONObject
import android.view.Gravity
import android.widget.Toast
import android.view.View
import android.view.ViewGroup
import android.view.Window
import android.view.WindowManager
import android.webkit.JavascriptInterface
import android.webkit.JsPromptResult
import android.webkit.JsResult
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.PopupWindow
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.activity.OnBackPressedCallback
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.splashscreen.SplashScreen.Companion.installSplashScreen
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors

/**
 * 薄壳：直接承载 Harness 自带页面。
 *
 * 布局采用第一版（最初正确）的方式：网页从状态栏下方开始，网页顶栏不被状态栏盖住。
 * 只在打开软件时读取一次 Harness 页面当前主题（<html> 上的 data-theme-mode），
 * 据此把最顶部（状态栏区域）设成对应颜色：深色=黑、浅色=白，图标深浅同步。
 */
class MainActivity : ComponentActivity() {
    companion object {
        private const val DISCOVERY_BOOTSTRAP_URL = "http://192.168.1.65:8888/.well-known/dsh.json?service=harness"
        private const val PUBLIC_DISCOVERY_URL = "http://8.137.213.214:16178/.well-known/dsh.json?service=harness"
        /** 兜底令牌：3080 每次启动随机重发，通常已失效；正常运行时以发现服务下发的 launchToken 为准。 */
        private const val FALLBACK_LAUNCH_TOKEN = "pka8xYYaa1uwYOB6nhTCNKx_9ydhqxSqIYZlBN6zVJg"
        private const val LAN_GATEWAY_URL = "http://192.168.1.65:3082/"
        private const val PUBLIC_GATEWAY_URL = "http://8.137.213.214:10585/"
        /** 发现服务不可达时的最后兜底路由。 */
        private val FALLBACK_ROUTES =
            listOf(LAN_GATEWAY_URL, "http://8.137.213.214:10585/?token=" + FALLBACK_LAUNCH_TOKEN)
        private const val LAN_PROBE_TIMEOUT_MS = 350
        private const val GATEWAY_TOKEN = "c81556a984498be1c394f50ccf3869c3c7e95b99adc60bed"
        /** 点击通知时携带的会话号，onCreate/onNewIntent 读取后交给 WebView 跳转。 */
        const val EXTRA_JUMP_SESSION = "com.lbzz.harness.extra.JUMP_SESSION"
    }

    private lateinit var webView: WebView
    private var hookJs: String? = null
    private lateinit var root: FrameLayout
    private var controlUiUrl: String? = null
    // 页面还没加载完就点通知时，跳转先存这里，onPageFinished 里消费。
    private var pendingJumpSession: String? = null
    private var gatewayRoutes: List<String> = emptyList()
    private var activeGatewayRouteIndex = -1
    private var gatewayFailoverInProgress = false
    /** 发现服务下发的 3080 当前 launchToken（每次 3080 重启更换）。 */
    private var currentLaunchToken: String? = null
    private val discoveryExecutor = Executors.newSingleThreadExecutor()
    private var initialResumeHandled = false
    private val delayedTasks = mutableListOf<Runnable>()
    private var rendererRecoveryScheduled = false

    @SuppressLint("SetJavaScriptEnabled")
    /** 只在本次 APP 冷启动首次进入前台时清理旧通知；普通切后台/回前台不能误删新提醒。 */
    override fun onResume() {
        super.onResume()
        if (!initialResumeHandled) {
            initialResumeHandled = true
            ShellNotify.resetOnOpen(this)
        }
    }

    /** 应用还活着时点通知：系统直接把新意图送进来，立刻跳。 */
    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        intent.getStringExtra(EXTRA_JUMP_SESSION)?.let { jumpToSession(it) }
    }

    /** 跳转由通知带来的会话：GUI 启动时读 localStorage 的 dsh.sessions.current，写进去再刷新即打开该会话。
     *  GUI 没有对外路由，切会话只能整页刷新，一刷新就闪一次加载态；所以先比对当前选中的会话——
     *  这个键由 GUI 在每次切换会话时实时写入（dsh-client-runtime 的 selection store），已经是它就什么都不做。 */
    private fun jumpToSession(id: String) {
        if (!Regex("^[A-Za-z0-9_-]{1,80}$").matches(id)) return
        webView.evaluateJavascript(
            """(function(){
                var id='$id';
                try{if(JSON.parse(localStorage.getItem('dsh.sessions.current')||'{}').sessionId===id)return;}catch(e){}
                try{localStorage.setItem('dsh.sessions.current',JSON.stringify({sessionId:id}));}catch(e){}
                location.reload();
            })();""",
            null,
        )
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        installSplashScreen()
        super.onCreate(savedInstanceState)
        WebView.setWebContentsDebuggingEnabled(BuildConfig.DEBUG)
        // 冷启动时点通知进来的跳转：等页面加载完在 onPageFinished 里执行。
        pendingJumpSession = intent?.getStringExtra(EXTRA_JUMP_SESSION)

        webView = WebView(this).apply {
            // WebView 首帧可能采用网页默认白色；页面完成前只显示黑色 root。
            visibility = View.INVISIBLE
            setBackgroundColor(Color.rgb(0, 0, 0))
            addJavascriptInterface(object {
                @JavascriptInterface
                fun onTopColor(red: Int, green: Int, blue: Int) {
                    runOnUiThread { applyTopColor(red, green, blue) }
                }

                /** 由网页的“上下文用量”圆环触发；认证只留在原生层。
                 *  参数为圆环在 WebView 视口中的 CSS 像素坐标与视口尺寸，用于把弹窗锚定在圆环上方。 */
                @JavascriptInterface
                fun openTokenHubUsage(ringLeft: Double, ringTop: Double, ringWidth: Double, ringHeight: Double, viewportW: Double, viewportH: Double) {
                    runOnUiThread {
                        showTokenHubUsage(
                            ringLeft.toFloat(), ringTop.toFloat(), ringWidth.toFloat(), ringHeight.toFloat(),
                            viewportW.toFloat(), viewportH.toFloat()
                        )
                    }
                }

                /** 页面点文件原本会让电脑执行 open；截下来改交守护程序 App 查看。 */
                @JavascriptInterface
                fun openPath(path: String) {
                    Log.d("HarnessOpen", "caught openPath: $path")
                    runOnUiThread { openInServiceManager(path) }
                }

                /** 网页盯到会话跑完（done）或等你回应（ask）时回调；带会话号供点击通知跳转。 */
                @JavascriptInterface
                fun notifyDone(kind: String, title: String, body: String, sessionId: String) {
                    runOnUiThread { ShellNotify.post(this@MainActivity, kind, title, body, sessionId) }
                }

                /** 网页报告当前在跑的会话数：大于 0 挂保活，回到 0 撤掉。 */
                @JavascriptInterface
                fun keepAlive(count: Int) {
                    runOnUiThread { ShellKeepAliveService.update(this@MainActivity, count) }
                }

                /** 会话又跑起来了：把轮次边界误报的那条「已完成」从计数里撤掉。 */
                @JavascriptInterface
                fun resumed(sessionId: String) {
                    runOnUiThread { ShellNotify.retractDone(this@MainActivity, sessionId) }
                }

                /** 注入脚本自报状态，便于在 logcat 里确认拦截是否生效。 */
                @JavascriptInterface
                fun report(msg: String) {
                    Log.d("HarnessOpen", "hook: $msg")
                }
            }, "HarnessHost")
            settings.apply {
                javaScriptEnabled = true
                domStorageEnabled = true
                databaseEnabled = true
                // 启动页会随守护程序重启重新生成插件版本号；不能复用 WebView 里旧的 index.html。
                // 否则旧启动页会继续请求已经不存在的插件地址，模型选择入口就会直接打不开。
                cacheMode = WebSettings.LOAD_NO_CACHE
                mediaPlaybackRequiresUserGesture = true
                allowFileAccess = false
                allowContentAccess = false
                mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
                // 关闭缩放控件 + 不支持双指/双击缩放手势
                builtInZoomControls = false
                setSupportZoom(false)
            }
            // 隐藏滚动条但不影响触摸滑动
            this.isVerticalScrollBarEnabled = false
            this.isHorizontalScrollBarEnabled = false
            scrollBarStyle = WebView.SCROLLBARS_OUTSIDE_OVERLAY
            // 长按放行给 WebView：允许选中文本和复制（输入框内容要能复制）
            this.setOnLongClickListener(null)
            this.isLongClickable = true
            // 关闭长按触觉反馈（轻微震动）
            this.isHapticFeedbackEnabled = false
            // 双指触摸（捏合缩放）直接拦截；单指滑动照常放行
            this.setOnTouchListener { _, event ->
                event.pointerCount > 1
            }
            webViewClient = object : WebViewClient() {
                override fun onPageStarted(view: WebView, url: String?, favicon: android.graphics.Bitmap?) {
                    Log.d("HarnessWeb", "page started: $url")
                    installShellHooks()
                    // 注入黑色兜底，页眉回调 800ms 前不再看到默认浅色面板闪烁
                    view.evaluateJavascript(
                        """(function(){
                            if(document.getElementById('harness-boot-bg'))return;
                            var st=document.createElement('style');
                            st.id='harness-boot-bg';
                            st.textContent='html,body{background:#000!important;}';
                            (document.head||document.documentElement).appendChild(st);
                        })();""",
                        null,
                    )
                }

                override fun onPageFinished(view: WebView, url: String?) {
                    Log.d("HarnessWeb", "page finished: $url")
                    // 黑色背景注入后再显示 WebView，避免网页浅色主题首帧闪出。
                    view.postDelayed({ view.visibility = View.VISIBLE }, 80)
                    // 覆盖 viewport meta 为不可缩放（双保险：WebView 设置 + 页面 meta）
                    view.evaluateJavascript(
                        """(function(){
                            var m=document.querySelector('meta[name="viewport"]');
                            if(m){
                                m.setAttribute('content','width=device-width, initial-scale=1.0, maximum-scale=1.0, minimum-scale=1.0, user-scalable=no');
                            } else {
                                var el=document.createElement('meta');
                                el.name='viewport';
                                el.content='width=device-width, initial-scale=1.0, maximum-scale=1.0, minimum-scale=1.0, user-scalable=no';
                                document.head.appendChild(el);
                            }
                            // 隐藏输入框左下角的设置按钮（齿轮图标）整个容器，不留占位；保留上下文用量环
                            // 模型名完整展示（不被省略号截断），位置仍左移
                            var st=document.createElement('style');
                            st.textContent='.chat-settings-popover-wrapper{display:none!important}'+
                              '.chat-controls__inline-select-label{white-space:nowrap;overflow:visible;text-overflow:clip;flex:none}'+
                              '.chat-controls__inline-select-trigger{overflow:visible;width:fit-content!important;max-width:none!important}'+
                              '.agent-chat__composer-controls .chat-controls__model,.chat-composer-model-control{width:fit-content!important;max-width:none!important}'+
                              '*{-webkit-tap-highlight-color:transparent!important}';
                            document.head.appendChild(st);
                        })();""",
                        null,
                    )
                    // 等 SPA 主题/顶栏渲染落定后再读一次实际顶色，只在打开时读一次。
                    webView.postDelayed({ readTopColor() }, 800)
                    // 自动登录：向登录门注入 token 并点击连接（幂等；已登录则无操作）。
                    webView.postDelayed({ injectAutoLogin() }, 400)
                    // Control UI 本身已内置完整简体中文；强制使用它，而非做不完整的逐词替换。
                    webView.postDelayed({ forceChineseLocale() }, 1100)
                    // 原网页的上下文用量弹层仅是本地 token 估算；改由壳 App 显示 TokenHub 实际额度。
                    webView.postDelayed({ installTokenHubUsageTrigger() }, 1250)
                    // Android 系统输入法（尤其中文语音转写）通过 WebView 走 composing 事件。
                    // 页面不能把 composing 期间的 Enter 当发送，否则首字提交后输入法会被打断。
                    webView.postDelayed({ installImeStabilityHooks() }, 300)
                    webView.postDelayed({ installShellHooks() }, 1500)
                    // 冷启动点通知攒下的跳转：页面就绪后写会话号并刷新一次。
                    pendingJumpSession?.let { target ->
                        pendingJumpSession = null
                        webView.postDelayed({ jumpToSession(target) }, 300)
                    }
                }

                // 不拦截页面内部导航：Control UI 是 SPA，拦截会把内部链接错误地交给外部浏览器。
                override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean = false

                @Suppress("DEPRECATION")
                override fun shouldOverrideUrlLoading(view: WebView, url: String): Boolean = false

                override fun onReceivedError(
                    view: WebView,
                    request: WebResourceRequest,
                    error: android.webkit.WebResourceError,
                ) {
                    Log.e("HarnessWeb", "resource error: ${request.url} code=${error.errorCode} ${error.description}")
                    if (request.isForMainFrame) {
                        Log.d("HarnessWeb", "main frame load error; fixed startup route will not be reselected")
                        runOnUiThread { Toast.makeText(this@MainActivity, "连接已断开，请重新打开 APP", Toast.LENGTH_LONG).show() }
                    }
                }

                override fun onRenderProcessGone(view: WebView, detail: android.webkit.RenderProcessGoneDetail): Boolean {
                    Log.e("HarnessWeb", "WebView renderer gone; didCrash=${detail.didCrash()}")
                    runOnUiThread {
                        view.visibility = View.INVISIBLE
                        Toast.makeText(this@MainActivity, "网页进程已退出，正在重新连接", Toast.LENGTH_LONG).show()
                        view.postDelayed({
                            if (!isFinishing) {
                                view.visibility = View.VISIBLE
                                resolveGatewayAndLoad()
                            }
                        }, 500)
                    }
                    return true
                }

                override fun onReceivedHttpError(
                    view: WebView,
                    request: WebResourceRequest,
                    errorResponse: android.webkit.WebResourceResponse,
                ) {
                    if (request.isForMainFrame) {
                        Log.d("HarnessWeb", "main frame load error; fixed startup route will not be reselected")
                        runOnUiThread { Toast.makeText(this@MainActivity, "连接已断开，请重新打开 APP", Toast.LENGTH_LONG).show() }
                    }
                }
            }
            // 网页 JS 弹窗（alert/confirm）转成原生对话框：没有 WebChromeClient 时
            // confirm() 会被 WebView 直接当作取消处理，导致网页里的删除操作无法确认（删不掉）。
            webChromeClient = object : WebChromeClient() {
                override fun onJsAlert(view: WebView, url: String?, message: String?, result: JsResult?): Boolean {
                    showWebDialog(
                        title = "提示",
                        message = message.orEmpty(),
                        onConfirm = { result?.confirm() },
                        onCancel = { result?.cancel() },
                    )
                    return true
                }

                override fun onJsConfirm(view: WebView, url: String?, message: String?, result: JsResult?): Boolean {
                    showWebDialog(
                        title = "确认",
                        message = message.orEmpty(),
                        showCancel = true,
                        onConfirm = { result?.confirm() },
                        onCancel = { result?.cancel() },
                    )
                    return true
                }

                // 重命名会话等网页 prompt() 默认会被 WebView 渲染为系统浅色输入框；同样接管。
                override fun onJsPrompt(
                    view: WebView,
                    url: String?,
                    message: String?,
                    defaultValue: String?,
                    result: JsPromptResult?,
                ): Boolean {
                    showWebPrompt(
                        title = if (message.orEmpty().contains("rename", ignoreCase = true)) "重命名会话" else "输入内容",
                        hint = message.orEmpty(),
                        initialValue = defaultValue.orEmpty(),
                        onConfirm = { result?.confirm(it) },
                        onCancel = { result?.cancel() },
                    )
                    return true
                }
            }
        }

        root = FrameLayout(this).apply {
            setBackgroundColor(Color.rgb(0, 0, 0))
            addView(webView, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        }
        // 先挂载黑色根视图，再结束系统启动窗口，避免 postSplash 到 WebView 的白色预览闪帧。
        root.alpha = 1f
        setContentView(root)
        ShellNotify.ensureChannels(this)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 41)
        }
        // 熄屏后 Doze 会挂起网络，推送帧收不到；只问一次，被拒就不再骚扰。
        maybeAskBatteryExemption()

        // 第一版布局：root 顶部留出状态栏高度，WebView 位于其下，顶栏不被盖住。
        WindowCompat.setDecorFitsSystemWindows(window, true)
        root.setOnApplyWindowInsetsListener { view, insets ->
            view.setPadding(
                0,
                insets.getInsets(WindowInsetsCompat.Type.statusBars()).top,
                0,
                insets.getInsets(WindowInsetsCompat.Type.navigationBars()).bottom,
            )
            insets
        }
        window.statusBarColor = Color.rgb(0, 0, 0)
        window.navigationBarColor = Color.rgb(0, 0, 0)

        resolveGatewayAndLoad()

        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (webView.canGoBack()) webView.goBack() else finish()
            }
        })
    }

    private fun resolveGatewayAndLoad() {
        // 与 Practice 壳保持同一条最小链路：局域网业务地址失败后立即切 FRP，
        // 不把控制面发现请求作为进入页面的前置条件。
        discoveryExecutor.execute {
            // 先取发现服务：拿到 3080 当前 launchToken 才能过 token 门换 cookie。
            val discovered = runCatching { fetchGatewayRoutes() }.getOrElse { emptyList() }
            if (discovered.isNotEmpty()) gatewayRoutes = discovered
            val routes = if (discovered.isNotEmpty()) discovered
                else listOf(LAN_GATEWAY_URL, PUBLIC_GATEWAY_URL)
            val selectedIndex = routes.indices.firstOrNull { isGatewayReachable(routes[it]) }
            gatewayRoutes = routes
            activeGatewayRouteIndex = selectedIndex ?: -1
            runOnUiThread {
                val selected = selectedIndex?.let { routes[it] }
                if (selected == null) {
                    Toast.makeText(this, "网关暂时不可用，请检查网络或隧道", Toast.LENGTH_LONG).show()
                    return@runOnUiThread
                }
                controlUiUrl = selected
                webView.loadUrl(selected)
            }
        }
    }

    private fun failoverGatewayRoute() {
        if (gatewayFailoverInProgress) return
        gatewayFailoverInProgress = true
        discoveryExecutor.execute {
            try {
                val routes = gatewayRoutes
                val next = routes.indices.firstOrNull { it != activeGatewayRouteIndex && isGatewayReachable(routes[it]) }
                if (next != null) {
                    activeGatewayRouteIndex = next
                    controlUiUrl = routes[next]
                    runOnUiThread { webView.loadUrl(routes[next]) }
                    return@execute
                }
                val refreshed = runCatching { fetchGatewayRoutes() }.getOrElse { emptyList() }
                gatewayRoutes = refreshed
                val refreshedIndex = refreshed.indices.firstOrNull { isGatewayReachable(refreshed[it]) }
                if (refreshedIndex != null) {
                    activeGatewayRouteIndex = refreshedIndex
                    controlUiUrl = refreshed[refreshedIndex]
                    runOnUiThread { webView.loadUrl(refreshed[refreshedIndex]) }
                }
            } finally {
                gatewayFailoverInProgress = false
            }
        }
    }

    private fun isGatewayReachable(baseUrl: String): Boolean {
        return runCatching {
            // trimEnd('/') + "/" 会把 "?token=…" 拼成残缺 URL；用 URL 规范化只补路径斜杠，保留 query。
            val probeUrl = URL(URL(baseUrl), URL(baseUrl).path.let { if (it.endsWith("/")) it else "$it/" })
            val connection = (probeUrl.openConnection() as HttpURLConnection).apply {
                connectTimeout = LAN_PROBE_TIMEOUT_MS
                readTimeout = 600
                requestMethod = "GET"
            }
            try { connection.responseCode in 200..499 } finally { connection.disconnect() }
        }.getOrDefault(false)
    }

    private fun fetchGatewayRoutes(): List<String> {
        for (discoveryUrl in listOf(DISCOVERY_BOOTSTRAP_URL, PUBLIC_DISCOVERY_URL)) {
            val connection = (URL(discoveryUrl).openConnection() as HttpURLConnection).apply {
                connectTimeout = LAN_PROBE_TIMEOUT_MS
                readTimeout = 700
                requestMethod = "GET"
                setRequestProperty("Cache-Control", "no-cache")
                // 控制面按设备白名单放行局域网请求：必须带上本机 ANDROID_ID。
                setRequestProperty(
                    "X-Android-ID",
                    Settings.Secure.getString(contentResolver, Settings.Secure.ANDROID_ID) ?: "",
                )
            }
            try {
                if (connection.responseCode !in 200..299) continue
                val root = JSONObject(connection.inputStream.bufferedReader().use { it.readText() })
                require(root.optString("schema") == "dsh.discovery.v1")
                // 3080 每次启动随机重发 launchToken，壳必须用发现服务下发的最新值换 cookie。
                val launchToken = root.optString("launchToken").takeIf { it.isNotEmpty() }
                currentLaunchToken = launchToken
                val services = root.optJSONObject("services") ?: continue
                val gateway = services.optJSONObject("harness-gateway") ?: continue
                val routes = gateway.optJSONArray("routes") ?: continue
                val result = (0 until routes.length()).mapNotNull { index ->
                    val route = routes.getJSONObject(index)
                    if (!route.optBoolean("healthy", false)) return@mapNotNull null
                    val url = route.optString("baseUrl")
                    if (!(url.startsWith("http://") || url.startsWith("https://"))) return@mapNotNull null
                    // token 门按 Host 独立换 cookie：给每个路由 URL 挂上当前 launchToken。
                    val withToken = if (launchToken != null && !url.contains("token="))
                        (if (url.endsWith("/")) url else "$url/") + "?token=$launchToken" else url
                    route.optInt("priority", 100) to withToken
                }.sortedBy { it.first }.map { it.second }
                if (result.isNotEmpty()) return result
            } finally {
                connection.disconnect()
            }
        }
        // 发现接口不可达时保留固定兜底路由（内置 token 多半已过期，仅作最后手段）。
        return FALLBACK_ROUTES
    }

    /** Harness 壳内所有网页确认框统一使用黑底、红色描边与高对比操作按钮。 */
    private fun showWebDialog(
        title: String,
        message: String,
        showCancel: Boolean = false,
        onConfirm: () -> Unit,
        onCancel: () -> Unit,
    ) {
        val localized = localizeWebDialog(title, message)
        val dialog = Dialog(this).apply {
            requestWindowFeature(Window.FEATURE_NO_TITLE)
            setCanceledOnTouchOutside(true)
            setOnCancelListener { onCancel() }
        }
        val padding = dp(18)
        val content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(padding, dp(16), padding, dp(14))
            background = GradientDrawable().apply {
                setColor(Color.rgb(12, 12, 14))
                cornerRadius = dp(14).toFloat()
            }
        }
        content.addView(TextView(this).apply {
            text = localized.title
            setTextColor(Color.rgb(255, 74, 84))
            textSize = 15f
            letterSpacing = 0.08f
            setTypeface(typeface, android.graphics.Typeface.BOLD)
        })
        content.addView(TextView(this).apply {
            text = localized.message
            setTextColor(Color.rgb(238, 238, 240))
            textSize = 16f
            gravity = Gravity.START
            setLineSpacing(dp(4).toFloat(), 1f)
        }, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            ViewGroup.LayoutParams.WRAP_CONTENT,
        ).apply { topMargin = dp(10); bottomMargin = dp(16) })

        val actions = LinearLayout(this).apply {
            gravity = Gravity.END
            orientation = LinearLayout.HORIZONTAL
        }
        fun actionButton(label: String, primary: Boolean, click: () -> Unit): Button = Button(this).apply {
            text = label
            isAllCaps = false
            textSize = 14f
            minHeight = 0
            minimumHeight = 0
            setPadding(dp(14), 0, dp(14), 0)
            setTextColor(if (primary) Color.WHITE else Color.rgb(255, 104, 112))
            background = GradientDrawable().apply {
                setColor(if (primary) Color.rgb(190, 24, 35) else Color.TRANSPARENT)
                setStroke(dp(1), Color.rgb(214, 41, 52))
                cornerRadius = dp(8).toFloat()
            }
            setOnClickListener { click(); dialog.dismiss() }
        }
        if (showCancel) {
            actions.addView(actionButton("取消", false, onCancel), LinearLayout.LayoutParams(
                dp(82), dp(38),
            ).apply { marginEnd = dp(8) })
        }
        actions.addView(actionButton("确定", true, onConfirm), LinearLayout.LayoutParams(
            dp(82), dp(38),
        ))
        content.addView(actions, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            ViewGroup.LayoutParams.WRAP_CONTENT,
        ))

        dialog.setContentView(content)
        dialog.window?.apply {
            setBackgroundDrawable(ColorDrawable(Color.TRANSPARENT))
            addFlags(WindowManager.LayoutParams.FLAG_DIM_BEHIND)
            attributes = attributes.apply { dimAmount = 0.68f }
        }
        dialog.show()
        val maxWidth = (resources.displayMetrics.widthPixels * 0.62f).toInt()
        // 双按钮（82dp × 2）加间隔和左右内边距约需 208dp，留一点余量，避免短文案时按钮被挤压。
        val minWidth = if (showCancel) dp(212) else dp(190)
        val textWidth = Paint(Paint.ANTI_ALIAS_FLAG).run {
            textSize = dp(16).toFloat()
            measureText(localized.message).toInt() + padding * 2
        }
        dialog.window?.setLayout(
            textWidth.coerceIn(minWidth, maxWidth),
            WindowManager.LayoutParams.WRAP_CONTENT,
        )
    }

    private fun dp(value: Int): Int = (value * resources.displayMetrics.density).toInt()

    private fun showWebPrompt(
        title: String,
        hint: String,
        initialValue: String,
        onConfirm: (String) -> Unit,
        onCancel: () -> Unit,
    ) {
        val dialog = Dialog(this).apply {
            requestWindowFeature(Window.FEATURE_NO_TITLE)
            setCanceledOnTouchOutside(true)
            setOnCancelListener { onCancel() }
        }
        val padding = dp(18)
        val content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(padding, dp(16), padding, dp(14))
            background = GradientDrawable().apply {
                setColor(Color.rgb(12, 12, 14))
                cornerRadius = dp(14).toFloat()
            }
        }
        content.addView(TextView(this).apply {
            text = title
            setTextColor(Color.rgb(255, 74, 84))
            textSize = 15f
            letterSpacing = 0.08f
            setTypeface(typeface, android.graphics.Typeface.BOLD)
        })
        val input = EditText(this).apply {
            setText(initialValue)
            setSelectAllOnFocus(false)
            setSingleLine(true)
            textSize = 16f
            setTextColor(Color.rgb(238, 238, 240))
            setHintTextColor(Color.rgb(132, 132, 139))
            this.hint = if (hint.contains("rename", ignoreCase = true)) "请输入新名称" else hint
            background = GradientDrawable().apply {
                setColor(Color.rgb(28, 28, 32))
                cornerRadius = dp(8).toFloat()
            }
            setPadding(dp(12), 0, dp(12), 0)
        }
        content.addView(input, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, dp(44),
        ).apply { topMargin = dp(12); bottomMargin = dp(16) })
        val actions = LinearLayout(this).apply { gravity = Gravity.END }
        fun button(label: String, primary: Boolean, action: () -> Unit) = Button(this).apply {
            text = label; isAllCaps = false; textSize = 14f; minHeight = 0; minimumHeight = 0
            setPadding(dp(14), 0, dp(14), 0)
            setTextColor(if (primary) Color.WHITE else Color.rgb(255, 104, 112))
            background = GradientDrawable().apply {
                setColor(if (primary) Color.rgb(190, 24, 35) else Color.TRANSPARENT)
                setStroke(dp(1), Color.rgb(214, 41, 52)); cornerRadius = dp(8).toFloat()
            }
            setOnClickListener { action(); dialog.dismiss() }
        }
        actions.addView(button("取消", false, onCancel), LinearLayout.LayoutParams(
            dp(82), dp(38),
        ).apply { marginEnd = dp(8) })
        actions.addView(button("确定", true) { onConfirm(input.text.toString()) }, LinearLayout.LayoutParams(
            dp(82), dp(38),
        ))
        content.addView(actions)
        dialog.setContentView(content)
        dialog.window?.apply {
            setBackgroundDrawable(ColorDrawable(Color.TRANSPARENT))
            addFlags(WindowManager.LayoutParams.FLAG_DIM_BEHIND)
            attributes = attributes.apply { dimAmount = 0.68f }
        }
        dialog.show()
        val maxWidth = (resources.displayMetrics.widthPixels * 0.62f).toInt().coerceAtMost(dp(420))
        // 输入框同样需要容纳两个固定宽度的操作按钮及左右内边距。
        dialog.window?.setLayout(
            maxWidth.coerceAtLeast(dp(212)),
            WindowManager.LayoutParams.WRAP_CONTENT,
        )
        input.requestFocus()
        dialog.window?.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_VISIBLE)
    }

    private data class WebDialogCopy(val title: String, val message: String)

    /** Control UI 的删除确认会经 WebView confirm() 传到这里；壳层统一显示中文。 */
    private fun localizeWebDialog(title: String, message: String): WebDialogCopy {
        val normalized = message.trim()
        val lower = normalized.lowercase()
        if (lower.contains("delete")) {
            return WebDialogCopy(
                title = "删除确认",
                message = when {
                    lower.contains("session") || lower.contains("chat") || lower.contains("conversation") -> "确定删除这段对话吗？"
                    else -> "确定删除吗？"
                },
            )
        }
        return WebDialogCopy(
            title = if (title.equals("confirm", ignoreCase = true)) "确认" else title,
            message = normalized,
        )
    }

    /**
     * 将网页输入栏左侧的“上下文用量”圆环改为 TokenHub 实际额度入口。
     * 网页脚本只负责拦截点击；认证只留在原生层，不会暴露给页面脚本。
     */
    private fun installTokenHubUsageTrigger() {
        webView.evaluateJavascript(
            """(function(){
                if(window.__harnessTokenHubUsageTrigger)return;
                window.__harnessTokenHubUsageTrigger=true;
                function findRing(event){
                    var path=event.composedPath?event.composedPath():[event.target];
                    for(var i=0;i<path.length;i++){
                        var node=path[i];
                        if(node&&node.nodeType===1&&node.matches&&node.matches('summary.context-ring'))return node;
                    }
                    return null;
                }
                document.addEventListener('click',function(event){
                    var ring=findRing(event);
                    if(!ring)return;
                    event.preventDefault();
                    event.stopImmediatePropagation();
                    var details=ring.closest('details');
                    if(details)details.removeAttribute('open');
                    if(window.HarnessHost&&HarnessHost.openTokenHubUsage){
                        var rect=ring.getBoundingClientRect();
                        var vw=document.documentElement.clientWidth||window.innerWidth||0;
                        var vh=window.innerHeight||0;
                        window.HarnessHost.openTokenHubUsage(rect.left,rect.top,rect.width,rect.height,vw,vh);
                    }
                },true);
            })();""".trimIndent(),
            null,
        )
    }

    /** 在上下文圆环上方弹出紧凑气泡（PopupWindow 定位，坐标相对 WebView）。 */
    @SuppressLint("SetJavaScriptEnabled")
    private fun showTokenHubUsage(
        ringLeft: Float = 0f, ringTop: Float = 0f, ringWidth: Float = 0f, ringHeight: Float = 0f,
        viewportW: Float = 0f, viewportH: Float = 0f
    ) {
        val base = controlUiUrl?.trimEnd('/') ?: return
        val panelUrl = "$base/plugins/tokenhub-usage-local/panel"
        val density = resources.displayMetrics.density
        fun dp(value: Int) = (value * density).toInt()
        val screenW = resources.displayMetrics.widthPixels
        val screenH = resources.displayMetrics.heightPixels

        var onPanelReady: ((WebView?) -> Unit)? = null
        val panel = WebView(this).apply {
            setBackgroundColor(Color.rgb(20, 20, 22))
            settings.apply {
                javaScriptEnabled = false
                domStorageEnabled = false
                allowFileAccess = false
                allowContentAccess = false
                cacheMode = WebSettings.LOAD_NO_CACHE
                mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
                builtInZoomControls = false
                setSupportZoom(false)
            }
            isVerticalScrollBarEnabled = false
            webViewClient = object : WebViewClient() {
                override fun onPageFinished(view: WebView?, url: String?) {
                    super.onPageFinished(view, url)
                    onPanelReady?.invoke(view)
                }
            }
        }
        val content = FrameLayout(this).apply {
            background = GradientDrawable().apply {
                setColor(Color.rgb(20, 20, 22))
                cornerRadius = dp(14).toFloat()
            }
            // 圆角裁剪：让内部 WebView 也被裁成圆角，不露出直角。
            clipToOutline = true
            addView(panel, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        }
        // 气泡宽度：屏宽 70%，上限 320dp；高度先给 200dp，加载完按内容自适应。
        val popW = minOf((screenW * 0.7f).toInt(), dp(320))
        var popH = dp(200)
        val popup = PopupWindow(content, popW, popH).apply {
            isOutsideTouchable = true
            isFocusable = true
            setBackgroundDrawable(android.graphics.drawable.ColorDrawable(Color.TRANSPARENT))
        }
        popup.setOnDismissListener { panel.destroy() }

        // 锚定：优先在圆环上方、水平居中；空间不足则翻到圆环下方。坐标相对 WebView。
        fun anchorPopup() {
            val margin = dp(10)
            val gap = dp(8)
            val ringCX = (ringLeft + ringWidth / 2f) * density
            val ringTopPx = ringTop * density
            val ringBottomPx = (ringTop + ringHeight) * density
            var x = (ringCX - popW / 2f).toInt()
            x = maxOf(margin, minOf(x, webView.width - popW - margin))
            var y = (ringTopPx - popH - gap).toInt()
            if (y < margin) y = (ringBottomPx + gap).toInt()
            popup.update(x, y, popW, popH)
        }
        anchorPopup()
        popup.showAtLocation(webView, Gravity.NO_GRAVITY, 0, 0)
        anchorPopup()

        onPanelReady = { view ->
            view?.evaluateJavascript("(function(){return document.documentElement.scrollHeight;})()") { value ->
                val cssH = value.trim('"').trim().toFloatOrNull() ?: 0f
                if (cssH > 0) {
                    val fitH = (cssH * density).toInt() + dp(24)
                    val maxH = (screenH * 0.7f).toInt()
                    popH = minOf(fitH, maxH)
                    anchorPopup()
                }
            }
        }
        // Gateway token 从不传给网页 JavaScript，也不会被 TokenHub 面板回显。
        panel.loadUrl(panelUrl, mapOf("Authorization" to "Bearer $GATEWAY_TOKEN", "Cache-Control" to "no-store"))
    }

    /** 自动登录：把 GATEWAY_TOKEN 填入登录门的 token 输入框并点击连接按钮。
     *  登录门是 Lit SPA 异步渲染的，注入脚本内自轮询（每 500ms，最多 40 次）；
     *  已登录/无登录门时静默退出，不影响正常使用。 */
    private fun injectAutoLogin() {
        webView.evaluateJavascript(
            """(function(){
                // 页面登录必须使用守护程序本次发现下发的 launchToken；固定旧 token 只用于 TokenHub 面板。
                var TOKEN = "${currentLaunchToken ?: GATEWAY_TOKEN}";
                function setVal(el, val) {
                    var proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
                    Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, val);
                    el.dispatchEvent(new Event('input', {bubbles: true}));
                }
                function tryOnce() {
                    var tokenInput = document.querySelector('.login-gate__secret-row input')
                        || document.querySelector('.login-gate input[type="password"]')
                        || document.querySelector('.login-gate input');
                    var connectBtn = document.querySelector('.login-gate__connect');
                    if (!tokenInput || !connectBtn) return false;
                    setVal(tokenInput, TOKEN);
                    setTimeout(function(){ connectBtn.click(); }, 150);
                    return true;
                }
                var tries = 0;
                var iv = setInterval(function(){
                    if (tryOnce() || ++tries >= 40) clearInterval(iv);
                }, 500);
                tryOnce();
            })();""".trimIndent(),
            null,
        )
    }

    /**
     * 保留系统输入法的 composing 状态，并让 WebView 的提交动作在输入法确认后再执行。
     * 系统语音输入不是本壳的录音功能；这里仅处理输入法向网页输入框派发的事件。
     */
    private fun installImeStabilityHooks() {
        webView.evaluateJavascript(
            """(function(){
                if(window.__harnessImeStabilityHooks)return;
                window.__harnessImeStabilityHooks=true;
                var composing=false;
                var sendTimer=0;
                function isComposer(el){
                    return !!(el && (el.matches('textarea, input:not([type])') || el.isContentEditable) &&
                        el.closest('.agent-chat__composer,.chat-composer,[data-testid*="composer"],form'));
                }
                function inputTarget(){
                    var el=document.activeElement;
                    if(isComposer(el))return el;
                    return document.querySelector('.agent-chat__composer textarea,.chat-composer textarea,textarea[placeholder*="消息"],textarea[placeholder*="message"]');
                }
                document.addEventListener('compositionstart',function(){composing=true;},true);
                document.addEventListener('compositionend',function(){
                    setTimeout(function(){composing=false;},80);
                },true);
                document.addEventListener('keydown',function(e){
                    if(e.key!=='Enter'||!composing)return;
                    e.preventDefault();
                    e.stopImmediatePropagation();
                },true);
                document.addEventListener('submit',function(e){
                    if(!composing)return;
                    e.preventDefault();
                    e.stopImmediatePropagation();
                    clearTimeout(sendTimer);
                    sendTimer=setTimeout(function(){
                        var el=inputTarget();
                        if(el&&document.activeElement!==el)el.focus();
                    },100);
                },true);
            })();""".trimIndent(),
            null,
        )
    }

    /**
     * Control UI 已随程序内置 zh-CN 语言包：先固定该偏好并刷新页面以触发官方翻译。
     * 官方包只覆盖静态界面；模型/通道等配置表单的字段标签和说明由 Gateway schema 动态生成，
     * 包内没有对应键，因此这里再做一层精确匹配的补充翻译。
     * 安全边界：只替换与表中键完全一致的文本 / option 文案 / aria-label、title、placeholder，
     * 并跳过 code / pre / 聊天正文 / 日志 / URL / JSON / 命令等，绝不改模型名、配置键或用户内容。
     */
    private fun forceChineseLocale() {
        // 翻译表：仅精确匹配，键=英文界面文案，值=中文。用 Kotlin map 构建并 JSON 编码注入，
        // 彻底避免 JS 字符串里的换行/制表符转义问题，也便于后续维护增项。
        val pairs: Map<String, String> = mapOf(
            "Settings" to "设置", "Overview" to "概览", "Gateway" to "网关",
            "Channels" to "通道", "Agents" to "智能体", "Sessions" to "会话",
            "Nodes" to "节点", "Cron" to "定时任务", "Skills" to "技能",
            "Config" to "配置", "Debug" to "调试", "Logs" to "日志", "Usage" to "用量",
            "Activity" to "活动", "Plugins" to "插件", "Instances" to "实例",
            "Worktrees" to "工作树", "Tasks" to "任务", "General" to "通用",
            "Advanced" to "高级", "Configuration" to "配置", "Status" to "状态",
            "Health" to "健康状态", "Enabled" to "已启用", "Disabled" to "已关闭",
            "Enable" to "启用", "Disable" to "关闭", "Save" to "保存",
            "Saving…" to "正在保存…", "Saving..." to "正在保存…", "Reset" to "重置",
            "Apply" to "应用", "Apply changes" to "应用更改", "Save changes" to "保存更改",
            "Save Changes" to "保存更改", "Discard" to "放弃", "Discard changes" to "放弃更改",
            "Revert" to "还原", "Reload" to "重新加载", "Refresh" to "刷新",
            "Reload Config" to "重新加载配置", "Load Config" to "加载配置",
            "Load approvals" to "加载授权记录", "Show Advanced" to "显示高级选项",
            "Hide Advanced" to "隐藏高级选项", "You have unsaved changes" to "你有尚未保存的改动",
            "Save & Publish" to "保存并发布", "Import" to "导入", "Importing…" to "正在导入…",
            "Importing..." to "正在导入…", "Export" to "导出", "Upload" to "上传",
            "Download" to "下载", "Search" to "搜索", "Filter" to "筛选", "Clear" to "清除",
            "Delete" to "删除", "Edit" to "编辑", "Editing" to "编辑中", "Add" to "添加",
            "Remove" to "移除", "Create" to "创建", "Cancel" to "取消", "Confirm" to "确认",
            "Close" to "关闭", "Copy" to "复制", "Copied!" to "已复制！", "Copied" to "已复制",
            "Connect" to "连接", "Connected" to "已连接", "Disconnected" to "未连接",
            "Reconnect" to "重新连接", "Loading…" to "加载中…", "Loading..." to "加载中…",
            "Loading" to "加载中", "Error" to "错误", "Errors" to "错误", "Warning" to "警告",
            "Required" to "必填", "Optional" to "可选", "Default" to "默认", "Custom" to "自定义",
            "System" to "跟随系统", "Light" to "浅色", "Dark" to "深色", "Theme" to "主题",
            "Language" to "语言", "Appearance" to "外观", "Model" to "模型", "Models" to "模型",
            "Model ID" to "模型 ID", "Provider" to "服务商", "Runtime" to "运行环境",
            "Tools" to "工具", "Tool" to "工具", "Memory" to "记忆", "Workspace" to "工作区",
            "Workspace Path" to "工作区路径", "Working Directory" to "工作目录", "Identity" to "身份",
            "Name" to "名称", "Names" to "名称", "Label" to "标签", "Labels" to "标签",
            "Description" to "说明", "Descriptions" to "说明", "Version" to "版本",
            "URL" to "网址", "Port" to "端口", "Host" to "主机", "Token" to "令牌",
            "Password" to "密码", "Secret" to "密钥", "Credentials" to "凭证",
            "Credential" to "凭证", "Timeout" to "超时时间", "Timeouts" to "超时时间",
            "Retries" to "重试次数", "Retry" to "重试", "Mode" to "模式", "Options" to "选项",
            "Option" to "选项", "Value" to "值", "Values" to "值", "Type" to "类型",
            "Key" to "键", "Keys" to "键", "Settings sections" to "设置分区",
            "No items found." to "未找到内容。", "No data available." to "暂无数据。",
            "No files found." to "未找到文件。", "No sessions found." to "未找到会话。",
            "Not configured" to "未配置", "Configured" to "已配置", "Configuring…" to "正在配置…",
            "Setup guide" to "配置指引", "Running" to "运行中", "Running…" to "运行中…",
            "Stopped" to "已停止", "Online" to "在线", "Offline" to "离线", "Active" to "活跃",
            "Inactive" to "未活跃", "Pending" to "待处理", "Never" to "从未",
            "Last updated" to "上次更新", "Last start" to "上次启动", "Last message" to "上一条消息",
            "Last run" to "上次运行", "Next run" to "下次运行", "Next wake" to "下次唤醒",
            "Gateway URL" to "网关地址", "Base URL" to "基础网址", "API Endpoint" to "API 端点",
            "Endpoint" to "端点", "Headers" to "请求头", "Query" to "查询", "Category" to "分类",
            "Categories" to "分类", "Group" to "分组", "Groups" to "分组", "Environment" to "环境",
            "Domain" to "域名", "Path" to "路径", "File" to "文件", "Files" to "文件",
            "Folder" to "文件夹", "Directory" to "目录", "Content" to "内容",
            "Console" to "控制台", "Terminal" to "终端", "Event" to "事件", "Events" to "事件",
            "Log" to "日志", "Source" to "来源", "Agent" to "智能体", "Assistant" to "助手",
            "AI Assistant" to "智能助手", "Avatar" to "头像", "Role" to "角色", "Scope" to "范围",
            "Primary Model" to "主模型", "Capabilities" to "能力", "Permissions" to "权限",
            "Allow" to "允许", "Deny" to "拒绝", "Approve" to "批准", "Approvals" to "批准记录",
            "Denied" to "已拒绝", "Allowed" to "已允许", "View" to "查看", "Views" to "视图",
            "List" to "列表", "Grid" to "网格", "Open" to "打开", "Closed" to "已关闭",
            "Loaded" to "已加载", "Load" to "加载", "Restore" to "恢复", "Restoring…" to "正在恢复…",
            "Restoring..." to "正在恢复…", "Archive" to "归档", "Archived" to "已归档",
            "Unarchive" to "取消归档", "Pinned" to "已置顶", "Unpin" to "取消置顶", "Pin" to "置顶",
            "Fork" to "复刻", "Branch" to "分支", "Branch from" to "从…分支", "Rename" to "重命名",
            "Move" to "移动", "Move to" to "移动到", "Select" to "选择", "Selected" to "已选",
            "Select all" to "全选", "Select none" to "取消全选", "Set Default" to "设为默认",
            "Unset" to "取消设置", "Updated" to "已更新", "Updated {time}" to "更新于 {time}",
            "Created" to "已创建", "Created {time}" to "创建于 {time}", "Actions" to "操作",
            "Results" to "结果", "Detail" to "详情", "Details" to "详情", "More" to "更多",
            "Less" to "更少", "Expand" to "展开", "Collapse" to "折叠", "Toggle" to "切换",
            "Use defaults" to "使用默认值", "Inherit" to "继承", "Inherit from default" to "继承默认配置",
            "Override" to "覆盖", "Overrides" to "覆盖项", "Show" to "显示", "Hide" to "隐藏",
            "Show password" to "显示密码", "Hide password" to "隐藏密码", "Generate" to "生成",
            "Copy to clipboard" to "复制到剪贴板", "Clipboard" to "剪贴板", "Network" to "网络",
            "Backend" to "后端", "Frontend" to "前端", "Database" to "数据库", "Cache" to "缓存",
            "Storage" to "存储", "Scheduler" to "调度器", "Jobs" to "任务", "Job" to "任务",
            "Run now" to "立即运行", "Schedule" to "计划", "Cron expression" to "Cron 表达式",
            "Timezone" to "时区", "Local time" to "本地时间", "Interval" to "间隔",
            "Scheduled" to "已计划", "Rule" to "规则", "Rules" to "规则", "Match" to "匹配",
            "Mixed" to "混合", "Security" to "安全", "Security audit" to "安全审计", "Audit" to "审计",
            "No critical issues" to "无严重问题", "Critical" to "严重", "Warnings" to "警告",
            "Manual RPC" to "手动 RPC", "Method" to "方法", "Params (JSON)" to "参数（JSON）",
            "Event Log" to "事件日志", "Latest events" to "最新事件", "Snapshot" to "快照",
            "Snapshots" to "快照", "Developer" to "开发者", "Developer mode" to "开发者模式",
            "About" to "关于", "Documentation" to "文档", "Docs" to "文档", "Help" to "帮助",
            "Feedback" to "反馈", "Release notes" to "更新日志", "Update" to "更新", "Updates" to "更新",
            "Update available" to "有可用更新", "Up to date" to "已是最新版本", "Unknown" to "未知",
            "N/A" to "不适用", "None" to "无", "No results" to "无结果", "All" to "全部",
            "Any" to "任意组合", "Both" to "两者", "Either" to "任一", "Fields" to "字段",
            "Field" to "字段", "Form" to "表单", "JSON" to "JSON", "Raw" to "原始",
            "Formatted" to "格式化", "Pretty" to "美化", "Validate" to "校验", "Valid" to "有效",
            "Invalid" to "无效", "Syntax error" to "语法错误", "Admin" to "管理员",
            "Administrator" to "管理员", "Account" to "账户", "Accounts" to "账户",
            "Username" to "用户名", "Email" to "邮箱", "Phone" to "电话", "Display name" to "显示名称",
            "Profile" to "个人资料", "Edit profile" to "编辑资料", "Log out" to "退出登录",
            "Sign in" to "登录", "Sign out" to "退出登录", "Authorization" to "授权",
            "Access" to "访问", "Read" to "读取", "Write" to "写入", "Execute" to "执行",
            "Edit file" to "编辑文件", "Save file" to "保存文件", "New file" to "新建文件",
            "Open file" to "打开文件", "Delete file" to "删除文件", "File name" to "文件名",
            "File content" to "文件内容", "Type a message…" to "输入消息…", "Send message" to "发送消息",
            "Send" to "发送", "Attach" to "添加附件", "Attachment" to "附件", "Attachments" to "附件",
            "Preview" to "预览", "Rendered" to "渲染结果", "Source code" to "源码", "Markdown" to "Markdown",
            "Copy code" to "复制代码", "Copy message" to "复制消息", "Copy link" to "复制链接",
            "Regenerate" to "重新生成", "Tool call" to "工具调用", "Tool result" to "工具结果",
            "System prompt" to "系统提示词", "User prompt" to "用户提示词", "Prompt" to "提示词",
            "Prompts" to "提示词", "Streaming" to "流式输出", "Thinking" to "思考",
            "Reasoning" to "推理", "Verbose" to "详细输出", "Fast" to "快速", "Context window" to "上下文窗口",
            "Token limit" to "令牌上限", "Max tokens" to "最大令牌数", "Temperature" to "温度",
            "Max retries" to "最大重试次数", "Concurrency" to "并发数", "Heartbeat" to "心跳",
            "Health check" to "健康检查", "Rate limit" to "速率限制", "Quota" to "配额",
            "Billing" to "计费", "Cost" to "费用", "Token count" to "令牌数", "Requests" to "请求数",
            "Request" to "请求", "Response" to "响应", "Latency" to "延迟", "Throughput" to "吞吐量",
            "Success rate" to "成功率", "Error rate" to "错误率",
        )
        val json = org.json.JSONObject(pairs).toString()
        val script = """(function(){
                var key='harness.i18n.locale';
                if(localStorage.getItem(key)!=='zh-CN'){
                    localStorage.setItem(key,'zh-CN');
                    location.reload();
                    return;
                }
                if(window.__harnessSettingsChinese)return;
                window.__harnessSettingsChinese=true;
                var pairs=${json};
                // 命中强特征(URL/JSON/命令行/代码路径)的容器，即使文本恰好等于键也不改。
                function looksLikeValue(el){
                    if(el.closest('code,pre,textarea,input:not([type="button"]),.message-content,.markdown,.prose,.log-viewer,.terminal'))return true;
                    var v=(el.textContent||'')+' '+(el.getAttribute('data-key')||'')+' '+(el.getAttribute('name')||'');
                    return /(https?:\/\/|\/[a-zA-Z0-9-_.]+\/[a-zA-Z0-9-_.]+|--[a-zA-Z]|\{\{|\}\}|\.json\b)/.test(v)&&v.length>6;
                }
                function doTranslate(root){
                    var scope=root||document.body;
                    // 1) 可见文本精确替换
                    var walker=document.createTreeWalker(scope,NodeFilter.SHOW_TEXT),n;
                    while((n=walker.nextNode())){
                        var p=n.parentElement;
                        if(!p||looksLikeValue(p))continue;
                        var raw=n.nodeValue,trim=raw.trim();
                        if(!trim||trim.length>200)continue;
                        var zh=pairs[trim];
                        if(zh&&zh!==trim)n.nodeValue=raw.replace(trim,zh);
                    }
                    // 2) 下拉框选项：只换可见文案，value 保持不变
                    scope.querySelectorAll('option').forEach(function(o){
                        var t=o.textContent.trim();
                        if(t&&pairs[t]&&pairs[t]!==t)o.textContent=pairs[t];
                    });
                    // 3) aria / title / placeholder 精确替换
                    scope.querySelectorAll('[aria-label],[title],[placeholder]').forEach(function(el){
                        if(looksLikeValue(el))return;
                        ['aria-label','title','placeholder'].forEach(function(a){var v=el.getAttribute(a);if(v&&pairs[v]&&pairs[v]!==v)el.setAttribute(a,pairs[v]);});
                    });
                }
                doTranslate(document.body);
                new MutationObserver(function(rs){rs.forEach(function(r){r.addedNodes.forEach(function(n){if(n.nodeType===1)doTranslate(n);});});}).observe(document.body,{childList:true,subtree:true});
            })();"""
        webView.evaluateJavascript(script, null)
    }

    /** 只在打开软件时读取一次页面背景色（body / html 的稳定背景）。
     *  日间即 249,249,251，夜间即 8,8,8；不用 canvas 规范化（对现代 color() 语法不可靠），
     *  也不采样覆盖元素（容易命中加载条/装饰导致变色）。 */
    private fun readTopColor() {
        webView.evaluateJavascript(
            """(function(){
                // 整个壳固定黑底：保留黑色兜底样式，不再让网页浅色主题覆盖根背景。
                var st=document.getElementById('harness-boot-bg');
                if(!st){
                    st=document.createElement('style'); st.id='harness-boot-bg';
                    st.textContent='html,body{background:#000!important;}';
                    (document.head||document.documentElement).appendChild(st);
                }
                HarnessHost.onTopColor(0,0,0);
            })()""".trimIndent(),
            null,
        )
    }

    /**
     * 请用户把本应用移出省电优化名单：不在名单里，熄屏静置后 Doze 会挂起网络，
     * 服务端推的完成帧到不了手机，通知就拖到亮屏才响、甚至直接丢掉。只问一次。
     */
    private fun maybeAskBatteryExemption() {
        val pm = getSystemService(PowerManager::class.java)
        if (pm.isIgnoringBatteryOptimizations(packageName)) return
        val prefs = getSharedPreferences("shell", MODE_PRIVATE)
        if (prefs.getBoolean("batteryAsked", false)) return
        prefs.edit().putBoolean("batteryAsked", true).apply()
        try {
            startActivity(
                Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS)
                    .setData(Uri.parse("package:$packageName")),
            )
        } catch (e: Exception) {
            Log.d("HarnessOpen", "省电白名单弹窗不可用：${e.message}")
        }
    }

    /** 状态栏背景设为页面顶部实际色；图标深浅按亮度匹配。 */
    /** 拦住页面发给电脑的 host.openPath：不再让电脑开编辑器，改由守护程序 App 打开。 */
    /** 注入壳脚本：截文件打开 + 盯任务完成推送。脚本在 assets 里，改它不用动 Kotlin。 */
    private fun installShellHooks() {
        var js = hookJs
        if (js == null) {
            js = try {
                assets.open("harness-hook.js").readBytes().toString(Charsets.UTF_8)
            } catch (e: Exception) {
                Log.e("HarnessOpen", "读不到注入脚本：${e.message}")
                ""
            }
            hookJs = js
        }
        if (js.isNotEmpty()) webView.evaluateJavascript(js, null)
    }

    /** 把文件路径交给守护程序 App 的阅读器。 */
    private fun openInServiceManager(path: String) {
        val intent = Intent("com.lbzz.servicemanager.action.OPEN_FILE").apply {
            setPackage("com.lbzz.servicemanager")
            putExtra("path", path)
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
        }
        try {
            startActivity(intent)
        } catch (e: Exception) {
            Log.d("HarnessOpen", "launch failed: ${e.message}")
            Toast.makeText(this, "打不开守护程序：${e.message}", Toast.LENGTH_LONG).show()
        }
    }

    private fun applyTopColor(red: Int, green: Int, blue: Int) {
        val bg = Color.rgb(red.coerceIn(0, 255), green.coerceIn(0, 255), blue.coerceIn(0, 255))
        root.setBackgroundColor(bg)
        window.statusBarColor = bg
        window.navigationBarColor = bg
        val luminance = 0.299 * Color.red(bg) + 0.587 * Color.green(bg) + 0.114 * Color.blue(bg)
        window.decorView.systemUiVisibility =
            if (luminance >= 140) View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR or View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR
            else 0
    }

    override fun onSaveInstanceState(outState: Bundle) {
        webView.saveState(outState)
        super.onSaveInstanceState(outState)
    }

    override fun onDestroy() {
        webView.apply {
            stopLoading()
            loadUrl("about:blank")
            destroy()
        }
        super.onDestroy()
    }
}
