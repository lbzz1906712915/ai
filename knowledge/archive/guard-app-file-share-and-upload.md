---
name: guard-app-file-share-and-upload（已退役）
description: 守护 App 文件分享与上传：阅读页看图/SVG 预览走守护侧 PNG、下载分享、安装包分发、上传与缓存清理
aliases: 文件分享, 上传, EXTRA_STREAM, 分享进来的文件
type: project
scope: global
status: archived
created: 2026-11-20
updated: 2026-11-20
---

> 2026-11-20 退役：这类开发经验属「代码里随时能查到」的实现细节，不进现行记忆；原文留档仅供取证，不作现行口径。



<!-- claim: id=C-5f4f88 kind=judgment since=2026-11-07 links=- -->
### 上传路由
**上传路由**：`POST /api/v1/files/upload?name=` 是端上→电脑的文件上传入口，落盘到 `~/AI/.tmp/`，重名自动加时分秒后缀不覆盖，上限 128MB（超限 413），鉴权走 X-Android-ID 设备允许清单（`Core/state/practice-device-allowlist`，每次现读改了即生效）。自述已同步补录四处：control.py HELP、图谱「文件」类别、openapi.yaml、tests/test_control.py 的 routes 断言（74 条）。新增管理面接口沿用这套自述补录惯例。

<!-- claim: id=C-ec5625 kind=judgment since=2026-11-07 links=- -->
### 系统分享接收
**系统分享接收**：MainActivity 注册分享 intent-filter（mimeType `*/*`、singleTop 配合 onNewIntent），收到 EXTRA_STREAM 后先把 content 流拷到 cacheDir 临时文件（名字用 `queryDisplayName` 查 OpenableColumns.DISPLAY_NAME，查不到兜底 `share-<时间戳>.<类型后缀>`），再经 resolvedBase 上传（局域网默认通道；base 是隧道发送失败时顺手 reprobeLan 回探局域网）。临时文件在上传回调里删，不能用 finally——上传线程还要读它。

<!-- claim: id=C-3974ef kind=judgment since=2026-11-07 links=- -->
### 分享入口要声明两个 action
**分享入口要声明两个 action**：11-07 只声明了 `ACTION_SEND`，11-08 用户报"分享页找不到守护 App"，实测源码与 17:35 装机包的 AXML 都带着 SEND 声明，缺的是多选路径。**Why:** Android 里相册/文件管理器多选分享发的 action 是 `ACTION_SEND_MULTIPLE`（EXTRA_STREAM 装 ArrayList），只声明 SEND 的组件对这条 intent 不匹配，面板压根不列你。**How to apply:** SEND 与 SEND_MULTIPLE 各一个 intent-filter（都带 DEFAULT 与 `*/*`），`handleOpenIntent` 两个 action 都路由进 `handleSendIntent`；多选按列表逐个拷缓存逐个上传，结果计数用 AtomicInteger + AtomicReference 收齐 total 再 Toast（回调在后台线程，不能靠 var 捕获），单文件仍回显电脑侧路径。

<!-- claim: id=C-a4eb20 kind=judgment since=2026-11-07 links=- -->
### 分享面板里的条目名靠 intent-filter 的 label
**分享面板里的条目名靠 intent-filter 的 label**：App 本体叫"AI"（`android:label`，10-29 从"服务管理"改的），面板里只写"AI"+盾牌图标，用户按"守护"找就以为功能没了。**How to apply:** 两个分享 filter 都加 `android:label="AI·传到电脑"`，只改分享面板里那一行的显示名，桌面名与其余行为不动。

<!-- claim: id=C-ee2405 kind=rule since=2026-11-07 links=- -->
### 流式上传先写完正文再取响应码
**流式上传先写完正文再取响应码**：HttpURLConnection 在 `setFixedLengthStreamingMode` 下必须先把 `outputStream` 写完再调 `getResponseCode`，否则服务器按 Content-Length 读字节撞 EOF（okio "unexpected end of stream"），端上无崩溃无日志、Toast 只报一句传输失败，极难定位。**Why:** getResponseCode 一调就开始冲刷，正文没写完就取码，服务器读满 Content-Length 字节时读到的是半截。**How to apply:** 先 `outputStream.use { in.copyTo(it) }` 写完正文，再取 responseCode。

