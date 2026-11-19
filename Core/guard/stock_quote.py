"""批量实时行情：给 AI/脚本取价用（App 已无股票入口），只要现价与当日涨跌。

为什么不用 scripts/market/quote.py：那条链路是为个股综合分析设计的，一次一个标的、
带估值与日K、脚本内还有 1.2 秒最小间隔，首页这种"三只股票秒级刷新"用不上。
这里直接打腾讯批量接口（q=sh600346,sz002714 一条请求拿全部），单次往返 0.1 秒级。

口径与 quote.py 一致（price=现价、preClose=昨收、change=涨跌额、pct=涨跌幅%），
时间戳用交易所返回的行情时点，不自己编。
标的清单跟着 tool_manifest 登记表走（group=stocks 的条目带 symbol 字段），
新增个股只加登记数据，本模块不用改。
"""
import datetime
import threading
import time
import urllib.request

from . import tool_manifest

TZ_CN = datetime.timezone(datetime.timedelta(hours=8))

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
TENCENT_URL = "https://qt.gtimg.cn/q=%s"
EASTMONEY_URL = ("https://push2.eastmoney.com/api/qt/stock/get?secid=%s&"
                 "fields=f43,f58,f60,f169,f170")

CACHE_TTL = 5.0        # 5 秒：够挡住连点，也不至于显示过期价
MIN_INTERVAL = 1.0     # 同一进程两次外呼的最小间隔（腾讯限流保护）
_lock = threading.Lock()
_cache = {'at': 0.0, 'data': None}
_last_call = 0.0


def tracked_stocks():
    """清单里 group=stocks 的条目就是"我里面加的这几只股票"（带 symbol 才能取价）。"""
    out = []
    for t in tool_manifest.tools():
        if t.get('group') != 'stocks':
            continue
        sym = str(t.get('symbol') or '').strip()
        if not sym:
            continue
        out.append({'id': t.get('id'), 'name': t.get('name'), 'symbol': sym,
                    'reportKind': t.get('reportKind') or t.get('id')})
    return out


def _prefix(symbol):
    """6 位代码 → 市场前缀（沪深北三市，与 quote.py 的推断规则一致）。"""
    s = symbol.strip().lower()
    if s[:2] in ('sh', 'sz', 'bj'):
        return s[:2] + s[2:]
    if s.startswith('920'):
        return 'bj' + s
    if s.startswith(('6', '9', '5', '7', '11')):
        return 'sh' + s
    if s.startswith(('43', '83', '87')):
        return 'bj' + s
    return 'sz' + s


def _http(url):
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Referer': 'https://gu.qq.com/'})
    with urllib.request.urlopen(req, timeout=6) as resp:
        return resp.read()


def _tencent(symbols):
    """腾讯批量：一条请求拿全部，字段位置固定（已实测交叉验证）。"""
    q = ','.join(_prefix(s) for s in symbols)
    raw = _http(TENCENT_URL % q).decode('gbk', errors='replace')
    out = {}
    for line in raw.strip().split('\n'):
        if '="' not in line:
            continue
        key = line.split('=')[0].strip().replace('v_', '')
        parts = line.split('"')[1].split('~')
        if len(parts) < 35:
            continue
        def num(i):
            try:
                return float(parts[i])
            except (ValueError, IndexError):
                return None
        out[key] = {
            'name': parts[1], 'code': parts[2],
            'price': num(3), 'preClose': num(4), 'open': num(5),
            'change': num(31), 'pct': num(32),
            'high': num(33), 'low': num(34),
            'time': parts[30],
            'channel': 'tencent',
        }
    return out


def _eastmoney(symbol):
    """东财单只兜底：腾讯挂了或字段缺失时用（scale=100，与 quote.py 同一口径）。"""
    import json
    code = _prefix(symbol)[2:]
    market = '1' if _prefix(symbol).startswith('sh') else '0'
    j = json.loads(_http(EASTMONEY_URL % (market + '.' + code)).decode('utf-8', errors='replace'))
    d = j.get('data') or {}

    def num(k):
        v = d.get(k)
        return round(v / 100.0, 3) if isinstance(v, (int, float)) else None

    return {
        'name': d.get('f58'), 'code': code,
        'price': num('f43'), 'preClose': num('f60'),
        'change': num('f169'), 'pct': num('f170'),
        'open': num('f46'), 'high': num('f44'), 'low': num('f45'),
        'time': None, 'channel': 'eastmoney',
    }


def fetch(symbols):
    """取一批标的的实时快照；返回 {symbol: 快照}。"""
    global _last_call
    if not symbols:
        return {}
    with _lock:
        wait = MIN_INTERVAL - (time.time() - _last_call)
        if wait > 0:
            time.sleep(wait)
        _last_call = time.time()
        got = {}
        try:
            got = _tencent(symbols)
        except Exception:
            got = {}
        for s in symbols:
            key = _prefix(s)
            if key in got and got[key].get('price') is not None:
                continue
            try:
                got[key] = _eastmoney(s)
            except Exception:
                pass
    return got


def _session():
    """中国市场交易时段（Asia/Shanghai 口径，与 quote.py 的 market_session 同一套规则）。"""
    now = datetime.datetime.now(TZ_CN)
    t = now.time()
    weekday = now.weekday() < 5
    if weekday and (datetime.time(9, 30) <= t <= datetime.time(11, 30) or datetime.time(13) <= t <= datetime.time(15)):
        return 'trading'
    if weekday and t < datetime.time(9, 30):
        return 'pre_open'
    if weekday and t < datetime.time(15, 30):
        return 'post_close_pending'
    return 'closed'


def quotes(force=False):
    """自选个股现价 + 当日涨跌（/api/v1/stocks/quotes）。

    带 5 秒缓存：首页刷新、下拉刷新、多个盒子同时要数据都只打一次外呼。
    force=True（行情卡上的「刷新」按钮）跳过缓存直接打上游，但仍回写缓存，
    绕开的是"读旧值"，不是"省外呼"——点一次就实拿一次最新价。
    """
    stocks = tracked_stocks()
    symbols = [s['symbol'] for s in stocks]
    if not symbols:
        return {'ok': True, 'items': [], 'fetchedAt': None, 'session': 'no-symbol'}
    now = time.time()
    with _lock:
        cached = None if force else (_cache['data'] if now - _cache['at'] < CACHE_TTL else None)
    if cached is None:
        raw = fetch(symbols)
        items = []
        for s in stocks:
            q = raw.get(_prefix(s['symbol']))
            if not q:
                continue
            items.append({'id': s['id'], 'name': s['name'], 'symbol': s['symbol'],
                          'reportKind': s['reportKind'],
                          'price': q.get('price'), 'preClose': q.get('preClose'),
                          'change': q.get('change'), 'pct': q.get('pct'),
                          'quoteName': q.get('name'), 'time': q.get('time'),
                          'channel': q.get('channel')})
        cached = {'ok': True, 'items': items,
                  'fetchedAt': datetime.datetime.now(TZ_CN).strftime('%Y-%m-%d %H:%M:%S'),
                  'session': _session()}
        with _lock:
            _cache['at'] = now
            _cache['data'] = cached
    return cached
