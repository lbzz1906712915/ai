"""无线调试自动重连（wireless_adb）纯函数单测：注入假 runner，不碰真实 adb/网络。
覆盖：mDNS 服务发现、SRV 解析、mdns connect 优先与 dns-sd 兜底、冷却窗口、未授权判定、
端口记忆（last-good 兜底与成功持久化）、限时扫描兜底（命中/offline 清理/仅 force 扫描）。
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from guard import wireless_adb  # noqa: E402

SERVICE = "adb-7PZHLB6DQKXWYDJN-mnJNt3"


class FakeRunner:
    """按 (命令首参, 子命令) 派发预设回包，并记录调用序列。"""

    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    def __call__(self, args, timeout_ms=15000):
        self.calls.append(list(args))
        joined = ' '.join(args)
        for pattern, reply in self.responses.items():
            if pattern in joined:
                return reply
        return {'ok': True, 'stdout': '', 'stderr': '', 'exitCode': 0}


def _auto(runner, cooldown=60, pty_responses=None, endpoint_path=None, port_probe=None):
    """带假 pty 运行的自动重连实例（单测里不碰真实 dns-sd/真实端口扫描）。"""
    pty_responses = pty_responses or {}

    def pty_run(args, timeout_ms=6000):
        joined = ' '.join(args)
        for pattern, reply in pty_responses.items():
            if pattern in joined:
                return reply
        return {'ok': True, 'stdout': '', 'stderr': '', 'exitCode': 0}

    return wireless_adb.WirelessAutoconnect(runner, 'adb', cooldown=cooldown, pty_run=pty_run,
                                            ip_resolver=lambda host: '10.0.0.7',
                                            endpoint_path=endpoint_path, port_probe=port_probe)


def _ok(stdout=''):
    return {'ok': True, 'stdout': stdout, 'stderr': '', 'exitCode': 0}


def _fail(stdout='', stderr=''):
    return {'ok': False, 'stdout': stdout, 'stderr': stderr, 'exitCode': 1}


class TestListServices(unittest.TestCase):
    def test_parses_adb_mdns_output(self):
        runner = FakeRunner({'mdns check': _ok(f'{SERVICE}._adb-tls-connect._tcp\n')})
        auto = _auto(runner)
        self.assertEqual(auto.list_services(), [SERVICE])

    def test_falls_back_to_dns_sd(self):
        # dns-sd 浏览行：服务类型列与实例名列分开写，整名正则匹配不到，必须按行解析
        runner = FakeRunner({'mdns check': _ok('no services found\n')})
        browse = ('Browsing for _adb-tls-connect._tcp.local.\n'
                  '11:21:22.982  Add  3  11 local.  _adb-tls-connect._tcp. '
                  f'{SERVICE} (2)\n')
        auto = _auto(runner, pty_responses={'dns-sd': _ok(browse)})
        self.assertEqual(auto.list_services(), [SERVICE])

    def test_dedupes(self):
        runner = FakeRunner({'mdns check': _ok(f'{SERVICE}._adb-tls-connect._tcp\n{SERVICE}._adb-tls-connect._tcp\n')})
        auto = _auto(runner)
        self.assertEqual(auto.list_services(), [SERVICE])


class TestResolveEndpoint(unittest.TestCase):
    def test_parses_srv_line(self):
        runner = FakeRunner({})
        lookup = (f'{SERVICE}._adb-tls-connect._tcp.local. can be reached at '
                  'phone-test.local.:36377 (interface 11)\n')
        runner.responses['dscacheutil'] = _ok('ip_address: 10.0.0.7\n')
        auto = _auto(runner, pty_responses={'dns-sd': _ok(lookup)})
        # .local 主机名要换成点分十进制 IP，adb connect 解析不了 .local
        self.assertEqual(auto.resolve_endpoint(SERVICE), '10.0.0.7:36377')

    def test_none_when_unresolvable(self):
        runner = FakeRunner({})
        auto = _auto(runner, pty_responses={'dns-sd': _ok('no such service\n')})
        self.assertIsNone(auto.resolve_endpoint(SERVICE))


class TestConnect(unittest.TestCase):
    def test_mdns_connect_success(self):
        runner = FakeRunner({'mdns connect': _ok('connected to adb-xxx\n')})
        auto = _auto(runner)
        out = auto.connect_service(SERVICE)
        self.assertTrue(out['connected'])
        self.assertEqual(out['attempts'][0]['method'], 'adb mdns connect')

    def test_fallback_to_adb_connect(self):
        runner = FakeRunner({
            'mdns connect': _fail(stderr='mdns responder not running'),
            'connect': _ok('connected to 192.168.1.60:36377\n'),
        })
        lookup = 'can be reached at phone-test.local.:36377 (interface 11)\n'
        runner.responses['dscacheutil'] = _ok('ip_address: 10.0.0.7\n')
        auto = _auto(runner, pty_responses={'dns-sd': _ok(lookup)})
        out = auto.connect_service(SERVICE)
        self.assertTrue(out['connected'])
        self.assertEqual(out['endpoint'], '10.0.0.7:36377')
        self.assertEqual(out['attempts'][-1]['method'], 'adb connect 10.0.0.7:36377 (mDNS)')

    def test_mdns_connect_unsupported_falls_back(self):
        runner = FakeRunner({
            'mdns connect': _fail(stderr='adb: unknown mdns command [connect]'),
            'connect': _ok("connected to 10.0.0.7:36377\n"),
        })
        lookup = 'can be reached at phone-test.local.:36377 (interface 11)\n'
        runner.responses['dscacheutil'] = _ok('ip_address: 10.0.0.7\n')
        auto = _auto(runner, pty_responses={'dns-sd': _ok(lookup)})
        out = auto.connect_service(SERVICE)
        self.assertTrue(out['connected'])
        self.assertTrue(out['attempts'][0].get('unsupported'))

    def test_connect_failure_detected_despite_exit_zero(self):
        # adb connect 失败时退出码也是 0，只能认输出
        runner = FakeRunner({
            'mdns connect': _fail(stderr='adb: unknown mdns command [connect]'),
            'connect': _ok("failed to connect to '10.0.0.7:36377': No route to host\n"),
        })
        lookup = 'can be reached at phone-test.local.:36377 (interface 11)\n'
        runner.responses['dscacheutil'] = _ok('ip_address: 10.0.0.7\n')
        auto = _auto(runner, pty_responses={'dns-sd': _ok(lookup)})
        out = auto.connect_service(SERVICE)
        self.assertFalse(out['connected'])

    def test_unauthorized_reports_pairing_needed(self):
        runner = FakeRunner({
            'mdns connect': _fail(stderr='failed to authenticate: device unauthorized'),
            'connect': _fail(stderr='device unauthorized'),
        })
        lookup = 'can be reached at phone-test.local.:36377 (interface 11)\n'
        runner.responses['dscacheutil'] = _ok('ip_address: 10.0.0.7\n')
        auto = _auto(runner, pty_responses={'dns-sd': _ok(lookup)})
        out = auto.connect_service(SERVICE)
        self.assertFalse(out['connected'])
        self.assertIn('授权', out['reason'])


class TestAutoconnect(unittest.TestCase):
    def test_cooldown_reuses_result(self):
        runner = FakeRunner({'mdns check': _ok(f'{SERVICE}._adb-tls-connect._tcp\n'),
                             'mdns connect': _ok('connected to adb-xxx\n')})
        auto = _auto(runner)
        first = auto.autoconnect()
        second = auto.autoconnect()
        self.assertFalse(first['cached'])
        self.assertTrue(second['cached'])
        self.assertEqual(second['connected'], [SERVICE])

    def test_force_bypasses_cooldown(self):
        runner = FakeRunner({'mdns check': _ok(f'{SERVICE}._adb-tls-connect._tcp\n'),
                             'mdns connect': _ok('connected to adb-xxx\n')})
        auto = _auto(runner, cooldown=600)
        auto.autoconnect()
        again = auto.autoconnect(force=True)
        self.assertFalse(again['cached'])

    def test_no_services_is_not_a_failure(self):
        runner = FakeRunner({'mdns check': _ok('no services found\n')})
        auto = _auto(runner)
        out = auto.autoconnect()
        self.assertEqual(out['scanned'], 0)
        self.assertEqual(out['connected'], [])


class TestEndpointMemory(unittest.TestCase):
    """端口记忆：成功 connect 持久化 endpoint；mDNS 死记录时 last-good 兜底。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='guard-endpoints-'))
        self.store_path = self.tmp / 'android-endpoints.json'

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _seed_store(self, endpoint):
        self.store_path.write_text(json.dumps(
            {SERVICE: {'endpoint': endpoint, 'updatedAt': '2026-10-27T00:00:00+08:00'}}),
            encoding='utf-8')

    def test_successful_connect_persists_endpoint(self):
        runner = FakeRunner({
            'mdns connect': _fail(stderr='adb: unknown mdns command [connect]'),
            'connect': _ok('connected to 10.0.0.7:36377\n'),
        })
        lookup = 'can be reached at phone-test.local.:36377 (interface 11)\n'
        runner.responses['dscacheutil'] = _ok('ip_address: 10.0.0.7\n')
        auto = _auto(runner, pty_responses={'dns-sd': _ok(lookup)}, endpoint_path=self.store_path)
        out = auto.connect_service(SERVICE)
        self.assertTrue(out['connected'])
        self.assertEqual(out['stage'], 'mdns')
        data = json.loads(self.store_path.read_text(encoding='utf-8'))
        self.assertEqual(data[SERVICE]['endpoint'], '10.0.0.7:36377')
        self.assertIn('updatedAt', data[SERVICE])

    def test_mdns_dead_record_falls_back_to_last_good(self):
        # mDNS 死记录（39809 被拒），last-good 记忆端口（37497）连上
        self._seed_store('10.0.0.7:37497')
        runner = FakeRunner({
            'mdns connect': _fail(stderr='adb: unknown mdns command [connect]'),
            'connect 10.0.0.7:39809': _ok("failed to connect to '10.0.0.7:39809': Connection refused\n"),
            'connect 10.0.0.7:37497': _ok('connected to 10.0.0.7:37497\n'),
        })
        lookup = 'can be reached at tablet.local.:39809 (interface 11)\n'
        auto = _auto(runner, pty_responses={'dns-sd': _ok(lookup)}, endpoint_path=self.store_path)
        out = auto.connect_service(SERVICE, allow_scan=True)
        self.assertTrue(out['connected'])
        self.assertEqual(out['endpoint'], '10.0.0.7:37497')
        self.assertEqual(out['stage'], 'last-good')
        self.assertTrue(out.get('mdnsStale'))
        self.assertEqual(out['attempts'][-1]['method'], 'adb connect 10.0.0.7:37497 (last-good)')


