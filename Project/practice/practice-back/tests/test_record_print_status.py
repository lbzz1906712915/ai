import sqlite3
import unittest
from unittest import mock

from runtime.pycore.mixins.dashboard import RecordsMixin


class RecordPrintStatusTest(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript("""
            CREATE TABLE practice_sessions (
                id TEXT PRIMARY KEY, question_set_id TEXT, subject_id TEXT,
                status TEXT, question_set_title TEXT, started_at TEXT, submitted_at TEXT,
                elapsed_seconds INTEGER, answered_count INTEGER, correct_count INTEGER,
                wrong_count INTEGER, printed_at TEXT
            );
            CREATE TABLE question_sets(id TEXT PRIMARY KEY, title TEXT, difficulty TEXT);
            CREATE TABLE subjects(id TEXT PRIMARY KEY, name TEXT);
            CREATE TABLE practice_session_items(id TEXT, session_id TEXT);
        """)
        self.conn.execute("INSERT INTO subjects VALUES('sub','Math')")
        self.conn.execute("INSERT INTO question_sets VALUES('set','Set title','medium')")
        self.conn.execute("INSERT INTO practice_sessions VALUES('s1','set','sub','submitted','Set title','start','submit',30,2,1,1,NULL)")
        self.conn.execute("INSERT INTO practice_sessions VALUES('s2','set','sub','in_progress','Set title','start',NULL,10,0,0,0,NULL)")
        self.conn.execute("INSERT INTO practice_session_items VALUES('i1','s1')")
        self.conn.execute("INSERT INTO practice_session_items VALUES('i2','s1')")
        self.conn.commit()

        import contextlib
        @contextlib.contextmanager
        def db():
            yield self.conn
        self.db_patch = mock.patch("runtime.pycore.mixins.dashboard.with_db", db)
        self.db_patch.start()
        self.addCleanup(self.db_patch.stop)
        self.mixin = RecordsMixin()

    def test_listing_reports_unprinted_and_excludes_unsubmitted(self):
        response = self.mixin._records({"limit": ["50"], "offset": ["0"]})
        self.assertTrue(response["ok"])
        rows = response["records"]
        self.assertEqual([row["session_id"] for row in rows], ["s1"])
        self.assertFalse(rows[0]["printed"])
        self.assertIsNone(rows[0]["printed_at"])

    def test_print_trigger_marks_idempotently_and_disappears_from_unprinted(self):
        first = self.mixin._record_printed("s1")
        self.assertTrue(first["ok"])
        printed_at = first["record"]["printed_at"]
        self.assertTrue(first["record"]["printed"])
        second = self.mixin._record_printed("s1")
        self.assertEqual(second["record"]["printed_at"], printed_at)
        listed = self.mixin._records({"limit": ["50"], "offset": ["0"]})["records"]
        self.assertTrue(listed[0]["printed"])

    def test_only_submitted_session_can_be_marked_printed(self):
        response = self.mixin._record_printed("s2")
        self.assertEqual(response[0], 404)
        self.assertFalse(response[1]["ok"])


if __name__ == "__main__":
    unittest.main()
