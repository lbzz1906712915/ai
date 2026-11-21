---
name: agent-context-budget
description: 小任务也要少工具轮次：先看 MAP.md 定位文件，禁扫区不碰，一轮内超 30 次只查不写就落笔
aliases: 工具轮次, 盲扫, 禁扫区, 改小问题跑很多轮
type: feedback
scope: global
created: 2026-11-21
updated: 2026-11-21
---

<!-- claim: id=C-bccf1f kind=judgment since=2026-11-21 links=- -->
### 改代码前先看 `~/AI/MAP.md`（模块表 + Core/guard 逐文…
改代码前先看 `~/AI/MAP.md`（模块表 + Core/guard 逐文件索引）定位文件，再读那一个文件，不用 glob/grep 全仓盲扫。

<!-- claim: id=C-4fbcc8 kind=judgment since=2026-11-21 links=- -->
### 禁扫区（`assets/runtime`、`Core/state`、`.tmp`…
禁扫区（`assets/runtime`、`Core/state`、`.tmp`、`build`、`node_modules`、`target`、其他会话的 `.db`）在 `agents/opencode/plugins/loop-fuse` 里机械拦截：read/glob/grep 直接被拒，shell 只放 tail/head/ls/du/find 这类不灌上下文的用法。

<!-- claim: id=C-d82f7f kind=judgment since=2026-11-21 links=- -->
### 一轮里工具调用超过 30 次且零写入也会被拦（exploreOnly，每拦一次放…
一轮里工具调用超过 30 次且零写入也会被拦（exploreOnly，每拦一次放宽 10 次），逼着先落笔再继续。

**Why:** 2026-11-21 用户反馈：一个只调界面模糊强度的小改动跑了 200 多轮工具调用、8 次上下文压缩、120 万输入 token，还没开始写代码。

**How to apply:** 接到任务先想"这在哪个目录的哪个文件"，用 MAP.md 直接定位；被禁扫拦住就换定位路径，不要找绕法。

