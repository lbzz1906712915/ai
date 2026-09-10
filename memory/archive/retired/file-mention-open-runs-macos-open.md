---
name: file-mention-open-runs-macos-open
description: 聊天文件提及在手机壳内拦截并交给守护 APP 打开，避免落到 Mac
type: feedback
scope: global
created: 2026-09-08
updated: 2026-09-10
---

# 聊天文件链接的完整链路与壳内拦截点

**Fact:** GUI 聊天里的文件 chip / 文件提及点击后走 `session.openWorkspacePath` RPC（dsh-client-connection 的通用 RPC，页面级 `fetch` POST，URL 形如 `…/api/session/openWorkspacePath`，body 是 `{type:"client-request",rpcId,method:"session/openWorkspacePath",payload:{args:{…path}}}`），最终在 Mac 端执行 macOS `open` 命令——文件开在电脑上，手机端无反应。**路径的嵌套层级随 GUI 版本变过两次**：0.1.2-alpha.5 起实测在 `payload.args.request.path`（多一层 `request`），更早是 `payload.args.path`，拦截器必须三层都认（`payload.path` / `payload.args.path` / `payload.args.request.path`），否则取到空路径按无效放行、请求漏到 Mac（2026-09-08 深夜踩过：壳拦截器命中了请求却取不到路径，文件静默开在 Mac 上，手机毫无反应且 GUI 无报错）。

**Why:** 文件提及渲染在 deliverables 插件（`chatFileMentions.forClosing` → `producedFileMentions`，title=绝对路径、aria-label=「打开 …」、chip 行有 `data-produced-files-row`），openFile 回调固定发 RPC，没有平台分支；壳 WebView 的 shouldOverrideUrlLoading 只管导航，拦不到这种 JS 发起的 RPC。

**How to apply:** 手机壳要改文件跳转，最稳的拦截点是壳内注入 JS 包一层 `window.fetch`（RPC 晚绑定 `globalThis.fetch`，替换生效；URL 对象要读 `href` 不是 `url`）。**报文以 api 网关实测为准：method 带命名空间前缀 `session/openWorkspacePath`，路径层级见上（现状 `payload.args.request.path`）——只认单一层级会拦截失败、请求漏到 Mac**（2026-09-08 两次踩坑：先用 `payload.path` 漏一次；后只认 `payload.args.path` 又漏一次，GUI 升级把嵌套加了一层）。假应答必须是网关封套 `{type:"server-response",rpcId:<回显请求的>,result:{ok:true,value:{opened:true}}}`，否则 GUI 报 invalid server-response envelope；壳里别弹 alert（会双重弹窗），取不到路径就放行原请求。桥函数（`window.__dshNativeOpenFile`）要按**调用时**解析（wrapper 里 `typeof nativeOpen==='function'?nativeOpen:window.__dshNativeOpenFile`）：若按注入时闭包固化，onPageFinished 顺序变化会让它拿到 undefined 而静默放行。转 `com.lbzz.servicemanager.action.OPEN_FILE`（包名 `com.lbzz.servicemanager`，extra `path`=绝对路径）交给守护 APP 阅读器；手机 Android ID 必须在 `/Users/mac/.dsh/practice-device-allowlist`（读请求实时重读文件，加完即生效，两台设备 38bbbe16b994c569/b03a66d85b6472f0 已登记，2026-09）。

**Bal 坑（Android 14+/HyperOS V816）：** WebView 的 JS 回调跑在后台线程，直接 `startActivity` 会被 BAL 静默拦截（logcat 报 `Background activity launch blocked! callingUidProcState: TOP_SLEEPING`，result code 102）——必须 `runOnUiThread` 再启动；锁屏灭屏时（procState TOP_SLEEPING）即使主线程也拦，真实使用（亮屏+前台点击）才能过。`window.__DSH_TRANSPORT__` 实测只有 `{ownsHost:true}`、无 fetch，此前怀疑的 transport 覆盖不成立；壳已开 `WebView.setWebContentsDebuggingEnabled(true)`，chrome inspect 经 `adb forward tcp:XXXX localabstract:webview_devtools_remote_<pid>` 可直查页面 JS 状态（socket 名要看 `/proc/net/unix`）。

**测试礼仪：** 平板（c43806ba）是用户正在用的设备，安装/重启壳会打断它；`dsh_android_build_install` 不指定 device_serial 会装到所有在线设备——测试一律带 `device_serial` 指定手机（7PZHLB6DQKXWYDJN）。
