"""A 股板块情绪面：资金流 + 市场宽度 + 涨跌停池 + 板块吧讨论原料 + 滚动历史分位。

口径（旧 `sentiment_fetch.py` 原样搬，一个字没改）：
- 资金流：主力净额 f62、散户=中单 f78 + 小单 f84、成交额 f6、涨跌幅 f3（`fltt=2` 仍需 fnum 兜底，
  上游部分字段仍给字符串）；
- 成交额占比/主力占比/散户占比的分母是两市成交额，不是板块自身成交额；
- 打分是"滚动历史分位"（0-100），历史不足 5 个交易日时给 null 并在 warnings 说明，
  不拿"样本不足"算出来的分位冒充信号；
- 讨论类维度（发帖/浏览/焦虑/韭菜讨论度）只从股吧列表页拿，抓不到只记 `guba-partial`，不补 0；
- 输出只有状态描述，不含买卖结论。

样本库读写走 `guard/ports/series.py` 的 `SentimentSamples`（data/sentiment.db）。
"""
import datetime
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from guard.ports import guba as guba_port
from guard.ports import series
from guard.ports.quotes import eastmoney

SOURCE = 'eastmoney push2/push2delay/push2ex + guba'
SCOPE = 'A 股板块情绪面（行业+概念板块资金流、市场宽度、板块吧讨论原料）'
MIN_HISTORY = 5
POOL_LOOKBACK_DAYS = 8
GUBA_WORKERS = 8
BACKFILL_WORKERS = 6

NEG_WORDS = ('完蛋', '完了', '崩了', '崩盘', '跑路', '割肉', '割了', '慌', '亏', '被套', '深套',
             '跳水', '腰斩', '跌停', '销户', '清仓', '麻了', '绝望', '凉凉', '玩完', '骗炮', '接盘')


def fnum(v):
    """上游 `fltt=2` 时部分字段仍是字符串（'1,234.5' 这种带千分位），统一转 float。"""
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace(',', ''))
    except (TypeError, ValueError):
        return None


def upstream_empty(message):
    """上游没数据时给的信封（与脚本层原口径一致：这是设计好的响应，不是崩溃）。"""
    return {'ok': False, 'errorCode': 'UPSTREAM_EMPTY', 'message': message,
            'status': 502, 'retryable': True}


def board_entry(raw, kind, market_turnover):
    """单板块 → 资金流字段。分母是两市成交额（全市场），不是板块成交额。"""
    amount = fnum(raw.get('f6')) or 0.0
    main_net = fnum(raw.get('f62')) or 0.0
    retail_net = (fnum(raw.get('f78')) or 0.0) + (fnum(raw.get('f84')) or 0.0)
    return {
        'code': raw.get('f12'), 'name': raw.get('f14'),
        'kind': 'industry' if kind == '2' else 'concept',
        'pctChg': fnum(raw.get('f3')), 'turnover': amount,
        'turnoverShare': round(amount / market_turnover, 6) if market_turnover else None,
        'mainNet': main_net,
        'mainNetShare': round(main_net / amount, 4) if amount else None,
        'retailNet': retail_net,
        'retailNetShare': round(retail_net / amount, 4) if amount else None,
    }


def guba_aggregate(rows):
    """帖子行 → 当日讨论维度。取"帖子里出现最多的日期"，避免跨日混算。"""
    if not rows:
        return None
    dates = Counter(r['date'] for r in rows)
    trade_date = dates.most_common(1)[0][0]
    today = [r for r in rows if r['date'] == trade_date]
    if not today:
        return None
    neg = sum(1 for r in today if any(w in r['title'] for w in NEG_WORDS))
    replies = sum(r['reply'] for r in today)
    reads = sum(r['read'] for r in today)
    return {
        'tradeDate': trade_date,
        'postsToday': len(today),
        'totalReplies': replies,
        'totalReads': reads,
        'negTitleRatio': round(neg / len(today), 3),
        'replyShare': round(replies / (replies + reads), 4) if (replies + reads) else 0.0,
        'sample': [{'title': r['title'][:40], 'read': r['read'], 'reply': r['reply']}
                   for r in today[:3]],
    }


