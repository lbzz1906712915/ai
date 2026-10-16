---
name: android-webview-wide-html-zoom-scroll
description: WebView 横向滚动必须产生真实内容溢出，缩放不能用 transform 冒充
type: reference
scope: global
created: 2026-09-19
updated: 2026-10-10
---
WebView 宽内容能否左右拖，先看文档的 `scrollWidth` 是否真的大于视口；`transform:scale` 只改变绘制，不改变可滚动宽度。需要真实溢出时用 `zoom`，并避免 overview 把页面重新缩回屏宽。

**How to apply:** 先量 `scrollWidth` 与 `clientWidth`，再调整 WebView 设置；桌面截图不能替代真机触摸验证。
