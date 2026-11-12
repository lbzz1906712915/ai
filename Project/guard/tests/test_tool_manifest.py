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
        # 2026-11-06 余额入口退役（首页原生余额卡承担），'balance' 不再是清单条目。
        # 2026-11-09 TTS 与股票从 h5 插件改出宫格：TTS 进核心坞（core），股票单独成卡（homeCard）。
        grid = [t for t in tool_manifest.tools()
                if not t.get('group') and not t.get('homeStrip') and not t.get('core') and not t.get('homeCard')]
        # 宫格里只剩扩展工具（h5 插件）：核心功能与首页卡片条目都不占宫格
        self.assertEqual([t['id'] for t in grid], ['finger', 'gaze', 'gomoku', 'chess', 'zombie'])
        for t in grid:
            self.assertTrue(t.get('h5'), f'{t["id"]} 排在扩展区但没有 h5 入口')

    def test_core_dock_rows_and_home_cards(self):
        # 2026-11-09 用户定（当日三改）：模型退坞与「余额」一组（上模型下余额，homeStrip 只当宫格排除位）；
        # 接口文档与股票都不进坞，改成首页独立卡片（homeCard + box）。
        core = [t for t in tool_manifest.tools() if t.get('core')]
        # 2026-11-12 TTS 从 App 摘掉（改成 AI 侧接口 /v1/tts/*），核心坞只剩文件与定时任务
        self.assertEqual([t['id'] for t in core], ['files', 'schedule'])
        row1 = [t['id'] for t in core if t.get('dockRow', 1) == 1]
        self.assertEqual(row1, ['files', 'schedule'])
        # 模型：homeStrip 保留（不进宫格），去 core（不进坞）
        quota = next(t for t in tool_manifest.tools() if t['id'] == 'quota')
        self.assertFalse(quota.get('core'), '模型已退坞')
        self.assertTrue(quota.get('homeStrip'), '模型不进宫格')
        # 首页两张独立卡：股票行情卡（数据源 GET /api/v1/stocks/quotes）
        # 与接口文档卡（数据源 GET /api/v1/api/top，近 7 天调用 Top3）
        cards = [t for t in tool_manifest.tools() if t.get('homeCard')]
        self.assertEqual([t['id'] for t in cards], ['api_docs', 'stocks'])
        by_box = {t['box']: t for t in cards}
        self.assertEqual(set(by_box), {'quotes', 'api_top'})
        for box in ('quotes', 'api_top'):
            self.assertFalse(by_box[box].get('core'), f'{box} 卡已移出核心坞')
            self.assertTrue(by_box[box].get('client'), f'{box} 卡要点开有去处')
        # TTS 2026-11-12 已整体摘出 App（改 AI 侧接口 /v1/tts/*），清单里不应再有入口
        self.assertNotIn('tts', [t['id'] for t in tool_manifest.tools()])
        # 股票不再是 h5 插件
        stocks = next(t for t in tool_manifest.tools() if t['id'] == 'stocks')
        self.assertFalse(stocks.get('h5'), 'stocks 不应再是 h5 插件')
        # 行情卡要有行情代码
        for t in tool_manifest.tools():
            if t.get('group') == 'stocks':
                self.assertTrue(t.get('symbol'), f'{t["id"]} 缺 symbol，行情卡取不到价')

    def test_h5_plugins_exist_on_disk(self):
        # 清单里登记的每个 h5 插件目录必须有 index.html，否则 App 打开就是 404
        import pathlib
        from guard import config
        for t in tool_manifest.tools():
            h5 = t.get('h5')
            if h5 and not t.get('core'):
                # core=true 的条目（TTS/股票）页面本体不在 h5 目录，是 App 原生页/守护接口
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
