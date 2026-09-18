package com.lbzz.harness

import android.annotation.SuppressLint
import android.app.Dialog
import android.content.Intent
import android.graphics.Color
import android.graphics.Paint
import android.graphics.drawable.ColorDrawable
import android.graphics.drawable.GradientDrawable
import android.os.Bundle
import android.view.ViewGroup
import android.view.Window
import android.view.WindowManager
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputMethodManager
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
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.activity.OnBackPressedCallback
import androidx.core.splashscreen.SplashScreen.Companion.installSplashScreen
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors

/** 最小 Harness 壳：只负责发现网关、加载网页、自动登录和网页确认框。 */
class MainActivity : ComponentActivity() {
    companion object {
        private const val DISCOVERY_BOOTSTRAP_URL = "http://192.168.1.65:8888/.well-known/dsh.json?service=harness"
        private const val PUBLIC_DISCOVERY_URL = "http://8.137.213.214:16178/.well-known/dsh.json?service=harness"
        private const val FALLBACK_LAUNCH_TOKEN = "pka8xYYaa1uwYOB6nhTCNKx_9ydhqxSqIYZlBN6zVJg"
        private const val LAN_GATEWAY_URL = "http://192.168.1.65:3082/"
        private const val PUBLIC_GATEWAY_URL = "http://8.137.213.214:10585/"
        private val FALLBACK_ROUTES = listOf(
            LAN_GATEWAY_URL,
            "$PUBLIC_GATEWAY_URL?token=$FALLBACK_LAUNCH_TOKEN",
        )
        private const val PROBE_TIMEOUT_MS = 350
        private const val FALLBACK_TOKEN = "c81556a984498be1c394f50ccf3869c3c7e95b99adc60bed"
    }

    private lateinit var webView: WebView
    private var controlUiUrl: String? = null
    private var currentLaunchToken: String? = null
    private val discoveryExecutor = Executors.newSingleThreadExecutor()

