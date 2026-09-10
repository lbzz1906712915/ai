---
name: supervisor-handoff-avoids-sigterm
description: 解耦/接管守护进程的子服务时，切换期绝不能走守护自身的 SIGTERM 重启路径，必须用 kill -9 + launchd 自动拉起
type: feedback
scope: global
created: 2026-08-31
updated: 2026-09-10
---
给常驻监督进程"换代码/交接子进程"时，不要用它自己的优雅重启（SIGTERM/kickstart）：它的 shutdown 处理器会按进程组杀掉全部子进程，连带交接到一半的服务（甚至杀死操作者自己的会话宿主）。

**Why:** 2026-08-31 给 DSH 守护解耦 Harness 时发现：守护 stop_proc 用 killpg，而操作会话本身就跑在被监督的 Harness 进程树里，走 SIGTERM 重启 = 自杀式切换；kill -9 不触发 shutdown，子进程全部存活，launchd KeepAlive 秒级拉起新实例接管，才是零中断切换路径。

**How to apply:** 给监督进程换代码：先写好新代码并过测试 → `kill -9` 旧实例 → launchd 拉起新实例按端口/命令行认领存活子进程 → 再用一次 `kickstart -k` 验证新 shutdown 行为。凡是被"谁的子进程"问题卡住时，先查进程组和 shutdown 处理器，再动手。
