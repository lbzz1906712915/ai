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
        # 路由数量随契约新增同步维护（openapi.yaml 管理 path 当前 31 条、方法 32 个：
        # /api/v1/lowxi/stocks 一 path 两方法；定时任务 2 条 GET + 5 条 POST），
        # 具体路径一致性由下一条断言与 scripts/validate-contract.py 锁定。
        # 2026-09-21 模型管理改为库为真相源：2 条 → 4 条（去掉拉上游目录的 sync），34 → 36。
        # 2026-09-22 b.ai 今日消耗加基线两条（GET 读基线 + POST 补锚），36 → 38。
        # 2026-10-07 静默播放（创作者任务自循环）加 4 条（status/start/stop/login），38 → 42；
        # 2026-10-07 加 1 条 /api/v1/loop/resolve（歌单/歌手/专辑链接解析），42 → 43。
        self.assertEqual(len(help_data['routes']), 43)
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

    def _fake_discovery(self, online=('tablet', 'phone')):
        """把实时发现打桩成指定的在线集合（传输名直接就是物理序列号），
        让"调试目标"判定不依赖真机是否插着、也不依赖 adb。"""
        from unified_daemon import tools
        keys = {str(k).lower() for k in online}

        def connected(key):
            key = str(key).lower()
            if key in keys:
                return [tools.DEVICE_ALIASES[key]]
            raise tools.ToolError('DEVICE_NOT_FOUND', f'设备未连接或未授权: {key}', 409)

        for p in (mock.patch.object(tools, 'connected_devices', side_effect=connected),
                  mock.patch.object(tools, '_physical_serial', side_effect=lambda t: t)):
            p.start()
            self.addCleanup(p.stop)

    def test_debug_target_is_the_unique_idle_online_device(self):
        """平板开关关（繁忙）时，调试目标唯一落在空闲在线的手机上。"""
        from unified_daemon import tools
        tools.set_busy({'deviceSerial': 'tablet', 'busy': True})
        self._fake_discovery()
        got = tools.debug_targets()
        by_key = {c['key']: c for c in got['devices']}
        self.assertTrue(by_key['tablet']['discovered'] and by_key['tablet']['busy'])
        self.assertFalse(by_key['tablet']['debuggable'])
        self.assertTrue(by_key['phone']['debuggable'])
        self.assertTrue(got['debugTarget']['usable'])
        self.assertEqual(got['debugTarget']['key'], 'phone')
        self.assertEqual(got['debugTarget']['serial'], tools.DEVICE_ALIASES['phone'])

    def test_debug_target_withheld_when_ambiguous_or_busy_or_offline(self):
        """给不出唯一目标时不许猜：两台都空闲 / 都繁忙 / 一台不在线，都要 usable=false 带原因。"""
        from unified_daemon import tools
        self._fake_discovery()
        got = tools.debug_targets()
        self.assertFalse(got['debugTarget']['usable'])
        self.assertIn('多台', got['debugTarget']['reason'])

    def test_debug_target_withheld_when_all_busy(self):
        from unified_daemon import tools
        tools.set_busy({'deviceSerial': 'tablet', 'busy': True})
        tools.set_busy({'deviceSerial': 'phone', 'busy': True})
        self._fake_discovery()
        got = tools.debug_targets()
        self.assertFalse(got['debugTarget']['usable'])
        self.assertIn('繁忙', got['debugTarget']['reason'])
        self.assertFalse(any(c['debuggable'] for c in got['devices']))

    def test_debug_target_withheld_when_no_device_online(self):
        from unified_daemon import tools
        self._fake_discovery(online=())
        got = tools.debug_targets()
        self.assertFalse(got['debugTarget']['usable'])
        self.assertIn('没有已连接', got['debugTarget']['reason'])
        self.assertFalse(any(c['debuggable'] for c in got['devices']))

    def test_debug_target_fails_closed_when_busy_file_unreadable(self):
        """繁忙清单读不了：展示面照旧出卡，调试判定一律不给目标（宁可不给，不放行）。"""
        from unified_daemon import tools
        self._busy_file.write_text('{ 坏档', encoding='utf-8')
        self._fake_discovery()
        got = tools.debug_targets()
        self.assertFalse(got['debugTarget']['usable'])
        self.assertIn('繁忙清单读不了', got['debugTarget']['reason'])
        self.assertFalse(any(c['debuggable'] for c in got['devices']))

    def test_status_carries_debug_target(self):
        """快照顶层 debugTarget 与 devices[].debuggable 必须同源同结论。"""
        from unified_daemon import snapshot, tools
        tools.set_busy({'deviceSerial': 'tablet', 'busy': True})
        self._fake_discovery()
        state = snapshot.snapshot(config.DEVICE_TOKENS['phone'])
        self.assertEqual(state['debugTarget']['key'], 'phone')
        self.assertTrue(state['debugTarget']['usable'])
        cards = {c['key']: c for c in state['devices']}
        self.assertTrue(cards['phone']['debuggable'])
        self.assertFalse(cards['tablet']['debuggable'])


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


