"""题集导入 source 分档测试：题量规则与考点归类校验不能各说一套。

时政月度题集（source=current_affairs_import）按原资料实际题量导入，1-120 题，
且每题必须带属于该科目的考点 topic_id——交卷后按考点统计的数据就来自逐题 topic_id。
专项精编（source=ai_special_import）固定 10 题，按用户指定考点收口，不走 12/6/2 配比。
其余分档（默认 20 题 / true_exam_import 50-120 / unified 20-50-100-110）在此钉住不回退。
"""
import pathlib
import sqlite3
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from pycore.mixins.ai_question_sets import AIQuestionSetsMixin  # noqa: E402

DDL = (
    "CREATE TABLE subjects(id TEXT PRIMARY KEY, name TEXT)",
    "CREATE TABLE topics(id TEXT PRIMARY KEY, subject_id TEXT, name TEXT)",
    "CREATE TABLE questions(id TEXT PRIMARY KEY, stem TEXT, topic_id TEXT, deleted_at TEXT)",
    "CREATE TABLE question_sets(id TEXT PRIMARY KEY, subject_id TEXT, title TEXT)",
)


def make_question(topic_id=None, stem="题干内容要足够长"):
    item = {
        "stem": stem,
        "explanation": "解析说明这道题为什么选 A。",
        "answer": "A",
        "weight": 1,
        "question_type": "single_choice",
        "options": [
            {"key": "A", "content": "选项甲"},
            {"key": "B", "content": "选项乙"},
            {"key": "C", "content": "选项丙"},
            {"key": "D", "content": "选项丁"},
        ],
    }
    if topic_id is not None:
        item["topic_id"] = topic_id
    return item


class ImportSourceTest(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        for stmt in DDL:
            self.conn.execute(stmt)
        self.conn.execute("INSERT INTO subjects VALUES('sub-1','时政')")
        self.conn.execute("INSERT INTO topics VALUES('tp-1','sub-1','2026年1月')")
        self.validator = AIQuestionSetsMixin()

    def payload(self, count, source=None, topic_per_question=None):
        body = {
            "subject_id": "sub-1",
            "topic_id": "tp-1",
            "title": "时政·2026年1月·第1套",
            "questions": [
                make_question(topic_id=topic_per_question, stem=f"题干内容要足够长 {i}")
                for i in range(1, count + 1)
            ],
        }
        if source is not None:
            body["source"] = source
        return body

    def validate(self, body):
        errors, _warnings, _summary = self.validator._validate_question_set(self.conn, body)
        return [e for e in errors if e.get("code") == "QUESTION_COUNT"
                or str(e.get("field", "")).endswith(".topic_id")]

    def all_errors(self, body):
        errors, _warnings, _summary = self.validator._validate_question_set(self.conn, body)
        return errors

    def codes(self, body):
        return [e.get("code") for e in self.all_errors(body)]

    def test_material_import_skips_answer_balancing(self):
        """导入原卷不按 AI 出题配平：20 题全选 A 的时政月度题集照样过闸。"""
        body = self.payload(20, "current_affairs_import", "tp-1")
        self.assertNotIn("ANSWER_DISTRIBUTION", self.codes(body))
        self.assertNotIn("WEIGHT_DISTRIBUTION", self.codes(body))
        self.assertEqual(self.validate(body), [])

    def test_generated_set_keeps_answer_balancing(self):
        """出题侧的配平闸门不能被放松：默认 source 20 题全选 A 必须报配平错误。"""
        codes = self.codes(self.payload(20))
        self.assertIn("ANSWER_DISTRIBUTION", codes)
        self.assertIn("WEIGHT_DISTRIBUTION", codes)

    def test_monthly_accepts_actual_paper_size(self):
        """时政月度题集按原资料题量放行（24 题），逐题带考点即通过。"""
        self.assertEqual(self.validate(self.payload(24, "current_affairs_import", "tp-1")), [])

    def test_monthly_rejects_out_of_range(self):
        errs = self.validate(self.payload(121, "current_affairs_import", "tp-1"))
        self.assertTrue(errs and errs[0]["code"] == "QUESTION_COUNT", errs)

    def test_monthly_requires_per_question_topic(self):
        """考点归类是硬要求：缺 topic_id 或考点不属于该科目都拦下。"""
        errs = self.validate(self.payload(24, "current_affairs_import", None))
        self.assertTrue(errs and errs[0]["field"].endswith(".topic_id"), errs)
        errs = self.validate(self.payload(24, "current_affairs_import", "tp-其他科目"))
        self.assertTrue(errs and errs[0]["field"].endswith(".topic_id"), errs)

    def test_default_source_still_locked_to_twenty(self):
        self.assertEqual(self.validate(self.payload(24)), self.validate(self.payload(24)))
        self.assertTrue(self.validate(self.payload(24)))
        self.assertEqual(self.validate(self.payload(20)), [])

    def test_true_exam_band_unchanged(self):
        self.assertEqual(self.validate(self.payload(110, "true_exam_import")), [])
        self.assertTrue(self.validate(self.payload(30, "true_exam_import")))

    def test_special_import_locked_to_ten(self):
        """专项精编固定 10 题：多一道少一道都拦下。"""
        self.assertEqual(self.validate(self.payload(10, "ai_special_import", "tp-1")), [])
        self.assertTrue(self.validate(self.payload(9, "ai_special_import", "tp-1")))
        self.assertTrue(self.validate(self.payload(11, "ai_special_import", "tp-1")))

    def test_special_import_top_topic_only(self):
        """专项精编只要求顶层 topic_id，不逐题带考点。"""
        body = self.payload(10, "ai_special_import", None)
        # 顶层 topic_id 仍是必填，这里缺顶层考点要报错
        body["topic_id"] = None
        errs = self.all_errors(body)
        self.assertTrue(errs and any(e.get("field") == "topic_id" for e in errs), errs)
        # 不逐题带考点也能过闸（顶层已归类）
        self.assertEqual(self.validate(self.payload(10, "ai_special_import", None)), [])

    def test_special_import_answer_distribution_2_to_3(self):
        """专项精编不走 12/6/2，但 A-D 每字母须在 2-3 题之间。"""
        def body_with_answers(answers):
            body = self.payload(len(answers), "ai_special_import", "tp-1")
            for i, a in enumerate(answers):
                body["questions"][i]["answer"] = a
            return body
        # A3 B3 C2 D2：过闸
        errors, _w, _s = self.validator._validate_question_set(
            self.conn, body_with_answers(["A","A","A","B","B","B","C","C","D","D"]))
        self.assertNotIn("ANSWER_DISTRIBUTION", [e.get("code") for e in errors])
        # 10×全A：触发专项答案分布错误
        codes = [e.get("code") for e in self.all_errors(body_with_answers(["A"]*10))]
        self.assertIn("ANSWER_DISTRIBUTION", codes)

    def test_special_import_free_weights(self):
        """专项精编逐题自由权重，不校验 12/6/2。"""
        body = self.payload(10, "ai_special_import", "tp-1")
        errors, _w, summary = self.validator._validate_question_set(self.conn, body)
        self.assertNotIn("WEIGHT_DISTRIBUTION", [e.get("code") for e in errors])


if __name__ == "__main__":
    unittest.main()
