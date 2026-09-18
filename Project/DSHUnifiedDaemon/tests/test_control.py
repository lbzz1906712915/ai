"""control 控制面测试：/help 结构（路由与 /openapi 契约一致）+ 设备繁忙开关。"""
import tempfile
import pathlib
import unittest
from unittest import mock

from unified_daemon import config, control


class ControlHelpTest(unittest.TestCase):
    def test_help_structure(self):
        help_data = control.control_help()
        self.assertTrue(help_data['ok'])
        self.assertEqual(help_data['service'], config.GATEWAY_NAME)
        self.assertEqual(help_data['version'], config.GATEWAY_VERSION)
        # 路由数量随契约新增同步维护（openapi.yaml 管理 path 当前 24 条、方法 25 个：
        # /api/v1/lowxi/stocks 一path两方法），具体路径一致性由下一条断言与
        # scripts/validate-contract.py 锁定。
        self.assertEqual(len(help_data['routes']), 25)
        self.assertEqual(len(help_data['services']), len(config.FIXED_SERVICES))
        self.assertIn('边界', help_data['conventions'])
        # 文件浏览必须出现在自述里：外部只能靠 /help 发现它
        routes = {r['path'] for r in help_data['routes']}
        self.assertIn('/api/v1/files', routes)
        self.assertIn('/api/v1/files/content', routes)
        # 改名与删除同样要在自述里可见，外部只能靠 /help 发现它们
        self.assertIn('/api/v1/files/rename', routes)
        self.assertIn('/api/v1/files/delete', routes)
        # 低吸自选三路由必须在自述里可见（守护 App 低吸页数据源）
        self.assertIn('/api/v1/lowxi/stocks', routes)
        self.assertIn('/api/v1/lowxi/stocks/{symbol}', routes)
        # 自动拉起总开关必须可被外部发现（守护 App 首页保活开关数据源）
        self.assertIn('/api/v1/services/auto-relaunch', routes)
        # 统一身份：faces 必须同时列出管理面与工具面
        self.assertEqual({f['id'] for f in help_data['faces']}, {'management', 'tools'})

    def test_help_matches_openapi_paths(self):
        try:
            import pathlib
            import yaml as _yaml
        except ImportError:
            self.skipTest('环境无 yaml 库，跳过契约一致性校验')
        project_root = pathlib.Path(__file__).resolve().parents[1]
        spec = _yaml.safe_load((project_root / 'openapi.yaml').read_text(encoding='utf-8'))
        api_paths = set(spec['paths'].keys())
        help_paths = {r['path'] for r in control.control_help()['routes']}
        # openapi 用 {id}/{operation} 占位，help 返回的就是该路径；应完全一致
        self.assertEqual(api_paths, help_paths)

    def test_service_control_ids_present(self):
        help_data = control.control_help()
        for service in help_data['services']:
            self.assertTrue(service['control_ids'], f"{service['id']} 缺少控制别名")


class DeviceBusyToggleTest(unittest.TestCase):
    """设备繁忙开关路由与 /status 设备卡（守护 App 首页数据源）。"""

    def setUp(self):
        import json
        import tempfile
        from unified_daemon import tools
        self._tmp = pathlib.Path(tempfile.mkdtemp())
        self._busy_file = self._tmp / 'device-busy.json'
        self._busy_file.write_text('{}', encoding='utf-8')
        self._patcher = mock.patch.object(tools, 'BUSY_FILE', self._busy_file)
        self._patcher.start()
        self.addCleanup(self._patcher.stop)
        self._json = json

    def _post_busy(self, key, body):
        """直接驱动 _handle_post 的开关分支：打桩 send_json 抓回包。"""
        h = control.Handler.__new__(control.Handler)
        h.path = f'/api/v1/devices/{key}/busy'
        h._body_cache = body
        h._device_denied = lambda: False
        captured = {}

        def fake_send(data, code=200):
            captured['data'] = data
            captured['code'] = code
        h.send_json = fake_send
        h._handle_post()
        return captured

    def test_toggle_marks_and_unmarks_tablet(self):
        cap = self._post_busy('tablet', {'busy': True})
        self.assertEqual(cap['code'], 200)
        self.assertTrue(cap['data']['ok'] and cap['data']['applied'])
        cards = {c['key']: c for c in cap['data']['devices']}
        self.assertTrue(cards['tablet']['busy'])
        self.assertFalse(cards['phone']['busy'])
        state = self._json.loads(self._busy_file.read_text(encoding='utf-8'))
        self.assertEqual(list(state), ['c43806ba'])  # tablet 折算成物理序列号入键

        cap = self._post_busy('tablet', {'busy': False})
        cards = {c['key']: c for c in cap['data']['devices']}
        self.assertFalse(cards['tablet']['busy'])

    def test_unknown_device_and_bad_body(self):
        cap = self._post_busy('watch', {'busy': True})
        self.assertEqual(cap['code'], 404)
        self.assertEqual(cap['data']['error'], 'unknown-device')
        cap = self._post_busy('phone', None)
        self.assertEqual(cap['code'], 400)
        cap = self._post_busy('phone', {'busy': 'yes'})
        self.assertEqual(cap['code'], 400)

    def test_snapshot_devices_self_and_busy(self):
        from unified_daemon import snapshot, tools
        tools.set_busy({'deviceSerial': 'phone', 'busy': True})
        token = config.DEVICE_TOKENS['phone']
        cards = snapshot.devices(token)
        by_key = {c['key']: c for c in cards}
        # self 按请求令牌比对（大小写不敏感），busy 按物理序列号比对
        self.assertTrue(by_key['phone']['self'] and by_key['phone']['busy'])
        self.assertFalse(by_key['tablet']['self'])
        self.assertEqual(by_key['tablet']['name'], 'Xiaomi Pad 7')
        self.assertEqual(by_key['phone']['deviceId'], token)
        self.assertEqual(snapshot.snapshot(token)['androidId'], token)


