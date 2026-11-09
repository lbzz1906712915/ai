---
name: guard-app-file-share-and-upload
description: 守护 APP 文件分享与上传契约——POST /api/v1/files/upload 落 ~/AI/.tmp、SEND/SEND_MULTIPLE 分享收 EXTRA_STREAM、文件页下载到手机公共下载目录、每日缓存清扫内置 onResume、分享面板条目名靠 intent-filter 的 android:label、流式上传必须先写完正文再取响应码、adb 模拟分享须用 APP 自己的 file:// URI、文件页 JPG 走 raw 拉字节加 ImageView
type: project
scope: global
created: 2026-11-07
updated: 2026-11-08
---

**上传路由**：`POST /api/v1/files/upload?name=` 是端上→电脑的文件上传入口，落盘到 `~/AI/.tmp/`，重名自动加时分秒后缀不覆盖，上限 128MB（超限 413），鉴权走 X-Android-ID 设备允许清单（`Project/guard/state/practice-device-allowlist`，每次现读改了即生效）。自述已同步补录四处：control.py HELP、图谱「文件」类别、openapi.yaml、tests/test_control.py 的 routes 断言（74 条）。新增管理面接口沿用这套自述补录惯例。

**系统分享接收**：MainActivity 注册分享 intent-filter（mimeType `*/*`、singleTop 配合 onNewIntent），收到 EXTRA_STREAM 后先把 content 流拷到 cacheDir 临时文件（名字用 `queryDisplayName` 查 OpenableColumns.DISPLAY_NAME，查不到兜底 `share-<时间戳>.<类型后缀>`），再经 resolvedBase 上传（局域网默认通道；base 是隧道发送失败时顺手 reprobeLan 回探局域网）。临时文件在上传回调里删，不能用 finally——上传线程还要读它。

**分享入口要声明两个 action**：11-07 只声明了 `ACTION_SEND`，11-08 用户报"分享页找不到守护 App"，实测源码与 17:35 装机包的 AXML 都带着 SEND 声明，缺的是多选路径。**Why:** Android 里相册/文件管理器多选分享发的 action 是 `ACTION_SEND_MULTIPLE`（EXTRA_STREAM 装 ArrayList），只声明 SEND 的组件对这条 intent 不匹配，面板压根不列你。**How to apply:** SEND 与 SEND_MULTIPLE 各一个 intent-filter（都带 DEFAULT 与 `*/*`），`handleOpenIntent` 两个 action 都路由进 `handleSendIntent`；多选按列表逐个拷缓存逐个上传，结果计数用 AtomicInteger + AtomicReference 收齐 total 再 Toast（回调在后台线程，不能靠 var 捕获），单文件仍回显电脑侧路径。

**分享面板里的条目名靠 intent-filter 的 label**：App 本体叫"AI"（`android:label`，10-29 从"服务管理"改的），面板里只写"AI"+盾牌图标，用户按"守护"找就以为功能没了。**How to apply:** 两个分享 filter 都加 `android:label="AI·传到电脑"`，只改分享面板里那一行的显示名，桌面名与其余行为不动。

**流式上传先写完正文再取响应码**：HttpURLConnection 在 `setFixedLengthStreamingMode` 下必须先把 `outputStream` 写完再调 `getResponseCode`，否则服务器按 Content-Length 读字节撞 EOF（okio "unexpected end of stream"），端上无崩溃无日志、Toast 只报一句传输失败，极难定位。**Why:** getResponseCode 一调就开始冲刷，正文没写完就取码，服务器读满 Content-Length 字节时读到的是半截。**How to apply:** 先 `outputStream.use { in.copyTo(it) }` 写完正文，再取 responseCode。

**文件页下载到手机**：多选编辑栏在「分享」右侧有「下载」（`edit_download` → `downloadSelectedFiles()`），走现成的 `GET /api/v1/files/raw` 拉字节，落点用 `MediaStore.Downloads`（`RELATIVE_PATH=DIRECTORY_DOWNLOADS`，Android 10+ 免存储权限、同名由系统自动改名）；Android 9 及以下没这套接口，落 `getExternalFilesDir(DIRECTORY_DOWNLOADS)` 并在 Toast 里报真实路径，不为此申请权限。目录不给下载、失败只报原因。**Why:** 分享是把字节交给系统面板（微信等作接收方），跟"存成手机本地文件"是两件事，共用一条 raw 链路但落点完全不同。**How to apply:** 加同类动作按钮就照 editbar 现有五个（全选/重命名/分享/下载/压缩/删除）的 32dp + marginStart 6dp + pressScale 口径挂，别另造一套样式。

**分享图标既不能像上传也不能像下载**：`ic_share` 第一版用 Lucide share（托盘 + 向上箭头），用户读成「上传」；第二版换成 log-out（方框 + 向右箭头），用户读成"下载按钮倒过来"，两版都被否。**How to apply:** 最终定案 Lucide **share-2**（Android 系统级分享符号：源点分出两条连线接两个接收点，circle 在 VectorDrawable 里用两段弧 `M3 12 a3 3 0 1 0 6 0 a3 3 0 1 0 -6 0 Z` 拼闭合圆）——不带任何上下方向箭头才不会被误读；取图形用 lucide 官方 API（`https://lucide.dev/api/icons/<name>`），图标一律矢量、描边 2、round 端点。

**adb 模拟分享的 URI 权限坑**：目标 APP 无权读他人的 file:// URI（scoped storage）。**Why**：`am start --eu EXTRA_STREAM file:///sdcard/Download/...` 这种「分享」APP 打开流就是 Permission Denied，看起来像功能坏了其实是测试方法错。**How to apply**：测试文件放 APP 自己 external files 目录 `/sdcard/Android/data/com.lbzz.servicemanager/files/`。file:// 下 queryDisplayName 拿不到名属预期，真实文件管理器 content:// 才有真名。

**文件页 JPG 预览**：openFile 按扩展名进 IMAGE_EXTS（jpg/jpeg）分支，经 raw 接口拉字节到 cacheDir，`inJustDecodeBounds` 量宽高后按视口上限 2048px 算 inSampleSize 采样解码进 reader_image ImageView；下载或解码失败回退 reader_text 给如实文案，不留假恢复入口。

**每日缓存清扫内置在 App**：`onResume` 调 `maybeCleanCache()`，用 `SharedPreferences("cache-cleaner").lastCleanDay`（yyyy-MM-dd）判"今天清过没有"，后台线程扫 `cacheDir` 与 `cacheDir/share`：删 `share-in-*`、`reader-img-*`、`preview-*.pdf`、share 目录下全部导出副本，`*.apk` 只删 7 天前的旧包；**mtime 在最近 30 分钟内的文件一律跳过**（正在预览的 PDF、正在上传的副本还被人拿着），公共下载目录（「下载」按钮写的用户文件）不碰；**静默执行，不弹 Toast**（用户 2026-11-08 明确要求不打扰），真删了东西只在 logcat 留一行 `cache-clean`。**Why:** 分享导出副本与 APK 下载副本原本没有任何删除逻辑（只有图片/PDF 挂在离开阅读页的 onLeave 上，进程被划掉就不跑），缓存会一直涨；而这类客户端自身节律不该占用守护排班的定时任务。**How to apply:** App 里"每天一次"的自维护一律走「回前台 + 本地日期标记」，别加服务端任务；新增任何落 `cacheDir` 的一次性文件都要给它归属的前缀并补进这份清扫清单，否则就是永久残留。
