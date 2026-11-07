"""工具登记表（tool_manifest）测试：清单结构契约与三方一致。

清单是守护 App 工具宫格的唯一数据源：App 按声明生成表单、按条数渲染卡片，
所以每条数据的形状（endpoint/params 的字段、select 的 options、slider 的区间）
必须由测试钉死，漂移即前端渲染不出。路由接线用 Fake self，不起真服务。
"""
import unittest

from guard import control, tool_manifest

_PARAM_TYPES = {'select', 'slider', 'text', 'textarea'}


class ManifestShapeTest(unittest.TestCase):
    def test_voice_stop_not_listed_as_app_tool(self):
        self.assertNotIn('voice_stop', {t['id'] for t in tool_manifest.tools()})

    def test_every_entry_has_identity(self):
        for t in tool_manifest.tools():
            for key in ('id', 'name', 'description'):
                self.assertTrue(t.get(key), f'{t.get("id")} 缺 {key}')

    def test_entry_executes_somewhere(self):
        # 每条要么可执行（endpoint），要么有入口：App 原生页（client）、H5 插件（h5），
        # 或是分组页的数据条目（group，由对应分组页渲染，本身不进宫格）
        for t in tool_manifest.tools():
            self.assertTrue(t.get('endpoint') or t.get('client') or t.get('h5') or t.get('group'),
                            f'{t["id"]} 既无 endpoint/client/h5 也无 group')

    def test_grid_order_resident_first(self):
        # 宫格顺序即清单顺序：常驻功能（原生页）在前，之后才是 H5 扩展功能。
        # 带 homeStrip 的入口（模型）固定在首页 Mac 指标下方，不属于宫格。
        grid = [t for t in tool_manifest.tools()
                if not t.get('group') and not t.get('homeStrip')]
        self.assertEqual([t['id'] for t in grid[:4]], ['files', 'balance', 'api_docs', 'schedule'])
        for t in grid[4:]:
            self.assertTrue(t.get('h5'), f'{t["id"]} 排在扩展区但没有 h5 入口')

    def test_core_dock_lists_balance_after_model(self):
        # 2026-11-05 用户定：余额从模型页拆出来，单独成核心坞一格；模型仍在坞里且居前。
        core = [t['id'] for t in tool_manifest.tools() if t.get('core')]
        self.assertEqual(core, ['files', 'quota', 'balance', 'api_docs', 'schedule'])

    def test_h5_plugins_exist_on_disk(self):
        # 清单里登记的每个 h5 插件目录必须有 index.html，否则 App 打开就是 404
        import pathlib
        from guard import config
        for t in tool_manifest.tools():
            h5 = t.get('h5')
            if h5:
                page = pathlib.Path(config.H5_ROOT) / h5 / 'index.html'
                self.assertTrue(page.is_file(), f'{t["id"]} 的 H5 页面不存在：{page}')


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
