---
name: hyperos-wireless-debug-no-deeplink
description: HyperOS 第三方应用无法直达无线调试子页，唯一必达落点是开发者选项列表
type: reference
scope: global
created: 2026-09-19
updated: 2026-09-19
---

小米 HyperOS（V816 实测）设置应用对外只注册"开发者选项"一个入口；`SubSettings + :android:fragment` 机制即使带真类名也只落在开发者选项列表，错类名会静默回落到设置首页（intent resolve"成功"≠到达目标页）。第三方 APP 跳无线调试的唯一稳定落点=开发者选项页；目标设备尚未连接调试时干脆不跳转、只给文字指引。用户曾假设可直达子页，被真机复测推翻后确认按此定案。

**How to apply:** 任何要引导用户开无线调试的 APP 功能，跳转目标就写开发者选项并在 UI 配文字路径说明，不要再尝试 fragment 直达链或把"resolveActivity 成功"当成"到达子页"的证据；跨 ROM 行为可能不同，换机型需重测。
