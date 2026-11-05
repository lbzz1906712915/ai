---
name: dsh-archive-learner-daemon-scheduler
description: 归档提炼必须使用独立、未归档的专用会话，失败时保留原会话
type: project
scope: global
created: 2026-09-10
updated: 2026-11-05
---
归档提炼的触发统一登记在守护调度器，不再依赖 Harness 自动化提醒；提炼任务必须投递到专用会话，不能把提示注入已有工作会话；专用会话本身不能归档。提炼按 `archive-learner` 技能执行（该技能已随 Harness 退役于 2026-11-05 删除，链路被 `pi-session-distill` 与 `trae-learner` 接管，记忆落笔约定由 AGENTS.md 与 verify 闸门保障），正文不可读、记忆未核对或删除失败时保留原归档会话并等待下次重试。

2026-10-30 实测更新：Harness 已整体退役，守护侧只剩 `/v1/archive/digest` 与 `/v1/archive/ledger` 两个接口，"列归档会话"与批量删除随 Harness 应用下线（`/v1/archive/sessions` 回 404）。提炼对象曾改为 PI 会话（调度器 `pi_distill` 每日 03:00 开专用 PI 会话）；2026-11-05 PI 连根退役后 `pi_distill` 任务与 `pi-session-distill` 技能均已删除，自动提炼现只剩 `trae-learner`（TRAE 会话）一条链路，台账仍复用同一份 `archive-ledger.json`。

**Why:** 注入既有会话会造成冷恢复和删除冲突，专用未归档会话能隔离自动任务与用户工作。反证（2026-10-26 实测）：Harness 自动化系统在 10-25 前后停止运行，注册在其中的每日提炼任务成为孤儿不再触发，"触发可由 Harness 承接"的旧结论已被推翻，任务已在新调度器重建。

**How to apply:** 调度状态只看当前系统实测；任务成败以台账和清理结果为准，不以“已投递”代替完成。
