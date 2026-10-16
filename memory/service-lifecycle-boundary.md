---
name: service-lifecycle-boundary
description: Harness、守护程序和业务服务的生命周期必须分开管理
type: project
scope: global
created: 2026-09-11
updated: 2026-10-10
---
Harness、统一守护程序和被管理的业务服务是不同生命周期。更新或重启其中一层不能顺手杀掉另一层；代码变更后要单独重启对应进程，并分别核对进程、状态接口和 Harness 健康状态。

**Why:** 混用入口会中断用户会话，或出现代码已改但运行进程仍是旧版本。

**How to apply:** 先明确要重启哪一层，完成后逐层回读真实状态。