class ScheduleTasksRouteTest(unittest.TestCase):
    """定时任务管理路由（守护 App「定时任务」页数据源）：清单/开关/时刻/手动运行。"""

    def setUp(self):
        import tempfile
        from unified_daemon import schedule
        self._tmp = pathlib.Path(tempfile.mkdtemp())
        self.schedule = schedule
        patchers = [
            # 排班状态、签到记忆、临时目录全部指到临时路径：
            # 测试既不改线上计划，手动跑清理也不会真删 ai/.tmp
            mock.patch.object(config, 'SCHEDULE_STATE_PATH', self._tmp / 'schedule-state.json'),
            mock.patch.object(config, 'CHECKIN_STATE_FILE', self._tmp / 'checkin.json'),
            mock.patch.object(config, 'LEARNER_STATE_FILE', self._tmp / 'learner.json'),
            mock.patch.object(config, 'TMP_DIR', self._tmp / 'tmp'),
            mock.patch('unified_daemon.schedule.log.get_logger', lambda: mock.Mock()),
        ]
        for p in patchers:
            p.start()
            self.addCleanup(p.stop)

    def _h(self, method, path, body=None):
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
        h.send_json = lambda data, code=200: captured.update(data=data, code=code)
        if method == 'POST':
            h._handle_post()
        else:
            h._handle_get()
        return captured

    def test_list_route_returns_every_registered_job(self):
        cap = self._h('GET', '/api/v1/schedule/tasks')
        self.assertEqual(cap['code'], 200)
        tasks = cap['data']['tasks']
        self.assertEqual([t['id'] for t in tasks],
                         ['sentiment', 'cleanup', 'frp88_checkin', 'meta_checkin',
                          'bai_baseline'])
        by_id = {t['id']: t for t in tasks}
        # App 直接渲染这些字段，不需要内置字典
        self.assertTrue(by_id['cleanup']['name'].startswith('临时'))
        self.assertIn('工作日', by_id['sentiment']['scheduleLabel'])
        self.assertIsInstance(by_id['cleanup']['nextRunAt'], int)
        self.assertIsNone(by_id['meta_checkin']['doneToday'])   # 要登录才查得到的，列表不给探测值
        self.assertIn('serverTime', cap['data'])

    def test_enabled_toggle_persists(self):
        cap = self._h('POST', '/api/v1/schedule/tasks/sentiment/enabled', {'enabled': False})
        self.assertEqual(cap['code'], 200)
        self.assertFalse(cap['data']['task']['enabled'])
        self.assertIsNone(cap['data']['task']['nextRunAt'])     # 停用后不再有下一次
        state = self.schedule._load_state()
        self.assertIs(state['sentiment']['enabled'], False)
        cap = self._h('POST', '/api/v1/schedule/tasks/sentiment/enabled', {'enabled': True})
        self.assertIsInstance(cap['data']['task']['nextRunAt'], int)

    def test_time_edit_and_validation(self):
        cap = self._h('POST', '/api/v1/schedule/tasks/cleanup/time', {'time': '05:10'})
        self.assertEqual(cap['code'], 200)
        self.assertEqual(cap['data']['task']['time'], '05:10')
        self.assertIn('05:10', cap['data']['task']['scheduleLabel'])
        for bad in ({'time': '25:00'}, {'time': 'abc'}, {'time': 330}, None, {}):
            cap = self._h('POST', '/api/v1/schedule/tasks/cleanup/time', bad)
            self.assertEqual(cap['code'], 400, bad)
            self.assertEqual(cap['data']['error'], 'bad-request')
        self.assertEqual(self.schedule._load_state()['cleanup']['time'], '05:10')  # 非法值不落盘

    def test_run_now_reports_finished_state(self):
        cap = self._h('POST', '/api/v1/schedule/tasks/cleanup/run')
        self.assertEqual(cap['code'], 200)
        self.assertEqual(cap['data']['ran'], 'cleanup')
        self.assertEqual(cap['data']['task']['lastTrigger'], 'manual')
        self.assertTrue(cap['data']['task']['lastOk'])
        self.assertIn('临时文件', cap['data']['task']['lastResult'])

    def test_detail_route_shows_run_history(self):
        # 点进任务卡看执行情况：跑一次之后详情里要有这条流水
        self._h('POST', '/api/v1/schedule/tasks/cleanup/run')
        cap = self._h('GET', '/api/v1/schedule/tasks/cleanup')
        self.assertEqual(cap['code'], 200)
        self.assertEqual(cap['data']['task']['id'], 'cleanup')
        runs = cap['data']['runs']
        self.assertEqual(len(runs), 1)                        # 只属于这个任务，不串台
        self.assertEqual(runs[0]['trigger'], 'manual')
        self.assertTrue(runs[0]['ok'])
        self.assertIn('临时文件', runs[0]['result'])
        self.assertEqual(cap['data']['runStats'], {'kept': 1, 'ok': 1, 'fail': 0})
        self.assertEqual(self.schedule.runs('sentiment'), [])   # 别的任务没被带上记录
        # 没跑过的任务：空流水，不是"看起来跑过"
        cap = self._h('GET', '/api/v1/schedule/tasks/frp88_checkin')
        self.assertEqual(cap['data']['runs'], [])
        self.assertEqual(cap['data']['runStats']['kept'], 0)
        self.assertEqual(self._h('GET', '/api/v1/schedule/tasks/nope')['code'], 404)
        self.assertEqual(self._h('GET', '/api/v1/schedule/tasks/nope')['data']['error'], 'unknown-task')

    def test_remove_stops_scheduling_and_blocks_writes(self):
        # 先给 meta_checkin 攒点个性化和一条运行流水，删除要把它们一起抹掉
        self._h('POST', '/api/v1/schedule/tasks/meta_checkin/time', {'time': '07:15'})
        self.schedule._update_state('meta_checkin', {'runs': [{'at': 1, 'trigger': 'schedule',
                                                              'ok': True, 'seconds': 0.5,
                                                              'result': '签到成功'}]})
        cap = self._h('POST', '/api/v1/schedule/tasks/meta_checkin/remove')
        self.assertEqual(cap['code'], 200)
        self.assertTrue(cap['data']['task']['removed'])
        self.assertIsNone(cap['data']['task']['nextRunAt'])       # 不再排班
        # 排班表里不再留它的行：个性化与流水一起抹掉，只在状态文件的 deleted 清单里记一个 id
        self.assertNotIn('meta_checkin', self.schedule._load_state())
        self.assertIn('meta_checkin', self.schedule.deleted_ids())
        # 清单接口与排班完全同步：已删除的任务不出现在 tasks[] 里
        cap = self._h('GET', '/api/v1/schedule/tasks')
        self.assertNotIn('meta_checkin', [t['id'] for t in cap['data']['tasks']])
        # 但按 id 点名的详情仍查得到（恢复靠它，"消失"是可逆的而不是伪装删除）
        cap = self._h('GET', '/api/v1/schedule/tasks/meta_checkin')
        self.assertEqual(cap['code'], 200)
        self.assertTrue(cap['data']['task']['removed'])
        # 已删除的任务不接受改开关/改时刻/手动运行，一律 409
        for suffix, body in (('enabled', {'enabled': False}), ('time', {'time': '08:00'}),
                             ('run', None)):
            cap = self._h('POST', f'/api/v1/schedule/tasks/meta_checkin/{suffix}', body)
            self.assertEqual(cap['code'], 409, suffix)
            self.assertEqual(cap['data']['error'], 'conflict', suffix)
            self.assertIn('已删除', cap['data']['message'], suffix)
        # 删除幂等
        self.assertEqual(self._h('POST', '/api/v1/schedule/tasks/meta_checkin/remove')['code'], 200)

    def test_restore_back_to_code_defaults(self):
        self._h('POST', '/api/v1/schedule/tasks/meta_checkin/time', {'time': '07:15'})
        self._h('POST', '/api/v1/schedule/tasks/meta_checkin/remove')
        cap = self._h('POST', '/api/v1/schedule/tasks/meta_checkin/restore')
        self.assertEqual(cap['code'], 200)
        self.assertFalse(cap['data']['task']['removed'])
        self.assertEqual(cap['data']['task']['time'], '00:05')     # 删除抹掉的个性化不回流
        self.assertIsInstance(cap['data']['task']['nextRunAt'], int)
        self.assertIsNone(cap['data']['task']['lastRunAt'])
        # 未删除的任务调用恢复：幂等，不动计划
        cap = self._h('POST', '/api/v1/schedule/tasks/meta_checkin/restore')
        self.assertEqual(cap['code'], 200)
        self.assertFalse(cap['data']['task']['removed'])

    def test_unknown_job_is_404_on_every_write(self):
        for suffix, body in (('enabled', {'enabled': True}), ('time', {'time': '03:30'}),
                             ('run', None), ('remove', None), ('restore', None)):
            cap = self._h('POST', f'/api/v1/schedule/tasks/nope/{suffix}', body)
            self.assertEqual(cap['code'], 404, suffix)
            self.assertEqual(cap['data']['error'], 'unknown-task')

    def test_help_advertises_schedule_routes(self):
        routes = {(r['method'], r['path']) for r in control.control_help()['routes']}
        self.assertIn(('GET', '/api/v1/schedule/tasks'), routes)
        self.assertIn(('GET', '/api/v1/schedule/tasks/{id}'), routes)   # 点进任务卡看执行情况
        for suffix in ('enabled', 'time', 'run', 'remove', 'restore'):
            self.assertIn(('POST', f'/api/v1/schedule/tasks/{{id}}/{suffix}'), routes)
        # 路径段中文翻译走 /help dict：App 不内置字典，日志与标题都靠它
        dictionary = control.control_help()['dict']
        self.assertEqual(dictionary['segments']['schedule'], '定时任务')
        self.assertEqual(dictionary['segments']['remove'], '删除排班')
        self.assertEqual(dictionary['paths']['/api/v1/schedule/tasks'], '定时任务清单')
        self.assertEqual(dictionary['paths']['/api/v1/discovery'], '路由探测')
        self.assertEqual(dictionary['segments']['discovery'], '路由探测')


if __name__ == '__main__':
    unittest.main()
