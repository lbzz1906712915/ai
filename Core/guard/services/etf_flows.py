"""ETF 动向：宽基份额 / 主力资金 / 成交额的日级状态（不含任何买卖结论）。

口径（旧实现原样搬，一个字没改）：
1. 份额=f84，交易所最新披露总份额（T+1 披露），不是盘中实时申赎；
   份额变化=本次披露 − 本地库里最近一条更早的快照，净申购估算=份额变化×当日收盘，
   属估算口径，只在本地有上一披露日快照时给，冷启动返回 null 并带 warning。
2. 主力净流入=东财大单划分口径（主力=超大单+大单），只作资金行为侧证，
   不能唯一归属任何特定主体。
3. 只用最近 20 个交易日成交额均值做量能参照，`amountVs20dAvg` 是倍数不是百分比。
4. 输出只有状态与序列；判断按 ai/memory/user-investment-principles.md 原则，不在数据里塞结论。
"""
import datetime

from guard.ports import series
from guard.ports.quotes import eastmoney
from guard.services.quotes import norm, secid_of

# 宽基篮子：篮名 -> [ETF 代码]（场外认申赎主要经由这些大盘品种，是"国家队动向"的常规观察池）
BASKETS = [
    ('沪深300', ['510300', '510310', '510330', '159919']),
    ('上证50', ['510050']),
    ('中证500', ['510500', '159922']),
    ('中证1000', ['512100']),
    ('科创50', ['588000', '588080']),
    ('创业板', ['159915', '159948']),
]

YI = 1e8      # 亿
WAN = 1e4     # 万
BARS = 150    # 日K根数：只需最近 20 日均额，150 根留足余量
VOLUME_WINDOW = 20

SOURCE = '东财 push2（份额/市值快照）+ push2his（主力资金日K、成交日K）+ 本地 etf.db'
SCOPE = ('份额=交易所最新披露总份额(T+1，非盘中实时申赎)；净申购估算=份额变化×当日收盘，'
         '仅当本地有上一披露日快照；主力=超大单+大单净额（东财口径），归属不可唯一判定；'
         '输出为日级状态描述非买卖指令')


def secid(code):
    """6 位 ETF 代码 → 东财 secid；沪市 5/6 开头用 1.，其余用 0.。"""
    return secid_of(*norm(code))


def build_item(code, basket, days, store, warnings):
    """单只 ETF 的一天：抓三份数据 + 一条本地份额历史。抓不到记 warning 并跳过这只。"""
    sid = secid(code)
    try:
        snap = eastmoney.etf_snapshot(sid)
        flows = eastmoney.fflow(sid, days)
        bars = eastmoney.kline(sid, n=BARS)
    except Exception as exc:  # noqa: BLE001 - 单只失败不拖垮整批
        warnings.append('etf-partial:%s(%s)' % (code, str(exc)[:60]))
        return None, None

    as_of = (flows or bars or [{}])[-1].get('date') or ''
    trade_date = as_of.replace('-', '')
    closes = {r['date']: r['close'] for r in bars}
    main_today = flows[-1]['mainNet'] if flows else None
    main_5 = sum(r['mainNet'] for r in flows[-5:]) if flows else None
    main_n = sum(r['mainNet'] for r in flows) if flows else None
    xlarge_5 = sum(r['xlargeNet'] for r in flows[-5:]) if flows else None
    amt_today = bars[-1]['amount'] if bars else None
    prior = [r['amount'] for r in bars if r['date'] != as_of][-VOLUME_WINDOW:]
    amt_vs20 = round(amt_today / (sum(prior) / len(prior)), 2) if amt_today and prior else None
    close_now = snap.get('price') or (closes.get(as_of) if closes else None)

    # 份额变化：本次披露(f84) − 最近一条更早的本地快照；冷启动给 null
    share_chg_wan, net_sub_yi, hist_days = None, None, 0
    try:
        hist = store.history(code, before_date=trade_date or None, limit=1)
        hist_days = len(hist)
        if hist and hist[0].get('shares') and snap.get('shares'):
            chg = snap['shares'] - float(hist[0]['shares'])
            share_chg_wan = round(chg / WAN, 1)
            if close_now:
                net_sub_yi = round(chg * close_now / YI, 2)
    except Exception as exc:  # noqa: BLE001 - 库坏了只影响份额段
        warnings.append('etf-db-unavailable(%s)' % str(exc)[:60])

    item = {
        'code': code, 'name': snap.get('name'), 'basket': basket,
        'tradeDate': as_of, 'price': snap.get('price'), 'changePct': snap.get('changePct'),
        'sharesYi': round(snap.get('shares', 0) / YI, 2),          # 亿份（交易所最新披露）
        'marketCapYi': round(snap.get('marketCapYuan', 0) / YI, 1),  # 亿元
        'shareChgWan': share_chg_wan,                              # 万份，相对上一本地快照
        'netSubEstYi': net_sub_yi,                                 # 亿元，份额变化×收盘（估算）
        'shareHistDays': hist_days,
        'mainNetTodayYi': round(main_today / YI, 2) if main_today is not None else None,
        'mainNet5dYi': round(main_5 / YI, 2) if main_5 is not None else None,
        'mainNetNdYi': round(main_n / YI, 2) if main_n is not None else None,
        'xlargeNet5dYi': round(xlarge_5 / YI, 2) if xlarge_5 is not None else None,
        'amountTodayYi': round(amt_today / YI, 2) if amt_today is not None else None,
        'amountVs20dAvg': amt_vs20,
        'series': [{'d': r['date'], 'main': round(r['mainNet'] / YI, 2)} for r in flows],
    }
    store_row = {'trade_date': trade_date, 'code': code, 'name': snap.get('name'),
                 'shares': snap.get('shares'), 'close': close_now,
                 'amount': amt_today} if trade_date else None
    return item, store_row


