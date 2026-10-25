"""低吸自选股（常驻观察池）持久存储：守护 App「低吸」页的增删查真相源。

- 存储：SQLite 单表（~/.guard/lowxi.db，GUARD_LOWXI_DB_PATH 可覆写），表 watch：
  symbol（6 位代码，主键）+ added_at（ISO 时间）。进程内单连接 + 锁，够用且零依赖。
- 只存代码不存行情：行情/分析永远是查询时实时抓（/v1/market kind=quote/bottom），
  库里没有过期快照可撒谎。
- 接口（管理面 /api/v1/lowxi/*）：GET stocks 列表、POST stocks 增加、
  DELETE stocks/{symbol} 删除；写操作限允许清单设备（与文件操作同一闸门）。
"""
import re
import sqlite3
import threading
from datetime import datetime, timezone

from . import config

SYMBOL_RE = re.compile(r'^[0-9]{6}$')
_lock = threading.Lock()
_conn = None


def _db():
    """进程内单连接；建表幂等。"""
    global _conn
    if _conn is None:
        config.LOWXI_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        _conn = sqlite3.connect(str(config.LOWXI_DB_PATH), check_same_thread=False)
        _conn.execute('CREATE TABLE IF NOT EXISTS watch ('
                      'symbol TEXT PRIMARY KEY, added_at TEXT NOT NULL)')
        _conn.commit()
    return _conn


def _now():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds')


def list_stocks():
    """自选列表，先加的在前。"""
    with _lock:
        rows = _db().execute(
            'SELECT symbol, added_at FROM watch ORDER BY rowid').fetchall()
    return [{'symbol': s, 'addedAt': t} for s, t in rows]


def add_stock(symbol):
    """加自选：只收 6 位数字代码，重复添加幂等。返回 (ok, message, list)。"""
    sym = (symbol or '').strip()
    if not SYMBOL_RE.fullmatch(sym):
        return False, '股票代码必须是 6 位数字，收到: %s' % (sym or '空'), list_stocks()
    with _lock:
        _db().execute('INSERT OR IGNORE INTO watch (symbol, added_at) VALUES (?, ?)',
                      (sym, _now()))
        _db().commit()
    return True, '已加入自选', list_stocks()


def remove_stock(symbol):
    """删自选：不存在也算删成功（幂等）。返回 (removed, list)。"""
    sym = (symbol or '').strip()
    if not SYMBOL_RE.fullmatch(sym):
        return False, list_stocks()
    with _lock:
        cur = _db().execute('DELETE FROM watch WHERE symbol = ?', (sym,))
        _db().commit()
    return cur.rowcount > 0, list_stocks()
