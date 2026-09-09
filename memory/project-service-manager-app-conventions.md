---
name: project-service-manager-app-conventions
description: 守护 APP（DSHServiceManager）用户确认的机制约定：接口翻译词典放守护 /help dict、接口类型三色标识
type: project
scope: global
created: 2026-09-09
updated: 2026-09-09
---

**Fact:** 守护 APP 两条用户确认的机制约定：
1. 接口中文名翻译不放 APP 内置字典，由守护程序 `/help dict` 提供词典，APP 日志行按词典动态翻译（practice 的斜杠路径、工具服务的 Memory→"记忆"等都走词典）。
2. 接口类型后带通道标识，三色区分：隧道=琥珀、局域网=绿、本地=灰（用户要求局域网与隧道颜色必须不同）；类型列要留出空间不被隧道行挤压。

**Why:** 2026-09-08 APP 多轮迭代中用户逐条确认：词典集中放守护可随 /help 更新、APP 不用发版；通道三色让用户一眼分清流量走哪条链路。

**How to apply:** 迭代该 APP 或同类运维界面时：新增接口先补守护词典而不是硬编码中文；通道/链路标识沿用三色语义；改类型列时验证手机单列布局下不被换行挤压。
