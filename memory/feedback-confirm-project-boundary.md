---
name: feedback-confirm-project-boundary
description: 功能归属拿不准时先核对项目定位并向用户确认，防止功能装错项目或过度设计
type: feedback
scope: global
created: 2026-09-06
updated: 2026-09-10
---

动手改功能前先核对"这是哪个项目、这功能对它重不重要"；不重要或归属拿不准时，必须先向用户确认再实现，不得把 A 项目的功能顺手做进 B 项目。

**Why:** 2026-09-06 把 Harness App 的任务消息提醒错误移植到了 Practice App，用户定性为严重失误——不清楚项目定位就动手会装错项目、造成功能过度设计。

**How to apply:** 收到功能修复/新增类任务时，第一句话先核对项目定位（Practice=备考系统、Harness App=Harness 客户端壳、守护/工具服务=基础设施）；判断不了重要性就带着疑惑向用户二次确认，并定期全局检查是否出现功能错装。
