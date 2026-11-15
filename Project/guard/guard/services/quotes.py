"""A 股行情：渠道降级链 + 缓存 + 输出口径。

这是从 `scripts/market/quote.py` 原样搬来的业务部分（解析搬去 `guard/ports/quotes/`）。
搬运时只动三件事：抓取走端口、缓存走 sqlite、参数改成函数入参；**换算口径、字段名、
降级顺序、错误文案一律不动**——这些是用户看数据时的依据，重写不许"顺手优化"。

`standardize_output` 里那句判断尤其不能改：盘中分时是"开盘至该分钟的累计量"，
日线是"交易日全天"，混读会把 4 万手当成全天成交量。
"""
import datetime
import time

from guard.ports import store as store_port
from guard.ports.quotes import eastmoney, sina, tencent

SOURCE = 'eastmoney/sina/tencent 公开行情接口（零搜索额度）'
CACHE_TTL = 60
CACHE_NS = 'market.quote'
TZ = datetime.timezone(datetime.timedelta(hours=8))


def norm(raw):
    """市场推断：显式前缀 > 代码段规则。
    沪市：6 股票 / 9 B股(920 北交所除外) / 5 基金ETF / 7 申购 / 11 可转债；
    北交所：43/83/87 老三板与创新层 / 920 新代码；
    其余（0/3 股票、12 可转债、15/16/18 基金、20 B股）归深市。"""
    raw = raw.strip().lower()
    if raw[:2] in ('sh', 'sz', 'bj'):
        mkt, code = raw[:2], raw[2:]
    elif raw.startswith('920'):
        mkt, code = 'bj', raw
    elif raw.startswith(('5', '6', '7', '9', '11')):
        mkt, code = 'sh', raw
    elif raw.startswith(('43', '83', '87')):
        mkt, code = 'bj', raw
    else:
        mkt, code = 'sz', raw
    return mkt, code


def secid_of(mkt, code):
    """东财的 secid：沪市 1.、深市 0.、北交所 0. + 代码（沿用旧实现，未改）。"""
    return ('1.' if mkt == 'sh' else '0.') + code


def market_session(now=None):
    """返回中国市场交易时段，所有字段使用同一 Asia/Shanghai 时间口径。"""
    now = now or datetime.datetime.now(TZ)
    t = now.time()
    weekday = now.weekday() < 5
    if weekday and (datetime.time(9, 30) <= t <= datetime.time(11, 30) or datetime.time(13) <= t <= datetime.time(15)):
        return 'trading'
    if weekday and t < datetime.time(9, 30):
        return 'pre_open'
    if weekday and t < datetime.time(15, 30):
        return 'post_close_pending'
    return 'closed'


