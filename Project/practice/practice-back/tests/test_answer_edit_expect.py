"""改答案接口自带的 expect 反悔开关。

它替代"先 GET /answer-edits/latest 核对再 POST"的两次往返：写了的字段必须全部
命中题号定位到的实际作答，否则拒绝写入。这里只测这段纯比较逻辑——它决定误改会不会
落库，所以逐条钉住语义，不碰数据库。
"""
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from pycore.mixins.answer_edits import AnswerEditsMixin  # noqa: E402


BEFORE = {
    "session_id": "s-1",
    "question_set_title": "数学1·一元函数积分学（五）",
    "position": 3,
    "question_id": "q-1",
    "stem": "由曲线 $y=\\sqrt{x}$、直线 $x=4$ 与 $x$ 轴所围图形绕 $x$ 轴旋转一周",
    "selected_answer": "A",
    "result": "wrong",
    "correct_answer": "C",
}


class ExpectGuardTest(unittest.TestCase):
    def setUp(self):
        self.edit = AnswerEditsMixin()

    def check(self, expect, before=None):
        body = {} if expect is None else {"expect": expect}
        return self.edit._check_expect(body, BEFORE if before is None else before)

    def test_absent_expect_passes_through(self):
        self.assertIsNone(self.check(None))

    def test_all_matching_fields_pass(self):
        self.assertIsNone(self.check({
            "question_id": "q-1",
            "position": 3,
            "result": "wrong",
            "selected_answer": "A",
            "correct_answer": "C",
        }))

    def test_mismatch_is_409_and_carries_actual(self):
        code, payload = self.check({"correct_answer": "D"})
        self.assertEqual(code, 409)
        self.assertEqual(payload["error_code"], "EXPECT_MISMATCH")
        self.assertEqual(payload["mismatch"]["correct_answer"], {"expected": "D", "actual": "C"})
        # 拒绝响应要自带完整当前作答，调用方不用再补一次 GET。
        self.assertEqual(payload["answer"]["stem"], BEFORE["stem"])

    def test_stem_matches_by_fragment(self):
        self.assertIsNone(self.check({"stem": "绕 $x$ 轴旋转"}))
        code, _ = self.check({"stem": "绕 $y$ 轴旋转"})
        self.assertEqual(code, 409)

    def test_blank_stem_is_rejected_as_bad_request(self):
        code, payload = self.check({"stem": "   "})
        self.assertEqual(code, 400)
        self.assertNotEqual(payload.get("error_code"), "EXPECT_MISMATCH")

    def test_option_letters_ignore_case_and_space(self):
        self.assertIsNone(self.check({"selected_answer": " a ", "correct_answer": "c"}))

    def test_unanswered_accepts_null_and_empty_string(self):
        unanswered = dict(BEFORE, selected_answer=None, result="unanswered")
        self.assertIsNone(self.check({"selected_answer": None}, unanswered))
        self.assertIsNone(self.check({"selected_answer": ""}, unanswered))
        self.assertEqual(self.check({"selected_answer": "A"}, unanswered)[0], 409)

    def test_result_is_case_insensitive_but_value_strict(self):
        self.assertIsNone(self.check({"result": "WRONG"}))
        self.assertEqual(self.check({"result": "correct"})[0], 409)

    def test_position_requires_an_integer(self):
        self.assertEqual(self.check({"position": "3"})[0], 409)
        self.assertEqual(self.check({"position": True})[0], 409)

    def test_unknown_field_is_a_400_not_a_silent_pass(self):
        code, payload = self.check({"corect_answer": "C"})
        self.assertEqual(code, 400)
        self.assertIn("corect_answer", payload["error"])

    def test_empty_or_non_object_expect_is_a_400(self):
        self.assertEqual(self.check({})[0], 400)
        self.assertEqual(self.check("C")[0], 400)

    def test_multiple_mismatches_are_all_reported(self):
        _, payload = self.check({"selected_answer": "B", "correct_answer": "D"})
        self.assertEqual(set(payload["mismatch"]), {"selected_answer", "correct_answer"})


if __name__ == "__main__":
    unittest.main()
