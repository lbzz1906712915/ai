---
name: dsh-harness-update-pipeline-pnpm
description: Harness 更新必须走受管 pnpm 流程并以启动可用性校验为准，失败自动回退
type: project
scope: global
created: 2026-09-19
updated: 2026-10-10
---
Harness 更新不能用 npm、手改安装树或只看进程是否存在。应由受管更新器统一安装并锁定整套相互依赖的 DSH 包，重启后同时确认进程稳定、首页可用且无新增启动错误；任何一项失败都恢复原版本。

**Why:** pnpm 依赖树、插件与宿主版本耦合，混装时可能出现“进程还在但新会话不可用”。

**How to apply:** 更新前核对插件兼容性，更新后做真实新会话和首页窄验证；修复行为优先走配置或正式源码，不直接改安装产物。
