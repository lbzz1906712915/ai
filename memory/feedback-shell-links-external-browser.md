---
name: feedback-shell-links-external-browser
description: Android 壳内不打开网页，所有外链交系统浏览器；window.open/target=_blank 曾被静默丢弃是文件跳转失灵的根因
type: feedback
scope: global
created: 2026-09-08
updated: 2026-09-08
---

壳应用（HarmonyOS/Android WebView 壳）不承担网页浏览职责：任何非本机网关的 http/https 链接和自定义 scheme 一律 `ACTION_VIEW` 交给外部浏览器；`target="_blank"` / `window.open` 也要显式转交，不能静默丢弃。

**Why:** 用户明确要求禁用壳内链接打开（2026-09-06，HarmonyOS Practice 壳文件跳转功能失灵的根因就是 target="_blank" 被 WebView 静默丢弃）。
**How to apply:** 新建或修改任何壳应用的导航/链接处理时，默认实现外部浏览器转交；不要再做壳内 WebView 浏览页。
