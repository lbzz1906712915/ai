"""上游连接池与连接阶段重试的契约测试（upstream）。

要守的三条：
- 归还的连接会被复用，池里躺太久或已断的不会再发出去；
- 只在「请求还没发出」时重试：连接建不起来重试，复用的旧连接一上来就报错换新重发；
- 新连接上请求发出后再失败不重试（上游可能已计费），原样抛给调用方。
"""
import http.client
import unittest

from guard import upstream


class _FakeSock:
    def __init__(self, alive=True):
        self._fd = 1 if alive else -1

    def fileno(self):
        return self._fd


class _FakeResp:
    def __init__(self, will_close=False):
        self.will_close = will_close


class _FakeConn:
    """够用的假连接：request 可按剧本抛错，close 记账。"""

    def __init__(self, script=(), sock=True):
        self._script = list(script)
        self.sock = _FakeSock(sock) if sock else None
        self.closed = False
        self.requests = 0

    def request(self, method, path, body=None, headers=None):
        self.requests += 1
        if self._script:
            exc = self._script.pop(0)
            if exc:
                raise exc

    def getresponse(self):
        return _FakeResp()

    def close(self):
        self.closed = True


class ConnPoolTest(unittest.TestCase):
    def test_fresh_connection_is_retried_then_raised(self):
        tries = []

        def connect():
            tries.append(1)
            if len(tries) < 3:
                raise OSError('refused')
            return _FakeConn()

        pool = upstream.ConnPool(connect)
        conn, reused = pool.acquire()
        self.assertFalse(reused)
        self.assertEqual(len(tries), 3)

    def test_idle_connection_is_reused(self):
        made = []

        def connect():
            made.append(_FakeConn())
            return made[-1]

        pool = upstream.ConnPool(connect)
        conn, _ = pool.acquire()
        pool.release(conn)
        again, reused = pool.acquire()
        self.assertTrue(reused)
        self.assertIs(again, conn)
        self.assertEqual(len(made), 1)

    def test_expired_or_dead_connection_is_dropped(self):
        pool = upstream.ConnPool(lambda: _FakeConn(), idle_ttl=0.0)
        conn, _ = pool.acquire()
        pool.release(conn)
        _again, reused = pool.acquire()
        self.assertFalse(reused)
        self.assertTrue(conn.closed)

    def test_will_close_response_is_not_returned(self):
        pool = upstream.ConnPool(lambda: _FakeConn())
        conn, _ = pool.acquire()
        pool.release(conn, _FakeResp(will_close=True))
        self.assertTrue(conn.closed)

    def test_release_caps_idle_size(self):
        pool = upstream.ConnPool(lambda: _FakeConn(), max_idle=1)
        first, _ = pool.acquire()
        second, _ = pool.acquire()
        pool.release(first)
        pool.release(second)
        self.assertTrue(first.closed or second.closed)


class RequestRetryTest(unittest.TestCase):
    def test_stale_reused_connection_retries_once_on_fresh(self):
        stale = _FakeConn(script=[OSError('broken pipe')])
        fresh = _FakeConn()
        pool = upstream.ConnPool(lambda: fresh)
        with pool._lock:
            pool._idle.append((stale, 1e18))  # 还没过期的旧连接
        conn, resp = upstream.request(pool, 'POST', '/v1/x', b'{}', {})
        self.assertIs(conn, fresh)
        self.assertTrue(stale.closed)

    def test_failure_on_fresh_connection_is_not_retried(self):
        attempts = []

        def connect():
            conn = _FakeConn(script=[OSError('mid-stream')])
            attempts.append(conn)
            return conn

        pool = upstream.ConnPool(connect)
        with self.assertRaises(OSError):
            upstream.request(pool, 'POST', '/v1/x', b'{}', {})
        self.assertEqual(len(attempts), 1)

    def test_http_exception_on_reused_connection_retries(self):
        stale = _FakeConn(script=[http.client.BadStatusLine('x')])
        fresh = _FakeConn()
        pool = upstream.ConnPool(lambda: fresh)
        with pool._lock:
            pool._idle.append((stale, 1e18))
        conn, _resp = upstream.request(pool, 'GET', '/v1/x', None, {})
        self.assertIs(conn, fresh)


if __name__ == '__main__':
    unittest.main()
