"""绘图守卫与渲染测试：pycore.plot 是纯实现层，不起服务、不碰数据库。

跑法（在 practice-back 目录下）：python3 -m unittest discover -s tests -q
"""
import base64
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from pycore import plot  # noqa: E402
from pycore.plot import PlotError, render  # noqa: E402


def q(**params):
    """把关键字拼成 urllib.parse.parse_qs 的形态（每个值是列表）。"""
    return {k: [str(v)] for k, v in params.items()}


class FormulaGuardTest(unittest.TestCase):
    """非法输入必须在碰绘图依赖之前被挡下，并给出可分支的错误码。"""

    def assert_rejected(self, params, code):
        with self.assertRaises(PlotError) as caught:
            render(params)
        self.assertEqual(caught.exception.code, code)
        self.assertEqual(caught.exception.status, 400)
        self.assertTrue(caught.exception.message.strip(), "错误信息不能为空")

    def test_empty_formula(self):
        self.assert_rejected(q(formula="   "), "EMPTY_FORMULA")

    def test_too_many_curves(self):
        many = ";".join(f"x+{i}" for i in range(plot.MAX_CURVES + 1))
        self.assert_rejected(q(formula=many), "TOO_MANY_CURVES")

    def test_formula_too_long(self):
        self.assert_rejected(q(formula="x" * (plot.MAX_EXPRESSION_CHARS + 1)), "FORMULA_TOO_LONG")

    def test_non_ascii_symbol_rejected(self):
        self.assert_rejected(q(formula="x + 未定义量"), "INVALID_FORMULA")

    def test_unknown_name_including_call_style(self):
        """函数式写法也按未知符号挡下，不能漏成执行。"""
        self.assert_rejected(q(formula="system(x)"), "UNKNOWN_SYMBOL")

    def test_wrong_arity(self):
        self.assert_rejected(q(formula="log(x,2)"), "WRONG_ARITY")

    def test_formula_without_variable(self):
        self.assert_rejected(q(formula="1"), "NO_VARIABLE")

    def test_syntax_error(self):
        self.assert_rejected(q(formula="x*("), "INVALID_FORMULA")

    def test_bad_range(self):
        self.assert_rejected(q(formula="x", x_min="5", x_max="5"), "INVALID_RANGE")

    def test_title_too_long(self):
        self.assert_rejected(q(formula="x", title="题" * 81), "TITLE_TOO_LONG")

    def test_rejects_import_expression(self):
        """注入类写法必须落在守卫错误码上，不能变成 500。"""
        for evil in ("__import__('os').system('id')", "x.__class__", "open('/etc/passwd')"):
            with self.subTest(formula=evil):
                with self.assertRaises(PlotError) as caught:
                    render(q(formula=evil))
                self.assertNotEqual(caught.exception.code, "EVALUATION_FAILED")


class RenderTest(unittest.TestCase):
    def setUp(self):
        if not plot.availability():
            self.skipTest("本机服务端缺少 numpy/matplotlib，跳过真实渲染")

    def test_returns_png_data_url(self):
        payload, warnings = render(q(formula="x**2", x_min="-3", x_max="3"))
        image = payload["image"]
        self.assertTrue(payload["ok"])
        self.assertEqual(image["mediaType"], "image/png")
        self.assertTrue(image["dataUrl"].startswith("data:image/png;base64,"))
        self.assertEqual(base64.b64decode(image["dataUrl"].split(",", 1)[1])[:4], b"\x89PNG")
        self.assertEqual(image["width"], plot.DEFAULT_SIZE[0])
        self.assertEqual(payload["xRange"], [-3.0, 3.0])
        self.assertEqual(warnings, [])

    def test_alias_formula_warns_but_renders(self):
        payload, warnings = render(q(formula="ln(x)", x_min="0.1", x_max="5"))
        self.assertTrue(payload["image"]["dataUrl"].startswith("data:image/png;base64,"))
        self.assertTrue(any("别名" in w for w in warnings), f"应提示别名写法：{warnings}")

    def test_multiple_curves_share_one_canvas(self):
        payload, _ = render(q(formula="x; x**2; sin(x)"))
        self.assertEqual(len(payload["formulas"]), 3)
        self.assertGreater(payload["image"]["bytes"], 1000)

    def test_no_real_values_in_range(self):
        with self.assertRaises(PlotError) as caught:
            render(q(formula="sqrt(x)", x_min="-5", x_max="-1"))
        self.assertEqual(caught.exception.code, "NO_REAL_VALUES")


if __name__ == "__main__":
    unittest.main()
