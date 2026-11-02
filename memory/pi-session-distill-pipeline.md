---
name: pi-session-distill-pipeline
description: PI 会话提炼与自动任务的落点：Pi 无内置定时任务，守护调度器每日 03:00 开专用会话提炼并清原文
type: project
scope: global
created: 2026-10-30
updated: 2026-10-30
---
PI 会话是 JSONL 文件（`~/AI/agents/pi/sessions/<工作区>/<时间>_<uuid>.jsonl`）：读正文用 `GET /api/v1/pi/session?id=`，删除用 `POST /api/v1/pi/session/delete`，两者回环免鉴权；提炼台账复用 `POST /v1/archive/ledger`（与 Harness 时代同一份 `~/AI/memory/archive-ledger.json`）。Harness 时代的"列归档会话"接口（`/v1/archive/sessions`）已随 Harness 应用下线（404），所以提炼对象改为 PI 会话。

PI 本身**没有内置定时任务功能**（无 cron/schedule）。自动提炼由守护调度器任务 `pi_distill`（每天 03:00）承担：到点开一个**专用新会话**，把技能 `pi-session-distill` 指给它，等它跑完并把成败记进运行流水。专用会话跳过 `working=true` 的会话（含它自己），记忆写入并 verify 通过、记了台账才删原文；正文不可读、核对不过或删除报错都保留原文等下一班。

**Why:** 提炼是判断题，只有模型做得了；守护负责"什么时候开这个会"这类机械活。旧方案依赖已退役的 Harness 自动化与归档清单接口，实际早就不触发；不换落点就等于没有自动提炼。

用户裁定（2026-10-30）：专用会话提炼完把自己删掉是可以接受的，不算违规；只要台账记了本班条目，即使回包中断、报错，`pi_distill` 也判成功（判定逻辑在 `guard/pi_distill.py` 的 `_ledger_hits`，只认本班开始时间之后写入的台账条目）。

**How to apply:** 需要自动跑会话提炼时改调度器里的 `pi_distill` 任务与 `pi-session-distill` 技能，不要再找 Harness 归档链路；判断某条会话是否已被提炼，看台账，不看"已投递"；任务成败以台账和清理结果为准。
