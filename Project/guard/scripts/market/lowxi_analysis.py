"""低吸三档分析：短线 / 中线 / 长线 — 全部用 Python 公式完成，零 LLM 调用。

调用方式（守护 App「低吸」页 → /v1/market?kind=lowxi-analysis&symbol=...&horizon=...）：
  short  分时级（日内量价/威克夫）+ 日线趋势/量能/MACD     → 沿用旧版逻辑
  mid    周 K + 大盘相对强度 + 威克夫中线阶段（吸筹/上涨/派发/下跌） + 形态扫描
  long   月 K（用 22 交易日合成）+ 估值分位（PE/PB 5年/10年分位）+ 长均线 + 威克夫长期阶段

设计口径：
- 输出永远是「状态描述」不是买卖指令；每档都给 verdict（good/watch/warn/neutral）+ detail
- 大盘相对强度：取上证 sh000001 的同窗口日 K，与个股比 60/120 日收益差（强于大盘 = 板块独立行情）
- 板块级独立判定需要行业指数，本期只到大盘；行业指数入口保留 `sector` 块供后续接入
- 所有数值四舍五入到合理位数；不写注释 "Python script" 之类的解释性字符串
"""
import json
import statistics
import subprocess
import sys
import time
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent

# ============ 通用工具（纯函数，可单测） ============

def _minute_volume_shares(row, prev):
    cur = row.get('cumVolumeShares')
    if cur is None:
        cur = row.get('cumVol', 0) * 100
    if prev is None:
        return cur
    p = prev.get('cumVolumeShares')
    if p is None:
        p = prev.get('cumVol', 0) * 100
    return cur - p


def _avg(seq):
    seq = [v for v in seq if v is not None]
    return (sum(seq) / len(seq)) if seq else 0.0


def _ema(seq, n):
    if not seq:
        return []
    k = 2.0 / (n + 1)
    out = [seq[0]]
    for x in seq[1:]:
        out.append(out[-1] + k * (x - out[-1]))
    return out


def _sma(seq, n):
    seq = [v for v in seq if v is not None]
    if len(seq) < n:
        return None
    return sum(seq[-n:]) / n


def _atr(highs, lows, closes, n=14):
    if len(closes) < n + 1:
        return None
    trs = []
    for i in range(1, len(closes)):
        tr = max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
        trs.append(tr)
    if len(trs) < n:
        return None
    return sum(trs[-n:]) / n


def _swing_lows(prices, win=5):
    """局部低点：两侧 win 分钟内的最小值。"""
    n = len(prices)
    lows = []
    for i in range(win, n - win):
        if prices[i] <= min(prices[i - win:i]) and prices[i] < min(prices[i + 1:i + win + 1]):
            if not lows or prices[i] < lows[-1][1] - 1e-9 or i - lows[-1][0] >= win:
                lows.append((i, prices[i]))
    return lows


def _swing_highs(prices, win=5):
    """局部高点：镜像。"""
    n = len(prices)
    highs = []
    for i in range(win, n - win):
        if prices[i] >= max(prices[i - win:i]) and prices[i] > max(prices[i + 1:i + win + 1]):
            if not highs or prices[i] > highs[-1][1] + 1e-9 or i - highs[-1][0] >= win:
                highs.append((i, prices[i]))
    return highs


# ============ 分时威克夫（短线，4 个判据） ============

def _detect_spring(times, prices, vols, avg_min):
    n = len(prices)
    found = None
    for i in range(15, n - 2):
        prev_min = min(prices[:i])
        if prices[i] >= prev_min:
            continue
        est = prices.index(prev_min)
        if i - est < 15:
            continue
        rec = next((k for k in range(i + 1, min(i + 11, n)) if prices[k] >= prev_min), None)
        if rec is None:
            continue
        seg = [v for v in vols[max(0, i - 1):i + 2] if v > 0]
        seg_avg = (sum(seg) / len(seg)) if seg else 0
        if avg_min > 0 and seg_avg >= avg_min * 1.2:
            found = {'time': times[i], 'recoverTime': times[rec],
                     'breakVolRatio': round(seg_avg / avg_min, 2), 'level': prev_min}
    return found


def _detect_upthrust(times, prices, vols, avg_min, vwap):
    if not vwap or prices[-1] >= vwap:
        return None
    n = len(prices)
    found = None
    for i in range(5, n):
        if prices[i] < vwap * 1.005:
            continue
        back = next((k for k in range(i + 1, n) if prices[k] < vwap), None)
        if back is None:
            continue
        seg = [v for v in vols[max(0, i - 2):i + 1] if v > 0]
        seg_avg = (sum(seg) / len(seg)) if seg else 0
        if avg_min > 0 and seg_avg < avg_min:
            found = {'time': times[i], 'backTime': times[back], 'top': prices[i]}
    return found


def _down_leg_vols(prices, vols, a, b):
    return [vols[i] for i in range(a, b) if prices[i + 1] < prices[i]]


def _detect_no_supply(times, prices, vols, avg_min):
    n = len(prices)
    tail = 20
    if n < tail * 2:
        return None
    cur = _down_leg_vols(prices, vols, n - tail, n - 1)
    prev = _down_leg_vols(prices, vols, n - tail * 2, n - tail)
    cur_a, prev_a = _avg(cur), _avg(prev)
    if prev_a > 0 and len(prev) >= 3 and cur_a < prev_a * 0.85 and len(cur) >= 3:
        return {'curDownAvg': int(cur_a), 'prevDownAvg': int(prev_a),
                'ratio': round(cur_a / prev_a, 2)}
    return None


def _detect_st_pass(prices, vols, avg_min, session_low, swing_lows):
    if not swing_lows:
        return None
    low_idx, low_px = swing_lows[-1]
    n = len(prices)
    if low_idx > n - 3:
        return None
    recent_hi = max(range(low_idx, n), key=lambda i: prices[i])
    # 测试段：swing low 后反弹高点 → 当前。整段均量与全天均量对比，更直接表达"二次测试缩量"
    seg_vols = [v for v in vols[recent_hi:] if v > 0]
    seg_avg = _avg(seg_vols)
    near = prices[-1] <= session_low * 1.012 and prices[-1] >= session_low
    if near and avg_min > 0 and seg_avg < avg_min * 0.9 and len(seg_vols) >= 3:
        return {'testLow': low_px, 'pullVolRatio': round(seg_avg / avg_min, 2)}
    return None


# ============ 日线指标（短线 + 中线复用） ============

