"""隧道逐接口开关：默认放行表、模板匹配、落盘与不可关的入口。"""
import json
import pathlib
import tempfile
import unittest
from unittest import mock

from guard import config, tunnel_access


class TunnelAccessTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.file = pathlib.Path(self._tmp.name) / 'tunnel-routes.json'
        patcher = mock.patch.object(config, 'TUNNEL_ACCESS_FILE', self.file)
        patcher.start()
        self.addCleanup(patcher.stop)
        tunnel_access._CACHE.update({'stamp': None, 'allowed': None})

    def test_defaults_follow_client_traffic(self):
        # 手机真的会调的：会话列表、文件、听写
        self.assertTrue(tunnel_access.allowed('GET', '/api/v1/bridge/sessions'))
        self.assertTrue(tunnel_access.allowed('GET', '/api/v1/bridge/session'))
        self.assertTrue(tunnel_access.allowed('POST', '/api/v1/asr/dictate'))
        self.assertTrue(tunnel_access.allowed('GET', '/api/v1/files'))
        # 跨机写记忆默认关：外部电脑直接调会破坏记忆结构，改成它总结、本机写
        self.assertFalse(tunnel_access.allowed('POST', '/v1/memory/write'))
        # 只在电脑上用的：构建、密钥、重启、运行时修复、行情抓取
        self.assertFalse(tunnel_access.allowed('POST', '/v1/android/build'))
        self.assertFalse(tunnel_access.allowed('GET', '/v1/secret/llm'))
        self.assertFalse(tunnel_access.allowed('POST', '/api/restart'))
        self.assertFalse(tunnel_access.allowed('POST', '/api/v1/repair/run'))
        self.assertFalse(tunnel_access.allowed('GET', '/v1/market'))

    def test_default_routes_are_all_registered(self):
        registry = tunnel_access._registry_keys()
        self.assertEqual(sorted(tunnel_access.DEFAULT_ON - registry), [])
        self.assertLessEqual(tunnel_access.ALWAYS_ON, tunnel_access.DEFAULT_ON)

    def test_parameterized_routes_match_real_paths(self):
        self.assertTrue(tunnel_access.allowed('GET', '/api/v1/units/abc123'))
        self.assertTrue(tunnel_access.allowed('POST', '/api/v1/units/abc/actions/start'))
        self.assertFalse(tunnel_access.allowed('POST', '/api/v1/units/abc/actions'))

    def test_always_on_cannot_be_locked_out(self):
        self.assertTrue(tunnel_access.allowed('GET', '/api/v1/api-docs'))
        self.assertTrue(tunnel_access.allowed('POST', '/api/v1/tunnel/route'))
        self.assertTrue(tunnel_access.locked('GET', '/api/v1/discovery'))
        with self.assertRaises(ValueError):
            tunnel_access.set_route('POST', '/api/v1/tunnel/route', False)

    def test_toggle_persists_whole_table(self):
        state = tunnel_access.set_route('GET', '/api/v1/bridge/sessions', False)
        self.assertFalse(state['tunnel'])
        self.assertFalse(tunnel_access.allowed('GET', '/api/v1/bridge/sessions'))
        saved = json.loads(self.file.read_text(encoding='utf-8'))
        self.assertIn('GET /api/v1/snapshot', saved['allowed'])
        self.assertNotIn('GET /api/v1/bridge/sessions', saved['allowed'])
        # 换个缓存状态重新读盘，结果仍以文件为准
        tunnel_access._CACHE.update({'stamp': None, 'allowed': None})
        self.assertFalse(tunnel_access.allowed('GET', '/api/v1/bridge/sessions'))
        self.assertTrue(tunnel_access.allowed('GET', '/api/v1/snapshot'))

    def test_empty_file_means_nothing_on_except_always(self):
        self.file.write_text(json.dumps({'allowed': []}), encoding='utf-8')
        tunnel_access._CACHE.update({'stamp': None, 'allowed': None})
        self.assertFalse(tunnel_access.allowed('GET', '/api/v1/files'))
        self.assertTrue(tunnel_access.allowed('GET', '/api/v1/api-docs'))

    def test_unknown_route_rejected(self):
        with self.assertRaises(ValueError):
            tunnel_access.set_route('GET', '/v1/not-a-route', True)


if __name__ == '__main__':
    unittest.main()
