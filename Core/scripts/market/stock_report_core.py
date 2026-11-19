"""个股综合分析报告通用核心：三档 verdict + 产业链价差 + 综合五档评级。

各股票脚本（hengli_report.py / muyuan_report.py）只提供配置，计算全在这里，
保证多只股票的口径、权重、评级分档与顶格确认规则完全一致。

配置 cfg 字段：
  symbol          股票代码（guard.services.lowxi.analyze 用）
  name            股票名
  chain           chain_spread.py 的 --chain 链别（polyester/pig）；与 external 二选一
  external        外部参照键列表（external_trend.py：nasdaq/hstech/sox/lithium/aluminum/coal），
                  ETF 等跟踪指数的品种用它替代产业链，schema 与链价差一致
  fundamental     True 时即使走 external 也接业绩腿（fundamental.py）——
                  产品是大宗商品但自身是上市公司的品种（如电投能源）链与业绩两腿并进
  chain_label     结论里产业链/外部参照段的称呼（如「链价差」「生猪链」「国际趋势」）
  chain_indices   [(key, label, plain_label)]，参与评分的指标；
                  口径统一为「分位越高越利好」（比值/价差/趋势类均按此方向构造）
  bottoming       可选 {'material_key','material_label'}：周期行业品种的抄底区间判定段
                  （材料分位/方向 × 年线与250日高折价 × 量能衰竭），不参与评分只进结论

口径：
- 三档 verdict 来自 guard.services.lowxi.analyze（short 含分时威克夫盘口判据）
- 多周期均线体系（MA20/30/60/120/240）为正式判据进入三档：
  短线深度偏空强制偏弱、中线偏多/偏空各计 ±2 分、长线以年线 MA240 定牛熊
- 产业链指标来自 chain_spread（主连收盘口径，分位/近20日方向）
- 综合结论 = 加权合成（短 0.15 / 中 0.25 / 长 0.25 / 链 0.15 / 业绩 0.20，对可用腿归一），
  按评分映射机构五档评级（买入 / 增持 / 持有 / 减持 / 卖出），评级仍是算法状态描述，不是买卖指令
"""
import json
import subprocess
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
GUARD_ROOT = SCRIPT_DIR.parents[1]
sys.path.insert(0, str(SCRIPT_DIR))
sys.path.insert(0, str(GUARD_ROOT))

from guard.services import lowxi as lowxi_analysis  # noqa: E402

_TONE_SCORE = {'good': 1.0, 'watch': 0.0, 'neutral': 0.0, 'warn': -1.0}
_WEIGHTS = {'short': 0.15, 'mid': 0.25, 'long': 0.25, 'chain': 0.15, 'fundamental': 0.20}


def now_iso():
    return datetime.now(timezone(timedelta(hours=8))).isoformat(timespec='seconds')


def _index_by_key(chain, key):
    for item in chain.get('indices') or []:
        if item.get('key') == key:
            return item
    return None


def _chain_score(chain, chain_indices, level_mode=False):
    """链指标状态 → 分数 + 专业描述 + 白话要点。分位越高越利好，越低越承压。
    level_mode=True 时指标是价格/点位本身（ETF 外部趋势），动量白话用"上涨/下跌"；
    否则是价差类（扩散/收敛），用"扩大/缩小"。"""
    if not chain or chain.get('ok') is False or not chain.get('indices'):
        return None, '数据不可用', []
    parts = []
    plain = []
    scores = []
    for key, label, plain_label in chain_indices:
        item = _index_by_key(chain, key)
        if not item:
            continue
        latest = item.get('latest') or {}
        pct = latest.get('percentile')
        chg20 = latest.get('chg20Pct')
        if pct is None:
            continue
        s = 1.0 if pct >= 70 else (-1.0 if pct <= 30 else 0.0)
        if chg20 is not None:
            s += 0.5 if chg20 > 0 else (-0.5 if chg20 < 0 else 0.0)
        scores.append(max(-1.5, min(1.5, s)))
        state = '分位偏高' if pct >= 70 else ('分位偏低' if pct <= 30 else '分位居中')
        mom = '近20日走强' if (chg20 or 0) > 0 else ('近20日走弱' if (chg20 or 0) < 0 else '近20日走平')
        parts.append(f'{label} {pct:.0f}% 分位 · {state} · {mom}')
        lvl = '高位' if pct >= 70 else ('低位' if pct <= 30 else '中等')
        if level_mode:
            mom_plain = '在上涨' if (chg20 or 0) > 0 else ('在下跌' if (chg20 or 0) < 0 else '基本走平')
        else:
            mom_plain = '在扩大' if (chg20 or 0) > 0 else ('在缩小' if (chg20 or 0) < 0 else '基本走平')
        plain.append(f'{plain_label}处于过去一年{lvl}，最近二十天{mom_plain}')
    if not scores:
        return None, '链价差指标不足', []
    return sum(scores) / len(scores), '；'.join(parts), plain


