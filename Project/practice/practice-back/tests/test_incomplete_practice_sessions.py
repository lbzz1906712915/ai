"""未完成题集查询与单题清空接口。"""
import contextlib
import pathlib
import sqlite3
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from pycore.mixins.practice import PracticeMixin  # noqa: E402


DDL = """
CREATE TABLE subjects(id TEXT PRIMARY KEY, name TEXT);
CREATE TABLE question_sets(id TEXT PRIMARY KEY, title TEXT);
CREATE TABLE practice_sessions(
  id TEXT PRIMARY KEY, question_set_id TEXT, subject_id TEXT,
  question_set_title TEXT, status TEXT, started_at TEXT,
  elapsed_seconds INTEGER DEFAULT 0, settle_mode TEXT DEFAULT 'deferred',
  answered_count INTEGER DEFAULT 0, correct_count INTEGER DEFAULT 0,
  wrong_count INTEGER DEFAULT 0, item_count INTEGER DEFAULT 0);
CREATE TABLE practice_session_items(
  id TEXT PRIMARY KEY, session_id TEXT, question_id TEXT,
  question_snapshot TEXT DEFAULT '{}', correct_answer TEXT DEFAULT '', sort_order INTEGER);
CREATE TABLE practice_answer_drafts(
  session_item_id TEXT PRIMARY KEY, session_id TEXT,
  selected_answer TEXT, updated_at TEXT);
CREATE TABLE practice_item_settlements(
  session_item_id TEXT PRIMARY KEY, session_id TEXT, question_id TEXT,
  selected_answer TEXT, result TEXT, settled_at TEXT);
CREATE TABLE practice_item_drafts(
  session_item_id TEXT PRIMARY KEY, session_id TEXT, strokes_json TEXT, updated_at TEXT);
"""


class TestPractice(PracticeMixin):
    body = {}

    def _body(self):
        return self.body


