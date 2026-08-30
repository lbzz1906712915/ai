---
name: reference-stock-data-sources
description: 股票行情和公告使用稳定的权威来源，并明确数据口径和能力边界
type: reference
scope: global
created: 2026-08-25
updated: 2026-08-25
---

股票行情优先使用东方财富接口，新浪、腾讯作为备用行情来源；A 股公告优先使用巨潮资讯网，并说明来源和时间口径。行情工具不能单独替代新闻、研报和其他非公告信息的核验，这些内容仍需使用独立来源查证。

股票行情的运行入口：DSH 通用工具服务 `http://127.0.0.1:18883`；接口定义以 `Project/DSHToolService/README.md` 为准，本文只保留来源和核验边界。
