"""个股财报三表 + 业绩腿：输出与旧实现逐字段一致，口径计算不变。

基准怎么来的：把改造前的 `financial.py`、`fundamental.py`、`quote.py` 三份原文放进一个
legacy 目录（`~/AI/.tmp/financial-parity.py`），只把 `quote.http_get` 换成"按 URL 读 fixture"，
其余逻辑一行不动跑出旧输出。这样"报表挑哪些行""一句话怎么写""衍生比例怎么算"都是旧实现
的真实结果，不是照着新代码写的期望值。

三张表的原始响应为了进仓库做了瘦身：只留脚本真正读的列 + 3 期（行数少但字段齐，
`digest` 的"缺列跳过"分支另有单测）。
"""
import json
import pathlib
import unittest
from unittest import mock

from guard.ports.quotes import eastmoney
from guard.services import financials

FIX = pathlib.Path(__file__).resolve().parent / 'fixtures' / 'market'
FIXTURES = {
    'RPT_F10_FINANCE_MAINFINADATA': 'f10_mainfinadata_600519.json',
    'RPT_F10_FINANCE_GINCOME': 'f10_income_600519.json',
    'RPT_F10_FINANCE_GBALANCE': 'f10_balance_600519.json',
    'RPT_F10_FINANCE_GCASHFLOW': 'f10_cashflow_600519.json',
}


def _rows(report):
    return json.loads((FIX / FIXTURES[report]).read_text(encoding='utf-8'))['result']['data']


def _fake_securities(report, sec, page_size=1, **kw):
    return _rows(report)[:page_size]


class ParityTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(eastmoney, 'securities', _fake_securities)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_三表输出与旧实现逐字段一致(self):
        got = financials.report('600519', periods=3)
        want = json.loads((FIX / 'expected_financial_600519.json').read_text(encoding='utf-8'))
        self.assertEqual(got, want)

    def test_摘要字段比业绩腿少一个扣非同比(self):
        got = financials.report('600519', periods=3)['summary']
        self.assertNotIn('deductProfitYoyPct', got, '多给字段就改了对外形状')
        self.assertEqual(len(got), 9)
        self.assertEqual(got['reportName'], '2026三季报')

    def test_symbol_带市场前缀(self):
        self.assertEqual(financials.report('600519', periods=3)['symbol'], 'sh600519')
        self.assertEqual(financials.report('000001', periods=3)['symbol'], 'sz000001')

    def test_期数超过_12_被夹住(self):
        seen = []

        def spy(report, sec, page_size=1, **kw):
            if 'MAINFINADATA' not in report:   # 摘要固定取 1 期，不参与夹取
                seen.append(page_size)
            return _rows(report)[:page_size]

        with mock.patch.object(eastmoney, 'securities', spy):
            financials.report('600519', periods=99)
        self.assertEqual(seen, [12, 12, 12])

    def test_只取指定表_非法表名回落成三张(self):
        got = financials.report('600519', periods=3, tables=['balance'])
        self.assertEqual(list(got['statements']), ['balance'])
        self.assertEqual(list(financials.report('600519', periods=3,
                                                tables=['nope'])['statements']),
                         ['income', 'balance', 'cashflow'])

    def test_某张表为空只标_empty_不整体报错(self):
        def empty_cash(report, sec, page_size=1, **kw):
            return [] if 'GCASHFLOW' in report else _rows(report)[:page_size]

        with mock.patch.object(eastmoney, 'securities', empty_cash):
            got = financials.report('600519', periods=3)
        self.assertTrue(got['ok'])
        self.assertTrue(got['statements']['cashflow']['empty'])
        self.assertEqual(got['statements']['cashflow']['rows'], [])

    def test_摘要失败不拖垮三表(self):
        def fail_summary(report, sec, page_size=1, **kw):
            if 'MAINFINADATA' in report:
                raise RuntimeError('摘要挂了')
            return _rows(report)[:page_size]

        with mock.patch.object(eastmoney, 'securities', fail_summary):
            got = financials.report('600519', periods=3)
        self.assertIn('error', got['summary'])
        self.assertEqual(len(got['statements']['income']['rows']), 3)


class DigestTest(unittest.TestCase):
    def test_缺列自动跳过(self):
        rows = [{'REPORT_DATE_NAME': '2026三季报', 'NOTICE_DATE': '2026-10-31 00:00:00',
                 'TOTAL_OPERATE_INCOME': 1.0, 'BASIC_EPS': 2.0}]
        item = financials.digest(rows, 'income')[0]
        self.assertEqual(item['营业总收入'], 1.0)
        self.assertEqual(item['基本每股收益'], 2.0)
        self.assertNotIn('营业成本', item)

    def test_空值不落行(self):
        rows = [{'REPORT_DATE_NAME': '2026三季报', 'NOTICE_DATE': None,
                 'TOTAL_OPERATE_INCOME': None}]
        item = financials.digest(rows, 'income')[0]
        self.assertIsNone(item['noticeDate'])
        self.assertNotIn('营业总收入', item)

    def test_非数值不当数字用(self):
        rows = [{'REPORT_DATE_NAME': 'x', 'TOTAL_OPERATE_INCOME': '—'}]
        self.assertNotIn('营业总收入', financials.digest(rows, 'income')[0])


class DeriveTest(unittest.TestCase):
    def test_三个比例都是纯口径计算(self):
        latest = {
            'income': {'营业总收入': 1000.0, '营业成本': 600.0, '归母净利润': 100.0},
            'balance': {'总资产': 2000.0, '总负债': 500.0},
            'cashflow': {'经营现金流净额': 130.0},
        }
        self.assertEqual(financials.derive(latest),
                         {'grossMarginPct': 40.0, 'debtRatioPct': 25.0, 'ocfToProfit': 1.3})

    def test_缺项时不算而不是拿_0_顶(self):
        self.assertEqual(financials.derive({'balance': {'总资产': 2000.0}}), {})

    def test_净利润为零时不除(self):
        latest = {'cashflow': {'经营现金流净额': 130.0}, 'income': {'归母净利润': 0.0}}
        self.assertNotIn('ocfToProfit', financials.derive(latest))


class PlainTest(unittest.TestCase):
    def test_一句话带营收与净利同比(self):
        plain = financials._plain({'reportPeriod': '2026三季报', '营业总收入': 1.332e11,
                                   '归母净利润': 6.4e10, '归母净利同比%': -0.2})
        self.assertEqual(plain, '2026三季报营业总收入 1332.0 亿；归母净利 640.0 亿（同比 -0.2%）')

    def test_没有归母净利就不提这一句(self):
        plain = financials._plain({'reportPeriod': '2026三季报', '营业总收入': 1e8})
        self.assertNotIn('归母净利', plain)

    def test_完全没有数据时给一句话(self):
        self.assertEqual(financials._plain({}), '三大报表未返回数据')


class ShellTest(unittest.TestCase):
    def test_命令行参数翻成入参(self):
        import importlib.util
        script = pathlib.Path(__file__).resolve().parents[1] / 'scripts' / 'market' / 'financial.py'
        spec = importlib.util.spec_from_file_location('financial_shell', script)
        shell = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(shell)
        with mock.patch.object(shell, 'report', lambda *a, **kw: {'ok': True, 'kw': kw}), \
                mock.patch('builtins.print') as out:
            shell.main(['600519', '--periods', '2', '--tables', 'income,balance'])
        payload = json.loads(out.call_args[0][0])
        self.assertEqual(payload['kw'], {'periods': 2, 'tables': ['income', 'balance']})


if __name__ == '__main__':
    unittest.main()
