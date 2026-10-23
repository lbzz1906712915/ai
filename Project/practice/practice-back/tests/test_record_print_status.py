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
                wrong_count INTEGER, printed_at TEXT, archived_at TEXT
            );
            CREATE TABLE question_sets(id TEXT PRIMARY KEY, title TEXT, difficulty TEXT);
            CREATE TABLE subjects(id TEXT PRIMARY KEY, name TEXT);
            CREATE TABLE topics(id TEXT PRIMARY KEY, name TEXT);
            CREATE TABLE practice_session_items(
                id TEXT, session_id TEXT, question_id TEXT, topic_id TEXT,
                question_revision INTEGER, question_snapshot TEXT, correct_answer TEXT,
                sort_order INTEGER
            );
            CREATE TABLE practice_answers(
                id TEXT, session_id TEXT, session_item_id TEXT, question_id TEXT,
                question_revision INTEGER, question_snapshot TEXT, selected_answer TEXT,
                result TEXT, answered_at TEXT
            );
            CREATE TABLE practice_item_drafts(session_item_id TEXT, strokes_json TEXT);
        """)
        self.conn.execute("INSERT INTO subjects VALUES('sub','Math')")
        self.conn.execute("INSERT INTO question_sets VALUES('set','Set title','medium')")
        # 标题用真题口径：记录列表只展示保留（未归档）的会话。
        self.conn.execute("INSERT INTO practice_sessions VALUES('s1','set','sub','submitted','公共科目·2019年真题','start','submit',30,2,1,1,NULL,NULL)")
        self.conn.execute("INSERT INTO practice_sessions VALUES('s2','set','sub','in_progress','公共科目·2019年真题','start',NULL,10,0,0,0,NULL,NULL)")
        self.conn.execute("INSERT INTO practice_session_items(id,session_id) VALUES('i1','s1')")
        self.conn.execute("INSERT INTO practice_session_items(id,session_id) VALUES('i2','s1')")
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

    def test_archived_sessions_stay_out_of_the_list(self):
        # 归档（生成题时代）的记录：数据保留、详情可查，但列表不展示。
        self.conn.execute(
            "INSERT INTO practice_sessions VALUES('s3','set','sub','submitted',"
            "'数学1·向量·第1套','start','submit',30,2,1,1,NULL,?)",
            ("2026-10-20T00:00:00Z",),
        )
        listed = self.mixin._records({"limit": ["50"], "offset": ["0"]})["records"]
        self.assertEqual([row["session_id"] for row in listed], ["s1"])
        detail = self.mixin._record_detail("s3")
        self.assertTrue(detail[1]["ok"] if isinstance(detail, tuple) else detail["ok"])


if __name__ == "__main__":
    unittest.main()
