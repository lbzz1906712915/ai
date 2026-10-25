#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""情绪面/资金面抓取（GET /v1/market?kind=sentiment 的执行体）。

数据源对应"韭菜指数"反推公式的原料层（见 ai/memory/leek-index-methodology.md）：
- push2.eastmoney.com clist：行业+概念板块资金流（主力净额 f62、中单 f78、小单 f84、成交额 f6、涨跌幅 f3）
- push2delay.eastmoney.com ulist：沪深涨跌家数（f104/f105/f106）+ 指数成交额（两市总额代理）
- push2ex.eastmoney.com：涨停池/跌停池数量
- guba.eastmoney.com 板块吧列表页：帖子 浏览(read)/评论(reply)/标题/时间（讨论、传播、焦虑、韭菜讨论度的原料）

约定：
- stdout 只输出一行 UTF-8 JSON；成功 {"ok": true, ...}，失败 {"ok": false, errorCode, message, status, retryable}；
- 打分是"滚动历史分位"（0-100），历史不足 5 个交易日时分位为 null 并在 warnings 说明；
- 样本库是 SQLite（data/sentiment.db，见 sentiment_store.py），只存提炼字段；加 --store 才写入
  （同 trade_date 覆盖），定时任务（launchd com.deepseek.sentiment-snapshot，工作日 03:30）
  每日 --guba --store 自动积累；接口调用默认只读历史、不写样本，避免盘中半日数据混入。
