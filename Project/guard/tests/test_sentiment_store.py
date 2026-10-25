"""sentiment_store：SQLite 样本库的写入/读取/覆盖（不碰网络）。"""
import os
import pathlib
import sys
import tempfile
import unittest

os.environ['GUARD_SENTIMENT_DB'] = os.path.join(tempfile.mkdtemp(), 'test-sentiment.db')
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'scripts' / 'market'))

import sentiment_store  # noqa: E402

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
        conn = sentiment_store.connect()
        try:
            sentiment_store.init(conn)
            conn.execute('DELETE FROM board_daily')
            conn.execute('DELETE FROM snapshot')
            conn.commit()
        finally:
            conn.close()

    def test_missing_db_file_reads_as_zero_history(self):
        """样本库文件被删掉后，只读路径要答"零天"，不许抛 no such table（情绪面接口 502 的根因）。"""
        fresh = os.path.join(tempfile.mkdtemp(), 'brand-new.db')
        old = sentiment_store.DB_PATH
        sentiment_store.DB_PATH = fresh
        try:
            self.assertEqual(sentiment_store.count_days(), 0)
            self.assertEqual(sentiment_store.load_history(), [])
            self.assertTrue(os.path.exists(fresh))  # 读的时候顺手把空库建回来
        finally:
            sentiment_store.DB_PATH = old

    def test_save_count_load(self):
        sentiment_store.save_snapshot('20260904', MARKET, boards(), {'boards': 1})
        sentiment_store.save_snapshot('20260903', MARKET, boards(), None)
        self.assertEqual(sentiment_store.count_days(), 2)
        self.assertEqual(sentiment_store.count_days(exclude_date='20260904'), 1)
        hist = sentiment_store.load_history(exclude_date='20260904')
        self.assertEqual([h['date'] for h in hist], ['20260903'])
        dims = hist[0]['boards']['BK1']
        self.assertEqual(dims['heat'], 30)
        self.assertEqual(dims['spread'], 100)
        self.assertAlmostEqual(dims['leekTalk'], 2.0)

    def test_same_date_overwrites_without_duplicate(self):
        sentiment_store.save_snapshot('20260905', MARKET, boards(posts=1), None)
        sentiment_store.save_snapshot('20260905', MARKET, boards(posts=99), None)
        self.assertEqual(sentiment_store.count_days(), 1)
        hist = sentiment_store.load_history()
        self.assertEqual([h['date'] for h in hist], ['20260905'])
        self.assertEqual(hist[0]['boards']['BK1']['heat'], 119)


if __name__ == '__main__':
    unittest.main()