def basket_totals(items):
    """按篮子汇总（只统计成功的 ETF，缺的字段不计入分母）。"""
    out = []
    for name, codes in BASKETS:
        sub = [x for x in items if x['code'] in codes]
        if not sub:
            continue

        def nums(field):
            return [x[field] for x in sub if isinstance(x.get(field), (int, float))]

        out.append({
            'name': name, 'codes': [x['code'] for x in sub],
            'sharesYi': round(sum(nums('sharesYi')), 2),
            'marketCapYi': round(sum(nums('marketCapYi')), 1),
            'mainNetTodayYi': round(sum(nums('mainNetTodayYi')), 2) or None,
            'mainNet5dYi': round(sum(nums('mainNet5dYi')), 2) or None,
            'mainNetNdYi': round(sum(nums('mainNetNdYi')), 2) or None,
            'shareChgSumWan': round(sum(nums('shareChgWan')), 1) if nums('shareChgWan') else None,
            'netSubEstSumYi': round(sum(nums('netSubEstYi')), 2) if nums('netSubEstYi') else None,
            'amountVs20dAvg': round(sum(nums('amountTodayYi')), 2),
        })
    return out


def summarize(items, baskets):
    """一句话：今日/近5日主力净流入、份额与净申赎估算、分篮近5日。"""
    def tot(field):
        return round(sum(x[field] for x in items if isinstance(x.get(field), (int, float))), 2)

    main_today, main_5 = tot('mainNetTodayYi'), tot('mainNet5dYi')
    share_ok = [x for x in items if x.get('shareChgWan') is not None]
    head = '宽基 %d 只：主力净流入 今日 %+.1f 亿、近5日 %+.1f 亿；今日份额快照合计 %.0f 亿份' % (
        len(items), main_today or 0.0, main_5 or 0.0, tot('sharesYi'))
    if share_ok:
        head += '，较上一披露日 %+.1f 万份（净申购估算 %+.1f 亿，覆盖 %d/%d 只）' % (
            round(sum(x['shareChgWan'] for x in share_ok), 1),
            round(sum(x['netSubEstYi'] for x in share_ok if x['netSubEstYi'] is not None), 2),
            len(share_ok), len(items))
    else:
        head += '；份额日序列未积累（本地快照不足两天），份额变化与净申购暂空'
    parts = []
    for b in baskets:
        if isinstance(b.get('mainNet5dYi'), (int, float)):
            parts.append('%s 近5日 %+0.1f 亿' % (b['name'], b['mainNet5dYi']))
    if parts:
        head += '。分篮：' + '、'.join(parts)
    head += '。状态描述非买卖指令，资金归属不可唯一判定。'
    return head


def report(symbols='', days=20, do_store=False):
    """`etf_flows.py` 的完整输出。symbols 为空 = 默认宽基篮子。"""
    days = max(5, min(60, int(days)))
    warnings = []
    if symbols:
        codes = [c.strip() for c in symbols.split(',') if c.strip()]
        pairs = [(c, '自定义') for c in codes]
    else:
        pairs = [(c, name) for name, codes in BASKETS for c in codes]

    store = series.EtfShares()
    items, store_rows = [], []
    for code, basket in pairs:
        item, row = build_item(code, basket, days, store, warnings)
        if item:
            items.append(item)
        if row:
            store_rows.append(row)

    if not items:
        return {'ok': False, 'error': 'ALL_SYMBOLS_FAILED',
                'message': '全部 ETF 抓取失败', 'warnings': warnings}

    baskets = [] if symbols else basket_totals(items)

    stored = None
    if do_store and store_rows:
        try:
            stored = store.upsert(store_rows)
        except Exception as exc:  # noqa: BLE001 - 入库失败不影响本次读数
            warnings.append('etf-store-failed(%s)' % str(exc)[:80])

    if all(x.get('shareHistDays', 0) == 0 for x in items):
        warnings.append('etf-db-coldstart：份额日序列从本次起积累，次个交易日起给日更份额变化')

    return {
        'ok': True, 'schemaVersion': '1.0',
        'fetchedAt': datetime.datetime.now().astimezone().isoformat(timespec='seconds'),
        'source': SOURCE,
        'scope': SCOPE,
        'asOf': items[0].get('tradeDate'),
        'days': days,
        'stored': stored if do_store else None,
        'baskets': baskets,
        'summary': summarize(items, baskets),
        'items': items,
        'warnings': warnings,
    }
