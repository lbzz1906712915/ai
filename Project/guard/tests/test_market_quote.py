"""A 股行情：新实现必须与旧实现逐字段一致（基准由旧代码 + 录好的渠道原始响应生成）。

基准文件 `tests/fixtures/market/expected_quote_600519.json` 的来历：改造前用旧 `quote.py`
的同一批函数、喂同一份渠道响应跑出来的完整输出。只摘掉时间戳——那是采样时刻，不是口径。
这样"重写"才有可比性：谁把 PE 的除以 100 去掉、谁把盘中累计量当成全天量，这里立刻红。
"""
import datetime
import json
import pathlib
import tempfile
import unittest
from unittest import mock

from guard.ports import http, store as store_port
from guard.ports.quotes import tencent
from guard.services import quotes

FIX = pathlib.Path(__file__).resolve().parent / 'fixtures' / 'market'
EXPECTED = FIX / 'expected_quote_600519.json'
TZ = quotes.TZ
NOW = datetime.datetime(2026, 11, 15, 13, 16, 5, tzinfo=TZ)


def _fixture_text(name):
    return (FIX / name).read_text(encoding='utf-8')


def _text_router(url, **kw):
    """文本接口：东财估值/实时、腾讯/新浪行情。"""
    if 'hq.sinajs.cn' in url:
        return ('var hq_str_sh600519="贵州茅台,1404.00,1410.27,1435.26,1437.69,1394.00,0,0,'
                '4178000,5954834070";')
    if 'fields=f43' in url:
        return _fixture_text('rt_eastmoney_600519.json')
    if 'fields=f57' in url:
        return _fixture_text('val_eastmoney_600519.json')
    raise AssertionError(f'这条测试没录过该地址：{url}')


def _json_router(url, **kw):
    if 'push2his.eastmoney.com' in url:
        return json.loads(_fixture_text('kline_eastmoney_600519.json'))
    if 'web.ifzq.gtimg.cn' in url:
        return json.loads(_fixture_text('intraday_tencent_sh600519.json'))
    if 'fields=f43' in url or 'fields=f57' in url:
        return json.loads(_text_router(url))
    raise AssertionError(f'这条测试没录过该地址：{url}')


def _jsonp_router(url, **kw):
    raise AssertionError(f'不该走新浪 JSONP：{url}')


def _strip_time(payload):
    payload = json.loads(json.dumps(payload))
    payload.pop('fetchedAt', None)
    payload.get('query', {}).pop('fetchedAt', None)
    payload.get('realtime', {}).pop('asOf', None)
    payload.get('summary', {}).pop('asOf', None)
    return payload


class _Base(unittest.TestCase):
    def setUp(self):
        self.store = store_port.Store(pathlib.Path(tempfile.mkdtemp()) / 'cache.sqlite')

    def _patch(self, fetch=_text_router, fetch_json=_json_router, fetch_jsonp=_jsonp_router):
        patcher = mock.patch.multiple(http, fetch=fetch, fetch_json=fetch_json,
                                      fetch_jsonp=fetch_jsonp)
        patcher.start()
        self.addCleanup(patcher.stop)


class QuoteParityTest(_Base):
    def test_与旧实现逐字段一致(self):
        self._patch()
        got = quotes.quote('600519', all_=True, intraday=True, kline_n=20,
                           use_cache=False, now=NOW)
        want = json.loads(EXPECTED.read_text(encoding='utf-8'))
        self.assertEqual(_strip_time(got), _strip_time(want))


