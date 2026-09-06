---
name: android-build-environment-diagnosis
description: Android 壳构建依赖守护程序注入的完整 Java/Gradle/SDK 环境，直接在 Agent shell 构建可能找不到 Java
type: project
scope: global
created: 2026-09-05
updated: 2026-09-05
---

**Why:** 本机 Android 壳此前能正常构建；本次失败不是项目代码或 Gradle 工程问题，而是直接执行时没有继承守护程序提供的 Java、Gradle 和 Android SDK 环境。守护程序的构建入口能够正确注入这些环境，手动复现同样环境后构建成功。

**How to apply:** Android 项目优先走守护程序的构建安装入口；若需要直接构建，先从项目资料或守护程序配置读取并设置完整 Java/Gradle/Android SDK 环境，不要仅凭系统 PATH 判断开发环境不存在。构建完成后只静默安装，不自动启动 App。
