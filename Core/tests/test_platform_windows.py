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
    def test_mdns_degrades_without_zeroconf(self):
        """没装 zeroconf 就如实回不可用，不伪造发现结果。"""
        with mock.patch.dict('sys.modules', {'zeroconf': None}):
            self.assertFalse(windows.mdns_browse('_adb-tls-connect._tcp')['ok'])
            self.assertIsNone(windows.mdns_listen('_adb-tls-connect._tcp'))

    def test_browse_line_matches_dns_sd_shape(self):
        """zeroconf 收获的行要能被业务层现有解析器认出来（dns-sd -B 的形状）。"""
        from guard import wireless_adb
        line = windows._mdns_line('_adb-tls-connect._tcp', 'Add', 'adb-R58M-abc')
        self.assertRegex(line, r'^\d{2}:\d{2}:\d{2}\.\d{3}\s+Add\s+')
        self.assertEqual(wireless_adb.parse_services(line), ['adb-R58M-abc'])


class WindowsScriptTests(unittest.TestCase):
    def test_ps1_runs_through_powershell(self):
        cmd = windows.script_command(r'C:\p\build.ps1', ['--x'])
        self.assertEqual(cmd[:3], windows.PS[:3])
        self.assertIn('-File', cmd)
        self.assertEqual(cmd[-1], '--x')

    def test_py_runs_through_current_interpreter(self):
        cmd = windows.script_command(r'C:\p\tool.py')
        self.assertEqual(cmd[:2], [windows.sys.executable, r'C:\p\tool.py'])

    def test_batch_runs_through_cmd(self):
        self.assertEqual(windows.script_command(r'C:\p\run.bat')[:3],
                         ['cmd', '/c', r'C:\p\run.bat'])

    def test_sh_runs_through_git_bash(self):
        with mock.patch.object(windows, 'bash_path', return_value=r'C:\Git\bin\bash.exe'):
            self.assertEqual(windows.script_command(r'C:\p\run.sh'),
                             [r'C:\Git\bin\bash.exe', r'C:\p\run.sh'])
            self.assertEqual(windows.script_shell(), r'C:\Git\bin\bash.exe')

    def test_sh_without_bash_is_unsupported(self):
        """没装 Git for Windows 就明确拒绝，不把 .sh 当 exe 硬跑。"""
        with mock.patch.object(windows, 'bash_path', return_value=''):
            with self.assertRaises(base.Unsupported):
                windows.script_command(r'C:\p\run.sh')
            with self.assertRaises(base.Unsupported):
                windows.script_shell()

    def test_unknown_suffix_is_unsupported(self):
        with self.assertRaises(base.Unsupported):
            windows.script_command(r'C:\p\thing.exe')


class PlatformSurfaceTests(unittest.TestCase):
    def test_each_impl_exposes_process_primitives(self):
        from guard import platform as host
        for impl in (windows, host._impl):
            self.assertTrue(callable(impl.alive))
            self.assertTrue(callable(impl.terminate))
        # 业务层只该调 host.*，实现层由平台分派
        self.assertTrue(callable(host.alive))
        self.assertTrue(callable(host.terminate))

    def test_posix_only_process_apis_stay_in_macos_impl(self):
        """killpg / SIGKILL / os.kill(pid, 0) 只能出现在平台实现里。

        这就是 Windows 起不来的原始成因：业务模块自己调 POSIX 进程 API，
        换平台时要么属性不存在（崩溃），要么行为不同（探活即杀进程）。
        """
        import ast
        import pathlib

        root = pathlib.Path(__file__).resolve().parent.parent / 'guard'

        def offender(path, line):
            return f'{path.relative_to(root.parent)}:{line}'

        found = []
        for path in root.rglob('*.py'):
            if path.parent.name == 'platform' and path.name == 'macos.py':
                continue  # 平台实现自己的 POSIX 用法是正当的
            tree = ast.parse(path.read_text('utf-8'))
            for node in ast.walk(tree):
                if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                    if node.value.id == 'os' and node.attr == 'killpg':
                        found.append(offender(path, node.lineno))
                    elif node.value.id == 'signal' and node.attr == 'SIGKILL':
                        found.append(offender(path, node.lineno))
                elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                      and isinstance(node.func.value, ast.Name)
                      and node.func.value.id == 'os' and node.func.attr == 'kill'
                      and len(node.args) >= 2
                      and isinstance(node.args[1], ast.Constant) and node.args[1].value == 0):
                    # kill(pid, 0) 在 Windows 等于 TerminateProcess：探活就会杀进程
                    found.append(offender(path, node.lineno))
        self.assertEqual(found, [], 'POSIX-only 进程 API 漏在业务层：\n' + '\n'.join(found))

    def test_no_module_level_posix_only_imports(self):
        """模块顶层的 POSIX-only 导入，Windows 上会让整条导入链崩掉（resource 就是这么炸的）。

        允许在 platform/macos.py 里导入：只有 darwin 分支会加载它。
        """
        import ast
        import pathlib

        posix_only = {'resource', 'fcntl', 'pty', 'termios', 'tty', 'pwd', 'grp', 'syslog', 'readline'}
        root = pathlib.Path(__file__).resolve().parent.parent / 'guard'
        found = []
        for path in root.rglob('*.py'):
            if path.parent.name == 'platform' and path.name == 'macos.py':
                continue
            tree = ast.parse(path.read_text('utf-8'))
            for node in tree.body:  # 只看模块顶层，函数内延迟导入是允许的写法
                names = []
                if isinstance(node, ast.Import):
                    names = [alias.name.split('.')[0] for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0:
                    names = [(node.module or '').split('.')[0]]
                for name in names:
                    if name in posix_only:
                        found.append(f'{path.relative_to(root.parent)}:{node.lineno}: {name}')
        self.assertEqual(found, [], '顶层 POSIX-only 导入（Windows 无此模块）：\n' + '\n'.join(found))


if __name__ == '__main__':
    unittest.main()