class IncompletePracticeSessionsTest(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(DDL)
        self.conn.execute("INSERT INTO subjects VALUES('sub-1','数学1')")
        self.conn.execute("INSERT INTO question_sets VALUES('set-1','真实题集一')")
        self.conn.execute("INSERT INTO question_sets VALUES('set-2','真实题集二')")

        self.add_session("partial", "set-1", "in_progress", "immediate", 4, "2026-10-01")
        self.conn.execute("UPDATE practice_sessions SET answered_count=3,correct_count=2,wrong_count=1 WHERE id='partial'")
        self.add_item("partial", 1, "A", "wrong")
        self.add_item("partial", 2, "B", "correct")
        self.add_item("partial", 3, None, None)
        self.add_item("partial", 4, None, None)
        # Settlement alone counts when a legacy/mid-transition draft is absent.
        self.conn.execute(
            "INSERT INTO practice_item_settlements VALUES('partial:2','partial','q3','A','correct','t')")
        self.conn.execute(
            "INSERT INTO practice_answer_drafts VALUES('partial:0','partial','A','t')")
        self.conn.execute(
            "INSERT INTO practice_item_settlements VALUES('partial:0','partial','q1','A','wrong','t')")
        self.conn.execute(
            "INSERT INTO practice_answer_drafts VALUES('partial:1','partial','B','t')")
        self.conn.execute(
            "INSERT INTO practice_item_settlements VALUES('partial:1','partial','q2','B','correct','t')")
        self.conn.execute(
            "INSERT INTO practice_item_drafts VALUES('partial:0','partial','{\"strokes\":[1]}','t')")

        self.add_session("complete", "set-2", "in_progress", "deferred", 1, "2026-10-02")
        self.add_item("complete", 1, "A", None)
        self.conn.execute(
            "INSERT INTO practice_answer_drafts VALUES('complete:0','complete','A','t')")
        self.add_session("empty", "set-1", "in_progress", "deferred", 1, "2026-10-03")
        self.add_item("empty", 1, None, None)
        self.add_session("paused", "set-2", "paused", "deferred", 2, "2026-10-04")
        self.add_item("paused", 1, "C", None)
        self.add_item("paused", 2, None, None)
        self.conn.execute(
            "INSERT INTO practice_answer_drafts VALUES('paused:0','paused','C','t')")
        self.add_session("submitted", "set-2", "submitted", "deferred", 1, "2026-10-05")
        self.add_item("submitted", 1, "A", None)
        self.conn.execute(
            "INSERT INTO practice_answer_drafts VALUES('submitted:0','submitted','A','t')")
        self.add_session("wrong-book", None, "in_progress", "immediate", 2, "2026-10-06")
        self.add_item("wrong-book", 1, "D", "wrong")
        self.add_item("wrong-book", 2, None, None)
        self.conn.execute(
            "INSERT INTO practice_answer_drafts VALUES('wrong-book:0','wrong-book','D','t')")
        self.conn.commit()

        @contextlib.contextmanager
        def db():
            yield self.conn

        self.patch = mock.patch("pycore.mixins.practice.with_db", db)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.api = TestPractice()

    def tearDown(self):
        self.conn.close()

    def add_session(self, sid, set_id, status, mode, count, started):
        self.conn.execute(
            "INSERT INTO practice_sessions(id,question_set_id,subject_id,question_set_title,"
            "status,started_at,elapsed_seconds,settle_mode,item_count) VALUES(?,?,?,?,?,?,?,?,?)",
            (sid, set_id, "sub-1", sid, status, started, 17, mode, count),
        )

    def add_item(self, sid, number, answer, result):
        self.conn.execute(
            "INSERT INTO practice_session_items(id,session_id,question_id,question_snapshot,"
            "correct_answer,sort_order) VALUES(?,?,?,?,?,?)",
            (f"{sid}:{number-1}", sid, f"q{number}", '{"stem":"private question text"}', "A", number-1),
        )

    def test_list_only_partially_answered_open_question_sets_as_summaries(self):
        result = self.api._incomplete_practice_sessions()
        self.assertTrue(result["ok"])
        self.assertEqual(result["count"], 2)
        self.assertEqual([s["session_id"] for s in result["sessions"]], ["paused", "partial"])
        first = result["sessions"][0]
        self.assertEqual((first["answered_count"], first["item_count"], first["unanswered_count"]), (1, 2, 1))
        self.assertNotIn("items", first)
        self.assertNotIn("stem", first)
        partial = result["sessions"][1]
        self.assertEqual(partial["settle_mode"], "immediate")
        self.assertEqual((partial["answered_count"], partial["item_count"], partial["unanswered_count"]), (3, 4, 1))

    def test_clear_answer_removes_only_answer_and_settlement_but_keeps_pen_draft(self):
        result = self.api._clear_answer("partial", "partial:0")
        self.assertTrue(result["ok"])
        self.assertTrue(result["cleared"])
        self.assertIsNone(self.conn.execute(
            "SELECT selected_answer FROM practice_answer_drafts WHERE session_item_id='partial:0'"
        ).fetchone())
        self.assertIsNone(self.conn.execute(
            "SELECT result FROM practice_item_settlements WHERE session_item_id='partial:0'"
        ).fetchone())
        self.assertEqual(self.conn.execute(
            "SELECT strokes_json FROM practice_item_drafts WHERE session_item_id='partial:0'"
        ).fetchone()[0], '{"strokes":[1]}')
        counters = self.conn.execute(
            "SELECT answered_count,correct_count,wrong_count FROM practice_sessions WHERE id='partial'"
        ).fetchone()
        self.assertEqual(tuple(counters), (2, 2, 0))

    def test_clear_deferred_answer_keeps_the_session_open(self):
        result = self.api._clear_answer("complete", "complete:0")
        self.assertTrue(result["ok"])
        self.assertEqual(self.conn.execute(
            "SELECT status FROM practice_sessions WHERE id='complete'"
        ).fetchone()[0], "in_progress")

    def test_settling_unanswered_recalculates_immediate_counts(self):
        self.api.body = {"session_item_id": "partial:0", "selected_answer": None}
        result = self.api._settle_item("partial")
        self.assertTrue(result["ok"])
        counters = self.conn.execute(
            "SELECT answered_count,correct_count,wrong_count FROM practice_sessions WHERE id='partial'"
        ).fetchone()
        self.assertEqual(tuple(counters), (2, 2, 0))

    def test_clear_unknown_item_or_closed_session_returns_404(self):
        unknown = self.api._clear_answer("partial", "other:0")
        self.assertEqual(unknown[0], 404)
        closed = self.api._clear_answer("submitted", "submitted:0")
        self.assertEqual(closed[0], 404)

    def test_batch_save_writes_all_answers_in_one_call(self):
        self.api.body = {"answers": [
            {"session_item_id": "partial:2", "selected_answer": "B"},
            {"session_item_id": "partial:3", "selected_answer": "C"},
        ]}
        result = self.api._save_answers("partial")
        self.assertTrue(result["ok"])
        self.assertEqual(result["saved"], 2)
        rows = dict(self.conn.execute(
            "SELECT session_item_id,selected_answer FROM practice_answer_drafts "
            "WHERE session_item_id IN ('partial:2','partial:3')"))
        self.assertEqual(rows, {"partial:2": "B", "partial:3": "C"})

    def test_batch_save_rejects_unknown_item_without_writing(self):
        before = self.conn.execute("SELECT COUNT(*) FROM practice_answer_drafts").fetchone()[0]
        self.api.body = {"answers": [
            {"session_item_id": "partial:2", "selected_answer": "B"},
            {"session_item_id": "other:0", "selected_answer": "A"},
        ]}
        result = self.api._save_answers("partial")
        self.assertEqual(result[0], 404)
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM practice_answer_drafts").fetchone()[0], before)


if __name__ == "__main__":
    unittest.main()
