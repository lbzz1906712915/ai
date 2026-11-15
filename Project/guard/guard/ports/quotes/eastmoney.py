"""东方财富渠道：实时快照、估值快照、历史日K、全球指数批量、数据中心报表。

解析逻辑与旧实现逐行一致（字段号、除以 100 的价格口径、保留几位小数都没动）——
重写只换传输层，换算口径不碰。
"""
import datetime
import urllib.parse

from guard.ports import http

BASE = 'https://push2.eastmoney.com/api/qt/stock/get'
HIS = 'https://push2his.eastmoney.com/api/qt/stock/kline/get'
ULIST = 'https://push2.eastmoney.com/api/qt/ulist.np/get'
DATACENTER = 'https://datacenter-web.eastmoney.com/api/data/v1/get'
# 个股 F10（财务摘要、三大报表）在另一台主机上，路径也不同，别和数据中心报表混用。
SECURITIES = 'https://datacenter.eastmoney.com/securities/api/data/v1/get'
REFERER = 'https://quote.eastmoney.com/'


def realtime(secid, name):
    url = (f'{BASE}?secid={secid}'
           '&fields=f43,f44,f45,f46,f47,f48,f57,f58,f60,f170,f169')
    j = (http.fetch_json(url) or {}).get('data') or {}

    def v(k, div=100.0):
        x = j.get(k)
        return round(x / div, 3) if isinstance(x, (int, float)) else None

    return {'name': name, 'price': v('f43'), 'open': v('f46'), 'high': v('f44'),
            'low': v('f45'), 'preClose': v('f60'),
            'pct': round(j.get('f170') / 100.0, 2) if isinstance(j.get('f170'), (int, float)) else None,
            'vol': j.get('f47'), 'amount': j.get('f48'), 'chan': 'eastmoney',
            'volUnit': '手'}


def valuation(secid):
    """估值快照。只输出做过交叉验证的字段：价格×总股本=总市值，价格÷每股净资产=PB，
    PE_TTM 落在静态与动态之间。分位数字段 f167/f168 是东财官方历史分位，非本工具计算。"""
    url = (f'{BASE}?secid={secid}'
           '&fields=f57,f58,f84,f85,f92,f116,f117,f162,f163,f164,f165,f166,f167,f168,f173')
    j = (http.fetch_json(url, referer=REFERER) or {}).get('data') or {}

    def num(k, div=1.0):
        x = j.get(k)
        return round(x / div, 4) if isinstance(x, (int, float)) else None

    if num('f116') is None:
        raise http.FetchError('bad_payload', '东财估值字段缺失')
    return {'chan': 'eastmoney', 'name': j.get('f58'),
            'peTtm': num('f164', 100.0), 'peLy': num('f163', 100.0), 'peDynamic': num('f162', 100.0),
            'peTtmPercentile5y': num('f167', 100.0), 'pbPercentile10y': num('f168', 100.0),
            'pb': num('f166', 100.0), 'psTtm': num('f173'),
            'totalShares': num('f84'), 'floatShares': num('f85'),
            'totalMarketCapYuan': num('f116'), 'floatMarketCapYuan': num('f117'),
            'bookValuePerShare': num('f92'),
            'units': {'pe': '倍', 'pb': '倍', 'ps': '倍', 'percentile': '%（越大越接近历史高位）',
                      'shares': '股', 'marketCap': '元', 'bookValuePerShare': '元/股'},
            'fieldNotes': ('peTtm=滚动市盈率(近12个月)，peLy=静态(上一年报)，peDynamic=动态(当年预测口径)；'
                           'peTtmPercentile5y/pbPercentile10y 为东财官方历史分位，直接用于估值高低判断')}


def kline(secid, n=20, today=None):
    today = today or datetime.date.today()
    beg = (today - datetime.timedelta(days=int(n * 1.6))).strftime('%Y%m%d')
    end = today.strftime('%Y%m%d')
    url = (f'{HIS}?secid={secid}'
           '&fields1=f1,f2,f3&fields2=f51,f52,f53,f54,f55,f56,f57,f58'
           f'&klt=101&fqt=1&beg={beg}&end={end}')
    j = (http.fetch_json(url) or {}).get('data') or {}
    out = []
    for k in j.get('klines') or []:
        p = k.split(',')
        out.append({'date': p[0], 'open': float(p[1]), 'close': float(p[2]),
                    'high': float(p[3]), 'low': float(p[4]), 'vol': float(p[5]),
                    'amount': float(p[6]), 'volUnit': '股', 'amountUnit': '元',
                    'period': '交易日全天'})
    return out[-n:]


FFLOW = 'https://push2his.eastmoney.com/api/qt/stock/fflow/daykline/get'


