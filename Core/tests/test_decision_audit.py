# -*- coding: utf-8 -*-
"""decision_audit 服务层单测：箱体判据 / 韭菜三维 / 共振标签 / 量能历史 / 外壳信封。

算法在 `guard/services/decision.py`（脚本只剩参数外壳），这里直接测服务层；
外部行情一律 mock，不依赖网络。
"""
import importlib.util
import json
import os
import pathlib
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from guard.services import decision as dec  # noqa: E402


def make_rows(closes, vols=None, amounts=None, start="2025-01-01"):
    """按收盘价序列造日K；vol/amount 默认给常量，避免触发量能分支。"""
    rows = []
    for i, c in enumerate(closes):
        rows.append({
            "date": f"2025-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}",
            "open": c, "close": c, "high": c * 1.01, "low": c * 0.99,
            "vol": vols[i] if vols else 1000.0,
            "amount": amounts[i] if amounts else 1_000_000.0,
        })
    return rows


def ramp(low, high, n=300, last=None):
    """从 low 线性到 high 的 n 根收盘，可指定最后一根。"""
    step = (high - low) / (n - 1)
    closes = [round(low + step * i, 4) for i in range(n)]
    if last is not None:
        closes[-1] = last
    return closes


class TestMath(unittest.TestCase):
    def test_avg_忽略非数值与空(self):
        self.assertEqual(dec.avg([1, 2, None, "x", 3]), 2.0)
        self.assertIsNone(dec.avg([None, "x"]))

    def test_pctile_含等值且空值安全(self):
        self.assertEqual(dec.pctile([1, 2, 3, 4], 2), 50.0)
        self.assertEqual(dec.pctile([1, 2, 3], 9), 100.0)
        self.assertIsNone(dec.pctile([], 1))
        self.assertIsNone(dec.pctile([1, 2], None))


class TestLiehuoBox(unittest.TestCase):
    def _box(self, rows, rt=None):
        checks, meta = dec.liehuo_checks(rows, rt)
        return next(c for c in checks if c["id"] == "liehuo-box"), meta

    def test_样本不足判数据不足(self):
        check, _ = self._box(make_rows(ramp(10, 12, n=100)))
        self.assertEqual(check["verdict"], "数据不足")

    def test_宽箱体判不成立(self):
        check, meta = self._box(make_rows(ramp(10, 20, n=300)))
        self.assertEqual(check["verdict"], "不成立")
        self.assertGreater(meta["boxWidthPct"], dec.BOX_WIDTH_LIMIT)

    def test_箱体下沿判低买观察区(self):
        check, meta = self._box(make_rows(ramp(10, 14, n=300, last=10.5)))
        self.assertEqual(check["verdict"], "低买观察区")
        self.assertLessEqual(meta["positionPct"], 35)

    def test_箱体上沿判卖点区(self):
        check, _ = self._box(make_rows(ramp(10, 14, n=300, last=13.8)))
        self.assertEqual(check["verdict"], "卖点区")

    def test_箱体中部判持有区(self):
        check, _ = self._box(make_rows(ramp(10, 14, n=300, last=12.0)))
        self.assertEqual(check["verdict"], "中部持有区")


class TestLiehuoDistribution(unittest.TestCase):
    def test_末日放量大涨判出货警戒(self):
        closes = ramp(10, 10.5, n=300) + [11.2]
        closes[-2] = 10.5
        vols = [1000.0] * len(closes)
        vols[-1] = 5000.0           # 量比 5 倍 ≥ 2
        rows = make_rows(closes, vols=vols)
        checks, _ = dec.liehuo_checks(rows, None)
        dist = next(c for c in checks if c["id"] == "liehuo-distribution")
        self.assertEqual(dist["verdict"], "出货警戒")
        self.assertEqual(dist["evidence"]["recentSpikes"][-1]["date"], rows[-1]["date"])

    def test_缩量小碎步判未触发且提示可持有(self):
        closes = ramp(10, 10.5, n=300)
        closes[-1] = closes[-2] * 1.001
        vols = [1000.0] * len(closes)
        vols[-1] = 500.0            # 量比 0.5 < 1
        rows = make_rows(closes, vols=vols)
        checks, _ = dec.liehuo_checks(rows, {"pct": 0.1})
        dist = next(c for c in checks if c["id"] == "liehuo-distribution")
        self.assertEqual(dist["verdict"], "未触发")
        self.assertIn("小碎步", dist["note"])

    def test_无齐备日判未触发(self):
        rows = make_rows(ramp(10, 14, n=300))
        checks, _ = dec.liehuo_checks(rows, {"pct": 6.0})
        dist = next(c for c in checks if c["id"] == "liehuo-distribution")
        self.assertEqual(dist["verdict"], "未触发")
        self.assertIn("无", dist["note"])


