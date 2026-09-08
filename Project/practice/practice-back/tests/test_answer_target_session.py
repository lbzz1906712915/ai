"""改答案接口按 session_id 定位目标会话。

默认仍取最近一套已提交练习；显式传 session_id 时必须严格锁定该会话。
会话不存在、未提交、该会话没有第 N 题都要 404 且信息可读，防止"改错套题"
这类事故。这里用临时库直接跑 _latest_answer_target 的 SQL，不碰真实数据。
"""
import json
import pathlib
import sqlite3
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from pycore.mixins.answer_edits import AnswerEditsMixin  # noqa: E402


DDL = (
    "CREATE TABLE practice_sessions(id TEXT PRIMARY KEY, question_set_title TEXT,"
    " status TEXT, submitted_at TEXT, subject_id TEXT, item_count INTEGER)",
    "CREATE TABLE practice_session_items(id TEXT PRIMARY KEY, session_id TEXT,"
    " sort_order INTEGER, question_id TEXT, topic_id TEXT,"
    " question_snapshot TEXT, correct_answer TEXT)",
    "CREATE TABLE practice_answers(id TEXT PRIMARY KEY, session_item_id TEXT,"
    " session_id TEXT, question_id TEXT, selected_answer TEXT, result TEXT,"
    " answered_at TEXT)",
    "CREATE TABLE question_options(question_id TEXT, option_key TEXT,"
    " content TEXT, is_correct INTEGER, sort_order INTEGER)",
)


class AnswerTargetSessionTest(unittest.TestCase):
    def setUp(self):
        self.edit = AnswerEditsMixin()
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        for stmt in DDL:
            self.conn.execute(stmt)
        # 两套已提交练习：s-new 是最近一套，s-old 是倒数第二套。
        self.add_session("s-old", "时事政治·第9套", "2026-09-06T05:35:31Z")
        self.add_session("s-new", "数学1·向量代数", "2026-09-06T10:45:46Z")
        self.add_item("s-old", 7, "q-dangjian", '{"stem": "伟大建党精神", "options": []}', "D")
        self.add_item("s-new", 7, "q-math", '{"stem": "直线与平面所成角", "options": []}', "A")
        self.conn.commit()

    def tearDown(self):
        self.conn.close()

    def add_session(self, sid, title, submitted_at, status="submitted"):
        self.conn.execute(
            "INSERT INTO practice_sessions(id,question_set_title,status,submitted_at,"
            "subject_id,item_count) VALUES(?,?,?,?,?,20)",
            (sid, title, status, submitted_at, "subj-1"),
        )

    def add_item(self, sid, sort_order, qid, snapshot, correct):
        self.conn.execute(
            "INSERT INTO practice_session_items(id,session_id,sort_order,question_id,"
            "topic_id,question_snapshot,correct_answer) VALUES(?,?,?,?,?,?,?)",
            (f"{sid}:{sort_order}", sid, sort_order, qid, "topic-1",
             json.dumps(snapshot, ensure_ascii=False), correct),
        )

    def target(self, number, session_id=None):
        return self.edit._latest_answer_target(self.conn, number, session_id)

    def test_default_targets_the_latest_session(self):
        row, error = self.target(8)
        self.assertIsNone(error)
        self.assertEqual(row["session_id"], "s-new")
        self.assertEqual(row["question_id"], "q-math")

    def test_explicit_session_pinned_over_recency(self):
        row, error = self.target(8, session_id="s-old")
        self.assertIsNone(error)
        self.assertEqual(row["session_id"], "s-old")
        self.assertEqual(row["question_id"], "q-dangjian")

    def test_unknown_session_is_404(self):
        row, error = self.target(8, session_id="s-none")
        self.assertIsNone(row)
        self.assertEqual(error[0], 404)
        self.assertIn("不存在", error[1]["message"])

    def test_unsubmitted_session_is_404(self):
        self.add_session("s-draft", "未交卷的一套", "2026-09-06T11:00:00Z", status="in_progress")
        self.conn.commit()
        row, error = self.target(8, session_id="s-draft")
        self.assertIsNone(row)
        self.assertEqual(error[0], 404)
        self.assertIn("尚未提交", error[1]["message"])

    def test_missing_question_number_in_target_session_is_404(self):
        row, error = self.target(15, session_id="s-old")
        self.assertIsNone(row)
        self.assertEqual(error[0], 404)
        self.assertIn("没有第 15 题", error[1]["message"])

    def test_blank_session_id_is_400(self):
        row, error = self.target(8, session_id="   ")
        self.assertIsNone(row)
        self.assertEqual(error[0], 400)


if __name__ == "__main__":
    unittest.main()
