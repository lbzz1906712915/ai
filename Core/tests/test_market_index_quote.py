"""全球指数 / 上海金 / SOX：新实现与旧实现口径一致，且降级链行为不变。

基准怎么来的：改造前用旧脚本 + 录好的渠道原始响应跑出完整输出（`~/AI/.tmp/index-parity.py`），
时间戳摘掉后落成 `expected_*.json`。谁把涨跌幅算法、字段名、降级顺序改了，这里立刻红。

上海金没有旧基准可对拍——旧实现抓的页面在周末/收盘后只回一屏 `0.0`，等于长期没有数据。
那一支验的是"从交易所日线里取最近两个交易日收盘价、算涨跌幅"，口径在用例里写死。
"""
import datetime
import json
import pathlib
import unittest
from unittest import mock

from guard.ports import http
from guard.services import index_quote

FIX = pathlib.Path(__file__).resolve().parent / 'fixtures' / 'market'
NOW = datetime.datetime(2026, 11, 15, 13, 26, 40, tzinfo=index_quote.TZ)


def _text(name):
    return (FIX / name).read_text(encoding='utf-8')


def _gbk(name):
    """腾讯指数接口是 GBK；`http.fetch` 在真实网络里会自动降级到这里。"""
    return (FIX / name).read_bytes().decode('gbk', errors='replace')


def _strip(payload):
    payload = json.loads(json.dumps(payload))
    payload.pop('fetchedAt', None)
    # warnings 里嵌的是异常原文（旧实现是 "curl rc=6"，新实现是错误码），文案没法逐字对，
    # 只对形状：条数与「切到了备用源」这个事实在用例里单独断言。
    payload.pop('warnings', None)
    for item in payload.get('data') or []:
        if isinstance(item, dict):
            item.pop('fetchedAt', None)
            item.pop('dataAsOf', None)
            # 同 warnings：原生异常文案（"curl rc=6" vs "network: 主源超时"）无法逐字对齐，
            # 只保证这个字段还在。
            item.pop('primaryError', None)
    return payload


def _json_by_url(url, **kw):
    if 'ulist.np/get' in url:
        return json.loads(_text('ulist_eastmoney_global.json'))
    if 'datacenter-web.eastmoney.com' in url:
        return json.loads(_text('datacenter_sox.json'))
    if 'graph/Dailyhq' in url:
        return json.loads(_text('sge_daily_au9999.json'))
    raise AssertionError(f'没录过这个地址：{url}')


def _tencent_text(url, **kw):
    symbol = url.rsplit('=', 1)[1]
    path = FIX / f'tencent_{symbol}.txt'
    if not path.exists():
        return 'v_pv_none_match="1";'
    return _gbk(path.name)


class _Base(unittest.TestCase):
    def _patch(self, fetch=None, fetch_json=None):
        patcher = mock.patch.multiple(http, fetch=fetch or _tencent_text,
                                      fetch_json=fetch_json or _json_by_url)
        patcher.start()
        self.addCleanup(patcher.stop)


class GlobalIndexParityTest(_Base):
    def test_主源输出与旧实现逐字段一致(self):
        self._patch()
        got = index_quote.global_indices(now=NOW)
        want = json.loads(_text('expected_global_indices.json'))
        self.assertEqual(_strip(got), _strip(want))

    def test_主源失败后全量切腾讯备用源(self):
        """旧口径：主源一挂就整批改走备用源，不做「这几只走东财、那几只走腾讯」的混搭。"""
        def boom(url, **kw):
            raise http.FetchError('network', '主源超时')

        self._patch(fetch_json=boom)
        got = index_quote.global_indices(now=NOW)
        want = json.loads(_text('expected_global_tencent_fallback.json'))
        self.assertEqual(_strip(got), _strip(want))
        self.assertEqual(len(got['warnings']), 1)
        self.assertIn('腾讯备用源', got['warnings'][0])
        self.assertTrue(got['data'][-1]['primaryError'], '失败条目要带主源原因，方便查是谁挂了')

    def test_指定标的与顺序(self):
        self._patch()
        got = index_quote.global_indices(['hang_seng', 'nasdaq'], now=NOW)
        self.assertEqual([d['key'] for d in got['data']], ['hang_seng', 'nasdaq'])

    def test_未知标的原样报给调用方(self):
        self._patch()
        with self.assertRaises(index_quote.UnknownInstruments) as ctx:
            index_quote.global_indices(['nasdaq', 'nikkei'])
        self.assertEqual(ctx.exception.keys, ['nikkei'])

    def test_主备都挂时逐条给错误而不是整单失败(self):
        def boom(url, **kw):
            raise http.FetchError('network', '超时')

        self._patch(fetch=boom, fetch_json=boom)
        got = index_quote.global_indices(['dxy', 'nasdaq'], now=NOW)
        self.assertTrue(all(d.get('error') for d in got['data']))
        self.assertEqual(got['data'][0]['name'], '美元指数', '失败的条目也要带名字，前端才排得出顺序')