_MA_SEG = {'up': '偏多', 'down': '偏空', 'down-deep': '深度偏空', 'mixed': '缠绕'}


def _ma_point(horizons):
    """多周期均线体系白话：现价相对 MA20/30/60/120/240 各线位置 + 排列方向 + 交叉动态。
    体系状态已作为正式判据进入三档 verdict，这里只负责把事实讲清楚。"""
    short = horizons.get('short') or {}
    sysb = short.get('maSystem') or {}
    daily = short.get('daily') or {}
    if sysb.get('available') is not True:
        return None
    parts = []
    above = sysb.get('above') or []
    below = sysb.get('below') or []
    if above and below:
        parts.append('现价站上 ' + '/'.join(f'MA{w}' for w in above)
                     + '，跌破 ' + '/'.join(f'MA{w}' for w in below))
    elif below:
        parts.append('现价未站上任何均线（跌破 ' + '/'.join(f'MA{w}' for w in below) + '）')
    else:
        parts.append('现价站上全部均线')
    parts.append(sysb.get('alignmentText', '均线缠绕'))
    st = sysb.get('states') or {}
    parts.append('短/中/长均线状态：'
                 f'{_MA_SEG.get(st.get("short"), "缠绕")}/{_MA_SEG.get(st.get("mid"), "缠绕")}'
                 f'/{_MA_SEG.get(st.get("long"), "缠绕")}')
    ma240 = (sysb.get('ma') or {}).get('ma240')
    if ma240 is not None:
        parts.append(f'年线 MA240={ma240}')
    ms = daily.get('maStructure') or {}
    e30 = ms.get('estDaysToCross2030')
    d30 = ms.get('daysMa20BelowMa30') or 0
    if d30:
        seg = f'MA20 已下穿 MA30（第 {d30} 个交易日未收回）'
        if ms.get('cross2030') == 'golden' and e30:
            seg += (f'，但差值近10日从 {ms.get("gap2030_10dAgo")} 收敛到 {ms.get("gap2030")}，'
                    f'约 {e30} 个交易日金叉收回（转好信号）')
        parts.append(seg)
    elif ms.get('cross2030') == 'death' and e30:
        parts.append(f'MA20 与 MA30 差值近10日从 {ms.get("gap2030_10dAgo")} 收窄到 '
                     f'{ms.get("gap2030")}，约 {e30} 个交易日死叉')
    d60 = ms.get('daysMa20BelowMa60') or 0
    e60 = ms.get('estDaysToCross2060')
    if d60:
        seg = f'MA20 已下穿 MA60（第 {d60} 日）'
        if ms.get('cross2060') == 'golden' and e60:
            seg += (f'，但差值近10日从 {ms.get("gap2060_10dAgo")} 收敛到 {ms.get("gap2060")}，'
                    f'约 {e60} 个交易日金叉收回（转好信号）')
        parts.append(seg)
    elif ms.get('cross2060') == 'death' and e60:
        parts.append(f'MA20 与 MA60 差值近10日从 {ms.get("gap2060_10dAgo")} 收敛到 '
                     f'{ms.get("gap2060")}，按当前速度约 {e60} 个交易日死叉')
    return '；'.join(parts)


