---
name: guard-app-file-share-and-upload
description: 守护 APP 文件分享与上传契约——POST /api/v1/files/upload 落 ~/AI/.tmp、SEND 分享收 EXTRA_STREAM、流式上传必须先写完正文再取响应码、adb 模拟分享须用 APP 自己的 file:// URI、文件页 JPG 走 raw 拉字节加 ImageView
type: project
scope: global
created: 2026-11-07
updated: 2026-11-07
---

**上传路由**：`POST /api/v1/files/upload?name=` 是端上→电脑的文件上传入口，落盘到 `~/AI/.tmp/`，重名自动加时分秒后缀不覆盖，上限 128MB（超限 413），鉴权走 X-Android-ID 设备允许清单（`Project/guard/state/practice-device-allowlist`，每次现读改了即生效）。自述已同步补录四处：control.py HELP、图谱「文件」类别、openapi.yaml、tests/test_control.py 的 routes 断言（74 条）。新增管理面接口沿用这套自述补录惯例。

**系统分享接收**：MainActivity 注册 `android.intent.action.SEND` intent-filter（mimeType `*/*`、singleTop 配合 onNewIntent），收到 EXTRA_STREAM 后先把 content 流拷到 cacheDir 临时文件（名字用 `queryDisplayName` 查 OpenableColumns.DISPLAY_NAME，查不到兜底 `share-<时间戳>.<类型后缀>`），再经 resolvedBase 上传（局域网默认通道；base 是隧道发送失败时顺手 reprobeLan 回探局域网）。临时文件在上传回调里删，不能用 finally——上传线程还要读它。

**流式上传先写完正文再取响应码**：HttpURLConnection 在 `setFixedLengthStreamingMode` 下必须先把 `outputStream` 写完再调 `getResponseCode`，否则服务器按 Content-Length 读字节撞 EOF（okio "unexpected end of stream"），端上无崩溃无日志、Toast 只报一句传输失败，极难定位。**Why:** getResponseCode 一调就开始冲刷，正文没写完就取码，服务器读满 Content-Length 字节时读到的是半截。**How to apply:** 先 `outputStream.use { in.copyTo(it) }` 写完正文，再取 responseCode。

**adb 模拟分享的 URI 权限坑**：目标 APP 无权读他人的 file:// URI（scoped storage）。**Why**：`am start --eu EXTRA_STREAM file:///sdcard/Download/...` 这种「分享」APP 打开流就是 Permission Denied，看起来像功能坏了其实是测试方法错。**How to apply**：测试文件放 APP 自己 external files 目录 `/sdcard/Android/data/com.lbzz.servicemanager/files/`。file:// 下 queryDisplayName 拿不到名属预期，真实文件管理器 content:// 才有真名。

**文件页 JPG 预览**：openFile 按扩展名进 IMAGE_EXTS（jpg/jpeg）分支，经 raw 接口拉字节到 cacheDir，`inJustDecodeBounds` 量宽高后按视口上限 2048px 算 inSampleSize 采样解码进 reader_image ImageView；下载或解码失败回退 reader_text 给如实文案，不留假恢复入口。
