"""上海黄金交易所渠道：逐日收盘序列。

**为什么换数据来源**（2026-11-15 实测）：

旧实现抓的是 `www.sge.com.cn/sjzx/yshqbg?start_date=…&end_date=…` 这张 HTML 表格，
"逐日回退找最近两个交易日"。实测发现这个页面**根本不认日期参数**——页面标题永远是
"上海黄金交易所<今天>日延时行情"，非交易日照样返回一张全是 `0.0` 的空表；于是旧脚本
在周末、节假日、每天收盘后都只能拿到 `0.0`，一律落到"未取得 Au99.99 数据"。

改抓交易所自己的行情图数据接口 `graph/Dailyhq`（页面图表用的就是它）：返回按日排列的
开盘/收盘/最低/最高，一次请求就拿到历史序列，不用再逐日猜哪天有数据。字段口径明确标为
**最近交易日收盘价**，不再冒充"最新价"。
"""
from guard.ports import http

DAILY = 'https://www.sge.com.cn/graph/Dailyhq'
REFERER = 'https://www.sge.com.cn/sjzx/yshqbg'


def daily(instid='Au99.99'):
    """逐日序列，旧→新。每行 `{date, open, close, low, high}`，单位元/克。

    接口每行是 `[日期, 开盘, 收盘, 最低, 最高]`（顺序已用首尾行的高低关系核对过）。
    """
    j = http.fetch_json(f'{DAILY}?instid={instid}', referer=REFERER) or {}
    rows = j.get('time') or []
    if not rows:
        raise http.FetchError('no_data', f'上金所未返回 {instid} 的日线数据')
    out = []
    for row in rows:
        if not isinstance(row, list) or len(row) < 5:
            continue
        try:
            out.append({'date': str(row[0]), 'open': float(row[1]), 'close': float(row[2]),
                        'low': float(row[3]), 'high': float(row[4])})
        except (TypeError, ValueError):
            continue
    if not out:
        raise http.FetchError('bad_payload', f'上金所 {instid} 的日线数据无法解析')
    return out
