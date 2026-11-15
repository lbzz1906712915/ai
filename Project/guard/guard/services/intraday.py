# -*- coding: utf-8 -*-
"""盘中低吸辅助（kind=bottom）：三层结构一次输出——位置层 / 确认信号 / 档位预案。

三层结构（2026-09-09 与用户约定的草案，阈值样本=1 天，待实盘积累验证）：
  位置层（开盘前静态）：昨低 / 近5日低 / MA20 / 半年箱位(P-09) / 500日烈火区域(P-07 转趋势判定)
  确认层（盘中动态）：
    S1 卖压枯竭：新低分钟量 < 前一新低分钟量的 60%，且此后 3 分钟不创新低
    S2 回踩不破：反弹后回踩形成更高低点（回踩低点 > 前一波段低点），确认于再度回升
    VWAP 过滤：现价高于分时均价 1% 以上 → 追高警戒（不禁止，提示）
  档位层：确认 40% / 回踩加 30% / 收复下跌起点 30%，给 budget 时折算股数（向下取整到 100 股）

算法从旧脚本整段搬来，阈值与公式一行未改；这些阈值是"规则触发状态"的判据，
不是买卖指令，最终决策按 ai/memory/persona/ 原则。

渠道降级顺序照旧：实时 东财→新浪→腾讯，分时 腾讯→新浪，日K 东财→新浪。
"""
import time

from guard.ports.quotes import eastmoney, sina, tencent
from guard.services import quotes

SOURCE = 'eastmoney/sina/tencent 公开行情接口（零搜索额度）'
SCHEMA_VERSION = '1.0'
DISCLAIMER = ('映射自用户三层结构与烈火量能思想；阈值样本仅 2026-09-09 单日回测，'
              '信号是状态不是指令，买卖决定按 ai/memory/persona/ 原则自查')
ZONE_MIN_GAP_PCT = 0.5  # 相邻档位最小间隔；差价小于此的参考位合并，避免 18.12/18.11 这类一分为二
USAGE = '用法: intraday_bottom.py <A股代码> [--budget 元] [--kline N]'


class IntradayError(Exception):
    """带错误码的失败。旧脚本的错误信封是 `{"error": {...}}` 且退出码 1，保持原样。"""

    def __init__(self, code, message, status=400, retryable=False):
        super().__init__(f'{code}: {message}')
        self.code = code
        self.message = message
        self.status = status
        self.retryable = retryable

    def envelope(self):
        return {'error': {'code': self.code, 'message': self.message,
                          'status': self.status, 'retryable': self.retryable}}


# ---------- 纯函数（可单测） ----------

def parse_minutes(rows):
    """累计量额 → 每分钟增量 + 累计VWAP。t 保持 HHMM 字符串便于比较。"""
    prev_v = prev_a = 0
    cumv = cuma = 0.0
    mins = []
    for r in rows:
        vol = (r['cumVol'] - prev_v) * (100 if r.get('cumVolUnit') == '手' else 1)
        amt = r['cumAmt'] - prev_a
        prev_v, prev_a = r['cumVol'], r['cumAmt']
        cumv += vol
        cuma += amt
        mins.append({'t': str(r['t']).zfill(4), 'price': float(r['price']),
                     'vol': vol, 'amt': amt,
                     'vwap': round(cuma / cumv, 4) if cumv else None})
    return mins


def new_lows(mins):
    """逐分钟创新低序列：[{t, price, vol}]，price 为当时的最低价。"""
    lows, cur = [], None
    for m in mins:
        if cur is None or m['price'] < cur:
            cur = m['price']
            lows.append({'t': m['t'], 'price': m['price'], 'vol': m['vol']})
    return lows