def _bottoming_point(horizons, chain, cfg):
    """周期行业品种的抄底区间判定（确定性规则，不参与评分、只作结论段）：
    材料腿=产业链材料价格分位与近20日方向（低位+止跌=筑底，仍在跌=别接飞刀）；
    折价腿=现价相对年线 MA240 与 250 日高点的折价；量能腿=5/20 日均量萎缩。"""
    b = cfg.get('bottoming')
    if not b:
        return None
    sysb = ((horizons.get('short') or {}).get('maSystem')) or {}
    if sysb.get('available') is not True:
        return None
    item = _index_by_key(chain or {}, b['material_key'])
    latest = (item or {}).get('latest') or {}
    pct, chg20 = latest.get('percentile'), latest.get('chg20Pct')
    if pct is None:
        return None
    ma240 = (sysb.get('ma') or {}).get('ma240')
    last = sysb.get('last')
    vs_ma240 = round((last / ma240 - 1) * 100, 2) if ma240 else None
    dd = sysb.get('drawdownFromHighPct')
    vol = ((horizons.get('short') or {}).get('daily') or {}).get('volShrink') or {}
    mat_low = pct <= 35
    mat_stable = chg20 is not None and chg20 >= -3
    mat_falling = chg20 is not None and chg20 < -8
    deep_disc = vs_ma240 is not None and vs_ma240 <= -15
    vol_dry = vol.get('state') in ('extreme', 'decaying')
    short_st = (sysb.get('states') or {}).get('short')
    if mat_falling and short_st in ('down', 'down-deep'):
        status = '别接飞刀'
    elif mat_low and mat_stable and deep_disc:
        status = '抄底区间·卖压衰竭' if vol_dry else '抄底区间·观察'
    elif mat_low and deep_disc:
        status = '接近抄底·等材料止跌'
    else:
        status = '未到抄底区间'
    seg = [f'{b["material_label"]}价格一年{pct:.0f}%分位'
           + ('（周期低位）' if mat_low else '')
           + (f'，近20日{chg20:+.1f}%' + ('已止跌' if mat_stable else ('仍在跌' if mat_falling else '走平')) if chg20 is not None else '')]
    if vs_ma240 is not None:
        seg.append(f'现价距年线{vs_ma240:+.1f}%、距250日高{dd:+.1f}%')
    if vol.get('ratio') is not None:
        seg.append(f'量能{vol["ratio"]}倍（{"卖压萎缩" if vol_dry else "未衰竭"}）')
    return {'status': status, 'text': '；'.join(seg)}


