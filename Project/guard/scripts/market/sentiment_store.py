#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""情绪面样本库（SQLite）。

只存提炼后的字段（每个板块每天一行：资金流拆分 + 讨论聚合），不存帖子原文/HTML。
被两处使用：
- sentiment_fetch.py --store：写入当日快照（同 trade_date 覆盖）；
- 定时任务（launchd com.deepseek.sentiment-snapshot，工作日 03:30）：--guba --store 自动积累。
库位置：项目 data/sentiment.db（GUARD_SENTIMENT_DB 可改），WAL 模式，与 Practice 后台同引擎。
"""
import datetime
import os
import sqlite3

DB_PATH = os.environ.get('GUARD_SENTIMENT_DB') or None


def _path():
    if DB_PATH:
        return DB_PATH
    import pathlib
    return pathlib.Path(__file__).resolve().parents[2] / 'data' / 'sentiment.db'


def connect():
    conn = sqlite3.connect(str(_path()), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA journal_mode=WAL')
    conn.execute('PRAGMA foreign_keys=ON')
    # 库文件可能是全新的或被清空过：只读路径（load_history / count_days）也要问出「零天」，
    # 不能因为表不存在就炸。建表是幂等的，重复调用零成本。
    init(conn)
    return conn


def init(conn):
    conn.executescript('''
    CREATE TABLE IF NOT EXISTS snapshot (
        trade_date      TEXT PRIMARY KEY,          -- YYYYMMDD，来自涨跌停池 qdate
        created_at      TEXT NOT NULL,
        up INTEGER, down INTEGER, flat INTEGER,
        turnover REAL, limit_up INTEGER, limit_down INTEGER, up_ratio REAL,
        industry_boards INTEGER, concept_boards INTEGER,
        guba_boards INTEGER, guba_failed INTEGER
    );
    CREATE TABLE IF NOT EXISTS board_daily (
        trade_date TEXT NOT NULL REFERENCES snapshot(trade_date) ON DELETE CASCADE,
        code TEXT NOT NULL, name TEXT NOT NULL, kind TEXT NOT NULL,  -- industry|concept
        pct_chg REAL, turnover REAL, turnover_share REAL,
        main_net REAL, main_net_share REAL, retail_net REAL, retail_net_share REAL,
        posts INTEGER, replies INTEGER, reads INTEGER,
        neg_title_ratio REAL, reply_share REAL,
        PRIMARY KEY (trade_date, code)
    );
    CREATE INDEX IF NOT EXISTS idx_board_code ON board_daily(code);
    ''')
    conn.commit()


def save_snapshot(trade_date, market, boards, guba_meta):
    """trade_date: 'YYYYMMDD'；market: payload['market']；boards: payload['boards']；guba_meta 可 None。"""
    conn = connect()
    try:
        init(conn)
        now = datetime.datetime.now().isoformat(timespec='seconds')
        conn.execute('INSERT OR REPLACE INTO snapshot VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                     (trade_date, now,
                      market.get('up'), market.get('down'), market.get('flat'),
                      market.get('turnover'), market.get('limitUp'), market.get('limitDown'),
                      market.get('upRatio'),
                      sum(1 for b in boards if b['kind'] == 'industry'),
                      sum(1 for b in boards if b['kind'] == 'concept'),
                      (guba_meta or {}).get('boards'), (guba_meta or {}).get('failed')))
        conn.execute('DELETE FROM board_daily WHERE trade_date=?', (trade_date,))
        for b in boards:
            g = b.get('guba') or {}
            conn.execute('INSERT INTO board_daily VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                         (trade_date, b['code'], b['name'], b['kind'],
                          b.get('pctChg'), b.get('turnover'), b.get('turnoverShare'),
                          b.get('mainNet'), b.get('mainNetShare'),
                          b.get('retailNet'), b.get('retailNetShare'),
                          g.get('postsToday'), g.get('totalReplies'), g.get('totalReads'),
                          g.get('negTitleRatio'), g.get('replyShare')))
        conn.commit()
    finally:
        conn.close()


def load_history(exclude_date=None):
    """按日返回 [{"date": d, "boards": {code: {七个原料维度}}}]，供分位打分。

    维度口径与 sentiment_fetch.raw_dims 一致：
    backfill=主力净流入强度 crowd=成交额占比 retailNet=散户净流入强度
    heat=发帖+评论 spread=浏览 anxiety=负向标题占比 leekTalk=评论占比×发帖数
    """
    conn = connect()
    try:
        rows = conn.execute(
            'SELECT * FROM board_daily WHERE trade_date != ? ORDER BY trade_date', (exclude_date or '',)
        ).fetchall()
    finally:
        conn.close()
    days, order = {}, []
    for r in rows:
        d = r['trade_date']
        if d not in days:
            days[d] = {}
            order.append(d)
        dims = {}
        if r['main_net_share'] is not None:
            dims['backfill'] = r['main_net_share']
            dims['crowd'] = r['turnover_share'] or 0
            dims['retailNet'] = r['retail_net_share'] or 0
        if r['posts'] is not None:
            dims['heat'] = (r['posts'] or 0) + (r['replies'] or 0)
            dims['spread'] = r['reads'] or 0
            dims['anxiety'] = r['neg_title_ratio']
            dims['leekTalk'] = (r['reply_share'] or 0) * (r['posts'] or 0)
        if dims:
            days[d][r['code']] = dims
    return [{'date': d, 'boards': days[d]} for d in order]


def upsert_fund_flow_history(rows):
    """回填历史资金流：只更新资金类字段，绝不覆盖讨论类字段（posts/reads 等）。

    rows: (trade_date, code, name, kind, pct_chg, main_net, main_net_share,
           retail_net, retail_net_share)
    """
    conn = connect()
    try:
        init(conn)
        conn.executemany('''
            INSERT INTO board_daily (trade_date, code, name, kind, pct_chg,
                main_net, main_net_share, retail_net, retail_net_share)
            VALUES (?,?,?,?,?,?,?,?,?)
            ON CONFLICT(trade_date, code) DO UPDATE SET
                name=excluded.name, kind=excluded.kind, pct_chg=excluded.pct_chg,
                main_net=excluded.main_net, main_net_share=excluded.main_net_share,
                retail_net=excluded.retail_net, retail_net_share=excluded.retail_net_share
        ''', rows)
        conn.commit()
    finally:
        conn.close()


def upsert_snapshot_day(trade_date, limit_up=None, limit_down=None):
    """回填历史快照行：新日期插入（市场宽度未知列留空），已有日期只补涨跌停数。"""
    conn = connect()
    try:
        init(conn)
        conn.execute('''
            INSERT INTO snapshot (trade_date, created_at, limit_up, limit_down)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(trade_date) DO UPDATE SET
                limit_up=COALESCE(excluded.limit_up, limit_up),
                limit_down=COALESCE(excluded.limit_down, limit_down)
        ''', (trade_date, datetime.datetime.now().isoformat(timespec='seconds'),
              limit_up, limit_down))
        conn.commit()
    finally:
        conn.close()


def count_days(exclude_date=None):
    conn = connect()
    try:
        row = conn.execute('SELECT COUNT(*) n FROM snapshot WHERE trade_date != ?',
                           (exclude_date or '',)).fetchone()
        return row['n']
    finally:
        conn.close()