<!-- claim: id=C-3e6532 kind=judgment since=2026-11-07 links=- -->
### 文件页下载到手机
**文件页下载到手机**：多选编辑栏在「分享」右侧有「下载」（`edit_download` → `downloadSelectedFiles()`），走现成的 `GET /api/v1/files/raw` 拉字节，落点用 `MediaStore.Downloads`（`RELATIVE_PATH=DIRECTORY_DOWNLOADS`，Android 10+ 免存储权限、同名由系统自动改名）；Android 9 及以下没这套接口，落 `getExternalFilesDir(DIRECTORY_DOWNLOADS)` 并在 Toast 里报真实路径，不为此申请权限。目录不给下载、失败只报原因。**Why:** 分享是把字节交给系统面板（微信等作接收方），跟"存成手机本地文件"是两件事，共用一条 raw 链路但落点完全不同。**How to apply:** 加同类动作按钮就照 editbar 现有五个（全选/重命名/分享/下载/压缩/删除）的 32dp + marginStart 6dp + pressScale 口径挂，别另造一套样式。

<!-- claim: id=C-e65230 kind=rule since=2026-11-07 links=- -->
### 分享图标既不能像上传也不能像下载
**分享图标既不能像上传也不能像下载**：`ic_share` 第一版用 Lucide share（托盘 + 向上箭头），用户读成「上传」；第二版换成 log-out（方框 + 向右箭头），用户读成"下载按钮倒过来"，两版都被否。**How to apply:** 最终定案 Lucide **share-2**（Android 系统级分享符号：源点分出两条连线接两个接收点，circle 在 VectorDrawable 里用两段弧 `M3 12 a3 3 0 1 0 6 0 a3 3 0 1 0 -6 0 Z` 拼闭合圆）——不带任何上下方向箭头才不会被误读；取图形用 lucide 官方 API（`https://lucide.dev/api/icons/<name>`），图标一律矢量、描边 2、round 端点。

<!-- claim: id=C-02d761 kind=fact since=2026-11-07 links=- -->
### adb 模拟分享的 URI 权限坑
**adb 模拟分享的 URI 权限坑**：目标 APP 无权读他人的 file:// URI（scoped storage）。**Why**：`am start --eu EXTRA_STREAM file:///sdcard/Download/...` 这种「分享」APP 打开流就是 Permission Denied，看起来像功能坏了其实是测试方法错。**How to apply**：测试文件放 APP 自己 external files 目录 `/sdcard/Android/data/com.lbzz.servicemanager/files/`。file:// 下 queryDisplayName 拿不到名属预期，真实文件管理器 content:// 才有真名。

<!-- claim: id=C-2f0c83 kind=rule since=2026-11-09 links=- -->
### 预览底色一律黑（2026-11-09 用户定）
**预览底色一律黑（2026-11-09 用户定）**：阅读页三块预览面 reader_image／reader_pdf／reader_web 的 background 统一 `@color/bg`（纯黑），不再用 `@color/white` 亮色；只改容器底色——PDF 页位图仍按白纸渲染（`bmp.eraseColor(WHITE)`，纸面即内容），HTML/SVG 文档自带的白底属文档配色也不强改，透明 PNG 落在黑底上看得到轮廓。

