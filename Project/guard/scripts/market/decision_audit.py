#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""买卖决策审计（GET /v1/market?kind=decision 的执行体）。

把两套长期记忆映射成可计算的检查清单，输出"哪些规则被触发"，不给出买卖指令：
- 烈火眼镜箱体方法论（ai/memory/liehuo-yanjing-methodology.md）：
  区域选择（箱体位置）、放量大涨出货条件、缩量小碎步、量能水位；
- 韭菜指数判读规则（ai/memory/leek-index-methodology.md）：
  市场宽度/涨跌停/成交额分位、板块讨论度-回补-焦虑三维分位交叉。

数据源：quote.py 的日K与实时渠道（eastmoney/sina，复用缓存），sentiment_fetch.py
的资金流+宽度+历史分位样本库（data/sentiment.db，接口调用只读不写）。

约定：
- stdout 只输出一行 UTF-8 JSON；成功 {"ok": true, ...}，失败 {"ok": false, errorCode, message, status, retryable}；
- 所有阈值都是两家博主口播规则的量化近似（来源标注在 basis），不是精确公式；
- 输出是决策辅助清单，不是投资建议；verdict 只描述"规则是否触发"。
"""
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import quote  # noqa: E402  复用行情渠道、norm 与缓存

BOX_WINDOW_DAYS = 500   # 默认拉 500 个交易日（约 2 年）做箱体底稿；上限 750
BOX_MIN_DAYS = 250      # 少于约 1 年样本不给箱体结论
BOX_WIDTH_LIMIT = 60.0  # 箱体宽度上限（%），超过视为"无三年箱体特征"
BIG_RISE_PCT = 5.0      # 个股"大涨"阈值（烈火：≥5%）
VOL_SPIKE_RATIO = 2.0   # "放量"阈值（烈火：明显放量，量化为 2 倍 20 日均量）
QUIET_UPTREND_RATIO = 1.0  # 缩量小碎步的量比上限
PANIC_UP_RATIO = 0.35   # 上涨家数占比 ≤35% 视为恐慌区
EUPHORIA_UP_RATIO = 0.75  # 上涨家数占比 ≥75% 且涨停多视为亢奋区
EUPHORIA_LIMIT_UP = 80
HOT_PROXY = 85.0        # 板块讨论度/拥挤度分位警戒线（韭菜指数：90 高危、85 起预警）
COLD_HEAT = 50.0
HIGH_BACKFILL = 80.0
LOW_BACKFILL = 30.0
HIGH_ANXIETY = 80.0

LIEHUO_BASIS = 'ai/memory/liehuo-yanjing-methodology.md'
LEEK_BASIS = 'ai/memory/leek-index-methodology.md'


def fail(code, message, status=400, retryable=False):
    print(json.dumps({'ok': False, 'errorCode': code, 'message': message,
                      'status': status, 'retryable': retryable}, ensure_ascii=False))
    raise SystemExit(0)


def avg(seq):
    seq = [v for v in seq if isinstance(v, (int, float))]
    return sum(seq) / len(seq) if seq else None


def pctile(values, x):
    values = [v for v in values if isinstance(v, (int, float))]
    if not values or x is None:
        return None
    below = sum(1 for v in values if v <= x)
    return round(100.0 * below / len(values), 1)


def load_klines(sym, n):
    mkt, code = quote.norm(sym)
    secid = ("1." if mkt == "sh" else "0.") + code
    rows = quote.kline_any(secid, mkt + code, n)
    if not rows or not isinstance(rows, list):
        raise RuntimeError('日K渠道无数据')
    return rows


def turnover_history(days=120):
    """两市历史量能序列（沪指+深指日 K 成交量之和，股数口径），腾讯 ifzq 渠道。

    说明：东财 fflow 历史接口 2026-09 实测退化为只回 1 天（push2his 被风控断连，
    push2delay 只留当日），无法再用 sentiment.db 回填积累成交额历史；
    腾讯指数日K无量能金额列，统一用成交量（手→股）作量能代理，历史与当日同源同量纲。
    """
    import datetime
    import urllib.parse
    out = {}
    end = datetime.date.today()
    beg = end - datetime.timedelta(days=int(days * 1.7))
    for sym in ('sh000001', 'sz399001'):
        url = ('https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param='
               + urllib.parse.quote(f'{sym},day,,,{days},qfq'))
        text = quote.http_get(url, referer='https://gu.qq.com/')
        if '([' not in text and '"day"' not in text:
            raise RuntimeError(f'{sym} 日K获取失败')
        node = json.loads(text)['data'][sym]
        rows = node.get('day') or node.get('qfqday') or []
        for r in rows:
            # [date, open, close, high, low, volume(手)]；部分行情含成交额第 7 列
            day, vol = r[0], fnum(r[5])
            amt = fnum(r[6]) if len(r) > 6 else None
            out.setdefault(day, 0)
            out[day] += amt if amt else (vol * 100 if isinstance(vol, (int, float)) else 0)
    return sorted(out.items())


def fnum(v):
    try:
        return float(str(v).replace(',', ''))
    except (TypeError, ValueError):
        return None


def realtime(sym):
    mkt, code = quote.norm(sym)
    secid = ("1." if mkt == "sh" else "0.") + code
    for fn in (lambda: quote.rt_eastmoney(secid, code), lambda: quote.rt_sina(mkt + code),
               lambda: quote.rt_tencent(mkt + code)):
        try:
            rt = fn()
            if rt:
                return rt
        except Exception:
            continue
    return None


def liehuo_checks(rows, rt):
    """箱体方法论 → 规则触发清单。rows 无 pctChg 字段，按相邻收盘价现算。"""
    closes = [r['close'] for r in rows]
    for i, r in enumerate(rows):
        r['pctChg'] = round((closes[i] / closes[i - 1] - 1) * 100, 2) if i else None
    closes = [r['close'] for r in rows]
    vols = [r.get('vol') for r in rows]
    last = closes[-1]
    box_low, box_high = min(closes), max(closes)
    width = round((box_high - box_low) / box_low * 100, 1) if box_low else None
    pos = round((last - box_low) / (box_high - box_low) * 100, 1) if box_high > box_low else None
    avg20 = avg(vols[-21:-1]) or avg(vols[-20:])

    checks = []

    # ① 区域选择：箱体位置（烈火：只在箱体内做低买高卖；中下方买、中上方卖）
    if len(rows) < BOX_MIN_DAYS:
        verdict, note = '数据不足', f'日线仅 {len(rows)} 根（<{BOX_MIN_DAYS}），箱体判断不可靠；kline 参数最多 750'
    elif width is not None and width > BOX_WIDTH_LIMIT:
        verdict, note = '不成立', (f'区间宽度 {width}% > {BOX_WIDTH_LIMIT}%，'
                                   '没有"三年箱体"特征，烈火口径下不具备低买高卖资格（区域选择可能错误）')
    elif pos is not None and pos <= 35:
        verdict, note = '低买观察区', f'位于箱体下方（{pos}% 分位），烈火口径的中下方买入区'
    elif pos is not None and pos > 70:
        verdict, note = '卖点区', f'位于箱体上方（{pos}% 分位），烈火口径的中上方卖出区：分批走/条件单思维，股数只减不增'
    else:
        verdict, note = '中部持有区', f'箱体中部（{pos}% 分位）：烈火口径不追不杀，持有等轮动'
    checks.append({'id': 'liehuo-box', 'layer': 'liehuo', 'rule': '区域选择=箱体位置',
                   'verdict': verdict, 'note': note,
                   'evidence': {'windowDays': len(rows), 'boxLow': box_low, 'boxHigh': box_high,
                                'boxWidthPct': width, 'positionPct': pos,
                                'latestClose': last, 'latestDate': rows[-1]['date']},
                   'basis': f'{LIEHUO_BASIS}#核心主张'})

    # ② 出货识别：放量大涨（烈火：放量+大涨两个条件齐备才有出货可能，绝不追）
    spike_days = []
    for i, r in enumerate(rows):
        v_prev = avg(vols[max(0, i - 20):i]) if i >= 20 else None
        ratio = round(vols[i] / v_prev, 2) if v_prev else None
        pct_chg = r.get('pctChg')
        if ratio and pct_chg is not None and ratio >= VOL_SPIKE_RATIO and pct_chg >= BIG_RISE_PCT:
            spike_days.append({'date': r['date'], 'pctChg': pct_chg, 'volumeRatio': ratio})
    if spike_days and spike_days[-1]['date'] == rows[-1]['date']:
        checks.append({'id': 'liehuo-distribution', 'layer': 'liehuo',
                       'rule': '出货识别=放量大涨两条件齐备', 'verdict': '出货警戒',
                       'note': f"最新交易日放量 {spike_days[-1]['volumeRatio']} 倍且涨 {spike_days[-1]['pctChg']}%："
                               '烈火口径下阶段出货条件齐备，不追、可用条件单分批走',
                       'evidence': {'recentSpikes': spike_days[-3:]},
                       'basis': f'{LIEHUO_BASIS}#卖什么'})
    else:
        quiet = (rt or {}).get('pct')
        vr = round((vols[-1] / avg20), 2) if avg20 else None
        if quiet is not None and 0 < quiet < 3 and vr is not None and vr < QUIET_UPTREND_RATIO:
            checks.append({'id': 'liehuo-distribution', 'layer': 'liehuo',
                           'rule': '出货识别=放量大涨两条件齐备', 'verdict': '未触发',
                           'note': f'小碎步上行（量比 {vr}，涨幅 {quiet}%）：未到出货条件，烈火口径可持有',
                           'evidence': {'latestVolumeRatio20': vr, 'pctChg': quiet},
                           'basis': f'{LIEHUO_BASIS}#卖什么'})
        else:
            checks.append({'id': 'liehuo-distribution', 'layer': 'liehuo',
                           'rule': '出货识别=放量大涨两条件齐备', 'verdict': '未触发',
                           'note': '近端无"放量+大涨"齐备日',
                           'evidence': {'recentSpikes': spike_days[-3:],
                                        'latestVolumeRatio20': round(vols[-1] / avg20, 2) if avg20 else None},
                           'basis': f'{LIEHUO_BASIS}#卖什么'})

    # ③ 量能水位（烈火 5000 亿为 2023 时点值，这里相对化为当日成交额/成交量分位）
    amounts = [r.get('amount') for r in rows if r.get('amount')]
    amt_key = 'amount'
    if len(amounts) <= 30:  # 新浪等渠道日线无成交额，退回成交量
        amounts = [v for v in vols if isinstance(v, (int, float))]
        amt_key = 'vol'
    today_amt = amounts[-1] if amounts else None
    turn_pos = pctile(amounts[:-1], today_amt) if len(amounts) > 30 else None
    if turn_pos is not None:
        verdict = '高位放量' if turn_pos >= 90 else ('缩量' if turn_pos <= 20 else '常规')
        checks.append({'id': 'liehuo-volume', 'layer': 'liehuo', 'rule': '量能水位（相对化）',
                       'verdict': verdict,
                       'note': f'今日{("成交额" if amt_key == "amount" else "成交量（股）")}位于近 {len(amounts)} 个交易日的 {turn_pos}% 分位；'
                               '烈火原始口径是 2023 年沪市 5000 亿警戒线，此处改为相对分位避免时点失真',
                       'evidence': {'todayValue': today_amt, 'valueKey': amt_key, 'percentile': turn_pos,
                                    'avg20': avg(amounts[-20:])},
                       'basis': f'{LIEHUO_BASIS}#卖什么'})
    return checks, {'boxLow': box_low, 'boxHigh': box_high, 'positionPct': pos,
                    'boxWidthPct': width}


def run_sentiment(guba):
    args = [os.path.join(os.path.dirname(os.path.abspath(__file__)), 'sentiment_fetch.py')]
    if guba:
        args.append('--guba')
    p = subprocess.run([sys.executable, *args], capture_output=True, timeout=150)
    text = p.stdout.decode('utf-8', 'replace').strip()
    if not text:
        raise RuntimeError(p.stderr[-300:] or 'sentiment_fetch 无输出')
    return json.loads(text)


def leek_checks(sent, boards_filter):
    """韭菜指数判读规则 → 规则触发清单。"""
    mkt = sent.get('market') or {}
    up_ratio = mkt.get('upRatio')
    limit_up, limit_down = mkt.get('limitUp'), mkt.get('limitDown')
    checks = []

    if up_ratio is not None:
        if up_ratio <= PANIC_UP_RATIO or (limit_down or 0) >= 40:
            verdict, note = '恐慌区', (f'上涨家数占比 {up_ratio:.0%}，跌停 {limit_down}：'
                                      '韭菜指数口径的低位特征（焦虑高、赚钱效应差），人少的地方看一眼')
        elif up_ratio >= EUPHORIA_UP_RATIO and (limit_up or 0) >= EUPHORIA_LIMIT_UP:
            verdict, note = '亢奋区', (f'上涨家数占比 {up_ratio:.0%}，涨停 {limit_up}：'
                                      '"人声鼎沸"式高位特征，讨论度高分位板块慎追')
        else:
            verdict, note = '中性', f'上涨家数占比 {up_ratio:.0%}，宽度无极端信号'
        checks.append({'id': 'leek-breadth', 'layer': 'leek', 'rule': '市场宽度极端判定',
                       'verdict': verdict, 'note': note,
                       'evidence': {'up': mkt.get('up'), 'down': mkt.get('down'),
                                    'upRatio': up_ratio, 'limitUp': limit_up, 'limitDown': limit_down,
                                    'tradeDate': sent.get('tradeDate')},
                       'basis': f'{LEEK_BASIS}#判读规则'})

    # 成交额分位：指数日 K 现算历史（东财 fflow 历史接口 2026-09 起只回 1 天，样本库回填失效）
    try:
        hist = turnover_history(days=120)
        hist = [(d, v) for d, v in hist if d != sent.get('tradeDate')][:120]
        today_amt = fnum(mkt.get('turnover'))
        turns = [v for _d, v in hist if v]
        pos = pctile(turns[:-1], turns[-1]) if len(turns) > 30 else None
        if pos is not None:
            verdict = '过热' if pos >= 90 else ('冰点' if pos <= 15 else '常规')
            checks.append({'id': 'leek-turnover', 'layer': 'leek', 'rule': '两市量能历史分位',
                           'verdict': verdict,
                           'note': f'最新交易日两市量能（沪+深指日K成交量合计，股）位于 {len(turns)-1} 个既往交易日的 {pos}% 分位；'
                                   '东财资金流历史接口已退化，分位由指数日K现算，不依赖样本库积累',
                           'evidence': {'latestDate': hist[-1][0] if hist else None,
                                        'latestTurnoverShares': turns[-1] if turns else None,
                                        'percentile': pos,
                                        'sentimentTurnoverYuan': today_amt},
                           'basis': f'{LEEK_BASIS}#指标构成'})
    except Exception as exc:  # 指数渠道故障不影响清单其余部分
        checks.append({'id': 'leek-turnover', 'layer': 'leek', 'rule': '两市量能历史分位',
                       'verdict': '数据不足', 'note': f'量能历史获取失败：{exc}', 'evidence': {},
                       'basis': f'{LEEK_BASIS}#指标构成'})

    # 板块三维交叉：讨论度/回补/焦虑
    boards = [b for b in (sent.get('boards') or []) if b.get('proxy')]
    if boards_filter:
        want = set(b for b in boards_filter if b in {x.get('code') for x in boards})
        boards = [b for b in boards if b.get('code') in want] or boards[:8]
    else:
        boards = sorted(boards, key=lambda b: -(b.get('turnoverShare') or 0))[:8]
    flags = []
    for b in boards:
        proxy = b.get('proxy') or {}
        heat = max(proxy.get('heat') or 0, proxy.get('leekTalk') or 0, proxy.get('crowd') or 0)
        backfill, anxiety = proxy.get('backfill'), proxy.get('anxiety')
        entry = {'code': b.get('code'), 'name': b.get('name'), 'pctChg': b.get('pctChg'),
                 'proxy': proxy}
        if heat >= HOT_PROXY and (b.get('pctChg') or 0) > 0:
            entry['flag'] = '高危：讨论/拥挤分位≥85 且正在涨——韭菜指数口径的接盘风险区'
        elif backfill is not None and backfill >= HIGH_BACKFILL and heat <= COLD_HEAT:
            entry['flag'] = '健康：资金回补分位高但讨论冷——闷声吸筹特征'
        elif anxiety is not None and anxiety >= HIGH_ANXIETY and (backfill or 0) <= LOW_BACKFILL:
            entry['flag'] = '出清中：焦虑高分位+回补低分位——恐慌中资金撤离，等回补'
        if entry.get('flag'):
            flags.append(entry)
    checks.append({'id': 'leek-boards', 'layer': 'leek', 'rule': '板块三维交叉（讨论/回补/焦虑）',
                   'verdict': '有触发' if flags else '无触发',
                   'note': ('按成交额占比取前 8 个活跃板块；可用 boards=BKxxxx 指定自查板块'
                            if not boards_filter else '指定板块自查'),
                   'evidence': {'flagged': flags, 'checked': [b.get('code') for b in boards]},
                   'basis': f'{LEEK_BASIS}#判读规则'})
    return checks, [w for w in sent.get('warnings', []) if w.startswith(('sentiment-', 'guba-', 'date-mismatch'))]


def fuse(liehuo, leek):
    """两套口径共振 → 一个"倾向"标签；只描述规则共振，不给买卖指令。"""
    box = next((c for c in liehuo if c['id'] == 'liehuo-box'), {})
    breadth = next((c for c in leek if c['id'] == 'leek-breadth'), {})
    box_v, leek_v = box.get('verdict'), breadth.get('verdict')
    if box_v == '低买观察区' and leek_v == '恐慌区':
        return ('低位共振：箱体下沿 + 市场恐慌区', '两家口径同时指向低位——观察/分批预案区，'
                '是否行动取决于你的分仓与闲钱前提')
    if (box_v in ('卖点区',) or '出货警戒' in [c.get('verdict') for c in liehuo]) and leek_v == '亢奋区':
        return ('高位共振：箱体上沿/出货条件 + 市场亢奋区', '两家口径同时指向高位——'
                '按卖点纪律执行（分批、条件单、股数只减不增）')
    if box_v in ('低买观察区', '中部持有区') and leek_v == '亢奋区':
        return ('信号冲突：个股未到卖点但市场亢奋', '以仓位纪律为准：不追加、股数只减不增')
    if box_v in ('卖点区',) and leek_v == '恐慌区':
        return ('信号冲突：个股在高位但市场恐慌', '以个股箱体为准，警惕补跌；不加仓不摊平')
    if box_v == '不成立' or box_v == '数据不足':
        return ('区域选择存疑：箱体条件不成立/样本不足', '烈火口径下先解决"区域"再看其他')
    return ('中性：无共振信号', '按各自纪律执行，不因单一信号动作')


def main():
    argv = sys.argv[1:]
    flags = {a for a in argv if a.startswith('--')}
    args = [a for a in argv if not a.startswith('--')]
    if not args:
        fail('INVALID_SYMBOL', '用法: decision_audit.py <A股代码> [kline N] [--guba]')
    sym = args[0].strip().lower()
    n = BOX_WINDOW_DAYS
    if len(args) > 1 and args[1].isdigit():
        n = min(750, max(60, int(args[1])))
    guba = '--guba' in flags
    boards_filter = None
    for a in argv:
        if a.startswith('--boards='):
            boards_filter = [x.strip().upper() for x in a.split('=', 1)[1].split(',') if x.strip()]
    mkt, code = quote.norm(sym)
    warnings = []
    try:
        rows = load_klines(sym, n)
    except Exception as exc:
        fail('UPSTREAM_FAILED', f'日K获取失败：{exc}', 502, True)
    if len(rows) < BOX_MIN_DAYS:
        warnings.append(f'liehuo-kline-short: 日线仅 {len(rows)} 根，箱体结论降级为"数据不足"')
    rt = realtime(sym)
    try:
        sent = run_sentiment(guba)
        leek, leek_warns = leek_checks(sent, boards_filter)
        warnings.extend(leek_warns)
        sent_meta = {'tradeDate': sent.get('tradeDate'), 'source': sent.get('source')}
    except Exception as exc:
        leek, sent_meta = [], {'error': str(exc)[-200:]}
        warnings.append('sentiment-failed: 情绪面抓取失败，韭菜指数层缺位')
    liehuo, box_meta = liehuo_checks(rows, rt)
    stance = fuse(liehuo, leek)
    out = {
        'ok': True,
        'fetchedAt': time.strftime('%Y-%m-%dT%H:%M:%S+08:00'),
        'timezone': 'Asia/Shanghai',
        'source': 'eastmoney/sina/tencent 日K与实时 + eastmoney 资金流/宽度/股吧 + sentiment.db 历史分位',
        'scope': '单标的箱体审计（烈火眼镜口径） × 市场情绪面（韭菜指数口径）的规则触发清单；决策辅助，非投资建议',
        'symbol': {'market': mkt, 'code': code, 'realtime': {k: (rt or {}).get(k) for k in ('price', 'pct', 'asOf') if rt}},
        'liehuo': {'box': box_meta, 'checks': liehuo},
        'leek': {'market': sent_meta, 'checks': leek},
        'stance': {'label': stance[0], 'note': stance[1],
                   'disclaimer': '映射自两家博主个人方法论，视频观点不是行情数据，更不是投资建议；'
                                 '买卖决定权在你，请结合 ai/memory/persona/ 的个人原则自查'},
        'warnings': warnings,
        'schemaVersion': '1.0',
    }
    print(json.dumps(out, ensure_ascii=False))


if __name__ == '__main__':
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        print(json.dumps({'ok': False, 'errorCode': 'INTERNAL', 'message': f'{type(e).__name__}: {e}',
                          'status': 500, 'retryable': True}, ensure_ascii=False))
        sys.exit(0)
