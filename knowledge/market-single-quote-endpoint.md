---
name: market-single-quote-endpoint
description: 行情不再单列板块，只保留一个普通报价接口，其余整块删除
aliases: 行情, 报价接口, stocks/quotes, 行情板块删除
type: feedback
scope: global
layer: active
created: 2026-12-18
updated: 2026-12-18
---

<!-- claim: id=C-74e971 kind=rule since=2026-12-18 links=- -->
### 行情不再是独立板块，只留普通报价接口
行情不再单列板块：只保留普通接口 `GET /api/v1/stocks/quotes` 查任意 6 位 A 股报价，不绑定登记清单；`/v1/market`、`scripts/market`、相关服务与取数技能整份删除，接口说明只留 openapi。

**Why:** 用户表示已无行情需求，行情不该是单独大板块而只是普通接口；并要求按方案 B 把关联契约、脚本、服务与技能清理干净，不再只查登记清单里的 A 股。

**How to apply:** 涉及行情只走 `stocks/quotes` 单接口；别恢复 `/v1/market`、情绪面/ETF 抓取排班、行情脚本、行情技能或登记标的清单。

