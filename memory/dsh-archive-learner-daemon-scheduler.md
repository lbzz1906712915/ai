---
name: dsh-archive-learner-daemon-scheduler
description: 每日自动提炼的根治方案：停用 dsh-better 注入式定时任务，改用守护侧专用会话调度（/v1/archive/learner），绝不注入既有会话
type: project
scope: global
created: 2026-09-10
updated: 2026-09-10
---

会话被莫名挂载进进程、第二天删除 409 的源头是 dsh-better 的定时任务（hb1"记忆精炼"，02:00）：它把提示词 followup 注入主工作区 root 会话，无人值守时会把归档会话"冷恢复"挂载。2026-09-10 已停用该任务，替代方案是守护进程内置调度：每天 03:30 往守护自建的专用提炼会话发 archive-learner 任务（`GET /v1/archive/learner` 看状态，`POST /v1/archive/learner/run` 手动触发），专用会话每晚复用、不进归档清单、不积累驻留。

**Why:** 实测链路：冷恢复的归档会话挂进进程后，dsh-better 0.5.5 的 detach（agents.get→agent.ctx.fiber→dispose）在 dsh 0.1.2-alpha.5 上对挂载会话一律失败（dispose-failed 警告从未出现在任何日志，受控复现：新建会话跑完一轮即 409，cancel 后仍 409），只有重启 Harness 清掉挂载才能删。新会话自建方案（session/create + session/prompt）已全链路跑通：守护投递→技能执行→台账落档→purge 收尾，且消息带 `source:{kind:"plugin"}` 的注入痕迹为零。

**How to apply:** 改每日提炼行为时改 `unified_daemon/learner.py`（触发时刻 env `DSH_LEARNER_TIME`，开关 `DSH_LEARNER_ENABLED`，状态落 `~/.dsh/archive-learner-state.json`）；不要在 dsh-better 里重建 cron 任务——它的投递机制（root 会话注入/冷恢复）天生违反"绝不注入既有会话"。purge 对驻留会话仍可能触发重启补删（会中断当时对话），所以调度时刻选凌晨 03:30。
