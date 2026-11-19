"""ETF 动向：份额差、分篮汇总、量能倍数、降级路径（大部分用例不联网）。

容易改坏的三处都钉住了：
- 份额变化要用「上一披露日」那条，不能用当天（`before_date` 排除当日）；
- `amountVs20dAvg` 的分母是最近 20 个交易日、且不含当日；
- 库里没有上一披露日时给 null + coldstart warning，不许拿 0 冒充。

新旧对拍（`ParityTest`）用改造前 `etf_flows.py` 跑出的基准，需要真实录制的东财原始响应：
东财 push2/push2his 对这个出口 IP 的风控断连（curl 52，README 记的 2026-09 老问题）在
2026-11-15 重写当天一直没恢复，录制脚本留在 `~/AI/.tmp/record-etf-flows.py`，
fixture 一录到就自动生效（skip 条件看文件在不在，不用改代码）。
"""
import datetime
import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

from guard.ports import http, series
from guard.ports.quotes import eastmoney
from guard.services import etf_flows as etf

FIX = pathlib.Path(__file__).resolve().parent / 'fixtures' / 'market'
CODES = ('510300', '159915')
PARITY_FIXTURES = [f'em_etf_{c}_{k}.json' for c in CODES for k in ('snap', 'fflow', 'kline')]
PARITY_READY = all((FIX / name).exists() for name in PARITY_FIXTURES) and \
    (FIX / 'expected_etf_flows.json').exists()

# ---- 离线用的合成响应：字段位置与东财真实响应一致（f84 份、f43 元 …）----
SNAP = {'f58': '测试ETF', 'f43': 4.083, 'f170': -0.75,
        'f84': 458.18e8, 'f116': 1870.7e8}          # 4.083 元 × 458.18 亿份 ≈ 1870.7 亿元
FFLOW_MAIN = [0.0] * 15 + [1.0e8] * 4 + [-3.18e8]    # 20 天，最后一天主力净流出 3.18 亿
FFLOW_XLARGE = [0.0] * 15 + [1.0e8] * 4 + [-2.0e8]
KLINE_AMOUNT = [8.72e9] * 20 + [3.489e9]             # 21 天：当日 34.89 亿，前 20 日均 87.2 亿


def _dates(n, last='2026-11-13'):
    end = datetime.date.fromisoformat(last)
    return [(end - datetime.timedelta(days=n - 1 - i)).isoformat() for i in range(n)]


FFLOW_DATES = _dates(len(FFLOW_MAIN))
KLINE_DATES = _dates(len(KLINE_AMOUNT))


def _fake(url, **kw):
    if 'stock/get' in url:
        return json.dumps({'data': dict(SNAP)})
    if 'fflow' in url:
        rows = [f'{d},{m},-1,0,0,{x},0,0,0,0,0,4.083,-0.75'
                for d, m, x in zip(FFLOW_DATES, FFLOW_MAIN, FFLOW_XLARGE)]
        return json.dumps({'data': {'klines': rows}})
    if 'kline/get' in url:
        rows = [f'{d},4.0,4.083,4.1,3.9,1e8,{amt},0'
                for d, amt in zip(KLINE_DATES, KLINE_AMOUNT)]
        return json.dumps({'data': {'klines': rows}})
    raise AssertionError(f'没路由这个地址：{url}')


def _read(name):
    return (FIX / name).read_text(encoding='utf-8')


def _route(url, **kw):
    """按 URL 分流到录好的原始响应（顺序要紧：fflow 的 URL 里也含 kline/get）。"""
    sid = url.split('secid=')[1].split('&')[0]
    code = sid.split('.')[-1]
    if 'stock/get' in url:
        return _read(f'em_etf_{code}_snap.json')
    if 'fflow' in url:
        return _read(f'em_etf_{code}_fflow.json')
    if 'kline/get' in url:
        return _read(f'em_etf_{code}_kline.json')
    raise AssertionError(f'没录过这个地址：{url}')


