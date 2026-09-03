---
name: "stock-quote"
description: "A股与全球市场行情/公告统一抓取：实时值、涨跌幅、时间口径和权威来源。"
---

# stock-quote

统一给晨报和网页提供数字；AI 只负责解释，不负责猜数字。运行时必须调用 DSH 通用工具服务 API，不直接运行本目录脚本。工具面 API 契约以 `ai/Project/DSHUnifiedDaemon/toolplane/openapi.yaml` 为准，使用说明以同目录 `README.md` 为准。

## A股与公告

```text
GET http://127.0.0.1:18883/v1/market?kind=quote&symbol=159559&analysis=true
GET http://127.0.0.1:18883/v1/market?kind=quote&symbol=600346&analysis=true
GET http://127.0.0.1:18883/v1/market?kind=announcement&symbol=600346&count=5
```

A股行情渠道：东方财富 push2，失败降级新浪/腾讯；日线用东方财富 push2his，失败降级新浪。公告使用巨潮资讯网法定披露平台。

注意：`summary` 的实时成交量/成交额是“今日开盘至抓取时刻累计”，盘中不能当全天数据；`daily.rows` 才是交易日全天数据。不带参数的默认响应只有 `realtime` 与 `summary`，要 `daily` 需显式给 `analysis=true`（或 `all=true`、`kline=N`），要分时给 `intraday=true`。所有结果带 `fetchedAt`、`scope` 和单位字段。

## 全球指数

```text
GET http://127.0.0.1:18883/v1/market?kind=global
GET http://127.0.0.1:18883/v1/market?kind=global&symbols=nasdaq,sp500,hang_seng,hang_seng_tech
GET http://127.0.0.1:18883/v1/market?kind=gold
GET http://127.0.0.1:18883/v1/market?kind=sox
```

已接入：

- 纳斯达克、标普500、恒生指数、恒生科技指数、恒生国企指数：东方财富全球指数公开行情接口
- 上海金 Au99.99（Au9999）：上海黄金交易所官方“延时行情”页面
- 美元指数：东方财富全球指数公开行情接口，标的 `100.UDI`
- 费城半导体指数：东方财富数据中心 `RPT_INDUSTRY_INDEX`，标识 `EMI00055562`，仅最近交易日收盘

`/v1/market?kind=global` 返回当前点位、涨跌幅、点数变化、抓取时间、行情数据时间、来源和口径；全球指数结果含 `isRealtime`、`timezone`、`dataAsOf`，比较时使用 `dataAsOf` 而不是仅看 `fetchedAt`。`/v1/market?kind=gold` 返回 Au9999 元/克价格，并用交易所官方当天与前一交易日数据计算涨跌幅；它是官方延时行情，不是实时行情，报告中必须明确写“上海金 Au9999”，不能冒充国际现货黄金。`/v1/market?kind=sox` 返回 SOX 最近交易日收盘，不能写成实时。

## 统一接口规范

唯一运行入口是 DSH 通用工具服务 `http://127.0.0.1:18883`，行情用一个资源 `GET /v1/market` 加 `kind` 参数区分（quote/global/gold/sox/announcement），完整参数、响应和错误约定见 `ai/Project/DSHUnifiedDaemon/toolplane/README.md`。行情抓取脚本随实现放在 `Project/DSHUnifiedDaemon/scripts/market/`，调用方一律走 HTTP API，不直接跑脚本。

所有成功结果必须保留 `fetchedAt`、`source`、`scope`、单位和数据时间字段。HTTP 200 不代表每个标的都有数据，须同时检查响应中的 `error` 和 `data`。

## 尚未接入

VIX、美元兑人民币、美国10年期国债收益率、原油、铜等，当前没有在本技能中完成稳定的统一接口接入。在接入并通过真实抓取验证前，晨报不得把搜索摘要当作实时行情；应写“统一行情工具暂未接入”。

## 维护边界

- 行情脚本仅作为 DSH 通用工具服务的内部实现；调用方统一使用 `http://127.0.0.1:18883/v1/market?kind=quote|global|gold|sox|announcement`。
- 本技能只维护使用规则、来源和数据口径，不在 `memory/` 重复维护接口字段。
- 不把 API Token、Cookie、私钥、动态设备信息和运行缓存放入仓库。
- 新闻、研报和非公告外部信息不能只依赖本技能，仍需单独查证。

## 口径硬规则

1. 先涨跌幅、后当前数值、最后解释；涨跌幅不要附加括号说明。
2. 交易已收盘时使用收盘值；盘中标明盘中；午盘数据不能冒充收盘。
3. 数据源失败或时间口径不明，明确标注，不编造、不混用。
4. 工具服务或其内部脚本改动后，至少调用一次真实接口，并检查 JSON 字段和时间口径。
