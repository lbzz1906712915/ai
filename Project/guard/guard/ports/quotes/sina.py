"""新浪渠道：实时快照、分时、日K、期货主连日K、期货夜盘快照（中间三个是 JSONP 外壳）。"""
import re

from guard.ports import http

REFERER = 'https://finance.sina.com.cn'
JSONP = ('https://quotes.sina.cn/cn/api/jsonp_v2.php/var%20_=/'
         'CN_MarketDataService.getKLineData')
FUTURES_DAILY = ('https://stock2.finance.sina.com.cn/futures/api/jsonp.php/var%20_data=/'
                 'InnerFuturesNewService.getDailyKLine')


def realtime(sym):
    t = http.fetch(f'https://hq.sinajs.cn/list={sym}', referer=REFERER)
    p = t.split('"')[1].split(',')
    price = float(p[3])
    pre = float(p[2])
    return {'name': p[0], 'open': float(p[1]), 'preClose': pre, 'price': price,
            'high': float(p[4]), 'low': float(p[5]), 'vol': float(p[8]),
            'amount': float(p[9]), 'pct': round((price / pre - 1) * 100, 2) if pre else None,
            'chan': 'sina', 'volUnit': '股'}


def intraday(sym, datalen=240):
    rows = http.fetch_jsonp(f'{JSONP}?symbol={sym}&scale=1&ma=no&datalen={datalen}',
                            referer=REFERER)
    return {'rows': [{'t': r['day'], 'price': float(r['close']), 'vol': float(r.get('volume', 0))}
                     for r in rows],
            'chan': 'sina', 'period': '当日开盘至该分钟', 'volUnit': '股'}


def kline(sym, n=20):
    rows = http.fetch_jsonp(f'{JSONP}?symbol={sym}&scale=240&ma=no&datalen={n}',
                            referer=REFERER)
    return [{'date': r['day'][:10], 'open': float(r['open']), 'close': float(r['close']),
             'high': float(r['high']), 'low': float(r['low']), 'vol': float(r.get('volume', 0)),
             'volUnit': '股', 'period': '交易日全天'}
            for r in rows][-n:]


def futures_daily(symbol):
    """期货主连日K（`lc0` 碳酸锂、`al0` 沪铝……），按日期升序。

    只做字段清洗（`d`→date、`c`→close，脏行跳过）和排序；换月跳变由调用方判断，
    这里不剔除——判据是业务口径，不属于渠道。
    """
    rows = http.fetch_jsonp(f'{FUTURES_DAILY}?symbol={symbol}', referer=REFERER)
    out = []
    for row in rows:
        try:
            out.append({'date': row['d'], 'close': float(row['c'])})
        except (KeyError, TypeError, ValueError):
            continue
    out.sort(key=lambda x: x['date'])
    if not out:
        raise http.FetchError('empty', f'{symbol} 日K为空', FUTURES_DAILY)
    return out


def futures_night(symbols):
    """期货夜盘/最新快照（`nf_` 前缀），返回 {代码: {...}}。

    字段位置是这条接口的固定口径：0=名称、2=开、3=高、4=低、8=最新、10=昨结算、
    13=持仓、14=成交量、17=日期。缺腿（某代码没回数据）就不出现在结果里，
    由业务层当"这条腿没有参考价"处理——这里不补 0，补 0 会被当成真价格。
    """
    url = 'https://hq.sinajs.cn/list=' + ','.join(f'nf_{s}0' for s in symbols)
    text = http.fetch(url, referer=REFERER)
    out = {}
    for line in text.splitlines():
        m = re.match(r'var hq_str_nf_([A-Z]+0)="(.*)";', line.strip())
        if not m:
            continue
        symbol = m.group(1)[:-1]
        fields = m.group(2).split(',')
        if len(fields) < 18 or not fields[0]:
            continue

        def num(idx):
            try:
                return float(fields[idx])
            except (IndexError, ValueError):
                return None

        out[symbol] = {
            'name': fields[0],
            'open': num(2), 'high': num(3), 'low': num(4),
            'last': num(8), 'prevSettle': num(10),
            'openInterest': num(13), 'volume': num(14),
            'date': fields[17],
        }
    return out
