---
name: dynamic-device-identity
description: 设备识别以守护端实时发现和物理序列号为准
type: project
scope: global
created: 2026-09-11
updated: 2026-09-12
---

设备识别应以守护程序实时设备列表、当前在线机型和物理序列号为准，不依赖可能变化的无线调试地址、别名或旧缓存。

**Why:** 无线地址和别名会变化，历史值会把状态、安装目标或繁忙判断指向错误设备。

**How to apply:** 安装、状态展示和繁忙状态判断统一使用动态发现结果，物理序列号作为稳定标识。