<!-- claim: id=C-51ff8b kind=rule since=2026-11-09 links=- -->
### 图片预览缩放用开源件，别自己造轮子（2026-11-09 用户点名，两轮自研踩坑后定案）
**图片预览缩放用开源件，别自己造轮子（2026-11-09 用户点名，两轮自研踩坑后定案）**：依赖 `com.davemorrissey.labs:subsampling-scale-image-view-androidx:3.10.0`（Maven Central 直取），阅读页 `reader_image` 是本地薄封装 `ImageZoomView`（`app/src/main/java/com/lbzz/servicemanager/ImageZoomView.kt`）——分块解码、捏合缩放、双击、平移全交库，本地只补**手势仲裁**：`dispatchTouchEvent` 里第二指落下或已放大（scale>minScale×1.02）时，向**整条祖先链** requestDisallowInterceptTouchEvent(true) 并调 `MainActivity.setImageGestureLock`（借 overlay.verticalIntent 这条现成闸门），抬手交还——不这么做，捏合的横向位移会被 SwipeOverlay 当成「右滑回聊天页」把整页划走，看着就是图片消失。**缩放边界必须显式放开**（2026-11-09 用户报"放到等宽、缩到等高就顶死"）：库默认地板＝整图适配、天花板＝4×屏幕密度，所以 `ImageZoomView` 里 `minScale=0.05f`、`maxScale=12f`（绝对倍率）、`setPanLimit(PAN_LIMIT_CENTER)`（拖拽只要求图心不出屏）；初始显示不靠默认值，在 `onReady` 里 `setScaleAndCenter(自己算的适配倍率, 图心)` 落一次整图居中（用户已动手就不落，免得打断捏合）。3.10.0 的 API 陷阱：`setScaleAndCenter` 收的是 **float 倍率不是 ScaleType 常量**；`setMinimumScaleType`/`setPanLimit` 没有公开 getter，Kotlin 只能调 setter 不能用属性赋值；喂图口径：这版 `ImageSource` **没有 file(File) 工厂**，用 `ImageSource.uri(Uri.fromFile(f))`；BitmapFactory 能读出宽高的格式直接喂原文件（库自己分块采样，原图不进内存），读不出的（heic/heif/avif/tif/tiff）先用 ImageDecoder 解一张 ≤2048px 的图再压成 PNG 副本喂进去，副本名 `reader-img-conv-*.png`（前缀归每日清扫器已覆盖），离开阅读页连原下载副本一起删。自研两轮的教训留档：① 兜底不能与 fit 互相调用（clampAndApply→resetToFit→clampAndApply 无限回环＝点图即 StackOverflowError 闪退）；② 兜底要「直接落适配矩阵」，且 width/height 或 intrinsic 无效时一律不碰矩阵（那时算出的矩形是退化的，intersects 永远假）。

<!-- claim: id=C-a99f8d kind=rule since=2026-11-09 links=- -->
### 文件页图片预览（2026-11-09 盘点补齐，不止 JPG）
**文件页图片预览（2026-11-09 盘点补齐，不止 JPG）**：openFile 按扩展名分流——
- `IMAGE_EXTS`＝jpg/jpeg/png/bmp/gif/webp/ico：`decodePreviewBitmap` 第一腿 BitmapFactory，`inJustDecodeBounds` 量宽高后按视口上限 2048px 算 inSampleSize 采样，解进 reader_image ImageView；gif 只显首帧；
- heic/heif/avif/tif/tiff（同样在 IMAGE_EXTS）：BitmapFactory 读不出才走第二腿 `decodePreviewBitmap`→`ImageDecoder.decodeBitmap(src, OnHeaderDecodedListener)`，回调里 setTargetSize 按 2048px 上限，解出的位图压成 PNG 副本再喂分块解码器；**API 28+ 才有**，minSdk 26/27 直接按解码失败处理；注意监听器接口名是 **OnHeaderDecodedListener**（没有 OnHeaderInfoListener，decodeBitmap 也没有 (Source,int,int) 之外带尺寸的重载）；
- `SVG_EXTS`＝svg：系统位图解码器不吃矢量，raw 拉原文本 `loadDataWithBaseURL(mime="image/svg+xml")` 交给 reader_web WebView，关 JS、不给文件访问，退场 `loadUrl("about:blank")` 释放（不落缓存副本，清扫器无需新增前缀）。
下载或解码失败一律回退 reader_text 给如实文案（不再写死"JPG"），不留假恢复入口。iconFor 的图片图标后缀与 IMAGE_EXTS 同步（含 svg）。

<!-- claim: id=C-0f9da4 kind=rule since=2026-11-08 links=- -->
### 每日缓存清扫内置在 App
**每日缓存清扫内置在 App**：`onResume` 调 `maybeCleanCache()`，用 `SharedPreferences("cache-cleaner").lastCleanDay`（yyyy-MM-dd）判"今天清过没有"，后台线程扫 `cacheDir` 与 `cacheDir/share`：删 `share-in-*`、`reader-img-*`、`preview-*.pdf`、share 目录下全部导出副本，`*.apk` 只删 7 天前的旧包；**mtime 在最近 30 分钟内的文件一律跳过**（正在预览的 PDF、正在上传的副本还被人拿着），公共下载目录（「下载」按钮写的用户文件）不碰；**静默执行，不弹 Toast**（用户 2026-11-08 明确要求不打扰），真删了东西只在 logcat 留一行 `cache-clean`。**Why:** 分享导出副本与 APK 下载副本原本没有任何删除逻辑（只有图片/PDF 挂在离开阅读页的 onLeave 上，进程被划掉就不跑），缓存会一直涨；而这类客户端自身节律不该占用守护排班的定时任务。**How to apply:** App 里"每天一次"的自维护一律走「回前台 + 本地日期标记」，别加服务端任务；新增任何落 `cacheDir` 的一次性文件都要给它归属的前缀并补进这份清扫清单，否则就是永久残留。

