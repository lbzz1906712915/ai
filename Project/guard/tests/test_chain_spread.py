"""石化链价差（chain_spread）纯函数单测：合成数据驱动，不依赖外部行情。
覆盖：单耗公式、换月守卫、分位/变化率、归一化指数。
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "scripts", "market")
sys.path.insert(0, SCRIPTS)

import chain_spread as cs  # noqa: E402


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


if __name__ == "__main__":
    unittest.main()
