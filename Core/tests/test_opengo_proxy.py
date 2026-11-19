"""OpenCode Go 补头转发口的契约测试（opengo_proxy）。

要点：
- x-opencode-session 必须被注入（Go 网关 400 MissingSessionID 的根因）；
- Authorization 被 vault key 覆盖（TRAE 里随便填的占位 key 不能漏到上游）；
- 路径归一：/chat/completions 也归到 /v1/chat/completions（TRAE 基础地址/完整 URL 两种填法都命中）；
- 上游响应原样回传。

上游用本机 mock server 顶替：monkeypatch _upstream_conn；转发口起在另一个空闲端口。
"""
import http.client
import http.server
import json
import socket
import threading
import unittest
import urllib.request
from unittest import mock

from guard import config, opengo_proxy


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
        self.rfile.read(int(self.headers.get('Content-Length') or 0))
        _MockUpstream.captured = {
            'path': self.path,
            'session': self.headers.get('x-opencode-session'),
            'auth': self.headers.get('Authorization'),
            'ua': self.headers.get('User-Agent'),
        }
        raw = json.dumps({'ok': True, 'path': self.path}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class OpengoProxyTest(unittest.TestCase):
    def setUp(self):
        self.upstream_port = _free_port()
        self.upstream = http.server.ThreadingHTTPServer(('127.0.0.1', self.upstream_port), _MockUpstream)
        threading.Thread(target=self.upstream.serve_forever, daemon=True).start()
        self.proxy_port = _free_port()

    def tearDown(self):
        opengo_proxy.stop()
        self.upstream.shutdown()
        self.upstream.server_close()

    def _start_proxy(self, api_key='oc_sk_test'):
        """起新的真实转发口，但上游指向 mock（断言的是到达上游的头，不碰真网络）。

        打桩必须活到请求处理完：处理发生在 start() 返回之后，若只包在 with 里，
        _api_key() 会退回真实 vault（本机没配就是空）→ 每个请求都 503。
        """
        def fake_conn():
            return http.client.HTTPConnection('127.0.0.1', self.upstream_port, timeout=5)

        for patcher in (mock.patch.object(opengo_proxy, '_upstream_conn', fake_conn),
                        mock.patch.object(opengo_proxy, '_api_key', lambda: api_key),
                        mock.patch.object(config, 'OPENGO_PROXY_PORT', self.proxy_port)):
            patcher.start()
            self.addCleanup(patcher.stop)
        opengo_proxy._SERVER = None   # 确保每次测试起新实例
        srv = opengo_proxy.start()
        self.assertIsNotNone(srv)
        return srv

    def _post(self, path):
        data = json.dumps({'model': 'qwen3.8-flash', 'messages': []}).encode()
        req = urllib.request.Request(f'http://127.0.0.1:{self.proxy_port}{path}', data=data,
                                     headers={'Content-Type': 'application/json',
                                              'Authorization': 'Bearer placeholder'})
        return urllib.request.urlopen(req, timeout=5)

    def test_injects_session_and_auth_headers(self):
        self._start_proxy()
        with self._post('/v1/chat/completions') as resp:
            body = json.load(resp)
        cap = _MockUpstream.captured
        self.assertEqual(body['ok'], True)
        self.assertEqual(cap['path'], '/v1/chat/completions')
        self.assertEqual(cap['session'], opengo_proxy._SESSION_ID)
        self.assertEqual(cap['auth'], 'Bearer oc_sk_test')   # 占位密钥不得透传
        self.assertEqual(cap['ua'], opengo_proxy._USER_AGENT)

    def test_normalizes_base_path_without_v1(self):
        self._start_proxy()
        with self._post('/chat/completions'):   # TRAE 关"完整URL"自动拼的路径形态
            pass
        self.assertEqual(_MockUpstream.captured['path'], '/v1/chat/completions')

    def test_missing_vault_key_returns_503(self):
        # 只起一次口：同一个 proxy_port 起第二次会绑定失败（start() 回 None）。
        # 这里直接把 _api_key 打桩成空串，覆盖整个用例生命周期。
        self._start_proxy(api_key='')
        try:
            self._post('/v1/chat/completions')
        except urllib.error.HTTPError as exc:  # noqa: BLE001
            self.assertEqual(exc.code, 503)
        else:
            self.fail('vault 无 key 时应当 503')


if __name__ == '__main__':
    unittest.main()
