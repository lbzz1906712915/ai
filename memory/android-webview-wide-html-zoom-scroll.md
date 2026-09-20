---
name: android-webview-wide-html-zoom-scroll
description: WebView 宽 HTML 横滑三前提：文档真超视口、缩放用 zoom 不用 transform:scale、useWideViewPort 开而 overview 关
type: reference
scope: global
created: 2026-09-19
updated: 2026-09-19
---

Android WebView 里宽内容能否左右拖，取决于文档是否真的比视口宽：`transform:scale` 只改绘制不改占位宽度，`scrollWidth` 不会变大，横滑依旧无效；预览缩放必须用 `zoom`。阅读器侧要 `useWideViewPort=true` 且 `loadWithOverviewMode=false`（overview 开着会自动缩到屏宽，缩完就没有可滑距离）。DOM 层实测（394 视口）：改前 scrollWidth=394，改后 1214、真滑距 +820px；手指触摸滚动的最终一跳在桌面无法验证，用户未回报真机结果。

**How to apply:** 排查 WebView"滑不动"先量 scrollWidth vs clientWidth 再改设置；凡需产生真实溢出的缩放一律 zoom；该结论同样适用于守护 APP HTML 阅读器与 Practice 壳等 WebView 承载页。
