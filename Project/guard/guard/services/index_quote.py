"""指数与贵金属行情：全球指数、上海金、费城半导体指数。

三者共用一个返回信封（`data` 是数组、失败带 `error`），差别只在数据源和口径说明。
口径一律照旧：全球指数收盘后是最近交易日收盘、交易中是最新值；上海金与 SOX 都标明非实时。

上海金这一支换过数据来源，原因写在 `guard/ports/quotes/sge.py` 顶部——旧页面在周末和
收盘后只回一屏 `0.0`，等于这份数据长期是坏的。字段名与涨跌幅算法没动，`value` 的含义
由"最新价"明确为"最近交易日收盘价"，`scope` 里写清楚了。
"""
import datetime

from guard.ports.quotes import eastmoney, sge, tencent

TZ = datetime.timezone(datetime.timedelta(hours=8))

# 东方财富 secid；收盘后返回最近收盘，交易中返回最新值。`tencent` 是备用源代码，None 表示没有稳定代码。
GLOBAL_INSTRUMENTS = {
    'nasdaq': {'name': '纳斯达克', 'secid': '100.NDX', 'unit': '点', 'tencent': 'usNDX'},
    'sp500': {'name': '标普500', 'secid': '100.SPX', 'unit': '点', 'tencent': 'usINX'},
    'hang_seng': {'name': '恒生指数', 'secid': '100.HSI', 'unit': '点', 'tencent': 'hkHSI'},
    'hang_seng_tech': {'name': '恒生科技指数', 'secid': '124.HSTECH', 'unit': '点', 'tencent': 'hkHSTECH'},
    'hang_seng_china': {'name': '恒生国企指数', 'secid': '100.HSCEI', 'unit': '点', 'tencent': 'hkHSCEI'},
    # 腾讯接口未找到稳定的美元指数代码，暂不配置备用代码。
    'dxy': {'name': '美元指数', 'secid': '100.UDI', 'unit': '点', 'tencent': None},
}

GLOBAL_SOURCE = '东方财富主源；腾讯财经备用源'
GOLD_SOURCE = '上海黄金交易所官方日行情'
SOX_SOURCE = '东方财富数据中心（RPT_INDUSTRY_INDEX）'

# SOX 的报表标识：数据中心按指标 ID 拉，不按名字搜。
SOX_INDICATOR = 'EMI00055562'


class UnknownInstruments(ValueError):
    """传了不认识的标的 key。调用方按原样回给前端（旧脚本也是这么做的）。"""

    def __init__(self, keys):
        super().__init__('未知标的')
        self.keys = keys


def now_iso(now=None):
    return (now or datetime.datetime.now(TZ)).isoformat(timespec='seconds')


def _index_item(key, meta, row, source, fetched_at):
    """一条指数结果。行情时间是字符串就转成带时区的时间，否则退回抓取时刻。"""
    quote_time = row.get('quoteTime')
    data_as_of = fetched_at
    if isinstance(quote_time, str) and quote_time:
        for fmt in ('%Y-%m-%d %H:%M:%S', '%Y/%m/%d %H:%M:%S'):
            try:
                data_as_of = datetime.datetime.strptime(quote_time, fmt).replace(
                    tzinfo=TZ).isoformat(timespec='seconds')
                break
            except ValueError:
                continue
    return {
        'key': key, 'name': meta['name'], 'value': row.get('value'),
        'changePct': row.get('changePct'), 'changeAbs': row.get('changeAbs'),
        'unit': meta['unit'], 'fetchedAt': fetched_at, 'source': source,
        'sourceSymbol': row.get('sourceSymbol'),
        'scope': '最新行情；收盘后为最近交易日收盘，交易中为最新值',
        'isRealtime': True, 'timezone': 'Asia/Shanghai',
        'quoteTime': quote_time, 'dataAsOf': data_as_of,
    }


