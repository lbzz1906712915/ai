# -*- coding: utf-8 -*-
"""额度页 b.ai 定向转发口（quota_relay）与 proxy 字段的契约测试。

这个转发口存在的意义就是「不再赌 Clash Verge 的局域网开关」，所以它的三条边界必须钉住：
目标只有 api.b.ai:443、蹭不到第二条隧道、上游不可用如实回 502（手机那一行才会是「未代理」而不是 0 元）。
"""
import pathlib
import socket
import sys
import threading
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from guard import config, quota_relay, snapshot  # noqa: E402


def _connect_line(host, port):
    return ('CONNECT %s:%d HTTP/1.1\r\nHost: %s:%d\r\n\r\n' % (host, port, host, port)).encode('latin-1')


def _status(head_bytes):
    return head_bytes.decode('latin-1', 'replace').split('\r\n', 1)[0]


class _FakeClash(object):
    """假的上游代理：按预设决定接受 CONNECT 还是拒绝，接受后把收到的字节前缀 Echo: 回吐。"""

    def __init__(self, accept=True):
        self.accept = accept
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(('127.0.0.1', 0))
        self.sock.listen(8)
        self.port = self.sock.getsockname()[1]
        self.stop = threading.Event()
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while not self.stop.is_set():
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            with conn:
                head = conn.recv(4096)
                if not self.accept or b'CONNECT' not in head:
                    conn.sendall(b'HTTP/1.1 400 Bad Request\r\n\r\n')
                    continue
                conn.sendall(b'HTTP/1.1 200 Connection established\r\n\r\n')
                try:
                    while True:
                        data = conn.recv(4096)
                        if not data:
                            break
                        conn.sendall(b'Echo:' + data)
                except OSError:
                    pass

    def close(self):
        self.stop.set()
        try:
            self.sock.close()
        except OSError:
            pass


class _Relay(object):
    """在临时回环端口上起一份真实转发口，指向上面的假代理。"""

    def __init__(self, clash_port):
        self.patch = [
            mock.patch.object(config, 'QUOTA_PROXY_PORT', clash_port),
            # 只打桩 QUOTA_PROXY_PORT 不够：转发口实际拨的是 proxy_egress_port()，
            # 它带 15 秒缓存，会把上一条用例的假代理端口（已关闭）缓存下来 → 502。
            # 直接把出口钉到本用例的假代理，隧道行为不依赖缓存时序。
            mock.patch.object(config, 'proxy_egress_port', lambda: clash_port),
            mock.patch.object(config, 'QUOTA_RELAY_MAX_BYTES', 8 * 1024 * 1024),
        ]
        for p in self.patch:
            p.start()
        self.server = quota_relay._Server(('127.0.0.1', 0), quota_relay._Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       kwargs={'poll_interval': 0.02}, daemon=True)
        self.thread.start()

    def dial(self, request):
        """发一条 CONNECT，回（首包, 连接）。不自动关：建好隧道后还要用它收发。"""
        s = socket.create_connection(('127.0.0.1', self.port), timeout=5)
        s.settimeout(5)
        s.sendall(request)
        return s.recv(4096), s

    def reject_status(self, request):
        head, conn = self.dial(request)
        conn.close()
        return _status(head)

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        for p in self.patch:
            p.stop()


class PureLogicTests(unittest.TestCase):
    def test_target_of_only_parses_connect(self):
        self.assertEqual(quota_relay.target_of('CONNECT api.b.ai:443 HTTP/1.1'), ('api.b.ai', 443))
        self.assertEqual(quota_relay.target_of('connect API.B.AI:443 HTTP/1.1'), ('api.b.ai', 443))
        for bad in ('GET /v1/balance HTTP/1.1', 'CONNECT api.b.ai HTTP/1.1',
                    'CONNECT api.b.ai:http HTTP/1.1', 'CONNECT :443 HTTP/1.1', ''):
            self.assertIsNone(quota_relay.target_of(bad), bad)

    def test_allowlist_is_one_host_one_port(self):
        self.assertTrue(quota_relay.allowed(('api.b.ai', 443)))
        for no in (('api.b.ai', 80), ('api.b.ai', 8443), ('evil.example', 443),
                   ('apib.ai.evil.com', 443), None):
            self.assertFalse(quota_relay.allowed(no), no)

    def test_allowlist_follows_configured_base(self):
        with mock.patch.object(config, 'BAI_API_BASE', 'https://bai.internal.example/v1'):
            self.assertTrue(quota_relay.allowed(('bai.internal.example', 443)))
            self.assertFalse(quota_relay.allowed(('api.b.ai', 443)))

    def test_no_proxy_leak_outside_the_allowlist(self):
        # 白名单以外一个都不许过，逐条点名：通用代理、明文口、本机自身端口
        for host, port in (('example.com', 443), ('tokenhub.cash', 443), ('127.0.0.1', 8888),
                           ('api.b.ai', 80), ('cdn.jsdelivr.net', 443)):
            self.assertFalse(quota_relay.allowed((host, port)), '%s:%s 不该放行' % (host, port))


