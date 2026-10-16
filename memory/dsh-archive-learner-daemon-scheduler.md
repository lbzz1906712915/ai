---
name: dsh-archive-learner-daemon-scheduler
description: 归档提炼必须使用独立、未归档的专用会话，失败时保留原会话
type: project
scope: global
created: 2026-09-10
updated: 2026-10-10
---
归档提炼的触发可以由 Harness 的自动化提醒承接，但提炼任务必须投递到专用会话，不能把提示注入已有工作会话；专用会话本身不能归档。提炼按 `archive-learner` 技能执行，正文不可读、记忆未核对或删除失败时保留原归档会话并等待下次重试。

**Why:** 注入既有会话会造成冷恢复和删除冲突，专用未归档会话能隔离自动任务与用户工作。

**How to apply:** 调度状态只看当前系统实测；任务成败以台账和清理结果为准，不以“已投递”代替完成。
