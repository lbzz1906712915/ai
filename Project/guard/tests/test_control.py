"""control 控制面测试：/help 结构（路由与 /openapi 契约一致）+ 设备繁忙态与调试目标判定。"""
import tempfile
import pathlib
import unittest
from unittest import mock

from guard import config, control, files as guard_files
from guard.api import logs as logs_api


class ControlHelpTest(unittest.TestCase):
    def test_help_structure(self):
        help_data = control.control_help()
        self.assertTrue(help_data['ok'])
        self.assertEqual(help_data['service'], config.GATEWAY_NAME)
        self.assertEqual(help_data['version'], config.GATEWAY_VERSION)
        # 路由数量随契约新增同步维护（openapi.yaml 管理 path 当前 40 条、方法 41 个：
        # /api/v1/quota/baseline 一 path 两方法；定时任务 2 条 GET + 5 条 POST），
        # 具体路径一致性由下一条断言与 scripts/validate-contract.py 锁定。
        # 2026-09-21 模型管理改为库为真相源：2 条 → 4 条（去掉拉上游目录的 sync），34 → 36。
        # 2026-09-22 b.ai 今日消耗加基线两条（GET 读基线 + POST 补锚），36 → 38。
        # 2026-10-07 静默播放（创作者任务自循环）加 4 条（status/start/stop/login），38 → 42；
        # 2026-10-07 加 1 条 /api/v1/loop/resolve（歌单/歌手/专辑链接解析），42 → 43。
        # 2026-10-25 契约漂移补齐：/api/v1/finger/{frame,algorithm,status} 3 条早已在
        # control_help 自述里、openapi.yaml 却漏登记，补进契约后 43 → 46。
        # 2026-10-27 Goose 聊天加 3 条（sessions 列表 / session 历史 / prompt 对话流）；
        # 另 /api/v1/api-docs 上一条目（2026-10-25 前后）漏记数（46 实为 47），一并补进
        # openapi.yaml 后修正：47 → 50。
        # 2026-10-28 删除三组没用上的功能：静默播放 5 条、低吸自选 3 条、设备繁忙管理面 1 条，
        # 50 → 41。
        # 2026-10-28 Goose 会话删除加 1 条（POST /api/v1/goose/session/delete），41 → 42。
        # 2026-10-28 聊天后端 Goose → Pi：摘 4 条 goose 路由、加 5 条 pi 路由
        # （sessions/session/models/session-delete/prompt），42 → 43。
        # 2026-10-28 Goose 彻底删除：服务槽位与路由数不变（pi 路由沿用 43 条）。
        # 2026-10-28 聊天轮次与连接解耦+断线续传：加 1 条 GET /api/v1/bridge/turn，43 → 44（2026-11-05 PI 改名 Bridge，路由数不变）。
        # 2026-10-28 音色试听（语音合成）加 2 条（POST generate + GET audio），44 → 46。
        # 2026-10-28 工具清单加 1 条 GET /api/v1/tools（宫格唯一数据源），46 → 47。
        # 2026-10-29 停止播放加 1 条 POST /api/v1/voice/stop，47 → 48。
        # 2026-10-29 TTS 逐句音频（script-audio 家族 11 条）+ files/raw + pi/abort 共 12 条
        # 早已在 control_help 自述里、openapi.yaml 却漏登记，本轮补进管理面契约；
        # 自述路由数在补登记前就已涨到 60（48 的断言是上一轮遗留的过期值），一并修正。
        # 2026-10-31 文件模块压缩加 1 条 POST /api/v1/files/compress，60 → 61；
        # 同日 zip 预览加 2 条 GET /api/v1/files/zip-list|zip-entry，61 → 63。
        # 2026-11-01 H5 扩展插件静态托管加 1 条 GET /h5/{plugin}/{file}，63 → 64。
        # 2026-11-06 Bridge 问答回路加 2 条 POST question/reply|reject：模型提问不再被吞；
        # 源工作区未提交的 Bridge 换代自述已带 70 条（64 基线 + 6 条任务/文件类补登），
        # 70 → 72。
        # 2026-11-06 聊天旧机制退役：删 GET /api/v1/bridge/turn（断线续传端点随轮次缓冲一起下线），
        # 72 → 71。
        # 2026-11-06 消息机制整体换成 OpenCode 原生：加 1 条 GET /api/v1/bridge/events
        # （serve /event 原样转发，端上状态/输出的唯一来源），71 → 72。
        # 2026-11-07 权限框代答加 1 条 POST /api/v1/bridge/permission/reply
        # （APP 端补 serve permission.asked 的应答通道），72 → 73。
        # 2026-11-07 手机侧分享上传加 1 条 POST /api/v1/files/upload
        # （系统分享到 APP 的文件落 ~/AI/.tmp/），73 → 74。
        # 2026-11-08 扩展工具离线化加 2 条 GET /api/v1/h5/tools 与 /api/v1/h5/pull
        # （手机侧「扩展工具」列表看体积 + 把算法资源拉到手机离线可用），77 → 79。
        # 2026-11-09 首页股票行情卡加 1 条 GET /api/v1/stocks/quotes
        # （自选个股现价与当日涨跌，批量一次拿全），79 → 80。
        # 2026-11-09 接口文档从核心坞挪成首页独立卡，加 1 条 GET /api/v1/api/top
        # （近 7 天调用次数 Top，卡片只显示 Top3、点卡进接口文档页），80 → 81。
        # 2026-11-11 聊天上下文压缩加 1 条 POST /api/v1/bridge/compact
        # （App 长按会话、用量到阈值出「压缩上下文」，透传 serve 原生 compact，受理即回，完成以事件流为准），82 → 83。
        # 2026-11-13 内置浏览器与密钥面：书签 3 条 + 代下 1 条 + 密钥平铺 6 条
        # （items/token/item/item.save/item.delete/import），83 → 93。
        # 同日指尖跟踪/视线焦点算法挪到手机本地插件，8 条路由下线（frame/algorithm/status ×2、
        # calibrate、stream），93 → 85。
        # 同日登录态跨设备同步加 2 条 GET/POST /api/v1/browser/cookies，85 → 87；
        # 站点 localStorage 同步再加 2 条 GET/POST /api/v1/browser/storage，87 → 89；
        # 2026-11-13 首页收起态轻量摘要加 1 条 GET /api/v1/overview，89 → 90；
        # 同日「文档」页文件板块加 2 条 GET /api/v1/documents[/{id}]，90 → 92；
        # 同日聊天域契约加 2 条 GET /api/v1/chat/events 与 /api/v1/chat/snapshot
        # （守护侧把 serve 事件归类成端无关事件流，带 seq 可续传），92 → 94。
        # 2026-11-14 安装包公开下载加 1 条 GET /dl/{file}
        # （构建成功即覆盖 dl/<project>-latest.apk 并刷新 versions.json），94 → 95。
        # 2026-11-15 起不再手抄路由条数：管理面 (path, method) 的精确集合已由
        # scripts/validate-contract.py 的 _check_help_sync 与 openapi.yaml 双向比对，
        # 手写数字只会漂移（上一轮加路由就漏跟，96 条被断言 95 卡住）。
        # 这里改守契约比对覆盖不到的一点：同一 (method, path) 不许重复登记——
        # _check_help_sync 用集合比较，重复项会被静默吞掉。
        pairs = [(r["method"], r["path"]) for r in help_data["routes"]]
        self.assertEqual(len(pairs), len(set(pairs)), "路由表存在重复的 (method, path)")
        self.assertEqual(len(help_data['services']), len(config.FIXED_SERVICES))
        self.assertIn('边界', help_data['conventions'])
        # 文件浏览必须出现在自述里：外部只能靠 /help 发现它
        routes = {r['path'] for r in help_data['routes']}
        self.assertIn('/api/v1/files', routes)
        self.assertIn('/api/v1/files/content', routes)
        # 改名与删除同样要在自述里可见，外部只能靠 /help 发现它们
        self.assertIn('/api/v1/files/rename', routes)
        self.assertIn('/api/v1/files/delete', routes)
        # 扩展工具清点与离线包必须可被外部发现（守护 App「扩展工具」列表页数据源）
        self.assertIn('/api/v1/h5/tools', routes)
        self.assertIn('/api/v1/h5/pull', routes)
        # 安装包下载链接必须能被外部发现（App「检查更新」靠它拿新包）
        self.assertIn('/dl/{file}', routes)
        # 首页股票行情卡的行情源必须可被外部发现
        self.assertIn('/api/v1/stocks/quotes', routes)
        # 内置浏览器的书签与代下、密钥平铺条目必须可被外部发现
        self.assertIn('/api/v1/browser/bookmarks', routes)
        self.assertIn('/api/v1/browser/download', routes)
        self.assertIn('/api/v1/vault/items', routes)
        self.assertIn('/api/v1/vault/token', routes)
        # 自动拉起总开关必须可被外部发现（守护 App 首页保活开关数据源）
        self.assertIn('/api/v1/services/auto-relaunch', routes)
        # 聊天域契约必须可被外部发现（端上据此摆脱引擎事件形状）
        self.assertIn('/api/v1/chat/events', routes)
        self.assertIn('/api/v1/chat/snapshot', routes)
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
            if service.get('schedule_task'):
                continue   # 常驻能力型服务（无线设备保活）：启停走排班开关，没有 start/stop 别名
            self.assertTrue(service['control_ids'], f"{service['id']} 缺少控制别名")



