"""平台层：Windows 分支与跨平台探活/终止的单元测试。

这些用例在 mac 上也能跑（windows.py 的 sys 命令都在函数里，模块本身可导入），
所以「Windows 特有逻辑」不再只能靠真机才敢改。
"""
import ctypes
import locale
import unittest
from unittest import mock

from guard.platform import base, windows


class DecodeTests(unittest.TestCase):
    def test_utf8_first(self):
        self.assertEqual(base._decode('中文输出'.encode('utf-8')), '中文输出')

    def test_falls_back_to_local_codepage(self):
        # 中文 Windows 的 PowerShell 管道是 cp936/GBK：utf-8 解不了，必须按本机代码页解。
        raw = '中文输出'.encode('gbk')
        with mock.patch.object(locale, 'getpreferredencoding', return_value='cp936'):
            self.assertEqual(base._decode(raw), '中文输出')

    def test_never_raises(self):
        self.assertIsInstance(base._decode(b'\xff\xfe\x00'), str)
        self.assertEqual(base._decode(None), '')


class WindowsProcessTests(unittest.TestCase):
    def test_terminate_uses_taskkill_tree(self):
        with mock.patch.object(windows, '_run') as run:
            run.return_value = mock.Mock(returncode=0)
            self.assertTrue(windows.terminate(4321))
        self.assertEqual(run.call_args[0][0], ['taskkill', '/PID', '4321', '/T'])

    def test_terminate_force_adds_f(self):
        with mock.patch.object(windows, '_run') as run:
            run.return_value = mock.Mock(returncode=1)
            self.assertFalse(windows.terminate(4321, force=True))
        self.assertEqual(run.call_args[0][0], ['taskkill', '/PID', '4321', '/T', '/F'])

    def test_alive_uses_open_process_not_os_kill(self):
        """os.kill(pid, 0) 在 Windows 等于 TerminateProcess：探活绝不能走它。"""
        kernel32 = mock.Mock()
        kernel32.OpenProcess.return_value = 99
        kernel32.GetExitCodeProcess.side_effect = lambda handle, buf: (
            setattr(buf._obj, 'value', 259) or 1)
        fake = mock.Mock(kernel32=kernel32)
        with mock.patch.object(ctypes, 'windll', fake, create=True), \
                mock.patch.object(windows.os, 'kill') as kill:
            self.assertTrue(windows.alive(4321))
        kill.assert_not_called()
        kernel32.CloseHandle.assert_called_once_with(99)

    def test_alive_false_when_handle_missing(self):
        kernel32 = mock.Mock()
        kernel32.OpenProcess.return_value = None
        fake = mock.Mock(kernel32=kernel32)
        with mock.patch.object(ctypes, 'windll', fake, create=True):
            self.assertFalse(windows.alive(4321))


class WindowsMdnsTests(unittest.TestCase):
    def test_mdns_degrades_without_faking(self):
        """Windows 没有 dns-sd：如实回不可用，不伪造发现结果。"""
        self.assertFalse(windows.mdns_browse('_adb-tls-connect._tcp')['ok'])
        self.assertIsNone(windows.mdns_listen('_adb-tls-connect._tcp'))


class PlatformSurfaceTests(unittest.TestCase):
    def test_each_impl_exposes_process_primitives(self):
        from guard import platform as host
        for impl in (windows, host._impl):
            self.assertTrue(callable(impl.alive))
            self.assertTrue(callable(impl.terminate))
        # 业务层只该调 host.*，实现层由平台分派
        self.assertTrue(callable(host.alive))
        self.assertTrue(callable(host.terminate))


if __name__ == '__main__':
    unittest.main()