def _daily_trend(kline_rows):
    """均线多头/空头/纠缠 + 量能衰减 + MACD 反转。"""
    rows = [r for r in kline_rows if isinstance(r, dict)
            and isinstance(r.get('close'), (int, float)) and isinstance(r.get('vol'), (int, float))]
    if len(rows) < 60:
        return {'available': False, 'note': f'日线数据不足（{len(rows)}<60 根）'}
    closes = [r['close'] for r in rows]
    vols = [r['vol'] for r in rows]
    highs = [r.get('high', r['close']) for r in rows]
    lows = [r.get('low', r['close']) for r in rows]
    n = len(closes)
    ma20 = sum(closes[-20:]) / 20
    ma30 = sum(closes[-30:]) / 30
    ma60 = sum(closes[-60:]) / 60
    last = closes[-1]
    if last < ma20 and ma20 < ma60:
        trend, trend_text = 'down', '下跌趋势（现价<MA20<MA60）'
    elif last > ma20 and ma20 > ma60:
        trend, trend_text = 'up', '上升趋势（现价>MA20>MA60）'
    else:
        trend, trend_text = 'flat', '震荡/均线纠缠'
    vol5 = sum(vols[-5:]) / 5
    vol20 = sum(vols[-20:]) / 20
    shrink = round(vol5 / vol20, 2) if vol20 > 0 else None
    if shrink is None:
        vol_state = 'unknown'
    elif shrink <= 0.5:
        vol_state = 'extreme'
    elif shrink <= 0.75:
        vol_state = 'decaying'
    else:
        vol_state = 'normal'
    ema12, ema26 = _ema(closes, 12), _ema(closes, 26)
    dif = [a - b for a, b in zip(ema12, ema26)]
    dea = _ema(dif, 9)
    hist = [2 * (a - b) for a, b in zip(dif, dea)]
    shorten_days = 0
    i = n - 1
    while i > 0 and hist[i] < 0 and hist[i] > hist[i - 1]:
        shorten_days += 1
        i -= 1
    j2 = min(range(max(0, n - 15), n), key=lambda x: closes[x])
    j1 = min(range(0, max(0, n - 15)), key=lambda x: closes[x]) if n > 15 else j2
    divergence = (j2 != j1 and closes[j2] < closes[j1] and dif[j2] > dif[j1])
    dif_turn_up = dif[-1] > dif[-2] and dif[-2] < dif[-3]
    if shorten_days >= 3 or divergence or (dif_turn_up and shorten_days >= 2):
        macd_state = 'reversal'
    elif shorten_days >= 2:
        macd_state = 'forming'
    else:
        macd_state = 'none'
    if divergence:
        macd_text = '底背离（新低而 DIF 不新低）'
    elif shorten_days >= 3:
        macd_text = f'绿柱连缩 {shorten_days} 日'
    elif shorten_days == 2:
        macd_text = '绿柱连缩 2 日'
    else:
        macd_text = '无反转迹象'
    low20 = min(lows[-20:])
    # 均线结构动态：MA20 与 MA30/MA60 的交叉天数、差值收敛速度与方向。
    # 双向预警：差值为正且收窄=临死叉；差值为负且收敛=临金叉（转好信号）。纯事实描述。
    import math as _math
    ma20_seq = [sum(closes[i - 19:i + 1]) / 20 for i in range(19, n)]
    ma30_seq = [sum(closes[i - 29:i + 1]) / 30 for i in range(29, n)]
    ma60_seq = [sum(closes[i - 59:i + 1]) / 60 for i in range(59, n)]
    gap2030 = [a - b for a, b in zip(ma20_seq[10:], ma30_seq)]
    gap2060 = [a - b for a, b in zip(ma20_seq[40:], ma60_seq)]

    def _streak_below(seq):
        cnt = 0
        for v in reversed(seq):
            if v < 0:
                cnt += 1
            else:
                break
        return cnt

    def _pair_stats(seq, tag):
        d = {}
        if len(seq) >= 11:
            gap_now, slope = seq[-1], (seq[-1] - seq[-11]) / 10
            d[f'gap{tag}'] = round(gap_now, 3)
            d[f'gap{tag}_10dAgo'] = round(seq[-11], 3)
            d[f'{tag}Slope'] = round(slope, 4)
            if abs(slope) > 1e-9:
                if gap_now < 0 and slope > 0:      # 在下方向零收敛 → 临金叉
                    d[f'cross{tag}'] = 'golden'
                    d[f'estDaysToCross{tag}'] = min(99, _math.ceil(-gap_now / slope))
                elif gap_now > 0 and slope < 0:    # 在上方向零收敛 → 临死叉
                    d[f'cross{tag}'] = 'death'
                    d[f'estDaysToCross{tag}'] = min(99, _math.ceil(gap_now / -slope))
        return d

    ma_structure = {
        'daysMa20BelowMa30': _streak_below(gap2030) if gap2030 else 0,
        'daysMa20BelowMa60': _streak_below(gap2060) if gap2060 else 0,
        'note': '差值=MA20−MA均线；连续为负的天数即下穿后未收回的交易日数；'
                'cross=收敛方向（golden 临金叉/death 临死叉），estDays 为按近10日斜率的外推',
    }
    ma_structure.update(_pair_stats(gap2030, '2030'))
    ma_structure.update(_pair_stats(gap2060, '2060'))
    out = {
        'available': True,
        'trend': trend, 'trendText': trend_text,
        'ma20': round(ma20, 3), 'ma30': round(ma30, 3), 'ma60': round(ma60, 3),
        'ma20BelowMa30': ma20 < ma30,
        'maStructure': ma_structure,
        'last': round(last, 3),
        'volShrink': {'ratio': shrink, 'state': vol_state, 'vol5Avg': int(vol5), 'vol20Avg': int(vol20),
                      'note': '5日均量/20日均量；≤0.5 极致缩量，≤0.75 缩量衰减'},
        'macd': {'state': macd_state, 'text': macd_text, 'shortenDays': shorten_days,
                 'divergence': divergence, 'dif': round(dif[-1], 4), 'dea': round(dea[-1], 4),
                 'hist': round(hist[-1], 4)},
        'low20': low20,
        'lowRef': {'low20': low20, 'bandHigh': round(low20 * 1.05, 2),
                   'note': '20日低点附近为日线低吸参考区（×1.05 上沿）'},
    }
    out['qualified'] = (trend == 'down' and vol_state == 'extreme' and macd_state == 'reversal')
    return out


# ============ 多周期均线体系（量化基础：MA20/30/60/120/240） ============

_MA_WINDOWS = (20, 30, 60, 120, 240)


