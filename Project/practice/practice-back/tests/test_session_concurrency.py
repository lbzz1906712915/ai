"""Session/task uniqueness guard checks on an isolated SQLite database."""
import pathlib
import sqlite3
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))


class SessionConcurrencyGuardTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.executescript("""
            CREATE TABLE practice_sessions (
                id TEXT PRIMARY KEY, question_set_id TEXT, status TEXT
            );
            CREATE TABLE generation_tasks (
                id TEXT PRIMARY KEY, topic_id TEXT, status TEXT
            );
            CREATE UNIQUE INDEX idx_sessions_one_open_per_set
              ON practice_sessions(question_set_id)
              WHERE status IN ('in_progress','paused') AND question_set_id IS NOT NULL;
            CREATE UNIQUE INDEX idx_generation_tasks_one_active_per_topic
              ON generation_tasks(topic_id)
              WHERE status IN ('pending','running','cancel_requested');
        """)

    def tearDown(self):
        self.db.close()

    def test_one_open_session_per_set_but_many_submitted(self):
        self.db.execute("INSERT INTO practice_sessions VALUES('s1','set1','in_progress')")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO practice_sessions VALUES('s2','set1','paused')")
        self.db.execute("UPDATE practice_sessions SET status='submitted' WHERE id='s1'")
        self.db.execute("INSERT INTO practice_sessions VALUES('s2','set1','in_progress')")

    def test_one_active_generation_task_per_topic(self):
        self.db.execute("INSERT INTO generation_tasks VALUES('g1','topic1','pending')")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO generation_tasks VALUES('g2','topic1','running')")
        self.db.execute("UPDATE generation_tasks SET status='completed' WHERE id='g1'")
        self.db.execute("INSERT INTO generation_tasks VALUES('g2','topic1','pending')")


if __name__ == "__main__":
    unittest.main()
