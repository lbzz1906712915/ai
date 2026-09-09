---
name: dsh-archive-session-live-409
description: 凌晨定时精炼任务向归档会话注入消息使其常驻 Harness 进程，dsh-better 批量删除一律 409 session-live
type: project
scope: global
created: 2026-09-09
updated: 2026-09-09
---

DSH 每晚 02:00 的"记忆精炼"定时任务会向归档会话注入消息，注入过的会话其 agent 常驻在 Harness 进程内存里；dsh-better 对内存中驻留（agent 处于 running）的会话拒绝删除（409 session-live）。这是防误删的保护，不是故障。

**Why:** 2026-09-08 与 09-09 两晚实测：凌晨各注入 5 个，白天批量删除全部 409；Harness 进程不重启，驻留不消。2026-09-09 复验：purge 先 cancel 再 delete，cancel 被接受但驻留仍在，409 照旧。
**How to apply:** archive-learner 用 `POST /v1/archive/purge` 清理，遇返回 `error:"session-live"` 属预期：保留会话下次重试，或先重启 Harness 网页服务清掉内存驻留（会中断当前会话，需用户同意）；不要绕过接口强删文件。
