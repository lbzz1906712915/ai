"""quote.norm 市场推断测试：沪市基金/转债、北交所代码不得误判深市。

背景：2026-09-09 裸代码 512880/518880（沪市 ETF）被旧规则判成 sz，
三个实时渠道全部失败；旧规则只认 6/9 开头归沪市。
"""
import pathlib
import sys
import unittest

# 2026-11-15 口径没变，实现从 scripts/market/quote.py 搬到了 guard/services/quotes.py
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from guard.services import quotes as quote  # noqa: E402


class NormMarketTest(unittest.TestCase):
    def test_sh_funds_and_convertibles(self):
        for code in ('512880', '518880', '510300', '588000', '560010'):
            self.assertEqual(quote.norm(code), ('sh', code), code)
        for code in ('110059', '113050', '118041'):
            self.assertEqual(quote.norm(code), ('sh', code), code)

    def test_sh_stocks_unchanged(self):
        for code in ('600346', '601318', '688111', '900901'):
            self.assertEqual(quote.norm(code), ('sh', code), code)

    def test_sz_codes_unchanged(self):
        for code in ('159559', '300750', '000001', '123456', '127045', '200012'):
            self.assertEqual(quote.norm(code), ('sz', code), code)

    def test_beijing_exchange(self):
        for code in ('430047', '832735', '873223', '920000'):
            self.assertEqual(quote.norm(code), ('bj', code), code)

    def test_explicit_prefix_wins(self):
        self.assertEqual(quote.norm('SH512880'), ('sh', '512880'))
        self.assertEqual(quote.norm('sz159559'), ('sz', '159559'))
        self.assertEqual(quote.norm('bj430047'), ('bj', '430047'))


if __name__ == '__main__':
    unittest.main()
