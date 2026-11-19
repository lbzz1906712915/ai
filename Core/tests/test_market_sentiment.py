"""情绪面/资金面：板块资金流口径、股吧讨论聚合、历史分位、样本库与降级路径。

真实 fixture 有两份（可录的就这两个腿，push2/clist 与 push2his 对这出口 IP 断连）：
- `guba_bk0433.html`：板块吧列表页原始 HTML（2026-11-15 录），解析器改版就会在这里炸；
- `em_zt_pool.json`：涨停池原始响应（`tc=37`、`qdate=20261113`），验「用上游回的交易日」这条。
资金流那两条腿用合成响应测口径（字段位置与真实响应一致）。
"""
import json
import os
import pathlib
import re
import tempfile
import unittest
from unittest import mock

from guard.ports import guba as guba_port
from guard.ports import http, series
from guard.ports.quotes import eastmoney
from guard.services import sentiment

FIX = pathlib.Path(__file__).resolve().parent / 'fixtures' / 'market'

BOARD = {'f12': 'BK0433', 'f14': '农牧饲渔', 'f3': 1.23,
         'f6': 1.0e9, 'f62': 5.0e7, 'f78': -2.0e7, 'f84': -1.0e7}
MARKET_TURNOVER = 4.0e10


def _db_case(cls):
    """每个用例一个新库文件：series 端口每次连接时读环境变量。"""

    class _Case(cls):
        def setUp(self):
            self.db = os.path.join(tempfile.mkdtemp(), 'sentiment.db')
            self._old = os.environ.get('GUARD_SENTIMENT_DB')
            os.environ['GUARD_SENTIMENT_DB'] = self.db
            self.addCleanup(self._restore)

        def _restore(self):
            if self._old is None:
                os.environ.pop('GUARD_SENTIMENT_DB', None)
            else:
                os.environ['GUARD_SENTIMENT_DB'] = self._old

    return _Case


def _diff_rows():
    return [{'f12': '000001', 'f14': '上证指数', 'f104': '2,000', 'f105': '3000', 'f106': '100',
             'f6': '2.5e10'},
            {'f12': '399001', 'f14': '深证成指', 'f104': 0, 'f105': 0, 'f106': 0,
             'f6': '1.5e10'}]


def _patch_upstream(test, industries=None, concepts=None, diff=None,
                    zt=(37, '20261113'), dt=(5, '20261113'), guba_rows=None):
    """把四条上游全部换成本地函数：任何用例都不联网。"""
    patches = [
        mock.patch.object(eastmoney, 'board_flows',
                          side_effect=lambda t: ([BOARD] if industries is None else industries)
                          if t == '2' else ([] if concepts is None else concepts)),
        mock.patch.object(eastmoney, 'breadth',
                          return_value=_diff_rows() if diff is None else diff),
        mock.patch.object(eastmoney, 'pool_count',
                          side_effect=lambda pool, ds: {'ZT': zt, 'DT': dt}[pool]),
    ]
    if guba_rows is not None:
        patches.append(mock.patch.object(guba_port, 'board_posts', return_value=guba_rows))
    for p in patches:
        p.start()
        test.addCleanup(p.stop)