class ApiTopPayloadTest(unittest.TestCase):
    """首页「接口文档」卡数据源：按近 7 天次数降序取 Top，名字走接口词典，零调用的不上榜。"""

    def test_top_by_recent7(self):
        docs = {'ok': True, 'modules': [
            {'name': 'Bridge 聊天', 'routes': [
                {'method': 'GET', 'path': '/api/v1/bridge/sessions', 'recent7': 12},
                {'method': 'GET', 'path': '/api/v1/bridge/session', 'recent7': 88},
                {'method': 'POST', 'path': '/api/v1/bridge/prompt', 'recent7': 0}]},
            {'name': '系统', 'routes': [
                {'method': 'GET', 'path': '/api/v1/tools', 'recent7': 40, 'heat': 0.9}]}]}
        with mock.patch.object(control, '_api_docs_payload', lambda: docs):
            out = control._api_top_payload(3)
        self.assertEqual([i['path'] for i in out['items']],
                         ['/api/v1/bridge/session', '/api/v1/tools', '/api/v1/bridge/sessions'])
        self.assertEqual(out['items'][0]['count'], 88)
        self.assertEqual(out['items'][0]['module'], 'Bridge 聊天')
        self.assertTrue(out['items'][0]['name'], '名字必须来自接口词典，不能空')
        self.assertEqual(out['days'], 7)
        with mock.patch.object(control, '_api_docs_payload', lambda: docs):
            self.assertEqual(len(control._api_top_payload(1)['items']), 1)
            # limit 越界要夹住，别让卡片拖一整表
            self.assertEqual(control._api_top_payload(999)['limit'], 10)

    def test_heat_summary_for_home_card(self):
        """首页卡收成一排后只看概况：六档各多少接口、总数多少，分档口径归 api_usage。"""
        docs = {'ok': True, 'modules': [
            {'name': '系统', 'routes': [
                {'method': 'GET', 'path': '/status', 'recent7': 1, 'heat': 0.95},
                {'method': 'GET', 'path': '/api/v1/tools', 'recent7': 1, 'heat': 0.86},
                {'method': 'GET', 'path': '/api/v1/api/top', 'recent7': 1, 'heat': 0.7},
                {'method': 'GET', 'path': '/api/v1/logs', 'recent7': 1, 'heat': 0.2},
                {'method': 'GET', 'path': '/api/v1/secret', 'recent7': 0}]}]}
        with mock.patch.object(control, '_api_docs_payload', lambda: docs):
            out = control._api_top_payload(1)
        by = {l['name']: l['count'] for l in out['heat']['levels']}
        self.assertEqual([l['name'] for l in out['heat']['levels']],
                         ['冰点', '过冷', '微冷', '微热', '过热', '沸点'], '档位顺序固定，前端按名字取')
        self.assertEqual(by['沸点'], 2, '0.86 与 0.95 都算沸点（阈值是"小于上限"，最后一档含 1.0）')
        self.assertEqual(by['过热'], 1)
        self.assertEqual(by['过冷'], 1, '0.2 落在 0.12..0.30 之间＝过冷')
        self.assertEqual(by['冰点'], 1, '没有 heat 字段按 0 处理，落冰点而不是漏掉')
        self.assertEqual(sum(by.values()), 5, '每档加起来就是全部接口，不许有漏网的')
        self.assertEqual(out['heat']['total'], out['total'])


