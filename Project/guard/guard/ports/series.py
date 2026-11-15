"""日级序列库端口：ETF 份额日线（data/etf.db）与情绪面样本（data/sentiment.db）。

原来两份库各有一个 store 模块，连接、WAL、建表幂等这套骨架抄了两遍，改一处要记着改另一处；
现在骨架只留下面的 `_Series`，两份库只剩各自的表结构和读写语句。

库文件仍是两个（它们是两种完全不同的数据，合表只会把查询搅浑），
路径分别可用 `GUARD_ETF_DB` / `GUARD_SENTIMENT_DB` 覆盖——每次连接时读环境变量，
不是 import 时定死，测试里换临时目录才不用重启进程。
"""
import datetime
import os
import pathlib
import sqlite3

# guard/ports/series.py → parents[2] = Project/guard，与旧脚本目录下的相对位置一致。
DEFAULT_ROOT = pathlib.Path(__file__).resolve().parents[2]


class _Series:
    """两份库共用的骨架：路径解析、连接、建表。子类只给表结构和读写语句。"""

    env_key = ''
    filename = ''
    foreign_keys = False
    SCHEMA = ''

    def __init__(self, path=None):
        self._path = path

    @property
    def path(self):
        if self._path:
            return pathlib.Path(self._path)
        override = os.environ.get(self.env_key)
        if override:
            return pathlib.Path(override)
        return DEFAULT_ROOT / 'data' / self.filename

    def init(self, conn):
        conn.executescript(self.SCHEMA)
        conn.commit()

    def connect(self):
        conn = sqlite3.connect(str(self.path), timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA journal_mode=WAL')
        if self.foreign_keys:
            conn.execute('PRAGMA foreign_keys=ON')
        # 库文件可能是全新的或被清空过：只读路径同样要问出「零天」，不能因为表不存在就炸。
        # 建表是幂等的，重复调用零成本。
        self.init(conn)
        return conn


class EtfShares(_Series):
    """ETF 份额日线：每只 ETF 每天一行（最新披露总份额/收盘/成交额）。"""

    env_key = 'GUARD_ETF_DB'
    filename = 'etf.db'
    SCHEMA = '''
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
    '''

    def upsert(self, rows):
        """rows: [{trade_date, code, name, shares, close, amount}]，同键覆盖。"""
        conn = self.connect()
        now = datetime.datetime.now().strftime('%Y-%m-%dT%H:%M:%S')
        try:
            conn.executemany(
                'INSERT OR REPLACE INTO share_daily'
                ' (trade_date, code, name, shares, close, amount, created_at)'
                ' VALUES (?, ?, ?, ?, ?, ?, ?)',
                [(r['trade_date'], r['code'], r.get('name'), r.get('shares'),
                  r.get('close'), r.get('amount'), now) for r in rows])
            conn.commit()
            return len(rows)
        finally:
            conn.close()

    def history(self, code, before_date=None, limit=8):
        """该 ETF 的份额历史（倒序）。before_date=YYYYMMDD 时排除该日及以后（算「上一披露日」用）。"""
        conn = self.connect()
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

    def days_count(self):
        conn = self.connect()
        try:
            return conn.execute(
                'SELECT COUNT(DISTINCT trade_date) AS n FROM share_daily').fetchone()['n']
        finally:
            conn.close()


class SentimentSamples(_Series):
    """情绪面样本：每日市场宽度一行 + 每板块每天一行（资金流拆分 + 讨论聚合）。"""

    env_key = 'GUARD_SENTIMENT_DB'
    filename = 'sentiment.db'
    foreign_keys = True
    SCHEMA = '''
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
    '''

    def save_snapshot(self, trade_date, market, boards, guba_meta):
        """trade_date: 'YYYYMMDD'；market: payload['market']；boards: payload['boards']。"""
        conn = self.connect()
        try:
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

    def load_history(self, exclude_date=None):
        """按日返回 [{"date": d, "boards": {code: {七个原料维度}}}]，供分位打分。

        维度口径与 sentiment_fetch.raw_dims 一致：
        backfill=主力净流入强度 crowd=成交额占比 retailNet=散户净流入强度
        heat=发帖+评论 spread=浏览 anxiety=负向标题占比 leekTalk=评论占比×发帖数
        """
        conn = self.connect()
        try:
            rows = conn.execute(
                'SELECT * FROM board_daily WHERE trade_date != ? ORDER BY trade_date',
                (exclude_date or '',)).fetchall()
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

    def upsert_fund_flow_history(self, rows):
        """回填历史资金流：只更新资金类字段，绝不覆盖讨论类字段（posts/reads 等）。

        rows: (trade_date, code, name, kind, pct_chg, main_net, main_net_share,
               retail_net, retail_net_share)
        """
        conn = self.connect()
        try:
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

    def upsert_snapshot_day(self, trade_date, limit_up=None, limit_down=None):
        """回填历史快照行：新日期插入（市场宽度未知列留空），已有日期只补涨跌停数。"""
        conn = self.connect()
        try:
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

    def count_days(self, exclude_date=None):
        conn = self.connect()
        try:
            row = conn.execute('SELECT COUNT(*) n FROM snapshot WHERE trade_date != ?',
                               (exclude_date or '',)).fetchone()
            return row['n']
        finally:
            conn.close()