def _ma_system(kline_rows):
    """量化常用多周期均线体系：现价相对各线位置 + 多空排列 + 短/中/长三档均线状态。
    数据不足 240 根时 MA240 置 None 并如实披露，逐线降级不猜数。"""
    rows = [r for r in kline_rows if isinstance(r.get('close'), (int, float))]
    closes = [r['close'] for r in rows]
    n = len(closes)
    if n < 60:
        return {'available': False, 'note': f'日 K 不足（{n}<60 根），均线体系不评'}
    last = closes[-1]
    mas = {}
    for w in _MA_WINDOWS:
        mas[f'ma{w}'] = round(sum(closes[-w:]) / w, 3) if n >= w else None
    avail = [(w, mas[f'ma{w}']) for w in _MA_WINDOWS if mas[f'ma{w}'] is not None]
    above = [w for w, v in avail if last > v]
    below = [w for w, v in avail if last <= v]
    vals = [v for _, v in avail]
    bull_align = len(vals) >= 3 and all(vals[i] > vals[i + 1] for i in range(len(vals) - 1))
    bear_align = len(vals) >= 3 and all(vals[i] < vals[i + 1] for i in range(len(vals) - 1))
    alignment = ('bullish' if bull_align else 'bearish' if bear_align else 'mixed')
    ma20, ma30, ma60 = mas['ma20'], mas['ma30'], mas['ma60']
    ma120, ma240 = mas['ma120'], mas['ma240']
    # 短线：现价与 MA20/MA30 的相对位置 + 两线交叉方向
    if last < ma20 and ma20 < ma30:
        short_state = 'down'
        if last < ma60:
            short_state = 'down-deep'  # 现价已同时跌破 MA20/30/60，短均线下穿中均线且价在长均线下
    elif last > ma20 and ma20 > ma30:
        short_state = 'up'
    else:
        short_state = 'mixed'
    # 中线：现价与 MA60 + MA20 相对 MA60 + MA60 相对 MA120（半年线）
    mid_ok = [last > ma60, ma20 > ma60] + ([ma60 > ma120] if ma120 is not None else [])
    mid_bad = [last < ma60, ma20 < ma60] + ([ma60 < ma120] if ma120 is not None else [])
    if all(mid_ok):
        mid_state = 'up'
    elif all(mid_bad):
        mid_state = 'down'
    else:
        mid_state = 'mixed'
    # 长线：年线 MA240 定牛熊，MA120 相对 MA240 定趋势方向
    if ma240 is not None:
        if last > ma240 and (ma120 is None or ma120 > ma240):
            long_state = 'up'
        elif last < ma240 and (ma120 is None or ma120 < ma240):
            long_state = 'down'
        else:
            long_state = 'mixed'
    elif ma120 is not None:
        long_state = 'up' if last > ma120 else 'down'
    else:
        long_state = 'mixed'
    high_ref = max(closes[-250:]) if n >= 250 else max(closes)
    return {
        'available': True, 'bars': n,
        'ma': mas, 'last': round(last, 3),
        'high250': round(high_ref, 3),
        'drawdownFromHighPct': round((last / high_ref - 1) * 100, 2),
        'above': above, 'below': below,
        'aboveCount': len(above), 'belowCount': len(below),
        'alignment': alignment,
        'alignmentText': {'bullish': '多头排列（短均线>长均线）', 'bearish': '空头排列（短均线<长均线）',
                          'mixed': '均线缠绕'}[alignment],
        'states': {'short': short_state, 'mid': mid_state, 'long': long_state},
        'note': 'MA20/30/60/120/240 为量化常用均线组；MA240 即年线（约一年交易日）；'
                '状态=现价与各线相对位置及排列方向的判定，不足 240 根时年线不评',
    }


def _ma_state_text(sys_block):
    """均线体系三档状态 → 白话一句（供 verdict 文案与报告共用）。"""
    if not sys_block or sys_block.get('available') is not True:
        return None
    st = sys_block.get('states') or {}
    seg = {'up': '偏多', 'down': '偏空', 'down-deep': '深度偏空', 'mixed': '缠绕'}
    parts = [f'短线均线{seg.get(st.get("short"), "缠绕")}',
             f'中线均线{seg.get(st.get("mid"), "缠绕")}',
             f'年线{seg.get(st.get("long"), "缠绕")}']
    return '；'.join(parts)


# ============ 大盘相对强度（短/中/长都复用） ============

SH_INDEX_SYMBOL = ('sh000001', '1.000001')


def _fetch_quote(symbol, market, intraday=False, kline=0):
    args = [symbol, '--no-cache']
    if intraday:
        args.append('--intraday')
    if kline:
        args.extend(['--kline', str(kline)])
    r = subprocess.run(
        [sys.executable, str(SCRIPT_DIR / 'quote.py'), *args],
        capture_output=True, text=True, timeout=90)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or '').strip()[-200:])
    return json.loads(r.stdout)


def _benchmark_returns(kline_rows, windows=(20, 60, 120)):
    """给定日 K 序列，返回 windows 各窗口的收益率。"""
    closes = [r['close'] for r in kline_rows if isinstance(r.get('close'), (int, float))]
    if len(closes) < max(windows) + 1:
        return {f'r{w}': None for w in windows}
    out = {}
    for w in windows:
        if len(closes) > w:
            out[f'r{w}'] = round((closes[-1] / closes[-1 - w] - 1) * 100, 2)
        else:
            out[f'r{w}'] = None
    return out


def _market_context(symbol, market, stock_rows=None):
    """拉上证指数 260 根日 K，个股日K优先复用主分析已取得的数据，避免重复请求导致中长线超时。"""
    try:
        idx_q = _fetch_quote(SH_INDEX_SYMBOL[0], 'sh', kline=140)
        idx_rows = idx_q.get('kline') or []
    except Exception as e:
        return {'available': False, 'error': f'index: {e}'}
    idx_r = _benchmark_returns(idx_rows, (20, 60, 120))
    if not stock_rows:
        return {'available': True, 'benchmark': {'symbol': 'sh000001', 'returns': idx_r},
                'error': 'stock kline unavailable'}
    sym = (market + symbol) if not symbol.lower().startswith(('sh', 'sz', 'bj')) else symbol.lower()
    stk_r = _benchmark_returns(stock_rows, (20, 60, 120))
    rs = {}
    for k in ('r20', 'r60', 'r120'):
        if stk_r.get(k) is not None and idx_r.get(k) is not None:
            rs[k + 'VsIdx'] = round(stk_r[k] - idx_r[k], 2)
    note = []
    rs60 = rs.get('r60VsIdx')
    if rs60 is not None:
        if rs60 > 5:
            note.append('60 日明显跑赢大盘（>5pp），板块/题材独立行情')
        elif rs60 > 0:
            note.append('60 日小幅跑赢大盘，跟随偏强')
        elif rs60 > -5:
            note.append('60 日略弱于大盘')
        else:
            note.append('60 日明显弱于大盘（<-5pp），跟跌不跟涨')
    return {
        'available': True,
        'benchmark': {'symbol': 'sh000001', 'returns': idx_r},
        'stock': {'symbol': sym.upper(), 'returns': stk_r},
        'relativeStrength': rs,
        'note': '；'.join(note) if note else '相对强度无显著偏移',
        'sector': {'available': False, 'note': '行业指数未接入；先看大盘相对强度，板块独立判定留待后续'},
    }


# ============ 威克夫中线阶段（mid 档专用） ============

