"""批量改题集标题的语义边界（_rename_question_sets）。

改名只动显示名：题集 id、题目 id、题目内容一律不变，历史作答与统计不受影响；
会话里存的题集名快照一并同步，避免同一套题在题库页和记录页出现两个名字。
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
    "CREATE TABLE question_sets(id TEXT PRIMARY KEY, title TEXT, updated_at TEXT)",
    "CREATE TABLE practice_sessions(id TEXT PRIMARY KEY, question_set_id TEXT, question_set_title TEXT)",
    "CREATE TABLE question_set_items(question_set_id TEXT, question_id TEXT, sort_order INTEGER)",
    "CREATE TABLE questions(id TEXT PRIMARY KEY, stem TEXT)",
)


class RenameQuestionSetsTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        for stmt in DDL:
            self.db.execute(stmt)
        self.db.execute("INSERT INTO question_sets VALUES('set-a','数学1·2018年真题·第1套','t0')")
        self.db.execute("INSERT INTO question_sets VALUES('set-b','时政·2026年1月·第1套','t0')")
        self.db.execute("INSERT INTO question_set_items VALUES('set-a','q1',0)")
        self.db.execute("INSERT INTO questions VALUES('q1','原题')")
        self.db.execute(
            "INSERT INTO practice_sessions VALUES('s1','set-a','数学1·2018年真题·第1套')")
        # 预置数据的隐式事务先收尾：改名接口自己开 BEGIN IMMEDIATE 事务。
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

    def rename(self, sets):
        h = self.Handler()
        h.body = {"sets": sets}
        return QuestionSetsMixin._rename_question_sets(h)

    def title_of(self, set_id):
        return self.db.execute(
            "SELECT title FROM question_sets WHERE id=?", (set_id,)).fetchone()[0]

    def test_rename_changes_title_but_keeps_set_and_question_identity(self):
        result = self.rename([{"id": "set-a", "title": "数学1·2018年真题"}])
        self.assertTrue(result["ok"])
        self.assertEqual(result["renamed_count"], 1)
        self.assertEqual(self.title_of("set-a"), "数学1·2018年真题")
        # 题集身份与题目关联原地保留
        self.assertEqual(
            self.db.execute("SELECT COUNT(*) FROM question_set_items WHERE question_set_id='set-a'").fetchone()[0],
            1)
        self.assertEqual(
            self.db.execute("SELECT stem FROM questions WHERE id='q1'").fetchone()[0], "原题")

    def test_session_title_snapshot_follows_the_rename(self):
        self.rename([{"id": "set-a", "title": "数学1·2018年真题"}])
        stored = self.db.execute(
            "SELECT question_set_title FROM practice_sessions WHERE id='s1'").fetchone()[0]
        self.assertEqual(stored, "数学1·2018年真题")

    def test_batch_renames_every_set_in_one_call(self):
        result = self.rename([
            {"id": "set-a", "title": "数学1·2018年真题"},
            {"id": "set-b", "title": "时政·2026年1月"},
        ])
        self.assertTrue(result["ok"])
        self.assertEqual(result["renamed_count"], 2)
        self.assertEqual(self.title_of("set-b"), "时政·2026年1月")

    def test_unknown_id_aborts_whole_batch_without_writing(self):
        code, payload = self.rename([
            {"id": "set-a", "title": "数学1·2018年真题"},
            {"id": "set-missing", "title": "不存在"},
        ])
        self.assertEqual(code, 404)
        self.assertFalse(payload["ok"])
        self.assertFalse(payload["written"])
        # 整批不写：已存在的题集标题保持原样
        self.assertEqual(self.title_of("set-a"), "数学1·2018年真题·第1套")

    def test_duplicate_target_titles_in_one_batch_are_rejected(self):
        code, payload = self.rename([
            {"id": "set-a", "title": "同名"},
            {"id": "set-b", "title": "同名"},
        ])
        self.assertEqual(code, 400)
        self.assertEqual(self.title_of("set-a"), "数学1·2018年真题·第1套")

    def test_empty_title_is_rejected(self):
        code, _ = self.rename([{"id": "set-a", "title": "  "}])
        self.assertEqual(code, 400)
        self.assertEqual(self.title_of("set-a"), "数学1·2018年真题·第1套")

    def test_same_title_is_a_no_op(self):
        result = self.rename([{"id": "set-a", "title": "数学1·2018年真题·第1套"}])
        self.assertTrue(result["ok"])
        self.assertEqual(result["renamed_count"], 0)


if __name__ == "__main__":
    unittest.main()