def global_indices(keys=None, now=None):
    """全球指数。主源按批请求；主源一旦失败，全部标的改走腾讯备用源。"""
    keys = list(keys or GLOBAL_INSTRUMENTS)
    bad = [k for k in keys if k not in GLOBAL_INSTRUMENTS]
    if bad:
        raise UnknownInstruments(bad)
    fetched_at = now_iso(now)
    results = []
    warnings = []

    try:
        rows = eastmoney.ulist([GLOBAL_INSTRUMENTS[k]['secid'] for k in keys])
        by_code = {str(x.get('f12')): x for x in rows}
        for key in keys:
            meta = GLOBAL_INSTRUMENTS[key]
            code = meta['secid'].split('.', 1)[1]
            row = by_code.get(code)
            if not row:
                raise RuntimeError(f'主源未返回标的: {key}')
            results.append(_index_item(key, meta, {
                'value': row.get('f2'), 'changePct': row.get('f3'),
                'changeAbs': row.get('f4'), 'quoteTime': row.get('f124'),
            }, '东方财富全球指数公开行情接口', fetched_at))
    except Exception as primary_error:
        warnings.append(f'东方财富主源失败，已切换腾讯备用源: {primary_error}')
        results = []
        for key in keys:
            meta = GLOBAL_INSTRUMENTS[key]
            symbol = meta.get('tencent')
            try:
                if not symbol:
                    raise RuntimeError('腾讯暂无稳定的美元指数代码')
                results.append(_index_item(key, meta, tencent.global_index(symbol),
                                           '腾讯财经 qt.gtimg.cn（备用）', fetched_at))
            except Exception as fallback_error:
                results.append({'key': key, 'name': meta['name'],
                                'error': f'主源与腾讯备用源均失败: {fallback_error}',
                                'primaryError': str(primary_error),
                                'fallbackSource': '腾讯财经 qt.gtimg.cn'})

    return {'schemaVersion': '1.1', 'fetchedAt': fetched_at, 'timezone': 'Asia/Shanghai',
            'source': GLOBAL_SOURCE, 'data': results, 'warnings': warnings}


def gold_au9999(now=None):
    """上海金 Au99.99：最近交易日收盘价 + 前一交易日收盘价算涨跌幅。"""
    rows = sge.daily('Au99.99')
    fetched = now_iso(now)
    latest = rows[-1]
    previous = rows[-2] if len(rows) > 1 else None
    prev_value = previous['close'] if previous else None
    change_pct = round((latest['close'] / prev_value - 1) * 100, 2) if prev_value else None
    item = {'key': 'au9999', 'name': '上海金 Au99.99（Au9999）', 'value': latest['close'],
            'changePct': change_pct, 'unit': '元/克', 'dataDate': latest['date'],
            'fetchedAt': fetched, 'source': GOLD_SOURCE,
            'scope': '交易所官方日行情；最近交易日收盘价，非实时行情',
            'previousDataDate': previous['date'] if previous else None,
            'previousValue': prev_value}
    return {'schemaVersion': '1.0', 'fetchedAt': fetched,
            'source': GOLD_SOURCE, 'data': [item]}


def sox(now=None):
    """费城半导体指数 SOX：东方财富数据中心最近交易日收盘。"""
    obj = eastmoney.datacenter({
        'reportName': 'RPT_INDUSTRY_INDEX',
        'columns': 'REPORT_DATE,INDICATOR_VALUE,CHANGE_RATE',
        'filter': f'(INDICATOR_ID="{SOX_INDICATOR}")',
        'source': 'WEB', 'client': 'WEB', 'pageNumber': '1', 'pageSize': '20',
        'sortColumns': 'REPORT_DATE', 'sortTypes': '-1',
    }, timeout=20)
    fetched = now_iso(now)
    rows = obj['result']['data']
    # 页面接口会重复行，按日期去重后取最近一天。
    days = []
    for r in rows:
        day = r.get('REPORT_DATE', ' ')[:10]
        if day not in days:
            days.append(day)
    latest = [r for r in rows if r.get('REPORT_DATE', '')[:10] == days[0]][0]
    item = {'key': 'sox', 'name': '费城半导体指数',
            'value': latest['INDICATOR_VALUE'], 'changePct': latest.get('CHANGE_RATE'),
            'unit': '点', 'dataDate': days[0], 'fetchedAt': fetched,
            'source': SOX_SOURCE, 'scope': '最近交易日收盘；非实时行情',
            'isRealtime': False, 'timezone': 'Asia/Shanghai', 'sourceKey': SOX_INDICATOR}
    return {'schemaVersion': '1.1', 'fetchedAt': fetched, 'timezone': 'Asia/Shanghai',
            'source': SOX_SOURCE, 'data': [item]}


def error_envelope(source, detail, now=None):
    """三个脚本共用的失败信封；形状与旧脚本一致（`data` 为空数组）。"""
    return {'fetchedAt': now_iso(now), 'source': source, 'error': str(detail), 'data': []}
