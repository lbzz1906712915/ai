---
name: feedback-shell-links-external-browser
description: Android/HarmonyOS 壳不承担网页浏览，外链显式交给系统浏览器
type: feedback
scope: global
created: 2026-09-08
updated: 2026-10-10
---
壳应用内的非本机网关 http/https 链接和自定义 scheme 统一交给系统浏览器；`target=_blank` 与 `window.open` 也必须显式转交，不能静默丢弃。

**Why:** WebView 对新窗口的默认处理可能直接丢掉链接，壳内再做浏览页又会混淆产品边界。

**How to apply:** 修改壳导航时只保留业务页面 WebView，外链走系统 `ACTION_VIEW`。
