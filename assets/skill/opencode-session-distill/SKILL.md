---
name: opencode-session-distill
description: "把 OpenCode 历史会话提炼为长期记忆：台账为准逐条落账，判断从紧；删除不归模型做，由守护核对台账后统一执行。"
---

# OpenCode 会话提炼

适用于凌晨定时任务 opencode_distill 触发（守护另开专用会话投提示词），或用户要求整理 OpenCode 历史会话。

## 处理范围

- 会话清单与正文由提示词内嵌给出（id / 标题 / ledgerKey / 分段正文）。也可以用 MCP 工具
  `guard_opencode_sessions_list` 重新清点、`guard_opencode_session_digest`（sessionId 必填）重读任一会话正文。
  `guard_opencode_session_delete` 是删除通道，但删除归守护机械动作管，本技能不调用。
- 跳过：专用会话自身（守护派发的那条）；正在运行、可能继续变化的会话。
- 台账里已有条目的会话不重复提炼（`guard_archive_ledger_get` 只看 opencode- 前缀键，那是本流水线的领地）。

## 接口（全部走守护 MCP guard_*，HTTP 路径仅桥内部传输，禁 curl 直连）

1. 写前查重：`guard_memory_dupcheck`，body {"facts":["..."]}（1-20 条，一句原文）。命中 → 更新原记忆文件，不新建近重复。
2. 写后自检：`guard_memory_verify`，body {"files":[...]}。checks 里任一 ok:false 必须修完再落台账。
3. 记台账：`guard_archive_ledger_set`，body {"sessionId":"<ledgerKey 逐字照抄>","memoryFiles":[...],"note":"..."}；
   每条会话都要有条目（判 0 条也要，memoryFiles:[] 且 note 写明判定依据，空列表不带 note 会被拒）。
   台账是"哪些会话提炼完成"的唯一事实源：守护只删有台账条目的会话，没落账就永远等下一班。
4. 冷启动门槛：有副作用的 MCP 工具被桥拦下时，先调一次 `guard_memory_search` 解锁本会话。

## 提炼口径（从紧）

- 先假定这条会话**没有**长期价值，主动找反证；一条都举不出复用场景就按无价值。
- 配额：每条会话 0–3 条原子事实，默认 0 条；宁少勿凑，不为凑数改写。
- 只写这几类：用户稳定偏好与红线、跨项目方法论、已确认且无法从代码/接口反推的项目边界、反复踩过的坑及规避动作。
- 明确不写：过程日志与操作步骤、任务进度/待办/排期、接口清单与文件路径、端口/令牌/Cookie/密钥、
  一次性调试结论、代码或文档里随时能查到的内容、会话自身的摘要或"已提炼"这类元信息。
- 三条同时成立才准入：①换个会话项目还用得上；②不看原文也能独立读懂独立适用；③不含时间点、进度、环境快照。
- 写前先在 ~/AI/assets/memory 里按类别关键词找相近文件（本地 grep 比 dupcheck 便宜）；
  事实属于已有类别就更新原文件，不新建；与既有记忆等价（含措辞不同、范围更窄）只更新不并立。
- 落笔形态：~/AI/assets/memory/<name>.md 单独成文件，frontmatter 齐备
  （name/description/type/scope/created/updated），正文含事实 + **Why:** + **How to apply:**；
  记忆根 README.md 登记一行。
- 蒸馏结论被后续实测推翻时，当天更新原文档并在 **Why:** 里写明反证，禁另建新文档新旧并立。

## 顺序与边界（必须）

写文件 → dupcheck → verify 全过 → 逐条会话落台账。**不删除任何会话**：
删除由守护在台账核对后按台账统一执行（v2 走 serve、v1 直写 SQLite），模型动手删既不合规，也会打断守护侧的核对闭环。

## 失败处理

- 任一步失败（正文不可读、verify 未过、MCP 不可达）：该会话不落台账，其余照常处理；守护不可达时如实报告缺口，不绕过接口。
- 禁止把密码、令牌、Cookie、私钥、设备密钥写入长期记忆。