def standardize_output(out, now=None):
    """给不同行情渠道补齐统一口径，避免把盘中累计和日线全天混读。"""
    now = now or datetime.datetime.now(TZ)
    out['fetchedAt'] = now.isoformat(timespec='seconds')
    out['timezone'] = 'Asia/Shanghai'
    out['session'] = market_session(now)
    rt = out.get('realtime')
    val = out.get('valuation')
    if isinstance(rt, dict) and isinstance(val, dict) and val.get('name'):
        # 东财实时渠道不回传名称；用估值渠道的正式证券名回填，避免只有代码。
        if not rt.get('name') or rt.get('name') == out.get('code'):
            rt['name'] = val['name']
    if isinstance(rt, dict):
        rt.setdefault('asOf', out.get('fetchedAt'))
        rt.setdefault('timezone', out.get('timezone', 'Asia/Shanghai'))
        # 对外统一使用股；保留原始 vol 以便追溯渠道口径。
        raw_vol = rt.get('vol')
        raw_unit = rt.get('volUnit')
        if isinstance(raw_vol, (int, float)):
            rt['volumeShares'] = raw_vol * 100 if raw_unit == '手' else raw_vol
            rt['volumeLots'] = raw_vol if raw_unit == '手' else raw_vol / 100
        rt.setdefault('amountUnit', '元')
        rt.setdefault('priceUnit', '元/股')
        rt.setdefault('pctUnit', '%')
        rt.setdefault('period', '今日开盘至抓取时刻（累计）')
        rt.setdefault('scope', '盘中实时快照')

    intraday = out.get('intraday')
    if isinstance(intraday, dict):
        intraday.setdefault('scope', '今日分时；成交量/成交额为开盘至各分钟的累计值')
        rows = intraday.get('rows')
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, dict) and isinstance(row.get('cumVol'), (int, float)):
                    row['cumVolumeShares'] = row['cumVol'] * 100 if row.get('cumVolUnit') == '手' else row['cumVol']

    # 让最常用的比较数据集中在 summary，不需要调用方自己猜字段含义。
    if isinstance(rt, dict):
        out['summary'] = {
            'asOf': out.get('fetchedAt'),
            'price': rt.get('price'),
            'priceUnit': '元/股',
            'changePct': rt.get('pct'),
            'todayCumulativeVolumeShares': rt.get('volumeShares'),
            'todayCumulativeAmountYuan': rt.get('amount'),
            'period': '今日开盘至抓取时刻',
            'isFullTradingDay': False,
        }
        if isinstance(val, dict) and not val.get('error'):
            for k in ('totalMarketCapYuan', 'floatMarketCapYuan', 'peTtm', 'peLy', 'peDynamic',
                      'pb', 'psTtm', 'peTtmPercentile5y', 'pbPercentile10y'):
                if val.get(k) is not None:
                    out['summary'][k] = val[k]

    kline = out.get('kline')
    if isinstance(kline, list):
        closes = [r.get('close') for r in kline if isinstance(r, dict) and isinstance(r.get('close'), (int, float))]
        volumes = [r.get('vol') for r in kline if isinstance(r, dict) and isinstance(r.get('vol'), (int, float))]
        if closes:
            def avg(seq):
                return round(sum(seq) / len(seq), 4) if seq else None

            last = closes[-1]
            v20 = volumes[-20:] if volumes else []
            out['technical'] = {
                'asOf': kline[-1].get('date') if kline else None,
                'latestClose': last,
                'returnFromFirstPct': round((last / closes[0] - 1) * 100, 2) if closes[0] else None,
                'periodHigh': max(closes), 'periodLow': min(closes),
                'sma20': avg(closes[-20:]), 'sma60': avg(closes[-60:]),
                'latestVolume': volumes[-1] if volumes else None,
                'avgVolume20': avg(v20),
                'volumeRatio20': round(volumes[-1] / avg(v20), 2) if volumes and avg(v20) else None,
                'trend': '上升' if len(closes) >= 20 and last > avg(closes[-20:]) else '偏弱或整理',
                'interpretation': '技术指标仅基于返回的日线，不构成投资建议'
            }
        out['daily'] = {
            'scope': '历史日线；每一行都是对应交易日全天',
            'volUnit': '股',
            'amountUnit': '元',
            'rows': kline,
        }

    out['schemaVersion'] = '2.0'
    out['dataGuide'] = {
        'time': 'fetchedAt、realtime.asOf、daily.rows[].date 均为数据时间；fetchedAt使用Asia/Shanghai',
        'realtime': '当前价格，以及今日截至抓取时刻的累计成交量/成交额',
        'intraday': '今天各分钟的累计成交数据，不是单分钟成交量',
        'daily': '历史交易日全天数据，可与其他交易日直接比较',
        'volumeUnits': '股或手；字段中的 volUnit/cumVolUnit 会明确标注',
        'amountUnit': '元',
        'valuation': 'PE/PB/股本/市值估值快照；市值单位元、股本单位股；peTtmPercentile5y/pbPercentile10y 为东财官方历史分位，越大越接近历史高位；财报分母滞后于最新报告期',
    }
    return out


def _try(label, fn, errs):
    """按顺序试渠道，第一个成功的胜出；失败原因记下来，全都失败时原样回给调用方。"""
    try:
        return fn()
    except Exception as e:  # 渠道异常不外抛：多源降级本来就是靠"这家挂了换下家"
        errs.append(f'{label}: {e}')
        return None


