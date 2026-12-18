"""lite 版裁剪：白名单判定、路由表过滤、入口 404、单元与排班过滤。

lite 是 Windows 精简版的运行形态（GUARD_EDITION=lite），不是另一份代码：
裁掉的能力在入口统一 404，/help 与 /api/v1/tools 从同一张表渲染，所以清单里也看不到。
"""
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from guard import config, control, edition, tools, units

ROOT = pathlib.Path(__file__).resolve().parent.parent


class AllowsTest(unittest.TestCase):
    def test_full_放行一切(self):
        with mock.patch.dict(os.environ, {'GUARD_EDITION': 'full'}):
            self.assertFalse(edition.lite())
            for plane, method, path in (('mgmt', 'GET', '/api/v1/mac/volume'),
                                        ('mgmt', 'POST', '/api/v1/vault/item/save'),
                                        ('tools', 'GET', '/v1/market'),
                                        ('tools', 'POST', '/v1/android/build')):
                self.assertTrue(edition.allows(plane, method, path), path)

    def test_lite_保留_App_用到的接口(self):
        with mock.patch.dict(os.environ, {'GUARD_EDITION': 'lite'}):
            self.assertTrue(edition.lite())
            for plane, method, path in (
                    ('mgmt', 'GET', '/help'),
                    ('mgmt', 'GET', '/api/v1/help'),
                    ('mgmt', 'GET', '/api/v1/discovery'),
                    ('mgmt', 'GET', '/api/v1/snapshot'),
                    ('mgmt', 'GET', '/api/v1/units/bridge'),
                    ('mgmt', 'POST', '/api/v1/units/bridge/actions/restart'),
                    ('mgmt', 'POST', '/api/v1/bridge/prompt'),
                    ('mgmt', 'GET', '/api/v1/chat/snapshot'),
                    ('mgmt', 'GET', '/api/v1/memory'),
                    ('mgmt', 'GET', '/api/v1/files/content'),
                    ('mgmt', 'GET', '/api/v1/skills/animate'),
                    ('tools', 'GET', '/v1/memory'),
                    ('tools', 'POST', '/v1/memory/write'),
                    ('tools', 'GET', '/v1/archive/ledger'),
                    ('tools', 'GET', '/v1/opencode/sessions')):
                self.assertTrue(edition.allows(plane, method, path), path)

    def test_lite_裁掉范围外接口(self):
        with mock.patch.dict(os.environ, {'GUARD_EDITION': 'lite'}):
            for plane, method, path in (
                    ('mgmt', 'GET', '/api/v1/stocks/quotes'),
                    ('mgmt', 'GET', '/api/v1/tunnel/overview'),
                    ('mgmt', 'POST', '/api/v1/vault/item/save'),
                    ('mgmt', 'GET', '/api/v1/manju/follows'),
                    ('mgmt', 'GET', '/api/v1/asr/hotwords'),
                    ('mgmt', 'GET', '/api/v1/mac/volume'),
                    ('mgmt', 'GET', '/api/v1/search/all'),
                    ('tools', 'POST', '/v1/android/build'),
                    ('tools', 'GET', '/v1/search'),
                    ('tools', 'GET', '/v1/secret'),
                    ('tools', 'GET', '/v1/bili')):
                self.assertFalse(edition.allows(plane, method, path), path)

    def test_OPTIONS_按_GET_算(self):
        """CORS 预检走 OPTIONS：白名单里的接口不能被当成未登记接口拒掉。"""
        with mock.patch.dict(os.environ, {'GUARD_EDITION': 'lite'}):
            self.assertTrue(edition.allows('mgmt', 'OPTIONS', '/api/v1/bridge/prompt'))
            self.assertFalse(edition.allows('mgmt', 'OPTIONS', '/api/v1/tunnel/overview'))

    def test_大小写与尾斜杠归一(self):
        with mock.patch.dict(os.environ, {'GUARD_EDITION': ' Lite '}):
            self.assertTrue(edition.allows('mgmt', 'get', '/api/v1/snapshot/'))


class RouteTableTest(unittest.TestCase):
    """自述与接口清单同源：过滤在源头，下游不需要各写一遍。"""

    def test_lite_自述只剩白名单(self):
        with mock.patch.dict(os.environ, {'GUARD_EDITION': 'lite'}):
            mgmt = control.control_help()['routes']
            tool = tools.tool_routes()['routes']
        paths = {(r['method'], r['path']) for r in mgmt}
        self.assertIn(('GET', '/api/v1/snapshot'), paths)
        self.assertNotIn(('GET', '/api/v1/stocks/quotes'), paths)
        self.assertNotIn(('POST', '/v1/android/build'), {(r['method'], r['path']) for r in tool})

    def test_full_自述保持全量(self):
        with mock.patch.dict(os.environ, {'GUARD_EDITION': 'full'}):
            paths = {(r['method'], r['path']) for r in control.control_help()['routes']}
        self.assertIn(('GET', '/api/v1/stocks/quotes'), paths)


