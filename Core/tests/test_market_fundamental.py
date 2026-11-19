"""个股业绩腿：评分口径与旧实现一致，摘要字段两处（fundamental / financial）同源。

基准来自改造前的 `fundamental.py` + 录好的东财 F10 原始响应（`~/AI/.tmp/fundamental-parity.py`）。
评分是**买卖判断的原料**，谁动了分档边界（-30/0/20/50/100、营收 ±10 的辅助修正）这里会红。
"""
import json
import pathlib
import unittest
from unittest import mock

from guard.ports import http
from guard.ports.quotes import eastmoney
from guard.services import fundamentals

FIX = pathlib.Path(__file__).resolve().parent / 'fixtures' / 'market'


def _row():
    return json.loads((FIX / 'f10_mainfinadata_600519.json').read_text(encoding='utf-8'))


class ParityTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(eastmoney, 'securities',
                                    lambda report, sec, **kw: _row()['result']['data'])
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_完整输出与旧实现逐字段一致(self):
        got = fundamentals.report('600519')
        want = json.loads((FIX / 'expected_fundamental_600519.json').read_text(encoding='utf-8'))
        self.assertEqual(got, want)

    def test_摘要字段与评分取同一行(self):
        got = fundamentals.summary('600519')
        self.assertEqual(got['reportName'], '2026三季报')
        self.assertEqual(got['noticeDate'], '2026-10-31')
        self.assertEqual(got['profitYuan'], 64467425981.95)
        self.assertEqual(got['deductProfitYoyPct'], -0.55007489361)
        self.assertEqual(fundamentals.score_profit(got['profitYuan'], got['profitYoyPct'],
                                                   got['revenueYoyPct']), 0.0)

    def test_没数据时抛业务异常而不是返回空字典(self):
        with mock.patch.object(eastmoney, 'securities', lambda *a, **kw: []):
            self.assertIsNone(fundamentals.summary('600519'))
            with self.assertRaises(fundamentals.NoFinancialData):
                fundamentals.report('600519')

    def test_北交所与深市后缀(self):
        self.assertEqual(fundamentals.secucode('600519')[2], '600519.SH')
        self.assertEqual(fundamentals.secucode('000001')[2], '000001.SZ')
        self.assertEqual(fundamentals.secucode('830799')[2], '830799.BJ')
        self.assertEqual(fundamentals.secucode('sh600519')[2], '600519.SH')


class ScoreTest(unittest.TestCase):
    """分档表逐格钉死：这几档就是"综合评级里个股业绩占 20%"的全部依据。"""

    def test_亏损直接负满(self):
        self.assertEqual(fundamentals.score_profit(-1e8, 50), -1.0)
        self.assertEqual(fundamentals.score_profit(-1e8, None), -1.0)

    def test_盈利按同比增速分档(self):
        cases = [(120, 1.0), (100, 1.0), (80, 0.75), (50, 0.75), (30, 0.5), (20, 0.5),
                 (10, 0.25), (0, 0.25), (-1, 0.0), (-30, 0.0), (-31, -0.5), (-90, -0.5)]
        for yoy, expected in cases:
            with self.subTest(yoy=yoy):
                self.assertEqual(fundamentals.score_profit(1e8, yoy), expected)

    def test_没有同比时给弱正(self):
        self.assertEqual(fundamentals.score_profit(1e8, None), 0.25)

    def test_营收同比做加减四分之一(self):
        self.assertEqual(fundamentals.score_profit(1e8, 30, 10), 0.75)   # 0.5 + 0.25
        self.assertEqual(fundamentals.score_profit(1e8, 30, -10), 0.25)  # 0.5 - 0.25
        self.assertEqual(fundamentals.score_profit(1e8, 30, 9.9), 0.5)   # 不到 10 不动

    def test_上下封顶不越界(self):
        self.assertEqual(fundamentals.score_profit(1e8, 200, 50), 1.0)
        self.assertEqual(fundamentals.score_profit(-1e8, 0, -50), -1.0)

    def test_净利缺失时不给分(self):
        self.assertIsNone(fundamentals.score_profit(None, 30))


class PlainTest(unittest.TestCase):
    """一句话描述：亏损必须写"亏损"，否则读报告的人会把负号看漏。"""

    def test_亏损写明亏损(self):
        text = fundamentals._plain('2026三季报', -1.2e8, -35.2)
        self.assertIn('亏损', text)
        self.assertIn('-35.2%', text)

    def test_亏损且无同比(self):
        self.assertIn('亏损', fundamentals._plain('2026年报', -1.2e8, None))

    def test_盈利给同比(self):
        self.assertEqual(fundamentals._plain('2026三季报', 6.4e10, 12.3),
                         '2026三季报归母净利 640.0 亿元（同比 +12.3%）')

    def test_净利缺失不崩(self):
        """旧实现这里会 TypeError（None / 1e8），改成一语气提示。"""
        self.assertIn('未披露', fundamentals._plain('2026三季报', None, None))


if __name__ == '__main__':
    unittest.main()