class DeviceBusyToggleTest(unittest.TestCase):
    """设备繁忙开关路由与 /status 设备卡（守护 App 首页数据源）。"""

    def setUp(self):
        import json
        import tempfile
        from guard import tools
        self._tmp = pathlib.Path(tempfile.mkdtemp())
        self._busy_file = self._tmp / 'device-busy.json'
        self._busy_file.write_text('{}', encoding='utf-8')
        self._patcher = mock.patch.object(tools, 'BUSY_FILE', self._busy_file)
        self._patcher.start()
        self.addCleanup(self._patcher.stop)
        # 2026-11-15：snapshot.snapshot() 的设备判定走 device_discovery_cached()（模块级缓存，
        # TTL 20s）。整个类连跑时，前一条用例已把真实发现结果（本机没插设备＝全部离线）缓存进去，
        # 后面用 _fake_discovery() 打桩 connected_devices 就再也进不去发现路径，
        # debugTarget 只能给出"没有已连接"。每条用例清空缓存，让打桩生效；
        # 产品侧的缓存行为不动（它本来就是 /status 快路，见 snapshot.py）。
        from guard import snapshot as _snapshot
        cache = mock.patch.object(_snapshot, '_discovery_cache', {'cards': None, 'at': 0.0})
        cache.start()
        self.addCleanup(cache.stop)
        self._json = json

    def test_snapshot_devices_self_and_busy(self):
        from guard import snapshot, tools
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
        from guard import tools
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
        from guard import tools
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
        from guard import tools
        self._fake_discovery()
        got = tools.debug_targets()
        self.assertFalse(got['debugTarget']['usable'])
        self.assertIn('多台', got['debugTarget']['reason'])

    def test_debug_target_withheld_when_all_busy(self):
        from guard import tools
        tools.set_busy({'deviceSerial': 'tablet', 'busy': True})
        tools.set_busy({'deviceSerial': 'phone', 'busy': True})
        self._fake_discovery()
        got = tools.debug_targets()
        self.assertFalse(got['debugTarget']['usable'])
        self.assertIn('繁忙', got['debugTarget']['reason'])
        self.assertFalse(any(c['debuggable'] for c in got['devices']))

    def test_debug_target_withheld_when_no_device_online(self):
        from guard import tools
        self._fake_discovery(online=())
        got = tools.debug_targets()
        self.assertFalse(got['debugTarget']['usable'])
        self.assertIn('没有已连接', got['debugTarget']['reason'])
        self.assertFalse(any(c['debuggable'] for c in got['devices']))

    def test_debug_target_fails_closed_when_busy_file_unreadable(self):
        """繁忙清单读不了：展示面照旧出卡，调试判定一律不给目标（宁可不给，不放行）。"""
        from guard import tools
        self._busy_file.write_text('{ 坏档', encoding='utf-8')
        self._fake_discovery()
        got = tools.debug_targets()
        self.assertFalse(got['debugTarget']['usable'])
        self.assertIn('繁忙清单读不了', got['debugTarget']['reason'])
        self.assertFalse(any(c['debuggable'] for c in got['devices']))

    def test_status_carries_debug_target(self):
        """快照顶层 debugTarget 与 devices[].debuggable 必须同源同结论。"""
        from guard import snapshot, tools
        tools.set_busy({'deviceSerial': 'tablet', 'busy': True})
        self._fake_discovery()
        state = snapshot.snapshot(config.DEVICE_TOKENS['phone'])
        self.assertEqual(state['debugTarget']['key'], 'phone')
        self.assertTrue(state['debugTarget']['usable'])
        cards = {c['key']: c for c in state['devices']}
        self.assertTrue(cards['phone']['debuggable'])
        self.assertFalse(cards['tablet']['debuggable'])

    def test_status_lists_keepalive_as_schedule_backed_service(self):
        """无线设备保活是服务不是定时任务（2026-11-13 用户定）：/status 给 taskId + 巡检详情。"""
        from guard import schedule, snapshot
        self._fake_discovery()
        job = {'enabled': True, 'removed': False, 'lastRunAt': 1760000000000,
               'lastOk': True, 'lastResult': '2 台全部在线', 'scheduleLabel': '每 1.5 小时巡检'}
        with mock.patch.object(schedule, 'task', return_value=job):
            state = snapshot.snapshot('')
        svc = state['services']['android-keepalive']
        self.assertEqual(svc['taskId'], 'android_keepalive')
        self.assertEqual(svc['tag'], 'ADB')
        self.assertTrue(svc['running'])
        self.assertTrue(svc['healthy'])
        self.assertIn('每 1.5 小时巡检', svc['detail'])
        self.assertIn('2 台全部在线', svc['detail'])
        self.assertIn('android-keepalive', state['servicesOrder'])