def _wyckoff_phase_mid(kline_rows):
    """中线威克夫阶段判别：基于 60~120 个交易日窗口。
    阶段 = 吸筹 / 上涨 / 派发 / 下跌（带再积累/再派发子标记）。
    核心指标：
      1) 区间高低点：近 60 日 vs 前 60 日
      2) 量价背离：价格新高/新低时成交量是否跟进
      3) 突破/跌破：近 5 日收盘是否突破前 60 日高点/跌破前 60 日低点
    """
    rows = [r for r in kline_rows if isinstance(r.get('close'), (int, float))
            and isinstance(r.get('vol'), (int, float)) and isinstance(r.get('high'), (int, float))
            and isinstance(r.get('low'), (int, float))]
    if len(rows) < 90:
        return {'phase': 'insufficient', 'note': f'中线 K 线不足（{len(rows)}<90 根）'}
    last60 = rows[-60:]
    prev60 = rows[-120:-60] if len(rows) >= 120 else rows[:-60]
    hh60 = max(r['high'] for r in last60)
    hhPrev = max(r['high'] for r in prev60) if prev60 else hh60
    ll60 = min(r['low'] for r in last60)
    llPrev = min(r['low'] for r in prev60) if prev60 else ll60
    v60 = _avg([r['vol'] for r in last60])
    vPrev = _avg([r['vol'] for r in prev60]) if prev60 else v60
    last5 = rows[-5:]
    breakoutUp = any(r['close'] > hhPrev for r in last5)
    breakDown = any(r['close'] < llPrev for r in last5)
    higherHigh = hh60 > hhPrev
    higherLow = ll60 > llPrev
    lowerHigh = hh60 < hhPrev
    lowerLow = ll60 < llPrev
    volRise = v60 > vPrev * 1.1
    volFall = v60 < vPrev * 0.9
    lastClose = rows[-1]['close']
    ma20 = sum(r['close'] for r in last60[-20:]) / 20
    rangePos = round((lastClose - ll60) / (hh60 - ll60) * 100, 1) if hh60 > ll60 else 50.0
    note_bits = []
    if higherHigh and higherLow:
        base = '上涨'; note_bits.append('60 日区间高低点同时抬高')
    elif lowerHigh and lowerLow:
        base = '下跌'; note_bits.append('60 日区间高低点同时下移')
    elif higherLow and not higherHigh:
        base = '吸筹'; note_bits.append('低点抬高但高点未抬，疑似吸筹/再积累')
    elif lowerHigh and not lowerLow:
        base = '派发'; note_bits.append('高点下移但低点未破，疑似派发/再派发')
    else:
        base = '震荡'; note_bits.append('区间高低点交错，方向不明')
    if breakoutUp:
        base = '上涨/再上涨' if base.startswith('上涨') else '上涨'
        note_bits.append('近 5 日突破前 60 日高点')
    if breakDown:
        base = '下跌/再下跌' if base.startswith('下跌') else '下跌'
        note_bits.append('近 5 日跌破前 60 日低点')
    sub = []
    if volRise and base.startswith('上涨'):
        sub.append('量价配合：上涨有量')
    elif volFall and base.startswith('上涨'):
        sub.append('上涨无量，跟进力不足')
    elif volFall and base.startswith('吸筹'):
        sub.append('吸筹无量，需放量确认')
    elif volRise and base.startswith('派发'):
        sub.append('派发有量，供给充沛')
    elif volFall and base.startswith('派发'):
        sub.append('派发缩量，可能接近尾声')
    return {
        'phase': base, 'rangeHigh': round(hh60, 3), 'rangeLow': round(ll60, 3),
        'rangePos': rangePos, 'last': round(lastClose, 3), 'ma20': round(ma20, 3),
        'volume': {'cur60': int(v60), 'prev60': int(vPrev),
                   'note': '近 60 日均量 vs 前 60 日均量；>1.1 量增，<0.9 量缩'},
        'sub': sub, 'note': '；'.join(note_bits + sub),
    }


# ============ 形态扫描（mid 档辅助） ============

def _mid_patterns(kline_rows):
    """经典形态：双底/双顶、头肩顶/底、上升/下降三角形、突破/跌破。"""
    rows = [r for r in kline_rows if isinstance(r.get('close'), (int, float))
            and isinstance(r.get('high'), (int, float)) and isinstance(r.get('low'), (int, float))]
    if len(rows) < 60:
        return {'available': False, 'note': '数据不足'}
    closes = [r['close'] for r in rows]
    highs = [r['high'] for r in rows]
    lows = [r['low'] for r in rows]
    n = len(closes)
    win = 8
    last = closes[-1]
    lows2 = _swing_lows(closes, win)
    highs2 = _swing_highs(closes, win)
    out = []
    if len(lows2) >= 2:
        a = lows2[-2]
        b = lows2[-1]
        if b[1] >= a[1] * 0.99 and b[1] <= a[1] * 1.03 and abs(b[0] - a[0]) >= 10:
            neck = max(closes[a[0]:b[0] + 1])
            out.append({'pattern': '双底', 'leftLow': round(a[1], 3), 'rightLow': round(b[1], 3),
                        'neckline': round(neck, 3), 'breakout': last > neck})
    if len(highs2) >= 2:
        a, b = highs2[-2], highs2[-1]
        if abs(b[1] - a[1]) / a[1] < 0.03 and abs(b[0] - a[0]) >= 10:
            neck = min(closes[a[0]:b[0] + 1])
            out.append({'pattern': '双顶', 'leftHigh': round(a[1], 3), 'rightHigh': round(b[1], 3),
                        'neckline': round(neck, 3), 'breakdown': last < neck})
    if len(lows2) >= 2 and len(highs2) >= 2:
        l1, l2 = lows2[-2], lows2[-1]
        h1, h2 = highs2[-2], highs2[-1]
        if l2[0] > l1[0] and l2[1] > l1[1] and h2[0] > h1[0] and h2[1] < h1[1]:
            out.append({'pattern': '收敛三角形', 'note': '高点下移、低点上移'})
    if len(lows2) >= 2 and len(highs2) >= 2:
        l1, l2 = lows2[-2], lows2[-1]
        h1, h2 = highs2[-2], highs2[-1]
        if l2[0] > l1[0] and l2[1] < l1[1] and h2[0] > h1[0] and h2[1] < h1[1]:
            out.append({'pattern': '下降三角形', 'note': '高点下移、低点下移但斜率不同'})
    return {'available': True, 'patterns': out, 'note': '形态是状态描述，非买卖指令'}


# ============ 周 K 合成（mid 档：5 个交易日 ≈ 1 周） ============