class TestLiehuoVolume(unittest.TestCase):
    def test_成交额新高判高位放量(self):
        amounts = [1_000_000.0] * 300
        amounts[-1] = 9_000_000.0
        rows = make_rows(ramp(10, 10, n=300), amounts=amounts)
        checks, _ = dec.liehuo_checks(rows, None)
        vol = next(c for c in checks if c["id"] == "liehuo-volume")
        self.assertEqual(vol["verdict"], "高位放量")
        self.assertEqual(vol["evidence"]["valueKey"], "amount")
        self.assertEqual(vol["evidence"]["percentile"], 100.0)

    def test_无成交额退成交量口径(self):
        rows = make_rows(ramp(10, 10, n=300))
        for r in rows:
            r.pop("amount")
        checks, _ = dec.liehuo_checks(rows, None)
        vol = next(c for c in checks if c["id"] == "liehuo-volume")
        self.assertEqual(vol["evidence"]["valueKey"], "vol")


class TestTurnoverHistory(unittest.TestCase):
    def test_两指数同日成交量相加并折算成股(self):
        def fake_raw(sym, days):
            if sym == "sh000001":
                return [["2026-11-12", "1", "2", "3", "1", "100"], ["2026-11-13", "1", "2", "3", "1", "200"]]
            return [["2026-11-12", "1", "2", "3", "1", "50"], ["2026-11-13", "1", "2", "3", "1", "60"]]

        with mock.patch.object(dec.tencent, "kline_raw", side_effect=fake_raw):
            got = dec.turnover_history(days=30)
        self.assertEqual(got, [("2026-11-12", 15000.0), ("2026-11-13", 26000.0)])

    def test_有成交额列则直接用成交额(self):
        with mock.patch.object(dec.tencent, "kline_raw",
                               return_value=[["2026-11-13", "1", "2", "3", "1", "999", "888800"]]):
            got = dec.turnover_history(days=30)
        # 两个指数各一遍，成交额优先于成交量
        self.assertEqual(got, [("2026-11-13", 888800.0 * 2)])


