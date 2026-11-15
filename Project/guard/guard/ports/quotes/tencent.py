"""腾讯渠道：实时快照、估值降级、分时。"""
from guard.ports import http

QUOTE = 'https://qt.gtimg.cn/q='
MINUTE = 'https://web.ifzq.gtimg.cn/appstock/app/minute/query?code='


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
