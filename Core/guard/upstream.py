"""上游连接池与连接阶段重试（bai_proxy / tokenhub_proxy 共用）。

为什么需要：两个转发口原来每次请求都新建一条到上游的 TLS 连接（b.ai 还要先过本机
代理的 CONNECT 隧道），用完就关。一次模型调用要握手两三次，Clash 一抖就是一次 502；
连接建好不复用，握手开销也白付。

两条规矩，都是为了不重复计费：
1. 只在「请求还没发出去」时重试——连接建立失败，或复用的旧连接在发请求时立刻报错。
   新连接上请求已发出再失败不重试（上游可能已经收到并计费）。
2. 归还连接前必须把响应读完；上游要关（will_close）或读的过程中断了就直接丢弃。
"""
import http.client
import threading
import time

# 空闲连接最多留多久：太久没用可能被中间设备悄悄掐掉，复用了反而要多一次失败
IDLE_TTL = 30.0
MAX_IDLE = 4
# 连接阶段失败后的重试次数与间隔（此时请求还没发出，重试是安全的）
CONNECT_TRIES = 3
RETRY_PAUSE = 0.5


def _alive(conn):
    sock = getattr(conn, 'sock', None)
    if sock is None:
        return False
    try:
        return sock.fileno() != -1
    except (OSError, ValueError):
        return False


def _close(conn):
    try:
        conn.close()
    except (OSError, http.client.HTTPException):
        pass


class ConnPool:
    """单一上游的空闲连接池：acquire 取一条还活着的，没有就现建；release 读完归还。"""

    def __init__(self, connect, idle_ttl=IDLE_TTL, max_idle=MAX_IDLE):
        self._connect = connect
        self._ttl = idle_ttl
        self._max_idle = max_idle
        self._idle = []                      # [(conn, 归还时刻)]
        self._lock = threading.Lock()

    def _fresh(self):
        """新建连接：连接阶段失败可以安全重试（请求一个字节都没发）。"""
        last = None
        for attempt in range(CONNECT_TRIES):
            try:
                return self._connect()
            except OSError as exc:
                last = exc
                if attempt + 1 < CONNECT_TRIES:
                    time.sleep(RETRY_PAUSE)
        raise last

    def acquire(self):
        """返回 (conn, reused)。reused=True 表示这条是池里躺过的旧连接。"""
        now = time.time()
        with self._lock:
            while self._idle:
                conn, at = self._idle.pop()
                if now - at < self._ttl and _alive(conn):
                    return conn, True
                _close(conn)
        return self._fresh(), False

    def release(self, conn, resp=None):
        """响应读完且上游没要求关连接才归还，否则丢弃。"""
        if resp is not None and (resp.will_close or not _alive(conn)):
            _close(conn)
            return
        with self._lock:
            if len(self._idle) >= self._max_idle:
                _close(conn)
                return
            self._idle.append((conn, time.time()))

    def drop(self, conn):
        _close(conn)

    def clear(self):
        with self._lock:
            idle, self._idle = self._idle, []
        for conn, _at in idle:
            _close(conn)


def request(pool, method, path, body, headers):
    """发请求并拿到响应，返回 (conn, resp)。

    重试只发生在「请求还没发出」的两处：连接建立失败、复用的旧连接一上来就报错。
    新连接上请求发出后再失败不重试，交给调用方按原样报错。"""
    conn, reused = pool.acquire()
    try:
        conn.request(method, path, body=body, headers=headers)
        return conn, conn.getresponse()
    except (OSError, http.client.HTTPException):
        pool.drop(conn)
        if not reused:
            raise
        # 旧连接早被掐断了：换一条新的重发（这条请求上游没收到）
        conn = pool._fresh()                 # noqa: SLF001 — 同模块内的受控入口
        try:
            conn.request(method, path, body=body, headers=headers)
            return conn, conn.getresponse()
        except (OSError, http.client.HTTPException):
            pool.drop(conn)
            raise
