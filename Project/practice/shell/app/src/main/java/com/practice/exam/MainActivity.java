package com.practice.exam;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Context;
import android.content.Intent;
import android.content.res.Configuration;
import android.graphics.Color;
import android.net.ConnectivityManager;
import android.net.NetworkInfo;
import android.os.Build;
import android.os.Bundle;
import android.print.PrintAttributes;
import android.print.PrintDocumentAdapter;
import android.print.PrintManager;
import android.view.Gravity;
import android.view.View;
import android.view.Window;
import android.view.WindowInsetsController;
import android.webkit.JavascriptInterface;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.ProgressBar;
import android.widget.TextView;

import java.io.File;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class MainActivity extends Activity {
    // 统一发现接口：由守护程序按 service=practice 返回当前后端地址/端口。
    private static final String LAN_HOST = "192.168.1.65";
    private static final int DISCOVERY_PORT = 8888;
    private static final String DISCOVERY_URL = "http://" + LAN_HOST + ":" + DISCOVERY_PORT + "/.well-known/guard.json?service=practice";
    private static final int LAN_PORT = 19531;
    // 控制面：统一守护程序 API 8888（状态/启动/重启）
    private static final int CONTROL_PORT = 8888;
    // 隧道兜底（frp，见 Secrets/secrets/frp-tunnel-88FTR.md）：
    // 局域网不可达时退到公网隧道入口。
    private static final String TUNNEL_HOST = "8.137.213.214";
    private static final int TUNNEL_PORT = 13981;
    private static final String HOME_PATH = "/pages/dashboard.html";
    private static final String PREFS = "practice_exam";
    private static final String PREF_LAST_HOST = "last_host";
    private static final String PREF_LAST_PORT = "last_port";
    private static final long MAX_RESOLVE_WAIT_MS = 30000L;

    private final ExecutorService executor = Executors.newSingleThreadExecutor();
    private WebView webView;
    private TextView statusText;
    private ProgressBar progressBar;
    private FrameLayout root;
    private View printMask;
    private volatile String activeBaseUrl;
    private volatile java.util.List<String> resolvedRoutes = new java.util.ArrayList<>();
    private volatile int activeRouteIndex = -1;
    private volatile boolean failoverInProgress = false;
    private volatile long lastBackendKickAt = 0L;
    private volatile long lastReloadRetryAt = 0L;
    private boolean backConfirmPending = false;
    private long lastQuizBackAt = 0L;
    @Override
    public void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        applySystemBarsForOrientation();
        // 调试构建才开 WebView 远程调试：奇/偶分页要在真机上核对系统弹窗页数，正式包不开。
        WebView.setWebContentsDebuggingEnabled(
                (getApplicationInfo().flags & android.content.pm.ApplicationInfo.FLAG_DEBUGGABLE) != 0);

        this.root = new FrameLayout(this);
        this.root.setBackgroundColor(Color.BLACK);
        // 沉浸式纯黑：状态栏区域由 root 黑色背景填充；WebView 下移预留状态栏高度，内容不与系统栏重叠。
        this.root.setOnApplyWindowInsetsListener(new View.OnApplyWindowInsetsListener() {
            @Override
            public android.view.WindowInsets onApplyWindowInsets(View view, android.view.WindowInsets insets) {
                view.setPadding(0, insets.getSystemWindowInsetTop(), 0, 0);
                return insets;
            }
        });

        this.webView = new WebView(this);
        this.webView.setBackgroundColor(Color.BLACK);
        this.webView.setOverScrollMode(2);
        configureWebView(this.webView);
        this.webView.addJavascriptInterface(new NativeBridge(), "AndroidApp");
        this.webView.setWebChromeClient(new WebChromeClient());
        this.webView.setWebViewClient(new WebViewClient() {
            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, android.webkit.WebResourceError error) {
                if (request.isForMainFrame()) {
                    ensureBackendThenFailover();
                }
            }

            @Override
            public void onReceivedHttpError(WebView view, WebResourceRequest request, android.webkit.WebResourceResponse errorResponse) {
                if (request.isForMainFrame() && errorResponse.getStatusCode() >= 500) {
                    ensureBackendThenFailover();
                }
            }

            @Override
            public android.webkit.WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
                // WebView 的 fetch 相对路径不会自动继承 Java 层请求头；API 请求在网络层统一补上 Android ID。
                if ("GET".equalsIgnoreCase(request.getMethod()) && request.getUrl().getPath() != null && request.getUrl().getPath().startsWith("/api/")) {
                    try {
                        java.net.URL url = new java.net.URL(request.getUrl().toString());
                        HttpURLConnection connection = (HttpURLConnection) url.openConnection();
                        connection.setRequestMethod(request.getMethod());
                        connection.setConnectTimeout(15000);
                        connection.setReadTimeout(15000);
                        String id = android.provider.Settings.Secure.getString(getContentResolver(), android.provider.Settings.Secure.ANDROID_ID);
                        if (id != null && !id.isEmpty()) connection.setRequestProperty("X-Android-ID", id);
                        for (java.util.Map.Entry<String, String> header : request.getRequestHeaders().entrySet()) {
                            connection.setRequestProperty(header.getKey(), header.getValue());
                        }
                        int code = connection.getResponseCode();
                        java.io.InputStream body = code >= 400 ? connection.getErrorStream() : connection.getInputStream();
                        java.util.Map<String, String> responseHeaders = new java.util.HashMap<>();
                        String contentType = connection.getContentType();
                        if (contentType != null) responseHeaders.put("Content-Type", contentType);
                        return new android.webkit.WebResourceResponse("application/json", "utf-8", code, connection.getResponseMessage(), responseHeaders, body);
                    } catch (Exception ignored) {
                    }
                }
                return super.shouldInterceptRequest(view, request);
            }

            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                // 保留同一入口的 SPA/资源导航；不把内部链接交给外部浏览器。
                return false;
            }
        });
        this.root.addView(this.webView, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT));

        this.progressBar = new ProgressBar(this);
        FrameLayout.LayoutParams progressParams = new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.WRAP_CONTENT,
                FrameLayout.LayoutParams.WRAP_CONTENT);
        progressParams.gravity = Gravity.CENTER;
        this.root.addView(this.progressBar, progressParams);

        this.statusText = new TextView(this);
        this.statusText.setTextColor(Color.rgb(32, 32, 32));
        this.statusText.setTextSize(14f);
        this.statusText.setGravity(Gravity.CENTER);
        this.statusText.setText("正在选择网络…");
        FrameLayout.LayoutParams statusParams = new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.WRAP_CONTENT);
        statusParams.gravity = Gravity.CENTER;
        statusParams.topMargin = (int) (72 * getResources().getDisplayMetrics().density);
        this.root.addView(this.statusText, statusParams);

        setContentView(this.root);
        resolveAndLoad();
    }

    /** 状态栏/导航栏透明沉浸式：页面纯黑背景透出即纯黑，图标白色。 */
    private void applySystemBarsForOrientation() {
        applySystemBars("dark");
    }

    private void applySystemBars(String theme) {
        boolean dark = !"light".equals(theme);
        Window window = getWindow();
        View decor = window.getDecorView();
        window.setStatusBarColor(Color.TRANSPARENT);
        window.setNavigationBarColor(Color.TRANSPARENT);
        if (Build.VERSION.SDK_INT >= 30) {
            WindowInsetsController controller = decor.getWindowInsetsController();
            if (controller != null) {
                controller.show(android.view.WindowInsets.Type.statusBars());
                int appearance = 0;
                if (!dark) {
                    appearance |= WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS;
                }
                appearance |= WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
                controller.setSystemBarsAppearance(
                        appearance,
                        WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                                | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS);
            }
        } else {
            int flags = decor.getSystemUiVisibility();
            if (!dark) {
                flags |= View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR;
            } else {
                flags &= ~View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR;
            }
            if (Build.VERSION.SDK_INT >= 26) {
                flags |= View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
            }
            flags &= ~View.SYSTEM_UI_FLAG_FULLSCREEN;
            decor.setSystemUiVisibility(flags);
        }
    }

    @Override
    public void onConfigurationChanged(Configuration newConfig) {
        super.onConfigurationChanged(newConfig);
        applySystemBarsForOrientation();
    }

    private void configureWebView(WebView view) {
        WebSettings settings = view.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setDatabaseEnabled(true);
        settings.setLoadsImagesAutomatically(true);
        settings.setTextZoom(120);
        settings.setLoadWithOverviewMode(false);
        settings.setUseWideViewPort(false);
        // 禁止双指/双击缩放：关闭缩放控件 + 不支持缩放手势
        settings.setBuiltInZoomControls(false);
        settings.setSupportZoom(false);
        File cacheDir = new File(getCacheDir(), "webview");
        if (!cacheDir.exists()) {
            cacheDir.mkdirs();
        }
        // 服务端通过 Cache-Control: no-cache + ETag 保证资源更新立即校验；
        // 默认模式可复用已校验的本地资源，避免每次切页强制重新下载全部脚本和样式。
        settings.setCacheMode(WebSettings.LOAD_DEFAULT);
        // 隐藏滚动条但不影响触摸滑动
        view.setVerticalScrollBarEnabled(false);
        view.setHorizontalScrollBarEnabled(false);
        view.setScrollBarStyle(WebView.SCROLLBARS_OUTSIDE_OVERLAY);
        // 关闭长按复制/选择菜单（不影响滑动）
        view.setOnLongClickListener(new View.OnLongClickListener() {
            @Override
            public boolean onLongClick(View v) {
                return true;
            }
        });
        // 不限制滑动：保持默认触摸滚动与边界过滚动画（仅隐藏视觉条）
    }

    private boolean isNetworkAvailable() {
        ConnectivityManager manager = (ConnectivityManager) getSystemService(Context.CONNECTIVITY_SERVICE);
        if (manager == null) {
            return true;
        }
        NetworkInfo info = manager.getActiveNetworkInfo();
        return info != null && info.isConnected();
    }

    private void resolveAndLoad() {
        this.executor.execute(new Runnable() {
            @Override
            public void run() {
                // 按发现接口的优先级探测：局域网优先，首路由给足 700ms，失败再试公网隧道；
                // 开屏只选一次，之后的切换只发生在真实失败或回前台补测时。
                java.util.List<String> routes = PracticeBootstrap.fetchRoutes(getApplicationContext());
                resolvedRoutes = routes;
                for (int i = 0; i < routes.size(); i++) {
                    if (probeUrl(routes.get(i), i == 0 ? 700 : 1200)) {
                        activeRouteIndex = i;
                        activeBaseUrl = routes.get(i);
                        loadUrl(activeBaseUrl);
                        return;
                    }
                }

                // 未选出可用路由：提示重开，等回前台（onResume）会再补测一次。
                runOnUiThread(new Runnable() {
                    @Override
                    public void run() {
                        progressBar.setVisibility(View.GONE);
                        statusText.setVisibility(View.VISIBLE);
                        statusText.setText("后端连接已断开，请重新打开 APP");
                    }
                });
            }

            private void loadUrl(String baseUrl) {
                runOnUiThread(new Runnable() {
                    @Override
                    public void run() {
                        webView.getSettings().setCacheMode(WebSettings.LOAD_DEFAULT);
                        progressBar.setVisibility(android.view.View.GONE);
                        statusText.setVisibility(android.view.View.GONE);
                        webView.loadUrl(baseUrl + HOME_PATH);
                    }
                });
            }

            private boolean probeUrl(String baseUrl, int timeoutMs) {
                return MainActivity.this.probeUrl(baseUrl, timeoutMs);
            }
        });
    }

    /**
     * 失败钩子：主框架加载失败时触发。
     * 1) 幂等踢一脚守护程序拉起 practice（进程活着就是 no-op，死了才会拉起）；
     * 2) 8 秒去重后触发 failoverRoute：按优先级重探全部路由（局域网优先），切到第一个健康路由；
     *    全部不健康时在 failoverRoute 内兜底原样重载当前页面（不会无限探测循环）。
     */
    private void ensureBackendThenFailover() {
        kickBackend();
        long now = android.os.SystemClock.elapsedRealtime();
        if (now - lastReloadRetryAt < 8000L) {
            return;
        }
        lastReloadRetryAt = now;
        failoverRoute();
    }

    @Override
    protected void onResume() {
        super.onResume();
        // 回到前台时若仍挂在隧道（开屏时局域网未就绪/手机当时不在局域网），
        // 主动补测一次局域网路由；通了就切回，不再等到页面加载失败。平时（前台运行中）不探测。
        if (activeBaseUrl != null && activeRouteIndex > 0 && !failoverInProgress) {
            executor.execute(new Runnable() {
                @Override
                public void run() {
                    java.util.List<String> routes = resolvedRoutes;
                    if (routes.isEmpty()) return;
                    if (probeUrl(routes.get(0), 700)) {
                        failoverInProgress = true;
                        try {
                            activeRouteIndex = 0;
                            activeBaseUrl = routes.get(0);
                            runOnUiThread(new Runnable() {
                                @Override
                                public void run() {
                                    webView.loadUrl(activeBaseUrl + HOME_PATH);
                                }
                            });
                        } finally {
                            failoverInProgress = false;
                        }
                    }
                }
            });
        }
    }

    /** 请求守护程序拉起 practice：5 秒去重，后台线程执行，不阻塞 UI/WebView。 */
    private void kickBackend() {
        long now = android.os.SystemClock.elapsedRealtime();
        if (now - lastBackendKickAt < 5000L) {
            return;
        }
        lastBackendKickAt = now;
        // 独立线程：不占公共 executor，钩子即使超时（5 秒）也不拖延路线切换探测。
        new Thread(new Runnable() {
            @Override
            public void run() {
                PracticeBootstrap.requestStart(MainActivity.this);
            }
        }, "backend-kick").start();
    }

    private void failoverRoute() {
        if (failoverInProgress) return;
        failoverInProgress = true;
        executor.execute(new Runnable() {
            @Override
            public void run() {
                try {
                    java.util.List<String> routes = resolvedRoutes;
                    for (int i = 0; i < routes.size(); i++) {
                        if (i == activeRouteIndex) continue;
                        final String route = routes.get(i);
                        if (probeUrl(route, 1200)) {
                            activeRouteIndex = i;
                            activeBaseUrl = route;
                            runOnUiThread(new Runnable() {
                                @Override
                                public void run() {
                                    webView.loadUrl(route + HOME_PATH);
                                }
                            });
                            return;
                        }
                    }
                    java.util.List<String> refreshed = PracticeBootstrap.fetchRoutes(getApplicationContext());
                    resolvedRoutes = refreshed;
                    for (int i = 0; i < refreshed.size(); i++) {
                        final String route = refreshed.get(i);
                        if (probeUrl(route, 1200)) {
                            activeRouteIndex = i;
                            activeBaseUrl = route;
                            runOnUiThread(new Runnable() {
                                @Override
                                public void run() {
                                    webView.loadUrl(route + HOME_PATH);
                                }
                            });
                            return;
                        }
                    }
                    // 全部路由都不健康：回退为原样重载当前页面（8 秒去重仍在，不会形成探测循环）。
                    final String current = activeBaseUrl;
                    if (current != null) {
                        runOnUiThread(new Runnable() {
                            @Override
                            public void run() {
                                webView.loadUrl(current + HOME_PATH);
                            }
                        });
                    }
                } finally {
                    failoverInProgress = false;
                }
            }
        });
    }

    private boolean probe(String host, int port, int timeoutMs) {
        return probeUrl("http://" + host + ":" + port, timeoutMs);
    }

    private boolean probeUrl(String baseUrl, int timeoutMs) {
        HttpURLConnection connection = null;
        try {
            connection = (HttpURLConnection) new URL(baseUrl + "/api/v1/health").openConnection();
            String deviceId = android.provider.Settings.Secure.getString(getContentResolver(), android.provider.Settings.Secure.ANDROID_ID);
            if (deviceId != null && !deviceId.isEmpty()) connection.setRequestProperty("X-Android-ID", deviceId);
            connection.setConnectTimeout(timeoutMs);
            connection.setReadTimeout(timeoutMs);
            connection.setRequestMethod("GET");
            connection.setUseCaches(false);
            int code = connection.getResponseCode();
            return code >= 200 && code < 300;
        } catch (Exception ignored) {
            return false;
        } finally {
            if (connection != null) {
                connection.disconnect();
            }
        }
    }

    private class NativeBridge {
        @JavascriptInterface
        public String getAndroidId() {
            String id = android.provider.Settings.Secure.getString(
                    getContentResolver(), android.provider.Settings.Secure.ANDROID_ID);
            return id == null ? "" : id;
        }

        /**
         * 失败钩子（前端页面加载失败时调用）：幂等请求守护程序拉起 practice。
         * 由 JS 层在网络级失败时触发，壳内部 5 秒去重，平时零调用。
         */
        @JavascriptInterface
        public void ensureBackend() {
            kickBackend();
        }

        /**
         * 打开豆包 App 并把题面直接交给它（豆包声明了 ACTION_SEND text/*，
         * 2026-10-19 真机实测题面会进入豆包）。返回是否成功拉起；
         * 没装豆包时返回 false，由前端退回浏览器兜底。
         */
        @JavascriptInterface
        public boolean askDoubao(String text) {
            try {
                Intent intent = new Intent(Intent.ACTION_SEND);
                intent.setType("text/plain");
                intent.putExtra(Intent.EXTRA_TEXT, text == null ? "" : text);
                intent.setPackage("com.larus.nova");
                intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                startActivity(intent);
                return true;
            } catch (Exception e) {
                return false;
            }
        }

        /**
         * 外链交系统浏览器（业务页面不承担网页浏览，比如「问豆包」按钮）。
         * 题面由前端复制进剪贴板，这里只负责把 http/https 拉起系统默认浏览器；
         * 其它 scheme 和解析失败一律静默丢弃，由前端提示兜底。
         */
        @JavascriptInterface
        public void openExternal(String url) {
            try {
                android.net.Uri uri = android.net.Uri.parse(url == null ? "" : url.trim());
                String scheme = uri.getScheme();
                if (!"http".equalsIgnoreCase(scheme) && !"https".equalsIgnoreCase(scheme)) return;
                Intent intent = new Intent(Intent.ACTION_VIEW, uri);
                intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                startActivity(intent);
            } catch (Exception ignored) {
            }
        }

        @JavascriptInterface
        public void setStatusBarTheme(final String theme) {
            MainActivity.this.runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    applySystemBars(theme);
                }
            });
        }

        @JavascriptInterface
        public void printPage(final String title, final String mode) {
            // mode（odd/even）由前端自己拿去切页；这里只等它切完，再拉系统打印。
            MainActivity.this.runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    // @page 的留白区域会显示 WebView 底色；打印时必须改成白色，避免露出应用黑底。
                    webView.setBackgroundColor(Color.WHITE);
                    printMask = new View(MainActivity.this);
                    printMask.setBackgroundColor(Color.WHITE);
                    root.addView(printMask, new FrameLayout.LayoutParams(
                            FrameLayout.LayoutParams.MATCH_PARENT,
                            FrameLayout.LayoutParams.MATCH_PARENT));
                    // 作业名：前端已带「· 奇数页/· 偶数页」后缀，这里不再重复拼。
                    final String jobName = (title == null || title.isEmpty()) ? "答题记录" : title;
                    // 起跑：切页是异步的（等图片解码），结果写进 window.__nativePrintState 由轮询读取。
                    webView.evaluateJavascript(
                            "(function(){ try{"
                                    + " if(!window.prepareNativePrintLayout) return 'noprepare';"
                                    + " window.__nativePrintState='pending';"
                                    + " window.prepareNativePrintLayout();"
                                    + " return 'started';"
                                    + "}catch(e){"
                                    + " try{ document.documentElement.classList.remove('print-ready'); }catch(x){}"
                                    + " return 'fail'; } })()",
                            new android.webkit.ValueCallback<String>() {
                                @Override
                                public void onReceiveValue(String value) {
                                    if (value != null && value.contains("started")) {
                                        pollPrintReady(jobName, 0);
                                        return;
                                    }
                                    if (value != null && value.contains("noprepare")) {
                                        // 旧前端没有切页入口：整篇打印兜底。
                                        startSystemPrint(jobName);
                                        return;
                                    }
                                    clearPrintMask();
                                }
                            });
                }
            });
        }
    }

    /* 前端切页进度轮询：print-ready 版面是异步准备的（等图片解码、量高、取奇/偶页），
     状态挂在 window.__nativePrintState 上；ok 才拉系统打印，fail 或超时就撤白底还原。 */
    private void pollPrintReady(final String jobName, final int attempt) {
        if (isFinishing() || this.webView == null) return;
        this.webView.evaluateJavascript("(window.__nativePrintState||'')", new android.webkit.ValueCallback<String>() {
            @Override
            public void onReceiveValue(String value) {
                String state = value == null ? "" : value.replace("\"", "");
                if ("ok".equals(state)) {
                    startSystemPrint(jobName);
                    return;
                }
                if ("fail".equals(state) || attempt >= 250) {
                    clearPrintMask();
                    return;
                }
                MainActivity.this.webView.postDelayed(new Runnable() {
                    @Override
                    public void run() {
                        pollPrintReady(jobName, attempt + 1);
                    }
                }, 80);
            }
        });
    }

    private void startSystemPrint(String jobName) {
        PrintDocumentAdapter adapter = this.webView.createPrintDocumentAdapter(jobName);
        // 锁死 A4 + 上下30px/左右20px（313/209 是边距的千分之英寸值）：前端按这个盒子切页，
        // 用户在弹窗里改纸张会让页块错位，所以连同这套参数一起传给系统（弹窗默认预选它）。
        PrintAttributes attributes = new PrintAttributes.Builder()
                .setMediaSize(PrintAttributes.MediaSize.ISO_A4)
                .setMinMargins(new PrintAttributes.Margins(209, 313, 209, 313))
                .setColorMode(PrintAttributes.COLOR_MODE_MONOCHROME)
                .setDuplexMode(PrintAttributes.DUPLEX_MODE_NONE)
                .build();
        ((PrintManager) getSystemService("print")).print(jobName, adapter, attributes);
    }

    private void clearPrintMask() {
        if (this.printMask != null) {
            this.root.removeView(this.printMask);
            this.printMask = null;
        }
        if (this.webView != null) this.webView.setBackgroundColor(Color.BLACK);
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus && this.printMask != null) {
            this.webView.evaluateJavascript(
                    "document.documentElement.classList.remove('print-ready')",
                    null);
            this.webView.setBackgroundColor(Color.BLACK);
            this.root.removeView(this.printMask);
            this.printMask = null;
        }
    }

    @Override
    public void onBackPressed() {
        if (this.webView == null) {
            super.onBackPressed();
            return;
        }
        // 只在正在作答时启用二次返回；查看答题记录（回顾态）直接按普通页面返回。
        this.webView.evaluateJavascript(
                "(function(){var b=document.body;if(!b||!b.classList.contains('quiz-page')||b.classList.contains('quiz-records-open'))return '0';var p=new URLSearchParams(location.search);return !b.classList.contains('quiz-history')&&!p.has('record')&&!p.has('submitted')?'1':'0';})()",
                new android.webkit.ValueCallback<String>() {
                    @Override
                    public void onReceiveValue(String value) {
                        if (value != null && value.contains("1")) {
                            showQuizBackConfirm();
                            return;
                        }
                        leaveWebPageOrFinish();
                    }
                });
    }

    private void showQuizBackConfirm() {
        if (backConfirmPending || isFinishing()) return;
        long now = System.currentTimeMillis();
        if (now - lastQuizBackAt < 1800L) {
            lastQuizBackAt = 0L;
            leaveWebPageOrFinish();
            return;
        }
        lastQuizBackAt = now;
        this.webView.evaluateJavascript(
                "(function(){var e=document.createElement('div');e.className='quiz-exit-hint';e.textContent='再按一次退出';document.body.appendChild(e);setTimeout(function(){if(e.parentNode)e.parentNode.removeChild(e);},1800);})()",
                null);
    }

    private void leaveWebPageOrFinish() {
        if (this.webView == null) {
            super.onBackPressed();
            return;
        }
        // 优先让页面 leaveQuizPage 处理（错题/回顾直达记录列表，避免回到已删题集）。
        this.webView.evaluateJavascript(
                "(function(){try{if(typeof window.leaveQuizPage==='function'){window.leaveQuizPage();return '1';}return '0';}catch(e){return '0';})()",
                new android.webkit.ValueCallback<String>() {
                    @Override
                    public void onReceiveValue(String value) {
                        if (value != null && value.contains("1")) return;
                        if (webView.canGoBack()) webView.goBack();
                        else MainActivity.super.onBackPressed();
                    }
                });
    }

    @Override
    protected void onDestroy() {
        this.executor.shutdownNow();
        super.onDestroy();
    }
}
