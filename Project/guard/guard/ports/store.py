"""键值缓存端口：一个 sqlite 文件，带 TTL。

历史上缓存是脚本目录下两份各自的 `.cache/`，文件名拼在代码里、过期时间写在常量里，
谁也不知道哪个目录能删。收成一个文件后：换机器只拷一个、清缓存只有一条命令、
过期时间由调用方每次显式给出（不再有"这个脚本缓存多久"要翻代码的问题）。
"""
import json
import pathlib
import sqlite3
import threading
import time
from contextlib import contextmanager

_SCHEMA = """
CREATE TABLE IF NOT EXISTS kv (
    ns       TEXT NOT NULL,
    key      TEXT NOT NULL,
    value    TEXT NOT NULL,
    saved_at REAL NOT NULL,
    PRIMARY KEY (ns, key)
)
"""


class Store:
    def __init__(self, path):
        self.path = pathlib.Path(path)
        self._ready = False
        self._lock = threading.Lock()

    # ---- 内部 ----

    def _connect(self):
        if not self._ready:
            with self._lock:
                if not self._ready:
                    self.path.parent.mkdir(parents=True, exist_ok=True)
                    with sqlite3.connect(self.path, timeout=5) as conn:
                        conn.execute('PRAGMA journal_mode=WAL')
                        conn.execute(_SCHEMA)
                    self._ready = True
        return sqlite3.connect(self.path, timeout=5)

    @contextmanager
    def _session(self):
        """一次事务：正常退出提交、抛错回滚，最后一定关连接。

        sqlite3 的连接当上下文管理器用只提交不关闭，长驻进程里会攒下文件句柄。
        """
        conn = self._connect()
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    # ---- 对外 ----

    def get(self, ns, key, ttl=None):
        """取一个值；没有、解不出来、或超过 ttl 秒都当没有。"""
        with self._session() as conn:
            row = conn.execute(
                'SELECT value, saved_at FROM kv WHERE ns = ? AND key = ?', (ns, key)).fetchone()
        if not row:
            return None
        value, saved_at = row
        if ttl is not None and time.time() - saved_at > ttl:
            return None
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            self.drop(ns, key)
            return None

    def put(self, ns, key, value):
        """写一个值。同一事务里覆盖，读到的永远是完整的一份，不会读到半截 JSON。"""
        payload = json.dumps(value, ensure_ascii=False)
        with self._session() as conn:
            conn.execute(
                'INSERT INTO kv (ns, key, value, saved_at) VALUES (?, ?, ?, ?) '
                'ON CONFLICT(ns, key) DO UPDATE SET value = excluded.value, '
                'saved_at = excluded.saved_at', (ns, key, payload, time.time()))

    def drop(self, ns, key=None):
        """删一条或一整类。返回删掉的行数。"""
        with self._session() as conn:
            if key is None:
                cur = conn.execute('DELETE FROM kv WHERE ns = ?', (ns,))
            else:
                cur = conn.execute('DELETE FROM kv WHERE ns = ? AND key = ?', (ns, key))
            return cur.rowcount


_default = None
_default_lock = threading.Lock()


def default_store():
    """进程内共享的缓存文件（路径来自配置，测试用 GUARD_STATE_DIR 隔离）。"""
    global _default
    if _default is None:
        with _default_lock:
            if _default is None:
                from guard import config
                _default = Store(config.CACHE_DB)
    return _default


def reset_default():
    """测试用：换状态目录后重新绑定。"""
    global _default
    with _default_lock:
        _default = None
