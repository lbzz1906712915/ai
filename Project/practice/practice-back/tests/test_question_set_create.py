"""新建题集的语义边界（_create_question_set）。

题集只由已有题目拼成：科目、题目必须真实存在且同科目；任一校验失败整批不写，
不留下半套题集。新建不按标题哈希，同标题可以并存。
"""
import contextlib
import pathlib
import sqlite3
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

import pycore.mixins.question_sets as question_sets_module  # noqa: E402
from pycore.mixins.question_sets import QuestionSetsMixin  # noqa: E402

DDL = (
    "CREATE TABLE subjects(id TEXT PRIMARY KEY, name TEXT)",
    "CREATE TABLE questions(id TEXT PRIMARY KEY, subject_id TEXT, deleted_at TEXT)",
    "CREATE TABLE question_sets(id TEXT PRIMARY KEY, subject_id TEXT, title TEXT, source TEXT,"
    " status TEXT, created_at TEXT, updated_at TEXT, difficulty TEXT)",
    "CREATE TABLE question_set_items(question_set_id TEXT, question_id TEXT, sort_order INTEGER)",
)


class CreateQuestionSetTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        for stmt in DDL:
            self.db.execute(stmt)
        self.db.execute("INSERT INTO subjects VALUES('sub-1','数量关系')")
        self.db.execute("INSERT INTO subjects VALUES('sub-2','公共基础知识')")
        for n in range(1, 4):
            self.db.execute("INSERT INTO questions VALUES(?,?,NULL)", (f"q{n}", "sub-1"))
        self.db.execute("INSERT INTO questions VALUES('other','sub-2',NULL)")
        self.db.execute("INSERT INTO questions VALUES('gone','sub-1','t0')")
        self.db.commit()

        @contextlib.contextmanager
        def fake_with_db():
            yield self.db
        self._patched = (question_sets_module, question_sets_module.with_db)
        question_sets_module.with_db = fake_with_db
        self.addCleanup(setattr, self._patched[0], "with_db", self._patched[1])

    class Handler(QuestionSetsMixin):
        body = {}

        def _body(self):
            return dict(self.body)

    def create(self, **body):
        h = self.Handler()
        h.body = body
        return QuestionSetsMixin._create_question_set(h)

    def set_count(self):
        return self.db.execute("SELECT COUNT(*) FROM question_sets").fetchone()[0]

    def test_creates_set_with_ordered_questions(self):
        result = self.create(subject_id="sub-1", title="数量关系·数列·第1套", question_ids=["q3", "q1"])
        self.assertTrue(result["ok"])
        self.assertTrue(result["verified"])
        self.assertEqual(result["question_set"]["question_count"], 2)
        rows = self.db.execute(
            "SELECT question_id,sort_order FROM question_set_items ORDER BY sort_order").fetchall()
        self.assertEqual([tuple(r) for r in rows], [("q3", 0), ("q1", 1)])
        stored = self.db.execute("SELECT source,status,difficulty FROM question_sets").fetchone()
        self.assertEqual(tuple(stored), ("manual", "ready", None))

    def test_same_title_can_coexist(self):
        self.create(subject_id="sub-1", title="同名", question_ids=["q1"])
        second = self.create(subject_id="sub-1", title="同名", question_ids=["q2"])
        self.assertTrue(second["ok"])
        self.assertEqual(self.set_count(), 2)

    def test_unknown_question_aborts_without_writing(self):
        code, payload = self.create(
            subject_id="sub-1", title="半套", question_ids=["q1", "missing"])
        self.assertEqual(code, 404)
        self.assertEqual(payload["error_code"], "QUESTION_NOT_FOUND")
        self.assertEqual(payload["missing"], ["missing"])
        self.assertFalse(payload["written"])
        self.assertEqual(self.set_count(), 0)

    def test_archived_question_counts_as_missing(self):
        code, payload = self.create(subject_id="sub-1", title="含归档", question_ids=["gone"])
        self.assertEqual(code, 404)
        self.assertEqual(payload["missing"], ["gone"])
        self.assertEqual(self.set_count(), 0)

    def test_question_from_other_subject_is_rejected(self):
        code, payload = self.create(subject_id="sub-1", title="混科目", question_ids=["q1", "other"])
        self.assertEqual(code, 400)
        self.assertEqual(payload["error_code"], "SUBJECT_MISMATCH")
        self.assertEqual(self.set_count(), 0)

    def test_unknown_subject_is_rejected(self):
        code, payload = self.create(subject_id="sub-x", title="无科目", question_ids=["q1"])
        self.assertEqual(code, 404)
        self.assertEqual(payload["error_code"], "SUBJECT_NOT_FOUND")
        self.assertEqual(self.set_count(), 0)

    def test_invalid_fields_are_rejected(self):
        cases = (
            (dict(title="x", question_ids=["q1"]), "SUBJECT_REQUIRED"),
            (dict(subject_id="sub-1", title="  ", question_ids=["q1"]), "TITLE_REQUIRED"),
            (dict(subject_id="sub-1", title="x", question_ids=[]), "QUESTIONS_REQUIRED"),
            (dict(subject_id="sub-1", title="x", question_ids=["q1", "q1"]), "DUPLICATE_QUESTION"),
            (dict(subject_id="sub-1", title="x", question_ids=["q1"], source="true_exam_import"),
             "INVALID_SOURCE"),
            (dict(subject_id="sub-1", title="x", question_ids=["q1"], difficulty="hard"),
             "INVALID_DIFFICULTY"),
        )
        for body, code_name in cases:
            with self.subTest(body=body):
                code, payload = self.create(**body)
                self.assertEqual(code, 400)
                self.assertEqual(payload["error_code"], code_name)
        self.assertEqual(self.set_count(), 0)


if __name__ == "__main__":
    unittest.main()