class QuoteBehaviourTest(_Base):
    def test_东财实时挂了自动降级新浪(self):
        def fetch_json(url, **kw):
            if 'fields=f43' in url:
                raise http.FetchError('network', '超时')
            return _json_router(url, **kw)

        self._patch(fetch_json=fetch_json)
        got = quotes.quote('600519', use_cache=False, store=self.store, now=NOW)
        self.assertEqual(got['realtime']['chan'], 'sina')
        self.assertEqual(got['summary']['price'], 1435.26)
        self.assertEqual(got['summary']['todayCumulativeVolumeShares'], 4178000.0)

    def test_三渠道全挂给rtErrors而不是抛异常(self):
        def boom(*a, **kw):
            raise http.FetchError('network', '全挂了')

        self._patch(fetch=boom, fetch_json=boom)
        got = quotes.quote('600519', use_cache=False, store=self.store, now=NOW)
        self.assertNotIn('realtime', got)
        self.assertEqual(len(got['rtErrors']), 3)
        self.assertIn('sina', got['rtErrors'][1])

    def test_估值两渠道全挂只标记错误不炸整单(self):
        def fetch_json(url, **kw):
            if 'fields=f57' in url or 'qt.gtimg.cn' in url:
                raise http.FetchError('network', '挂了')
            return _json_router(url, **kw)

        self._patch(fetch_json=fetch_json)
        got = quotes.quote('600519', use_cache=False, store=self.store, now=NOW)
        self.assertEqual(got['valuation']['error'], '估值渠道均失败')
        self.assertTrue(got['valuation']['detail'])
        self.assertEqual(got['realtime']['price'], 1435.26, '估值挂了不该影响实时')

    def test_缓存命中不再发请求(self):
        calls = []

        def fetch(url, **kw):
            calls.append(url)
            return _text_router(url, **kw)

        def fetch_json(url, **kw):
            calls.append(url)
            return _json_router(url, **kw)

        self._patch(fetch=fetch, fetch_json=fetch_json)
        first = quotes.quote('600519', use_cache=True, store=self.store, now=NOW)
        after_first = len(calls)
        second = quotes.quote('600519', use_cache=True, store=self.store, now=NOW)
        self.assertEqual(len(calls), after_first, '第二次应当全部命中缓存')
        self.assertTrue(second['realtime']['cached'])
        self.assertEqual(first['valuation']['peTtm'], second['valuation']['peTtm'])

    def test_分时保留累计口径(self):
        self._patch()
        got = quotes.quote('600519', intraday=True, use_cache=False, store=self.store, now=NOW)
        first_row = got['intraday']['rows'][0]
        self.assertEqual(first_row['t'], '0930')
        self.assertEqual(first_row['cumVolumeShares'], first_row['cumVol'] * 100)
        self.assertIn('累计', got['intraday']['scope'])


class QuotePureTest(unittest.TestCase):
    # norm 的市场推断表在 tests/test_quote_norm.py，那边按代码段逐类断言，不在这里重复

    def test_手与股不混读(self):
        """东财/腾讯给的是「手」，新浪给的是「股」——统一口径后才允许对外比较。"""
        lots = quotes.standardize_output({'realtime': {'vol': 100, 'volUnit': '手'}}, NOW)
        shares = quotes.standardize_output({'realtime': {'vol': 100, 'volUnit': '股'}}, NOW)
        self.assertEqual(lots['summary']['todayCumulativeVolumeShares'], 10000)
        self.assertEqual(lots['realtime']['volumeLots'], 100)
        self.assertEqual(shares['summary']['todayCumulativeVolumeShares'], 100)

    def test_交易时段判定(self):
        def at(y, m, d, hh, mm):
            return datetime.datetime(y, m, d, hh, mm, tzinfo=TZ)

        self.assertEqual(quotes.market_session(at(2026, 11, 13, 10, 0)), 'trading')
        # 午休落在「收盘待更新」区间，这是旧口径，不是笔误：午休时东财的当日累计仍是不完整的
        self.assertEqual(quotes.market_session(at(2026, 11, 13, 12, 0)), 'post_close_pending')
        self.assertEqual(quotes.market_session(at(2026, 11, 13, 15, 10)), 'post_close_pending')
        self.assertEqual(quotes.market_session(at(2026, 11, 15, 10, 0)), 'closed')

    def test_北交所secid沿用旧口径(self):
        self.assertEqual(quotes.secid_of('sh', '600519'), '1.600519')
        self.assertEqual(quotes.secid_of('sz', '000001'), '0.000001')
        self.assertEqual(quotes.secid_of('bj', '920118'), '0.920118')


if __name__ == '__main__':
    unittest.main()
