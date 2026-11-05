---
name: pi-session-distill
description: "把 PI 的历史会话提炼为长期记忆，并在记忆核对通过后清掉原会话正文。"
---

# PI 会话提炼

适用于用户要求整理 PI 会话、把历史对话形成长期记忆、或清理已经学完的会话。

PI 本身**没有内置定时任务功能**；本技能由守护调度器每日 03:00 的「PI 会话自动提炼」任务投递到专用会话触发。

## 处理范围

- 全部 PI 会话（`~/AI/agents/pi/sessions/<工作区>/<时间>_<uuid>.jsonl`），不按日期筛。
- **跳过 working=true 的会话**：那是正在跑的对话（含本任务自己的专用会话），处理过程中一律不提炼、不删除；收工后把自己这条删掉也可以，守护按台账判成败。
- 当天仍在进行或可能继续变化的会话不得提前删除。

## 接口（工具面能力走守护中枢 MCP 工具（guard_*），HTTP 路由仅供桥内部传输、不得 curl 直连；`/api/v1/pi/*` 属管理面，走守护 127.0.0.1:8888 回环）

1. 列会话：`GET /api/v1/pi/sessions?limit=200`。回包 `data.sessions[]`，每条 `id/name/messageCount/working/state/updatedAt`。
2. 读正文：`GET /api/v1/pi/session?id=<id>&limit=500`。回包 `data.messages[]`（`role`/`text`/`createdAt`，时间正序）。正文不可读就跳过这条会话，保留原文。
3. 查台账：MCP 工具 `guard_archive_ledger_get`。已在台账里的会话说明上一班提炼过，跳过（原文没删掉时也不要重写一遍记忆）。
4. 写前查重：MCP 工具 `guard_memory_dupcheck`，body `{"facts":["..."]}`。命中就更新原文件，不新建近重复条目。
5. 写后自检：MCP 工具 `guard_memory_verify`，body `{"files":["..."]}`。有 `ok:false` 先修再删会话。
6. 记台账：MCP 工具 `guard_archive_ledger_set`，body `{"sessionId":"<id>","memoryFiles":["..."],"note":"..."}`；无长期价值时 `memoryFiles: []` 且 note 写明判定依据（空列表不带 note 会被拒）。
7. 删会话：`POST /api/v1/pi/session/delete`，body `{"id":"<id>"}`。幂等；删不掉就保留，等下一班重试。

## 提炼口径（从紧）

- 先假定这条会话**没有**长期价值，主动找反证；找不出具体复用场景就按"无价值"处理。
- 每个会话 0–3 条原子事实，默认 0 条；宁可 0 条，不要凑数。
- 只写这几类：用户稳定偏好与红线、跨项目方法论、已确认且无法从代码/文档/接口反推的项目边界、反复踩过的坑及规避动作。
- 明确不写：过程日志与操作步骤、任务进度/待办/排期、接口清单与文件路径、端口/主机名/令牌/一次性调试结论、代码或文档里随时能查到的内容、会话自身的摘要或"已提炼/已清理"这类元信息。
- 与已有记忆等价时只更新原事实，不新建近重复条目。
- 记忆遵守 engramory：事实单独放文件，记忆根 `README.md` 只放人工目录与登记行；`feedback`/`project` 类型必须有 `**Why:**` 与 `**How to apply:**`。
- 写入顺序：写文件 → dupcheck → verify → 记台账 → 删会话。**任一步失败就保留该会话**，绝不先删后写。
- 禁止把密码、令牌、Cookie、私钥、设备密钥或整段会话原文写进长期记忆。

## 收口

结束时回读一次 `GET /api/v1/pi/sessions`，报告：处理了几条、写了哪些记忆文件、保留了几条及原因。专用会话最后把自己删掉也可以——台账记了本班条目守护就判成功，回包中断不算失败。
