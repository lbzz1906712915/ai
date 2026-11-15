"""OpenCode 引擎每日换新：桥进程里"停 → 等 → 起"，守护侧只发一次本机回环请求。

2026-11-15 用户定：每天 03:30 重启一次 serve，停止后等 5 秒再拉起。
口径固定成机械可判的三件事——先停、再等 config.SERVE_RESTART_WAIT_SEC、最后起；
任何一步抛错都只回报失败，绝不把桥的 HTTP 线程带走。
"""
import unittest
from unittest import mock

from guard import opencode_bridge as ob


class SupervisorRestartTest(unittest.TestCase):
    def _patch(self, sup, calls, start=None, sessions=None):
        return [
            mock.patch.object(sup, '_stop_locked', lambda: calls.append('stop')),
            mock.patch.object(sup, '_start_locked', start or (lambda: calls.append('start'))),
            mock.patch.object(sup, '_start_tracker', lambda: calls.append('tracker')),
            mock.patch.object(sup, 'active_sessions', lambda: list(sessions or [])),
            mock.patch.object(ob.time, 'sleep', lambda s: calls.append(('sleep', s))),
            mock.patch.object(sup, 'proc_alive', lambda: False),
        ]

    def test_stop_then_wait_then_start(self):
        sup, calls = ob.Supervisor(), []
        patches = self._patch(sup, calls)
        with patches[0], patches[1], patches[2], patches[3], patches[4], patches[5]:
            out = sup.restart(wait_sec=5)
        self.assertEqual(calls, ['stop', ('sleep', 5), 'start', 'tracker'])
        self.assertTrue(out['ok'])
        self.assertEqual(out['waitSec'], 5)

    def test_default_wait_comes_from_config(self):
        sup = ob.Supervisor()
        self.assertEqual(ob.config.SERVE_RESTART_WAIT_SEC, 5.0)
        with mock.patch.object(sup, '_restart_locked') as inner, \
             mock.patch.object(sup, '_start_tracker'), \
             mock.patch.object(sup, 'active_sessions', lambda: []), \
             mock.patch.object(sup, 'proc_alive', lambda: False):
            sup.restart()
        self.assertEqual(inner.call_args.kwargs['wait_sec'], 5.0)

    def test_start_failure_is_reported_not_raised(self):
        sup, calls = ob.Supervisor(), []
        boom = mock.Mock(side_effect=ob.BridgeError('serve 启动后未能就绪（15s）'))
        patches = self._patch(sup, calls, start=boom, sessions=['sid-1'])
        with patches[0], patches[1], patches[2], patches[3], patches[4], patches[5]:
            out = sup.restart(wait_sec=0)
        self.assertFalse(out['ok'])
        self.assertIn('就绪', out['error'])
        self.assertNotIn(('sleep', 0), calls, '0 秒不该真的睡')

    def test_wait_sec_negative_clamped_to_zero(self):
        sup, calls = ob.Supervisor(), []
        patches = self._patch(sup, calls)
        with patches[0], patches[1], patches[2], patches[3], patches[4], patches[5]:
            sup.restart(wait_sec=-3)
        self.assertEqual(calls, ['stop', 'start', 'tracker'])


class RestartClientTest(unittest.TestCase):
    """守护侧客户端：桥不在就回失败，不抛异常、不自己动手杀端口。"""

    def test_bridge_unreachable_returns_failure(self):
        with mock.patch.object(ob.urllib.request, 'urlopen', side_effect=OSError('connection refused')):
            out = ob.restart_serve()
        self.assertFalse(out['ok'])
        self.assertIn('桥请求失败', out['result'])

    def test_success_payload_carries_new_pid(self):
        resp = mock.MagicMock()
        resp.__enter__.return_value = resp
        resp.read.return_value = b'{"ok": true, "servePid": 4321, "waitSec": 5}'
        with mock.patch.object(ob.urllib.request, 'urlopen', return_value=resp):
            out = ob.restart_serve()
        self.assertTrue(out['ok'])
        self.assertEqual(out['servePid'], 4321)
        self.assertIn('4321', out['result'])


if __name__ == '__main__':
    unittest.main()
