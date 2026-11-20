---
name: practice-archive-and-integrity
description: Practice 归档边界（最近5套保留、软删不删数据）与考点/仪表盘两套统计口径，改动必须按题集身份贯通题库、草稿、历史
aliases: 套题归档, 软删, 统计口径, 最近 5 套
type: project
scope: repo
related: practice-wrong-book.md
created: 2026-10-10
updated: 2026-11-20
---

<!-- claim: id=C-97dd12 kind=judgment since=2026-10-10 links=- -->
### 归档口径（用户明确要求
归档口径（用户明确要求：只归档、不删数据，归档数据只用于仪表盘统计）。划分一次性落在 schema 迁移 v16，之后靠交卷判定延续：

<!-- claim: id=C-5e1bff kind=judgment since=2026-10-10 links=- -->
### 保留 = 按交卷时间最近 5 套已提交练习（2015/2014 真题、模拟预测1…
- **保留** = 按交卷时间最近 5 套已提交练习（2015/2014 真题、模拟预测1、时政 3 月/1 月；第 6 套起哪怕标题含"真题"也归档，如综合科目真题）+ 之后新交的真题/模拟/时政（source 或标题口径）与错题练习。交卷时非保留来源当场写 `practice_sessions.archived_at` 并跳过考点统计。
- **归档动作**：题目写 `questions.deleted_at`（软删，题库/考点/错题本不可见），会话写 `archived_at`（`/records`、仪表盘记录列表、`/ai/wrong-answers/latest` 不展示）；记录、作答、快照、wrong_book 行全部保留，`/records/{id}` 按 id 仍可读——这是"数据不删"的落点，恢复 = 清标记。进行中会话里的归档题在迁移时清出（草稿随题删、item_count 对齐），会话本身不作废。
- **统计两套口径**：考点（`/progress`、`topic_metrics`、薄弱点）只算未归档会话，重建走 `_rebuild_topic_metrics`/`_rebuild_weak_points`（内含 archived 过滤，任何 fix/reset 后仍成立）；仪表盘（overview、今日、科目卡 = `subject_metrics`/`daily_metrics`）永远全量，连 `_TODAY_*` 都不过滤。

<!-- claim: id=C-2a137a kind=rule since=2026-10-10 links=- -->
### 贯通口径
贯通口径：用户看到的是同一套题的不同状态。题干、选项、解析或正解修改时，要按影响范围同步题库、进行中会话、草稿和历史记录；已有选择尽量保留，再按新正解重算判定。题集标题不能作为关联键。题库页已答数按题集 id 归集进行中草稿与已交卷答案，按题去重并排除软删题，不能只读交卷后的计数。

**Why:** 归档后实测：题库可见 8141→3099、记录 255→5、考点答数只剩 5 套（333/191/142），而仪表盘 5423 题/255 次原封不动——两套口径就是用户要的边界；用户曾专门纠正"是归档不是删除"。内部快照、标题关联和整卡探针都曾让用户看到不一致或产生不可逆数据变更。

**How to apply:** 动记录/考点/错题可见性先想归档边界与两套口径，不要把 archived 过滤加进仪表盘统计；改判定先动 `_session_eligible`（practice.py 交卷挂钩）并同步 `_rebuild_topic_metrics`。修改或验证前先画出未答→进行中→历史的生命周期，逐段回读。真实数据页探针不得点整张题卡：答题页可能因倒计时自动交卷，交卷后还可能删除题集；探针只点明确动作控件，优先用沙盒数据。接口层坑见 practice-question-and-answer-ops，错题本入本口径见 practice-wrong-book。