class TunnelBehaviourTests(unittest.TestCase):
    def setUp(self):
        self.clash = _FakeClash()
        self.relay = _Relay(self.clash.port)

    def tearDown(self):
        self.relay.close()
        self.clash.close()

    def test_allowed_tunnel_carries_bytes_both_ways(self):
        head, conn = self.relay.dial(_connect_line('api.b.ai', 443))
        self.assertIn(' 200 ', _status(head))
        conn.sendall(b'{"q":1}')
        self.assertEqual(conn.recv(4096), b'Echo:{"q":1}')  # 原样搬运，不解析内容
        conn.close()

    def test_other_destinations_are_rejected(self):
        for host, port in (('evil.example', 443), ('api.b.ai', 80), ('127.0.0.1', 8888)):
            self.assertIn('403', self.relay.reject_status(_connect_line(host, port)),
                          '%s:%s 不该放行' % (host, port))

    def test_non_connect_is_rejected(self):
        self.assertIn('403', self.relay.reject_status(b'GET http://api.b.ai/v1/balance HTTP/1.1\r\n\r\n'))

    def test_dead_upstream_reports_502_not_silence(self):
        self.clash.close()  # 上游没了：必须让手机看到明确失败，才能标「未代理」而不是 0 元
        self.assertIn('502', self.relay.reject_status(_connect_line('api.b.ai', 443)))

    def test_quota_rejects_extra_tunnels(self):
        with mock.patch.object(quota_relay, '_slots', threading.Semaphore(0)):
            self.assertIn('503', self.relay.reject_status(_connect_line('api.b.ai', 443)))

    def test_byte_cap_cuts_a_runaway_tunnel(self):
        with mock.patch.object(config, 'QUOTA_RELAY_MAX_BYTES', 8):
            head, conn = self.relay.dial(_connect_line('api.b.ai', 443))
            self.assertIn(' 200 ', _status(head))
            conn.sendall(b'x' * 4096)
            self.assertEqual(conn.recv(4096), b'')  # 超上限直接断，不继续当出口
            conn.close()


class ProxyFieldTests(unittest.TestCase):
    """credentials 里 proxy 字段的取向：优先守护转发口，探不到才退回 Clash 局域网端口。"""

    def test_prefers_daemon_relay(self):
        with mock.patch.object(snapshot, 'lan_address', return_value='192.168.1.65'), \
                mock.patch.object(snapshot, '_tcp_open',
                                  side_effect=lambda _h, p: p == config.QUOTA_RELAY_PORT):
            out = snapshot.quota_proxy()
        self.assertEqual(out, {'host': '192.168.1.65', 'port': config.QUOTA_RELAY_PORT,
                               'open': True, 'via': 'relay'})

    def test_falls_back_to_clash_when_relay_absent(self):
        with mock.patch.object(snapshot, 'lan_address', return_value='192.168.1.65'), \
                mock.patch.object(snapshot, '_tcp_open',
                                  side_effect=lambda _h, p: p == config.QUOTA_PROXY_PORT):
            out = snapshot.quota_proxy()
        self.assertEqual(out['via'], 'clash')
        self.assertEqual(out['port'], config.QUOTA_PROXY_PORT)
        self.assertTrue(out['open'])

    def test_closed_both_means_not_open(self):
        with mock.patch.object(snapshot, 'lan_address', return_value='192.168.1.65'), \
                mock.patch.object(snapshot, '_tcp_open', return_value=False):
            out = snapshot.quota_proxy()
        self.assertFalse(out['open'])
        self.assertEqual(out['via'], 'clash')

    def test_no_lan_address_ships_closed_placeholder(self):
        with mock.patch.object(snapshot, 'lan_address', return_value=''):
            out = snapshot.quota_proxy()
        self.assertEqual(out, {'host': '', 'port': config.QUOTA_PROXY_PORT, 'open': False, 'via': ''})


if __name__ == '__main__':
    unittest.main()
