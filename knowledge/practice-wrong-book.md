---
name: practice-wrong-book
description: Practice 错题本（错题回忆/错题练习）的入本口径、划掉规则与会话身份
aliases: 错题本, 错题练习, 错题回忆, 划掉
type: project
scope: repo
related: practice-archive-and-integrity.md
created: 2026-10-20
updated: 2026-11-20
---

<!-- claim: id=C-45db33 kind=rule since=2026-10-20 links=- -->
### 错题本只统计整卷导入来源
错题本只统计整卷导入来源：题集 source ∈ {true_exam_import, current_affairs_import}（真题与模拟卷共用前者）；题集已被删除（sessions.question_set_id 置空）的历史会话按标题兜底——含「真题」/「模拟预测」/以「时政·」开头才算，AI 出题的题一律不入本。成员落库在 wrong_book 表，题面是入本时的快照；回忆接口按最近一次交卷倒序，练习接口用题库现状建会话。可见性另受归档口径约束：题被软删（archived_at 迁移，见 practice-archive-and-integrity）即从回忆与练习消失——2026-10-20 按「最近 5 套」归档后，第 6 套的综合科目真题 38 条错题行仍在 wrong_book 里但不可见，可见 142 条。

<!-- claim: id=C-9d75f4 kind=judgment since=2026-10-20 links=- -->
### 回忆列表行是跳转按钮
回忆列表行是跳转按钮：`quiz.html?record=<原会话>&q=<题号>` 直接进答题页落在那道题（题干/选项/我的选择/解析随回顾模式呈现），**不做内联展开**——用户明确要求「错题回忆不要展开，做个按钮直接跳到答题页面」。

<!-- claim: id=C-f54ac9 kind=rule since=2026-10-20 links=- -->
### 「划掉」= wrong_book.resolved_at，只有错题练习会话（pr…
「划掉」= wrong_book.resolved_at，只有错题练习会话（practice_sessions.kind='wrong_book'）交卷答对才写；再次答错清掉划掉并保留原题集名与题号；删除该记录撤销它产生的划掉；历史答案修正后按该题最近一次错题练习交卷结果对齐。错题练习会话 question_set_id 恒空，启动迁移的「孤儿开放会话清理」必须按 kind 排除它，否则每次重启都会把进行中的练习作废。

<!-- claim: id=C-cf88d3 kind=judgment since=2026-10-20 links=- -->
### 「错题练习」的选项乱序只发生在答题页展示层
「错题练习」的选项乱序只发生在答题页展示层：屏上恒按 A→D 编号、内容按题号做种子（同一套练习刷新后顺序不变，换一套新练习换新序），落库 payload 与判分永远使用题库原字母，历史记录、普通练习、错题回忆都不乱序——改判分/落库/历史答案修正链路时不要把乱序字母写进任何接口。

<!-- claim: id=C-815ddb kind=rule since=2026-10-20 links=- -->
### 「错题练习」支持提前交卷
「错题练习」支持提前交卷：答题页已答 >20 题（或全部答完）就显示交卷按钮；交卷只归档已作答的题——未答的题不写 practice_answers、会话题目行直接删掉，记录里总题数=已答题数、无未答占位，没答的错题留在错题本等下一轮。交卷产生的记录带 kind='wrong_book'（/records DTO 透传），记录页用「习题/错题」两个 Tab 分流（Tab 在「练习记录」标题上方、带计数）：非错题练习的记录一律进「习题」Tab，错题练习记录全部进「错题」Tab，不用折叠抽屉。

**Why:** 题集交卷后即删、历史会话 set_id 全空，按实时 source 关联会把真题错题全部漏掉；启动清理曾两次作废进行中的错题练习会话。

**How to apply:** 改错题本口径先动 wrong_book.py 的 WB_SOURCES/title_eligible 与交卷挂钩，不要改成读时按标题猜；动 ensure_schema 的会话状态规则先确认 kind='wrong_book' 豁免还在；动选项乱序只改展示映射（quiz.js），判分与落库保持题库原字母；改 _submit_session 时保留 wrong_book 跳过未答题与删未答题行的分支，否则记录列表的未答数（按 items 行数算）会虚高。
