# -*- coding: utf-8 -*-
"""intraday_bottom 纯函数单元测试：parse_minutes / new_lows / S1 / S2 / ladder。

算法已搬到 `guard/services/intraday.py`（脚本只剩参数外壳），这里直接测服务层。
"""
import importlib.util
import json
import os
import pathlib
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from guard.services import intraday as ib  # noqa: E402


def minute(t, price, vol, vwap=None):
    return {"t": t, "price": price, "vol": vol, "amt": price * vol, "vwap": vwap}


class TestParseMinutes(unittest.TestCase):
    def test_diff_and_vwap(self):
        rows = [{"t": "0930", "price": 10.0, "cumVol": 100, "cumAmt": 100000, "cumVolUnit": "手"},
                {"t": "0931", "price": 10.1, "cumVol": 300, "cumAmt": 301000, "cumVolUnit": "手"}]
        mins = ib.parse_minutes(rows)
        self.assertEqual(mins[1]["vol"], 20000)          # (300-100)手 → 2万股
        self.assertAlmostEqual(mins[1]["vwap"], 10.0333, places=3)  # 累计VWAP=30.1万/3万股
        self.assertEqual(mins[0]["t"], "0930")


class TestS1(unittest.TestCase):
    def test_fired(self):
        mins = [minute("0941", 18.48, 262300), minute("0942", 18.40, 400000),
                minute("0943", 18.39, 199800), minute("0944", 18.47, 136500),
                minute("0945", 18.48, 169800), minute("0946", 18.55, 206300)]
        s = ib.detect_s1(mins)
        self.assertEqual(s["state"], "fired")
        self.assertEqual(s["lowPrice"], 18.39)
        self.assertEqual(s["confirmTime"], "0946")

    def test_waiting_volume_not_shrunk(self):
        mins = [minute("1001", 18.50, 400000), minute("1002", 18.40, 400000),
                minute("1003", 18.45, 100000), minute("1004", 18.46, 100000),
                minute("1005", 18.47, 100000)]
        self.assertEqual(ib.detect_s1(mins)["state"], "waiting")

    def test_counting_window_too_short(self):
        mins = [minute("1001", 18.50, 400000), minute("1002", 18.40, 100000),
                minute("1003", 18.45, 100000)]
        self.assertEqual(ib.detect_s1(mins)["state"], "counting")

    def test_invalidated_by_new_low(self):
        # 确认窗口内出现更低点 → 那本身就是「最后一次新低」，状态机继续 waiting/counting，
        # S1 永不 fired，直到某次新低后真正稳定 hold 分钟
        mins = [minute("1001", 18.50, 400000), minute("1002", 18.40, 100000),
                minute("1003", 18.45, 100000), minute("1004", 18.46, 100000),
                minute("1005", 18.38, 50000)]
        self.assertEqual(ib.detect_s1(mins)["state"], "counting")


class TestS2(unittest.TestCase):
    def path(self):
        return [minute("0930", 10.00, 100), minute("0931", 9.90, 100),
                minute("0932", 9.85, 100), minute("0933", 9.80, 100),   # L1
                minute("0934", 9.90, 100), minute("0935", 10.00, 100),
                minute("0936", 9.95, 100), minute("0937", 9.90, 100),
                minute("0938", 9.85, 100),                              # L2 更高低点
                minute("0939", 9.95, 100), minute("0940", 10.05, 100),
                minute("0941", 10.00, 100), minute("0942", 10.02, 100)]

    def test_fired(self):
        s = ib.detect_s2(self.path())
        self.assertEqual(s["state"], "fired")
        self.assertEqual(s["l1"]["price"], 9.80)
        self.assertEqual(s["l2"]["price"], 9.85)

    def test_lower_low_waits(self):
        mins = self.path()
        mins[8]["price"] = 9.70                          # 回踩破前低
        self.assertIn(ib.detect_s2(mins)["state"], ("waiting", "fired"))
        # 明确构造更低低点序列：两个波段低点 9.80 → 9.70
        seq = [minute(f"10{i:02d}", p, 100) for i, p in
               enumerate([10.0, 9.9, 9.85, 9.8, 9.9, 9.95, 9.85, 9.75, 9.8, 9.85, 9.9, 9.9, 9.95])]
        self.assertEqual(ib.detect_s2(seq)["state"], "waiting")

    def test_insufficient_swings(self):
        mins = [minute("1001", 10.0, 100), minute("1002", 9.9, 100), minute("1003", 10.0, 100)]
        self.assertEqual(ib.detect_s2(mins)["state"], "waiting")


class TestLadder(unittest.TestCase):
    def test_with_budget(self):
        r = ib.build_ladder([18.12, 18.50, 18.38], 19.10, budget=20000)
        self.assertEqual(r["state"], "ok")
        self.assertEqual([z["zone"] for z in r["ladder"]], [18.50, 18.38, 18.12])
        self.assertEqual([z["shares"] for z in r["ladder"]], [400, 300, 300])

    def test_no_budget_zones_only(self):
        r = ib.build_ladder([18.50, 18.38], 19.10)
        self.assertEqual(r["ladder"][0], {"zone": 18.5, "role": "确认仓 40%", "pct": 40})

    def test_no_zone_below_all(self):
        r = ib.build_ladder([18.50, 18.38], 18.30)
        self.assertEqual(r["state"], "no-zone")


MIN_ROWS = [
    {"t": "0930", "price": 10.0, "cumVol": 100, "cumAmt": 100000, "cumVolUnit": "手"},
    {"t": "0931", "price": 9.9, "cumVol": 300, "cumAmt": 298000, "cumVolUnit": "手"},
    {"t": "0932", "price": 9.95, "cumVol": 500, "cumAmt": 496500, "cumVolUnit": "手"},
]

