---
name: agent-context-budget
description: 执行熔断按客观重复特征拦而非调用次数：同参数重发/同处反复改/同目标反复看/只改 .tmp 脚本/连续无新目标；定位阶段连查几十次不拦
aliases: 工具轮次, 盲扫, 禁扫区, 改小问题跑很多轮, 熔断误伤
type: feedback
scope: global
created: 2026-11-21
updated: 2026-11-21
---

<!-- claim: id=C-bccf1f kind=judgment since=2026-11-21 links=- -->
### 改代码前先用检索定位文件（不靠固定索引文件）
改代码前先用 `guard(op="search")` 按关键词定位到具体文件，再读那一个文件，不用 glob/grep 全仓盲扫。

<!-- claim: id=C-4fbcc8 kind=judgment since=2026-11-21 links=- -->
### 禁扫区（`assets/runtime`、`Core/state`、`.tmp`…
禁扫区（`assets/runtime`、`Core/state`、`.tmp`、`build`、`node_modules`、`target`、其他会话的 `.db`）在 `agents/opencode/plugins/loop-fuse` 里机械拦截：read/glob/grep 直接被拒，shell 只放 tail/head/ls/du/find 这类不灌上下文的用法。

<!-- claim: id=C-d82f7f kind=judgment since=2026-11-21 links=- -->
### 执行熔断不按调用次数拦，只按客观重复特征拦（2026-11-21 改）
"一轮调满 30 次零写入就拦"已作废：长任务定位阶段本来就该连着调几十次，实测一次任务 21 次拦截里 20 次是这条连环误伤。现在硬拦只认重复与空转——同参数重发、同处反复改、同目标反复看仍零写入、只改 .tmp 脚本而源码零改动、连续无新目标无写入；"还没落笔"降为每 80 次提醒一次，不封顶。

**Why:** 2026-11-21 用户反馈：一个只调界面模糊强度的小改动跑了 200 多轮工具调用、8 次上下文压缩、120 万输入 token，还没开始写代码。但反过来的误伤更贵：按次数拦会在读最后一段准备动笔时打断，越拦越连环。

**How to apply:** 接到任务先想"这在哪个目录的哪个文件"，用 `guard(op="search")` 定位后直接读；被禁扫拦住就换定位路径，不要找绕法。判据阈值见 `agents/opencode/gates.json` 的 fuse 段。
