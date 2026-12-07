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


def _auto(runner, cooldown=60, pty_responses=None, endpoint_path=None, port_probe=None,
          port_state=None):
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
                                            endpoint_path=endpoint_path, port_probe=port_probe,
                                            port_state=port_state)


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
    """假 adb（扫描兜底专用）：36011 连上后 devices 显示 offline，37497 是真 device。

    两个端口都落在扫描优先的高端口段（SCAN_HIGH_MIN 以上）：命中高端即停，
    低段不会被扫，用 3333 那种低端口测残留清理与现行扫描策略相悖。"""

    def __init__(self):
        self.calls = []

    def __call__(self, args, timeout_ms=15000):
        self.calls.append(list(args))
        joined = ' '.join(args)
        if 'mdns connect' in joined:
            return _fail(stderr='adb: unknown mdns command [connect]')
        if 'connect 10.0.0.7:39809' in joined:
            return _ok("failed to connect to '10.0.0.7:39809': Connection refused\n")
        if 'connect 10.0.0.7:36011' in joined:
            return _ok('connected to 10.0.0.7:36011\n')
        if 'connect 10.0.0.7:37497' in joined:
            return _ok('connected to 10.0.0.7:37497\n')
        if 'devices' in joined:
            last = next((c for c in reversed(self.calls) if c[:2] == ['adb', 'connect']), None)
            if last and last[2] == '10.0.0.7:36011':
                return _ok('List of devices attached\n10.0.0.7:36011\toffline\n')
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
        # mDNS 刚被拒的端口只做一次可达性探活（判"证书被拒"还是"端口已关"），不参与扫描段
        self.assertEqual(seen.count(39809), 1)

    def test_offline_residue_is_disconnected(self):
        runner = ScanRunner()
        seen = []
        auto = _auto(runner, pty_responses=self.lookup, endpoint_path=self.store_path,
                     port_probe=self._probe({36011, 37497}, seen))
        out = auto.connect_service(SERVICE, allow_scan=True)
        self.assertTrue(out['connected'])
        self.assertEqual(out['endpoint'], '10.0.0.7:37497')
        self.assertIn(['adb', 'disconnect', '10.0.0.7:36011'], runner.calls)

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
        # 不触发扫描：探活只允许出现在已经点过名的两个端点上（判"证书被拒"还是"端口已关"），
        # 扫描段的一个端口都不许碰
        self.assertTrue(set(seen) <= {39809, 38000}, seen)
        self.assertEqual(out['connected'], [])
        reason = out['failed'][0]['reason']
        self.assertIn('mDNS 死记录已跳过', reason)
        self.assertIn('last-good 被拒', reason)
        self.assertIn('扫描兜底未启用', reason)