def _weekly_bars(kline_rows):
    """把日 K 合并成周 K（按 5 个交易日一组，最后一段不足 5 日单独成周）。
    返回 [{open, high, low, close, vol, weekEnd}] 列表。"""
    rows = [r for r in kline_rows if isinstance(r.get('close'), (int, float))
            and isinstance(r.get('open'), (int, float)) and isinstance(r.get('vol'), (int, float))]
    bars = []
    for i in range(0, len(rows), 5):
        seg = rows[i:i + 5]
        if not seg:
            continue
        bars.append({
            'open': seg[0]['open'], 'high': max(r['high'] if isinstance(r.get('high'), (int, float)) else r['close'] for r in seg),
            'low': min(r['low'] if isinstance(r.get('low'), (int, float)) else r['close'] for r in seg),
            'close': seg[-1]['close'], 'vol': sum(r['vol'] for r in seg),
            'weekEnd': seg[-1].get('date', ''),
        })
    return bars


def _weekly_indicators(weekly):
    """周 K 趋势 + MACD + 量能。"""
    if len(weekly) < 12:
        return {'available': False, 'note': f'周 K 不足（{len(weekly)}<12 根）'}
    closes = [b['close'] for b in weekly]
    vols = [b['vol'] for b in weekly]
    n = len(closes)
    ma5 = sum(closes[-5:]) / 5
    ma10 = sum(closes[-10:]) / 10
    last = closes[-1]
    if last > ma5 > ma10:
        trend = 'up'; txt = '周线上升（现价>MA5>MA10）'
    elif last < ma5 < ma10:
        trend = 'down'; txt = '周线下降（现价<MA5<MA10）'
    else:
        trend = 'flat'; txt = '周线均线纠缠'
    ema12, ema26 = _ema(closes, 12), _ema(closes, 26)
    dif = [a - b for a, b in zip(ema12, ema26)]
    dea = _ema(dif, 9)
    hist = [2 * (a - b) for a, b in zip(dif, dea)]
    macd_state = 'reversal' if (hist[-1] > 0 and dif[-1] > dif[-2] and dif[-2] <= dif[-3]) else \
        'forming' if (dif[-1] > dif[-2] and dif[-1] < 0) else 'none'
    shorten = 0
    i = n - 1
    while i > 0 and hist[i] < 0 and hist[i] > hist[i - 1]:
        shorten += 1
        i -= 1
    return {
        'available': True, 'trend': trend, 'trendText': txt,
        'ma5': round(ma5, 3), 'ma10': round(ma10, 3), 'last': round(last, 3),
        'macd': {'state': macd_state, 'dif': round(dif[-1], 4), 'dea': round(dea[-1], 4),
                 'hist': round(hist[-1], 4), 'shortenWeeks': shorten,
                 'note': '12/26/9 周 K MACD；绿柱连缩/底背离/DIF 上拐视为反转信号'},
    }


# ============ 长线：月 K 合成 + 估值 + 长期均线 + 长期威克夫 ============

def _monthly_bars(kline_rows):
    """日 K → 月 K（22 个交易日 ≈ 1 月）。"""
    rows = [r for r in kline_rows if isinstance(r.get('close'), (int, float))
            and isinstance(r.get('open'), (int, float)) and isinstance(r.get('vol'), (int, float))]
    bars = []
    for i in range(0, len(rows), 22):
        seg = rows[i:i + 22]
        if not seg:
            continue
        bars.append({
            'open': seg[0]['open'],
            'high': max(r['high'] if isinstance(r.get('high'), (int, float)) else r['close'] for r in seg),
            'low': min(r['low'] if isinstance(r.get('low'), (int, float)) else r['close'] for r in seg),
            'close': seg[-1]['close'], 'vol': sum(r['vol'] for r in seg),
            'monthEnd': seg[-1].get('date', ''),
        })
    return bars


def _long_term_trend(kline_rows):
    """长均线 + 长期趋势（年线口径统一为 MA240，约一年交易日）。"""
    rows = [r for r in kline_rows if isinstance(r.get('close'), (int, float))]
    if len(rows) < 240:
        return {'available': False, 'note': f'日 K 不足 240 根（{len(rows)}）'}
    closes = [r['close'] for r in rows]
    last = closes[-1]
    ma60 = sum(closes[-60:]) / 60
    ma120 = sum(closes[-120:]) / 120
    ma240 = sum(closes[-240:]) / 240
    if last > ma60 > ma120 > ma240:
        trend = 'strong-up'; txt = '长期多头（MA60>MA120>MA240 现价站上）'
    elif last < ma60 < ma120 < ma240:
        trend = 'strong-down'; txt = '长期空头（MA60<MA120<MA240 现价跌破）'
    elif last > ma240 and last < ma60:
        trend = 'recovery'; txt = '中长期均线下方、年线之上，修复中'
    elif last < ma240 and last > ma60:
        trend = 'distribution'; txt = '中长期均线之上、年线下方，派发区'
    else:
        trend = 'mixed'; txt = '均线不规则缠绕'
    return {
        'available': True, 'trend': trend, 'trendText': txt,
        'ma60': round(ma60, 3), 'ma120': round(ma120, 3), 'ma240': round(ma240, 3),
        'last': round(last, 3),
        'vsMa240Pct': round((last / ma240 - 1) * 100, 2),
        'note': '年线=MA240（约一年交易日）；现价相对年线位置定长期牛熊',
    }


def _wyckoff_phase_long(kline_rows):
    """长期威克夫阶段：基于 120~250 日窗口，简化判定。"""
    rows = [r for r in kline_rows if isinstance(r.get('close'), (int, float))
            and isinstance(r.get('vol'), (int, float)) and isinstance(r.get('high'), (int, float))
            and isinstance(r.get('low'), (int, float))]
    if len(rows) < 250:
        return {'phase': 'insufficient', 'note': f'日 K 不足 250 根（{len(rows)}）'}
    last120 = rows[-120:]
    prev120 = rows[-240:-120]
    hhCur = max(r['high'] for r in last120)
    hhPrev = max(r['high'] for r in prev120)
    llCur = min(r['low'] for r in last120)
    llPrev = min(r['low'] for r in prev120)
    higherHigh = hhCur > hhPrev
    higherLow = llCur > llPrev
    lowerHigh = hhCur < hhPrev
    lowerLow = llCur < llPrev
    vCur = _avg([r['vol'] for r in last120])
    vPrev = _avg([r['vol'] for r in prev120])
    last = rows[-1]['close']
    if higherHigh and higherLow and vCur < vPrev * 0.9:
        phase = '再积累'; note = '长期区间抬高 + 缩量，疑似再积累'
    elif higherHigh and higherLow:
        phase = '长期上涨'; note = '长期区间持续抬高'
    elif lowerHigh and lowerLow and vCur < vPrev * 0.9:
        phase = '再派发'; note = '长期区间下移 + 缩量，疑似再派发'
    elif lowerHigh and lowerLow:
        phase = '长期下跌'; note = '长期区间持续下移'
    elif higherLow and not higherHigh:
        phase = '长期吸筹'; note = '长期低点抬高但高点未抬'
    elif lowerHigh and not lowerLow:
        phase = '长期派发'; note = '长期高点下移但低点未破'
    else:
        phase = '长期震荡'; note = '长期区间不规则'
    return {'phase': phase, 'note': note, 'rangeHighCur': round(hhCur, 3),
            'rangeLowCur': round(llCur, 3), 'rangeHighPrev': round(hhPrev, 3),
            'rangeLowPrev': round(llPrev, 3), 'volCur120': int(vCur), 'volPrev120': int(vPrev),
            'last': round(last, 3)}


