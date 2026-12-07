"""TokenHub 定向转发口的契约测试（tokenhub_proxy）。

要点：
- 上游请求行/请求体原样透传，Host 归一到 api.tokenhub.market；
- Authorization 等客户端头原样透传（key 由 opencode 侧给，转发口不接管凭据）；
- 出口按候选表挑：健康的那台入选并记住，探测失败就换下一台，全挂回落系统 DNS；
- 证书校验不降级：SNI/校验域名始终是 api.tokenhub.market。

上游用本机 mock server 顶替；出口选择单独测，不碰真网络。
"""
import http.client
import http.server
import json
import socket
import threading
import unittest
import urllib.error
import urllib.request
from unittest import mock

from guard import config, tokenhub_proxy


def _free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
    s.close()
    return port


class _MockUpstream(http.server.BaseHTTPRequestHandler):
    captured = {}

    def log_message(self, *a):  # noqa: A003
        pass

    def do_POST(self):  # noqa: N802
        body = self.rfile.read(int(self.headers.get('Content-Length') or 0))
        _MockUpstream.captured = {
            'path': self.path,
            'host': self.headers.get('Host'),
            'auth': self.headers.get('Authorization'),
            'body': body.decode('utf-8', 'replace'),
        }
        raw = json.dumps({'ok': True, 'path': self.path}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class TokenHubProxyTest(unittest.TestCase):
    def setUp(self):
        self.upstream_port = _free_port()
        self.upstream = http.server.ThreadingHTTPServer(('127.0.0.1', self.upstream_port), _MockUpstream)
        threading.Thread(target=self.upstream.serve_forever, daemon=True).start()
        self.proxy_port = _free_port()
        tokenhub_proxy._pin[0], tokenhub_proxy._pin[1] = None, 0.0

    def tearDown(self):
        tokenhub_proxy.stop()
        self.upstream.shutdown()
        self.upstream.server_close()

    def _start_proxy(self):
        def fake_conn():
            return http.client.HTTPConnection('127.0.0.1', self.upstream_port, timeout=5)

        for patcher in (mock.patch.object(tokenhub_proxy, '_upstream_conn', fake_conn),
                        mock.patch.object(config, 'TOKENHUB_PROXY_PORT', self.proxy_port)):
            patcher.start()
            self.addCleanup(patcher.stop)
        tokenhub_proxy._SERVER = None
        self.assertIsNotNone(tokenhub_proxy.start())

    def _post(self, path='/v1/chat/completions'):
        data = json.dumps({'model': 'MiniMax-M4', 'messages': []}).encode()
        req = urllib.request.Request(
            f'http://127.0.0.1:{self.proxy_port}{path}', data=data,
            headers={'Content-Type': 'application/json', 'Authorization': 'Bearer mk_test'})
        return urllib.request.urlopen(req, timeout=5)

    def test_forwards_path_body_and_auth(self):
        self._start_proxy()
        with self._post() as resp:
            self.assertEqual(json.load(resp)['ok'], True)
        cap = _MockUpstream.captured
        self.assertEqual(cap['path'], '/v1/chat/completions')
        self.assertEqual(cap['host'], 'api.tokenhub.market')
        self.assertEqual(cap['auth'], 'Bearer mk_test')   # key 由调用方给，不接管
        self.assertIn('MiniMax-M4', cap['body'])

    def test_picks_healthy_candidate_and_remembers_it(self):
        calls = []

        def probe(ip):
            calls.append(ip)
            return ip == '82.157.103.235'

        with mock.patch.object(tokenhub_proxy, '_probe', probe), \
                mock.patch.object(tokenhub_proxy, '_PIN_TTL', 300):
            first = tokenhub_proxy._pick_ip()
            second = tokenhub_proxy._pick_ip()
        self.assertEqual(first, '82.157.103.235')
        self.assertEqual(second, '82.157.103.235')
        self.assertEqual(calls, ['82.157.103.235'])   # 命中后不再重复体检

    def test_all_candidates_dead_falls_back_to_system_dns(self):
        with mock.patch.object(tokenhub_proxy, '_probe', lambda ip: False):
            self.assertIsNone(tokenhub_proxy._pick_ip())

    def test_pin_expires_and_reprobes(self):
        with mock.patch.object(tokenhub_proxy, '_probe', lambda ip: True), \
                mock.patch.object(tokenhub_proxy, '_PIN_TTL', 0):
            tokenhub_proxy._pick_ip()
            tokenhub_proxy._pick_ip()
        self.assertEqual(tokenhub_proxy._pin[0], '82.157.103.235')

    def test_oversized_body_rejected(self):
        self._start_proxy()
        with mock.patch.object(tokenhub_proxy, '_MAX_BODY', 0):
            req = urllib.request.Request(
                f'http://127.0.0.1:{self.proxy_port}/v1/chat/completions', data=b'x',
                headers={'Content-Type': 'application/json'})
            try:
                urllib.request.urlopen(req, timeout=5)
            except urllib.error.HTTPError as exc:
                self.assertEqual(exc.code, 413)
            else:
                self.fail('超过上限应 413')


if __name__ == '__main__':
    unittest.main()