    /** JS → 原生桥：输入法解除 + 文件路径转交（壳内点文件链接时，macOS 端 open 命令对本机无效，转交守护 APP 的阅读器）。 */
    private inner class ImeBridge {
        @android.webkit.JavascriptInterface
        fun detach() {
            try { detachIme() } catch (_: Exception) {}
        }

        /** 发送后调用：结束输入法组合态并收键盘，但不抢走输入框焦点（键盘可点输入框重新弹起）。 */
        @android.webkit.JavascriptInterface
        fun sendDone() {
            try { finishComposeOnly() } catch (_: Exception) {}
        }

        @android.webkit.JavascriptInterface
        fun openFile(path: String?) {
            val p = path?.trim().orEmpty()
            if (p.isEmpty()) return
            // 页面 JS 回调跑在 WebView 的后台线程上，不属于「前台状态」，
            // Android 14+ 的后台启动限制（BAL）会静默拦下 startActivity；
            // 先切回主线程再启动，主线程 TOP 状态允许拉起别的 Activity。
            runOnUiThread {
                try {
                    val intent = Intent("com.lbzz.servicemanager.action.OPEN_FILE")
                        .setPackage("com.lbzz.servicemanager")
                        .putExtra("path", p)
                        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                    startActivity(intent)
                } catch (_: Exception) {}
            }
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        installSplashScreen()
        super.onCreate(savedInstanceState)

        webView = WebView(this).apply {
            settings.apply {
                javaScriptEnabled = true
                domStorageEnabled = true
                databaseEnabled = true
                cacheMode = WebSettings.LOAD_NO_CACHE
                mediaPlaybackRequiresUserGesture = true
                allowFileAccess = false
                allowContentAccess = false
                mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
                builtInZoomControls = false
                setSupportZoom(false)
                // 让 target=_blank / window.open 走 onCreateWindow（否则网页新开链接会被静默丢弃）
                setSupportMultipleWindows(true)
                javaScriptCanOpenWindowsAutomatically = false
            }
            WebView.setWebContentsDebuggingEnabled(true) // 排查期：chrome://inspect 可看页面 console
            // 仅供本壳注入的页面脚本调用（无 @JavascriptInterface 注解的方法不可达）
            addJavascriptInterface(ImeBridge(), "dshIme")
            // detach 后重新聚焦时强制输入法重启会话：输入法还留着旧 InputConnection 时，
            // 再次输入会一次只进一个字（豆包语音会话未结束就断开时的典型残留）
            setOnFocusChangeListener { _, hasFocus -> if (hasFocus) restartImeAfterDetach() }
            isVerticalScrollBarEnabled = false
            isHorizontalScrollBarEnabled = false
            webViewClient = object : WebViewClient() {
                override fun onPageFinished(view: WebView, url: String?) {
                    view.visibility = android.view.View.VISIBLE
                    postDelayed({ injectAutoLogin() }, 400)
                    injectOpenFileInterception()
                }

                // 只放行本壳自己的页面；其余一切链接（网页内容、target=_blank、
                // 自定义 scheme）一律交给系统浏览器，App 不再尝试内部打开。
                override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                    val url = request.url ?: return false
                    val host = url.host.orEmpty()
                    val mine = (url.scheme == "http" || url.scheme == "https") &&
                        (host == "192.168.1.65" || host == "8.137.213.214")
                    if (mine) return false
                    return try {
                        startActivity(Intent(Intent.ACTION_VIEW, url).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                        true
                    } catch (e: Exception) {
                        true // 没有可用的浏览器也不能让壳吞掉这个链接去加载它
                    }
                }
            }
            webChromeClient = object : WebChromeClient() {
                // 网页 window.open / target=_blank 一律转交系统浏览器，壳内不开新窗口
                override fun onCreateWindow(view: WebView, isDialog: Boolean, isUserGesture: Boolean, resultMsg: android.os.Message?): Boolean {
                    if (resultMsg != null) {
                        // 不把新窗口接进界面；用一次性 WebView 拿到最终地址，立即转交外部浏览器
                        val transport = resultMsg.obj as? android.webkit.WebView.WebViewTransport ?: return true
                        val probe = WebView(this@MainActivity).apply {
                            webViewClient = object : WebViewClient() {
                                override fun shouldOverrideUrlLoading(v: WebView, r: WebResourceRequest): Boolean {
                                    runCatching {
                                        startActivity(Intent(Intent.ACTION_VIEW, r.url).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                                    }
                                    return true
                                }
                            }
                        }
                        transport.webView = probe
                        resultMsg.sendToTarget()
                        view.postDelayed({ probe.destroy() }, 3000)
                    }
                    return true
                }

                override fun onJsAlert(view: WebView, url: String?, message: String?, result: JsResult?): Boolean {
                    showWebDialog("提示", message.orEmpty(), false, { result?.confirm() }, { result?.cancel() })
                    return true
                }

                override fun onJsConfirm(view: WebView, url: String?, message: String?, result: JsResult?): Boolean {
                    showWebDialog("确认", message.orEmpty(), true, { result?.confirm() }, { result?.cancel() })
                    return true
                }

                override fun onJsPrompt(
                    view: WebView,
                    url: String?,
                    message: String?,
                    defaultValue: String?,
                    result: JsPromptResult?,
                ): Boolean {
                    showWebPrompt(message.orEmpty(), defaultValue.orEmpty(), { result?.confirm(it) }, { result?.cancel() })
                    return true
                }
            }
        }

        val root = FrameLayout(this).apply {
            addView(webView, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        }
        setContentView(root)
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (webView.canGoBack()) webView.goBack() else finish()
            }
        })
        resolveGatewayAndLoad()
    }

    private fun resolveGatewayAndLoad() {
        discoveryExecutor.execute {
            val discovered = runCatching { fetchGatewayRoutes() }.getOrElse { emptyList() }
            val routes = if (discovered.isNotEmpty()) discovered else FALLBACK_ROUTES
            val selected = routes.firstOrNull { isGatewayReachable(it) }
            runOnUiThread { selected?.let { controlUiUrl = it; webView.loadUrl(it) } }
        }
    }

    private fun isGatewayReachable(baseUrl: String): Boolean = runCatching {
        val source = URL(baseUrl)
        val path = if (source.path.endsWith('/')) source.path else "${source.path}/"
        val probe = URL(source, path)
        (probe.openConnection() as HttpURLConnection).apply {
            connectTimeout = PROBE_TIMEOUT_MS
            readTimeout = 600
            requestMethod = "GET"
        }.run { try { responseCode in 200..499 } finally { disconnect() } }
    }.getOrDefault(false)

