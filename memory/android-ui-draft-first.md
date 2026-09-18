---
name: android-ui-draft-first
description: Android 界面以网页草稿为唯一事实源并逐项映射落地
type: project
scope: global
created: 2026-09-12
updated: 2026-09-13
---

用户要求网页草稿作为界面唯一事实源，Android 页面必须逐元素映射到 XML/Kotlin，并在 360/390/412dp 下核对；实现前需先完成草稿和规格确认，确认后再改 APP。

**Why:** APP 与草稿的结构、层级和间距出现过较大偏差，视觉近似不能替代可执行的 Android 设计参数。

**How to apply:** 先产出完整页面清单、可操作网页草稿和 Android 参数规格；确认后按控件树、尺寸、颜色、间距和真实交互逐项实现与验收。
