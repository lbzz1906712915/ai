---
name: practice-archive-boundary
description: Practice 数据归档口径：最近 5 套保留、生成题软归档只进仪表盘统计、考点与记录两套口径
type: project
scope: repo
created: 2026-10-20
updated: 2026-10-20
---
Practice 把「以前生成的题」做**软归档**（用户明确要求：只归档、不删数据，归档数据只用于仪表盘统计）。划分一次性落在 schema 迁移 v16，之后靠交卷判定延续：

- **保留** = 按交卷时间最近 5 套已提交练习（2015/2014 真题、模拟预测1、时政 3 月/1 月；第 6 套起哪怕标题含「真题」也归档，如综合科目真题）+ 之后新交的真题/模拟/时政（source 或标题口径）与错题练习。交卷时非保留来源当场写 `practice_sessions.archived_at` 并跳过考点统计。
- **归档动作**：题目写 `questions.deleted_at`（软删，题库/考点/错题本不可见），会话写 `archived_at`（`/records`、仪表盘记录列表、`/ai/wrong-answers/latest` 不展示）；记录、作答、快照、wrong_book 行全部保留，`/records/{id}` 按 id 仍可读——这是「数据不删」的落点，恢复 = 清标记。
- **统计两套口径**：考点（`/progress`、`topic_metrics`、薄弱点）只算未归档会话，重建走 `_rebuild_topic_metrics`/`_rebuild_weak_points`（内含 archived 过滤，任何 fix/reset 后仍成立）；仪表盘（overview、今日、科目卡 = `subject_metrics`/`daily_metrics`）永远全量，连 `_TODAY_*` 都不过滤。
- 进行中会话里的归档题在迁移时清出（草稿随题删、item_count 对齐），会话本身不作废。

**Why:** 归档后实测：题库可见 8141→3099、记录 255→5、考点答数只剩 5 套（333/191/142），而仪表盘 5423 题/255 次原封不动——两套口径就是用户要的边界；曾担心「删除」，用户专门纠正过是归档。

**How to apply:** 动记录/考点/错题可见性先想归档边界与两套口径，不要把 archived 过滤加进仪表盘统计；改判定先动 `_session_eligible`（practice.py 交卷挂钩）并同步 `_rebuild_topic_metrics`。
