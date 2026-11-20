---
name: opencode-session-distill
description: "把 OpenCode 历史会话提炼为长期记忆：台账为准逐条落账，判断从紧；删除不归模型做，由守护核对台账后统一执行。"
---

# OpenCode 会话提炼

适用于凌晨定时任务 opencode_distill（守护另开专用会话投递提示词），或用户要求整理 OpenCode 历史会话。

## 处理范围

- 会话清单与正文由提示词内嵌；也可用 `guard_opencode_sessions_list` 重新清点、`guard_opencode_session_digest`（sessionId 必填）重读正文。删除走守护，本技能不调用 `guard_opencode_session_delete`。
- 跳过专用会话自身、正在运行可能继续变化的会话；台账里已有条目的会话不重复提炼（`guard_archive_ledger_get` 只看 `opencode-` 前缀键）。

## 写入链路（全部走守护 MCP，禁 curl 直连 HTTP）

1. **查重**：`guard_memory_dupcheck`（1-20 条一句原文）。命中就更新原文件，不新建近重复。
2. **写入**：`guard_memory_write`（file / description / body / type 等）。接口自动拼 frontmatter、补记忆根 README 登记、写完 verify，不过即回滚原文件。**不手改 md**：手改会破坏 frontmatter、登记与查重保障。
3. **落账**：`guard_archive_ledger_set`，每条会话都要有条目，判 0 条也要（`memoryFiles: []` + note 写明判定依据，空列表不带 note 会被拒）。台账是「哪些会话提炼完成」的唯一事实源：没落账就永远等下一班。
4. 有副作用的 MCP 工具被桥拦下时，先调一次 `guard_memory_search` 解锁本会话。

## 提炼口径（从紧）

- 先假定这条会话**没有**长期价值，一条复用场景都举不出就按无价值。
- 配额：每条会话 0–3 条原子事实，默认 0 条；宁少勿凑。
- **一条记忆一句话**：单条主张 ≤400 字、摘要 ≤80 字，接口会拦。用户给了几个关键字就写几句结论，禁止按关键字展开成解释、方案或考据过程。
- 只写用户的**选择偏好、行为习惯、用户自己归纳的知识**；AI 归纳的知识不写（下一个更笨的模型会把 AI 的猜测当教条），开发经验、踩坑细节、代码里能查到的事实也不写。
- 不写：过程日志与操作步骤、进度/待办/排期、接口清单与文件路径、端口/令牌/Cookie/密钥、一次性调试结论、会话摘要。
- 三条同时成立才准入：① 换个会话项目还用得上；② 不看原文也能独立读懂；③ 不含时间点、进度、环境快照。
- 写前用 `guard_memory_search` 确认是否已有同类文件；同类用 mode=upsert 更新原文件，与既有记忆等价（含措辞不同、范围更窄）只更新不并立。
- 落笔形态：file 用记忆根相对路径；type 取 feedback/project/reference/user/note，feedback 与 project 正文必须有 **Why:** 与 **How to apply:** 两段；description 一句话摘要，检索与标签靠它。
- 蒸馏结论被后续实测推翻时当天用 upsert 更新原文并在 **Why:** 写反证，禁新旧并立。

## 顺序与边界

dupcheck → 写入（内含 verify）→ 逐条落台账。**不删除任何会话**：守护按台账统一执行。

任一步失败（正文不可读、写入被回滚、MCP 不可达）：该会话不落台账、其余照常，如实报告缺口，不绕过接口。
