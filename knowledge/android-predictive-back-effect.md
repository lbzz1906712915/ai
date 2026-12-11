---
name: android-predictive-back-effect
description: 自家 Android App 子页面与抽屉统一走返回预览：按住缩成圆角卡片露出下层，整页子页面不描边
aliases: 预测性返回, 返回特效, 按住返回, predictive back, 页面缩小, 子页面不描边, 返回预览
type: feedback
scope: global
layer: active
created: 2026-12-02
updated: 2026-12-12
---

<!-- claim: id=C-1c4a6f kind=rule since=2026-12-02 links=C-f11347 -->
### 自家 App 全部开启系统预测性返回特效
各 App 的 AndroidManifest `<application>` 加 `android:enableOnBackInvokedCallback="true"`，返回统一走 OnBackPressedDispatcher / Compose BackHandler，不重写 onBackPressed。

**Why:** 2026-12-02 用户在红果短剧里看到返回手势按住不放时的收缩特效，要求保留并用到所有自家 App；这是 Android 13+ 自带的预测性返回，不是 App 自己画的动画。

**How to apply:** 新 App 建 manifest 时就打开；已开：方寸、浏览器、聆、AI资产。

<!-- claim: id=C-f11347 kind=judgment since=2026-12-02 links=C-9d5a10,C-1c4a6f -->
### 预览由组件库统一画，四个 App 的子页面与抽屉都接同一套
`FathomPageLayer` / `FathomBottomDrawer` 传 `predictiveBack` 即接管返回手势，预览只缩放 0.9、右移 10%、圆角 28dp，不淡出、不加透明。聆、方寸、AI资产、浏览器的子页面（含聆音源管理、浏览器扫一扫、AI资产文件阅读/组件详情/记忆整篇/隧道日志）都已接入，抽屉支持按住返回下让。

**Why:** 改判：原记「音乐子页是玻璃抽屉，不适用」被 2026-12-11 的统一覆盖——用户要求「聆app 没有加入这个特效，音源管理页也属于子页面」「需要同步到现在的开发的所有app子页面」。

**How to apply:** 新子页面直接用组件库页面层，别自己写转场；时长与曲线只在组件库改，页面里不另写。

<!-- claim: id=C-9d5a10 kind=rule since=2026-12-11 links=C-f11347 -->
### 整页子页面一律不描边，抽屉只描上沿
整页子页面不留外框，玻璃面板形态也一样，描边走 `FathomRim.None`；底部抽屉只描上沿，两侧和底部不画线。

**Why:** 用户「所有子页面都不应该有边框，比如音源管理页面是虽然是玻璃面板，但也不应该有边框，不然在返回预览的时候会出问题」，并单独要求底部抽屉「去掉两侧以及底部的边框」。

**How to apply:** 新页面默认无描边；要描边只用组件库的 `FathomRim` 参数，不要在页面里加 border。