def detect_s1(mins, ratio=0.6, hold=3):
    """S1 卖压枯竭：最后一次创新低成交量 < 前一次的 ratio，且此后 hold 分钟无新低。
    返回 {state, lowPrice, lowTime, confirmPrice, confirmTime, detail}"""
    lows = new_lows(mins)
    idx = {m['t']: i for i, m in enumerate(mins)}
    base = {'state': 'waiting', 'detail': '尚未出现满足条件的卖压枯竭结构'}
    if len(lows) < 2:
        base['detail'] = '创新低不足两次，卖压对比不成立'
        return base
    last, prev = lows[-1], lows[-2]
    if last['vol'] >= prev['vol'] * ratio:
        base['detail'] = (f"最近新低 {last['t']} 量 {last['vol']:.0f} 未缩至前次 "
                          f"{prev['t']} 量 {prev['vol']:.0f} 的 {int(ratio * 100)}%")
        return base
    i0 = idx[last['t']]
    after = mins[i0 + 1:]
    if len(after) < hold:
        base.update({'state': 'counting',
                     'detail': f"新低后仅 {len(after)} 分钟，需 {hold} 分钟不创新低"})
        return base
    confirm = after[hold - 1]
    return {'state': 'fired', 'lowPrice': last['price'], 'lowTime': last['t'],
            'confirmPrice': confirm['price'], 'confirmTime': confirm['t'],
            'detail': (f"{last['t']} 新低 {last['price']} 量 {last['vol']:.0f} "
                       f"（前次 {prev['vol']:.0f} 的 {last['vol'] / prev['vol'] * 100:.0f}%），"
                       f"{confirm['t']} 确认 {hold} 分钟不创新低")}


def swing_lows(mins, w=3):
    """±w 分钟窗口的局部低点序列：[{t, price}]。
    更低的新低替换上一条（仍处下跌段）；回升后的更高低点追加为新一波段。"""
    out = []
    for i in range(w, len(mins) - w):
        p = mins[i]['price']
        if p <= min(m['price'] for m in mins[i - w:i + w + 1]):
            if not out:
                out.append({'t': mins[i]['t'], 'price': p})
            elif p < out[-1]['price']:
                out[-1] = {'t': mins[i]['t'], 'price': p}
            elif p > out[-1]['price']:
                out.append({'t': mins[i]['t'], 'price': p})
            # 与上一条等价视为同一平台，不重复记
    return out


def detect_s2(mins, w=3, max_span=60):
    """S2 回踩不破：最近两个波段低点 L1 < L2（更高低点），现价回升脱离 L2。
    返回 {state, l1:{t,price}, l2:{t,price}, confirmPrice, confirmTime, detail}"""
    sl = swing_lows(mins, w)
    base = {'state': 'waiting', 'detail': '尚未形成更高低点结构'}
    if len(sl) < 2:
        base['detail'] = '波段低点不足两个'
        return base
    l1, l2 = sl[-2], sl[-1]
    if l2['price'] <= l1['price']:
        return {'state': 'waiting', 'detail': '最近两个波段低点未抬高（更低或持平）'}
    idx = {m['t']: i for i, m in enumerate(mins)}
    i2 = idx[l2['t']]
    if len(mins) - i2 > max_span:
        return {'state': 'stale', 'detail': '更高低点形成超过 60 分钟，结构参考性下降'}
    confirm = min((m for m in mins[i2 + 1:] if m['price'] > l2['price']),
                  key=lambda m: m['t'], default=None)
    if not confirm:
        base['detail'] = '更高低点已出现，等待回升确认'
        return base
    return {'state': 'fired', 'l1': l1, 'l2': l2,
            'confirmPrice': confirm['price'], 'confirmTime': confirm['t'],
            'detail': (f"{l1['t']} 低 {l1['price']} → {l2['t']} 回踩 {l2['price']} 不破 → "
                       f"{confirm['t']} 回升 {confirm['price']} 确认")}


