---
name: android-ui-draft-first
description: Android 界面以网页草稿为唯一事实源并逐项映射落地
type: project
scope: global
created: 2026-09-12
updated: 2026-09-19
---

用户要求网页草稿作为界面唯一事实源，Android 页面必须逐元素映射到 XML/Kotlin，并在 360/390/412dp 下核对；实现前需先完成草稿和规格确认，确认后再改 APP。

边界（2026-09-18 用户原话确认）：dp/sp 映射流程只适用于最终落原生 XML/Kotlin 的页面；Practice 这类跑在 WebView 里的网页端，草稿与实现一律用 CSS px/盒模型/grid 轨道——"这是使用网页布局，所以要使用网页的一些尺寸和盒子"。落地阶段严格按已确认草稿执行，复用既有封装样式/组件与既有格式（自造统计格、自写纸样均被用户否回改回草稿与共享件）。

**Why:** APP 与草稿的结构、层级和间距出现过较大偏差，视觉近似不能替代可执行的 Android 设计参数。

**How to apply:** 先产出完整页面清单、可操作网页草稿和 Android 参数规格；确认后按控件树、尺寸、颜色、间距和真实交互逐项实现与验收。
