"""错题回顾进度统计（recall_progress）：仪表盘今日任务卡的口径。

三条钉死的口径：
1. 只数错题本里未划掉的题（resolved_at 有值的已经答对划掉，不再需要回顾）；
2. 已标记 = recall_reviewed_at 有时间戳，或题 id 在 wrong_recall_state.reviewed_ids 名单里
   （两处来源取并集，名单里混着不属于当前错题本的残留 id，按题目 id 计数不按名单长度）；
3. 全部标记完才算完成，空错题本不算完成。
"""
import json
import pathlib
import sqlite3
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from pycore.mixins.wrong_book import recall_progress  # noqa: E402

DDL = """
CREATE TABLE questions(
  id TEXT PRIMARY KEY, stem TEXT, deleted_at TEXT);
CREATE TABLE wrong_book(
  question_id TEXT PRIMARY KEY, first_wrong_at TEXT, last_wrong_at TEXT,
  resolved_at TEXT, resolved_session_id TEXT, recall_reviewed_at TEXT);
CREATE TABLE wrong_recall_state(
  id INTEGER PRIMARY KEY, recall_index INTEGER, reviewed_ids TEXT);
"""


class RecallProgressTest(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.executescript(DDL)

    def add_item(self, qid, reviewed_at=None, resolved=None, deleted=None):
        self.conn.execute(
            "INSERT OR REPLACE INTO questions(id,stem,deleted_at) VALUES(?,'题干',?)",
            (qid, deleted),
        )
        self.conn.execute(
            "INSERT OR REPLACE INTO wrong_book(question_id,first_wrong_at,last_wrong_at,"
            "resolved_at,recall_reviewed_at) VALUES(?,'t','t',?,?)",
            (qid, resolved, reviewed_at),
        )

    def set_state(self, ids):
        self.conn.execute(
            "INSERT OR REPLACE INTO wrong_recall_state(id,recall_index,reviewed_ids) VALUES(1,0,?)",
            (json.dumps(list(ids)),),
        )

    def test_counts_only_unresolved_items(self):
        self.add_item("q1", reviewed_at="t")
        self.add_item("q2", reviewed_at="t", resolved="t")
        self.set_state([])
        progress = recall_progress(self.conn)
        self.assertEqual(progress["total"], 1)
        self.assertEqual(progress["marked"], 1)
        self.assertTrue(progress["completed"])

    def test_skips_deleted_questions(self):
        self.add_item("q1", reviewed_at="t")
        self.add_item("q2", reviewed_at="t", deleted="t")
        self.set_state([])
        self.assertEqual(recall_progress(self.conn)["total"], 1)

    def test_unmarked_items_keep_task_open(self):
        self.add_item("q1", reviewed_at="t")
        self.add_item("q2")
        self.set_state([])
        progress = recall_progress(self.conn)
        self.assertEqual(progress["total"], 2)
        self.assertEqual(progress["marked"], 1)
        self.assertEqual(progress["unmarked"], 1)
        self.assertFalse(progress["completed"])

    def test_state_list_counts_as_marked(self):
        # 只有名单里有、时间戳没写的也算已标记（两处来源取并集）。
        self.add_item("q1")
        self.add_item("q2")
        self.set_state(["q1"])
        progress = recall_progress(self.conn)
        self.assertEqual(progress["marked"], 1)
        self.assertFalse(progress["completed"])

    def test_foreign_ids_in_state_do_not_inflate_count(self):
        # 名单里有测试残留 id 和已划掉的题 id，都不该算进当前错题本的进度。
        self.add_item("q1", reviewed_at="t")
        self.add_item("q2", reviewed_at="t", resolved="t")
        self.set_state(["q2", "question-audit-test", "1001"])
        progress = recall_progress(self.conn)
        self.assertEqual(progress["total"], 1)
        self.assertEqual(progress["marked"], 1)
        self.assertTrue(progress["completed"])

    def test_empty_book_is_not_completed(self):
        self.set_state([])
        progress = recall_progress(self.conn)
        self.assertEqual(progress["total"], 0)
        self.assertEqual(progress["marked"], 0)
        self.assertFalse(progress["completed"])

    def test_missing_state_row_is_tolerated(self):
        self.add_item("q1", reviewed_at="t")
        progress = recall_progress(self.conn)
        self.assertEqual(progress["marked"], 1)
        self.assertTrue(progress["completed"])


if __name__ == "__main__":
    unittest.main()