class PortBoardFlowsTest(unittest.TestCase):
    def test_分页到_total_为止并跳过没名字的行(self):
        pages = {
            '1': {'total': 3, 'diff': [BOARD, {'f12': 'BK9999'}]},   # 第二行没有 f14
            '2': {'total': 3, 'diff': [dict(BOARD, f12='BK0475')]},
            '3': {'total': 3, 'diff': []},      # 没名字的行被跳过后凑不满 total，靠空页收尾
        }
        calls = []

        def fake(url, **kw):
            calls.append(url)
            return {'data': pages[re.search(r'[?&]pn=(\d+)', url).group(1)]}

        with mock.patch.object(http, 'fetch_json', fake):
            rows = eastmoney.board_flows('2')
        self.assertEqual([r['f12'] for r in rows], ['BK0433', 'BK0475'])
        # 空页会再从备用节点问一次，所以按「问过哪几页」断言，不数请求数
        self.assertEqual(sorted({re.search(r'pn=(\d+)', c).group(1) for c in calls}),
                         ['1', '2', '3'])

    def test_主节点断连时切备用节点(self):
        seen = []

        def fake(url, **kw):
            seen.append(url.split('/')[2])
            if 'push2delay' in url:
                raise http.FetchError('network', '断连')
            return {'data': {'total': 1, 'diff': [BOARD]}}

        with mock.patch.object(http, 'fetch_json', fake):
            rows = eastmoney.board_flows('2')
        self.assertEqual([r['f12'] for r in rows], ['BK0433'])
        self.assertEqual(seen, ['push2delay.eastmoney.com', 'push2.eastmoney.com'])

    def test_fs_过滤器保留加号编码(self):
        urls = []
        with mock.patch.object(http, 'fetch_json',
                               lambda url, **kw: urls.append(url) or {'data': {'total': 1, 'diff': [BOARD]}}):
            eastmoney.board_flows('3')
        self.assertIn('fs=m:90+t:3+f:!50', urls[0])

    def test_宽度接口挂了给空列表而不是抛错(self):
        with mock.patch.object(http, 'fetch_json', side_effect=http.FetchError('network', '断连')):
            self.assertEqual(eastmoney.breadth(), [])

    def test_涨跌停池取上游回的实际交易日(self):
        payload = json.loads((FIX / 'em_zt_pool.json').read_text(encoding='utf-8'))
        with mock.patch.object(http, 'fetch_json', return_value=payload):
            self.assertEqual(eastmoney.pool_count('ZT', '20261114'), (37, '20261113'))

    def test_涨跌停池没数据给空(self):
        with mock.patch.object(http, 'fetch_json', return_value={'data': None}):
            self.assertIsNone(eastmoney.pool_count('ZT', '20261114')[0])


class PortGubaTest(unittest.TestCase):
    def test_真实列表页解析出帖子行(self):
        html = (FIX / 'guba_bk0433.html').read_text(encoding='utf-8')
        with mock.patch.object(http, 'fetch', return_value=html):
            rows = guba_port.board_posts('BK0433')
        self.assertEqual(len(rows), 80)
        self.assertEqual(rows[0]['title'][:4], '11.1')
        self.assertEqual(rows[0]['read'], 1716)
        self.assertEqual(rows[0]['date'], '11-13')

    def test_万为单位与数字单元格(self):
        html = ('<div class="read">1.2万</div></td><td><div class="reply">3</div></td>'
                '<td><div class="title"><a href="/news,1.html">标题</a>'
                '<div class="update">11-13 09:31</div></div>')
        with mock.patch.object(http, 'fetch', return_value=html):
            rows = guba_port.board_posts('BK0433')
        self.assertEqual(rows, [{'title': '标题', 'read': 12000, 'reply': 3, 'date': '11-13'}])

    def test_数字解析不出来丢这一行不崩(self):
        html = ('<div class="read">坏数据</div></td><td><div class="reply">3</div></td>'
                '<td><div class="title"><a href="/x">标题</a><div class="update">11-13 09:31</div></div>')
        with mock.patch.object(http, 'fetch', return_value=html):
            self.assertEqual(guba_port.board_posts('BK0433'), [])

    def test_抓不到就是空列表(self):
        with mock.patch.object(http, 'fetch', side_effect=http.FetchError('network', '断连')):
            self.assertEqual(guba_port.board_posts('BK0433'), [])


class BoardEntryTest(unittest.TestCase):
    def test_占比分母是两市成交额(self):
        row = sentiment.board_entry(BOARD, '2', MARKET_TURNOVER)
        self.assertEqual(row['code'], 'BK0433')
        self.assertEqual(row['kind'], 'industry')
        self.assertEqual(row['turnover'], 1.0e9)
        self.assertAlmostEqual(row['turnoverShare'], 0.025, places=6)
        self.assertAlmostEqual(row['mainNetShare'], 0.05, places=4)
        self.assertEqual(row['retailNet'], -3.0e7)          # 中单 + 小单
        self.assertAlmostEqual(row['retailNetShare'], -0.03, places=4)

    def test_概念板块标记为_concept(self):
        self.assertEqual(sentiment.board_entry(BOARD, '3', MARKET_TURNOVER)['kind'], 'concept')

    def test_成交额为零时占比给_null(self):
        row = sentiment.board_entry(dict(BOARD, f6=0), '2', MARKET_TURNOVER)
        self.assertIsNone(row['mainNetShare'])
        self.assertIsNone(row['retailNetShare'])

    def test_fnum_吃掉千分位与空值(self):
        self.assertEqual(sentiment.fnum('1,234.5'), 1234.5)
        self.assertEqual(sentiment.fnum('-2'), -2.0)
        self.assertIsNone(sentiment.fnum(None))
        self.assertIsNone(sentiment.fnum('-'))


