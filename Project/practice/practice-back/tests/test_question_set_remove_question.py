"""题集内移除单题：不删题库题目，进行中会话同步收缩，历史记录保留。"""
import contextlib
import pathlib
import sqlite3
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

import pycore.mixins.question_sets as question_sets_module  # noqa: E402
from pycore.mixins.question_sets import QuestionSetsMixin  # noqa: E402


DDL = """
CREATE TABLE question_sets(
  id TEXT PRIMARY KEY, subject_id TEXT, title TEXT, status TEXT, updated_at TEXT
);
CREATE TABLE question_set_items(
  question_set_id TEXT, question_id TEXT, sort_order INTEGER,
  PRIMARY KEY(question_set_id, question_id),
  UNIQUE(question_set_id, sort_order)
);
CREATE TABLE questions(id TEXT PRIMARY KEY, stem TEXT);
CREATE TABLE practice_sessions(
  id TEXT PRIMARY KEY, question_set_id TEXT, status TEXT,
  settle_mode TEXT, item_count INTEGER DEFAULT 0,
  answered_count INTEGER DEFAULT 0, correct_count INTEGER DEFAULT 0,
  wrong_count INTEGER DEFAULT 0
);
CREATE TABLE practice_session_items(
  id TEXT PRIMARY KEY, session_id TEXT, question_id TEXT, sort_order INTEGER,
  UNIQUE(session_id, sort_order)
);
CREATE TABLE practice_answer_drafts(
  session_item_id TEXT PRIMARY KEY, session_id TEXT, selected_answer TEXT
);
CREATE TABLE practice_item_settlements(
  session_item_id TEXT PRIMARY KEY, session_id TEXT, result TEXT
);
CREATE TABLE practice_item_drafts(
  session_item_id TEXT PRIMARY KEY, session_id TEXT, strokes_json TEXT
);
CREATE TABLE practice_answers(
  id TEXT PRIMARY KEY, session_id TEXT, session_item_id TEXT, question_id TEXT
);
"""


class RemoveQuestionFromSetTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.executescript(DDL)
        self.db.execute(
            "INSERT INTO question_sets VALUES('set-a','sub-1','整卷','ready','t0')"
        )
        for n in range(1, 4):
            self.db.execute("INSERT INTO questions VALUES(?,?)", (f"q{n}", f"题{n}"))
            self.db.execute(
                "INSERT INTO question_set_items VALUES('set-a',?,?)", (f"q{n}", n - 1)
            )

        self.db.execute(
            "INSERT INTO practice_sessions VALUES('open','set-a','in_progress','immediate',3,2,1,1)"
        )
        for n in range(1, 4):
            self.db.execute(
                "INSERT INTO practice_session_items VALUES(?,?,?,?)",
                (f"open:{n - 1}", "open", f"q{n}", n - 1),
            )
        self.db.execute(
            "INSERT INTO practice_answer_drafts VALUES('open:1','open','B')"
        )
        self.db.execute(
            "INSERT INTO practice_item_settlements VALUES('open:0','open','correct')"
        )
        self.db.execute(
            "INSERT INTO practice_item_settlements VALUES('open:1','open','wrong')"
        )
        self.db.execute(
            "INSERT INTO practice_item_drafts VALUES('open:1','open','draft')"
        )

        self.db.execute(
            "INSERT INTO practice_sessions VALUES('submitted','set-a','submitted','deferred',3,2,1,1)"
        )
        self.db.execute(
            "INSERT INTO practice_session_items VALUES('submitted:1','submitted','q2',1)"
        )
        self.db.execute(
            "INSERT INTO practice_answers VALUES('answer-1','submitted','submitted:1','q2')"
        )
        self.db.commit()

        @contextlib.contextmanager
        def fake_with_db():
            yield self.db

        self.original_with_db = question_sets_module.with_db
        question_sets_module.with_db = fake_with_db
        self.addCleanup(setattr, question_sets_module, "with_db", self.original_with_db)

    def remove(self, number):
        return QuestionSetsMixin._remove_question_from_set(
            QuestionSetsMixin(), "set-a", number
        )

    def test_removes_only_the_numbered_question_and_syncs_open_session(self):
        result = self.remove(2)
        self.assertTrue(result["ok"])
        self.assertEqual(result["question_id"], "q2")
        self.assertEqual(result["question_count"], 2)
        self.assertTrue(result["historical_records_preserved"])

        self.assertEqual(
            [tuple(row) for row in self.db.execute(
                "SELECT question_id,sort_order FROM question_set_items "
                "WHERE question_set_id='set-a' ORDER BY sort_order"
            ).fetchall()],
            [("q1", 0), ("q3", 1)],
        )
        self.assertIsNotNone(self.db.execute("SELECT 1 FROM questions WHERE id='q2'").fetchone())

        self.assertEqual(
            [tuple(row) for row in self.db.execute(
                "SELECT question_id,sort_order FROM practice_session_items "
                "WHERE session_id='open' ORDER BY sort_order"
            ).fetchall()],
            [("q1", 0), ("q3", 1)],
        )
        self.assertIsNone(self.db.execute(
            "SELECT 1 FROM practice_answer_drafts WHERE session_item_id='open:1'"
        ).fetchone())
        self.assertIsNone(self.db.execute(
            "SELECT 1 FROM practice_item_settlements WHERE session_item_id='open:1'"
        ).fetchone())
        self.assertIsNone(self.db.execute(
            "SELECT 1 FROM practice_item_drafts WHERE session_item_id='open:1'"
        ).fetchone())
        self.assertEqual(
            tuple(self.db.execute(
                "SELECT item_count,answered_count,correct_count,wrong_count "
                "FROM practice_sessions WHERE id='open'"
            ).fetchone()),
            (2, 1, 1, 0),
        )

        # 已提交历史只读保留，题目本体也仍在题库。
        self.assertIsNotNone(self.db.execute(
            "SELECT 1 FROM practice_session_items WHERE id='submitted:1'"
        ).fetchone())
        self.assertIsNotNone(self.db.execute(
            "SELECT 1 FROM practice_answers WHERE id='answer-1'"
        ).fetchone())

    def test_rejects_last_question_and_invalid_number_without_writing(self):
        self.db.execute("DELETE FROM question_set_items WHERE question_id IN ('q2','q3')")
        self.db.commit()
        code, payload = self.remove(1)
        self.assertEqual(code, 400)
        self.assertEqual(payload["error_code"], "EMPTY_QUESTION_SET")
        self.assertEqual(
            self.db.execute(
                "SELECT question_id FROM question_set_items WHERE question_set_id='set-a'"
            ).fetchone()[0],
            "q1",
        )

        code, payload = self.remove(0)
        self.assertEqual(code, 400)
        self.assertEqual(payload["error_code"], "INVALID_QUESTION_NUMBER")

    def test_unknown_question_number_is_404(self):
        code, payload = self.remove(4)
        self.assertEqual(code, 404)
        self.assertEqual(payload["error_code"], "QUESTION_NOT_IN_SET")


if __name__ == "__main__":
    unittest.main()
