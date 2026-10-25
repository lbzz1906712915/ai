"""无线调试自动重连（wireless_adb）纯函数单测：注入假 runner，不碰真实 adb/网络。
覆盖：mDNS 服务发现、SRV 解析、mdns connect 优先与 dns-sd 兜底、冷却窗口、未授权判定。
"""
import os
import sys
import unittest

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


def _auto(runner, cooldown=60, pty_responses=None):
    """带假 pty 运行的自动重连实例（单测里不碰真实 dns-sd）。"""
    pty_responses = pty_responses or {}

    def pty_run(args, timeout_ms=6000):
        joined = ' '.join(args)
        for pattern, reply in pty_responses.items():
            if pattern in joined:
                return reply
        return {'ok': True, 'stdout': '', 'stderr': '', 'exitCode': 0}

    return wireless_adb.WirelessAutoconnect(runner, 'adb', cooldown=cooldown, pty_run=pty_run,
                                            ip_resolver=lambda host: '10.0.0.7')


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
        self.assertEqual(out['attempts'][-1]['method'], 'adb connect 10.0.0.7:36377')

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


if __name__ == "__main__":
    unittest.main()