class GubaAggregateTest(unittest.TestCase):
    def _rows(self):
        html = (FIX / 'guba_bk0433.html').read_text(encoding='utf-8')
        with mock.patch.object(http, 'fetch', return_value=html):
            return guba_port.board_posts('BK0433')

    def test_取帖子里最多的日期_并按该日聚合(self):
        agg = sentiment.guba_aggregate(self._rows())
        self.assertEqual(agg['tradeDate'], '11-06')
        self.assertEqual(agg['postsToday'], 20)
        self.assertEqual(agg['totalReplies'], 18)
        self.assertEqual(agg['totalReads'], 8440)
        self.assertEqual(agg['negTitleRatio'], 0.05)   # 20 条里 1 条带负向词
        self.assertEqual(agg['replyShare'], 0.0021)
        self.assertEqual(len(agg['sample']), 3)
        self.assertLessEqual(len(agg['sample'][0]['title']), 40)

    def test_空行给_None(self):
        self.assertIsNone(sentiment.guba_aggregate([]))

    def test_负向词按标题命中计比例(self):
        rows = [{'title': '完了，崩了', 'read': 1, 'reply': 0, 'date': '11-13'},
                {'title': '正常讨论', 'read': 1, 'reply': 0, 'date': '11-13'}]
        agg = sentiment.guba_aggregate(rows)
        self.assertEqual(agg['negTitleRatio'], 0.5)
        self.assertEqual(agg['replyShare'], 0.0)      # 没有评论时给 0，不是除零


class DimsTest(unittest.TestCase):
    def test_七个原料维度与样本库读取的键一一对应(self):
        board = sentiment.board_entry(dict(BOARD), '2', MARKET_TURNOVER)
        board['guba'] = {'postsToday': 10, 'totalReplies': 20, 'totalReads': 100,
                         'negTitleRatio': 0.1, 'replyShare': 0.2}
        dims = sentiment.raw_dims(board)
        self.assertEqual(set(dims), {'backfill', 'crowd', 'retailNet',
                                     'heat', 'spread', 'anxiety', 'leekTalk'})
        self.assertEqual(dims['heat'], 30)
        self.assertEqual(dims['spread'], 100)
        self.assertAlmostEqual(dims['leekTalk'], 2.0)

    def test_没有股吧就没有讨论维度(self):
        dims = sentiment.raw_dims(sentiment.board_entry(dict(BOARD), '2', MARKET_TURNOVER))
        self.assertEqual(set(dims), {'backfill', 'crowd', 'retailNet'})

    def test_分位样本不足五个给_null(self):
        self.assertIsNone(sentiment.pct([1, 2, 3, 4], 3))

    def test_分位按小于等于的占比(self):
        self.assertEqual(sentiment.pct([0.01, 0.02, 0.03, 0.04, 0.06], 0.05), 80.0)
        self.assertEqual(sentiment.pct([0.01, 0.02, 0.03, 0.04, 0.06], 0.07), 100.0)
        self.assertEqual(sentiment.pct([0.01, 0.02, 0.03, 0.04, 0.06], 0.005), 0.0)