def raw_dims(board):
    """单个板块的七个原料维度（与样本库 load_history 的维度名一一对应）。"""
    dims = {}
    if board.get('mainNetShare') is not None:
        dims['backfill'] = board['mainNetShare']          # 回补力度原料：主力净流入强度
        dims['crowd'] = board['turnoverShare'] or 0       # 拥挤度原料：成交额占比
        dims['retailNet'] = board['retailNetShare'] or 0  # 散户流向原料
    g = board.get('guba')
    if g:
        dims['heat'] = g['postsToday'] + g['totalReplies']     # 讨论热度原料
        dims['spread'] = g['totalReads']                       # 传播广度原料
        dims['anxiety'] = g['negTitleRatio']                   # 焦虑指数原料
        dims['leekTalk'] = g['replyShare'] * g['postsToday']   # 韭菜讨论度原料（评论占比×声量）
    return dims


def pct(values, x):
    """x 在 values 里的分位 ×100；样本不足 MIN_HISTORY 个给 None，不算"半成品分位"。"""
    if len(values) < MIN_HISTORY:
        return None
    below = sum(1 for v in values if v <= x)
    return round(100.0 * below / len(values), 1)


def fetch_pool(pool):
    """涨停('ZT')/跌停('DT') 家数：从今天逐日回退，直到上游给出数据。

    返回的是上游回的实际交易日（`qdate`）——周末请求会拿到上一交易日的池子。
    """
    day = datetime.date.today()
    for _ in range(POOL_LOOKBACK_DAYS):
        ds = day.strftime('%Y%m%d')
        count, qdate = eastmoney.pool_count(pool, ds)
        if count is not None:
            return count, qdate
        day -= datetime.timedelta(days=1)
    return None, None


def _breadth_sums(diff):
    up = int(sum(fnum(d.get('f104')) or 0 for d in diff))
    down = int(sum(fnum(d.get('f105')) or 0 for d in diff))
    flat = int(sum(fnum(d.get('f106')) or 0 for d in diff))
    turnover = sum(fnum(d.get('f6')) or 0 for d in diff)
    return up, down, flat, turnover


def _attach_guba(boards, boards_filter):
    """并发抓股吧讨论维度。默认只抓行业板块吧（概念吧噪声大，口径一直是行业）。"""
    targets = [b for b in boards
               if (boards_filter is None and b['kind'] == 'industry')
               or (boards_filter is not None and b['code'] in boards_filter)]
    if not targets:
        return {'boards': 0, 'failed': 0}, Counter()

    failed, dates = 0, Counter()
    meta = {'boards': 0}

    def _agg(board):
        return board, guba_aggregate(guba_port.board_posts(board['code']))

    with ThreadPoolExecutor(max_workers=GUBA_WORKERS) as pool:
        for board, agg in pool.map(_agg, targets):
            if agg is None:
                failed += 1
                continue
            board['guba'] = agg
            dates[agg['tradeDate']] += 1
            meta['boards'] += 1
    meta['failed'] = failed
    return meta, dates


