"""统一交卷判定纯函数：与历史答案修正的归一化保持同口径。"""
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from pycore.mixins.practice import _answer_result, _canon_answer  # noqa: E402


class AnswerScoringTest(unittest.TestCase):
    def test_normalizes_case_spaces_and_chinese_comma(self):
        self.assertEqual(_canon_answer(" a， C "), frozenset({"A", "C"}))

    def test_single_and_multiple_use_same_set_rule(self):
        self.assertEqual(_answer_result("a", "A"), "correct")
        self.assertEqual(_answer_result(" C,A ", "a,c"), "correct")
        self.assertEqual(_answer_result("A,B", "A"), "wrong")

    def test_empty_is_unanswered(self):
        self.assertEqual(_answer_result(None, "A"), "unanswered")
        self.assertEqual(_answer_result("  ", "A"), "unanswered")


if __name__ == "__main__":
    unittest.main()