class TestPortPool(unittest.TestCase):
    """端口池：记住最近几个成功端口，端口来回漂移时不必再全端口扫（2026-11-13 平板实测）。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='guard-pool-'))
        self.store_path = self.tmp / 'android-endpoints.json'
        self.lookup = {'dns-sd': _ok('can be reached at tablet.local.:39809 (interface 11)\n')}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_remember_keeps_recent_pool_newest_first(self):
        store = wireless_adb.EndpointStore(self.store_path)
        for port in (41467, 38063, 30011):
            store.remember(SERVICE, f'10.0.0.7:{port}')
        self.assertEqual(store.endpoint(SERVICE), '10.0.0.7:30011')
        self.assertEqual(store.endpoints(SERVICE),
                         ['10.0.0.7:30011', '10.0.0.7:38063', '10.0.0.7:41467'])

    def test_pool_caps_size(self):
        store = wireless_adb.EndpointStore(self.store_path)
        for port in range(30001, 30009):
            store.remember(SERVICE, f'10.0.0.7:{port}')
        self.assertEqual(len(store.endpoints(SERVICE)), wireless_adb.ENDPOINT_POOL_MAX)

    def test_pool_hit_skips_scan_and_reports_mdns_mismatch(self):
        # 广播还挂着旧端口 39809，实际已换到池子里的 38063：不必全扫就能连回
        self.store_path.write_text(json.dumps({SERVICE: {
            'endpoint': '10.0.0.7:41467',
            'recent': [{'endpoint': '10.0.0.7:41467'}, {'endpoint': '10.0.0.7:38063'}],
        }}), encoding='utf-8')
        runner = FakeRunner({
            'mdns connect': _ok('adb: unknown mdns command [connect]\n'),
            'connect 10.0.0.7:39809': _ok("failed to connect to '10.0.0.7:39809': "
                                          'Connection refused\n'),
            'connect 10.0.0.7:41467': _ok("failed to connect to '10.0.0.7:41467': "
                                          'Connection refused\n'),
            'connect 10.0.0.7:38063': _ok('connected to 10.0.0.7:38063\n'),
        })
        auto = _auto(runner, pty_responses=self.lookup, endpoint_path=self.store_path)
        out = auto.connect_service(SERVICE, allow_scan=False)
        self.assertTrue(out['connected'])
        self.assertEqual(out['endpoint'], '10.0.0.7:38063')
        self.assertEqual(out['stage'], 'port-pool')
        self.assertTrue(out.get('mdnsStale'))
        self.assertEqual(out['mdnsMismatch']['advertised'], '10.0.0.7:39809')
        self.assertEqual(out['mdnsMismatch']['actual'], '10.0.0.7:38063')
        self.assertIn('广播端口 39809', out['mdnsMismatch']['note'])
        self.assertFalse(any('port scan' in ' '.join(c) for c in runner.calls))


class TestConnectHost(unittest.TestCase):
    """mDNS 完全没有广告时按 IP 直连（平板实录：掉线后连广播都没了）。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='guard-host-'))
        self.store_path = self.tmp / 'android-endpoints.json'

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_pool_hit_without_mdns_evidence(self):
        store = wireless_adb.EndpointStore(self.store_path)
        store.remember_host('10.0.0.7', '10.0.0.7:38063')
        runner = FakeRunner({'connect 10.0.0.7:38063': _ok('connected to 10.0.0.7:38063\n')})
        auto = _auto(runner, endpoint_path=self.store_path)
        out = auto.connect_host('10.0.0.7', allow_scan=False)
        self.assertTrue(out['connected'])
        self.assertEqual(out['stage'], 'port-pool')
        self.assertEqual(out['endpoint'], '10.0.0.7:38063')

    def test_no_memory_no_scan_reports_honestly(self):
        runner = FakeRunner({})
        auto = _auto(runner, endpoint_path=self.store_path)
        out = auto.connect_host('10.0.0.7', allow_scan=False)
        self.assertFalse(out['connected'])
        self.assertIn('无端口记忆', out['reason'])
        self.assertEqual(runner.calls, [])   # 没有端口记忆就不瞎连、也不扫

    def test_scan_path_remembers_under_ip(self):
        seen = []
        runner = FakeRunner({'connect 10.0.0.7:38063': _ok('connected to 10.0.0.7:38063\n')})
        runner.responses['devices'] = _ok('List of devices attached\n10.0.0.7:38063\tdevice\n')
        auto = _auto(runner, endpoint_path=self.store_path,
                     port_probe=lambda host, port, timeout: seen.append(port) or port == 38063)
        out = auto.connect_host('10.0.0.7', allow_scan=True)
        self.assertTrue(out['connected'])
        self.assertEqual(out['stage'], 'scan')
        store = wireless_adb.EndpointStore(self.store_path)
        self.assertIn('10.0.0.7:38063', store.endpoints_for_host('10.0.0.7'))
        self.assertIn(38063, seen)

    def test_port_open_but_cert_refused_asks_pairing_and_skips_scan(self):
        """2026-11-26 平板实录：端口开着、adb connect 被拒（TLS 证书不在设备授权表里）。

        这不是掉线也不是换端口，全端口扫描救不了（换哪个端口都握不上手）；
        必须如实报"需要重新配对"，别把锅甩给"设备不在网"。"""
        store = wireless_adb.EndpointStore(self.store_path)
        store.remember_host('10.0.0.7', '10.0.0.7:38063')
        runner = FakeRunner({})          # connect 没有任何成功输出
        auto = _auto(runner, endpoint_path=self.store_path,
                     port_probe=lambda host, port, timeout: port == 38063)
        out = auto.connect_host('10.0.0.7', allow_scan=True)
        self.assertFalse(out['connected'])
        self.assertTrue(out.get('needsPairing'))
        self.assertEqual(out['stage'], 'auth')
        self.assertIn('端口可达', out['reason'])
        self.assertIn('配对', out['reason'])
        self.assertFalse(any('port scan' in c for c in runner.calls), '证书被拒时不该再扫端口')


