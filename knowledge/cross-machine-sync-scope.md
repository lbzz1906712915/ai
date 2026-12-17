---
name: cross-machine-sync-scope
description: 跨机同步只同步记忆；会话归执行端不同步，只读或单条导出
aliases: 同步范围, 会话同步, 记忆同步, 跨机同步
type: feedback
scope: global
layer: active
created: 2026-12-18
updated: 2026-12-18
---

<!-- claim: id=C-7d8b09 kind=judgment since=2026-12-18 links=- -->
### 跨机同步记忆，不同步会话
记忆可以跨机同步；会话不跨机同步，只归执行端，需要时只读查看或单条导出，其他本机状态不动。

**Why:** 用户认为把 Mac 端会话同步给 Windows 会把 Mac 的上下文拿去执行任务，容易出错；记忆则可以同步。

**How to apply:** 做跨机同步或迁移时只处理记忆；会话只读或单条导出，不要整库拷贝、双向合并或自动迁移。