def vwap_filter(price, vwap, limit=1.0):
    if not vwap:
        return {'state': 'unknown', 'detail': '分时均价不可用'}
    pct = round((price / vwap - 1) * 100, 2)
    if pct > limit:
        return {'state': 'warn', 'priceVsVwapPct': pct,
                'detail': f'现价高于分时均价 {pct}%（>{limit}%），追高警戒，建议等回踩'}
    return {'state': 'ok', 'priceVsVwapPct': pct,
            'detail': f'现价距分时均价 {pct:+.2f}%，未触追高警戒'}


def build_ladder(levels, price, budget=None, tr=(0.4, 0.3, 0.3)):
    """levels: 低于现价的候选买区（已排序，低→高）；返回档位预案。
    无 budget 只给区域；有 budget 按确认40/回踩30/收复30 折算股数（100 股取整）。"""
    zones = sorted({round(x, 2) for x in levels if x and x < price}, reverse=True)
    merged = []
    for z in zones:
        if not merged or z < merged[-1] * (1 - ZONE_MIN_GAP_PCT / 100):
            merged.append(z)
    zones = merged[:3]
    if not zones:
        return {'state': 'no-zone', 'detail': '现价已低于全部参考位，无低吸档位（不追高）'}
    roles = ['确认仓 40%', '回踩仓 30%', '收复仓 30%']
    if budget:
        cuts = [round(budget * t) for t in tr]
        ladder = [{'zone': z, 'role': roles[i], 'pct': int(tr[i] * 100),
                   'budget': cuts[i], 'shares': int(cuts[i] / z / 100) * 100}
                  for i, z in enumerate(zones)]
    else:
        ladder = [{'zone': z, 'role': roles[i], 'pct': int(tr[i] * 100)}
                  for i, z in enumerate(zones)]
    return {'state': 'ok', 'ladder': ladder}


# ---------- 数据装配 ----------

def _first_working(channels, warnings, label):
    """按顺序试渠道；第一个成功的胜出，失败原因（带渠道名）记进 warnings。"""
    for name, fn in channels:
        try:
            value = fn()
        except Exception as exc:                # noqa: BLE001  多源降级本就是"这家挂了换下家"
            warnings.append(f'{label}.{name}: {exc}')
            continue
        if value:
            return value
    return None


