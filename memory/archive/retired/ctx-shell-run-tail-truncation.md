---
name: ctx-shell-run-tail-truncation
description: ctx.shell.run 只留尾部窗口，大 JSON 会被切成中段导致解析失败；插件取大响应改用 spawnSync 直连
type: reference
scope: global
created: 2026-09-07
updated: 2026-09-10
---

# ctx-shell-run-tail-truncation（reference）

## 事实
Agent 插件里 `ctx.shell.run`（dsh-subprocess-local `OutputCollector`）只保留内存尾部窗口：stdout 超上限后整块丢头、尾部上滑，`result.stdout.text` 变成中段切片，`JSON.parse` 报 "Unexpected token/non-whitespace character"（位置 3-4 = 切在数字/键中间）。完整输出在 `result.stdout.spillPath` 落盘文件里。

## 原因
收集器为防内存膨胀保留尾部窗口是设计行为；插件把它当完整响应用是误用。

## 如何应用
- 插件要拿大 JSON（HTTP 响应、日志）：不用 ctx.shell.run + JSON.parse；改 `spawnSync('curl', [数组参数], {encoding:'utf8', maxBuffer:64MB})` 直连（memory-recall-package 同款模式），无 shell 引号问题。
- 已修：`~/.dsh/.agent-presets/ai-agent/dsh-tool-service.mjs`（dsh_market_query 等 6 工具全部改 spawnSync，2026-09-07 经 dsh_plugin_persist 持久化）；插件在会话启动时加载，改动重启会话/服务后生效。
- 快速判别：报错位置 3-4 + 响应 >30KB → 就是这个。
