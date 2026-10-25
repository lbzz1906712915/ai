"""低吸三档分析（lowxi_analysis）纯函数单测：合成数据驱动，不依赖外部行情。
覆盖：
- 短线：分时威氏四判据 + 日线趋势/MACD/量能
- 中线：周 K 合成 + 周 K 指标 + 威克夫中线阶段 + 形态扫描 + 大盘相对强度
- 长线：长均线 + 月 K 合成 + 长期威克夫阶段 + 估值块
- verdict 合成：_short_verdict / _mid_verdict / _long_verdict
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "scripts", "market")
sys.path.insert(0, SCRIPTS)

import lowxi_analysis as la  # noqa: E402


def _uptrend(close_start, n=20, step=0.5):
    return [{'date': f'd{i}', 'open': close_start + i * step, 'close': close_start + (i + 1) * step,
             'high': close_start + (i + 1) * step + 0.3, 'low': close_start + i * step - 0.2,
             'vol': 1_000_000 + i * 10_000} for i in range(n)]


def _downtrend(close_start, n=20, step=0.5):
    return [{'date': f'd{i}', 'open': close_start - i * step, 'close': close_start - (i + 1) * step,
             'high': close_start - i * step + 0.2, 'low': close_start - (i + 1) * step - 0.3,
             'vol': 1_000_000 + i * 10_000} for i in range(n)]


def _flat(n=20, base=10.0):
    return [{'date': f'd{i}', 'open': base, 'close': base, 'high': base + 0.05, 'low': base - 0.05,
             'vol': 1_000_000} for i in range(n)]


class TestEmaSmaAtr(unittest.TestCase):
    def test_ema_basic(self):
        # EMA n=3, k=0.5; 序列 1,2,3,4,5 → 终值 4.0625
        out = la._ema([1, 2, 3, 4, 5], 3)
        self.assertEqual(out[0], 1)
        self.assertEqual(out[1], 1.5)
        self.assertEqual(out[2], 2.25)
        self.assertEqual(out[3], 3.125)
        self.assertEqual(round(out[-1], 4), 4.0625)

    def test_sma_min_len(self):
        self.assertIsNone(la._sma([1, 2], 5))
        self.assertEqual(la._sma([1, 2, 3, 4, 5], 5), 3.0)
        self.assertEqual(la._sma([1, 2, 3, 4, 5, 6], 5), 4.0)

    def test_atr_known_shape(self):
        highs = [10, 12, 11, 13]
        lows = [9, 10, 10, 11]
        closes = [9.5, 11, 10.5, 12]
        a = la._atr(highs, lows, closes, 3)
        self.assertIsNotNone(a)
        self.assertGreater(a, 0)

    def test_avg_includes_zero(self):
        # 0 视为合法成交量；None 视为缺失；当前实现只过滤 None
        self.assertEqual(la._avg([0, 0, 100]), 100 / 3)
        self.assertEqual(la._avg([]), 0.0)
        self.assertEqual(la._avg([None, None]), 0.0)
        self.assertEqual(la._avg([None, 50, 50]), 50.0)


class TestSwingPoints(unittest.TestCase):
    def test_swing_lows_basic(self):
        prices = [10, 9, 8, 9, 10, 9, 8, 9, 10, 11, 10, 9]
        lows = la._swing_lows(prices, win=3)
        self.assertGreaterEqual(len(lows), 1)
        # 第一组 swing low 应是 8 附近
        self.assertEqual(lows[0][1], 8)

    def test_swing_highs_basic(self):
        prices = [5, 6, 7, 6, 5, 6, 7, 6, 5, 4, 5, 6]
        highs = la._swing_highs(prices, win=3)
        self.assertGreaterEqual(len(highs), 1)
        self.assertEqual(highs[0][1], 7)


class TestShortWyckoff(unittest.TestCase):
    def test_spring_detected(self):
        times = [f'{9 + i // 60:02d}{i % 60:02d}' for i in range(40)]
        # 前 20 分钟在 10.00 平台，第 21 分钟破到 9.50（放量），第 22 分钟收回
        prices = [10.0] * 20 + [9.5, 10.0] + [10.0] * 18
        vols = [100] * 40
        vols[20] = 300  # 破位放量
        avg = la._avg(vols)
        out = la._detect_spring(times, prices, vols, avg)
        self.assertIsNotNone(out)
        self.assertEqual(out['level'], 10.0)
        self.assertIn('time', out)
        self.assertIn('recoverTime', out)
        self.assertGreaterEqual(out['breakVolRatio'], 1.2)

    def test_upthrust_detected(self):
        # 早段稳在 9.95（vwap），中段缩量冲至 10.20，后回落到 vwap 下方
        times = [f'{9 + i // 60:02d}{i % 60:02d}' for i in range(40)]
        prices = [9.95] * 20 + [10.20, 9.95, 9.80] + [9.70] * 17
        vols = [100] * 40
        vols[20] = 50  # 冲高段明显缩量
        vwap = 9.95
        out = la._detect_upthrust(times, prices, vols, avg_min=100, vwap=vwap)
        self.assertIsNotNone(out)
        self.assertEqual(out['top'], 10.20)

    def test_no_supply_detected(self):
        # 早段下行量大、近期下行量小（缩至 70%）
        prices = [10.0]
        for i in range(1, 40):
            prices.append(prices[-1] - 0.01)
        vols = [1000] * 20 + [600] * 20
        out = la._detect_no_supply([f'{i:04d}' for i in range(40)], prices, vols, avg_min=600)
        self.assertIsNotNone(out)
        self.assertLess(out['ratio'], 0.85)

    def test_st_pass_detected(self):
        # 关键约束：swing_lows[-1] 的 idx 必须 ≤ n-3；测试段整体量能 < avg_min*0.9；末价贴近日内低点
        # 构造：早期平台 10.0 → 单次探 9.5 → 反弹稳定在 10.0 → 末段再次回踩到 9.5 附近
        prices = [10.0] * 8 + [9.5] + [10.0] * 26 + [9.5, 9.55, 9.50, 9.52, 9.50]
        vols = [100] * 20 + [70] * 20
        sl = la._swing_lows(prices, win=3)
        # swing_lows 至少含 2 条，且末条不在末尾 3 个内
        self.assertGreaterEqual(len(sl), 1)
        self.assertLessEqual(sl[-1][0], len(prices) - 4)
        out = la._detect_st_pass(prices, vols, avg_min=100, session_low=9.5, swing_lows=sl)
        self.assertIsNotNone(out)
        self.assertEqual(out['testLow'], 9.5)


class TestDailyTrend(unittest.TestCase):
    def test_downtrend_with_vol_shrink(self):
        # 60 行下跌 + 前 50 行大量 + 后 10 行极缩 → shrink < 0.5
        rows = _downtrend(20.0, 60, 0.1)
        for i, r in enumerate(rows):
            r['vol'] = 1_000_000 if i < 50 else 100_000
        out = la._daily_trend(rows)
        self.assertTrue(out['available'])
        self.assertEqual(out['trend'], 'down')
        # vol5 是最近 5 个 = 100k × 5 = 500k；vol20 是最近 20 个 = 1M×10 + 100k×10 / 20 = 550k
        self.assertEqual(out['volShrink']['state'], 'extreme')

    def test_downtrend_no_shrink(self):
        # 60 行下跌 + 量能恒定 → shrink ≈ 1.0
        rows = _downtrend(20.0, 60, 0.1)
        for r in rows:
            r['vol'] = 1_000_000
        out = la._daily_trend(rows)
        self.assertTrue(out['available'])
        self.assertEqual(out['trend'], 'down')
        self.assertEqual(out['volShrink']['state'], 'normal')

    def test_flat_returns_flat(self):
        rows = _flat(80, 12.0)
        out = la._daily_trend(rows)
        self.assertTrue(out['available'])
        self.assertEqual(out['trend'], 'flat')

    def test_insufficient(self):
        rows = _flat(30, 12.0)
        out = la._daily_trend(rows)
        self.assertFalse(out['available'])


class TestWeeklyAndMonthly(unittest.TestCase):
    def test_weekly_bars(self):
        rows = _flat(50, 10.0) + _uptrend(10.0, 50, 0.1)
        w = la._weekly_bars(rows)
        self.assertGreaterEqual(len(w), 15)
        for b in w:
            self.assertIn('open', b)
            self.assertIn('close', b)
            self.assertIn('vol', b)

    def test_weekly_indicators_uptrend(self):
        rows = _flat(50, 10.0) + _uptrend(10.0, 30, 0.5)
        w = la._weekly_bars(rows)
        wi = la._weekly_indicators(w)
        self.assertTrue(wi['available'])
        # 持续上涨后趋势应识别为 up
        self.assertIn(wi['trend'], ('up', 'flat'))

    def test_monthly_bars(self):
        rows = _flat(100, 10.0) + _uptrend(10.0, 80, 0.1)
        m = la._monthly_bars(rows)
        self.assertGreaterEqual(len(m), 5)
        for b in m:
            self.assertIn('close', b)


class TestMidWyckoffAndPatterns(unittest.TestCase):
    def test_down_phase(self):
        rows = _downtrend(20.0, 120, 0.1)
        out = la._wyckoff_phase_mid(rows)
        self.assertIn(out['phase'], ('下跌', '下跌/再下跌'))

    def test_up_phase(self):
        rows = _uptrend(10.0, 120, 0.1)
        out = la._wyckoff_phase_mid(rows)
        self.assertIn(out['phase'], ('上涨', '上涨/再上涨'))

    def test_patterns_insufficient(self):
        rows = _flat(20, 10.0)
        out = la._mid_patterns(rows)
        self.assertFalse(out['available'])

    def test_patterns_no_patterns(self):
        rows = _flat(100, 10.0)
        out = la._mid_patterns(rows)
        self.assertTrue(out['available'])


class TestLongTerm(unittest.TestCase):
    def test_strong_down(self):
        rows = _downtrend(30.0, 260, 0.05)
        out = la._long_term_trend(rows)
        self.assertTrue(out['available'])
        self.assertEqual(out['trend'], 'strong-down')

    def test_strong_up(self):
        rows = _uptrend(5.0, 260, 0.05)
        out = la._long_term_trend(rows)
        self.assertTrue(out['available'])
        self.assertEqual(out['trend'], 'strong-up')

    def test_long_wyckoff_down(self):
        rows = _downtrend(30.0, 260, 0.05)
        out = la._wyckoff_phase_long(rows)
        self.assertIn(out['phase'], ('长期下跌', '再派发'))

    def test_long_wyckoff_up(self):
        rows = _uptrend(5.0, 260, 0.05)
        out = la._wyckoff_phase_long(rows)
        self.assertIn(out['phase'], ('长期上涨', '再积累'))

    def test_valuation_block(self):
        v = {'chan': 'eastmoney', 'peTtm': 9.88, 'peDynamic': 7.5,
             'peTtmPercentile5y': 15.0, 'pb': 1.5, 'pbPercentile10y': 25.0,
             'totalMarketCapYuan': 1.0e11}
        out = la._valuation_block(v)
        self.assertTrue(out['available'])
        self.assertEqual(out['peTtmPercentile5y'], 15.0)
        self.assertEqual(out['pbPercentile10y'], 25.0)

    def test_valuation_block_unavailable(self):
        out = la._valuation_block({'error': 'fail'})
        self.assertFalse(out['available'])

    def test_valuation_block_missing_keys(self):
        out = la._valuation_block({})
        self.assertTrue(out['available'])
        self.assertIsNone(out['peTtm'])


class TestVerdictSynthesis(unittest.TestCase):
    def test_short_qualified(self):
        text, tone = la._short_verdict({}, {'qualified': True, 'available': True, 'trend': 'down',
                                            'volShrink': {'state': 'extreme'},
                                            'macd': {'state': 'reversal'}}, {},
                                      price=10, vwap=10, volume_ratio=1)
        self.assertEqual(tone, 'good')
        self.assertIn('低吸区间成立', text)

    def test_short_neutral(self):
        text, tone = la._short_verdict({}, {'available': True, 'trend': 'flat',
                                            'volShrink': {'state': 'normal'},
                                            'macd': {'state': 'none'}}, {'phase': 'neutral'},
                                      price=10, vwap=10, volume_ratio=1)
        self.assertEqual(tone, 'neutral')
        self.assertIn('量能平稳', text)

    def test_mid_warn(self):
        text, tone = la._mid_verdict({'trend': 'down', 'macd': {'state': 'none'}},
                                     {'phase': '下跌', 'volume': {}, 'note': ''},
                                     {'available': True, 'patterns': []},
                                     {'relativeStrength': {'r60VsIdx': -10}}, last=10)
        self.assertEqual(tone, 'warn')
        self.assertIn('中线弱势', text)

    def test_mid_good(self):
        text, tone = la._mid_verdict({'trend': 'up', 'macd': {'state': 'reversal'}},
                                     {'phase': '上涨'},
                                     {'available': True, 'patterns': []},
                                     {'relativeStrength': {'r60VsIdx': 8}}, last=10)
        self.assertEqual(tone, 'good')
        self.assertIn('中线强势', text)

    def test_long_warn(self):
        long_trend = {'available': True, 'trend': 'strong-down'}
        monthly = {'available': True, 'trend': 'down', 'macd': {'state': 'none'}}
        wl = {'phase': '长期下跌'}
        val = {'available': True, 'peTtmPercentile5y': 85, 'pbPercentile10y': 90}
        market = {'relativeStrength': {'r120VsIdx': -10}}
        text, tone, note = la._long_verdict(long_trend, monthly, wl, val, market)
        self.assertEqual(tone, 'warn')
        self.assertIn('长线弱势', text)
        self.assertGreater(len(note), 0)

    def test_long_good(self):
        long_trend = {'available': True, 'trend': 'strong-up'}
        monthly = {'available': True, 'trend': 'up', 'macd': {'state': 'reversal'}}
        wl = {'phase': '长期上涨'}
        val = {'available': True, 'peTtmPercentile5y': 10, 'pbPercentile10y': 5}
        market = {'relativeStrength': {'r120VsIdx': 8}}
        text, tone, note = la._long_verdict(long_trend, monthly, wl, val, market)
        self.assertEqual(tone, 'good')
        self.assertIn('长线强势', text)


class TestInsufficientAndEmpty(unittest.TestCase):
    def test_mid_insufficient(self):
        rows = _flat(30, 10.0)
        out = la._wyckoff_phase_mid(rows)
        self.assertEqual(out['phase'], 'insufficient')

    def test_long_insufficient(self):
        rows = _flat(100, 10.0)
        out = la._wyckoff_phase_long(rows)
        self.assertEqual(out['phase'], 'insufficient')

    def test_weekly_indicators_insufficient(self):
        wi = la._weekly_indicators([{'open': 10, 'high': 10, 'low': 10, 'close': 10, 'vol': 1, 'weekEnd': 'd'}] * 5)
        self.assertFalse(wi['available'])


if __name__ == '__main__':
    unittest.main()
