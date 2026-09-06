"""统一响应形状测试：全服务的失败响应只能长成一种样子。

前端 api.js 只读 error，AI 侧读 message，两者必须是同一句话；
这条约定由 util.fail() 单点保证，任何改动破坏它都会在这里失败。
"""
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from pycore.util import fail, ok  # noqa: E402


class OkShapeTest(unittest.TestCase):
    def test_ok_merges_payload(self):
        self.assertEqual(ok({"id": "q1"}), {"ok": True, "id": "q1"})

    def test_ok_does_not_invent_error_fields(self):
        self.assertNotIn("error", ok({"a": 1}))


class FailShapeTest(unittest.TestCase):
    def test_error_and_message_are_the_same_sentence(self):
        code, payload = fail(400, "公式不能为空")
        self.assertEqual(code, 400)
        self.assertIs(payload["ok"], False)
        self.assertEqual(payload["error"], "公式不能为空")
        self.assertEqual(payload["message"], payload["error"])

    def test_error_code_only_when_given(self):
        _, with_code = fail(404, "题集不存在", error_code="NOT_FOUND")
        self.assertEqual(with_code["error_code"], "NOT_FOUND")
        _, without = fail(400, "参数不对")
        self.assertNotIn("error_code", without)

    def test_empty_detail_is_omitted(self):
        _, payload = fail(400, "参数不对")
        self.assertNotIn("detail", payload)
        _, payload = fail(400, "参数不对", detail="x 必须是数字")
        self.assertEqual(payload["detail"], "x 必须是数字")

    def test_extras_are_merged_verbatim(self):
        _, payload = fail(400, "题集校验未通过", error_code="VALIDATION_FAILED",
                          written=False, errors=["第 3 题缺答案"], summary={"total": 20})
        self.assertIs(payload["written"], False)
        self.assertEqual(payload["errors"], ["第 3 题缺答案"])
        self.assertEqual(payload["summary"], {"total": 20})

    def test_extra_cannot_silently_overwrite_the_contract(self):
        """附加字段不许顶掉 ok/error/message，否则前端就读不到错误了。"""
        _, payload = fail(400, "原句", **{"ok": True})
        self.assertIs(payload["ok"], False)
        self.assertEqual(payload["error"], "原句")


if __name__ == "__main__":
    unittest.main()
