"""题库「已答数量」取数口径测试（_SET_ANSWERED_SQL）。

题库页每套题显示的已答数只由这段 SQL 决定：它必须同时认已交卷的作答和
未交卷会话里的逐题草稿，且按题集 id 归集、去重到题、不含软删题。
用临时库直接跑这段 SQL 钉住口径，与 test_dashboard_active_session.py 同法。
"""
import pathlib
import sqlite3
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from pycore.mixins.question_sets import _SET_ANSWERED_SQL  # noqa: E402

DDL = (
    "CREATE TABLE question_sets(id TEXT PRIMARY KEY, title TEXT, status TEXT)",
    "CREATE TABLE questions(id TEXT PRIMARY KEY, stem TEXT, deleted_at TEXT)",
    "CREATE TABLE question_set_items(question_set_id TEXT, question_id TEXT, sort_order INTEGER,"
    " PRIMARY KEY(question_set_id,question_id))",
    "CREATE TABLE practice_sessions(id TEXT PRIMARY KEY, question_set_id TEXT,"
    " question_set_title TEXT, status TEXT, answered_count INTEGER DEFAULT 0)",
    "CREATE TABLE practice_session_items(id TEXT PRIMARY KEY, session_id TEXT, question_id TEXT)",
    "CREATE TABLE practice_answers(id TEXT PRIMARY KEY, session_item_id TEXT, result TEXT)",
    "CREATE TABLE practice_answer_drafts(session_item_id TEXT PRIMARY KEY, selected_answer TEXT)",
)


class SetAnsweredTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        for stmt in DDL:
            self.db.execute(stmt)
        self.db.execute("INSERT INTO question_sets VALUES('set-1','数学1·行列式·第1套','ready')")
        self.db.execute("INSERT INTO question_sets VALUES('set-2','数学1·行列式·第1套','ready')")
        for n in range(1, 4):
            self.db.execute("INSERT INTO questions VALUES(?,?,NULL)", (f"q{n}", f"题{n}"))
        self.db.execute("INSERT INTO question_set_items VALUES('set-1','q1',0)")
        self.db.execute("INSERT INTO question_set_items VALUES('set-1','q2',1)")
        self.db.execute("INSERT INTO question_set_items VALUES('set-1','q3',2)")
        self.db.execute("INSERT INTO question_set_items VALUES('set-2','q1',0)")
        self.db.execute("INSERT INTO question_set_items VALUES('set-2','q2',1)")

    def counts(self):
        return dict(self.db.execute(_SET_ANSWERED_SQL).fetchall())

    def answered(self, set_id):
        """题集不在结果里就等于 0：这套题没有任何已答题。"""
        return self.counts().get(set_id, 0)

    def open_session(self, sid, set_id, drafts, status="in_progress"):
        self.db.execute("INSERT INTO practice_sessions(id,question_set_id,question_set_title,"
                        "status,answered_count) VALUES(?,?,?,?,0)",
                        (sid, set_id, "数学1·行列式·第1套", status))
        for n, qid in enumerate(drafts.keys()):
            item = f"{sid}:{n}"
            self.db.execute("INSERT INTO practice_session_items VALUES(?,?,?)", (item, sid, qid))
            ans = drafts[qid]
            if ans is not None:
                self.db.execute("INSERT INTO practice_answer_drafts VALUES(?,?)", (item, ans))

    def submitted_session(self, sid, set_id, results):
        self.db.execute("INSERT INTO practice_sessions(id,question_set_id,question_set_title,"
                        "status,answered_count) VALUES(?,?,?,'submitted',?)",
                        (sid, set_id, "数学1·行列式·第1套",
                         sum(1 for r in results.values() if r != "unanswered")))
        for n, qid in enumerate(results.keys()):
            item = f"{sid}:{n}"
            self.db.execute("INSERT INTO practice_session_items VALUES(?,?,?)", (item, sid, qid))
            self.db.execute("INSERT INTO practice_answers VALUES(?,?,?)",
                            (f"{sid}:a{n}", item, results[qid]))

    def test_in_progress_drafts_count(self):
        """未交卷会话：答了几题算几题——这是本次修复的主场景（旧写法恒为 0）。"""
        self.open_session("s-open", "set-1", {"q1": "A", "q2": "C"})
        self.assertEqual(self.answered("set-1"), 2)

    def test_blank_and_missing_draft_do_not_count(self):
        self.open_session("s-open", "set-1", {"q1": "", "q2": "   ", "q3": None})
        self.assertEqual(self.answered("set-1"), 0)

    def test_abandoned_session_drafts_do_not_count(self):
        """放弃的旧会话（被重开覆盖）不算当前进度，否则重复计数。"""
        self.open_session("s-old", "set-1", {"q1": "A"}, status="abandoned")
        self.assertEqual(self.answered("set-1"), 0)

    def test_submitted_answers_count_but_unanswered_items_do_not(self):
        self.submitted_session("s-sub", "set-1", {"q1": "correct", "q2": "wrong",
                                                  "q3": "unanswered"})
        self.assertEqual(self.answered("set-1"), 2)

    def test_same_question_twice_counts_once(self):
        """重做同一套：已答题按题去重，不随交卷次数累加。"""
        self.submitted_session("s-a", "set-1", {"q1": "correct", "q2": "correct"})
        self.submitted_session("s-b", "set-1", {"q1": "wrong", "q2": "correct"})
        self.open_session("s-c", "set-1", {"q3": "B"})
        self.assertEqual(self.answered("set-1"), 3)

    def test_soft_deleted_question_excluded(self):
        self.open_session("s-open", "set-1", {"q1": "A", "q2": "B"})
        self.db.execute("UPDATE questions SET deleted_at='2026-09-25' WHERE id='q2'")
        self.assertEqual(self.answered("set-1"), 1)

    def test_same_title_different_sets_do_not_leak(self):
        """同名题集（删一套再出一套）按 id 归集，不互相冒领已答数。"""
        self.submitted_session("s-old", "set-1", {"q1": "correct", "q2": "correct"})
        self.assertEqual(self.answered("set-1"), 2)
        self.assertEqual(self.answered("set-2"), 0)

    def test_session_without_set_id_is_ignored(self):
        """题集已删的历史记录：没有 set id 就不归任何在架题集（旧写法靠标题会算错）。"""
        self.db.execute("INSERT INTO practice_sessions(id,question_set_id,question_set_title,"
                        "status,answered_count) VALUES('s-legacy',NULL,"
                        "'数学1·行列式·第1套','submitted',2)")
        self.db.execute("INSERT INTO practice_session_items VALUES('s-legacy:0','s-legacy','q1')")
        self.db.execute("INSERT INTO practice_answers VALUES('s-legacy:a0','s-legacy:0','correct')")
        self.assertEqual(self.counts(), {})


if __name__ == "__main__":
    unittest.main()