def report(guba=False, store=False, boards_filter=None):
    """一次情绪面快照（`/v1/market?kind=sentiment` 的执行体）。"""
    industries = eastmoney.board_flows('2')
    concepts = eastmoney.board_flows('3')
    if not industries:
        return upstream_empty('板块资金流上游未返回数据')

    up, down, flat, turnover = _breadth_sums(eastmoney.breadth())
    if not turnover:
        return upstream_empty('市场宽度上游未返回数据')

    limit_up, zt_date = fetch_pool('ZT')
    limit_down, _ = fetch_pool('DT')

    boards = ([board_entry(d, '2', turnover) for d in industries]
              + [board_entry(d, '3', turnover) for d in concepts])

    guba_meta, guba_dates = {'boards': 0}, Counter()
    if guba:
        guba_meta, guba_dates = _attach_guba(boards, boards_filter)

    trade_day = zt_date or (guba_dates.most_common(1)[0][0] if guba_dates else None)
    market = {'up': up, 'down': down, 'flat': flat, 'turnover': turnover,
              'limitUp': limit_up, 'limitDown': limit_down,
              'upRatio': round(up / (up + down), 4) if (up + down) else None}

    samples = series.SentimentSamples()
    stored, store_err = False, None
    if store and trade_day:
        try:
            samples.save_snapshot(trade_day, market, boards, guba_meta if guba else None)
            stored = True
        except Exception as exc:  # noqa: BLE001 - 样本库故障不打断接口返回
            store_err = str(exc)

    history = samples.load_history(exclude_date=trade_day)
    prior_days = samples.count_days(exclude_date=trade_day)

    warnings = []
    if store_err:
        warnings.append(f'sentiment-store-failed: 样本写入失败 {store_err}')
    if prior_days < MIN_HISTORY:
        warnings.append(f'sentiment-history-building: 历史分位需至少 {MIN_HISTORY} 个既往交易日，'
                        f'当前 {prior_days} 天，每个工作日 03:30 定时任务自动积累（也可 --store 手动补）')

    for board in boards:
        dims = raw_dims(board)
        if not dims:
            continue
        past = [h['boards'].get(board['code'], {}) for h in history]
        board['proxy'] = {
            dim: pct([p[dim] for p in past if isinstance(p.get(dim), (int, float))], val)
            for dim, val in dims.items()}

    if guba and guba_meta.get('failed'):
        warnings.append(f'guba-partial: {guba_meta["failed"]} 个板块吧列表页抓取失败，'
                        '对应板块缺讨论维度原料')
    if trade_day and guba_dates:
        # 股吧列表页日期是 MM-DD，补年份后与资金流快照日比对
        guba_date = guba_dates.most_common(1)[0][0]
        guba_norm = trade_day[:4] + guba_date.replace('-', '')
        if trade_day != guba_norm:
            warnings.append(f'date-mismatch: 资金流快照日 {trade_day} 与股吧最新帖日 {guba_norm} 不一致')

    return {
        'ok': True,
        'fetchedAt': time.strftime('%Y-%m-%dT%H:%M:%S+08:00'),
        'source': SOURCE,
        'scope': SCOPE,
        'tradeDate': trade_day,
        'market': market,
        'gubaMeta': guba_meta if guba else {'guba': False, 'hint': '加 guba=true 抓取板块吧讨论原料'},
        'historyDays': samples.count_days(),
        'stored': stored,
        'warnings': warnings,
        'boards': boards,
    }


def backfill(days=60):
    """回填历史资金流：`fflow/daykline` 有每个板块每天的主力/中单/小单净额与占比。

    讨论类维度（发帖/浏览/焦虑）与成交额占比历史上游不给，无法回填，只能从今日起积累。
    `failed` 记的是"一条日K都没拿到的板块数"——旧实现这里恒为 0（判空分支写错了），
    现在如实计数，方便一眼看出上游是不是挂了。
    """
    store = series.SentimentSamples()

    def parse_rows(code, name, kind, klines):
        # daykline 固定列：0日期 1主力 2中单 3小单 4大单 5特大单 6-10对应占比（%）
        out = []
        for line in klines:
            p = line.split(',')
            if len(p) < 11:
                continue
            try:
                out.append((p[0].replace('-', ''), code, name, kind, None,
                            fnum(p[1]), fnum(p[6]) / 100,
                            (fnum(p[2]) or 0) + (fnum(p[3]) or 0),
                            ((fnum(p[7]) or 0) + (fnum(p[8]) or 0)) / 100))
            except (TypeError, ValueError, IndexError):
                continue
        return out

    def fetch_board(item):
        board, kind = item
        klines = eastmoney.board_flow_history(board['f12'], days)
        return parse_rows(board['f12'], board['f14'], kind, klines)

    pairs = ([(d, 'industry') for d in eastmoney.board_flows('2')]
             + [(d, 'concept') for d in eastmoney.board_flows('3')])
    board_rows, failed = [], 0
    with ThreadPoolExecutor(max_workers=BACKFILL_WORKERS) as pool:
        for rows in pool.map(fetch_board, pairs):
            if rows:
                board_rows += rows
            else:
                failed += 1
    dates = sorted({r[0] for r in board_rows})

    def pool_counts(ds):
        zt, _ = eastmoney.pool_count('ZT', ds)
        dt, _ = eastmoney.pool_count('DT', ds)
        return ds, zt, dt

    if dates:
        with ThreadPoolExecutor(max_workers=BACKFILL_WORKERS) as pool:
            for ds, zt, dt in pool.map(pool_counts, dates):
                store.upsert_snapshot_day(ds, zt, dt)
    store.upsert_fund_flow_history(board_rows)
    return {'ok': True, 'boards': len(pairs), 'rows': len(board_rows), 'days': len(dates),
            'failed': failed, 'from': dates[0] if dates else None,
            'to': dates[-1] if dates else None}
