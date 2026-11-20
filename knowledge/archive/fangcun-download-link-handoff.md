---
name: fangcun-download-link-handoff（已退役）
description: 方寸承接下载链接（VIEW http/https，不带 BROWSABLE 以保默认浏览器仍是「浏览器」App），进来后在聊天页底部给「下载
aliases: 方寸, 下载链接, 默认浏览器, 下载到电脑, BROWSABLE
type: project
scope: global
status: archived
created: 2026-11-20
updated: 2026-11-20
---

> 2026-11-20 退役：这类开发经验属「代码里随时能查到」的实现细节，不进现行记忆；原文留档仅供取证，不作现行口径。



<!-- claim: id=C-7f9052 kind=judgment since=2026-11-17 links=- -->
### 入口（2026-11-17 用户定）
**入口（2026-11-17 用户定）**：别的 App 点链接时，「打开方式」里能选到「方寸·下载到电脑」。选方寸后不渲染网页——只在聊天页输入区上方挂一条「下载到电脑」（带 host 副标题与关闭钮），点一下才调 `POST /api/v1/browser/download` 让守护去抓，落 `~/AI/.tmp/`（回执 `name`/`expiresDays` 与「浏览器」App 里点下载同一套）。抓完自动收条，失败只把原因留成聊天页 notice，条不动可再点。

<!-- claim: id=C-1b4545 kind=judgment since=2026-11-17 links=- -->
### 默认浏览器保持「浏览器」App
**默认浏览器保持「浏览器」App**：`GuardComposeActivity` 的这条 intent-filter 只有 `VIEW` + `DEFAULT` + `http`/`https`，**故意不带 `BROWSABLE`**。带 BROWSABLE 才会被系统认成浏览器候选（「默认应用 · 浏览器」会列出方寸），不带则只在别的 App 发的普通 `ACTION_VIEW` 里出现。方寸的浏览页 2026-11-17 已整体搬到独立「浏览器」App，方寸不再声明 `MAIN` + `APP_BROWSER`。

<!-- claim: id=C-5a4c2e kind=judgment since=2026-11-17 links=- -->
### 落点与状态
**落点与状态**：Activity 只把链接写进 `ui/shell/GuardLaunch.kt` 的 `LinkDownload.pending`，外壳 `LaunchedEffect` 见它非空就滑回第 1 页（下载条挂在聊天页），聊天页渲染 `LinkDownloadBar`。冷启动才认外链（`savedInstanceState == null`），Activity 重建不会把用户关掉的条又拉回来。

**Why:** 用户要的是"链接进来先问一句"而不是自动抓——方寸没有浏览能力，抢着抓等于替用户做了决定；同时明确不许因此把方寸做成默认浏览器候选。

**How to apply:** 以后再加"接一类外链"的入口，先定它是不是浏览器身份：是就走 `BROWSABLE` + `APP_BROWSER`，不是就只留 `DEFAULT` 并用 intent-filter 的 `android:label` 把条目名写成「方寸·××」。

<!-- claim: id=C-cbf074 kind=rule since=2026-11-17 links=- -->
### 方寸里的链接要开成浏览器自己的任务（2026-11-17 用户报「浏览器跟方寸合并到一个应用、切不回来」）
**方寸里的链接要开成浏览器自己的任务（2026-11-17 用户报「浏览器跟方寸合并到一个应用、切不回来」）**：`openLink` 里开 http(s) 链接必须同时做两件事，缺一件就出症状——

<!-- claim: id=C-bcae0f kind=judgment since=2026-11-17 links=- -->
### setPackage("com.lbzz.browser")
- `setPackage("com.lbzz.browser")`：方寸自己也声明了 `VIEW` + `http/https`（承接下载链接那一路），不点名就弹「打开方式」，还可能落回方寸自己的下载条；
- `FLAG_ACTIVITY_NEW_TASK`：不带它浏览器会挂进方寸的任务栈，最近任务只剩一张卡、切出去回不来。浏览器有自己的 taskAffinity，NEW_TASK 落成独立任务，再点链接复用同一个、不叠新的。

<!-- claim: id=C-9a2b38 kind=judgment since=2026-11-17 links=- -->
### 统一入口是 `ui/shell/GuardLinks.kt` 的 `openIn…
统一入口是 `ui/shell/GuardLinks.kt` 的 `openInBrowser(context, url)`：点名包名失败（浏览器没装）才退回带 `CATEGORY_BROWSABLE` 的通用 VIEW（同样不会落回方寸）。H5 插件页的站外跳转也走它，别再各自写 `startActivity(Intent(ACTION_VIEW, ...))`。