    private fun fetchGatewayRoutes(): List<String> {
        for (discoveryUrl in listOf(DISCOVERY_BOOTSTRAP_URL, PUBLIC_DISCOVERY_URL)) {
            val connection = (URL(discoveryUrl).openConnection() as HttpURLConnection).apply {
                connectTimeout = PROBE_TIMEOUT_MS
                readTimeout = 700
                requestMethod = "GET"
                setRequestProperty("Cache-Control", "no-cache")
                setRequestProperty("X-Android-ID", android.provider.Settings.Secure.getString(contentResolver, android.provider.Settings.Secure.ANDROID_ID) ?: "")
            }
            try {
                if (connection.responseCode !in 200..299) continue
                val root = JSONObject(connection.inputStream.bufferedReader().use { it.readText() })
                if (root.optString("schema") != "dsh.discovery.v1") continue
                currentLaunchToken = root.optString("launchToken").takeIf { it.isNotEmpty() }
                val routes = root.optJSONObject("services")?.optJSONObject("harness-gateway")?.optJSONArray("routes") ?: continue
                val result = (0 until routes.length()).mapNotNull { index ->
                    val route = routes.getJSONObject(index)
                    if (!route.optBoolean("healthy", false)) return@mapNotNull null
                    val url = route.optString("baseUrl")
                    if (!url.startsWith("http://") && !url.startsWith("https://")) return@mapNotNull null
                    val token = currentLaunchToken
                    (route.optInt("priority", 100) to if (token != null && !url.contains("token=")) "${url.trimEnd('/')}/?token=$token" else url)
                }.sortedBy { it.first }.map { it.second }
                if (result.isNotEmpty()) return result
            } finally {
                connection.disconnect()
            }
        }
        return emptyList()
    }

    private fun injectAutoLogin() {
        val token = currentLaunchToken ?: FALLBACK_TOKEN
        webView.evaluateJavascript("""(function(){
            var token=${JSONObject.quote(token)};
            function setValue(el){
                var p=el instanceof HTMLTextAreaElement?HTMLTextAreaElement.prototype:HTMLInputElement.prototype;
                Object.getOwnPropertyDescriptor(p,'value').set.call(el,token);
                el.dispatchEvent(new Event('input',{bubbles:true}));
            }
            function once(){
                var input=document.querySelector('.login-gate__secret-row input')||document.querySelector('.login-gate input[type="password"]')||document.querySelector('.login-gate input');
                var button=document.querySelector('.login-gate__connect');
                if(!input||!button)return false;
                setValue(input); setTimeout(function(){button.click();},150); return true;
            }
            var n=0, timer=setInterval(function(){if(once()||++n>=40)clearInterval(timer);},500); once();
        })();""".trimIndent(), null)
    }

    private fun dp(value: Int): Int = (value * resources.displayMetrics.density).toInt()

    /**
     * 语音输入法残留防线（豆包）+ 发送后清焦点：
     * 发送时语音会话可能没结束，输入法手里还留着整段转写，编辑框一拿到焦点/连接就会整段补回来。
     * JS 侧信号：编辑框（含 Lexical contenteditable 发送框）从"有内容"变为"空"（= 消息已发出）→
     * 结束输入法组合态 + 失焦收键盘；1.2s 内拒绝重新聚焦，掐掉残留转写的落点。
     * 清空检测不依赖点击时焦点在哪：轮询"最后用过的编辑框"是否被清空，点发送按钮、回车、程序清空都覆盖。
     */
    @Suppress("UNUSED")
    private fun injectComposerBlur() {
        webView.evaluateJavascript("""(function(){
            if (window.__dshComposerBlur) return;
            window.__dshComposerBlur = true;
            var ed = null, wasLen = 0, pollTimer = 0, pollEnd = 0, guarded = null, guardUntil = 0;
            function editable(el){
                if (!el || !el.tagName) return false;
                // 网页发送框是 Lexical 的 contenteditable div（没有 value），必须一并识别
                if (el.isContentEditable) return true;
                if (el.tagName === 'TEXTAREA') return true;
                if (el.tagName === 'INPUT') {
                    var t = (el.type || 'text').toLowerCase();
                    return t !== 'button' && t !== 'submit' && t !== 'checkbox' && t !== 'radio' && t !== 'file';
                }
                return false;
            }
            function textLen(el){
                // contenteditable 没有 value，读屏显文本
                if (el.value !== undefined && el.value !== null) return el.value.length;
                return (el.textContent || '').length;
            }
            function detach(){ window.__dshNativeDetachIme && window.__dshNativeDetachIme(); }
            function sendDone(){ try { window.dshIme && window.dshIme.sendDone(); } catch(e) {} }
            function poll(){
                if (Date.now() > pollEnd) { clearInterval(pollTimer); pollTimer = 0; return; }
                var el = ed;
                if (!el || !el.isConnected || wasLen === 0) return;
                if (textLen(el) === 0) {
                    wasLen = 0;
                    sendDone();
                    try { el.blur(); } catch(err) {}
                    guarded = el;
                    guardUntil = Date.now() + 1200;
                    clearInterval(pollTimer); pollTimer = 0;
                }
            }
            function arm(el){
                ed = el;
                wasLen = textLen(el);
                pollEnd = Date.now() + 2000;
                if (!pollTimer) pollTimer = setInterval(poll, 100);
            }
            document.addEventListener('focusin', function(e){
                if (!editable(e.target)) return;
                if (e.target === guarded && Date.now() < guardUntil) {
                    detach();
                    try { e.target.blur(); } catch(err) {}
                    return;
                }
                ed = e.target;
                wasLen = textLen(e.target);
            }, true);
            document.addEventListener('click', function(e){
                if (editable(e.target)) { ed = e.target; wasLen = textLen(e.target); return; }
                // 点在非编辑元素（发送按钮、键盘回车按钮）上：把"最后用过的编辑框"武装起来，
                // 网页发送成功清空它的瞬间收键盘。聊天回车提交也走编辑框的 keydown 分支。
                if (ed && ed.isConnected && textLen(ed) > 0) arm(ed);
            }, true);
            document.addEventListener('keydown', function(e){
                if (e.key === 'Enter' && editable(e.target)) arm(e.target);
            }, true);
            window.__dshNativeDetachIme = function(){ try { window.dshIme && window.dshIme.detach(); } catch(e) {} };
            window.__dshNativeOpenFile = function(p){ try { window.dshIme && window.dshIme.openFile(p); } catch(e) {} };
        })();""".trimIndent(), null)
    }

