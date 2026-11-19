"""石化链价差（chain）纯函数单测：合成数据驱动，不依赖外部行情。
覆盖：单耗公式、换月守卫、分位/变化率、归一化指数。
算法已搬到 `guard/services/chain.py`（脚本只剩参数外壳），这里直接测服务层。
"""
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from guard.services import chain as cs  # noqa: E402


def _rows(n, ta0=6000.0, pf0=8000.0, pr0=8100.0, eg0=4800.0, sc0=700.0, step=10.0):
    """合成对齐行：TA 缓涨，PF/PR/EG 跟随，SC 缓涨。"""
    rows = {}
    for i in range(n):
        d = f"2026-01-{i + 1:02d}"
        ta = ta0 + step * i
        rows[d] = {"TA": ta, "PF": pf0 + step * i, "PR": pr0 + step * i,
                   "EG": eg0 + step * i, "SC": sc0 + 0.1 * i}
    return rows


class TestFormulas(unittest.TestCase):
    def test_filament_spread_formula(self):
        rows = _rows(3)
        out = cs.build_indices(rows, {})
        item = out["polyester_filament_spread"]
        last = rows["2026-01-03"]
        expect = last["PF"] - 0.855 * last["TA"]
        self.assertAlmostEqual(item["latest"]["value"], round(expect, 3), places=2)
        self.assertEqual(item["unit"], "元/吨")

    def test_bottle_chip_spread_formula(self):
        rows = _rows(3)
        out = cs.build_indices(rows, {})
        item = out["bottle_chip_spread"]
        last = rows["2026-01-03"]
        expect = last["PR"] - 0.855 * last["TA"] - 0.335 * last["EG"]
        self.assertAlmostEqual(item["latest"]["value"], round(expect, 3), places=2)

    def test_pta_crude_ratio_formula(self):
        rows = _rows(2)
        out = cs.build_indices(rows, {})
        item = out["pta_crude_ratio"]
        last = rows["2026-01-02"]
        expect = last["TA"] / (last["SC"] * 7.33)
        self.assertAlmostEqual(item["latest"]["value"], round(expect, 3), places=3)


class TestRollGuard(unittest.TestCase):
    def test_jump_day_marked(self):
        rows = _rows(4)
        rows["2026-01-03"]["PF"] = 12000.0  # 单腿跳变 +50%
        flags = cs.suspect_dates(rows, ["PF", "TA"])
        self.assertTrue(flags["2026-01-03"])
        self.assertFalse(flags.get("2026-01-02", False))

    def test_suspect_days_excluded_from_stats(self):
        rows = _rows(10)
        rows["2026-01-05"]["PF"] = 20000.0
        flags = cs.suspect_dates(rows, ["PF", "TA"])
        out = cs.build_indices(rows, flags)
        item = out["polyester_filament_spread"]
        self.assertGreaterEqual(item["rollSuspectDaysExcluded"], 1)
        self.assertEqual(item["latest"]["samples"], 10 - item["rollSuspectDaysExcluded"])


class TestStats(unittest.TestCase):
    def test_percentile_and_changes(self):
        series = [(f"d{i}", float(i)) for i in range(10)]
        st = cs.stats(series, window=10)
        self.assertEqual(st["value"], 9.0)
        self.assertEqual(st["percentile"], 100.0)
        self.assertEqual(st["chg20Pct"], None)  # 样本不足 21 个交易日
        self.assertEqual(st["min"], 0.0)
        self.assertEqual(st["max"], 9.0)

    def test_chg20_uses_20_sessions_back(self):
        series = [(f"d{i}", 100.0 + i) for i in range(30)]
        st = cs.stats(series, window=250)
        self.assertAlmostEqual(st["chg20Pct"], round((129.0 - 109.0) / 109.0 * 100, 2), places=2)

    def test_percentile_middle(self):
        st = cs.stats([("d0", 10.0), ("d1", 30.0), ("d2", 20.0)], window=3)
        # 最新值 20 时，窗口内 ≤20 的样本占比 2/3
        self.assertEqual(st["percentile"], 66.7)


