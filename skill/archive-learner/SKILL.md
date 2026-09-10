---
name: "archive-learner"
description: "把已归档会话提炼为长期记忆，并在确认记忆写入成功后清理原会话。"
---

# 归档会话提炼

适用于用户要求整理归档会话、把历史对话形成记忆、或清理已经学完的归档会话。

## 归档处理策略

- 目标策略：处理所有已归档的会话；先提炼并核对长期记忆，成功后自动删除对应归档会话。
- 不按归档日期筛选；只要当前归档清单中存在，就纳入处理范围。当天仍在运行或可能继续变化的会话不得提前删除。
- 本技能正文不会自行定时运行；必须由 DSH 的定时任务、外部调度器或用户触发本技能。没有配置调度器时，不得声称已经自动执行。
- 自动执行也必须遵守失败保留：正文不可读、记忆写入未核对、会话仍在运行或删除接口报错时，保留该会话并记录待下次重试。

## 接口约定（全部走统一守护 127.0.0.1:8888）

1. 列归档清单：`GET /v1/archive/sessions`。返回归档会话与提炼标记（`extracted`、`memoryFiles`、`extractedAt`），已提炼过的会话直接跳过，不要重复提炼。
2. 读干净正文：`GET /v1/archive/digest?sessionId=<id>&maxMessages=200`。返回已过滤注入段（运行时快照、压缩摘要、记忆召回、system-reminder）的分角色消息；`splicedCopies` 是收件箱副本计数，`truncated:true` 时需要更全正文就加大 `maxMessages`（上限 500）重取。不要自行解析 zstd 会话文件。
3. 写前查重：`POST /v1/memory/dupcheck`，body `{"facts":["..."]}`。`duplicate:true` 时按 `matches` 里的文件更新原事实，不新建近重复条目。
4. 写后自检：`POST /v1/memory/verify`，body `{"files":["..."]}`。`checks` 里有 `ok:false`（如 frontmatter 缺失、`why-how-required`、`indexed-in-memory`）必须先修复再进入清理环节。
5. 记台账：`POST /v1/archive/ledger`，body `{"sessionId":"...","memoryFiles":["..."],"note":"..."}`。删除前把会话 ID 与记忆文件落档；`GET /v1/archive/ledger` 回读；提炼作废用 `{"sessionId":"...","memoryFiles":[...],"remove":true}`。

## 先核对

1. `GET /v1/archive/sessions` 拿清单，只处理 `headerFound:true` 且尚未 `extracted` 的会话；不要直接猜测文件名或把普通历史会话当归档会话。
2. 逐个用 digest 读正文，判断是否有长期复用价值：用户偏好、稳定方法论、已确认的项目边界或不可由接口/文档表达的事实。
3. 已有等价记忆只更新原事实，不新建近重复条目；过程日志、当前状态、端口、路径、令牌、缓存和临时结论不写入记忆。

## 提炼与写入

- 每个会话只提炼少量原子事实，优先 2–4 条，避免整段转录。
- 蒸馏结论被后续实测推翻时，当天更新原文档并在 **Why:** 里写明反证；禁止另建新文档让新旧结论并存。
- 记忆遵守 engramory：事实单独放文件，`MEMORY.md` 只放一个指针；`feedback`/`project` 类型必须有 `**Why:**` 与 `**How to apply:**`。
- 写入顺序：写文件 → dupcheck 确认无近重复 → verify 确认结构合格 → ledger 落档，全部通过才处理原会话。
- 任一步失败或正文可读但事实不确定时，保留原会话，不得删除。
- 若归档会话明确为空（digest `messageCount:0` 且 `headerFound:false`），不提炼记忆，直接进入清理环节删除；删除失败仍保留并记录失败。

## 清理规则

只有在记忆已经成功写入、verify 通过、且用户已要求清理，或本技能已按"每日归档策略"自动运行时，才永久删除对应归档会话。使用 `POST /v1/archive/purge`，body `{"sessionIds":["..."]}`（1–50 个）。接口编排（2026-09-10 定稿）：先 delete——未挂进程的归档会话直接成功，挂载中的走插件官方卸载后删；仅当被拒才 cancel 并重试一次；仍拒才由守护排后台任务（延迟约 20 秒自动重启 Harness 并逐个补删，重启会中断当时驻留的所有对话，调之前先收尾手头工作）。响应里 `willRetryAfterRestart:true` 的条目无需重调，等补删完成即可；`deletedCount` 与预期一致才算清理成功。删除前确认 ledger 已记录该会话的记忆文件。未明确要求删除且未配置每日调度时只提炼、不清理。

禁止把密码、令牌、Cookie、私钥、设备密钥或整段会话原文写入长期记忆。上述接口由统一守护提供；守护不可达时先报告缺口，不自行解析内部存储并执行不可逆删除。
