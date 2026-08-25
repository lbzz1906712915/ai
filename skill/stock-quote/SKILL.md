---
name: "stock-quote"
description: "A股与全球市场行情/公告统一抓取：实时值、涨跌幅、时间口径和权威来源。"
---

# stock-quote

统一给晨报和网页提供数字；AI 只负责解释，不负责猜数字。

## A股与公告

```bash
python3 scripts/quote.py 159559 --all
python3 scripts/quote.py 600346 --all
python3 scripts/announcement.py 600346 --count 5
```

A股行情渠道：东方财富 push2，失败降级新浪/腾讯；日线用东方财富 push2his，失败降级新浪。公告使用巨潮资讯网法定披露平台。

注意：`summary` 的实时成交量/成交额是“今日开盘至抓取时刻累计”，盘中不能当全天数据；`daily.rows` 才是交易日全天数据。所有结果带 `fetchedAt`、`scope` 和单位字段。

## 全球指数

```bash
python3 scripts/global_quote.py
python3 scripts/global_quote.py nasdaq sp500 hang_seng hang_seng_tech
python3 scripts/gold_quote.py
python3 scripts/sox_quote.py
```

已接入：

- 纳斯达克、标普500、恒生指数、恒生科技指数、恒生国企指数：东方财富全球指数公开行情接口
- 上海金 Au99.99（Au9999）：上海黄金交易所官方“延时行情”页面
- 美元指数：东方财富全球指数公开行情接口，标的 `100.UDI`
- 费城半导体指数：东方财富数据中心 `RPT_INDUSTRY_INDEX`，标识 `EMI00055562`，仅最近交易日收盘

`global_quote.py` 返回当前点位、涨跌幅、点数变化、抓取时间、来源和口径。`gold_quote.py` 返回 Au9999 元/克价格，并用交易所官方当天与前一交易日数据计算涨跌幅；它是官方延时行情，不是实时行情，报告中必须明确写“上海金 Au9999”，不能冒充国际现货黄金。`sox_quote.py` 返回 SOX 最近交易日收盘，不能写成实时。

## 尚未接入

VIX、美元兑人民币、美国10年期国债收益率、原油、铜等，当前没有在本技能中完成稳定的统一接口接入。在接入并通过真实抓取验证前，晨报不得把搜索摘要当作实时行情；应写“统一行情工具暂未接入”。

## 维护边界

- 行情和公告脚本、缓存与使用说明统一维护在本技能目录，不在 `memory/` 另存一份。
- 不把 API Token、Cookie、私钥、动态设备信息和运行缓存放入仓库。
- 新闻、研报和非公告外部信息不能只依赖本技能，仍需单独查证。

## 口径硬规则

1. 先涨跌幅、后当前数值、最后解释；涨跌幅不要附加括号说明。
2. 交易已收盘时使用收盘值；盘中标明盘中；午盘数据不能冒充收盘。
3. 数据源失败或时间口径不明，明确标注，不编造、不混用。
4. 任何脚本改动后至少运行一次真实抓取，并检查 JSON 字段和时间口径。
