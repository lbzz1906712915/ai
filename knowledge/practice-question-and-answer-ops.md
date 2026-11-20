---
name: practice-question-and-answer-ops
description: Practice 按题号操作与改判的硬口径：套题定位优先级、题号=位置序号、范围最小化、correct_answer 被静默忽略、改判六步必回读
aliases: 题号操作, 改判, correct_answer, 套题定位, 清空作答
type: feedback
scope: global
created: 2026-10-30
updated: 2026-11-18
---

<!-- claim: id=C-46b571 kind=fact since=2026-10-30 links=- -->
### 定位套题
**定位套题**：用户口头说"第 N 题"时，先查 `GET /practice-sessions/incomplete`，正在作答（in_progress/paused）的套题优先；一套都没有进行中的，才回退到最近一次已提交的练习（`GET /ai/sessions/latest/detail`）。用户做题时报的题号，指的永远是他手上正在做的那套。多套进行中时按作答情况与用户确认。

<!-- claim: id=C-abc582 kind=rule since=2026-10-30 links=- -->
### 题号语义
**题号语义**：定位到套题后，"第 N 题"是该套题内的位置序号，不是题目自身的稳定 id——删掉第 87 题后原第 88 题就变成新的第 87 题。一次点名多题（"抹除 87、88""92 题及之后"）必须按题号**从大到小**逐题处理，正序删会删到前移上来的题。动手前先按当前会话 DTO 把题号解析成真实题目再回读确认，删完再回读题数与序号。删除范围只在题集这一层：题集成员与进行中会话同步减题、题数与序号重排；题库原题、已交卷历史记录、快照都不动。"抹掉这道题"的真实意图是"这套题里别出现了"，越界删题库和历史是不可逆损失，要动题库或历史必须由用户明说。

<!-- claim: id=C-23b954 kind=judgment since=2026-10-30 links=- -->
### 范围最小化
**范围最小化**：用户说"清空第 N 题/那题的作答/重做这道题"时只指那一题，不许顺手清整套。三个"清空"口径别混：单题 `DELETE /practice-sessions/{session_id}/answers/{session_item_id}`（`session_item_id` 来自会话 DTO，不是题号也不是 `question_id`）；整场重做 `POST /practice-sessions/{session_id}/restore-unanswered`；整个题集清空 `POST /question-sets/{set_id}/reset`（不可恢复，动手前先说明影响）。后两个只在用户明确说"整套/全部"时才用。题目级操作只清这一题的选择与即时判定，保留题目、会话、其它题作答和手写草稿；删除类动作前先把 `GET /practice-sessions/{session_id}` 完整快照存下来（答案、判定、草稿），出问题用同一接口逐题写回。

<!-- claim: id=C-b32fdf kind=rule since=2026-10-30 links=- -->
### 改判接口的四个坑
**改判接口的四个坑**（文档里看不出来，只能回读验证）：
1. `PUT /questions/{id}` 的 `correct_answer` 会被**静默忽略**——返回 200、revision 也涨，看着像改了。正解由各选项 `is_correct` 派生，必须整份回传 `options`（option_key/content/is_correct/sort_order），改完回读选项确认。
2. 会话 DTO 里 `selected_answer` 取自作答草稿、`settled_result` 取自结算表，两者分开。`POST settle` 只写结算表不写草稿，`DELETE .../answers/{session_item_id}` 只清草稿不清结算行，所以"清旧判定再按新正解重算"后会话可能显示"未作答但判定 correct"——还得用 `PUT /practice-sessions/{session_id}/answers/{session_item_id}` 把用户原选项写回草稿。
3. 未交卷的及时结算会话也会混在 `GET /records` 里（带 submitted_at、正确率），但对它调 `/answer-edits/latest/fix`（可传 session_id）报"尚未提交"，`GET /records/{id}` 也查不到详情。已提交会话用 `/answer-edits/latest/fix`；未交卷只及时结算的走会话接口：先改正解，再 `POST /practice-sessions/{id}/settle`（带 session_item_id 与 selected_answer）重判、回读 settled_result。看到 records 有条目别急着当"已交卷"。
4. 题里若有选项与正解同义重复（如"两个都不存在"与"前者不存在后者也不存在"），用户选了同义项会被判错。光改正解不够：先整份回传 options 把同义项改成货真价实的干扰项（用户说的"B 也为正确答案"实质是选项重复缺陷），解析里"选 X"字句一起改，再重算判定。

**Why:** 2026-10-30 用户要求修正第 25 题并"清空我现在的作答"，我按整套理解清了 25 题，用户回"是只让你清那一道题"，恢复全靠事先快照逐题写回。2026-11-01 先传 `correct_answer` 白改一轮，随后 DELETE+settle 后 `selected_answer` 变空，误以为用户答案被改掉——多花的排查全来自没回读接口实际行为。2026-11-02 处理"重选第 32 题 / 抹除 76、87、88 / 92 题及之后"确认题号随删除前移，正序批量删必然错位。2026-11-06 用户报"第9题B选项也为正确答案"（二元极限题，B 与正解 D 同义），按 records 走 /answer-edits/fix 报"尚未提交"、/records/{id} 又"记录不存在"，该会话实际未交卷；用户同时纠正了"报题号先找正在作答那套"的定位口径，最终改 options 后重新 settle 才判对。

**How to apply:** 任何改正解/重算判定按六步走：改 options 带 is_correct → 回读选项 → DELETE 清旧判定 → settle 重算 → PUT 写回原选择 → 回读会话；每步后回读，不靠 200 回包当成功。写操作后一律回读确认范围正确。与 practice-question-audit（怎么判断该改）、practice-archive-and-integrity（改动要贯通题库与记录）配套。
