---
name: reference-stock-quote
description: 股票行情和公告工具的稳定来源与边界
type: reference
scope: global
created: 2026-08-25
updated: 2026-08-25
---

# 股票工具稳定约定

- 技能和专用脚本统一在 `skill/stock-quote/`。
- 行情主渠道：东方财富；新浪和腾讯作为备用来源。
- 公告主渠道：巨潮资讯网；公告内容需要按来源和时间口径说明。
- 不把 API Token、Cookie、私钥、动态设备信息和运行缓存放入仓库。
- 新闻、研报和非公告外部信息不能只依赖行情工具，仍需单独查证。
