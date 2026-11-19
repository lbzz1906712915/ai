"""b.ai 每日余额基线：今日消耗的差值基准（全部离线，不碰 ~/.guard、不打上游）。"""
import datetime
import pathlib
import tempfile
import unittest
from unittest import mock

from guard import bai_quota, config, util


class BaiBaselineBase(unittest.TestCase):
    def setUp(self):
        self._tmp = pathlib.Path(tempfile.mkdtemp())
        self.file = self._tmp / 'bai-quota-baseline.json'
        p = mock.patch.object(config, 'BAI_BASELINE_FILE', self.file)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(mock.patch.stopall)

    def _write_anchor(self, date, credits=100, source='snapshot', data=None):
        util.write_json_file(self.file, {'date': date, 'at': 1.0, 'source': source,
                                         'credits': credits, 'data': data})

    def _yesterday(self):
        return (datetime.date.today() - datetime.timedelta(days=1)).isoformat()


class SnapshotTest(BaiBaselineBase):
    def test_snapshot_records_today_anchor_with_raw_data(self):
        data = {'personal_balance': 13979053, 'api_key_type': 'personal', 'active_status': 'active'}
        with mock.patch.object(bai_quota, 'read_balance', lambda **kw: {'ok': True, 'data': data}):
            out = bai_quota.snapshot(mock.Mock())
        self.assertTrue(out['ok'])
        self.assertFalse(out.get('skipped'))
        state = util.read_json_file(self.file)
        self.assertEqual(state['date'], util.today_local())
        self.assertEqual(state['source'], 'snapshot')
        self.assertEqual(state['credits'], 13979053)
        # 上游回包原样落盘：折算口径归 App，守护不替它算
        self.assertEqual(state['data'], data)
        self.assertTrue(bai_quota.anchored_today())

    def test_snapshot_keeps_existing_anchor_of_today(self):
        """当天已有基线就不动它——基线的定义是当天最早一次余额。"""
        self._write_anchor(util.today_local(), credits=555)
        called = []
        with mock.patch.object(bai_quota, 'read_balance',
                               lambda **kw: called.append(1) or {'ok': True, 'data': {}}):
            out = bai_quota.snapshot(mock.Mock())
        self.assertTrue(out['ok'])
        self.assertTrue(out['skipped'])
        self.assertEqual(called, [])
        self.assertEqual(util.read_json_file(self.file)['credits'], 555)

    def test_snapshot_failure_writes_nothing(self):
        with mock.patch.object(bai_quota, 'read_balance',
                               lambda **kw: {'ok': False, 'error': 'URLError: 代理不通'}):
            out = bai_quota.snapshot(mock.Mock())
        self.assertFalse(out['ok'])
        self.assertIn('代理不通', out['result'])
        self.assertFalse(self.file.exists())

    def test_snapshot_replaces_stale_anchor(self):
        self._write_anchor(self._yesterday(), credits=999)
        with mock.patch.object(bai_quota, 'read_balance',
                               lambda **kw: {'ok': True, 'data': {'personal_balance': 42}}):
            bai_quota.snapshot(mock.Mock())
        state = util.read_json_file(self.file)
        self.assertEqual(state['date'], util.today_local())
        self.assertEqual(state['credits'], 42)


class BaselineTest(BaiBaselineBase):
    def test_no_anchor_today_is_null_not_zero(self):
        """今天没基线就老实回 null，不许编一个 0 当基线（那会把今日消耗算成全额）。"""
        out = bai_quota.baseline()
        self.assertTrue(out['ok'])
        for key in ('date', 'at', 'source', 'credits', 'data'):
            self.assertIsNone(out[key], key)
        self.assertFalse(self.file.exists())

    def test_stale_anchor_is_not_today(self):
        self._write_anchor(self._yesterday(), credits=999)
        self.assertIsNone(bai_quota.baseline()['credits'])
        self.assertFalse(bai_quota.anchored_today())

    def test_today_anchor_is_returned(self):
        self._write_anchor(util.today_local(), credits=777, data={'personal_balance': 777})
        out = bai_quota.baseline()
        self.assertEqual(out['credits'], 777)
        self.assertEqual(out['date'], util.today_local())
        self.assertEqual(out['data'], {'personal_balance': 777})


class AnchorFromAppTest(BaiBaselineBase):
    def test_fills_when_missing(self):
        out = bai_quota.anchor_from_app(1234)
        self.assertEqual(out['credits'], 1234)
        self.assertEqual(out['source'], 'first-read')
        self.assertEqual(util.read_json_file(self.file)['source'], 'first-read')

    def test_never_overwrites_earlier_anchor(self):
        self._write_anchor(util.today_local(), credits=100, source='snapshot')
        out = bai_quota.anchor_from_app(50)
        self.assertEqual(out['credits'], 100)
        self.assertEqual(out['source'], 'snapshot')

    def test_ignores_non_numeric_credits(self):
        for bad in (None, '1234', True, {}):
            self.assertIsNone(bai_quota.anchor_from_app(bad)['credits'])
        self.assertFalse(self.file.exists())

    def test_floats_are_truncated_to_int(self):
        out = bai_quota.anchor_from_app(1234.9)
        self.assertEqual(out['credits'], 1234)
        self.assertIsInstance(util.read_json_file(self.file)['credits'], int)


class ReadBalanceTest(BaiBaselineBase):
    def test_missing_key_is_reported_not_guessed(self):
        with mock.patch.object(config, 'provider_api_key', lambda pid: ''):
            out = bai_quota.read_balance()
        self.assertFalse(out['ok'])
        self.assertIn('未配置', out['error'])

    def _conn(self, payload=b'', connect_error=None):
        """打桩 http.client.HTTPSConnection：read_balance 现在是显式 CONNECT 隧道
        （走本机 Clash，见 bai_quota 模块注释），不再用 urllib——2026-11-15 起按连接打桩。"""
        resp = mock.MagicMock()
        resp.read.return_value = payload
        conn = mock.MagicMock()
        conn.getresponse.return_value = resp
        if connect_error is not None:
            conn.connect.side_effect = connect_error
        return conn

    def test_http_failure_is_reported(self):
        conn = self._conn(connect_error=OSError('TLS 握手失败'))
        with mock.patch.object(config, 'provider_api_key', lambda pid: 'sk-x'), \
             mock.patch('http.client.HTTPSConnection', return_value=conn):
            out = bai_quota.read_balance()
        self.assertFalse(out['ok'])
        self.assertIn('TLS', out['error'])

    def test_403_shape_is_reported(self):
        payload = b'{"success":false,"message":"HTTP node only allows access to inference API paths"}'
        with mock.patch.object(config, 'provider_api_key', lambda pid: 'sk-x'), \
             mock.patch('http.client.HTTPSConnection', return_value=self._conn(payload)):
            out = bai_quota.read_balance()
        self.assertFalse(out['ok'])
        self.assertIn('inference API paths', out['error'])

    def test_ok_returns_raw_data(self):
        payload = b'{"success":true,"data":{"personal_balance":7,"api_key_type":"personal"}}'
        with mock.patch.object(config, 'provider_api_key', lambda pid: 'sk-x'), \
             mock.patch('http.client.HTTPSConnection', return_value=self._conn(payload)):
            out = bai_quota.read_balance()
        self.assertTrue(out['ok'])
        self.assertEqual(out['data']['personal_balance'], 7)


if __name__ == '__main__':
    unittest.main()
