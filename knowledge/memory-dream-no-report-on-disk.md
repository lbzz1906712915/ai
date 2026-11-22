---
name: memory-dream-no-report-on-disk
description: 夜间记忆整理照常跑，但不再产 Dreams 报告；台账等每日无用产物不落 Git 仓
aliases: 梦境报告, dreams, 夜间巩固, 台账, archive ledger, state 目录, 输出目录
type: feedback
scope: global
created: 2026-11-23
updated: 2026-11-23
---

<!-- claim: id=C-6a7cbc kind=judgment since=2026-11-23 links=- -->
### 记忆整理照常，报告不再落盘
夜间记忆整理（审计、合并、加关联、补边、定期反思）照常跑，但不再往输出目录写「今夜做了什么」的报告；结果只进班次日志与任务面板的状态小结。

**Why:** 用户原话「不需要再产生 Dreams 报告了」，随后明确「记忆还是要照常整理，只是不在 Output 里面产生报告」。记忆里「产物落 output/dreams/日期.md」的旧口径作废。

<!-- claim: id=C-07db0e kind=judgment since=2026-11-23 links=- -->
### 每日用完即弃的产物不留在仓里
提炼台账这类当天用完就没用、还会无限膨胀的文件放临时区，隔夜即清，不跟着每日自动提交进 Git；只为了放一个台账而存在的 state 目录整个撤掉。

**Why:** 用户判断「State 里面有一个 achieve ledger，这东西会无限膨胀，每天精炼完成之后就没用了，应该放在临时文件夹里」；实测 416 条台账里 0 条对应会话还在，且每天被自动提交。

**How to apply:** 新增中间产物先问「隔夜还有没有用」：没用就落临时区并加清理，不要落进仓库跟踪的目录。