def _valuation_block(valuation):
    """从 quote.py 的 valuation 块里抽离长线需要的指标。"""
    if not isinstance(valuation, dict) or valuation.get('error'):
        return {'available': False, 'note': '估值渠道失败'}
    return {
        'available': True,
        'peTtm': valuation.get('peTtm'),
        'peDynamic': valuation.get('peDynamic'),
        'peTtmPercentile5y': valuation.get('peTtmPercentile5y'),
        'pb': valuation.get('pb'),
        'pbPercentile10y': valuation.get('pbPercentile10y'),
        'totalMarketCapYuan': valuation.get('totalMarketCapYuan'),
        'note': 'PE_TTM/PB 5年/10年分位为东财官方历史分位，越大越接近历史高位',
    }


# ============ 三档 verdict 合成 ============

def _daily_structure_weak(daily):
    """日线均线/MACD 结构走弱：MA20 低于 MA30（短均线下穿中均线），或 DIF 在零轴下方。"""
    if not daily.get('available'):
        return False
    dif = (daily.get('macd') or {}).get('dif')
    return bool(daily.get('ma20BelowMa30')) or (dif is not None and dif < 0)


def _short_base_verdict(intraday, daily, wyckoff, price, vwap, volume_ratio):
    """短线基础判定：分时威克夫 + 日线量能/MACD。沿用旧版口径。"""
    vs = daily.get('volShrink') or {}
    mc = daily.get('macd') or {}
    if daily.get('qualified'):
        return '日线极致缩量 + MACD 反转 · 低吸区间成立', 'good'
    if daily.get('available') and daily.get('trend') == 'down' \
            and vs.get('state') in ('extreme', 'decaying') and mc.get('state') != 'none':
        return '日线缩量衰减 + MACD 转折酝酿 · 低吸观察区', 'good'
    if daily.get('available') and daily.get('trend') == 'down' and vs.get('state') == 'extreme':
        return '日线极致缩量 · 待 MACD 确认低吸区', 'watch'
    if wyckoff.get('phase') == 'spring':
        # 分时弹簧不豁免日线结构：MA20 已下穿 MA30 或 MACD 在零轴下时，收回只算观察，不给偏多
        if _daily_structure_weak(daily):
            return wyckoff['text'] + ' · 但日线均线/MACD走弱（MA20<MA30 或 DIF 零轴下），弹簧降为观察', 'watch'
        return wyckoff['text'], 'good'
    if wyckoff.get('phase') == 'upthrust':
        return wyckoff['text'], 'warn'
    if wyckoff.get('phase') == 'st-pass':
        if _daily_structure_weak(daily):
            return wyckoff['text'] + ' · 但日线均线/MACD走弱，ST 通过只算观察', 'watch'
        return wyckoff['text'], 'good'
    if wyckoff.get('phase') == 'no-supply':
        return wyckoff['text'], 'watch'
    if vwap is not None and price < vwap and volume_ratio is not None and volume_ratio >= 2:
        return '放量下探 · 关注低吸信号', 'watch'
    if vwap is not None and price < vwap and volume_ratio is not None and volume_ratio < 0.5:
        return '缩量回踩 · 符合低吸观察', 'good'
    if vwap is not None and (price / vwap - 1) * 100 > 1.0:
        return '高于分时均价 · 追高警戒', 'warn'
    return '量能平稳 · 按档位预案执行', 'neutral'


def _short_verdict(intraday, daily, wyckoff, price, vwap, volume_ratio, ma_sys=None):
    """短线终判 = 基础判定 + 多周期均线体系门槛（正式判据，非补充说明）。
    down-deep（现价<MA20<MA30 且现价已跌破 MA60）→ 一律判偏弱；
    down（现价<MA20<MA30）→ 偏多信号降为观察。"""
    text, tone = _short_base_verdict(intraday, daily, wyckoff, price, vwap, volume_ratio)
    st = ((ma_sys or {}).get('states') or {}).get('short')
    if st == 'down-deep':
        if tone != 'warn':
            text += ' · 均线体系深度偏空（现价<MA20<MA30，且已跌破 MA60）'
            tone = 'warn'
    elif st == 'down' and tone == 'good':
        text += ' · MA20 已下穿 MA30 且现价在两线下方，偏多信号降为观察'
        tone = 'watch'
    ms = (daily or {}).get('maStructure') or {}
    e30 = ms.get('estDaysToCross2030')
    if ms.get('cross2030') == 'golden' and e30 and e30 <= 8:
        text += f' · MA20 上穿 MA30 在即（差值收敛中，约 {e30} 个交易日金叉，转好前兆）'
    return text, tone


def _mid_verdict(weekly_ind, wyckoff, patterns, market_ctx, last, ma_sys=None):
    """中线：周线趋势 + 威克夫阶段 + 形态 + 大盘相对强度 + 多周期均线体系。"""
    score = 0
    mid_st = ((ma_sys or {}).get('states') or {}).get('mid')
    if mid_st == 'up':
        score += 2
    elif mid_st == 'down':
        score -= 2
    if weekly_ind.get('trend') == 'up':
        score += 2
    elif weekly_ind.get('trend') == 'down':
        score -= 2
    if weekly_ind.get('macd', {}).get('state') == 'reversal':
        score += 1
    phase = wyckoff.get('phase', '')
    if phase in ('上涨', '上涨/再上涨'):
        score += 2
    elif phase in ('吸筹', '再积累'):
        score += 1
    elif phase in ('下跌', '下跌/再下跌'):
        score -= 2
    elif phase in ('派发', '再派发'):
        score -= 1
    if any(p.get('pattern') == '双底' and p.get('breakout') for p in patterns.get('patterns', [])):
        score += 1
    if any(p.get('pattern') == '双顶' and p.get('breakdown') for p in patterns.get('patterns', [])):
        score -= 1
    rs60 = (market_ctx.get('relativeStrength') or {}).get('r60VsIdx')
    if rs60 is not None:
        if rs60 > 5:
            score += 2
        elif rs60 > 0:
            score += 1
        elif rs60 < -5:
            score -= 2
        else:
            score -= 1
    ma_txt = _ma_state_text(ma_sys)
    ma_seg = f' · 均线体系：{ma_txt}' if ma_txt else ''
    if score >= 4:
        return '中线强势 · 多周期共振偏多' + ma_seg, 'good'
    if score >= 1:
        return '中线偏强 · 信号尚未完全共振' + ma_seg, 'good'
    if score == 0:
        return '中线中性 · 多空力量均衡' + ma_seg, 'neutral'
    if score >= -2:
        return '中线偏弱 · 谨慎' + ma_seg, 'watch'
    return '中线弱势 · 风险信号累积' + ma_seg, 'warn'


