---
name: practice-quiz-auto-submit-hazard
description: Practice 答题页倒计时归零即自动交卷并可能删除题集，自动化探针误触卡片本体会造成不可逆真实数据变更
type: project
scope: global
created: 2026-09-19
updated: 2026-09-19
---

Practice 前端答题页存在自动交卷逻辑（`pages/quiz.js` 的 `autoSubmit()`），2026-09-21 复核触发条件是**倒计时归零**（`startTimer` 里 `if(danger || timeout) autoSubmit()`），不是答满即交卷；答满只是让交卷按钮出现，且部分路径交卷后会调用 `PracticeAPI.deleteQuestionSet()` 删除题集。对用户真实数据页跑点击类自动化探针时，误触题库卡片本体＝进入答题页；若该套草稿已答满，会立即真实交卷、归档记录并可能连带删集——不可逆。探针只许点击明确动作控件（如 `.act.del`、返回、chip），禁点 `.swipe-card` 等整卡区域；2026-09-15 实测事故：探针点卡把「数学1·多元函数微分学·第2套」整套自动交卷并删除，已向用户披露。

**Why:** 该行为是既有产品设计（答满即交卷），不是 bug，无法靠"点完撤销"兜底；卡片 tap 直达答题页的链路在真数据页上任何时刻都可能触发不可逆写。

**How to apply:** 对承载真实用户数据的 WebView/网页做自动化验证前，先读源码找"进入即写/答满即交卷"链路与落点选择器，只点动作控件不点容器；优先用沙盒数据或空草稿套；误触即如实披露并停止扩大写半径。
