---
name: "trae-learner"
description: "把 TRAE 自动生成的会话记忆提炼为长期记忆，靠台账去重增量处理，不删除任何原文件。"
---

# TRAE 会话记忆提炼

适用于定时任务「每日 TRAE 提炼」触发，或用户要求把 TRAE 历史会话整理成长期记忆。原料是 TRAE 自己落盘的结构化摘要，本技能只读取、不清洗、不删除。

## 原料与清单

- 原料位置：`~/.trae-cn/memory/projects/<项目>/<YYYYMMDD>/session_memory_<会话ID>.jsonl`，每行一条 JSON，字段含 `intent` / `actions` / `outcome` / `learned` / `message_summary_time` / `message_id`。已是结构化摘要，直接读，不要解析 TRAE 的原始会话存储。
- 清单靠扫目录：遍历上述路径收集会话文件；跨项目都要扫，不按日期筛，只要文件存在就纳入范围。
- 增量靠台账水位：台账（见接口约定）里 `trae-<会话ID>-<message_id>` 的 message_id 是该会话上次处理到的水位。文件里有比水位更新的行才处理；整份文件都已过水位的会话直接跳过，不重复提炼。
- 当天仍在运行或可能继续变化的会话（最后一行 `message_summary_time` 距今不足 1 小时）本轮跳过，留到下次。
- 正在执行本提炼的会话自身不得作为提炼对象。

## 接口约定（优先 MCP 工具，兜底走统一守护 127.0.0.1:8888）

1. 回读台账：`guard_archive_ledger_get`（或 `GET /v1/archive/ledger`），返回按 sessionId 键控的字典，用于算水位与去重。
2. 写前查重：`guard_memory_dupcheck`（或 `POST /v1/memory/dupcheck`，body `{"facts":["..."]}`）。`duplicate:true` 时按 `matches` 更新原事实文件，不新建近重复条目。
3. 写后自检：`guard_memory_verify`（或 `POST /v1/memory/verify`，body `{"files":["..."]}`）。`checks` 里有 `ok:false`（frontmatter 缺失、`why-how-required`、`indexed-in-memory` 等）必须先修复再落台账。
4. 记台账：`guard_archive_ledger_set`（或 `POST /v1/archive/ledger`，body `{"sessionId":"trae-<会话ID>-<本轮最后一行 message_id>","memoryFiles":[...],"note":"..."}`）。sessionId 只允许字母数字与连字符（冒号会被接口以"格式非法"拒绝），会话 ID 与 message_id 均为十六进制串，用连字符拼接不会歧义。无价值会话记 `memoryFiles: []` 且 note 写明判定依据（空列表不带 note 会被接口拒绝）。

## 先核对

1. 扫目录拿清单，按台账水位算出待处理会话与待处理的消息行。
2. 逐个读正文，**先假定这条会话没有长期价值**，主动去找反证；找不出具体复用场景就按"无价值"处理。
3. 三条同时成立才准入写记忆：① 换个会话、换个项目还用得上；② 不看这段原文也能独立读懂、独立适用；③ 不含时间点、进度、环境快照或一次性结论。
4. 一条都举不出来：不写记忆，落"无价值"台账（`memoryFiles: []` + note 写明判定依据）。

## 提炼与写入（从紧）

- 配额：每个会话 **0–3 条**原子事实，默认 0 条；写不出就先写 0 条。宁可 0 条，不要凑数。
- 只写这几类：用户稳定偏好与红线、跨项目方法论、已确认且无法从代码/文档/接口反推的项目边界、反复踩过的坑及规避动作。
- 明确不写（哪怕当时觉得很关键）：过程日志与操作步骤、任务进度/待办/排期、接口清单与文件路径、端口/主机名/令牌/Cookie/密钥、一次性调试结论与临时数值、代码或文档里随时能查到的内容、会话自身的摘要或"已提炼"这类元信息。
- 与已有记忆等价（包括措辞不同、范围更窄的同义条目）时只更新原事实，不新建近重复条目；拿不准就先 dupcheck，不靠印象。
- 蒸馏结论被后续实测推翻时，当天更新原文档并在 **Why:** 里写明反证；禁止另建新文档让新旧结论并存。
- 记忆库固定在 `~/AI/memory/*.md`，遵守 engramory：事实单独放文件，`MEMORY.md` 只放一个指针；`feedback`/`project` 类型必须有 `**Why:**` 与 `**How to apply:**`。
- 写入顺序：写文件 → dupcheck 确认无近重复 → verify 确认结构合格 → ledger 落档。
- 禁止把密码、令牌、Cookie、私钥、设备密钥或整段会话原文写入长期记忆。

## 失败处理与差异

- 本技能**没有清理环节**：不删除 TRAE 的会话文件、不动 `~/.trae-cn` 下任何内容，台账是唯一记账手段。
- 任一步失败（正文不可读、dupcheck/verify 未过、守护不可达）：该会话不落台账、不写水位，下次自然重试；其余会话照常处理。
- 守护不可达时先报告缺口，不自行绕过接口写台账。