<!-- claim: id=C-b99ef5 kind=rule since=2026-11-20 links=C-a99f8d -->
### SVG 预览包居中壳，阅读页关掉外壳翻页
**SVG 预览包居中壳，阅读页关掉外壳翻页**（2026-11-20，覆盖 C-a99f8d 里「SVG 直接 loadDataWithBaseURL 当文档」那一条）：
- `SvgPane` 不再把 SVG 当文档直接加载：手机 WebView 没有 viewport meta 会退回 980px 布局视口，图贴左上、下面留一大片空白。改成 `svgViewerHtml()` 包一层最小 HTML——viewport meta 让版心等于屏宽，`html{height:100%}`＋`body{min-height:100%;display:flex;align-items:center;justify-content:center}`，`svg{display:block;width:100%!important;height:auto!important;max-height:100vh}`；WebView 开 `setSupportZoom(true)` 与 `builtInZoomControls`、`displayZoomControls=false`，不加缩放按钮、不拦触摸。
- `GuardApp` 的 `HorizontalPager` 在 `nav.top.id` 以 `reader:` 开头时置 `userScrollEnabled=false`：阅读页里的横拖与双指缩放要被 WebView 完整拿到，否则捏合到一半被 pager 当翻页抢走、直接跳回聊天页（与 C-51ff8b 的图片手势仲裁同一类坑，这次坑在 Compose pager 而不是 SwipeOverlay）。
- 独立 SVG 文件本身（不经 App 直接打开）靠根上 `width:100%;height:100%` 铺满视口，再让 `preserveAspectRatio` 默认的 xMidYMid meet 把图上下居中；固有 `width/height` 属性保留给不吃 CSS 的看图器当内在尺寸。

**Why:** 用户要的是「点开就居中、能双指放大、放大后能左右拖」，而直接加载 SVG 在手机上既贴左上又矮，放大时横向位移还会被外壳翻页吃掉。

**How to apply:** 以后再往阅读页塞可缩放/可拖动内容（HTML、PDF、图片），都按这两条走：内容自己吃手势（原生缩放，不写拦截脚本），外壳翻页在 `reader:` 路由下关掉；页面里不要加缩放按钮或顶栏底栏。

<!-- claim: id=C-7b9459 kind=rule since=2026-11-20 links=C-b99ef5 -->
### SVG 预览别套 HTML 壳
**SVG 预览别套 HTML 壳**（2026-11-20 实测，覆盖 C-b99ef5 里「包一层最小 HTML」那条）：`SvgPane` 把 SVG 拼成 `text/html` 再 `loadDataWithBaseURL` 喂 WebView，页面白屏/黑底什么都不显示；同一台机同一条 WebView 以 `image/svg+xml` 直接加载同一份 SVG 一直正常。居中不在 App 侧加壳，交给 SVG 根上的 `width:100%;height:100%`＋`preserveAspectRatio`（默认 xMidYMid meet）自己算。
**Why:** 用户报「图片打不开了」，就是这一步套壳引起的；白屏的具体是哪条 CSS 没再逐条拆（浏览器里同一套壳显示正常，说明是 WebView 的 HTML 内联 SVG 布局差异，不值得为它加调试代码）。
**How to apply:** 阅读页看图只走「原文 + mime=image/svg+xml」；要换呈现形态先在真机上点开确认不白屏，别把 WebView 当桌面浏览器使。

<!-- claim: id=C-7afefa kind=rule since=2026-11-20 links=C-7b9459,C-b99ef5 -->
### 图表在 WebView 里的看图口径
**图表在 WebView 里的看图口径**（2026-11-20 真机三次迭代，覆盖 C-7b9459「别套 HTML 壳」那条）：阅读页看图必须 `text/html` 壳 + `<img src="data:image/svg+xml;base64,…">`。直接把 SVG 当文档（`mime=image/svg+xml` + `loadDataWithBaseURL`）是白屏，用户连报两次；往 HTML 里内联 `<svg>` 也是白屏。尺寸按图自身更短的那一边贴屏：`w>=h` 用 `height:100vh;width:auto`，否则 `width:100vw;height:auto`，并写 `max-width:none;max-height:none`——按 `width:100%` 铺开时 1020×548 的横图在手机只剩 210dp 高，用户判为「特别的小」。
**Why:** 按屏宽铺开横图不可读；用 flex 垂直居中配溢出内容会把超出部分推到可视区外且滚不回去（用户报「上半截完全没显示」）。图片靠文档流从左上角起排，横向溢出天然可滑，不需要居中容器。
**How to apply:** 读 SVG 根上的 `width`/`height`（锚 `\s`，别把 `stroke-width` 认成 `width`），读不出退 viewBox，再退横图；archify 产物根上有 `data-reader-fit="intrinsic-height"` 可作对照。双指缩放只靠 WebView 原生手势（`setSupportZoom(true)`、`displayZoomControls=false`），不加脚本、不加按钮。

