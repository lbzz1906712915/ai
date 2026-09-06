"""合并后改答案接口 /answer-edits/latest/fix 的纯判定逻辑。

fix 接口的写入路径都依赖两个小函数：选项串归一化（_canon_selection，与交卷
判定同口径）和按正解集合判定结果（_result_for）。这里把它们钉住，数据库路径
由 self_check 与真实调用来覆盖。
"""
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from pycore.mixins.answer_edits import AnswerEditsMixin  # noqa: E402


class CanonSelectionTest(unittest.TestCase):
    def setUp(self):
        self.edit = AnswerEditsMixin()

    def test_case_and_space_are_normalized(self):
        self.assertEqual(self.edit._canon_selection(" a "), frozenset({"A"}))
        self.assertEqual(self.edit._canon_selection("a,c"), frozenset({"A", "C"}))
        # 中文逗号与空格一并吃掉
        self.assertEqual(self.edit._canon_selection("A， C"), frozenset({"A", "C"}))

    def test_none_is_empty(self):
        self.assertEqual(self.edit._canon_selection(None), frozenset())

    def test_same_selection_ignores_case_and_order(self):
        self.assertTrue(self.edit._same_selection("a", "A"))
        self.assertTrue(self.edit._same_selection("C,A", "a,c"))
        self.assertFalse(self.edit._same_selection("A", "B"))
        self.assertTrue(self.edit._same_selection(None, None))
        self.assertFalse(self.edit._same_selection(None, "A"))


class ResultForTest(unittest.TestCase):
    def setUp(self):
        self.edit = AnswerEditsMixin()

    def test_unanswered_stays_unanswered(self):
        self.assertEqual(self.edit._result_for(None, frozenset({"A"})), "unanswered")
        self.assertEqual(self.edit._result_for("", frozenset({"A"})), "unanswered")

    def test_correct_when_selection_matches_key_set(self):
        self.assertEqual(self.edit._result_for("A", frozenset({"A"})), "correct")
        self.assertEqual(self.edit._result_for("a", frozenset({"A"})), "correct")

    def test_wrong_when_selection_differs_from_key(self):
        self.assertEqual(self.edit._result_for("B", frozenset({"A"})), "wrong")
        self.assertEqual(self.edit._result_for("A,B", frozenset({"A"})), "wrong")


if __name__ == "__main__":
    unittest.main()