class AutoRelaunchToggleTest(unittest.TestCase):
    """自动拉起总开关：路由校验、落盘持久、开启时拒绝单服务 stop。"""

    def setUp(self):
        import json
        import tempfile
        from guard import proc, runtime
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
        port = next(p for p in ports if p != config.TUNNEL_LOG_PORT)
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(config, 'API_LOGS', pathlib.Path(tmp)):
                cap = self._get(f'/api/v1/logs?port={port}&limit=5')
        self.assertEqual(cap['code'], 200)
        self.assertTrue(cap['data']['ok'])
        self.assertEqual(cap['data'].get('lines'), [])

    def test_control_port_log_is_served(self):
        """守护行（8888）的日志页：控制端口曾在白名单之外，永远返回空（2026-11-13 用户报）。"""
        with tempfile.TemporaryDirectory() as tmp:
            logs = pathlib.Path(tmp)
            (logs / f'{config.CONTROL_PORT}.log').write_text(
                '{"t": "2026-11-13T11:30:21Z", "port": 8888, "m": "GET", "p": "/status", '
                '"status": 200}\n', encoding='utf-8')
            with mock.patch.object(config, 'API_LOGS', logs):
                cap = self._get(f'/api/v1/logs?port={config.CONTROL_PORT}&limit=5')
        self.assertEqual(cap['code'], 200)
        self.assertEqual(len(cap['data']['lines']), 1)
        self.assertIn('/status', cap['data']['lines'][0])
        self.assertEqual(cap['data']['details'][0]['n'], 0, '详情定位串是行在文件中的字节偏移')

    def test_big_log_reads_tail_window_only(self):
        """大日志只读尾部窗口：整份 read_text 300MB 要 2 秒，App 等不到就显示空。"""
        with tempfile.TemporaryDirectory() as tmp:
            logs = pathlib.Path(tmp)
            body = ''.join(
                f'{{"t": "2026-11-13T11:30:{i:02d}Z", "port": 8888, "m": "GET", '
                f'"p": "/status/{i}", "status": 200}}\n' for i in range(40))
            (logs / f'{config.CONTROL_PORT}.log').write_text(body, encoding='utf-8')
            with mock.patch.object(config, 'API_LOGS', logs), \
                    mock.patch.object(logs_api, 'LOG_TAIL_BYTES', 600):
                # 2026-11-15 P4 拆域：日志读取搬到 guard/api/logs.py，这个可调窗口的补丁点跟着搬家
                cap = self._get(f'/api/v1/logs?port={config.CONTROL_PORT}&limit=1')
        self.assertTrue(cap['data']['hasEarlier'], '窗口内还有更早的行可翻')
        self.assertEqual(len(cap['data']['lines']), 1)
        self.assertLess(cap['data']['total'], 40, '只读尾部窗口，不该整份读')
        self.assertGreater(cap['data']['lines'][-1].count('/status/39'), 0, '尾部必须是最新行')

    def test_overview_is_light_counts_only(self):
        """首页收起态只拉 overview：只有计数，不带设备详情/进程清单（2026-11-13 用户定）。"""
        cap = self._get('/api/v1/overview')
        self.assertEqual(cap['code'], 200)
        d = cap['data']
        self.assertGreaterEqual(d['services']['total'], 6)
        self.assertLessEqual(d['services']['running'], d['services']['total'] + 1)
        self.assertEqual(d['devices']['total'], 3)
        self.assertIn('offline', d['devices'])
        for heavy in ('servicesOrder', 'macProcesses', 'debugTarget'):
            self.assertNotIn(heavy, d, f'{heavy} 不该出现在轻量摘要里')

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
        from guard import schedule
        self._tmp = pathlib.Path(tempfile.mkdtemp())
        self.schedule = schedule
        patchers = [
            # 排班状态、签到记忆、临时目录全部指到临时路径：
            # 测试既不改线上计划，手动跑清理也不会真删 ai/.tmp
            mock.patch.object(config, 'SCHEDULE_STATE_PATH', self._tmp / 'schedule-state.json'),
            mock.patch.object(config, 'CHECKIN_STATE_FILE', self._tmp / 'checkin.json'),
            mock.patch.object(config, 'TMP_DIR', self._tmp / 'tmp'),
            mock.patch('guard.schedule.log.get_logger', lambda: mock.Mock()),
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
                         ['sentiment', 'etf', 'cleanup', 'serve_restart', 'opencode_distill',
                          'frp88_checkin', 'morning_audio', 'bai_baseline'],
                         '无线设备保活归服务清单，不在定时任务清单里')
        self.assertNotIn('android_keepalive', [t['id'] for t in tasks])
        by_id = {t['id']: t for t in tasks}
        # App 直接渲染这些字段，不需要内置字典
        self.assertTrue(by_id['cleanup']['name'].startswith('临时'))
        self.assertIn('工作日', by_id['sentiment']['scheduleLabel'])
        self.assertIsInstance(by_id['cleanup']['nextRunAt'], int)
        self.assertIn('serverTime', cap['data'])
        # AI 角标：只有模型参与的班次为 true，App 据此画「AI」标
        self.assertTrue(by_id['opencode_distill']['ai'])
        self.assertFalse(by_id['cleanup']['ai'])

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

    def test_auto_keepalive_signal_is_gated(self):
        """设备 App 的自动上线信号（body.auto）过闸门：不需要跑时直接跳过、不写流水。"""
        with mock.patch.object(self.schedule, 'keepalive_gate',
                               return_value=(False, '设备都在线')):
            cap = self._h('POST', '/api/v1/schedule/tasks/android_keepalive/run', {'auto': True})
        self.assertEqual(cap['code'], 200)
        self.assertIsNone(cap['data']['ran'])
        self.assertIn('都在线', cap['data']['skipped'])
        self.assertEqual(self._h('GET', '/api/v1/schedule/tasks/android_keepalive')
                         ['data']['runs'], [])   # 跳过不落运行记录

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
        # 先给 cleanup 攒点个性化和一条运行流水，删除要把它们一起抹掉
        self._h('POST', '/api/v1/schedule/tasks/cleanup/time', {'time': '04:15'})
        self.schedule._update_state('cleanup', {'runs': [{'at': 1, 'trigger': 'schedule',
                                                          'ok': True, 'seconds': 0.5,
                                                          'result': '签到成功'}]})
        cap = self._h('POST', '/api/v1/schedule/tasks/cleanup/remove')
        self.assertEqual(cap['code'], 200)
        self.assertTrue(cap['data']['task']['removed'])
        self.assertIsNone(cap['data']['task']['nextRunAt'])       # 不再排班
        # 排班表里不再留它的行：个性化与流水一起抹掉，只在状态文件的 deleted 清单里记一个 id
        self.assertNotIn('cleanup', self.schedule._load_state())
        self.assertIn('cleanup', self.schedule.deleted_ids())
        # 清单接口与排班完全同步：已删除的任务不出现在 tasks[] 里
        cap = self._h('GET', '/api/v1/schedule/tasks')
        self.assertNotIn('cleanup', [t['id'] for t in cap['data']['tasks']])
        # 但按 id 点名的详情仍查得到（恢复靠它，"消失"是可逆的而不是伪装删除）
        cap = self._h('GET', '/api/v1/schedule/tasks/cleanup')
        self.assertEqual(cap['code'], 200)
        self.assertTrue(cap['data']['task']['removed'])
        # 已删除的任务不接受改开关/改时刻/手动运行，一律 409
        for suffix, body in (('enabled', {'enabled': False}), ('time', {'time': '08:00'}),
                             ('run', None)):
            cap = self._h('POST', f'/api/v1/schedule/tasks/cleanup/{suffix}', body)
            self.assertEqual(cap['code'], 409, suffix)
            self.assertEqual(cap['data']['error'], 'conflict', suffix)
            self.assertIn('已删除', cap['data']['message'], suffix)
        # 删除幂等
        self.assertEqual(self._h('POST', '/api/v1/schedule/tasks/cleanup/remove')['code'], 200)

    def test_restore_back_to_code_defaults(self):
        self._h('POST', '/api/v1/schedule/tasks/cleanup/time', {'time': '04:15'})
        self._h('POST', '/api/v1/schedule/tasks/cleanup/remove')
        cap = self._h('POST', '/api/v1/schedule/tasks/cleanup/restore')
        self.assertEqual(cap['code'], 200)
        self.assertFalse(cap['data']['task']['removed'])
        self.assertEqual(cap['data']['task']['time'], '00:01')     # 删除抹掉的个性化不回流
        self.assertIsInstance(cap['data']['task']['nextRunAt'], int)
        self.assertIsNone(cap['data']['task']['lastRunAt'])
        # 未删除的任务调用恢复：幂等，不动计划
        cap = self._h('POST', '/api/v1/schedule/tasks/cleanup/restore')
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