    /**
     * 手机壳里点"文件链接"时，GUI 会发 session.openWorkspacePath 到 Mac 端执行 macOS open——
     * 文件开在电脑上，手机端毫无反应。这里在发送前拦下：能拿到绝对路径就转交守护 APP 的阅读器，
     * 拿不到就提示手机端不支持。仅壳内生效，不影响电脑浏览器。
     */
    private fun injectOpenFileInterception() {
        webView.evaluateJavascript("""(function(){
            if (window.__dshOpenFilePatched) return; window.__dshOpenFilePatched = true;
            // 文件拦截独立于输入法初始化：文件链接不能依赖 composer blur 是否执行。
            var nativeOpen = function(p){ try { window.dshIme && window.dshIme.openFile(p); } catch(e) {} };
            var makeWrapper = function(orig){
                return function(input, init){
                    try {
                        var url = (typeof input === 'string') ? input : (input && (input.url || input.href)) || '';
                        var body = init && typeof init.body === 'string' ? init.body : null;
                        var isTarget = (typeof url === 'string' && url.indexOf('openWorkspacePath') !== -1) ||
                                       (!!body && body.indexOf('openWorkspacePath') !== -1);
                        if (!isTarget || !body) return orig.apply(this, arguments);
                        var b = JSON.parse(body);
                        // 真实 RPC 的 method 是 "session/openWorkspacePath"；GUI 0.1.2-alpha.5 起
                        // 路径在 payload.args.request.path（更早版本是 payload.args.path），都要兼容
                        var p = (b && b.payload && b.payload.path) || '';
                        if (!p && b && b.payload && b.payload.args) {
                            var a = b.payload.args;
                            p = a.path || (a.request && a.request.path) || '';
                        }
                        if (!p && b) p = b.path || '';
                        // 桥函数按调用时解析：注入顺序变化不会让拦截器拿着过期的 undefined 放行
                        var nat = (typeof nativeOpen === 'function') ? nativeOpen : window.__dshNativeOpenFile;
                        if (!p || typeof nat !== 'function' || !b.rpcId) return orig.apply(this, arguments);
                        nat(p);
                        var resp = JSON.stringify({type:'server-response', rpcId:b.rpcId, result:{ok:true, value:{opened:true}}});
                        return Promise.resolve(new Response(resp, {status:200, headers:{'Content-Type':'application/json'}}));
                    } catch(e) { return orig.apply(this, arguments); }
                };
            };
            // RPC 层拿到的是 __DSH_TRANSPORT__.fetch（setHook 前就固化了），只包 window.fetch 拦不到
            var t = window.__DSH_TRANSPORT__;
            if (t && typeof t.fetch === 'function') t.fetch = makeWrapper(t.fetch);
            else window.fetch = makeWrapper(window.fetch);
        })();""".trimIndent(), null)
    }

    private var imeDetached = false

