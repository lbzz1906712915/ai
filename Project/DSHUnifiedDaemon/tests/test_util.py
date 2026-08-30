"""util 公共方法测试。"""
import json
import pathlib
import tempfile
import unittest
from unittest import mock

from unified_daemon import util


class UtilTimeTest(unittest.TestCase):
    def test_now_iso_utc_format(self):
        import re
        self.assertRegex(util.now_iso_utc(), r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$')

    def test_today_local_format(self):
        import re
        self.assertRegex(util.today_local(), r'^\d{4}-\d{2}-\d{2}$')

    def test_seconds_until_midnight_range(self):
        self.assertTrue(0 < util.seconds_until_midnight() <= 86400)


class UtilCmdTest(unittest.TestCase):
    def test_run_cmd_success(self):
        result = util.run_cmd(['/bin/echo', 'hello'])
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.strip(), 'hello')

    def test_run_cmd_nonzero_no_raise(self):
        result = util.run_cmd(['/usr/bin/python3', '-c', 'import sys; sys.exit(3)'])
        self.assertEqual(result.returncode, 3)


class UtilJsonTest(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())

    def test_read_missing_returns_default(self):
        self.assertIsNone(util.read_json_file(self.tmp / 'missing.json'))
        self.assertEqual(util.read_json_file(self.tmp / 'missing.json', default={}), {})

    def test_read_broken_returns_default(self):
        broken = self.tmp / 'broken.json'
        broken.write_text('{not json', encoding='utf-8')
        self.assertIsNone(util.read_json_file(broken))

    def test_roundtrip(self):
        target = self.tmp / 'state.json'
        util.write_json_file(target, {'date': '2026-08-30', 'ok': True})
        self.assertEqual(util.read_json_file(target), {'date': '2026-08-30', 'ok': True})

    def test_write_failure_silent(self):
        util.write_json_file(self.tmp / 'no' / 'such' / 'dir.json', {'a': 1})  # 目录不存在，应静默


class UtilMiscTest(unittest.TestCase):
    def test_strip_ansi(self):
        self.assertEqual(util.strip_ansi('\x1b[31mred\x1b[0m plain'), 'red plain')

    def test_append_api_log(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_logs = pathlib.Path(tmp)
            with mock.patch('unified_daemon.util.config.API_LOGS', fake_logs):
                util.append_api_log(19531, 'line-one')
                util.append_api_log(19531, 'line-two')
            content = (fake_logs / '19531.log').read_text(encoding='utf-8')
            self.assertEqual(content.splitlines(), ['line-one', 'line-two'])


if __name__ == '__main__':
    unittest.main()
