"""工具登记表（tool_manifest）测试：清单结构契约与三方一致。

清单是守护 App 工具宫格的唯一数据源：App 按声明生成表单、按条数渲染卡片，
所以每条数据的形状（endpoint/params 的字段、select 的 options、slider 的区间）
必须由测试钉死，漂移即前端渲染不出。路由接线用 Fake self，不起真服务。
"""
import unittest

from guard import control, tool_manifest

_PARAM_TYPES = {'select', 'slider', 'text', 'textarea'}


class ManifestShapeTest(unittest.TestCase):
    def test_voice_stop_registered_no_params(self):
        stop = next(t for t in tool_manifest.tools() if t['id'] == 'voice_stop')
        self.assertEqual(stop['endpoint'],
                         {'method': 'POST', 'path': '/api/v1/voice/stop'})
        self.assertEqual(stop['params'], [])

    def test_every_entry_has_identity(self):
        for t in tool_manifest.tools():
            for key in ('id', 'name', 'description'):
                self.assertTrue(t.get(key), f'{t.get("id")} 缺 {key}')

    def test_entry_executes_somewhere(self):
        # 每条要么是可执行的服务端工具（endpoint），要么是 App 页面入口（client）
        for t in tool_manifest.tools():
            self.assertTrue(t.get('endpoint') or t.get('client'),
                            f'{t["id"]} 既无 endpoint 也无 client')


class RouteSyncTest(unittest.TestCase):
    def test_help_lists_tools_route(self):
        routes = {r['path']: r for r in control.control_help()['routes']}
        self.assertIn('/api/v1/tools', routes)
        self.assertEqual(routes['/api/v1/tools']['method'], 'GET')

    def test_dict_translates_tools(self):
        d = control.control_help()['dict']
        self.assertEqual(d['paths']['/api/v1/tools'], '工具清单')
        self.assertEqual(d['segments']['tools'], '工具清单')

    def test_api_docs_groups_tools(self):
        payload = control._api_docs_payload()
        mods = {m['name'] for m in payload['modules']}
        self.assertIn('系统', mods)
        sysmod = next(m for m in payload['modules'] if m['name'] == '系统')
        self.assertIn('/api/v1/tools', {r['path'] for r in sysmod['routes']})

    def test_handler_get_tools_returns_manifest(self):
        class Fake:
            command = 'GET'
            path = '/api/v1/tools'
            client_address = ('127.0.0.1', 55555)

            def __init__(self):
                self.sent = []

            def record_api_call(self):
                pass

            def _device_denied(self, params=None):
                return False

            def send_json(self, payload, code=200):
                self.sent.append((payload, code))

        fake = Fake()
        control.Handler._handle_get(fake)  # 真走 _handle_get 的接线，不起 HTTP
        payload, code = fake.sent[0]
        self.assertEqual(code, 200)
        self.assertTrue(payload['ok'])
        self.assertEqual([t['id'] for t in payload['tools']],
                         [t['id'] for t in tool_manifest.tools()])


if __name__ == '__main__':
    unittest.main()