class ReportTest(_db_case(unittest.TestCase)):
    def test_板块资金流空就给_UPSTREAM_EMPTY(self):
        _patch_upstream(self, industries=[])
        payload = sentiment.report()
        self.assertEqual(payload['errorCode'], 'UPSTREAM_EMPTY')
        self.assertEqual(payload['message'], '板块资金流上游未返回数据')
        self.assertEqual(payload['status'], 502)
        self.assertNotIn('boards', payload)

    def test_成交额为零也判上游空(self):
        _patch_upstream(self, diff=[{'f104': '1', 'f105': '1', 'f106': '0', 'f6': 0}])
        self.assertEqual(sentiment.report()['message'], '市场宽度上游未返回数据')

    def test_快照字段与旧口径一致(self):
        _patch_upstream(self)
        payload = sentiment.report()
        self.assertTrue(payload['ok'])
        self.assertEqual(payload['tradeDate'], '20261113')          # 来自涨停池 qdate
        self.assertEqual(payload['market']['up'], 2000)             # '2,000' 也要能转
        self.assertEqual(payload['market']['down'], 3000)
        self.assertEqual(payload['market']['flat'], 100)
        self.assertEqual(payload['market']['turnover'], 4.0e10)
        self.assertEqual(payload['market']['limitUp'], 37)
        self.assertEqual(payload['market']['limitDown'], 5)
        self.assertAlmostEqual(payload['market']['upRatio'], 0.4)
        self.assertEqual(len(payload['boards']), 1)
        self.assertFalse(payload['stored'])
        self.assertIsNone(payload['boards'][0]['proxy']['backfill'])  # 没有历史
        self.assertTrue(any('sentiment-history-building' in w for w in payload['warnings']))

    def test_不抓股吧时给提示而不是空对象(self):
        _patch_upstream(self)
        self.assertEqual(sentiment.report()['gubaMeta'],
                         {'guba': False, 'hint': '加 guba=true 抓取板块吧讨论原料'})

    def test_抓股吧后板块带上讨论维度(self):
        rows = [{'title': '正常讨论', 'read': 100, 'reply': 2, 'date': '11-13'}]
        _patch_upstream(self, guba_rows=rows)
        payload = sentiment.report(guba=True)
        self.assertEqual(payload['gubaMeta'], {'boards': 1, 'failed': 0})
        self.assertEqual(payload['boards'][0]['guba']['postsToday'], 1)
        self.assertIn('heat', payload['boards'][0]['proxy'])
        self.assertEqual(payload['boards'][0]['proxy']['heat'], None)   # 历史仍不足

    def test_股吧抓不到只记_guba_partial(self):
        _patch_upstream(self, guba_rows=[])
        payload = sentiment.report(guba=True)
        self.assertEqual(payload['gubaMeta'], {'boards': 0, 'failed': 1})
        self.assertNotIn('guba', payload['boards'][0])
        self.assertTrue(any(w.startswith('guba-partial') for w in payload['warnings']))

    def test_股吧帖日与资金流快照日不一致要提示(self):
        _patch_upstream(self, guba_rows=[{'title': 'x', 'read': 1, 'reply': 0, 'date': '11-12'}])
        payload = sentiment.report(guba=True)
        self.assertTrue(any(w.startswith('date-mismatch') and '20261112' in w
                            for w in payload['warnings']))

    def test_限制板块代码时只抓指定板块吧(self):
        concepts = [dict(BOARD, f12='BK0475', f14='银行')]
        _patch_upstream(self, concepts=concepts,
                        guba_rows=[{'title': 'x', 'read': 1, 'reply': 0, 'date': '11-13'}])
        payload = sentiment.report(guba=True, boards_filter=['BK0475'])
        got = {b['code']: 'guba' in b for b in payload['boards']}
        self.assertEqual(got, {'BK0433': False, 'BK0475': True})

    def test_store_为真才写样本_同日覆盖(self):
        _patch_upstream(self)
        sentiment.report()
        samples = series.SentimentSamples()
        self.assertEqual(samples.count_days(), 0)
        sentiment.report(store=True)
        self.assertEqual(samples.count_days(), 1)
        payload = sentiment.report(store=True)
        self.assertTrue(payload['stored'])
        self.assertEqual(payload['historyDays'], 1)
        self.assertEqual(samples.count_days(), 1)      # 同一天覆盖，不新增

    def test_样本库写坏只报警告不打断返回(self):
        _patch_upstream(self)
        with mock.patch.object(series.SentimentSamples, 'save_snapshot',
                               side_effect=RuntimeError('disk I/O error')):
            payload = sentiment.report(store=True)
        self.assertTrue(payload['ok'])
        self.assertFalse(payload['stored'])
        self.assertTrue(payload['warnings'][0].startswith('sentiment-store-failed'))

    def test_历史够五个交易日后分位有值(self):
        _patch_upstream(self)
        self._seed([0.01, 0.02, 0.03, 0.04, 0.06])   # 当日 mainNetShare 是 0.05
        payload = sentiment.report()
        self.assertEqual(payload['boards'][0]['proxy']['backfill'], 80.0)
        self.assertFalse(any('sentiment-history-building' in w for w in payload['warnings']))
        self.assertEqual(payload['boards'][0]['proxy']['crowd'], 100.0)  # 高于全部历史

    def _seed(self, main_shares):
        rows = []
        for i, share in enumerate(main_shares):
            rows.append({'code': 'BK0433', 'name': '农牧饲渔', 'kind': 'industry',
                         'pctChg': 1.0, 'turnover': 1.0e9, 'turnoverShare': 0.02 + i * 0.001,
                         'mainNet': share * 1.0e9, 'mainNetShare': share,
                         'retailNet': -1.0e7, 'retailNetShare': -0.01})
        for i in range(len(rows)):
            series.SentimentSamples().save_snapshot(
                f'2026110{i + 1}', {'up': 1, 'down': 1, 'flat': 1, 'turnover': 1.0,
                                    'limitUp': 1, 'limitDown': 1, 'upRatio': 0.5},
                [rows[i]], None)


