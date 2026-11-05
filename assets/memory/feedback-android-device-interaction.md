---
name: feedback-android-device-interaction
description: Android 设备操作默认读 UIAutomator 控件树，截图只在结构化信息不足时降级使用
type: feedback
scope: global
created: 2026-08-29
updated: 2026-10-29
---
操作 Android 设备时优先用 ADB UIAutomator 读取 text、content-desc、resource-id、bounds，动作后再读一次控件树验证；只有控件树缺失或表达不了纯图标、自绘界面、颜色、视觉布局与实际渲染时才截图，并尽量缩小范围。

**Why:** 用户要减少截图带来的图片传输与 Token 消耗，也更信任结构化事实而不是像素。

**How to apply:** 排查 App 界面先取控件树；截图是降级手段，不是默认路径。
