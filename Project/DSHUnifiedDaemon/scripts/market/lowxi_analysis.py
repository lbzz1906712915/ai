"""低吸实时量能分析：日线级（趋势/量能衰减/MACD 反转）+ 分时级（威克夫判据）双层判定。

设计口径（守护 App「低吸」页「分析」按钮的数据源）：
- 判定是否符合低吸不只靠日内分时：先看日线——下跌趋势中量能是否衰减；
  量能极致缩量（5日均量/20日均量 ≤0.5）且 MACD 有反转趋势（绿柱连缩≥3日 / 底背离 / DIF 上拐），
  才可以估计低吸区间（20日低点附近为参考带）；
- 日线判据优先，分时威克夫判据做盘中时机确认，量比/均价规则兜底；
- 量比 = 最近 3 分钟均量 / 全天分钟均量（3 分钟平滑，剔除零成交分钟）；
- 分时威克夫四判据：spring 弹簧假破位收回（good）> upthrust 上冲回落（warn）>
  st-pass 二次测试缩量不破（good）> no-supply 供给枯竭（watch）；
- 低吸参考带 zone = 日内低点 ~ 分时均价（VWAP），带内且缩量企稳再观察。
输出为状态描述而非买卖指令；脚本不落库、只打印 JSON（守护 market_kind=lowxi-analysis 消费）。
"""
import json
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent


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


def _avg(vols):
    vols = [v for v in vols if v > 0]
    return (sum(vols) / len(vols)) if vols else 0.0


def _ema(seq, n):
    k = 2.0 / (n + 1)
    out = [seq[0]]
    for x in seq[1:]:
        out.append(out[-1] + k * (x - out[-1]))
    return out


def _swing_lows(prices, win=5):
    """局部低点：两侧 win 分钟内的最小值（峰谷判定，排除首尾窗口不足处）。"""
    n = len(prices)
    lows = []
    for i in range(win, n - win):
        if prices[i] <= min(prices[i - win:i]) and prices[i] < min(prices[i + 1:i + win + 1]):
            if not lows or prices[i] < lows[-1][1] - 1e-9 or i - lows[-1][0] >= win:
                lows.append((i, prices[i]))
    return lows


def _detect_spring(times, prices, vols, avg_min):
    """弹簧假破位：破成立≥15分钟的前低后 10 分钟内收回，破位段放量。返回最新一次。"""
    n = len(prices)
    found = None
    for i in range(15, n - 2):
        prev_min = min(prices[:i])
        if prices[i] >= prev_min:
            continue
        est = prices.index(prev_min)          # 该前低首次出现，衡量"平台"存续时长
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
    """上冲回落：缩量冲上分时均价 ≥0.5% 后又跌回均价下方，且当前价仍在均价下方（收复则信号过期）。"""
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
        if avg_min > 0 and seg_avg < avg_min:   # 缩量冲高 = 努力小价格假
            found = {'time': times[i], 'backTime': times[back], 'top': prices[i]}
    return found


def _down_leg_vols(prices, vols, a, b):
    """[a,b) 区间内价格下行分钟的量。"""
    return [vols[i] for i in range(a, b) if prices[i + 1] < prices[i]]


def _detect_no_supply(times, prices, vols, avg_min):
    """供给枯竭：最后一段下行均量 vs 之前一段下行均量。"""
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
    """二次测试：现价贴日内低点 ≤1.2% 不破，回踩段缩量。"""
    if not swing_lows:
        return None
    low_idx, low_px = swing_lows[-1]
    n = len(prices)
    if low_idx > n - 3:
        return None
    recent_hi = max(range(low_idx, n), key=lambda i: prices[i])
    pull = _down_leg_vols(prices, vols, recent_hi, n - 1)
    pull_avg = _avg(pull)
    near = prices[-1] <= session_low * 1.012 and prices[-1] >= session_low
    if near and avg_min > 0 and pull_avg < avg_min * 0.9 and len(pull) >= 3:
        return {'testLow': low_px, 'pullVolRatio': round(pull_avg / avg_min, 2)}
    return None