class _DbCase(unittest.TestCase):
    """每个用例一个全新的库文件：环境变量每次连接时读，不用重载模块。"""

    def setUp(self):
        self.db = os.path.join(tempfile.mkdtemp(), 'etf.db')
        self._old = os.environ.get('GUARD_ETF_DB')
        os.environ['GUARD_ETF_DB'] = self.db
        self.addCleanup(self._restore)

    def _restore(self):
        if self._old is None:
            os.environ.pop('GUARD_ETF_DB', None)
        else:
            os.environ['GUARD_ETF_DB'] = self._old

    def _seed(self, shares, code='510300', trade_date='20261112'):
        series.EtfShares().upsert([{'trade_date': trade_date, 'code': code, 'name': 'x',
                                   'shares': shares, 'close': 4.0, 'amount': 1.0}])


@unittest.skipUnless(PARITY_READY, '东财 push2 风控断连，原始响应未录（脚本见 ~/AI/.tmp）')
class ParityTest(_DbCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(http, 'fetch', _route)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_只读输出与旧实现逐字段一致(self):
        got = etf.report(','.join(CODES), days=20)
        want = json.loads(_read('expected_etf_flows.json'))
        for payload in (got, want):
            payload.pop('fetchedAt', None)
        self.assertEqual(got, want)

    def test_入库输出与旧实现逐字段一致(self):
        snap = {code: json.loads(_read(f'em_etf_{code}_snap.json'))['data'] for code in CODES}
        series.EtfShares().upsert([
            {'trade_date': '20261112', 'code': '510300', 'name': snap['510300'].get('f58'),
             'shares': float(snap['510300']['f84']) - 1.2e8, 'close': 4.0, 'amount': 1.0e9},
            {'trade_date': '20261112', 'code': '159915', 'name': snap['159915'].get('f58'),
             'shares': float(snap['159915']['f84']) + 5.0e7, 'close': 2.0, 'amount': 8.0e8},
        ])
        got = etf.report(','.join(CODES), days=20, do_store=True)
        want = json.loads(_read('expected_etf_flows_store.json'))
        for payload in (got, want):
            payload.pop('fetchedAt', None)
        self.assertEqual(got, want)

    def test_入库后份额日序列多一天(self):
        self._seed(1.0)
        self.assertEqual(series.EtfShares().days_count(), 1)
        etf.report('510300', days=20, do_store=True)
        self.assertEqual(series.EtfShares().days_count(), 2)


class BuildItemTest(_DbCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(http, 'fetch', _fake)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_主力资金与量能倍数按口径换算(self):
        item = etf.report('510300', days=20)['items'][0]
        self.assertEqual(item['tradeDate'], '2026-11-13')
        self.assertAlmostEqual(item['mainNetTodayYi'], -3.18)
        self.assertAlmostEqual(item['mainNet5dYi'], 0.82)      # 四个 1 亿 − 3.18 亿
        self.assertAlmostEqual(item['mainNetNdYi'], 0.82)
        self.assertAlmostEqual(item['xlargeNet5dYi'], 2.0)
        self.assertAlmostEqual(item['amountTodayYi'], 34.89)
        self.assertAlmostEqual(item['amountVs20dAvg'], 0.4)
        self.assertEqual(len(item['series']), 20)

    def test_份额变化取更早那条_排除当日(self):
        self._seed(SNAP['f84'] - 1.5e8, trade_date='20261110')
        self._seed(SNAP['f84'] - 9.9e8, trade_date='20261113')  # 当日：不许拿来比
        item = etf.report('510300', days=5)['items'][0]
        self.assertEqual(item['shareHistDays'], 1)
        self.assertAlmostEqual(item['shareChgWan'], 15000.0, places=1)
        self.assertAlmostEqual(item['netSubEstYi'], 6.12, places=2)  # 1.5 亿份 × 4.083 元

    def test_库为空时份额变化为_null_并给冷启动提示(self):
        payload = etf.report('510300', days=5)
        item = payload['items'][0]
        self.assertIsNone(item['shareChgWan'])
        self.assertIsNone(item['netSubEstYi'])
        self.assertEqual(item['shareHistDays'], 0)
        self.assertTrue(any('etf-db-coldstart' in w for w in payload['warnings']))

    def test_库坏了只影响份额段_其余照常(self):
        broken = mock.Mock()
        broken.history.side_effect = RuntimeError('disk I/O error')
        with mock.patch.object(etf.series, 'EtfShares', lambda *a, **kw: broken):
            payload = etf.report('510300', days=5)
        self.assertTrue(payload['ok'])
        self.assertTrue(any(w.startswith('etf-db-unavailable') for w in payload['warnings']))
        self.assertIsNotNone(payload['items'][0]['mainNet5dYi'])


class BasketTest(unittest.TestCase):
    def _item(self, code, **kw):
        base = {'code': code, 'basket': '沪深300', 'sharesYi': 100.0, 'marketCapYi': 400.0,
                'mainNetTodayYi': 1.0, 'mainNet5dYi': 2.0, 'mainNetNdYi': 3.0,
                'shareChgWan': 100.0, 'netSubEstYi': 0.5, 'amountTodayYi': 10.0}
        base.update(kw)
        return base

    def test_分篮只统计篮子内的代码(self):
        items = [self._item('510300'), self._item('510310', mainNet5dYi=1.0),
                 self._item('159915', basket='创业板')]
        rows = {b['name']: b for b in etf.basket_totals(items)}
        self.assertEqual(rows['沪深300']['codes'], ['510300', '510310'])
        self.assertAlmostEqual(rows['沪深300']['mainNet5dYi'], 3.0)
        self.assertAlmostEqual(rows['创业板']['mainNet5dYi'], 2.0)

    def test_缺字段的标的不进分母(self):
        items = [self._item('510300', mainNetTodayYi=None), self._item('510310', mainNetTodayYi=2.0)]
        row = etf.basket_totals(items)[0]
        self.assertAlmostEqual(row['mainNetTodayYi'], 2.0)

    def test_全空字段给_null_不报错(self):
        items = [self._item('510050', basket='上证50', mainNetTodayYi=None, mainNet5dYi=None,
                            shareChgWan=None, netSubEstYi=None)]
        row = etf.basket_totals(items)[0]
        self.assertIsNone(row['mainNet5dYi'])
        self.assertIsNone(row['shareChgSumWan'])

    def test_空篮子跳过(self):
        names = [b['name'] for b in etf.basket_totals([self._item('510300')])]
        self.assertEqual(names, ['沪深300'])


class SummarizeTest(unittest.TestCase):
    def test_有份额变化时给覆盖比例(self):
        items = [{'shareChgWan': 100.0, 'netSubEstYi': 0.5, 'mainNetTodayYi': 1.0,
                  'mainNet5dYi': 2.0, 'sharesYi': 50.0},
                 {'shareChgWan': None, 'netSubEstYi': None, 'mainNetTodayYi': None,
                  'mainNet5dYi': None, 'sharesYi': 50.0}]
        text = etf.summarize(items, [{'name': '沪深300', 'mainNet5dYi': 2.0}])
        self.assertIn('覆盖 1/2 只', text)
        self.assertIn('净申购估算 +0.5 亿', text)
        self.assertIn('分篮：沪深300 近5日 +2.0 亿', text)

    def test_没有份额历史时说未积累(self):
        items = [{'shareChgWan': None, 'netSubEstYi': None, 'mainNetTodayYi': None,
                  'mainNet5dYi': None, 'sharesYi': 30.0}]
        text = etf.summarize(items, [])
        self.assertIn('份额日序列未积累', text)
        self.assertIn('状态描述非买卖指令', text)


class DegradeTest(_DbCase):
    def test_单只抓不到只跳这一只(self):
        def flaky(url, **kw):
            if 'secid=0.159915' in url:
                raise http.FetchError('network', '超时')
            return _fake(url, **kw)

        with mock.patch.object(http, 'fetch', flaky):
            payload = etf.report(','.join(CODES), days=5)
        self.assertTrue(payload['ok'])
        self.assertEqual([x['code'] for x in payload['items']], ['510300'])
        self.assertTrue(payload['warnings'][0].startswith('etf-partial:159915'))

    def test_全部失败给错误码(self):
        with mock.patch.object(http, 'fetch', side_effect=http.FetchError('network', '超时')):
            payload = etf.report(','.join(CODES), days=5)
        self.assertFalse(payload['ok'])
        self.assertEqual(payload['error'], 'ALL_SYMBOLS_FAILED')
        self.assertEqual(len(payload['warnings']), 2)

    def test_天数夹在_5_到_60(self):
        with mock.patch.object(http, 'fetch', _fake):
            for raw, expected in ((1, 5), (5, 5), (20, 20), (60, 60), (999, 60)):
                with self.subTest(raw=raw):
                    self.assertEqual(etf.report('510300', days=raw)['days'], expected)


class PortTest(unittest.TestCase):
    def test_secid_按代码首位分市场(self):
        self.assertEqual(etf.secid('510300'), '1.510300')
        self.assertEqual(etf.secid('588000'), '1.588000')
        self.assertEqual(etf.secid('159915'), '0.159915')
        self.assertEqual(etf.secid('510050'), '1.510050')

    def test_快照响应为空时报错而不是给零(self):
        with mock.patch.object(http, 'fetch_json', lambda url, **kw: {'data': None}):
            with self.assertRaises(http.FetchError):
                eastmoney.etf_snapshot('1.510300')

    def test_资金流留空的收盘与涨跌幅给_null(self):
        klines = ['2026-11-13,-1000.0,-500.0,-300.0,-200.0,120.0,80.0,40.0,0.0,0.0,1200.0,,',
                  '2026-11-12,-2000.0,-800.0,-700.0,-500.0,90.0,60.0,30.0,0.0,0.0,1300.0,4.05,-1.2']
        with mock.patch.object(http, 'fetch_json',
                               lambda url, **kw: {'data': {'klines': klines}}):
            rows = eastmoney.fflow('1.510300', 20)
        self.assertIsNone(rows[0]['close'])
        self.assertIsNone(rows[0]['chgPct'])
        self.assertEqual(rows[0]['mainNet'], -1000.0)
        self.assertEqual(rows[0]['xlargeNet'], 120.0)
        self.assertEqual(rows[1]['close'], 4.05)
        self.assertEqual(rows[1]['xlargeNet'], 90.0)


class EtfSharesStoreTest(_DbCase):
    def test_同一天覆盖不新增行(self):
        store = series.EtfShares()
        row = {'trade_date': '20261113', 'code': '510300', 'name': '沪深300ETF',
               'shares': 1.0, 'close': 4.0, 'amount': 10.0}
        store.upsert([row])
        store.upsert([dict(row, shares=2.0)])
        hist = store.history('510300')
        self.assertEqual(len(hist), 1)
        self.assertEqual(hist[0]['shares'], 2.0)

    def test_before_date_排除当日及以后(self):
        store = series.EtfShares()
        store.upsert([{'trade_date': d, 'code': '510300', 'name': 'x', 'shares': float(i),
                       'close': 1.0, 'amount': 1.0}
                      for i, d in enumerate(('20261110', '20261111', '20261112'))])
        self.assertEqual([r['trade_date'] for r in store.history('510300', before_date='20261112')],
                         ['20261111', '20261110'])
        self.assertEqual(len(store.history('510300', limit=1)), 1)


class ShellTest(unittest.TestCase):
    def _shell(self):
        import importlib.util
        script = pathlib.Path(__file__).resolve().parents[1] / 'scripts' / 'market' / 'etf_flows.py'
        spec = importlib.util.spec_from_file_location('etf_flows_shell', script)
        shell = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(shell)
        return shell

    def test_参数原样传进业务层_并把_ok_翻译成退出码(self):
        shell = self._shell()
        with mock.patch.object(shell, 'report',
                               mock.Mock(return_value={'ok': True, 'days': 20})) as spy, \
                mock.patch('builtins.print'):
            self.assertEqual(shell.main(['--symbols', '510300, 159915', '--days', '15',
                                         '--store']), 0)
        self.assertEqual(spy.call_args[0][0], '510300, 159915')
        self.assertEqual(spy.call_args[1], {'days': 15, 'do_store': True})

    def test_失败时退出码_1(self):
        shell = self._shell()
        with mock.patch.object(shell, 'report', mock.Mock(return_value={'ok': False})), \
                mock.patch('builtins.print'):
            self.assertEqual(shell.main([]), 1)


if __name__ == '__main__':
    unittest.main()
