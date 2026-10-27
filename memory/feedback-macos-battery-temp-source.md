---
name: feedback-macos-battery-temp-source
description: 新版 macOS 电池实时温度在 AppleSmartBatteryPack 节点（单位 0.01°C），旧读取路径静默返回历史平均值
type: feedback
scope: global
created: 2026-10-26
updated: 2026-10-26
---

新版 macOS 的电池实时温度存放在 IORegistry 的 `AppleSmartBatteryPack` 节点，数值单位为 0.01°C；旧的电池节点路径只保留历史平均值，按旧路径读取不会报错，只会拿到一个看似正常的陈旧数值。

**Why:** 守护程序 Mac 指标温度显示不可用，排查发现旧路径数据源已失效但静默返回历史值——错误不抛异常，最容易误判为"读数正常、是展示层问题"。

**How to apply:** 在 Mac 上读取电池/硬件实时指标时，先确认数据节点是当前系统版本的实时源（温度用 AppleSmartBatteryPack、除以 100 得 °C），再用一个已知参照（如体感或第三方工具）核对数值合理性；不要因读取成功就认定数据新鲜。