def _long_verdict(long_trend, monthly_ind, wyckoff_long, valuation_block, market_ctx):
    """长线：长期均线 + 估值分位 + 长期威克夫。"""
    score = 0
    trend = long_trend.get('trend')
    if trend == 'strong-up':
        score += 3
    elif trend == 'recovery':
        score += 1
    elif trend == 'distribution':
        score -= 1
    elif trend == 'strong-down':
        score -= 3
    phase = wyckoff_long.get('phase', '')
    if phase in ('长期上涨', '再积累'):
        score += 1
    elif phase in ('长期下跌', '再派发'):
        score -= 1
    pe5 = valuation_block.get('peTtmPercentile5y') if valuation_block.get('available') else None
    pb10 = valuation_block.get('pbPercentile10y') if valuation_block.get('available') else None
    val_note = []
    if pe5 is not None:
        if pe5 < 20:
            score += 1; val_note.append('PE_5年分位偏低（<20%）')
        elif pe5 > 80:
            score -= 1; val_note.append('PE_5年分位偏高（>80%）')
    if pb10 is not None:
        if pb10 < 20:
            score += 1; val_note.append('PB_10年分位偏低（<20%）')
        elif pb10 > 80:
            score -= 1; val_note.append('PB_10年分位偏高（>80%）')
    rs120 = (market_ctx.get('relativeStrength') or {}).get('r120VsIdx')
    if rs120 is not None:
        if rs120 > 5:
            score += 1
        elif rs120 < -5:
            score -= 1
    trend_txt = {'strong-up': '长期多头排列', 'strong-down': '长期空头排列',
                 'recovery': '长期趋势修复中', 'distribution': '长期均线派发区',
                 'mixed': '长期均线缠绕'}.get(trend, '长期趋势缺数据')
    if pe5 is not None and pb10 is not None:
        if pe5 < 20 and pb10 < 20:
            val_txt = '估值分位双低'
        elif pe5 > 80 and pb10 > 80:
            val_txt = '估值分位双高'
        else:
            val_txt = '估值分位分化'
    elif pe5 is not None or pb10 is not None:
        val_txt = '估值分位部分可用'
    else:
        val_txt = '估值缺数据'
    if score >= 4:
        head = '长线强势'
    elif score >= 2:
        head = '长线偏强'
    elif score == 1:
        head = '长线中性偏多'
    elif score == 0:
        head = '长线中性'
    elif score >= -2:
        head = '长线偏弱'
    else:
        head = '长线弱势'
    verdict = f'{head} · {trend_txt}，{val_txt}'
    return verdict, ('good' if score >= 2 else 'watch' if score >= 0 else 'warn'), val_note


# ============ 主入口 ============

def _short_horizon(q, kline_rows, rows):
    rt = q.get('realtime') or {}
    price = rt.get('price')
    times = [row.get('t') for row in rows]
    prices = [row.get('price') for row in rows]
    vols = [_minute_volume_shares(rows[i], rows[i - 1]) for i in range(1, len(rows))]
    vols.insert(0, 0)
    avg_min = _avg(vols)
    cur3 = _avg(vols[-3:])
    volume_ratio = round(cur3 / avg_min, 2) if avg_min > 0 else None
    session_low = min(p for p in prices if p is not None)
    session_low_t = times[prices.index(session_low)]
    last = rows[-1]
    cum_shares = last.get('cumVolumeShares')
    if cum_shares is None:
        cum_shares = last.get('cumVol', 0) * 100
    cum_amt = last.get('cumAmt', 0)
    vwap = round(cum_amt / cum_shares, 4) if cum_shares else None
    pct_vs_vwap = round((price - vwap) / vwap * 100, 2) if vwap else None
    lift_from_low = round((price - session_low) / session_low * 100, 2) if session_low else None
    daily = _daily_analysis(kline_rows)
    swing_lows = _swing_lows(prices)
    spring = _detect_spring(times, prices, vols, avg_min)
    upthrust = _detect_upthrust(times, prices, vols, avg_min, vwap)
    no_supply = _detect_no_supply(times, prices, vols, avg_min)
    st_pass = _detect_st_pass(prices, vols, avg_min, session_low, swing_lows)
    wyckoff = {'phase': 'neutral', 'text': '无典型盘口信号', 'detail': []}
    if spring:
        wyckoff = {'phase': 'spring', 'text': '弹簧假破位收回 · 洗盘特征，低吸质量高',
                   'detail': [f"{spring['time']} 放量跌破 {spring['level']:.2f}（{spring['breakVolRatio']}× 均量），{spring['recoverTime']} 收回前低"]}
    elif upthrust:
        wyckoff = {'phase': 'upthrust', 'text': '缩量上冲回落 · 冲高出货警戒',
                   'detail': [f"{upthrust['time']} 缩量冲至 {upthrust['top']:.2f}，{upthrust['backTime']} 跌回分时均价下方"]}
    elif st_pass:
        wyckoff = {'phase': 'st-pass', 'text': '二次测试缩量不破 · 低吸观察区',
                   'detail': [f"回踩贴近日内低点 {session_low:.2f} 未破，回踩段量能 {st_pass['pullVolRatio']}× 均量（萎缩）"]}
    elif no_supply:
        wyckoff = {'phase': 'no-supply', 'text': '下跌缩量 · 供给枯竭中，等企稳',
                   'detail': [f"近 20 分钟下行均量 {no_supply['curDownAvg']}，仅此前一段的 {no_supply['ratio']}×"]}
    ma_sys = _ma_system(kline_rows)
    verdict_text, tone = _short_verdict(
        {'price': price, 'vwap': vwap, 'volume_ratio': volume_ratio},
        daily, wyckoff, price, vwap, volume_ratio, ma_sys)
    in_zone = bool(vwap and session_low <= price <= vwap)
    zone = {'low': session_low, 'high': vwap, 'inside': in_zone,
            'note': '分时低吸带 = 日内低点 ~ 分时均价；带内 + 缩量企稳再观察，非买卖指令'}
    if daily.get('available'):
        lr = daily['lowRef']
        zone['dailyLow20'] = lr['low20']
        zone['dailyBandLow'] = lr['low20']
        zone['dailyBandHigh'] = lr['bandHigh']
        if daily.get('qualified'):
            zone['dailyZoneEstimate'] = True
            zone['note'] = '日线条件成立：低吸参考区 = 20日低点附近（×1.05 上沿）；分时缩量企稳时点更优'
    return {
        'ok': True,
        'symbol': q.get('code') or '',
        'name': rt.get('name', ''),
        'horizon': 'short',
        'fetchedAt': q.get('fetchedAt'),
        'realtime': {'price': price, 'pct': rt.get('pct'), 'high': rt.get('high'), 'low': rt.get('low')},
        'intraday': {
            'vwap': vwap, 'sessionLow': {'price': session_low, 'time': session_low_t},
            'elapsedMinutes': len(rows) - 1,
            'priceVsVwapPct': pct_vs_vwap, 'liftFromLowPct': lift_from_low,
        },
        'volume': {
            'currentMinuteShares': int(vols[-1]),
            'avgMinuteShares': int(avg_min),
            'volumeRatio': volume_ratio,
            'note': '量比 = 最近 3 分钟均量 / 全天分钟均量（剔除零成交分钟，3 分钟平滑降噪）',
        },
        'daily': daily,
        'maSystem': ma_sys,
        'wyckoff': wyckoff,
        'zone': zone,
        'verdict': {'text': verdict_text, 'tone': tone,
                    'note': '状态描述非买卖指令；日线看量能衰减与 MACD，分时看威氏盘口，'
                            '多周期均线体系（MA20/30/60/120/240）作正式门槛，跌破止损位即失效'},
    }