<!-- claim: id=C-033ee5 kind=rule since=2026-11-20 links=C-7afefa -->
### WebView 里 vh 与百分比高度算成 0
**WebView 里 vh 与百分比高度算成 0**（2026-11-20 实测，覆盖 C-7afefa 里那条尺寸口径）：方寸阅读页的 WebView（Android 14 / 430dpi 平板，loadDataWithBaseURL 传 text/html）里 `height:100vh`、`100dvh`、`html{height:100%}` 全部算成 `0px`，图变 0×0，用户看到的就是白屏；`innerHeight`/`visualViewport.height` 都正常是 772，唯独单位和百分比取不到。换 `article{position:fixed;inset:0;overflow:auto}` 撑视口，盒高是实打实的 772px，子元素 `height:100%` 正常算出 1437×772，横向滚 1043px。
**Why:** 三次盲改都是在这上面翻车：按屏宽铺开嫌小、改 vh 又白屏，根因是这套 WebView 不支持视口相对长度，不是 CSS 写错。
**How to apply:** 给 WebView 的 HTML 壳撑满视口只用 `position:fixed;inset:0`，别用 `vh`/`vw`/`html{height:100%}`。排查这类「白屏还是布局」先开 `WebView.setWebContentsDebuggingEnabled(true)`，`adb forward tcp:9302 localabstract:webview_devtools_remote_<pid>`，再用 CDP `Runtime.evaluate` 读 `getBoundingClientRect`/`getComputedStyle`——比截图猜快得多，记得查完把调试开关删掉。

<!-- claim: id=C-c93582 kind=rule since=2026-11-20 links=C-b99ef5,C-7b9459,C-7afefa,C-033ee5 -->
### SVG 看图统一走守护侧 PNG 预览
**SVG 看图统一走守护侧 PNG 预览**（2026-11-20 用户定，覆盖 C-b99ef5 / C-7b9459 / C-7afefa / C-033ee5 里的 WebView 口径）：阅读页删掉整条 SVG WebView 腿（`SvgPane`、`svgViewerHtml`、`svgIntrinsicSize`），改由守护侧接口 `GET /api/v1/files/preview?path=&width=` 用无头 Chromium 把 SVG 截成 PNG（`guard/imaging.py`，按路径+mtime_ns+大小+宽度做 sha1 缓存，`refresh=1` 强刷，默认 2048 宽、高按 SVG 固有比例、透明底），App 端拿到位图和普通图片共用同一个 `ImagePane`/`ZoomableImage`：初始按图更短一边贴屏、捏合放大、放大后拖动、缩小后仍居中。

- 为什么不在端上渲：archify 产物样式全压在 `<style>` 里（CSS 变量、`color-mix()`、`:is()`、属性选择器、77 个 class），非浏览器渲染器（Coil/SVG-android 等）画出来是无样式黑块；WebView 又要复刻一遍 PNG 那套缩放居中，两套行为永远对不齐。
- 为什么不传 `--user-data-dir`：本机实测带它会渲完图也不退出、进程挂到超时；`--default-background-color=00000000` 用来保留透明底。
- 冷启约 0.7~2.5s，必须缓存；缓存目录 `config.SVG_PREVIEW_DIR`（默认 `STATE_DIR/svg-preview`），纯缓存，删了只会重渲。

**Why:** 用户要求「SVG 和 PNG 的看图合并成一套，以 PNG 那边为准」——PNG 那套缩小后居中、手势不被外层翻页抢走；给 SVG 再写第二套只会再次分叉。

**How to apply:** 以后 App 里任何矢量或特殊格式的看图，都先在守护侧换成位图再下发，端上只留 `ImagePane` 一条腿；`/api/v1/files/preview` 只收 SVG（位图直接用 `/api/v1/files/raw`），新增格式在 `imaging.py` 里扩后缀，不要端上各写一套。