    /** 保留桥接兼容，但不再由网页输入框清空监控主动调用；第三方输入法组合态由系统自行管理。 */
    private fun detachIme() {
        imeDetached = true
        val view = webView
        runOnUiThread {
            val imm = getSystemService(INPUT_METHOD_SERVICE) as? InputMethodManager ?: return@runOnUiThread
            if (imm.isActive(view)) {
                finishComposing(view)
                imm.hideSoftInputFromWindow(view.windowToken, 0)
            }
            view.clearFocus()
        }
    }

    /**
     * 通过当前 InputConnection 让输入法提交未上屏的组合文本（拼音/语音转写）。
     * 直接断开会把组合中的输入整段丢掉（记忆 android-ime-compose-text-snapshot）。
     */
    private fun finishComposing(view: WebView) {
        val ic = view.onCreateInputConnection(EditorInfo()) ?: return
        ic.finishComposingText()
        ic.closeConnection()
    }

    /** JS 侧调用：只让输入法退出输入（组合）状态并收键盘，焦点还给输入框，便于连续对话。 */
    private fun finishComposeOnly() {
        val view = webView
        runOnUiThread {
            val imm = getSystemService(INPUT_METHOD_SERVICE) as? InputMethodManager ?: return@runOnUiThread
            if (imm.isActive(view)) {
                finishComposing(view)
                imm.hideSoftInputFromWindow(view.windowToken, 0)
            }
        }
    }

    /** 重新聚焦后强制输入法重启会话：清掉断开时残留的 InputConnection，避免一次只进一个字。 */
    private fun restartImeAfterDetach() {
        if (!imeDetached) return
        imeDetached = false
        val view = webView
        view.postDelayed({
            val imm = getSystemService(INPUT_METHOD_SERVICE) as? InputMethodManager ?: return@postDelayed
            if (view.hasFocus()) imm.restartInput(view)
        }, 120)
    }

    private fun showWebDialog(title: String, message: String, showCancel: Boolean, confirm: () -> Unit, cancel: () -> Unit) {
        val dialog = Dialog(this).apply {
            requestWindowFeature(Window.FEATURE_NO_TITLE)
            setCanceledOnTouchOutside(true)
            setOnCancelListener { cancel() }
        }
        val content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(18), dp(16), dp(18), dp(14))
            background = GradientDrawable().apply { setColor(Color.rgb(12, 12, 14)); cornerRadius = dp(14).toFloat() }
        }
        content.addView(TextView(this).apply { text = title; setTextColor(Color.rgb(255, 74, 84)); textSize = 15f })
        content.addView(TextView(this).apply { text = message; setTextColor(Color.WHITE); textSize = 16f }, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(10); bottomMargin = dp(16) })
        val actions = LinearLayout(this).apply { gravity = android.view.Gravity.END }
        fun button(label: String, action: () -> Unit) = Button(this).apply { text = label; isAllCaps = false; setOnClickListener { action(); dialog.dismiss() } }
        if (showCancel) actions.addView(button("取消", cancel))
        actions.addView(button("确定", confirm))
        content.addView(actions)
        dialog.setContentView(content)
        dialog.show()
        dialog.window?.setLayout((resources.displayMetrics.widthPixels * 0.7f).toInt(), WindowManager.LayoutParams.WRAP_CONTENT)
    }

    private fun showWebPrompt(hint: String, initial: String, confirm: (String) -> Unit, cancel: () -> Unit) {
        val input = EditText(this).apply { setText(initial); setSelectAllOnFocus(false); this.hint = hint; setSingleLine(true) }
        val dialog = Dialog(this).apply { requestWindowFeature(Window.FEATURE_NO_TITLE); setOnCancelListener { cancel() } }
        val content = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(18), dp(16), dp(18), dp(14)); addView(input) }
        val actions = LinearLayout(this).apply { gravity = android.view.Gravity.END }
        actions.addView(Button(this).apply { text = "取消"; setOnClickListener { cancel(); dialog.dismiss() } })
        actions.addView(Button(this).apply { text = "确定"; setOnClickListener { confirm(input.text.toString()); dialog.dismiss() } })
        content.addView(actions)
        dialog.setContentView(content)
        dialog.show()
        dialog.window?.setLayout((resources.displayMetrics.widthPixels * 0.7f).toInt(), WindowManager.LayoutParams.WRAP_CONTENT)
        input.requestFocus()
    }

    override fun onDestroy() {
        discoveryExecutor.shutdownNow()
        webView.stopLoading()
        webView.destroy()
        super.onDestroy()
    }
}