def etf_snapshot(secid):
    """ETF 快照（`fltt=2` 已标度：现价是元、份额是份、市值是元，不用再除 100）。

    字段：f58 名称、f43 现价、f170 涨跌幅、f84 最新披露总份额、f116 总市值。
    f84 是交易所披露口径（T+1），不是盘中实时申赎——这层区分归业务层讲，端口只管取数。
    """
    url = f'{BASE}?secid={secid}&fields=f43,f57,f58,f84,f116,f170&invt=2&fltt=2'
    j = (http.fetch_json(url, referer=REFERER) or {}).get('data') or {}
    if not j:
        raise http.FetchError('empty', '无快照数据', url)
    return {'name': j.get('f58'), 'price': j.get('f43'), 'changePct': j.get('f170'),
            'shares': float(j.get('f84') or 0), 'marketCapYuan': float(j.get('f116') or 0)}


def fflow(secid, days):
    """主力资金日频（升序）。字段位次与旧实现一致：p[1] 主力净额、p[5] 超大单净额、
    p[11] 收盘、p[12] 涨跌幅——后两个上游偶尔留空，留空给 None，不拿 0 冒充。"""
    url = (f'{FFLOW}?lmt={days}&klt=101&secid={secid}'
           '&fields1=f1,f2,f3,f7&fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61,f62,f63'
           '&ut=b2884a393a59ad64002292a3e90d46a5')
    j = (http.fetch_json(url, referer=REFERER) or {}).get('data') or {}
    rows = []
    for k in j.get('klines') or []:
        p = k.split(',')
        rows.append({'date': p[0], 'mainNet': float(p[1]), 'xlargeNet': float(p[5]),
                     'close': float(p[11]) if len(p) > 11 and p[11] else None,
                     'chgPct': float(p[12]) if len(p) > 12 and p[12] else None})
    return rows


def ulist(secids, fields='f2,f3,f4,f12,f13,f14,f124'):
    """批量取多个标的的最新快照（全球指数走这条）。一次请求拿一批，别一个标的发一次。"""
    url = f'{ULIST}?fltt=2&fields={fields}&secids={",".join(secids)}'
    obj = http.fetch_json(url, referer=REFERER) or {}
    if obj.get('data') is None:
        raise http.FetchError('no_data', f'接口无数据 rc={obj.get("rc")}', url)
    return obj['data'].get('diff') or []


def datacenter(params, timeout=None):
    """数据中心报表（`RPT_INDUSTRY_INDEX` 这类）。参数原样发，不做字段改名。"""
    kw = {'timeout': timeout} if timeout else {}
    return http.fetch_json(DATACENTER + '?' + urllib.parse.urlencode(params), **kw)


def industry_index(indicator_id, page_size=500):
    """行业指数日收盘序列（如费城半导体 `EMI00055562`）：单页取回，按日期去重后升序。

    接口按日期倒序给、偶有同日重复行（修正值），所以先按日期去重再排序——
    "保留先出现的那条"是旧口径，别改成保留最新值。
    """
    obj = datacenter({
        'reportName': 'RPT_INDUSTRY_INDEX', 'columns': 'REPORT_DATE,INDICATOR_VALUE',
        'filter': f'(INDICATOR_ID="{indicator_id}")', 'source': 'WEB', 'client': 'WEB',
        'pageNumber': '1', 'pageSize': str(page_size),
        'sortColumns': 'REPORT_DATE', 'sortTypes': '-1',
    })
    rows = ((obj or {}).get('result') or {}).get('data') or []
    seen, pairs = set(), []
    for r in rows:
        day = str(r.get('REPORT_DATE', ''))[:10]
        value = r.get('INDICATOR_VALUE')
        if day and day not in seen and isinstance(value, (int, float)):
            seen.add(day)
            pairs.append((day, float(value)))
    return sorted(pairs)


def securities(report_name, secucode, page_size=1, sort_columns='REPORT_DATE', sort_types='-1'):
    """个股 F10 报表（财务摘要 `RPT_F10_FINANCE_MAINFINADATA`、三表 `RPT_F10_FINANCE_GINCOME` 等）。

    统一按 `SECUCODE="600519.SH"` 过滤、按报告期倒序，返回原始行（字段名一律东财英文键）。
    """
    params = {
        'reportName': report_name, 'columns': 'ALL',
        'filter': f'(SECUCODE="{secucode}")',
        'pageNumber': '1', 'pageSize': str(page_size),
        'sortTypes': sort_types, 'sortColumns': sort_columns,
    }
    obj = http.fetch_json(SECURITIES + '?' + urllib.parse.urlencode(params), timeout=20) or {}
    return (obj.get('result') or {}).get('data') or []