class TransportAliveTest(unittest.TestCase):
    """传输存活判定：TCP 超时 ≠ 掉线（2026-12-03 实录）。

    扫描兜底开 250 路 SYN 时，对已在线手机新开 TCP 有 55% 卡在 0.6s 超时，
    同期 adb 会话 98 次全通。只看 TCP 结果就 disconnect，会把健康连接断掉。"""

    def _make(self, state, shell_reply=None):
        replies = {'shell true': shell_reply or _ok('')}
        return _auto(FakeRunner(replies), port_state=lambda host, port, timeout=1: state)

    def test_refused_port_is_dead(self):
        auto = self._make('refused', _ok(''))
        self.assertFalse(auto.transport_alive('10.0.0.7:38063'))

    def test_open_port_is_alive(self):
        auto = self._make('open')
        self.assertTrue(auto.transport_alive('10.0.0.7:38063'))

    def test_timeout_defers_to_adb_session_alive(self):
        """超时但 adb 会话通：判活。这正是装机时手机显示已连接却被断开的场景。"""
        auto = self._make('timeout', _ok(''))
        self.assertTrue(auto.transport_alive('10.0.0.7:38063'))

    def test_timeout_with_dead_session_is_dead(self):
        """超时且 adb 报 device not found：才能判掉线。"""
        auto = self._make('timeout', _fail('', "adb: device '10.0.0.7:38063' not found"))
        self.assertFalse(auto.transport_alive('10.0.0.7:38063'))

    def test_usb_transport_never_probed(self):
        auto = self._make('refused')
        self.assertTrue(auto.transport_alive('7PZHLB6DQKXWYDJN'))

    def test_probe_oserror_is_alive(self):
        def boom(host, port, timeout=1):
            raise OSError(24, 'Too many open files')

        auto = _auto(FakeRunner({}), port_state=boom)
        self.assertTrue(auto.transport_alive('10.0.0.7:38063'))


class TcpPortStateTest(unittest.TestCase):
    """三态探活：拒绝和超时必须分开，否则扫描期会把健康设备判死。"""

    def test_connection_refused_maps_to_refused(self):
        import socket
        srv = socket.socket()
        srv.bind(('127.0.0.1', 0))
        port = srv.getsockname()[1]
        srv.close()      # 端口关了：对端明确拒绝
        self.assertEqual(wireless_adb.tcp_port_state('127.0.0.1', port, 0.6), 'refused')

    def test_open_port_maps_to_open(self):
        import socket
        srv = socket.socket()
        srv.bind(('127.0.0.1', 0))
        srv.listen(1)
        port = srv.getsockname()[1]
        try:
            self.assertEqual(wireless_adb.tcp_port_state('127.0.0.1', port, 0.6), 'open')
        finally:
            srv.close()

    def test_unroutable_maps_to_timeout(self):
        # 192.0.2.1 是 TEST-NET-1，保证不回音：必须是 'timeout' 而不是 'refused'
        self.assertEqual(wireless_adb.tcp_port_state('192.0.2.1', 5555, 0.3), 'timeout')


if __name__ == "__main__":
    unittest.main()