def first_working(channels, warnings, label):
    """按顺序试渠道，第一个有值的胜出；失败原因带上渠道名记进 warnings。

    `channels` 是 `(名字, 无参函数)` 序列。这是行情多源降级的唯一写法：
    决策审计、盘中低吸以前各抄一份，连"哪个渠道报的错"都打不出来。
    """
    for name, fn in channels:
        try:
            value = fn()
        except Exception as exc:            # noqa: BLE001  降级本来就是"这家挂了换下家"
            warnings.append(f'{label}.{name}: {exc}')
            continue
        if value:
            return value
    return None


def realtime_any(symbol, warnings=None):
    """实时快照降级：东财→新浪→腾讯。返回第一个有值的快照，全挂给 None。"""
    warnings = [] if warnings is None else warnings
    mkt, code = norm(symbol)
    sym = mkt + code
    secid = secid_of(mkt, code)
    return first_working(
        (('eastmoney', lambda: eastmoney.realtime(secid, code)),
         ('sina', lambda: sina.realtime(sym)),
         ('tencent', lambda: tencent.realtime(sym))), warnings, 'realtime')


def quote(symbol, *, all_=False, intraday=False, kline_n=0, use_cache=True,
          store=None, now=None, today=None):
    """取一只股票的行情。参数与旧的 `quote.py` 命令行一一对应，输出逐字段一致。"""
    mkt, code = norm(symbol)
    sym = mkt + code
    secid = secid_of(mkt, code)
    store = store if store is not None else store_port.default_store()
    now = now or datetime.datetime.now(TZ)

    if all_ and not kline_n:
        kline_n = 20
    fetched_at = time.strftime('%Y-%m-%d %H:%M:%S')
    out = {'market': mkt, 'code': code, 'fetchedAt': fetched_at,
           'source': SOURCE,
           'query': {'code': code, 'market': mkt, 'fetchedAt': fetched_at},
           'scope': '实时快照 + 今日分时累计 + 历史日线（按参数返回）'}

    cached = store.get(CACHE_NS, f'{code}_rt', CACHE_TTL) if use_cache else None
    if cached:
        out['realtime'] = cached
        out['realtime']['cached'] = True
    else:
        errs = []
        rt = _try('eastmoney', lambda: eastmoney.realtime(secid, code), errs)
        if not rt:
            rt = _try('sina', lambda: sina.realtime(sym), errs)
        if not rt:
            rt = _try('tencent', lambda: tencent.realtime(sym), errs)
        if not rt:
            out['rtErrors'] = errs
        else:
            out['realtime'] = rt
            if use_cache:
                store.put(CACHE_NS, f'{code}_rt', rt)

    val_errs = []
    val = store.get(CACHE_NS, f'{code}_val', CACHE_TTL) if use_cache else None
    if not val:
        val = _try('valuation', lambda: _valuation_any(secid, sym), val_errs)
    if val:
        out['valuation'] = val
        if use_cache:
            store.put(CACHE_NS, f'{code}_val', val)
    else:
        out['valuation'] = {'error': '估值渠道均失败', 'detail': val_errs}

    if intraday:
        idata = _try('tencent', lambda: tencent.intraday(sym), [])
        if not idata:
            idata = _try('sina', lambda: sina.intraday(sym), [])
        out['intraday'] = idata or {'error': '分时渠道均失败'}

    if kline_n > 0:
        try:
            out['kline'] = kline_any(secid, sym, kline_n, today)
        except Exception as e:
            out['kline'] = {'error': str(e)}

    return standardize_output(out, now)


def _valuation_any(secid, sym):
    try:
        return eastmoney.valuation(secid)
    except Exception:
        return tencent.valuation(sym)


def kline_any(secid, sym, n, today=None):
    """日K多源降级：东财优先，失败退新浪。口径（条数、today 过滤）由各渠道端口管。"""
    try:
        return eastmoney.kline(secid, n, today=today)
    except Exception:
        return sina.kline(sym, n)
