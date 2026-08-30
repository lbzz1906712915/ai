"""frp88 面板逻辑测试（mock 网络与文件，不发起真实请求）。"""
import pathlib
import tempfile
import unittest
from unittest import mock

from unified_daemon import frp88


class Frp88NoAccountTest(unittest.TestCase):
    def setUp(self):
        # 指向不存在的账号文件 → 视为未配置
        self.patcher = mock.patch('unified_daemon.frp88.config.PANEL_ACCOUNT_FILE',
                                  pathlib.Path(tempfile.mkdtemp()) / 'no-account.json')
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def test_panel_account_unconfigured(self):
        self.assertEqual(frp88.panel_account(), (None, None))

    def test_quota_unconfigured(self):
        result = frp88.tunnel_quota()
        self.assertEqual(result['ok'], False)
        self.assertEqual(result['configured'], False)

    def test_checkin_unconfigured(self):
        result = frp88.tunnel_checkin()
        self.assertEqual(result['ok'], False)
        self.assertEqual(result['configured'], False)


class Frp88CheckinStateTest(unittest.TestCase):
    def test_checkin_writes_state_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_file = pathlib.Path(tmp) / 'checkin-state.json'
            with mock.patch('unified_daemon.frp88.config.CHECKIN_STATE_FILE', state_file), \
                    mock.patch('unified_daemon.frp88.panel_account', return_value=('u', 'p')), \
                    mock.patch('unified_daemon.frp88.panel_call',
                               return_value=({'success': True, 'message': 'success'}, None)):
                result = frp88.tunnel_checkin()
            self.assertTrue(result['signed'])
            self.assertTrue(state_file.exists())
            import json
            self.assertEqual(json.loads(state_file.read_text(encoding='utf-8'))['date'],
                             frp88.util.today_local())


class Frp88DuplicateCheckinTest(unittest.TestCase):
    def test_duplicate_checkin_not_signed(self):
        # 面板返回"今日已签到"但 success 非 true → signed 应为 True（'已签到' 命中）
        with mock.patch('unified_daemon.frp88.panel_account', return_value=('u', 'p')), \
                mock.patch('unified_daemon.frp88.panel_call',
                           return_value=({'success': False, 'message': '今日已签到'}, None)):
            result = frp88.tunnel_checkin()
        self.assertTrue(result['signed'])


if __name__ == '__main__':
    unittest.main()
