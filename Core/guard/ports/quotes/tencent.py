"""腾讯渠道：实时快照、估值降级、分时、海外指数备用源、ifzq 日K。"""
import json
import urllib.parse

from guard.ports import http

QUOTE = 'https://qt.gtimg.cn/q='
MINUTE = 'https://web.ifzq.gtimg.cn/appstock/app/minute/query?code='
FQKLINE = 'https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param='


def realtime(sym):
    p = http.fetch(QUOTE + sym).split('"')[1].split('~')
    return {'name': p[1], 'price': float(p[3]), 'preClose': float(p[4]),
            'open': float(p[5]), 'vol': float(p[6]), 'high': float(p[33]),
            'low': float(p[34]), 'pct': float(p[32]), 'chan': 'tencent',
            'volUnit': '手'}


def valuation(sym):
    """降级估值：字段位置已与东财数据交叉验证（PE_TTM/PB/总市值/流通市值）。"""
    p = http.fetch(QUOTE + sym).split('"')[1].split('~')

    def f(i):
        try:
            return float(p[i])
        except (ValueError, IndexError):
            return None

    if f(45) is None:
        raise http.FetchError('bad_payload', '腾讯估值字段缺失')
    return {'chan': 'tencent', 'name': p[1],
            'peTtm': f(39), 'pb': f(46),
            'totalMarketCapYuan': round(f(45) * 1e8, 2) if f(45) is not None else None,
            'floatMarketCapYuan': round(f(44) * 1e8, 2) if f(44) is not None else None,
            'units': {'pe': '倍', 'pb': '倍', 'marketCap': '元'},
            'fieldNotes': '腾讯降级渠道仅提供 PE_TTM/PB/总市值/流通市值；分位与静态PE请以东财渠道为准'}


def intraday(sym):
    j = http.fetch_json(MINUTE + sym)
    node = j['data'][sym]['data']
    rows = []
    for line in node.get('data', []):
        p = line.split()
        rows.append({'t': p[0], 'price': float(p[1]), 'cumVol': float(p[2]), 'cumAmt': float(p[3]),
                     'cumVolUnit': '手', 'cumAmtUnit': '元',
                     'period': '当日开盘至该分钟'})
    return {'rows': rows, 'chan': 'tencent'}


def global_index(symbol):
    """海外指数备用源（`usNDX`/`hkHSI` 这类代码）。

    字段位置沿用旧实现：3 现价、4 昨收、30 行情时间、31 涨跌额、32 涨跌幅。
    腾讯的指数接口是 GBK，`http.fetch` 会先试 utf-8 再降级到 gbk。
    """
    text = http.fetch(QUOTE + symbol)
    if 'v_pv_none_match' in text:
        raise http.FetchError('not_matched', '腾讯接口未匹配该指数')
    try:
        payload = text.split('="', 1)[1].rsplit('"', 1)[0]
        fields = payload.split('~')
        if len(fields) < 33 or fields[3] in ('', '-', '--'):
            raise ValueError('字段不完整')
        value = float(fields[3])
        previous = float(fields[4])
        change_abs = float(fields[31]) if fields[31] else value - previous
        change_pct = float(fields[32])
        quote_time = fields[30]
    except (IndexError, ValueError) as exc:
        raise http.FetchError('bad_payload', f'腾讯接口返回格式异常: {exc}') from exc
    return {'value': value, 'changePct': change_pct, 'changeAbs': change_abs,
            'quoteTime': quote_time, 'source': '腾讯财经 qt.gtimg.cn', 'sourceSymbol': symbol}


def kline_raw(sym, days=120):
    """ifzq 日K原始行：[[日期, 开, 收, 高, 低, 成交量(手), 成交额?], ...]。

    只做"取出数组"这一步，不换算单位、不拼字段：调用方要的是
    "历史与当日同源同量纲"（两市量能分位就靠这个），换算口径属于业务。
    `qfq` 参数对指数无影响，对个股给前复权价。
    """
    url = FQKLINE + urllib.parse.quote(f'{sym},day,,,{days},qfq')
    text = http.fetch(url, referer='https://gu.qq.com/')
    if '([' not in text and '"day"' not in text:
        raise http.FetchError('bad_payload', f'{sym} 日K获取失败', url)
    try:
        node = json.loads(text)['data'][sym]
    except (KeyError, ValueError) as exc:
        raise http.FetchError('bad_payload', f'{sym} 日K结构异常: {exc}', url) from exc
    return node.get('day') or node.get('qfqday') or []
