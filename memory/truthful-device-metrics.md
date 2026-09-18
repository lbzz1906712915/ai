---
name: truthful-device-metrics
description: 设备指标必须来自真实系统数据
type: feedback
scope: global
created: 2026-09-11
updated: 2026-09-12
---

设备监控指标必须基于真实系统数据；无法读取时明确显示“不可用”或原因，不得填入估算值或把其他指标冒充目标指标。

**Why:** 估算值或错配指标会让设备状态展示失真。

**How to apply:** 接入 CPU、温度、内存、电量等指标时保留真实来源和可用性边界，读不到就明确说明。
