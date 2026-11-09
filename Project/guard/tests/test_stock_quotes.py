"""首页行情卡数据源 stock_quote.quotes 的缓存口径。

5 秒缓存防连点打爆上游，但行情卡左上角的「刷新」钮（2026-11-09 用户定）必须绕开它：
force=True 实拿一次最新价，同时回写缓存，别把刚拿到的价丢掉。
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from guard import stock_quote  # noqa: E402

_STOCKS = [{'id': 'hengli', 'name': '恒力石化', 'symbol': '600346', 'reportKind': 'hengli'}]


def _fake_fetch(symbols):
    return {'sh600346': {'price': 16.62, 'preClose': 16.7, 'change': -0.08,
                         'pct': -0.48, 'name': '恒力石化', 'time': '2026-11-09 11:20:00',
                         'channel': 'tencent'}}


class QuotesCacheTest(unittest.TestCase):
    def _run(self, calls, seq):
        """seq 里每一项是一次 quotes() 调用的 force 参数；calls 记外呼次数。"""

        def fetch(symbols):
            calls.append(list(symbols))
            return _fake_fetch(symbols)

        with mock.patch.object(stock_quote, 'tracked_stocks', lambda: list(_STOCKS)), \
                mock.patch.object(stock_quote, 'fetch', fetch), \
                mock.patch.object(stock_quote, 'MIN_INTERVAL', 0.0), \
                mock.patch.dict(stock_quote._cache, {'at': 0.0, 'data': None}, clear=False):
            return [stock_quote.quotes(force=f) for f in seq]

    def test_default_hits_cache(self):
        calls = []
        a, b = self._run(calls, [False, False])
        self.assertEqual(len(calls), 1, '5 秒内第二次默认读必须命中缓存')
        self.assertEqual(a['items'][0]['price'], b['items'][0]['price'])

    def test_force_refetches_and_refills_cache(self):
        calls = []
        # 默认读 → 刷新钮（force）实拿 → 再默认读：只该有两次外呼，
        # 第三次必须吃到 force 那一次回写的缓存
        self._run(calls, [False, True, False])
        self.assertEqual(len(calls), 2, 'force=True 不许吃缓存，但它的结果要回写缓存')

    def test_items_shape_unchanged(self):
        calls = []
        out = self._run(calls, [True])[0]
        it = out['items'][0]
        for key in ('id', 'name', 'symbol', 'price', 'preClose', 'change', 'pct', 'time', 'channel'):
            self.assertIn(key, it)
        self.assertTrue(out['fetchedAt'])


if __name__ == '__main__':
    unittest.main()