class FileOpsPostRouteTest(unittest.TestCase):
    """文件四件套（改名/删除/写回/压缩）走 _handle_post 的 500 回归（2026-11-15）。

    /api/v1/bridge/prompt 分支里曾写 `files = body.get('files')`，Python 据此把整个
    _handle_post 的 files 当成局部变量，于是任何文件操作在 files.allowed_device 这一行
    就 UnboundLocalError，被子类 do_POST 兜成 500——手机端看起来就是「删除文件失败」。
    """

    def setUp(self):
        self._tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(mock.patch.stopall)
        # 2026-11-15 P4.3：文件四件套搬进 guard/api/files.py，补丁点跟着回到 guard.files 本体
        # （control 不再 import files，`control.files` 这个别名已不存在）。
        for p in (
            mock.patch.object(guard_files, 'TRASH_DIR', self._tmp / 'trash'),
            mock.patch.object(guard_files, 'allowed_device', return_value=True),
        ):
            p.start()

    def _post(self, path, body):
        h = control.Handler.__new__(control.Handler)
        h.path = path
        h.command = 'POST'
        h._body_cache = body
        h.headers = {'X-Android-ID': 'test-device'}
        h.client_address = ('127.0.0.1', 0)
        h.record_api_call = lambda: None
        captured = {}
        h.send_json = lambda data, code=200: captured.update(data=data, code=code)
        h._handle_post()
        return captured

    def test_delete_moves_file_into_trash(self):
        src = self._tmp / 'note.md'
        src.write_text('旧内容', encoding='utf-8')
        cap = self._post('/api/v1/files/delete', {'path': str(src)})
        self.assertEqual(cap['code'], 200, cap)
        self.assertTrue(cap['data']['ok'])
        self.assertFalse(src.exists())
        self.assertEqual((self._tmp / 'trash' / 'note.md').read_text(encoding='utf-8'), '旧内容')

    def test_rename_write_compress_reachable(self):
        src = self._tmp / 'draft.md'
        src.write_text('一', encoding='utf-8')
        cap = self._post('/api/v1/files/write', {'path': str(src), 'content': '二'})
        self.assertEqual(cap['code'], 200, cap)
        self.assertEqual(src.read_text(encoding='utf-8'), '二')
        cap = self._post('/api/v1/files/rename', {'path': str(src), 'name': 'final.md'})
        self.assertEqual(cap['code'], 200, cap)
        renamed = self._tmp / 'final.md'
        self.assertTrue(renamed.exists())
        cap = self._post('/api/v1/files/compress', {'path': str(renamed)})
        self.assertEqual(cap['code'], 200, cap)
        self.assertTrue((self._tmp / 'final.md.zip').exists())


if __name__ == '__main__':
    unittest.main()