def report(symbol, budget=0, kline_n=500, today=None):
    """一次完整装配；数据渠道全挂时抛 `IntradayError`，外壳翻成错误信封 + 退出码 1。"""
    symbol = (symbol or '').strip()
    if not symbol:
        raise IntradayError('INVALID_SYMBOL', USAGE)

    mkt, code = quotes.norm(symbol)
    sym = mkt + code
    secid = quotes.secid_of(mkt, code)
    fetched_at = time.strftime('%Y-%m-%d %H:%M:%S')
    out = {'market': mkt, 'code': code, 'fetchedAt': fetched_at,
           'source': SOURCE,
           'query': {'code': code, 'market': mkt, 'budget': budget or None, 'kline': kline_n},
           'scope': '盘中低吸辅助：位置层 + 确认信号 + 档位预案；规则触发状态，非买卖指令',
           'disclaimer': DISCLAIMER}
    warnings = []

    # 实时价 + 名称
    rt = _first_working((('eastmoney', lambda: eastmoney.realtime(secid, code)),
                         ('sina', lambda: sina.realtime(sym)),
                         ('tencent', lambda: tencent.realtime(sym))), warnings, 'realtime')
    if not rt:
        raise IntradayError('UPSTREAM_FAILED',
                            '实时渠道均失败：' + '；'.join(warnings[:3]), 502, True)
    price = rt.get('price')
    if not price:
        raise IntradayError('UPSTREAM_FAILED', '实时渠道未返回价格', 502, True)
    out['realtime'] = {'name': rt.get('name'), 'price': price, 'pct': rt.get('pct'),
                       'pctUnit': '%', 'period': '今日实时快照'}

    # 分时
    idata = _first_working((('tencent', lambda: tencent.intraday(sym)),
                            ('sina', lambda: sina.intraday(sym))), warnings, 'intraday')
    if not idata or not idata.get('rows'):
        raise IntradayError('UPSTREAM_FAILED', '分时渠道均失败，确认信号不可用', 502, True)
    mins = parse_minutes(idata['rows'])
    cur = mins[-1]
    lows = new_lows(mins)
    day_low = min(lows, key=lambda x: x['price']) if lows else None
    out['intraday'] = {
        'price': cur['price'], 'time': cur['t'], 'vwap': cur['vwap'],
        'sessionLow': ({'price': day_low['price'], 'time': day_low['t']} if day_low else None),
        'note': 't 为 HHMM；vwap 为当日累计成交均价（分时均价线）',
    }

    # 日线位置层
    today = today or time.strftime('%Y-%m-%d')
    try:
        bars = quotes.kline_any(secid, sym, kline_n)
    except Exception as exc:                    # noqa: BLE001
        warnings.append(f'kline: {exc}')
        bars = []
    hist = [b for b in bars if b['date'] < today] or bars
    pos = {'note': 'MA/箱位均用已完成交易日（不含今日盘中半根K线）；箱位 % = (现价-箱底)/(箱顶-箱底)'}
    if hist:
        closes = [b['close'] for b in hist]
        pos['prevLow'] = hist[-1]['low']
        pos['low5'] = min(b['low'] for b in hist[-5:])
        pos['ma20'] = round(sum(closes[-20:]) / min(20, len(closes)), 3)
        half = hist[-120:]
        h_lo, h_hi = min(b['low'] for b in half), max(b['high'] for b in half)
        pos['halfYear'] = {'windowDays': len(half), 'boxLow': h_lo, 'boxHigh': h_hi,
                           'positionPct': round((price - h_lo) / (h_hi - h_lo) * 100, 1) if h_hi > h_lo else None,
                           'basis': 'P-09 半年管操作'}
        if len(hist) >= 250:
            big = hist[-500:] if len(hist) >= 500 else hist
            b_lo, b_hi = min(b['low'] for b in big), max(b['high'] for b in big)
            width = (b_hi - b_lo) / b_lo * 100 if b_lo else None
            pos['liehuo500'] = {'windowDays': len(big), 'boxLow': b_lo, 'boxHigh': b_hi,
                                'boxWidthPct': round(width, 1) if width else None,
                                'positionPct': round((price - b_lo) / (b_hi - b_lo) * 100, 1) if b_hi > b_lo else None,
                                'valid': bool(width and width <= 60),
                                'basis': '烈火箱体口径：宽>60% 判无箱体，转 P-07 看趋势'}
    out['position'] = pos

    # 确认信号
    s1 = detect_s1(mins)
    s2 = detect_s2(mins)
    vf = vwap_filter(cur['price'], cur['vwap'])
    fired = [n for n, s in (('S1', s1), ('S2', s2)) if s.get('state') == 'fired']
    out['signals'] = {
        's1': s1, 's2': s2, 'vwapFilter': vf,
        'summary': (f"{'、'.join(fired)} 已触发" if fired
                    else '两信号均未触发——等结构，不猜最低点'),
        'note': 'S1/S2 任一触发即为「低点已现」的可执行状态；两者是或不是与的关系',
    }

    # 档位预案
    out['ladder'] = build_ladder([pos.get('prevLow'), pos.get('low5'), pos.get('ma20')],
                                 price, budget or None)

    out['warnings'] = warnings
    out['schemaVersion'] = SCHEMA_VERSION
    out['dataGuide'] = {
        'time': 'fetchedAt 为抓取时刻；分时 t 为 HHMM；日K 为交易日',
        'signals': 'S1/S2 状态机：waiting→fired / invalidated / stale；fired 才是可执行状态',
        'ladder': 'budget 传入总金额时按 40/30/30 折算股数，向下取整到 100 股；zone 为参考价非挂单价',
        'levels': 'prevLow=昨低、low5=近5日最低、ma20=20日均线、halfYear=半年箱位(P-09)、liehuo500=烈火500日箱',
    }
    return out
