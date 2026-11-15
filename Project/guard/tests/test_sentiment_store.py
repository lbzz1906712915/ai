"""情绪面样本库（`guard.ports.series.SentimentSamples`）：写入/读取/覆盖（不碰网络）。"""
import os
import pathlib
import sys
import tempfile
import unittest

from guard.ports.series import SentimentSamples

os.environ.setdefault('GUARD_SENTIMENT_DB',
                      os.path.join(tempfile.mkdtemp(), 'test-sentiment.db'))

MARKET = {'up': 1, 'down': 2, 'flat': 3, 'turnover': 4.0,
          'limitUp': 5, 'limitDown': 6, 'upRatio': 0.3}


def boards(posts=10):
    return [{'code': 'BK1', 'name': '农业', 'kind': 'industry', 'pctChg': 1.0, 'turnover': 10.0,
             'turnoverShare': 0.1, 'mainNet': 1.0, 'mainNetShare': 0.01,
             'retailNet': -1.0, 'retailNetShare': -0.01,
             'guba': {'postsToday': posts, 'totalReplies': 20, 'totalReads': 100,
                      'negTitleRatio': 0.1, 'replyShare': 0.2}}]


class SentimentStoreTest(unittest.TestCase):
    def setUp(self):
        self.store = SentimentSamples()
        conn = self.store.connect()
        try:
            conn.execute('DELETE FROM board_daily')
            conn.execute('DELETE FROM snapshot')
            conn.commit()
        finally:
            conn.close()

    def test_missing_db_file_reads_as_zero_history(self):
        """样本库文件被删掉后，只读路径要答"零天"，不许抛 no such table（情绪面接口 502 的根因）。"""
        fresh = os.path.join(tempfile.mkdtemp(), 'brand-new.db')
        store = SentimentSamples(fresh)
        self.assertEqual(store.count_days(), 0)
        self.assertEqual(store.load_history(), [])
        self.assertTrue(os.path.exists(fresh))  # 读的时候顺手把空库建回来

    def test_save_count_load(self):
        self.store.save_snapshot('20260904', MARKET, boards(), {'boards': 1})
        self.store.save_snapshot('20260903', MARKET, boards(), None)
        self.assertEqual(self.store.count_days(), 2)
        self.assertEqual(self.store.count_days(exclude_date='20260904'), 1)
        hist = self.store.load_history(exclude_date='20260904')
        self.assertEqual([h['date'] for h in hist], ['20260903'])
        dims = hist[0]['boards']['BK1']
        self.assertEqual(dims['heat'], 30)
        self.assertEqual(dims['spread'], 100)
        self.assertAlmostEqual(dims['leekTalk'], 2.0)

    def test_same_date_overwrites_without_duplicate(self):
        self.store.save_snapshot('20260905', MARKET, boards(posts=1), None)
        self.store.save_snapshot('20260905', MARKET, boards(posts=99), None)
        self.assertEqual(self.store.count_days(), 1)
        hist = self.store.load_history()
        self.assertEqual([h['date'] for h in hist], ['20260905'])
        self.assertEqual(hist[0]['boards']['BK1']['heat'], 119)


class EnvOverrideTest(unittest.TestCase):
    def test_环境变量能改库位置(self):
        fresh = os.path.join(tempfile.mkdtemp(), 'env-override.db')
        old = os.environ.get('GUARD_SENTIMENT_DB')
        os.environ['GUARD_SENTIMENT_DB'] = fresh
        try:
            self.assertEqual(SentimentSamples().count_days(), 0)
            self.assertTrue(os.path.exists(fresh))
        finally:
            if old is None:
                os.environ.pop('GUARD_SENTIMENT_DB', None)
            else:
                os.environ['GUARD_SENTIMENT_DB'] = old


class ForwardingShellTest(unittest.TestCase):
    """`scripts/market/sentiment_store.py` 还在被 sentiment_fetch 用裸名 import，转发不许断。"""

    def test_旧名字转发到端口(self):
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'scripts' / 'market'))
        try:
            import sentiment_store
        finally:
            sys.path.pop(0)
        self.assertIsInstance(sentiment_store.count_days(), int)
        conn = sentiment_store.connect()
        try:
            self.assertEqual(conn.execute('SELECT COUNT(*) n FROM snapshot').fetchone()['n'],
                             sentiment_store.count_days())
        finally:
            conn.close()


if __name__ == '__main__':
    unittest.main()
