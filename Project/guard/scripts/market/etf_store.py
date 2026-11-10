#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ETF 份额日线快照库（SQLite）。

只存提炼字段（每只 ETF 每天一行：最新披露总份额/收盘/成交额），不存页面原文。
被两处使用：
- etf_flows.py --store：写入当日快照（同 trade_date 覆盖）；
- 定时任务（schedule.py 登记的 etf 任务，工作日 15:36）：自动积累份额日级序列。
库位置：项目 data/etf.db（GUARD_ETF_DB 可改），WAL 模式，与 sentiment.db 同引擎同纪律。
"""
import datetime
import os
import pathlib
import sqlite3

DB_PATH = os.environ.get('GUARD_ETF_DB') or None


def _path():
    if DB_PATH:
        return DB_PATH
    return pathlib.Path(__file__).resolve().parents[2] / 'data' / 'etf.db'


def connect():
    conn = sqlite3.connect(str(_path()), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA journal_mode=WAL')
    # 表不存在也要问出「零天」而不是炸掉：建表幂等，只读路径同样安全。
    init(conn)
    return conn


def init(conn):
    conn.executescript('''
    CREATE TABLE IF NOT EXISTS share_daily (
        trade_date TEXT NOT NULL,              -- YYYYMMDD，取上游日K最新交易日，不用本机钟
        code       TEXT NOT NULL,              -- 6 位 ETF 代码
        name       TEXT,
        shares     REAL,                       -- 最新披露总份额（份，push2 f84）
        close      REAL,                       -- 当日收盘（元/份）
        amount     REAL,                       -- 当日成交额（元）
        created_at TEXT NOT NULL,
        PRIMARY KEY (trade_date, code)
    );
    ''')
    conn.commit()


def upsert(rows):
    """rows: [{trade_date, code, name, shares, close, amount}]，同键覆盖。"""
    conn = connect()
    now = datetime.datetime.now().strftime('%Y-%m-%dT%H:%M:%S')
    try:
        conn.executemany(
            'INSERT OR REPLACE INTO share_daily (trade_date, code, name, shares, close, amount, created_at)'
            ' VALUES (?, ?, ?, ?, ?, ?, ?)',
            [(r['trade_date'], r['code'], r.get('name'), r.get('shares'),
              r.get('close'), r.get('amount'), now) for r in rows])
        conn.commit()
        return len(rows)
    finally:
        conn.close()


def history(code, before_date=None, limit=8):
    """该 ETF 的份额历史（倒序）。before_date=YYYYMMDD 时排除该日及以后（算「上一披露日」用）。"""
    conn = connect()
    try:
        if before_date:
            cur = conn.execute(
                'SELECT trade_date, shares, close FROM share_daily'
                ' WHERE code=? AND trade_date<? ORDER BY trade_date DESC LIMIT ?',
                (code, before_date, limit))
        else:
            cur = conn.execute(
                'SELECT trade_date, shares, close FROM share_daily'
                ' WHERE code=? ORDER BY trade_date DESC LIMIT ?', (code, limit))
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def days_count():
    conn = connect()
    try:
        return conn.execute('SELECT COUNT(DISTINCT trade_date) AS n FROM share_daily').fetchone()['n']
    finally:
        conn.close()


if __name__ == '__main__':
    import json
    print(json.dumps({'db': str(_path()), 'days': days_count()}, ensure_ascii=False))
