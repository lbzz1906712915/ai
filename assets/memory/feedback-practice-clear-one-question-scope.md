---
name: feedback-practice-clear-one-question-scope
description: 清空 Practice 作答时按用户点名的范围清，题目级操作只清那一题，不连带清整套
type: feedback
scope: global
created: 2026-10-30
updated: 2026-10-30
---
用户说"清空第 N 题/那题的作答/重做这道题"时，指的就只是那一题。执行时必须严格按点名的范围来：只清这一题的选择与即时判定，保留题目、会话、其它题的作答和手写草稿；不许把同套练习其它题一起清掉，也不许因为"顺手"清整套。用户当下就在答题页上看着进度，清掉的东西要能原样恢复——删之前先把该会话的 `GET /practice-sessions/{session_id}` 完整快照存下来（答案、判定、草稿），出问题就用同一接口逐题写回。

Practice 三个"清空"口径别混：单题 `DELETE /practice-sessions/{session_id}/answers/{session_item_id}`（`session_item_id` 来自会话 DTO，不是题号也不是 `question_id`）；整场重做 `POST /practice-sessions/{session_id}/restore-unanswered`；整个题集清空 `POST /question-sets/{set_id}/reset`（不可恢复，动手前先说明影响）。后两个只在用户明确说"整套/全部"时才用。

**Why:** 2026-10-30 用户要求修正第 25 题答案并"清空我现在的作答"，我按"整套"理解把该套 25 题的作答全清空，用户回"是只让你清那一道题"并要求恢复记录；恢复要靠事先快照逐题写回，代价全在自己造成。

**How to apply:** 动手前先解析范围词（这道题/第 N 题 vs 整套/全部），拿不准就按最小范围执行并说明；写操作后回读确认范围正确；涉及删除类动作先取快照再删。与 practice-record-integrity（按题集身份贯通）、user-execution-not-confirm（不中途停下问）配套：那条管"别反复确认"，这条管"别擅自扩大范围"。
