"""仪表盘「继续练习」取数测试：只打开过、一题没答的会话不能被当成待继续练习。

这条口径只由 _ACTIVE_SESSION_SELECT 决定；前端 dashboard.js 的 answered_count>0
是兜底，真正的判定在这里，所以用临时库直接跑这段 SQL 钉住它。
"""
import pathlib
import sqlite3
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from pycore.mixins.dashboard import _ACTIVE_SESSION_SELECT  # noqa: E402


DDL = (
    "CREATE TABLE question_sets(id TEXT PRIMARY KEY, title TEXT, status TEXT)",
    "CREATE TABLE practice_sessions(id TEXT PRIMARY KEY, question_set_id TEXT,"
    " question_set_title TEXT, status TEXT, started_at TEXT,"
    " elapsed_seconds INTEGER, item_count INTEGER)",
    "CREATE TABLE practice_answer_drafts(session_id TEXT, selected_answer TEXT)",
)


class ActiveSessionSelectTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        for stmt in DDL:
            self.db.execute(stmt)

    def add_session(self, sid, started_at, status="in_progress", answers=()):
        self.db.execute(
            "INSERT INTO practice_sessions(id,question_set_id,question_set_title,status,"
            "started_at,elapsed_seconds,item_count) VALUES(?,?,?,?,?,?,?)",
            (sid, "set-1", "题集一", status, started_at, 0, 20),
        )
        for answer in answers:
            self.db.execute(
                "INSERT INTO practice_answer_drafts(session_id,selected_answer) VALUES(?,?)",
                (sid, answer),
            )

    def test_session_without_any_answer_is_not_active(self):
        self.add_session("s-empty", "2026-09-01T00:00:00Z")
        self.assertIsNone(self.db.execute(_ACTIVE_SESSION_SELECT).fetchone())

    def test_blank_answer_does_not_count(self):
        self.add_session("s-blank", "2026-09-01T00:00:00Z", answers=["", None])
        self.assertIsNone(self.db.execute(_ACTIVE_SESSION_SELECT).fetchone())

    def test_answered_session_is_active_and_reports_count(self):
        self.add_session("s-done", "2026-09-01T00:00:00Z", answers=["A", "B", ""])
        row = self.db.execute(_ACTIVE_SESSION_SELECT).fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row[0], "s-done")
        self.assertEqual(row[3], 2)

    def test_answered_session_wins_over_a_later_empty_one(self):
        self.add_session("s-old", "2026-08-30T00:00:00Z", answers=["A"])
        self.add_session("s-new", "2026-09-01T00:00:00Z")
        row = self.db.execute(_ACTIVE_SESSION_SELECT).fetchone()
        self.assertEqual(row[0], "s-old")

    def test_paused_session_with_answers_still_counts(self):
        self.add_session("s-paused", "2026-09-01T00:00:00Z", status="paused", answers=["C"])
        row = self.db.execute(_ACTIVE_SESSION_SELECT).fetchone()
        self.assertEqual(row[0], "s-paused")

    def test_submitted_session_is_never_active(self):
        self.add_session("s-sub", "2026-09-01T00:00:00Z", status="submitted", answers=["A"])
        self.assertIsNone(self.db.execute(_ACTIVE_SESSION_SELECT).fetchone())


if __name__ == "__main__":
    unittest.main()