def _mid_horizon(q, kline_rows, market_ctx):
    rt = q.get('realtime') or {}
    price = rt.get('price') or (kline_rows[-1]['close'] if kline_rows else None)
    weekly = _weekly_bars(kline_rows[-250:])
    weekly_ind = _weekly_indicators(weekly)
    wyckoff_mid = _wyckoff_phase_mid(kline_rows)
    patterns = _mid_patterns(kline_rows)
    ma_sys = _ma_system(kline_rows)
    verdict_text, tone = _mid_verdict(weekly_ind, wyckoff_mid, patterns, market_ctx, price, ma_sys)
    return {
        'ok': True,
        'horizon': 'mid',
        'fetchedAt': q.get('fetchedAt'),
        'realtime': {'price': price, 'pct': rt.get('pct')},
        'weekly': weekly_ind,
        'maSystem': ma_sys,
        'wyckoff': wyckoff_mid,
        'patterns': patterns,
        'market': market_ctx,
        'verdict': {'text': verdict_text, 'tone': tone,
                    'note': '中线状态非买卖指令；周线趋势 + 威氏阶段 + 形态 + 大盘相对强度 + 多周期均线体系综合'},
    }


def _long_horizon(q, kline_rows, market_ctx, valuation):
    rt = q.get('realtime') or {}
    price = rt.get('price') or (kline_rows[-1]['close'] if kline_rows else None)
    monthly = _monthly_bars(kline_rows)
    monthly_ind = _weekly_indicators(monthly) if len(monthly) >= 12 else {'available': False, 'note': f'月 K 不足（{len(monthly)}）'}
    long_trend = _long_term_trend(kline_rows)
    wyckoff_long = _wyckoff_phase_long(kline_rows)
    val_block = _valuation_block(valuation)
    ma_sys = _ma_system(kline_rows)
    verdict_text, tone, val_note = _long_verdict(long_trend, monthly_ind, wyckoff_long, val_block, market_ctx)
    if ma_sys.get('available'):
        verdict_text += f" · 均线体系：{_ma_state_text(ma_sys)}"
    return {
        'ok': True,
        'horizon': 'long',
        'fetchedAt': q.get('fetchedAt'),
        'realtime': {'price': price, 'pct': rt.get('pct')},
        'monthly': monthly_ind,
        'longTerm': long_trend,
        'maSystem': ma_sys,
        'wyckoff': wyckoff_long,
        'valuation': val_block,
        'market': market_ctx,
        'verdict': {'text': verdict_text, 'tone': tone, 'valNote': val_note,
                    'note': '长线状态非买卖指令；年线 MA240 长均线体系 + 估值历史分位 + 长期威氏阶段综合'},
    }


# 兼容旧版入口（默认 short）
def _daily_analysis(kline_rows):
    return _daily_trend(kline_rows)


def analyze(symbol, horizon='short'):
    """horizon ∈ {short, mid, long}。"""
    low = symbol.lower()
    if low[:2] in ('sh', 'sz', 'bj'):
        mkt, code = low[:2], low[2:]
        sym = low
    else:
        from quote import norm  # type: ignore
        mkt, code = norm(symbol)
        sym = mkt + code
    secid = ('1.' if mkt == 'sh' else '0.') + code
    if horizon == 'short':
        # 260 根日 K：保证短线也能算全 MA20/30/60/120/240 均线体系
        r = subprocess.run(
            [sys.executable, str(SCRIPT_DIR / 'quote.py'), sym, '--intraday', '--kline', '260', '--no-cache'],
            capture_output=True, text=True, timeout=90)
        if r.returncode != 0:
            return {'ok': False, 'error': 'QUOTE_FAILED', 'message': (r.stderr or '').strip()[-400:]}
        q = json.loads(r.stdout)
        rows = (q.get('intraday') or {}).get('rows') or []
        price = (q.get('realtime') or {}).get('price')
        if price is None or len(rows) < 5:
            return {'ok': False, 'error': 'INCOMPLETE_DATA', 'message': '实时价或分时行不足'}
        return _short_horizon(q, q.get('kline') or [], rows)
    # mid / long：拉 500 根日 K + 上证指数
    r = subprocess.run(
        [sys.executable, str(SCRIPT_DIR / 'quote.py'), sym, '--kline', '500', '--no-cache'],
        capture_output=True, text=True, timeout=90)
    if r.returncode != 0:
        return {'ok': False, 'error': 'QUOTE_FAILED', 'message': (r.stderr or '').strip()[-400:]}
    q = json.loads(r.stdout)
    kline_rows = q.get('kline') or []
    if len(kline_rows) < 60:
        return {'ok': False, 'error': 'INCOMPLETE_DATA', 'message': f'日 K 不足 60 根（{len(kline_rows)}）'}
    market_ctx = _market_context(sym[2:], sym[:2], stock_rows=kline_rows)
    if horizon == 'mid':
        return _mid_horizon(q, kline_rows, market_ctx)
    if horizon == 'long':
        return _long_horizon(q, kline_rows, market_ctx, q.get('valuation'))
    return {'ok': False, 'error': 'INVALID_HORIZON', 'message': f'未知 horizon: {horizon}'}


if __name__ == '__main__':
    if len(sys.argv) < 2:
        print(json.dumps({'ok': False, 'error': 'USAGE',
                          'message': '用法: lowxi_analysis.py <6位代码> [short|mid|long]'}, ensure_ascii=False))
        sys.exit(2)
    h = sys.argv[2] if len(sys.argv) >= 3 else 'short'
    print(json.dumps(analyze(sys.argv[1], h), ensure_ascii=False, indent=1))