class TestLeekChecks(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(dec, "turnover_history", return_value=[])
        patcher.start()
        self.addCleanup(patcher.stop)

    def _breadth(self, sent):
        checks, _ = dec.leek_checks(sent, None)
        return next(c for c in checks if c["id"] == "leek-breadth")

    def test_上涨占比低判恐慌区(self):
        check = self._breadth({"market": {"upRatio": 0.3, "limitDown": 5}})
        self.assertEqual(check["verdict"], "恐慌区")

    def test_跌停数多也判恐慌区(self):
        check = self._breadth({"market": {"upRatio": 0.6, "limitDown": 45}})
        self.assertEqual(check["verdict"], "恐慌区")

    def test_涨停多且宽度高判亢奋区(self):
        check = self._breadth({"market": {"upRatio": 0.8, "limitUp": 90}})
        self.assertEqual(check["verdict"], "亢奋区")

    def test_宽度无极端判中性(self):
        check = self._breadth({"market": {"upRatio": 0.55}})
        self.assertEqual(check["verdict"], "中性")

    def test_涨跌比缺失不出宽度条目(self):
        checks, _ = dec.leek_checks({"market": {}}, None)
        self.assertEqual([c["id"] for c in checks], ["leek-boards"])

    def test_量能分位过热与冰点(self):
        # 60 个历史交易日，量能逐日递减：最后一根最低 → 冰点，改高即过热
        rows = [(f"2026-0{9 if i < 30 else 10}-{i % 30 + 1:02d}", float(100 - i))
                for i in range(60)]
        hot = rows[:-1] + [(rows[-1][0], 9999.0)]
        with mock.patch.object(dec, "turnover_history", return_value=hot):
            checks, _ = dec.leek_checks({"market": {"turnover": 1e12}, "tradeDate": "2026-11-13"}, None)
        turn = next(c for c in checks if c["id"] == "leek-turnover")
        self.assertEqual(turn["verdict"], "过热")
        self.assertEqual(turn["evidence"]["sentimentTurnoverYuan"], 1e12)

        with mock.patch.object(dec, "turnover_history", return_value=rows):
            checks, _ = dec.leek_checks({"market": {}, "tradeDate": "2026-11-13"}, None)
        self.assertEqual(next(c for c in checks if c["id"] == "leek-turnover")["verdict"], "冰点")

    def test_量能历史挂掉只给数据不足(self):
        with mock.patch.object(dec, "turnover_history", side_effect=RuntimeError("断连")):
            checks, _ = dec.leek_checks({"market": {}}, None)
        turn = next(c for c in checks if c["id"] == "leek-turnover")
        self.assertEqual(turn["verdict"], "数据不足")
        self.assertIn("断连", turn["note"])

    def test_板块三维命中与排序(self):
        sent = {"market": {}, "boards": [
            {"code": "BK0001", "name": "高危", "pctChg": 1.2, "turnoverShare": 0.2,
             "proxy": {"heat": 90, "backfill": 50, "anxiety": 50}},
            {"code": "BK0002", "name": "健康", "pctChg": 0.3, "turnoverShare": 0.1,
             "proxy": {"heat": 40, "backfill": 85, "anxiety": 10}},
            {"code": "BK0003", "name": "出清", "pctChg": -1.0, "turnoverShare": 0.05,
             "proxy": {"heat": 30, "backfill": 10, "anxiety": 85}},
            {"code": "BK0004", "name": "平", "pctChg": 0.0, "turnoverShare": 0.01,
             "proxy": {"heat": 20, "backfill": 20, "anxiety": 20}},
        ]}
        checks, _ = dec.leek_checks(sent, None)
        board_check = next(c for c in checks if c["id"] == "leek-boards")
        self.assertEqual(board_check["verdict"], "有触发")
        flagged = {e["code"]: e["flag"][:2] for e in board_check["evidence"]["flagged"]}
        self.assertEqual(flagged, {"BK0001": "高危", "BK0002": "健康", "BK0003": "出清"})

    def test_指定板块过滤且未命中回退前八(self):
        sent = {"market": {}, "boards": [
            {"code": "BK0001", "pctChg": 1.2, "turnoverShare": 0.2, "proxy": {"heat": 90}},
            {"code": "BK0002", "pctChg": 0.3, "turnoverShare": 0.1, "proxy": {"heat": 20}},
        ]}
        checks, _ = dec.leek_checks(sent, ["BK0002"])
        board_check = next(c for c in checks if c["id"] == "leek-boards")
        self.assertEqual(board_check["evidence"]["checked"], ["BK0002"])
        self.assertEqual(board_check["note"], "指定板块自查")

    def test_只透传情绪面自身警告(self):
        sent = {"market": {}, "warnings": ["sentiment-x: 1", "guba-y: 2",
                                           "date-mismatch: 3", "unrelated: 4"]}
        _, warns = dec.leek_checks(sent, None)
        self.assertEqual(warns, ["sentiment-x: 1", "guba-y: 2", "date-mismatch: 3"])


class TestFuse(unittest.TestCase):
    @staticmethod
    def _checks(box=None, dist=None, breadth=None):
        liehuo, leek = [], []
        if box:
            liehuo.append({"id": "liehuo-box", "verdict": box})
        if dist:
            liehuo.append({"id": "liehuo-distribution", "verdict": dist})
        if breadth:
            leek.append({"id": "leek-breadth", "verdict": breadth})
        return liehuo, leek

    def test_低位共振(self):
        label, _ = dec.fuse(*self._checks("低买观察区", None, "恐慌区"))
        self.assertTrue(label.startswith("低位共振"))

    def test_高位共振含出货警戒(self):
        label, _ = dec.fuse(*self._checks("中部持有区", "出货警戒", "亢奋区"))
        self.assertTrue(label.startswith("高位共振"))

    def test_个股未到卖点但市场亢奋(self):
        label, _ = dec.fuse(*self._checks("低买观察区", None, "亢奋区"))
        self.assertTrue(label.startswith("信号冲突"))

    def test_个股高位但市场恐慌(self):
        label, _ = dec.fuse(*self._checks("卖点区", None, "恐慌区"))
        self.assertTrue(label.startswith("信号冲突"))

    def test_箱体不成立优先提示区域存疑(self):
        label, _ = dec.fuse(*self._checks("不成立", None, "恐慌区"))
        self.assertTrue(label.startswith("区域选择存疑"))

    def test_无共振给中性(self):
        label, _ = dec.fuse(*self._checks("中部持有区", None, "中性"))
        self.assertTrue(label.startswith("中性"))


class TestAudit(unittest.TestCase):
    def setUp(self):
        rows = make_rows(ramp(10, 14, n=300, last=10.5))
        self.rows = rows
        for name, value in (
            ("load_klines", mock.Mock(return_value=rows)),
            ("realtime", mock.Mock(return_value={"price": 10.5, "pct": 0.5})),
            ("run_sentiment", mock.Mock(return_value={"market": {"upRatio": 0.3, "limitDown": 3},
                                                       "tradeDate": "2026-11-13",
                                                       "source": "test", "boards": []})),
        ):
            patcher = mock.patch.object(dec, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_空代码报_INVALID_SYMBOL(self):
        with self.assertRaises(dec.DecisionError) as ctx:
            dec.audit("")
        self.assertEqual(ctx.exception.code, "INVALID_SYMBOL")

    def test_日K失败报_UPSTREAM_FAILED(self):
        with mock.patch.object(dec, "load_klines", side_effect=RuntimeError("断连")):
            with self.assertRaises(dec.DecisionError) as ctx:
                dec.audit("600346")
        self.assertEqual(ctx.exception.code, "UPSTREAM_FAILED")
        self.assertEqual(ctx.exception.status, 502)
        self.assertTrue(ctx.exception.retryable)

    def test_正常路径给三层与倾向(self):
        out = dec.audit("600346")
        self.assertTrue(out["ok"])
        self.assertEqual(out["symbol"]["market"], "sh")
        self.assertEqual(out["symbol"]["code"], "600346")
        self.assertEqual(out["liehuo"]["box"]["positionPct"], 12.5)
        self.assertEqual([c["id"] for c in out["liehuo"]["checks"]][:1], ["liehuo-box"])
        self.assertEqual(out["leek"]["market"]["tradeDate"], "2026-11-13")
        self.assertTrue(out["stance"]["label"].startswith("低位共振"))
        self.assertEqual(out["warnings"], [])

    def test_情绪面失败只缺位不中断(self):
        with mock.patch.object(dec, "run_sentiment", side_effect=RuntimeError("上游无数据")):
            out = dec.audit("600346")
        self.assertTrue(out["ok"])
        self.assertEqual(out["leek"]["checks"], [])
        self.assertIn("error", out["leek"]["market"])
        self.assertTrue(any(w.startswith("sentiment-failed") for w in out["warnings"]))

    def test_短K线加警告(self):
        short = make_rows(ramp(10, 12, n=100))
        with mock.patch.object(dec, "load_klines", return_value=short):
            out = dec.audit("600346")
        self.assertTrue(any(w.startswith("liehuo-kline-short") for w in out["warnings"]))
        self.assertEqual(out["liehuo"]["box"]["positionPct"] is not None, True)


class TestShell(unittest.TestCase):
    def _shell(self):
        script = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "market" / "decision_audit.py"
        spec = importlib.util.spec_from_file_location("decision_shell", script)
        shell = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(shell)
        return shell

    def test_参数翻成入参(self):
        shell = self._shell()
        with mock.patch.object(shell, "audit", return_value={"ok": True}) as spy, \
                mock.patch("builtins.print") as printed:
            self.assertEqual(shell.main(["600346", "800", "--guba", "--boards=bk0433, bk0475"]), 0)
        self.assertEqual(spy.call_args[1], {"n": 750, "guba": True,
                                           "boards_filter": ["BK0433", "BK0475"]})
        self.assertEqual(json.loads(printed.call_args[0][0]), {"ok": True})

    def test_缺代码走信封且退出_0(self):
        shell = self._shell()
        with mock.patch("builtins.print") as printed:
            self.assertEqual(shell.main([]), 0)
        envelope = json.loads(printed.call_args[0][0])
        self.assertFalse(envelope["ok"])
        self.assertEqual(envelope["errorCode"], "INVALID_SYMBOL")

    def test_上游失败信封退出_0(self):
        shell = self._shell()
        err = dec.DecisionError("UPSTREAM_FAILED", "全挂", 502, True)
        with mock.patch.object(shell, "audit", side_effect=err), \
                mock.patch("builtins.print") as printed:
            self.assertEqual(shell.main(["600346"]), 0)
        self.assertEqual(json.loads(printed.call_args[0][0]),
                         {"ok": False, "errorCode": "UPSTREAM_FAILED", "message": "全挂",
                          "status": 502, "retryable": True})

    def test_意外异常翻_INTERNAL且退出_0(self):
        shell = self._shell()
        with mock.patch.object(shell, "audit", side_effect=ValueError("炸了")), \
                mock.patch("builtins.print") as printed:
            self.assertEqual(shell.main(["600346"]), 0)
        envelope = json.loads(printed.call_args[0][0])
        self.assertEqual(envelope["errorCode"], "INTERNAL")
        self.assertEqual(envelope["status"], 500)
        self.assertIn("ValueError", envelope["message"])


if __name__ == "__main__":
    unittest.main()
