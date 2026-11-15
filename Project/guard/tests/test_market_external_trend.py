"""国际趋势参考指数：分位/方向与旧实现一致，主连换月剔除口径不变。

基准来自改造前的 `external_trend.py`（连它依赖的旧 `chain_spread.fetch_daily`）+ 录好的
三类原始响应（`~/AI/.tmp/external-trend-parity.py`）。这份数据直接参与 `stock_report_core`
的外部参照评分，分位算法、窗口夹取、换月阈值（15%）都属于口径，谁动了这里会红。

两个窗口各留一份基准：默认 250（正常路径）与 500（夹到数据上限，验证切片与 chg20Pct）。
"""
import json
import pathlib
import unittest
from unittest import mock

from guard.ports import http
from guard.ports.quotes import eastmoney, sina
from guard.services import external_trend

FIX = pathlib.Path(__file__).resolve().parent / 'fixtures' / 'market'


def _read(name):
    return (FIX / name).read_text(encoding='utf-8')


def _route(url, **kw):
    """按 URL 分流到录好的原始响应。"""
    if 'kline/get' in url:
        return _read('em_kline_ndx.json')
    if 'RPT_INDUSTRY_INDEX' in url:
        return _read('dc_industry_sox.json')
    if 'getDailyKLine' in url:
        return _read(f"sina_futures_daily_{url.split('symbol=')[1]}.json")
    raise AssertionError(f'没录过这个地址：{url}')


class ParityTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(http, 'fetch', _route)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_四条腿与旧实现逐字段一致(self):
        got = external_trend.report(['nasdaq', 'sox', 'lithium', 'coal'])
        want = json.loads(_read('expected_external_trend.json'))
        self.assertEqual(got, want)

    def test_窗口_500_时切片与旧实现一致(self):
        got = external_trend.report(['nope', 'nasdaq'], window=500)
        want = json.loads(_read('expected_external_trend_unknown.json'))
        self.assertEqual(got, want)

    def test_主连带_lastDate_指数不带(self):
        got = {item['key']: item for item in
               external_trend.report(['nasdaq', 'lithium'])['indices']}
        self.assertNotIn('lastDate', got['nasdaq'])
        self.assertEqual(got['lithium']['lastDate'], '2026-11-13')

    def test_停更的动力煤如实标出数据截止日(self):
        coal = external_trend.build_index('coal')
        self.assertEqual(coal['lastDate'], '2022-12-30')
        self.assertEqual(coal['latest']['value'], 921.0)


class WindowClampTest(unittest.TestCase):
    def test_窗口夹在_60_到_500(self):
        for raw, expected in ((10, 60), (60, 60), (250, 250), (500, 500), (9999, 500)):
            with self.subTest(raw=raw):
                self.assertEqual(external_trend.report([], window=raw)['window'], expected)

    def test_窗口小于_21_根时不给_chg20(self):
        closes = [float(i) for i in range(1, 101)]
        with mock.patch.object(external_trend, '_closes', lambda key: (closes, None)):
            out = external_trend.build_index('nasdaq', window=15)
        self.assertEqual(out['window'], 15)
        self.assertIsNone(out['latest']['chg20Pct'])

    def test_不足_60_根只报数据不足_不抛异常(self):
        closes = [float(i) for i in range(1, 40)]
        with mock.patch.object(external_trend, '_closes', lambda key: (closes, None)):
            out = external_trend.build_index('nasdaq')
        self.assertIn('数据不足', out['error'])
        self.assertNotIn('latest', out)


class DropRollTest(unittest.TestCase):
    def test_换月跳变被剔除(self):
        self.assertEqual(external_trend.drop_roll([100.0, 101.0, 130.0, 131.0]), [100.0, 101.0, 131.0])

    def test_阈值是严格大于_正好_15_个百分点_保留(self):
        self.assertEqual(external_trend.drop_roll([100.0, 115.0]), [100.0, 115.0])
        self.assertEqual(external_trend.drop_roll([100.0, 115.1]), [100.0])

    def test_下跌同理(self):
        self.assertEqual(external_trend.drop_roll([100.0, 80.0, 81.0]), [100.0, 81.0])

    def test_序列首根永远保留(self):
        self.assertEqual(external_trend.drop_roll([100.0]), [100.0])