class AutoRelaunchToggleTest(unittest.TestCase):
    """自动拉起总开关：路由校验、落盘持久、开启时拒绝单服务 stop。"""

    def setUp(self):
        import json
        import tempfile
        from unified_daemon import proc, runtime
        self._tmp = pathlib.Path(tempfile.mkdtemp())
        self.proc, self.runtime, self._json = proc, runtime, json
        patchers = [
            mock.patch.object(proc, 'AUTO_RELAUNCH_FILE', self._tmp / 'auto-relaunch.json'),
            mock.patch.object(proc, '_spawn_unlocked', lambda name: None),
            mock.patch.object(runtime, 'MANUAL_STOP', set()),
            mock.patch.object(runtime, 'AUTO_RELAUNCH', True),
        ]
        for p in patchers:
            p.start()
            self.addCleanup(p.stop)

    def _post(self, path, body):
        h = control.Handler.__new__(control.Handler)
        h.path = path
        h._body_cache = body
        h._device_denied = lambda: False
        captured = {}
        h.send_json = lambda data, code=200: captured.update(data=data, code=code)
        h._handle_post()
        return captured

    def test_toggle_persists_and_resumes(self):
        cap = self._post('/api/v1/services/auto-relaunch', {'enabled': False})
        self.assertEqual(cap['code'], 200)
        self.assertFalse(cap['data']['autoRelaunch'])
        self.assertFalse(self.runtime.AUTO_RELAUNCH)
        self.assertEqual(self._json.loads((self._tmp / 'auto-relaunch.json').read_text())['enabled'], False)
        # 再开：状态恢复 True，未运行的托管服务被补拉起（_spawn_unlocked 已打桩）
        cap = self._post('/api/v1/services/auto-relaunch', {'enabled': True})
        self.assertTrue(cap['data']['autoRelaunch'] and self.runtime.AUTO_RELAUNCH)

    def test_bad_body_rejected(self):
        cap = self._post('/api/v1/services/auto-relaunch', {'enabled': 'yes'})
        self.assertEqual(cap['code'], 400)
        cap = self._post('/api/v1/services/auto-relaunch', None)
        self.assertEqual(cap['code'], 400)

    def test_stop_refused_while_enabled(self):
        cap = self._post('/api/v1/services/practice/stop', None)
        self.assertEqual(cap['code'], 409)
        self.assertEqual(cap['data']['error'], 'auto-relaunch-enabled')
        # 关掉总开关后 stop 不再被闸门拒绝（走到真实 stop_proc：无登记实例时返回 ok=False）
        self._post('/api/v1/services/auto-relaunch', {'enabled': False})
        cap = self._post('/api/v1/services/practice/stop', None)
        self.assertNotEqual(cap['data'].get('error'), 'auto-relaunch-enabled')


