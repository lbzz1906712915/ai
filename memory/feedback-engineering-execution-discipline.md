---
name: feedback-engineering-execution-discipline
description: 客观 bug 直接修，功能完成立即清理试错残留，主观取舍再询问
type: feedback
scope: global
created: 2026-09-10
updated: 2026-09-22
---

**Fact:** 任务中发现能明确判定、修法基本唯一且低风险的客观 bug，直接修复；重构、新功能和主观取舍先询问。每个功能点完成时立即删除调试日志、旧代码、临时分支、冗余兜底和构建残件，不把清理拖到以后。

**Why:** 用户要求客观 bug 不必反复确认，并要求一步到位，避免提交试错废料后再返工。

**How to apply:** 以最小有效改动完成根因修复并当场收口；真实数据修改、对外发布由 Agent 判断，方向明确就直接执行并回读确认。
