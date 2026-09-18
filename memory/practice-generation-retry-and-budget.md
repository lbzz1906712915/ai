---
name: practice-generation-retry-and-budget
description: Practice AI 出题的重试语义与时间预算：失败任务原地重跑同一条记录，单批失败不终止任务，预算按实测调用耗时定
type: project
scope: repo
created: 2026-09-13
updated: 2026-09-13
---

`POST /ai/generation/tasks/{id}/retry` 复用同一条 `generation_tasks` 记录：状态退回 `pending`、`error`/`finished_at` 清空、`created_at` 不动，只补 `result.sets` 中未 `imported` 的套；上一轮的 `batches`/`fact_review`/`placeholder`/`tokens` 作废，历史日志保留并追加一条重跑说明，累计次数记 `result.retry.count`。陈旧任务回收的计时基准是 `updated_at`（不是 `created_at`），否则原地重试的老任务会被误判超时。

失败半径：一批彻底失败（两次尝试都没成）只记一条 warn 并换角度补下一批，累计 20 批仍凑不满候选池才判本套失败。时间预算按实测校准：5 题一批的正常调用耗时 100–226s，单次墙钟 300s、单批含重试 620s、每套总预算 30min，批内 join 取三者最小。

**Why:** 2026-09-13 两条任务（`gen-b93e130b47`、`gen-c66f78f3c6`）都死在「批 3 失败：本批成员预算 270s 用尽」：预算 270s 小于一次真实调用耗时，第一次尝试把正在返回的调用掐掉，第二次只剩几十秒必然超时，而首批异常直接 `return` 让前面几批已到手的好题连同任务一起作废。用户明确要求"重试要把原来那条任务流转回第一个流程，不是新开一条记录"。
**How to apply:** 改这条链路时不得把失败半径改回"单批失败即终止任务"，不得用重试掩盖单批失败，预算数值改动要跟着实测耗时走；任务台账一条记录代表一次用户发起的出题，重跑不产生新行。