class UnitsFilterTest(unittest.TestCase):
    def test_lite_不列隧道与联网搜索(self):
        with mock.patch.dict(os.environ, {'GUARD_EDITION': 'lite'}):
            ids = {u['id'] for u in units.units(base={'services': {}})}
        self.assertIn('bridge', ids)
        self.assertNotIn('tunnel', ids)
        self.assertNotIn('websearch', ids)

    def test_lite_不列本机工具链与仓库(self):
        with mock.patch.dict(os.environ, {'GUARD_EDITION': 'lite'}):
            kinds = {u['kind'] for u in units.units(base={'services': {}})}
        self.assertTrue(kinds <= {'service', 'task', 'knowledge'}, kinds)


class ToolGridTest(unittest.TestCase):
    def test_lite_宫格不列只剩接口的入口(self):
        """漫剧这类 h5 全靠被裁掉的 /api/v1/manju/*：留着入口点进去只会白屏。"""
        from guard import tool_manifest
        with mock.patch.dict(os.environ, {'GUARD_EDITION': 'lite'}):
            ids = {t['id'] for t in tool_manifest.tools()}
        self.assertIn('files', ids)
        self.assertNotIn('manju', ids)

    def test_full_宫格保持全量(self):
        from guard import tool_manifest
        with mock.patch.dict(os.environ, {'GUARD_EDITION': 'full'}):
            ids = {t['id'] for t in tool_manifest.tools()}
        self.assertIn('manju', ids)


class DiscoveryTest(unittest.TestCase):
    def test_lite_发现信息带设备身份(self):
        from guard import snapshot
        with mock.patch.dict(os.environ, {'GUARD_EDITION': 'lite'}), \
                mock.patch.object(snapshot, 'lan_address', lambda: '192.168.1.5'), \
                mock.patch.object(snapshot.health, 'probe_all', lambda probes: {}):
            doc = snapshot.daemon_discovery()
        self.assertEqual(doc['edition'], 'lite')
        self.assertTrue(doc['host'])
        self.assertTrue(doc['instanceId'])
        self.assertEqual(doc['services']['daemon-gateway']['routes'][0]['transport'], 'lan')

    def test_lite_不报公网路由(self):
        """精简版没有 frpc：公网地址是 Mac 那条隧道的，App 切过来会静默连回 Mac。"""
        from guard import snapshot
        with mock.patch.dict(os.environ, {'GUARD_EDITION': 'lite'}), \
                mock.patch.object(snapshot, 'lan_address', lambda: '192.168.1.5'), \
                mock.patch.object(snapshot.health, 'probe_all', lambda probes: {}):
            routes = snapshot.daemon_discovery()['services']['daemon-gateway']['routes']
        self.assertEqual([r['transport'] for r in routes], ['lan'])

    def test_full_仍报公网路由(self):
        from guard import snapshot
        with mock.patch.dict(os.environ, {'GUARD_EDITION': 'full'}), \
                mock.patch.object(snapshot, 'lan_address', lambda: '192.168.1.5'), \
                mock.patch.object(snapshot.health, 'probe_all', lambda probes: {}):
            routes = snapshot.daemon_discovery()['services']['daemon-gateway']['routes']
        self.assertIn('frp', [r['transport'] for r in routes])


class ScheduleJobsTest(unittest.TestCase):
    def test_lite_只注册平台中立班次(self):
        """排班在 import 时登记，用子进程看真实结果（同进程 reload 会污染其他用例）。"""
        code = ('import json; from guard import schedule; '
                'print(json.dumps(sorted(schedule.JOBS)))')
        env = dict(os.environ, GUARD_EDITION='lite', PYTHONPATH=str(ROOT))
        out = subprocess.run([sys.executable, '-c', code], cwd=str(ROOT), env=env,
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(__import__('json').loads(out.stdout), ['opencode_distill'])


class HttpGateTest(unittest.TestCase):
    """入口闸：白名单外的接口在路由层就 404，不进业务代码。"""

    def setUp(self):
        self._tmp = pathlib.Path(tempfile.mkdtemp())
        for patcher in (
                mock.patch.object(config, 'SCHEDULE_STATE_PATH',
                                  self._tmp / 'schedule-state.json'),
                mock.patch('guard.snapshot.snapshot',
                           lambda **kw: {'services': {}, 'version': 'test'})):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _get(self, path):
        h = control.Handler.__new__(control.Handler)
        h.path = path
        h.command = 'GET'
        h._body_cache = None
        h.client_address = ('127.0.0.1', 0)
        h.headers = {}
        h._device_denied = lambda params=None: False
        h.record_api_call = lambda: None
        h._req_in = {}
        h._target_port = None
        captured = {}
        h.send_json = lambda data, code=200: captured.update(data=data, code=code)
        with mock.patch.dict(os.environ, {'GUARD_EDITION': 'lite'}):
            h._handle_get()
        return captured

    def test_lite_接口_404(self):
        cap = self._get('/api/v1/stocks/quotes?symbols=600346')
        self.assertEqual(cap['code'], 404)
        self.assertFalse(cap['data']['ok'])

    def test_lite_白名单接口照常处理(self):
        cap = self._get('/api/v1/snapshot')
        self.assertEqual(cap['code'], 200)

    def test_lite_自述回包带版本标记(self):
        """App 靠它判断"这台是精简设备"，漏了这个字段就退化成按接口探测。"""
        cap = self._get('/help')
        self.assertEqual(cap['code'], 200)
        self.assertEqual(cap['data'].get('edition'), 'lite')


if __name__ == '__main__':
    unittest.main()