def _daily_analysis(kline_rows):
    """日线级：下跌趋势判定 + 量能衰减（5日/20日均量比）+ MACD 反转趋势。"""
    rows = [r for r in kline_rows if isinstance(r, dict)
            and isinstance(r.get('close'), (int, float)) and isinstance(r.get('vol'), (int, float))]
    if len(rows) < 60:
        return {'available': False, 'note': f'日线数据不足（{len(rows)}<60 根），仅用分时判据'}
    closes = [r['close'] for r in rows]
    vols = [r['vol'] for r in rows]
    lows = [r.get('low', r['close']) for r in rows]
    n = len(closes)
    ma20 = sum(closes[-20:]) / 20
    ma60 = sum(closes[-60:]) / 60
    last = closes[-1]
    if last < ma20 and ma20 < ma60:
        trend, trend_text = 'down', '下跌趋势（现价<MA20<MA60）'
    elif last > ma20 and ma20 > ma60:
        trend, trend_text = 'up', '上升趋势（现价>MA20>MA60）'
    else:
        trend, trend_text = 'flat', '震荡/均线纠缠'
    # 量能衰减：5日均量 / 20日均量
    vol5 = sum(vols[-5:]) / 5
    vol20 = sum(vols[-20:]) / 20
    shrink = round(vol5 / vol20, 2) if vol20 > 0 else None
    if shrink is None:
        vol_state = 'unknown'
    elif shrink <= 0.5:
        vol_state = 'extreme'       # 极致缩量
    elif shrink <= 0.75:
        vol_state = 'decaying'      # 缩量衰减中
    else:
        vol_state = 'normal'
    # MACD（12,26,9）：hist = 2*(DIF-DEA)，与 A 股软件口径一致
    ema12, ema26 = _ema(closes, 12), _ema(closes, 26)
    dif = [a - b for a, b in zip(ema12, ema26)]
    dea = _ema(dif, 9)
    hist = [2 * (a - b) for a, b in zip(dif, dea)]
    shorten_days = 0                # 绿柱连续缩短天数
    i = n - 1
    while i > 0 and hist[i] < 0 and hist[i] > hist[i - 1]:
        shorten_days += 1
        i -= 1
    # 底背离：近期新低但 DIF 不创新低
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
    macd_text = '无反转迹象'
    if divergence:
        macd_text = '底背离（新低而 DIF 不新低）'
    elif shorten_days >= 3:
        macd_text = f'绿柱连缩 {shorten_days} 日'
    elif shorten_days == 2:
        macd_text = '绿柱连缩 2 日'
    low20 = min(lows[-20:])
    out = {
        'available': True,
        'trend': trend, 'trendText': trend_text,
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


def analyze(symbol):
    r = subprocess.run(
        [sys.executable, str(SCRIPT_DIR / 'quote.py'), symbol, '--intraday', '--kline', '90'],
        capture_output=True, text=True, timeout=90)
    if r.returncode != 0:
        return {'ok': False, 'error': 'QUOTE_FAILED', 'message': (r.stderr or '').strip()[-400:]}
    q = json.loads(r.stdout)
    rt = q.get('realtime') or {}
    intra = q.get('intraday') or {}
    rows = intra.get('rows') or []
    price = rt.get('price')
    if price is None or len(rows) < 5:
        return {'ok': False, 'error': 'INCOMPLETE_DATA', 'message': '实时价或分时行不足，无法分析'}
    times = [row.get('t') for row in rows]
    prices = [row.get('price') for row in rows]
    vols = [_minute_volume_shares(rows[i], rows[i - 1]) for i in range(1, len(rows))]
    vols.insert(0, 0)   # 对齐 prices 下标：vols[i] = 第 i 分钟成交量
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
    elapsed_min = len(rows) - 1

    # ---- 日线级：趋势 / 量能衰减 / MACD 反转 ----
    daily = _daily_analysis(q.get('kline') or [])

    # ---- 分时威克夫判据 ----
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

    # ---- 结论：日线判据（用户方法论）优先，分时威氏次之，量比/均价兜底 ----
    vs = daily.get('volShrink') or {}
    mc = daily.get('macd') or {}
    if daily.get('qualified'):
        verdict, tone = '日线极致缩量 + MACD 反转 · 低吸区间成立', 'good'
    elif daily.get('available') and daily.get('trend') == 'down' \
            and vs.get('state') in ('extreme', 'decaying') and mc.get('state') != 'none':
        verdict, tone = '日线缩量衰减 + MACD 转折酝酿 · 低吸观察区', 'good'
    elif daily.get('available') and daily.get('trend') == 'down' and vs.get('state') == 'extreme':
        verdict, tone = '日线极致缩量 · 待 MACD 确认低吸区', 'watch'
    elif wyckoff['phase'] == 'spring':
        verdict, tone = wyckoff['text'], 'good'
    elif wyckoff['phase'] == 'upthrust':
        verdict, tone = wyckoff['text'], 'warn'
    elif wyckoff['phase'] == 'st-pass':
        verdict, tone = wyckoff['text'], 'good'
    elif wyckoff['phase'] == 'no-supply':
        verdict, tone = wyckoff['text'], 'watch'
    elif vwap is not None and price < vwap and volume_ratio is not None and volume_ratio >= 2:
        verdict, tone = '放量下探 · 关注低吸信号', 'watch'
    elif vwap is not None and price < vwap and volume_ratio is not None and volume_ratio < 0.5:
        verdict, tone = '缩量回踩 · 符合低吸观察', 'good'
    elif pct_vs_vwap is not None and pct_vs_vwap > 1.0:
        verdict, tone = '高于分时均价 · 追高警戒', 'warn'
    else:
        verdict, tone = '量能平稳 · 按档位预案执行', 'neutral'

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
        'symbol': q.get('code') or symbol,
        'name': rt.get('name', ''),
        'fetchedAt': q.get('fetchedAt'),
        'realtime': {'price': price, 'pct': rt.get('pct'), 'high': rt.get('high'), 'low': rt.get('low')},
        'intraday': {
            'vwap': vwap,
            'sessionLow': {'price': session_low, 'time': session_low_t},
            'elapsedMinutes': elapsed_min,
            'priceVsVwapPct': pct_vs_vwap,
            'liftFromLowPct': lift_from_low,
        },
        'volume': {
            'currentMinuteShares': int(vols[-1]),
            'avgMinuteShares': int(avg_min),
            'volumeRatio': volume_ratio,
            'note': '量比 = 最近 3 分钟均量 / 全天分钟均量（剔除零成交分钟，3 分钟平滑降噪）',
        },
        'daily': daily,
        'zone': zone,
        'wyckoff': wyckoff,
        'verdict': {'text': verdict, 'tone': tone,
                    'note': '状态描述非买卖指令；日线看量能衰减与 MACD，分时看威氏盘口，跌破止损位即失效'},
    }


if __name__ == '__main__':
    if len(sys.argv) < 2:
        print(json.dumps({'ok': False, 'error': 'USAGE', 'message': '用法: lowxi_analysis.py <6位代码>'}, ensure_ascii=False))
        sys.exit(2)
    print(json.dumps(analyze(sys.argv[1]), ensure_ascii=False, indent=1))
