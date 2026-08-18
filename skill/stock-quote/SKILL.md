---
name: "stock-quote"
description: "国内A股实时价/分时/日K和巨潮公告直接抓取，零搜索额度。"
---

# stock-quote

## 定位
不依赖 Web Search，直接调用 `tools/stock-quote/` 中的工具获取 A 股实时行情、分时、日K和法定公告。

## 工具

```bash
python3 tools/stock-quote/quote.py 600346 --all
python3 tools/stock-quote/quote.py 600346 --intraday
python3 tools/stock-quote/quote.py 600346 --kline 20
python3 tools/stock-quote/announcement.py 600346 --count 20
python3 tools/stock-quote/announcement.py 600346 --read 1
```

- `quote.py`：实时价、分时、日K。实时渠道为东方财富，降级新浪/腾讯；分时为腾讯，降级新浪；日K为东方财富，降级新浪。
- `announcement.py`：通过巨潮资讯网查询 A 股公告列表，下载并读取 PDF 原文。

## 使用规则
- 用户问实时价格、分时走势、日K和技术面，优先使用 `quote.py`，不调用 Web Search。
- 用户问最新公告或公告原文，优先使用 `announcement.py`，不调用 Web Search。
- 公告解读必须区分原文事实、市场影响和个人判断，不把公告本身直接等同于利好或利空。

## 数据渠道
- 东方财富：实时行情和日K主渠道。
- 新浪、腾讯：实时行情、分时和日K备用渠道。
- 巨潮资讯网 `cninfo.com.cn`：证监会指定法定信息披露平台，公告一手 PDF 原文。

## 维护经验
- 行情工具使用系统 `curl`，不要改成 `urllib`；国内行情接口可能因 TLS 指纹或自定义请求头触发风控。
- 新浪/腾讯实时接口可能返回 GBK，工具已做编码兼容。
- 东财高频请求可能返回空回复，工具内置 1.2 秒间隔、60 秒缓存和多渠道降级。
- 巨潮公告查询要先按证券代码获取 `orgId`，再查询公告列表。
- `announcement.py` 读取 PDF 依赖 `pypdf`。
