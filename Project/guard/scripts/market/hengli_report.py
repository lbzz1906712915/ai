"""恒力石化（600346）综合分析：石化链价差 + 短/中/长三档（含威克夫分时）+ 综合结论。

调用方式（守护 App「恒力石化」页 → /v1/market?kind=hengli）：
  --window N  链价差分位统计窗口交易日数（60-750，默认 250）

口径：
- 三档 verdict 来自 lowxi_analysis.analyze（short 含分时威克夫盘口判据）
- 链价差来自 chain_spread（聚酯链综合价差 + PTA/原油比值，主连收盘口径）
- 综合结论 = 加权合成（短 0.2 / 中 0.3 / 长 0.4 / 链 0.1），按评分映射机构五档评级
  （买入 / 增持 / 持有 / 减持 / 卖出），评级仍是算法状态描述，不是买卖指令
"""
import json
import subprocess
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

import lowxi_analysis  # noqa: E402

SYMBOL = '600346'
NAME = '恒力石化'

_TONE_SCORE = {'good': 1.0, 'watch': 0.5, 'neutral': 0.0, 'warn': -1.0}
_WEIGHTS = {'short': 0.2, 'mid': 0.3, 'long': 0.4}
_CHAIN_WEIGHT = 0.1


def now_iso():
    return datetime.now(timezone(timedelta(hours=8))).isoformat(timespec='seconds')


def _index_by_key(chain, key):
    for item in chain.get('indices') or []:
        if item.get('key') == key:
            return item
    return None


def _chain_score(chain):
    """链价差状态 → 分数 + 专业描述 + 白话要点。高分位=加工空间强（利好一体化利润），低分位=加工空间弱。"""
    if not chain or chain.get('ok') is False or not chain.get('indices'):
        return None, '数据不可用', []
    parts = []
    plain = []
    scores = []
    for key, label, plain_label in (
            ('polyester_chain_spread', '聚酯链综合价差', '炼化加工利润空间'),
            ('pta_crude_ratio', 'PTA/原油比值', '原料相对成本')):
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
        mom_plain = '在扩大' if (chg20 or 0) > 0 else ('在缩小' if (chg20 or 0) < 0 else '基本走平')
        plain.append(f'{plain_label}处于过去一年{lvl}，最近二十天{mom_plain}')
    if not scores:
        return None, '链价差指标不足', []
    return sum(scores) / len(scores), '；'.join(parts), plain


def _conclusion(horizons, chain_score, chain_note, chain_plain=None):
    tone_of = {}
    for h in ('short', 'mid', 'long'):
        v = (horizons.get(h) or {}).get('verdict') or {}
        tone_of[h] = v.get('tone')
    weighted = 0.0
    used = 0.0
    for h, w in _WEIGHTS.items():
        if tone_of[h] in _TONE_SCORE:
            weighted += w * _TONE_SCORE[tone_of[h]]
            used += w
    if used > 0:
        score = weighted / used
    else:
        score = 0.0
    if chain_score is not None:
        score = score * (1 - _CHAIN_WEIGHT) + max(-1.0, min(1.0, chain_score)) * _CHAIN_WEIGHT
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
    h_label = {'short': '短线', 'mid': '中线', 'long': '长线'}
    tone_text = {'good': '偏强', 'watch': '观察', 'neutral': '中性', 'warn': '偏弱'}
    seg = '、'.join(f'{h_label[h]}{tone_text.get(tone_of[h], "缺数据")}' for h in ('short', 'mid', 'long'))
    chain_seg = chain_note
    text = f'{seg}；链价差：{chain_seg} → {rating}（评分 {score:+.2f}）'
    tone_plain = {'good': '偏强，走势向上', 'watch': '还行，但信号还没完全确认',
                  'neutral': '一般，没有明显方向', 'warn': '偏弱，走势向下'}
    points = [f'{h_label[h]}：{tone_plain.get(tone_of[h], "缺数据")}' for h in ('short', 'mid', 'long')]
    points += chain_plain or []
    return {'text': text, 'tone': tone, 'score': round(score, 3), 'rating': rating, 'points': points,
            'components': {'short': tone_of['short'], 'mid': tone_of['mid'],
                           'long': tone_of['long'], 'chainScore': round(chain_score, 3) if chain_score is not None else None},
            'weights': {'short': _WEIGHTS['short'], 'mid': _WEIGHTS['mid'], 'long': _WEIGHTS['long'], 'chain': _CHAIN_WEIGHT},
            'note': '评级为算法状态描述非买卖指令；权重=短0.2/中0.3/长0.4/链0.1；分档：≥0.6买入 / ≥0.15增持 / >-0.15持有 / >-0.6减持 / 其余卖出'}


def main():
    argv = sys.argv[1:]
    window = 250
    for i, arg in enumerate(argv):
        if arg == '--window' and i + 1 < len(argv):
            window = max(60, min(750, int(argv[i + 1])))

    warnings = []
    horizons = {}
    for h in ('short', 'mid', 'long'):
        try:
            horizons[h] = lowxi_analysis.analyze(SYMBOL, h)
        except Exception as exc:
            horizons[h] = {'ok': False, 'error': 'ANALYSIS_FAILED', 'message': f'{h} 档异常：{exc}'}
        if isinstance(horizons[h], dict) and not horizons[h].get('ok'):
            warnings.append({'code': f'HORIZON_{h.upper()}_FAILED',
                             'message': horizons[h].get('message', '')[:300]})

    chain = None
    try:
        r = subprocess.run([sys.executable, str(SCRIPT_DIR / 'chain_spread.py'), '--window', str(window)],
                           capture_output=True, text=True, timeout=90)
        chain = json.loads(r.stdout) if r.stdout.strip() else None
    except Exception as exc:
        warnings.append({'code': 'CHAIN_FAILED', 'message': f'链价差抓取失败：{exc}'})

    chain_score, chain_note, chain_plain = _chain_score(chain or {})
    conclusion = _conclusion(horizons, chain_score, chain_note, chain_plain)

    rt = ((horizons.get('short') or {}).get('realtime')) or {}
    out = {
        'schemaVersion': '1.0',
        'ok': any((h or {}).get('ok') for h in horizons.values()),
        'symbol': SYMBOL,
        'name': NAME,
        'fetchedAt': now_iso(),
        'quote': {'name': NAME, 'price': rt.get('price'), 'pct': rt.get('pct'),
                  'high': rt.get('high'), 'low': rt.get('low')},
        'horizons': horizons,
        'chain': chain,
        'conclusion': conclusion,
        'warnings': warnings,
    }
    if not out['ok']:
        out['error'] = 'ALL_HORIZONS_FAILED'
        out['message'] = '三档分析均失败'
    print(json.dumps(out, ensure_ascii=False))


if __name__ == '__main__':
    main()
