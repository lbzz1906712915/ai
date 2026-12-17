"""A 股实时报价：按代码批量取现价与当日涨跌（/api/v1/stocks/quotes）。

不维护自选清单：调用方给什么代码就查什么代码，一次最多 50 只。
腾讯批量接口一条请求拿全（q=sh600346,sz002714），单次往返 0.1 秒级；
腾讯缺字段或失败时逐只走东财兜底。

口径（price=现价、preClose=昨收、change=涨跌额、pct=涨跌幅%），
时间戳用交易所返回的行情时点，不自己编。
"""
import datetime
import re
import threading
import time
import urllib.request

TZ_CN = datetime.timezone(datetime.timedelta(hours=8))

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
TENCENT_URL = "https://qt.gtimg.cn/q=%s"
EASTMONEY_URL = ("https://push2.eastmoney.com/api/qt/stock/get?secid=%s&"
                 "fields=f43,f58,f60,f169,f170")

CACHE_TTL = 5.0        # 5 秒：够挡住连点，也不至于显示过期价
MIN_INTERVAL = 1.0     # 同一进程两次外呼的最小间隔（腾讯限流保护）
MAX_SYMBOLS = 50
_SYMBOL_RE = re.compile(r'(?:sh|sz|bj)?[0-9]{6}', re.IGNORECASE)
_lock = threading.Lock()
_cache = {}            # 键=排序后的代码串；值={'at': 时间, 'data': 回包}
_last_call = 0.0


def parse_symbols(raw):
    """入参归一：支持 symbol=600346 或 symbols=sh600346,sz002714；返回 6 位代码列表。"""
    if isinstance(raw, str):
        raw = re.split(r'[,\s]+', raw.strip())
    out = []
    for item in raw or []:
        s = str(item).strip()
        if not s:
            continue
        if not _SYMBOL_RE.fullmatch(s):
            raise ValueError(f'symbol 必须是 6 位 A 股代码，可带 sh/sz/bj 前缀：{s}')
        s = s.lower()
        code = s[2:] if s[:2] in ('sh', 'sz', 'bj') else s
        if code not in out:
            out.append(code)
    if not out:
        raise ValueError('symbols 必填：逗号分隔的 6 位 A 股代码，如 600346,002714')
    if len(out) > MAX_SYMBOLS:
        raise ValueError(f'一次最多查 {MAX_SYMBOLS} 只')
    return out


def _prefix(symbol):
    """6 位代码 → 市场前缀（沪深北三市，与旧 quote.py 的推断规则一致）。"""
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
    """东财单只兜底：腾讯挂了或字段缺失时用（scale=100，与旧 quote.py 同一口径）。"""
    import json
    prefix = _prefix(symbol)
    code = prefix[2:]
    market = '1' if prefix.startswith('sh') else '0'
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
    """取一批标的的实时快照；返回 {带前缀代码: 快照}。"""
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
    """中国市场交易时段（Asia/Shanghai 口径，与旧 quote.py 的 market_session 同一套规则）。"""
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


def quotes(symbols, force=False):
    """按代码取现价 + 当日涨跌（/api/v1/stocks/quotes）。

    带 5 秒缓存：同一批代码的连点、多端同时要数据都只打一次外呼。
    force=True 跳过缓存直接打上游，但仍回写缓存——绕开的是"读旧值"，不是"省外呼"。
    """
    codes = parse_symbols(symbols)
    key = ','.join(sorted(codes))
    now = time.time()
    with _lock:
        entry = _cache.get(key)
        cached = None if force else (entry['data'] if entry and now - entry['at'] < CACHE_TTL else None)
    if cached is not None:
        return cached
    raw = fetch(codes)
    items = []
    for code in codes:
        q = raw.get(_prefix(code))
        if not q:
            continue
        items.append({'symbol': code, 'name': q.get('name'),
                      'price': q.get('price'), 'preClose': q.get('preClose'),
                      'change': q.get('change'), 'pct': q.get('pct'),
                      'open': q.get('open'), 'high': q.get('high'), 'low': q.get('low'),
                      'time': q.get('time'), 'channel': q.get('channel')})
    cached = {'ok': True, 'items': items,
              'fetchedAt': datetime.datetime.now(TZ_CN).strftime('%Y-%m-%d %H:%M:%S'),
              'session': _session()}
    with _lock:
        _cache[key] = {'at': now, 'data': cached}
        if len(_cache) > 200:                      # 缓存无上限会随代码组合无限长
            oldest = min(_cache, key=lambda k: _cache[k]['at'])
            _cache.pop(oldest, None)
    return cached