class TestIndex100(unittest.TestCase):
    def test_index100_uses_window_mean(self):
        rows = _rows(60)
        out = cs.build_indices(rows, {})
        item = out["polyester_chain_spread"]
        self.assertIn("index100", item)
        self.assertAlmostEqual(item["index100"]["baseMean"], item["latest"]["mean"], places=3)
        expect = round(item["latest"]["value"] / item["latest"]["mean"] * 100, 2)
        self.assertEqual(item["index100"]["latestIndex"], expect)


class TestAlign(unittest.TestCase):
    def test_only_common_dates_kept(self):
        dailies = {"TA": {"d1": 1.0, "d2": 2.0}, "PF": {"d2": 3.0, "d3": 4.0}}
        rows = cs.align_series(dailies)
        self.assertEqual(list(rows), ["d2"])


class _FakeStore:
    def __init__(self):
        self.data = {}

    def get(self, ns, key, ttl=None):
        return self.data.get((ns, key))

    def put(self, ns, key, value):
        self.data[(ns, key)] = value


class TestPort(unittest.TestCase):
    def test_夜盘快照按固定字段位置解析(self):
        from guard.ports.quotes import sina

        line = ('var hq_str_nf_TA0="PTA连续,0,4800,4850,4780,0,0,0,4820,0,4805,0,0,123456,'
                '65432,0,0,2026-11-14,0,0";\nvar hq_str_nf_XX0="";\n')
        with mock.patch.object(sina.http, "fetch", return_value=line):
            got = sina.futures_night(["TA"])
        self.assertEqual(got["TA"]["name"], "PTA连续")
        self.assertEqual(got["TA"]["last"], 4820.0)
        self.assertEqual(got["TA"]["prevSettle"], 4805.0)
        self.assertEqual(got["TA"]["date"], "2026-11-14")
        self.assertNotIn("XX", got)

    def test_日K脏行跳过且按日期升序(self):
        from guard.ports.quotes import sina

        rows = [{"d": "2026-01-03", "c": "12.5"}, {"d": "2026-01-02", "c": "1"},
                {"d": "2026-01-04"}]
        with mock.patch.object(sina.http, "fetch_jsonp", return_value=rows):
            got = sina.futures_daily("TA0")
        self.assertEqual([r["date"] for r in got], ["2026-01-02", "2026-01-03"])
        self.assertEqual(got[-1]["close"], 12.5)


class TestReport(unittest.TestCase):
    def setUp(self):
        self.fake = _FakeStore()
        patcher = mock.patch.object(cs.store, "default_store", return_value=self.fake)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_全腿失败只给错误信封不抛异常(self):
        def boom(symbol):
            raise RuntimeError("断连")

        with mock.patch.object(cs.sina_port, "futures_daily", side_effect=boom):
            payload = cs.report()
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["error"], "NO_LEG_DATA")
        self.assertEqual(len(payload["warnings"]), 5)
        self.assertIn("LEG_UNAVAILABLE", payload["warnings"][0]["code"])

    def test_日K进缓存第二次不再抓(self):
        calls = []

        def fake_daily(symbol):
            calls.append(symbol)
            return [{"date": "2026-01-02", "close": 100.0},
                    {"date": "2026-01-03", "close": 101.0}]

        with mock.patch.object(cs.sina_port, "futures_daily", side_effect=fake_daily), \
                mock.patch.object(cs.sina_port, "futures_night", return_value={}):
            cs.report(window=250)
            cs.report(window=250)
        self.assertEqual(len(calls), 5, "第二次应全部命中缓存")
        self.assertEqual(sorted(self.fake.data),
                         [("market.chain", f"daily:{leg}0") for leg in ("EG", "PF", "PR", "SC", "TA")]
                         + [("market.chain", "night")])

    def test_生猪链只给两个比值(self):
        def fake_daily(symbol):
            return [{"date": "2026-01-02", "close": 100.0},
                    {"date": "2026-01-03", "close": 101.0}]

        with mock.patch.object(cs.sina_port, "futures_daily", side_effect=fake_daily), \
                mock.patch.object(cs.sina_port, "futures_night", return_value={}):
            payload = cs.report(chain="pig")
        self.assertEqual([i["key"] for i in payload["indices"]],
                         ["hog_grain_ratio", "hog_feed_ratio"])
        self.assertEqual(payload["rollGuard"]["thresholdPct"], 8.0)
        self.assertEqual(payload["nightSessionEstimate"], {})


if __name__ == "__main__":
    unittest.main()
