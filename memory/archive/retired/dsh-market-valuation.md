---
name: dsh-market-valuation
description: /v1/market quote 估值块字段/渠道/口径与已交叉验证的事实
type: project
scope: global
created: 2026-09-07
updated: 2026-09-10
---

# dsh-market-valuation（project）

## 事实
`/v1/market?kind=quote` 的 `data.valuation` 估值块（2026-09-07 上线，脚本 `scripts/market/quote.py`）：
- 字段：peDynamic/peLy/peTtm、pb、psTtm、totalShares/floatShares（股）、totalMarketCapYuan/floatMarketCapYuan（元）、bookValuePerShare（元/股）、peTtmPercentile5y/pbPercentile10y（东财官方历史分位，非本工具计算）；关键字段同步进 `summary`；单位在 `valuation.units`。
- 渠道：东财 push2 主渠道（与实时同接口多字段）；腾讯 `qt.gtimg.cn` 降级（仅 peTtm/pb/市值，字段位 p39/p44/p45/p46）。60s 缓存键 `val`。
- 已交叉验证：价格×总股本=总市值、价格÷每股净资产=PB、PE_TTM 介于静态与动态之间（恒力石化 18.23×70.39亿=1283.2亿 ✓）。

## 注意
- 估值分母来自最近报告期（财报口径），非实时；盈利增速（PEG 分母）未提供，需公告/财报源。
- 东财 push2 会风控拒连（2026-09-07 实测整站拒 curl，加 Referer 不够），降级链自动生效；`valuation.chan` 标注实际渠道，报告引用时注意分位字段可能缺失。
- 2026-09-07 实测：恒力石化 peTtm 11.43、pb 1.78、总市值 1283.2 亿（PE/PB 分位字段因东财风控暂缺，腾讯降级不提供）。

**Why:** 2026-09-07 用户要求行情接口补估值判断能力（配套估值预期框架：先看估值位置再谈业绩），由 quote.py 增加 valuation 块并交叉验证口径。
**How to apply:** 引用估值时先看 `valuation.chan` 标注的实际渠道，东财风控时分位字段可能缺失（腾讯降级只有 peTtm/pb/市值）；PEG 盈利增速本接口不提供，需另取公告/财报源。