def _conclusion(horizons, chain_score, chain_note, chain_plain, chain_label, bottoming=None,
                pig_points=None, fundamental=None):
    tone_of = {}
    for h in ('short', 'mid', 'long'):
        v = (horizons.get(h) or {}).get('verdict') or {}
        tone_of[h] = v.get('tone')
    tone_score_of = {h: _TONE_SCORE.get(tone_of[h]) for h in ('short', 'mid', 'long')}
    chain_s = max(-1.0, min(1.0, chain_score)) if chain_score is not None else None
    fund_s = None
    if fundamental and fundamental.get('ok'):
        f = fundamental.get('score')
        if f is not None:
            fund_s = max(-1.0, min(1.0, f))
    cands = [
        ('short', tone_score_of.get('short'), _WEIGHTS['short']),
        ('mid', tone_score_of.get('mid'), _WEIGHTS['mid']),
        ('long', tone_score_of.get('long'), _WEIGHTS['long']),
        ('chain', chain_s, _WEIGHTS['chain']),
        ('fundamental', fund_s, _WEIGHTS['fundamental']),
    ]
    weighted = 0.0
    used = 0.0
    for _, s, w in cands:
        if s is not None:
            weighted += w * s
            used += w
    score = weighted / used if used > 0 else 0.0
    if score >= 0.6:
        tone, phrase = 'good', '综合偏强'
    elif score >= 0.15:
        tone, phrase = 'watch', '中性偏多'
    elif score > -0.15:
        tone, phrase = 'neutral', '综合观望'
    else:
        tone, phrase = 'warn', '综合偏弱'
    # 机构五档评级：按综合评分分档
    if score >= 0.6:
        rating = '买入'
    elif score >= 0.15:
        rating = '增持'
    elif score > -0.15:
        rating = '持有'
    elif score > -0.6:
        rating = '减持'
    else:
        rating = '卖出'
    pos = sum(1 for h in ('short', 'mid', 'long') if tone_of[h] == 'good')
    neg = sum(1 for h in ('short', 'mid', 'long') if tone_of[h] == 'warn')
    if chain_s is not None and chain_s > 0:
        pos += 1
    elif chain_s is not None and chain_s < 0:
        neg += 1
    if fund_s is not None and fund_s > 0:
        pos += 1
    elif fund_s is not None and fund_s < 0:
        neg += 1
    # 多腿确认只卡顶格档：买入需≥2条分量偏多、卖出需≥2条分量偏空，否则降一档；
    # 增持/减持按评分直接定档（评分本身就是加权结果，单腿重亏应如实反映）
    gate = ''
    if rating == '买入' and pos < 2:
        rating, gate = '增持', f'（仅 {pos} 条分量偏多，单腿不给买入顶格）'
    elif rating == '卖出' and neg < 2:
        rating, gate = '减持', f'（仅 {neg} 条分量偏空，单腿不给卖出顶格）'
    h_label = {'short': '短线', 'mid': '中线', 'long': '长线'}
    tone_text = {'good': '偏强', 'watch': '观察', 'neutral': '中性', 'warn': '偏弱'}
    seg = '、'.join(f'{h_label[h]}{tone_text.get(tone_of[h], "缺数据")}' for h in ('short', 'mid', 'long'))
    fund_txt = f'；业绩：{fundamental["plain"]}' if (fundamental and fundamental.get('ok')
                                                      and fundamental.get('plain')) else ''
    text = f'{seg}；{chain_label}：{chain_note}{fund_txt} → {rating}（评分 {score:+.2f}）{gate}'
    tone_plain = {'good': '偏强，走势向上', 'watch': '还行，但信号还没完全确认',
                  'neutral': '一般，没有明显方向', 'warn': '偏弱，走势向下'}
    points = [f'{h_label[h]}：{tone_plain.get(tone_of[h], "缺数据")}' for h in ('short', 'mid', 'long')]
    ma_pt = _ma_point(horizons)
    if ma_pt:
        points.append(f'多周期均线体系：{ma_pt}')
    points += chain_plain or []
    if fundamental and fundamental.get('ok') and fundamental.get('plain'):
        points.append(f'基本面业绩：{fundamental["plain"]}')
    if bottoming:
        points.append(f'抄底区间判定：{bottoming["status"]}——{bottoming["text"]}')
    points += pig_points or []
    if gate:
        points.append('单腿偏空/偏多不给顶格评级，降一档处理')
    comp = {'short': tone_of['short'], 'mid': tone_of['mid'],
            'long': tone_of['long'],
            'chainScore': round(chain_score, 3) if chain_score is not None else None,
            'fundamentalScore': round(fund_s, 3) if fund_s is not None else None,
            'positiveLegs': pos, 'negativeLegs': neg}
    if bottoming:
        comp['bottoming'] = bottoming['status']
    return {'text': text, 'tone': tone, 'score': round(score, 3), 'rating': rating,
            'points': points,
            'components': comp,
            'weights': _WEIGHTS,
            'note': '评级为算法状态描述非买卖指令；权重=短0.15/中0.25/长0.25/链0.15/业绩0.20，对可用腿归一；'
                    '业绩腿=最新财报净利方向定腿+营收同比辅助（个股适用，ETF无业绩不接）；'
                    '多周期均线体系（MA20/30/60/120/240）已作为正式判据进入三档 verdict；'
                    '分档：≥0.6买入 / ≥0.15增持 / >-0.15持有 / >-0.6减持 / 其余卖出；'
                    '顶格确认：买入需≥2条分量偏多、卖出需≥2条分量偏空，否则降一档；'
                    '增持/减持按评分直接定档'}


