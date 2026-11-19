"""平台适配层：macOS 命令输出解析与守护换新的脱离式启动（不碰真实系统状态）。"""
import os
import subprocess
import unittest
from unittest import mock

from guard import platform as host
from guard.platform import macos


class TestMacListeners(unittest.TestCase):
    def test_parses_lsof_output(self):
        out = ('COMMAND     PID USER   FD   TYPE             DEVICE SIZE/OFF NODE NAME\n'
               'python3.1 4242 mac    5u  IPv4 0x1234      0t0  TCP *:19531 (LISTEN)\n'
               'node       77 mac    9u  IPv6 0x5678      0t0  TCP [::1]:4096 (LISTEN)\n')
        with mock.patch.object(macos, '_run', return_value=subprocess.CompletedProcess([], 0, out, '')):
            rows = macos.listeners()
        self.assertEqual(rows, [{'command': 'python3.1', 'pid': 4242, 'port': 19531},
                                {'command': 'node', 'pid': 77, 'port': 4096}])


class TestMacRestartDaemon(unittest.TestCase):
    def test_detaches_kickstart_with_delay(self):
        with mock.patch.object(macos.subprocess, 'Popen') as popen:
            ok, note = macos.restart_daemon(3)
        self.assertTrue(ok)
        self.assertIn('launchd', note)
        cmd = popen.call_args.args[0]
        self.assertEqual(cmd[:2], ['/bin/sh', '-c'])
        self.assertIn('launchctl kickstart -k', cmd[-1])
        self.assertIn(f'gui/{os.getuid()}/com.guard.daemon', cmd[-1])
        self.assertTrue(popen.call_args.kwargs.get('start_new_session'))

    def test_popen_error_is_reported(self):
        with mock.patch.object(macos.subprocess, 'Popen', side_effect=OSError('no launchd')):
            ok, note = macos.restart_daemon(3)
        self.assertFalse(ok)
        self.assertIn('no launchd', note)


class TestPlatformFacade(unittest.TestCase):
    def test_impl_name_matches_os(self):
        expected = 'macos' if os.sys.platform == 'darwin' else host.IMPL_NAME
        self.assertEqual(host.IMPL_NAME, expected)

    def test_exe_suffix(self):
        self.assertEqual(host.exe('ffplay'), 'ffplay' if not os.sys.platform.startswith('win')
                         else 'ffplay.exe')


if __name__ == '__main__':
    unittest.main()