class PercentileTest(unittest.TestCase):
    def test_最高价分位_100_最低价分位_0(self):
        series = [1.0, 2.0, 3.0, 4.0]
        self.assertEqual(external_trend.percentile(series, 5.0), 100.0)
        self.assertEqual(external_trend.percentile(series, 0.5), 0.0)

    def test_相等不计数(self):
        self.assertEqual(external_trend.percentile([1.0, 1.0, 1.0], 1.0), 0.0)

    def test_保留一位小数(self):
        self.assertEqual(external_trend.percentile([1.0, 2.0, 3.0], 2.5), 66.7)


class DegradeTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(http, 'fetch', _route)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_未知键进_warnings_不静默忽略(self):
        got = external_trend.report(['nope'])
        self.assertFalse(got['ok'])
        self.assertEqual(got['warnings'][0]['code'], 'UNKNOWN_KEY')
        self.assertIn('nope', got['warnings'][0]['message'])

    def test_单条腿抓取失败不拖垮其余(self):
        real = sina.futures_daily

        def flaky(symbol):
            if symbol == 'lc0':
                raise http.FetchError('network', '超时')
            return real(symbol)

        with mock.patch.object(sina, 'futures_daily', flaky):
            got = external_trend.report(['lithium', 'aluminum'])
        self.assertTrue(got['ok'])
        self.assertEqual([i['key'] for i in got['indices']], ['aluminum'])
        self.assertEqual(got['warnings'][0]['code'], 'EXTERNAL_LITHIUM_FAILED')

    def test_空键列表照常返回空结果(self):
        got = external_trend.report(['', '  '])
        self.assertFalse(got['ok'])
        self.assertEqual(got['indices'], [])


class PortTest(unittest.TestCase):
    def test_行业指数按日期去重升序(self):
        payload = {'result': {'data': [
            {'REPORT_DATE': '2026-11-14 00:00:00', 'INDICATOR_VALUE': 2.0},
            {'REPORT_DATE': '2026-11-14 00:00:00', 'INDICATOR_VALUE': 2.5},
            {'REPORT_DATE': '2026-11-13 00:00:00', 'INDICATOR_VALUE': 1.0},
            {'REPORT_DATE': '2026-11-12 00:00:00', 'INDICATOR_VALUE': '—'},
        ]}}
        with mock.patch.object(http, 'fetch_json', lambda url, **kw: payload):
            pairs = eastmoney.industry_index('EMI00055562')
        self.assertEqual(pairs, [('2026-11-13', 1.0), ('2026-11-14', 2.0)])

    def test_期货日K清洗字段并升序(self):
        body = 'var _data=([{"d":"2026-11-13","c":"90580"},{"d":"2026-11-12","c":"90900"},' \
               '{"d":"2026-11-11","c":"--"}]);'
        with mock.patch.object(http, 'fetch', lambda url, **kw: body):
            rows = sina.futures_daily('lc0')
        self.assertEqual(rows, [{'date': '2026-11-12', 'close': 90900.0},
                                {'date': '2026-11-13', 'close': 90580.0}])

    def test_期货日K全是脏行时报错(self):
        body = 'var _data=([{"d":"2026-11-13","c":"--"}]);'
        with mock.patch.object(http, 'fetch', lambda url, **kw: body):
            with self.assertRaises(http.FetchError):
                sina.futures_daily('lc0')


class ShellTest(unittest.TestCase):
    def test_命令行_keys_原样传进业务层(self):
        import importlib.util
        script = pathlib.Path(__file__).resolve().parents[1] / 'scripts' / 'market' / 'external_trend.py'
        spec = importlib.util.spec_from_file_location('external_trend_shell', script)
        shell = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(shell)
        with mock.patch.object(shell, 'report',
                               mock.Mock(side_effect=lambda keys, **kw: {'ok': True, 'keys': keys, **kw})) as spy, \
                mock.patch('builtins.print') as out:
            shell.main(['--keys', 'nasdaq, sox', '--window', '120'])
        payload = json.loads(out.call_args[0][0])
        self.assertEqual(payload['keys'], ['nasdaq', 'sox'])
        self.assertEqual(payload['window'], 120)
        self.assertEqual(spy.call_args[1]['window'], 120)


if __name__ == '__main__':
    unittest.main()
