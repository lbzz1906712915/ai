"""A 股实时报价 stock_quote.quotes：代码归一、按代码集缓存、刷新绕过缓存。

5 秒缓存防连点打爆上游，但 refresh/force 必须绕开它实拿一次最新价，同时回写缓存。
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from guard import stock_quote  # noqa: E402


def _fake_fetch(symbols):
    out = {}
    for s in symbols:
        key = stock_quote._prefix(s)
        out[key] = {'name': f'名称{s}', 'price': 10.0, 'preClose': 9.9,
                    'change': 0.1, 'pct': 1.01, 'open': 9.95, 'high': 10.2,
                    'low': 9.8, 'time': '2026-12-17 10:00:00', 'channel': 'tencent'}
    return out


class ParseSymbolsTest(unittest.TestCase):
    def test_前缀与去重(self):
        self.assertEqual(stock_quote.parse_symbols('sh600346,600346,sz002714'),
                         ['600346', '002714'])
        self.assertEqual(stock_quote.parse_symbols(['600346', '002128']), ['600346', '002128'])

    def test_空或非法要报错(self):
        for bad in ('', ',', 'abc', '12345', '600346;rm'):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    stock_quote.parse_symbols(bad)

    def test_数量上限(self):
        with self.assertRaises(ValueError):
            stock_quote.parse_symbols([f'6{i:05d}' for i in range(stock_quote.MAX_SYMBOLS + 1)])


class QuotesCacheTest(unittest.TestCase):
    def _run(self, calls, seqs):
        """seqs 里每一项是一次 quotes() 的 (symbols, force)；calls 记外呼次数。"""

        def fetch(symbols):
            calls.append(list(symbols))
            return _fake_fetch(symbols)

        with mock.patch.object(stock_quote, 'fetch', fetch), \
                mock.patch.object(stock_quote, 'MIN_INTERVAL', 0.0), \
                mock.patch.dict(stock_quote._cache, {}, clear=True):
            return [stock_quote.quotes(s, force=f) for s, f in seqs]

    def test_default_hits_cache(self):
        calls = []
        a, b = self._run(calls, [('600346', False), ('600346', False)])
        self.assertEqual(len(calls), 1, '5 秒内同代码第二次默认读必须命中缓存')
        self.assertEqual(a['items'][0]['price'], b['items'][0]['price'])

    def test_force_refetches_and_refills_cache(self):
        calls = []
        # 默认读 → 刷新（force）实拿 → 再默认读：只该有两次外呼，
        # 第三次必须吃到 force 那一次回写的缓存。
        self._run(calls, [('600346', False), ('600346', True), ('600346', False)])
        self.assertEqual(len(calls), 2, 'force=True 不许吃缓存，但它的结果要回写缓存')

    def test_different_symbols_do_not_share_cache(self):
        calls = []
        self._run(calls, [('600346', False), ('002714', False), ('600346', False)])
        self.assertEqual(len(calls), 2, '不同代码集必须各打一次，不能拿别人的缓存顶')

    def test_items_shape(self):
        calls = []
        out = self._run(calls, [('sh600346', True)])[0]
        self.assertIs(out['ok'], True)
        self.assertTrue(out['fetchedAt'])
        it = out['items'][0]
        self.assertEqual(it['symbol'], '600346')
        for key in ('name', 'price', 'preClose', 'change', 'pct', 'open', 'high', 'low',
                    'time', 'channel'):
            self.assertIn(key, it)


if __name__ == '__main__':
    unittest.main()