class LowxiStocksTest(unittest.TestCase):
    """低吸自选库与三路由（守护 App 低吸页：增删查走接口，库在守护侧 SQLite）。"""

    def setUp(self):
        import tempfile
        from unified_daemon import lowxi
        self._tmp = pathlib.Path(tempfile.mkdtemp())
        self._db = self._tmp / 'lowxi.db'
        self._patcher = mock.patch.object(lowxi, '_conn', None)
        self._patcher.start()
        self.addCleanup(self._patcher.stop)
        # 独立 LOWXI_DB_PATH：真连接指向临时库，测试间互不污染
        patch_db = mock.patch.object(config, 'LOWXI_DB_PATH', self._db)
        patch_db.start()
        self.addCleanup(patch_db.stop)
        # 允许清单也指到临时文件：写路由的设备闸门不依赖机器真实状态
        allow = self._tmp / 'allowlist'
        allow.write_text(config.DEVICE_TOKENS['phone'] + '\n', encoding='utf-8')
        patch_allow = mock.patch.object(config, 'DEVICE_ALLOWLIST', allow)
        patch_allow.start()
        self.addCleanup(patch_allow.stop)

    def _h(self, method, path, body=None):
        """驱动对应 handler 分支：打桩 send_json 抓回包，回环来源免设备校验。"""
        h = control.Handler.__new__(control.Handler)
        h.path = path
        h.command = method
        h._body_cache = body
        h.client_address = ('127.0.0.1', 0)
        h._device_denied = lambda params=None: False
        h.record_api_call = lambda: None
        h._req_in = {}
        h._target_port = None
        captured = {}

        def fake_send(data, code=200):
            captured['data'] = data
            captured['code'] = code
        h.send_json = fake_send
        # 允许清单内的设备头：写路由过闸（本机回环其实免校验，这里保真实路径）
        headers = {'X-Android-ID': config.DEVICE_TOKENS['phone']}
        h.headers = type('H', (), {'get': headers.get})()
        if method == 'POST':
            h._handle_post()
        elif method == 'DELETE':
            h._handle_delete()
        else:
            h._handle_get()
        return captured

    def test_add_list_remove_roundtrip(self):
        cap = self._h('POST', '/api/v1/lowxi/stocks', {'symbol': '600346'})
        self.assertEqual(cap['code'], 200)
        self.assertTrue(cap['data']['ok'])
        cap = self._h('POST', '/api/v1/lowxi/stocks', {'symbol': '300750'})
        stocks = cap['data']['stocks']
        self.assertEqual([s['symbol'] for s in stocks], ['600346', '300750'])  # 先加在前
        # 重复添加幂等，不报错不重复
        cap = self._h('POST', '/api/v1/lowxi/stocks', {'symbol': '600346'})
        self.assertTrue(cap['data']['ok'])
        self.assertEqual(len(cap['data']['stocks']), 2)
        # GET 列表
        cap = self._h('GET', '/api/v1/lowxi/stocks')
        self.assertEqual(len(cap['data']['stocks']), 2)
        # DELETE 删除并回删后列表；再删一次幂等成功、removed=false
        cap = self._h('DELETE', '/api/v1/lowxi/stocks/600346')
        self.assertTrue(cap['data']['removed'])
        self.assertEqual([s['symbol'] for s in cap['data']['stocks']], ['300750'])
        cap = self._h('DELETE', '/api/v1/lowxi/stocks/600346')
        self.assertFalse(cap['data']['removed'])

    def test_bad_symbol_rejected(self):
        cap = self._h('POST', '/api/v1/lowxi/stocks', {'symbol': 'sh600346'})
        self.assertEqual(cap['code'], 400)
        cap = self._h('POST', '/api/v1/lowxi/stocks', {'symbol': '60034'})
        self.assertEqual(cap['code'], 400)
        cap = self._h('POST', '/api/v1/lowxi/stocks', None)
        self.assertEqual(cap['code'], 400)
        # DELETE 路径只收 6 位数字，其他形状走 404 兜底
        cap = self._h('DELETE', '/api/v1/lowxi/stocks/abc')
        self.assertEqual(cap['code'], 404)


class ControlLogsAndOriginTest(unittest.TestCase):
    """日志路由 500 回归与来源自证三分支（2026-09-14 审计修复钉桩）。"""

    def _get(self, path):
        h = control.Handler.__new__(control.Handler)
        h.path = path
        h.command = 'GET'
        h.client_address = ('127.0.0.1', 0)
        h._device_denied = lambda params=None: False
        h.record_api_call = lambda: None
        h._req_in = {}
        h._target_port = None
        captured = {}

        def fake_send(data, code=200):
            captured['data'] = data
            captured['code'] = code
        h.send_json = fake_send
        h._handle_get()
        return captured

    def test_missing_service_log_file_is_200_not_nameerror(self):
        # 合法服务端口但日志文件未生成（首启/轮转后）：details 未初始化曾是 NameError→500
        ports = {s['port'] for s in config.FIXED_SERVICES.values()}
        port = next(p for p in ports
                    if p not in (config.HARNESS_TUNNEL_PORT, config.GOOSE_PORT))
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(config, 'API_LOGS', pathlib.Path(tmp)):
                cap = self._get(f'/api/v1/logs?port={port}&limit=5')
        self.assertEqual(cap['code'], 200)
        self.assertTrue(cap['data']['ok'])
        self.assertEqual(cap['data'].get('lines'), [])

    def test_request_origin_three_states(self):
        self.assertIsNone(control.request_origin({}))
        self.assertEqual(control.request_origin({'Origin': 'http://evil.example.com'}), '')
        self.assertEqual(control.request_origin({'Origin': 'null'}), '')
        for own in ('http://127.0.0.1:3080', 'http://localhost:8888',
                    'http://192.168.1.65:8888', 'http://8.137.213.214:16178'):
            self.assertEqual(control.request_origin({'Origin': own}), own)


if __name__ == '__main__':
    unittest.main()