BARS = [{"date": "2026-11-12", "low": 9.5, "high": 10.5, "close": 10.0},
        {"date": "2026-11-13", "low": 9.6, "high": 10.2, "close": 10.1}]


class _Patch:
    """把三条渠道都按给定行为装好；没显式给的一律抛错（模拟该渠道挂了）。"""

    def __init__(self, *, rt=None, intraday=None, bars=None):
        self.bars = bars if bars is not None else BARS
        self._rt = rt
        self._intraday = intraday

    def __enter__(self):
        def boom(*a, **kw):
            raise RuntimeError("渠道挂了")

        def ok(value):
            return lambda *a, **kw: value

        patches = [
            mock.patch.object(ib.quotes.eastmoney, "realtime", ok(self._rt) if self._rt else boom),
            mock.patch.object(ib.quotes.sina, "realtime", boom),
            mock.patch.object(ib.quotes.tencent, "realtime", boom),
            mock.patch.object(ib.quotes.tencent, "intraday",
                              ok(self._intraday) if self._intraday else boom),
            mock.patch.object(ib.quotes.sina, "intraday", boom),
            mock.patch.object(ib.quotes, "kline_any",
                              mock.Mock(side_effect=self.bars) if isinstance(self.bars, Exception)
                              else ok(self.bars)),
        ]
        for p in patches:
            p.start()
        self._patches = patches
        return self

    def __exit__(self, *exc):
        for p in self._patches:
            p.stop()
        return False


class TestReport(unittest.TestCase):
    def test_三渠道全挂给_UPSTREAM_FAILED(self):
        with _Patch():
            with self.assertRaises(ib.IntradayError) as ctx:
                ib.report("600346")
        self.assertEqual(ctx.exception.code, "UPSTREAM_FAILED")
        self.assertEqual(ctx.exception.status, 502)
        self.assertTrue(ctx.exception.retryable)

    def test_分时全挂判确认信号不可用(self):
        with _Patch(rt={"price": 10.0, "name": "测试", "pct": 1.0}):
            with self.assertRaises(ib.IntradayError) as ctx:
                ib.report("600346")
        self.assertIn("分时渠道均失败", ctx.exception.message)

    def test_正常路径的位置层与档位(self):
        with _Patch(rt={"price": 10.0, "name": "测试", "pct": 1.0},
                    intraday={"rows": MIN_ROWS}):
            out = ib.report("600346", budget=20000, kline_n=500,
                            today="2026-11-14")
        self.assertEqual(out["market"], "sh")
        self.assertEqual(out["code"], "600346")
        self.assertEqual(out["realtime"]["price"], 10.0)
        self.assertEqual(out["intraday"]["sessionLow"]["price"], 9.9)
        self.assertEqual(out["position"]["prevLow"], 9.6)
        self.assertEqual(out["position"]["low5"], 9.5)
        self.assertEqual(out["position"]["ma20"], 10.05)
        self.assertEqual(out["ladder"]["state"], "ok")
        self.assertEqual(out["warnings"], [])
        self.assertEqual(out["schemaVersion"], "1.0")

    def test_日K挂了只记警告不中断(self):
        with _Patch(rt={"price": 10.0, "name": "测试", "pct": 1.0},
                    intraday={"rows": MIN_ROWS}, bars=RuntimeError("日K断连")):
            out = ib.report("600346")
        self.assertEqual(len(out["warnings"]), 1)
        self.assertIn("kline: 日K断连", out["warnings"][0])
        self.assertNotIn("prevLow", out["position"])
        self.assertEqual(out["ladder"]["state"], "no-zone")

    def test_日K为空也不中断(self):
        with _Patch(rt={"price": 10.0, "name": "测试", "pct": 1.0},
                    intraday={"rows": MIN_ROWS}, bars=[]):
            out = ib.report("600346")
        self.assertEqual(out["warnings"], [])
        self.assertNotIn("prevLow", out["position"])

    def test_没有代码给_INVALID_SYMBOL(self):
        with self.assertRaises(ib.IntradayError) as ctx:
            ib.report("")
        self.assertEqual(ctx.exception.code, "INVALID_SYMBOL")
        self.assertEqual(ctx.exception.status, 400)


class TestShell(unittest.TestCase):
    def _shell(self):
        script = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "market" / "intraday_bottom.py"
        spec = importlib.util.spec_from_file_location("bottom_shell", script)
        shell = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(shell)
        return shell

    def test_参数翻成入参(self):
        shell = self._shell()
        with mock.patch.object(shell, "report", return_value={"ok": True}) as spy, \
                mock.patch("builtins.print") as printed:
            self.assertEqual(shell.main(["600346", "--budget", "20000", "--kline", "800"]), 0)
        self.assertEqual(spy.call_args[0], ("600346",))
        self.assertEqual(spy.call_args[1], {"budget": 20000, "kline_n": 750})
        self.assertEqual(json.loads(printed.call_args[0][0]), {"ok": True})

    def test_失败信封退出_1(self):
        shell = self._shell()
        err = ib.IntradayError("UPSTREAM_FAILED", "全挂", 502, True)
        with mock.patch.object(shell, "report", side_effect=err), \
                mock.patch("builtins.print") as printed:
            self.assertEqual(shell.main(["600346"]), 1)
        self.assertEqual(json.loads(printed.call_args[0][0]),
                         {"error": {"code": "UPSTREAM_FAILED", "message": "全挂",
                                    "status": 502, "retryable": True}})


if __name__ == "__main__":
    unittest.main()
