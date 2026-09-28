---
name: practice-set-answered-count-rule
description: 题库页每套题的「已答」= 该题集 id 下已作答的题数（进行中草稿 + 已交卷作答，去重到题，不含软删题），显示为「已答 N/M」
type: project
scope: repo
created: 2026-09-25
updated: 2026-09-25
---

**Fact:** 用户 2026-09-25 报「题库页已答数量不对」。实测量级：10 套在架题集全部显示「已答 0」，而同一天进行中的练习会话已答 4～7 题（答题页与首页「继续练习」都显示得出）。根因在 `GET /question-sets` 的取数：它读 `practice_sessions.answered_count` 并用 `WHERE answered_count>0` 过滤，而这一列只在交卷时写入——未交卷的逐题作答存在 `practice_answer_drafts`，进行中会话该列恒为 0，于是正在做的那套必被过滤掉；另外它按题集**标题**关联会话，删一套再出一套时同名新题集会被算上旧套的已答数。现口径收敛成 `pycore/mixins/question_sets.py` 里的 `_SET_ANSWERED_SQL` 单一常量：按 `question_set_id` 归集、已交卷（`practice_answers.result IN ('correct','wrong')`）与进行中/暂停（草稿 `selected_answer` 非空）两路 UNION 后 `COUNT(DISTINCT question_id)`，并 join `questions.deleted_at IS NULL` 与 `question_set_items` 保证不超过该套现存题数。前端 `questionbank.js` 改为「已答 N/M」带分母。

**Why:** 用户看到的是一套题，三处页面（题库卡、答题页概览、首页继续练习）必须是同一个数；`answered_count` 是"交卷后的整段计数"，天生不含进行中进度，拿它当唯一来源就必然在正在做的那套上出错。按标题关联是把内部实现（题集可删、记录留快照）泄漏成统计口径的第二个坑。

**How to apply:** 任何"这套题答了几题"的新需求都复用 `_SET_ANSWERED_SQL`，不要再读 `practice_sessions.answered_count`，也不要用标题匹配。口径由 `practice-back/tests/test_question_set_answered.py` 钉住（8 个用例含：进行中草稿计入、空答案不计、放弃会话不计、交卷未答题不计、同题重做不重复计数、软删题扣除、同名不同集不串、无 set id 的历史记录不归任何在架套）。改完必须重启 practice 服务并回读 `GET /question-sets` 对比 `GET /dashboard` 的 `active_session.answered_count`。交卷后题集被前端删除（见 practice-quiz-auto-submit-hazard），所以题库页的已答几乎只来自进行中会话。