def run(cfg):
    argv = sys.argv[1:]
    window = 250
    for i, arg in enumerate(argv):
        if arg == '--window' and i + 1 < len(argv):
            window = max(60, min(750, int(argv[i + 1])))

    warnings = []
    horizons = {}
    for h in ('short', 'mid', 'long'):
        try:
            horizons[h] = lowxi_analysis.analyze(cfg['symbol'], h)
        except Exception as exc:
            horizons[h] = {'ok': False, 'error': 'ANALYSIS_FAILED', 'message': f'{h} 档异常：{exc}'}
        if isinstance(horizons[h], dict) and not horizons[h].get('ok'):
            warnings.append({'code': f'HORIZON_{h.upper()}_FAILED',
                             'message': horizons[h].get('message', '')[:300]})

    chain = None
    try:
        if cfg.get('external'):
            # ETF 类：外部参照走国际趋势指数（schema 与链价差一致，评分口径共用）
            r = subprocess.run([sys.executable, str(SCRIPT_DIR / 'external_trend.py'),
                                '--window', str(window), '--keys', ','.join(cfg['external'])],
                               capture_output=True, text=True, timeout=90)
        else:
            r = subprocess.run([sys.executable, str(SCRIPT_DIR / 'chain_spread.py'),
                                '--window', str(window), '--chain', cfg['chain']],
                               capture_output=True, text=True, timeout=90)
        chain = json.loads(r.stdout) if r.stdout.strip() else None
    except Exception as exc:
        warnings.append({'code': 'CHAIN_FAILED', 'message': f'链价差/外部参照抓取失败：{exc}'})

    chain_score, chain_note, chain_plain = _chain_score(
        chain or {}, cfg['chain_indices'], level_mode=bool(cfg.get('external')))
    fundamental = None
    if not cfg.get('external') or cfg.get('fundamental'):
        try:
            r = subprocess.run([sys.executable, str(SCRIPT_DIR / 'fundamental.py'),
                                cfg['symbol']],
                               capture_output=True, text=True, timeout=60)
            fundamental = json.loads(r.stdout) if r.stdout.strip() else None
        except Exception as exc:
            warnings.append({'code': 'FUNDAMENTAL_FAILED', 'message': f'基本面业绩腿抓取失败：{exc}'})
    bottoming = _bottoming_point(horizons, chain, cfg)
    pig = None
    if cfg.get('pig_cycle'):
        try:
            r = subprocess.run([sys.executable, str(SCRIPT_DIR / 'pig_cycle.py'),
                                '--code', cfg['symbol'].lower().lstrip('shzbj') or cfg['symbol']],
                               capture_output=True, text=True, timeout=150)
            pig = json.loads(r.stdout) if r.stdout.strip() else None
            if pig and not pig.get('ok'):
                pig = None
        except Exception as exc:
            warnings.append({'code': 'PIG_CYCLE_FAILED', 'message': f'猪周期观察抓取失败：{exc}'})
    conclusion = _conclusion(horizons, chain_score, chain_note, chain_plain, cfg['chain_label'],
                             bottoming, (pig or {}).get('points'), fundamental=fundamental)

    rt = ((horizons.get('short') or {}).get('realtime')) or {}
    out = {
        'schemaVersion': '1.0',
        'ok': any((h or {}).get('ok') for h in horizons.values()),
        'symbol': cfg['symbol'],
        'name': cfg['name'],
        'fetchedAt': now_iso(),
        'quote': {'name': cfg['name'], 'price': rt.get('price'), 'pct': rt.get('pct'),
                  'high': rt.get('high'), 'low': rt.get('low')},
        'horizons': horizons,
        'chain': chain,
        'fundamental': fundamental,
        'pigCycle': pig,
        'conclusion': conclusion,
        'warnings': warnings,
    }
    if not out['ok']:
        out['error'] = 'ALL_HORIZONS_FAILED'
        out['message'] = '三档分析均失败'
    print(json.dumps(out, ensure_ascii=False))