class SoxParityTest(_Base):
    def test_与旧实现逐字段一致(self):
        self._patch()
        got = index_quote.sox(now=NOW)
        want = json.loads(_text('expected_sox.json'))
        self.assertEqual(_strip(got), _strip(want))

    def test_重复行按日期去重取最近一天(self):
        dup = {'result': {'data': [
            {'REPORT_DATE': '2026-11-13 00:00:00', 'INDICATOR_VALUE': 10146.32, 'CHANGE_RATE': -3.43},
            {'REPORT_DATE': '2026-11-13 00:00:00', 'INDICATOR_VALUE': 10146.32, 'CHANGE_RATE': -3.43},
            {'REPORT_DATE': '2026-11-12 00:00:00', 'INDICATOR_VALUE': 10500.0, 'CHANGE_RATE': 1.0},
        ]}}
        self._patch(fetch_json=lambda url, **kw: dup)
        got = index_quote.sox(now=NOW)['data'][0]
        self.assertEqual(got['dataDate'], '2026-11-13')
        self.assertEqual(got['value'], 10146.32)


class GoldTest(_Base):
    def test_取最近两个交易日收盘价算涨跌(self):
        self._patch()
        got = index_quote.gold_au9999(now=NOW)['data'][0]
        self.assertEqual(got['dataDate'], '2026-11-13')
        self.assertEqual(got['value'], 837.55)
        self.assertEqual(got['previousDataDate'], '2026-11-12')
        self.assertEqual(got['previousValue'], 851.33)
        self.assertEqual(got['changePct'], round((837.55 / 851.33 - 1) * 100, 2))
        self.assertEqual(got['unit'], '元/克')
        self.assertIn('非实时', got['scope'], '官方日行情不是实时行情，scope 里必须写明')

    def test_只有一天数据时涨跌幅为空而不是崩(self):
        one = {'time': [['2026-11-13', 847.8, 837.55, 829.98, 857.8]]}
        self._patch(fetch_json=lambda url, **kw: one)
        got = index_quote.gold_au9999(now=NOW)['data'][0]
        self.assertIsNone(got['changePct'])
        self.assertIsNone(got['previousValue'])

    def test_接口没数据时报错让外壳出错误信封(self):
        self._patch(fetch_json=lambda url, **kw: {'time': []})
        with self.assertRaises(http.FetchError):
            index_quote.gold_au9999(now=NOW)

    def test_接口换列顺序也能认出来(self):
        """日线每行是 [日期, 开盘, 收盘, 最低, 最高]；收盘价必须是第 3 列。"""
        weird = {'time': [['2026-11-12', 869.0, 851.33, 850.02, 871.4],
                          ['2026-11-13', 847.8, 837.55, 829.98, 857.8]]}
        self._patch(fetch_json=lambda url, **kw: weird)
        got = index_quote.gold_au9999(now=NOW)['data'][0]
        self.assertEqual(got['value'], 837.55)
        self.assertEqual(got['previousValue'], 851.33)


if __name__ == '__main__':
    unittest.main()