"""
import json
import os
import pathlib
import re
import subprocess
import sys
import time
import urllib.parse
from collections import Counter

import sentiment_store

UA = ('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/124.0 Safari/537.36')
MIN_HISTORY = 5
NEG_WORDS = ('完蛋', '完了', '崩了', '崩盘', '跑路', '割肉', '割了', '慌', '亏', '被套', '深套',
             '跳水', '腰斩', '跌停', '销户', '清仓', '麻了', '绝望', '凉凉', '玩完', '骗炮', '接盘')


def fail(code, message, status=502, retryable=True):
    print(json.dumps({'ok': False, 'errorCode': code, 'message': message,
                      'status': status, 'retryable': retryable}, ensure_ascii=False))
    raise SystemExit(0)


def http(url, timeout=15, referer='https://quote.eastmoney.com/'):
    p = subprocess.run(['curl', '-LfsS', '-m', str(timeout), '-A', UA,
                        '-H', 'Referer: ' + referer, url], capture_output=True)
    return p.stdout.decode('utf-8', 'replace') if p.returncode == 0 else ''


def fetch_json(url, timeout=15, referer='https://quote.eastmoney.com/'):
    text = http(url, timeout, referer)
    if not text:
        return None
    try:
        return json.loads(text)
    except ValueError:
        return None


def fnum(v):
    """上游 fltt=2 时部分字段仍是字符串，统一转 float。"""
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace(',', ''))
    except (TypeError, ValueError):
        return None


HOSTS = ('https://push2delay.eastmoney.com', 'https://push2.eastmoney.com')
# fflow 历史日线：push2delay 是延迟镜像只回 1 天；完整历史只有 push2his（会风控断连），
# 失败时轮换下一个节点重试
HOSTS_FLOW_HIST = ('https://push2his.eastmoney.com', 'https://push2delay.eastmoney.com')


def fetch_boards(board_type):
    """board_type: '2' 行业 / '3' 概念。返回资金流列表。

    fs 过滤器空格用 '+' 编码（'%20' 会被端点忽略，返回全市场）；主用 push2delay（对连续请求宽容），
    push2 风控时会直接断连（curl 52）。
    """
    rows, pn = [], 1
    while pn <= 12:
        path = ('/api/qt/clist/get?pn=%d&pz=100&po=1&np=1&fltt=2&invt=2'
                '&fid=f62&fs=m:90+t:%d+f:!50&fields=f12,f14,f3,f6,f62,f66,f72,f78,f84') % (pn, board_type)
        data = None
        for host in HOSTS:
            data = (fetch_json(host + path) or {}).get('data') or {}
            if data.get('diff'):
                break
            time.sleep(0.3)
        diff = data.get('diff') or []
        rows += [d for d in diff if isinstance(d.get('f14'), str)]
        if len(rows) >= int(data.get('total') or 0) or not diff:
            break
        pn += 1
        time.sleep(0.15)
    return rows


def fetch_breadth():
    url = ('https://push2delay.eastmoney.com/api/qt/ulist.np/get?ut=bd1d9ddb04089700cf9c27f6f7426281'
           '&fltt=2&np=1&secids=1.000001,0.399001&fields=f12,f14,f104,f105,f106,f6')
    data = (fetch_json(url, referer='https://guba.eastmoney.com/') or {}).get('data') or {}
    diff = data.get('diff') or []
    up = int(sum(fnum(d.get('f104')) or 0 for d in diff))
    down = int(sum(fnum(d.get('f105')) or 0 for d in diff))
    flat = int(sum(fnum(d.get('f106')) or 0 for d in diff))
    turnover = sum(fnum(d.get('f6')) or 0 for d in diff)
    return up, down, flat, turnover


def _pool_count(pool, ds):
    """指定交易日的涨/跌停家数（单次请求，不回退）。"""
    url = ('https://push2ex.eastmoney.com/getTopic%sPool?ut=7eea3edcaed734bea9cbfc24409ed989'
           '&dpt=wz.ztzt&Pageindex=0&pagesize=1&sort=fbt%%3Aasc&date=%s') % (pool, ds)
    data = (fetch_json(url, referer='https://quote.eastmoney.com/center/') or {}).get('data') or {}
    if data.get('tc') is not None:
        return int(data['tc']), str(data.get('qdate') or ds)
    return None, None


def fetch_pool(pool, date_str=None):
    """pool: 'ZT' 涨停 / 'DT' 跌停；date_str 缺省时从今天逐日回退直到有数据。"""
    import datetime
    day = datetime.date.today()
    for _ in range(8):
        ds = day.strftime('%Y%m%d')
        count, qdate = _pool_count(pool, ds)
        if count is not None:
            # 用返回的 qdate（实际交易日），周末请求会拿到上一交易日的池子
            return count, qdate
        day -= datetime.timedelta(days=1)
    return None, None


ROW_RE = re.compile(
    r'<div class="read">([^<]*)</div></td><td><div class="reply">([^<]*)</div></td>'
    r'<td><div class="title"><a[^>]*href="([^"]*)"[^>]*>([^<]*)</a>'
    r'.{0,200}?<div class="update">([\d\-]+) (\d\d:\d\d)</div>', re.S)


def num(cell):
    cell = (cell or '').strip()
    if cell.endswith('万'):
        return int(float(cell[:-1]) * 10000)
    return int(float(cell or 0))


def fetch_guba(board_code):
    """板块吧列表页 → 帖子行 [{title,read,reply,date}]；解析失败返回 []。"""
    html = http(f'https://guba.eastmoney.com/list,{board_code}.html', referer='https://guba.eastmoney.com/')
    rows = []
    for m in ROW_RE.finditer(html):
        rows.append({'title': m.group(4).strip(), 'read': num(m.group(1)),
                     'reply': num(m.group(2)), 'date': m.group(5)})
    return rows


def guba_aggregate(board_code):
    rows = fetch_guba(board_code)
    if not rows:
        return None
    dates = Counter(r['date'] for r in rows)
    trade_date = dates.most_common(1)[0][0]
    today = [r for r in rows if r['date'] == trade_date]
    if not today:
        return None
    titles = ' '.join(r['title'] for r in today)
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


def pct(values, x):
    """x 在 values 里的分位 ×100；values 需至少 MIN_HISTORY 个。"""
    if len(values) < MIN_HISTORY:
        return None
    below = sum(1 for v in values if v <= x)
    return round(100.0 * below / len(values), 1)


def backfill(days):
    """回填历史资金流：push2his fflow/daykline 有每个板块每天的主力/中单/小单净额与占比。

    讨论类维度（发帖/浏览/焦虑）与成交额占比历史上游不给，无法回填，只能从今日起积累。
    """
    from concurrent.futures import ThreadPoolExecutor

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
            except (ValueError, IndexError):
                continue
        return out

    def fetch_board(item):
        b, kind = item
        path = ('/api/qt/stock/fflow/daykline/get?lmt=%d&klt=101&secid=90.%s'
                '&fields1=f1,f2,f3,f7&fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61') % (days, b['f12'])
        data = {}
        for host in HOSTS_FLOW_HIST:
            data = (fetch_json(host + path) or {}).get('data') or {}
            if data.get('klines'):
                break
            time.sleep(0.4)
        return parse_rows(b['f12'], b['f14'], kind, data.get('klines') or [])

    boards = [(d, 'industry') for d in fetch_boards(2)] + [(d, 'concept') for d in fetch_boards(3)]
    board_rows, failed = [], 0
    with ThreadPoolExecutor(max_workers=6) as pool:
        for rows in pool.map(fetch_board, boards):
            if rows is None:
                failed += 1
            elif rows:
                board_rows += rows
    dates = sorted({r[0] for r in board_rows})

    def pool_counts(ds):
        zt, _d = _pool_count('ZT', ds)
        dt, _ = _pool_count('DT', ds)
        return (ds, zt, dt)

    with ThreadPoolExecutor(max_workers=6) as pool:
        for ds, zt, dt in pool.map(pool_counts, dates):
            sentiment_store.upsert_snapshot_day(ds, zt, dt)
    sentiment_store.upsert_fund_flow_history(board_rows)
    return {'ok': True, 'boards': len(boards), 'rows': len(board_rows), 'days': len(dates),
            'failed': failed, 'from': dates[0] if dates else None,
            'to': dates[-1] if dates else None}


def main():
    if '--backfill' in sys.argv:
        days = 60
        if '--days' in sys.argv:
            days = max(1, min(120, int(sys.argv[sys.argv.index('--days') + 1])))
        print(json.dumps(backfill(days), ensure_ascii=False))
        return

    guba_on = '--guba' in sys.argv
    store_on = '--store' in sys.argv
    boards_filter = None
    if '--boards' in sys.argv:
        raw = sys.argv[sys.argv.index('--boards') + 1]
        boards_filter = [s.strip().upper() for s in raw.split(',') if s.strip()]

    industries = fetch_boards(2)
    concepts = fetch_boards(3)
    if not industries:
        fail('UPSTREAM_EMPTY', '板块资金流上游未返回数据')
    up, down, flat, turnover = fetch_breadth()
    if not turnover:
        fail('UPSTREAM_EMPTY', '市场宽度上游未返回数据')
    limit_up, zt_date = fetch_pool('ZT', None)
    limit_down, _ = fetch_pool('DT', None)

    def board_entry(d, kind):
        amount = fnum(d.get('f6')) or 0.0
        main_net = fnum(d.get('f62')) or 0.0
        retail_net = (fnum(d.get('f78')) or 0.0) + (fnum(d.get('f84')) or 0.0)
        pct_chg = fnum(d.get('f3'))
        return {
            'code': d.get('f12'), 'name': d.get('f14'), 'kind': 'industry' if kind == '2' else 'concept',
            'pctChg': pct_chg, 'turnover': amount,
            'turnoverShare': round(amount / turnover, 6) if turnover else None,
            'mainNet': main_net, 'mainNetShare': round(main_net / amount, 4) if amount else None,
            'retailNet': retail_net, 'retailNetShare': round(retail_net / amount, 4) if amount else None,
        }

    boards = [board_entry(d, '2') for d in industries] + [board_entry(d, '3') for d in concepts]

    guba_meta, guba_failed, guba_dates = {'boards': 0}, 0, Counter()
    if guba_on:
        from concurrent.futures import ThreadPoolExecutor
        targets = [b for b in boards
                   if (boards_filter is None and b['kind'] == 'industry')
                   or (boards_filter is not None and b['code'] in boards_filter)]

        def _agg(b):
            return b, guba_aggregate(b['code'])

        with ThreadPoolExecutor(max_workers=8) as pool:
            for b, agg in pool.map(_agg, targets):
                if agg is None:
                    guba_failed += 1
                    continue
                b['guba'] = agg
                guba_dates[agg['tradeDate']] += 1
                guba_meta['boards'] += 1
        guba_meta['failed'] = guba_failed

    # 历史分位：追加快照（同日覆盖），对 boards/guba 原始维度算分位
    def raw_dims(b):
        dims = {}
        if b.get('mainNetShare') is not None:
            dims['backfill'] = b['mainNetShare']          # 回补力度原料：主力净流入强度
            dims['crowd'] = b['turnoverShare'] or 0       # 拥挤度原料：成交额占比
            dims['retailNet'] = b['retailNetShare'] or 0  # 散户流向原料
        g = b.get('guba')
        if g:
            dims['heat'] = g['postsToday'] + g['totalReplies']  # 讨论热度原料
            dims['spread'] = g['totalReads']                    # 传播广度原料
            dims['anxiety'] = g['negTitleRatio']                # 焦虑指数原料
            dims['leekTalk'] = g['replyShare'] * g['postsToday']  # 韭菜讨论度原料（评论占比×声量）
        return dims

    trade_day = zt_date or (guba_dates.most_common(1)[0][0] if guba_dates else None)
    snapshot = {'date': trade_day,
                'market': {'up': up, 'down': down, 'flat': flat, 'turnover': turnover,
                           'limitUp': limit_up, 'limitDown': limit_down,
                           'upRatio': round(up / (up + down), 4) if (up + down) else None},
                'boards': {b['code']: raw_dims(b) for b in boards if raw_dims(b)}}

    # 样本库：--store 才写入（同 trade_date 覆盖）；分位打分读库里的既往交易日
    stored, store_err = False, None
    if store_on and trade_day:
        try:
            sentiment_store.save_snapshot(trade_day, snapshot['market'], boards,
                                          guba_meta if guba_on else None)
            stored = True
        except Exception as exc:  # 样本库故障不打断接口返回
            store_err = str(exc)
    history = sentiment_store.load_history(exclude_date=trade_day)
    prior_days = sentiment_store.count_days(exclude_date=trade_day)

    warnings = []
    if store_err:
        warnings.append(f'sentiment-store-failed: 样本写入失败 {store_err}')
    if prior_days < MIN_HISTORY:
        warnings.append(f'sentiment-history-building: 历史分位需至少 {MIN_HISTORY} 个既往交易日，'
                        f'当前 {prior_days} 天，每个工作日 03:30 定时任务自动积累（也可 --store 手动补）')
    for b in boards:
        past = [h['boards'].get(b['code'], {}) for h in history]
        dims = raw_dims(b)
        if not dims:
            continue
        proxy = {}
        for dim, val in dims.items():
            series = [p[dim] for p in past if isinstance(p.get(dim), (int, float))]
            proxy[dim] = pct(series, val)
        b['proxy'] = proxy
    if guba_on and guba_failed:
        warnings.append(f'guba-partial: {guba_failed} 个板块吧列表页抓取失败，对应板块缺讨论维度原料')
    if snapshot['date'] and guba_dates:
        # 股吧列表页日期是 MM-DD，补年份后与资金流快照日比对
        year = snapshot['date'][:4]
        guba_date = guba_dates.most_common(1)[0][0]
        guba_norm = year + guba_date.replace('-', '')
        if snapshot['date'] != guba_norm:
            warnings.append(f"date-mismatch: 资金流快照日 {snapshot['date']} 与股吧最新帖日 {guba_norm} 不一致")

    payload = {
        'ok': True,
        'fetchedAt': time.strftime('%Y-%m-%dT%H:%M:%S+08:00'),
        'source': 'eastmoney push2/push2delay/push2ex + guba',
        'scope': 'A 股板块情绪面（行业+概念板块资金流、市场宽度、板块吧讨论原料）',
        'tradeDate': snapshot['date'],
        'market': snapshot['market'],
        'gubaMeta': guba_meta if guba_on else {'guba': False, 'hint': '加 guba=true 抓取板块吧讨论原料'},
        'historyDays': sentiment_store.count_days(),
        'stored': stored,
        'warnings': warnings,
        'boards': boards,
    }
    print(json.dumps(payload, ensure_ascii=False))


if __name__ == '__main__':
    main()
