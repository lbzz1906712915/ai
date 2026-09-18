---
name: service-lifecycle-boundary
description: Harness 与守护程序的生命周期必须分离
type: project
scope: global
created: 2026-09-11
updated: 2026-09-12
---

Harness 与 8888 守护程序必须独立运行；业务服务重启不能连带终止 Harness，守护程序代码更新应单独重启守护进程，并核对进程、状态接口和 Harness 健康状态。

**Why:** 混用重启入口会中断连接，并造成代码已修改但运行进程仍是旧版本。

**How to apply:** 明确区分业务服务重启和守护进程重启；更新后同时确认守护已加载、Harness 仍健康、状态接口出现新结果。
