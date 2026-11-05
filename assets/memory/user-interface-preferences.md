---
name: user-interface-preferences
description: 界面先用可操作草稿确认，再按目标平台真实参数落地，避免教程式 UI 文案
type: user
scope: global
created: 2026-10-10
updated: 2026-10-10
---
界面交互调整先提供可操作网页草稿确认；滑动必须是真实拖拽、带边界并可中断。原生 Android 页面先定义 dp/sp、颜色、圆角、布局和控件树，再逐项映射到 XML/Kotlin；WebView 页面按 CSS px 和网页盒模型实现。

产品 UI 不主动放“点击、滑动、双指缩放、点节点展开”等教程式提示，说明留在设计文档或口头说明中。确认后的草稿是实现与验收依据。
