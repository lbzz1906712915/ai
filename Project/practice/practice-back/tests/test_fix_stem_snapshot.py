"""/questions/fix-stem 的快照外科手术逻辑：只动文字键，其余键与作答统计零接触。

数据库路径由 self_check 与真实调用覆盖；这里钉住替换函数的语义边界。
"""
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from pycore.mixins.answer_edits import AnswerEditsMixin  # noqa: E402


def sample_snapshot():
    return {
        "schema_version": 2,
        "question_id": "question-x",
        "stem": "2026年1月1日起施行的哪部法律？",
        "stem_format": "plain",
        "explanation": "旧解析，时间为2026年1月1日。",
        "explanation_format": "plain",
        "error_tags": ["时间线"],
        "options": [{"option_key": "A", "content": "《国防教育法》", "content_format": "plain", "sort_order": 0}],
        "assets": [],
    }


class PatchSnapshotTextTest(unittest.TestCase):
    def setUp(self):
        self.edit = AnswerEditsMixin()
        self.snap = sample_snapshot()

    def test_stem_replacement_keeps_other_keys(self):
        changed = self.edit._patch_snapshot_text(self.snap, stem="2024年9月21日起施行的哪部法律？")
        self.assertTrue(changed)
        self.assertEqual(self.snap["stem"], "2024年9月21日起施行的哪部法律？")
        # 选项、错因标签、格式键一律不动
        self.assertEqual(self.snap["options"][0]["content"], "《国防教育法》")
        self.assertEqual(self.snap["error_tags"], ["时间线"])
        self.assertEqual(self.snap["stem_format"], "plain")
        self.assertEqual(self.snap["explanation"], "旧解析，时间为2026年1月1日。")

    def test_explanation_only(self):
        changed = self.edit._patch_snapshot_text(self.snap, explanation="新解析。")
        self.assertTrue(changed)
        self.assertEqual(self.snap["explanation"], "新解析。")
        self.assertEqual(self.snap["stem"], "2026年1月1日起施行的哪部法律？")

    def test_same_values_report_no_change(self):
        stem = self.snap["stem"]
        expl = self.snap["explanation"]
        self.assertFalse(self.edit._patch_snapshot_text(self.snap, stem=stem, explanation=expl))
        self.assertEqual(self.snap["stem"], stem)
        self.assertEqual(self.snap["explanation"], expl)

    def test_partial_none_means_no_touch(self):
        stem = self.snap["stem"]
        self.assertTrue(self.edit._patch_snapshot_text(self.snap, stem=None, explanation="只改解析。"))
        self.assertEqual(self.snap["stem"], stem)


if __name__ == "__main__":
    unittest.main()
