"""Dashboard daily practice counts use completed-session timestamps."""
import pathlib
import sqlite3
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from pycore.mixins.dashboard import _TODAY_COMPLETION_COUNTS_SQL, _TODAY_MATH_SESSION_COUNT_SQL  # noqa: E402


class TodayMathSessionCountTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.execute("CREATE TABLE subjects(id TEXT PRIMARY KEY,name TEXT)")
        self.db.execute("CREATE TABLE practice_sessions(id TEXT PRIMARY KEY,subject_id TEXT,status TEXT,submitted_at TEXT,question_set_title TEXT,answered_count INTEGER DEFAULT 0,correct_count INTEGER DEFAULT 0,wrong_count INTEGER DEFAULT 0)")
        self.db.executemany("INSERT INTO subjects VALUES(?,?)", [
            ("math", "高等数学"), ("prob", "概率论与数理统计"), ("public", "公共基础知识")
        ])
        self.db.executemany("INSERT INTO practice_sessions(id,subject_id,status,submitted_at,question_set_title) VALUES(?,?,?,?,?)", [
            ("m1", "math", "submitted", "2026-10-06T01:00:00Z", "数学1·极限·第1套"),
            ("m2", "prob", "submitted", "2026-10-06T02:00:00Z", "数学1·随机变量·第2套"),
            ("m3", "math", "submitted", "2026-10-06T03:00:00Z", "数学1·积分·第3套"),
            ("old", "math", "submitted", "2026-10-05T15:59:00Z", "数学1·极限·第0套"),
            ("utc_prev_local_today", "math", "submitted", "2026-10-05T20:00:00Z", "数学1·矩阵·第1套"),
            ("active", "math", "in_progress", "2026-10-06T04:00:00Z", "数学1·矩阵·练习"),
            ("p1", "public", "submitted", "2026-10-06T05:00:00Z", "公共基础知识·国防·第1套"),
        ])

    def tearDown(self):
        self.db.close()

    def test_counts_all_completed_math_sessions_for_local_completion_date(self):
        count = self.db.execute(_TODAY_MATH_SESSION_COUNT_SQL, ("2026-10-06",)).fetchone()[0]
        self.assertEqual(count, 4)

    def test_daily_sessions_answers_and_accuracy_counts_use_local_completion_date(self):
        row = self.db.execute(_TODAY_COMPLETION_COUNTS_SQL, ("2026-10-06",)).fetchone()
        self.assertEqual(row[1], 5)
        self.assertEqual(row[0], 0)
        self.assertEqual(row[2], 0)
        self.assertEqual(row[3], 0)


if __name__ == "__main__":
    unittest.main()