class BackfillTest(_db_case(unittest.TestCase)):
    def setUp(self):
        super().setUp()
        self.klines = ['2026-11-12,-1000000,-200000,-300000,-400000,-100000,80,10,5,-5,10',
                       '2026-11-13,2000000,400000,600000,800000,200000,20,10,5,5,15']
        klines = self.klines
        patches = [
            mock.patch.object(eastmoney, 'board_flows',
                              side_effect=lambda t: [BOARD] if t == '2' else []),
            mock.patch.object(eastmoney, 'board_flow_history',
                              side_effect=lambda code, days: klines if code == 'BK0433' else []),
            mock.patch.object(eastmoney, 'pool_count',
                              side_effect=lambda pool, ds: (37 if pool == 'ZT' else 5, ds)),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_回填写入资金流字段与涨跌停数(self):
        payload = sentiment.backfill(days=30)
        self.assertTrue(payload['ok'])
        self.assertEqual((payload['boards'], payload['rows'], payload['days']), (1, 2, 2))
        self.assertEqual((payload['from'], payload['to']), ('20261112', '20261113'))
        self.assertEqual(payload['failed'], 0)

        hist = series.SentimentSamples().load_history()
        self.assertEqual([h['date'] for h in hist], ['20261112', '20261113'])
        dims = hist[1]['boards']['BK0433']
        self.assertAlmostEqual(dims['backfill'], 0.2)        # 主力占比 20%
        self.assertAlmostEqual(dims['retailNet'], 0.15)      # (20% + 10%) / 100 → 0.15
        self.assertNotIn('heat', dims)                       # 讨论类不可回填

    def test_一条日k都没拿到的板块计入_failed(self):
        with mock.patch.object(eastmoney, 'board_flows',
                               side_effect=lambda t: [BOARD, dict(BOARD, f12='BK9998')]
                               if t == '2' else []):
            payload = sentiment.backfill(days=5)
        self.assertEqual(payload['failed'], 1)
        self.assertEqual(payload['rows'], 2)

    def test_上游全空时不写库也不炸(self):
        with mock.patch.object(eastmoney, 'board_flows', return_value=[]):
            payload = sentiment.backfill(days=5)
        self.assertEqual((payload['boards'], payload['rows'], payload['days']), (0, 0, 0))
        self.assertIsNone(payload['from'])
        self.assertEqual(series.SentimentSamples().count_days(), 0)


class ShellTest(unittest.TestCase):
    def _shell(self):
        import importlib.util
        script = pathlib.Path(__file__).resolve().parents[1] / 'scripts' / 'market' / 'sentiment_fetch.py'
        spec = importlib.util.spec_from_file_location('sentiment_shell', script)
        shell = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(shell)
        return shell

    def test_参数原样传进业务层(self):
        shell = self._shell()
        with mock.patch.object(shell, 'report',
                               mock.Mock(return_value={'ok': True})) as spy, \
                mock.patch('builtins.print'):
            self.assertEqual(shell.main(['--guba', '--store', '--boards', 'bk0433, BK0475']), 0)
        self.assertEqual(spy.call_args[1],
                         {'guba': True, 'store': True, 'boards_filter': ['BK0433', 'BK0475']})

    def test_没有板块代码时不传空列表(self):
        shell = self._shell()
        with mock.patch.object(shell, 'report',
                               mock.Mock(return_value={'ok': True})) as spy, \
                mock.patch('builtins.print'):
            shell.main([])
        self.assertIsNone(spy.call_args[1]['boards_filter'])

    def test_backfill_天数夹在_1_到_120(self):
        shell = self._shell()
        with mock.patch.object(shell, 'backfill', mock.Mock(return_value={'ok': True})) as spy, \
                mock.patch('builtins.print'):
            shell.main(['--backfill', '--days', '999'])
            shell.main(['--backfill', '--days', '0'])
        self.assertEqual([c.args[0] for c in spy.call_args_list], [120, 1])

    def test_上游空也退出_0(self):
        shell = self._shell()
        with mock.patch.object(shell, 'report',
                               mock.Mock(return_value=sentiment.upstream_empty('上游没数据'))), \
                mock.patch('builtins.print'):
            self.assertEqual(shell.main([]), 0)


if __name__ == '__main__':
    unittest.main()