class ScanRunner:
    """假 adb（扫描兜底专用）：3333 连上后 devices 显示 offline，37497 是真 device。"""

    def __init__(self):
        self.calls = []

    def __call__(self, args, timeout_ms=15000):
        self.calls.append(list(args))
        joined = ' '.join(args)
        if 'mdns connect' in joined:
            return _fail(stderr='adb: unknown mdns command [connect]')
        if 'connect 10.0.0.7:39809' in joined:
            return _ok("failed to connect to '10.0.0.7:39809': Connection refused\n")
        if 'connect 10.0.0.7:3333' in joined:
            return _ok('connected to 10.0.0.7:3333\n')
        if 'connect 10.0.0.7:37497' in joined:
            return _ok('connected to 10.0.0.7:37497\n')
        if 'devices' in joined:
            last = next((c for c in reversed(self.calls) if c[:2] == ['adb', 'connect']), None)
            if last and last[2] == '10.0.0.7:3333':
                return _ok('List of devices attached\n10.0.0.7:3333\toffline\n')
            if last and last[2] == '10.0.0.7:37497':
                return _ok('List of devices attached\n10.0.0.7:37497\tdevice\n')
            return _ok('List of devices attached\n')
        return _ok('')


class TestScanFallback(unittest.TestCase):
    """限时端口扫描兜底：注入假 port_probe，不真扫任何网络。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='guard-scan-'))
        self.store_path = self.tmp / 'android-endpoints.json'
        self.lookup = {'dns-sd': _ok('can be reached at tablet.local.:39809 (interface 11)\n')}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _probe(self, open_ports, seen):
        def probe(host, port, timeout):
            seen.append(port)
            return port in open_ports
        return probe

    def test_scan_hit_persists_new_endpoint(self):
        runner = ScanRunner()
        seen = []
        auto = _auto(runner, pty_responses=self.lookup, endpoint_path=self.store_path,
                     port_probe=self._probe({37497}, seen))
        out = auto.connect_service(SERVICE, allow_scan=True)
        self.assertTrue(out['connected'])
        self.assertEqual(out['stage'], 'scan')
        self.assertEqual(out['endpoint'], '10.0.0.7:37497')
        self.assertTrue(out.get('mdnsStale'))
        self.assertGreaterEqual(out['scanSeconds'], 0)  # 实扫秒数如实回报，不谎报秒回
        data = json.loads(self.store_path.read_text(encoding='utf-8'))
        self.assertEqual(data[SERVICE]['endpoint'], '10.0.0.7:37497')
        self.assertNotIn(7890, seen)  # 已知非 adb 端口跳过
        self.assertNotIn(39809, seen)  # mDNS 刚被拒的端口不重复扫

    def test_offline_residue_is_disconnected(self):
        runner = ScanRunner()
        seen = []
        auto = _auto(runner, pty_responses=self.lookup, endpoint_path=self.store_path,
                     port_probe=self._probe({3333, 37497}, seen))
        out = auto.connect_service(SERVICE, allow_scan=True)
        self.assertTrue(out['connected'])
        self.assertEqual(out['endpoint'], '10.0.0.7:37497')
        self.assertIn(['adb', 'disconnect', '10.0.0.7:3333'], runner.calls)

    def test_scan_miss_reason_is_honest(self):
        runner = ScanRunner()
        seen = []
        auto = _auto(runner, pty_responses=self.lookup, endpoint_path=self.store_path,
                     port_probe=self._probe(set(), seen))
        out = auto.connect_service(SERVICE, allow_scan=True)
        self.assertFalse(out['connected'])
        self.assertIn('mDNS 死记录已跳过', out['reason'])
        self.assertIn('该设备无端口记忆', out['reason'])
        self.assertIn('扫描无 adb 服务', out['reason'])
        self.assertIn('实扫', out['reason'])

    def test_normal_reconnect_never_scans(self):
        # 冷却窗口语义：force=False 的普通重连只走 mDNS 与 last-good，不触发扫描
        self.store_path.write_text(json.dumps({SERVICE: {'endpoint': '10.0.0.7:38000'}}),
                                   encoding='utf-8')
        runner = FakeRunner({
            'mdns check': _ok(f'{SERVICE}._adb-tls-connect._tcp\n'),
            'mdns connect': _fail(stderr='adb: unknown mdns command [connect]'),
            'connect 10.0.0.7:39809': _ok('failed to connect: Connection refused\n'),
            'connect 10.0.0.7:38000': _ok('failed to connect: Connection refused\n'),
        })
        seen = []
        auto = _auto(runner, pty_responses=self.lookup, endpoint_path=self.store_path,
                     port_probe=lambda host, port, timeout: seen.append(port) or False)
        out = auto.autoconnect(force=False)
        self.assertEqual(seen, [])
        self.assertEqual(out['connected'], [])
        reason = out['failed'][0]['reason']
        self.assertIn('mDNS 死记录已跳过', reason)
        self.assertIn('last-good 被拒', reason)
        self.assertIn('扫描兜底未启用', reason)


if __name__ == "__main__":
    unittest.main()
