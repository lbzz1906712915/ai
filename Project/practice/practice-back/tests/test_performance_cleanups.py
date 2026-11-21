"""性能清理的回归属实：进度/回填等价性靠数据快照验证，这里钉住各缓存与归档保护的行为契约。

覆盖：
- schema 会话标题单条 UPDATE 回填的四种拼接分支（items 5）
- 归档题不被 _write_question 复活、POST /questions 对归档 id 返回 404（items 4）
"""
import contextlib
import pathlib
import sqlite3
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from pycore import schema  # noqa: E402
from pycore.mixins.questions import QuestionsMixin  # noqa: E402
from pycore.util import fail  # noqa: E402


# ---------------- items 5: 会话标题回填 ----------------

class SessionTitleBackfillTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        for stmt in (
            "CREATE TABLE subjects(id TEXT PRIMARY KEY, name TEXT)",
            "CREATE TABLE topics(id TEXT PRIMARY KEY, name TEXT)",
            "CREATE TABLE practice_sessions(id TEXT PRIMARY KEY, subject_id TEXT,"
            " question_set_title TEXT)",
            "CREATE TABLE practice_session_items(id INTEGER PRIMARY KEY, session_id TEXT,"
            " topic_id TEXT)",
        ):
            self.db.execute(stmt)
        self.db.execute("INSERT INTO subjects VALUES('math','数学')")
        self.db.execute("INSERT INTO topics VALUES('t1','函数'),('t2','数列')")

    def seed(self, sid, subject_id, title, topics=()):
        self.db.execute("INSERT INTO practice_sessions VALUES(?,?,?)", (sid, subject_id, title))
        for i, tp in enumerate(topics):
            self.db.execute("INSERT INTO practice_session_items(session_id,topic_id) VALUES(?,?)",
                            (sid, tp))

    def titles(self):
        return dict(self.db.execute("SELECT id, question_set_title FROM practice_sessions"))

    def test_all_title_branches(self):
        self.seed("s-sub-topic", "math", None, topics=["t1", "t1", "t2"])   # 科目·考点·练习（考点取出现最多的）
        self.seed("s-sub-only", "math", None)                               # 科目·练习
        self.seed("s-topic-only", "no-such", "", topics=["t2"])             # 考点·练习（科目不存在）
        self.seed("s-bare", None, None)                                     # 练习
        self.seed("s-keep", "math", "已有标题", topics=["t1"])               # 已有标题不动
        schema._backfill_session_titles(self.db)
        self.assertEqual(self.titles(), {
            "s-sub-topic": "数学·函数·练习",
            "s-sub-only": "数学·练习",
            "s-topic-only": "数列·练习",
            "s-bare": "练习",
            "s-keep": "已有标题",
        })

    def test_empty_string_topic_id_ignored(self):
        self.seed("s-blank", "math", None, topics=["", None, "t2"])
        schema._backfill_session_titles(self.db)
        self.assertEqual(self.titles()["s-blank"], "数学·数列·练习")


# ---------------- items 4: 归档题保护 ----------------

_QUESTION_DDL = (
    "CREATE TABLE questions(id TEXT PRIMARY KEY, subject_id TEXT, topic_id TEXT,"
    " question_type TEXT, stem TEXT, stem_format TEXT, explanation TEXT,"
    " explanation_format TEXT, weight INTEGER, revision INTEGER DEFAULT 1,"
    " created_at TEXT, updated_at TEXT, error_tags TEXT, plot_expressions TEXT,"
    " deleted_at TEXT)",
    "CREATE TABLE question_options(id TEXT PRIMARY KEY, question_id TEXT, option_key TEXT,"
    " content TEXT, content_format TEXT, is_correct INTEGER, sort_order INTEGER)",
    "CREATE TABLE question_assets(id TEXT PRIMARY KEY, question_id TEXT, role TEXT,"
    " option_key TEXT, path TEXT, mime TEXT, sort_order INTEGER, alt TEXT)",
)


class ArchivedQuestionTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        for stmt in _QUESTION_DDL:
            self.db.execute(stmt)
        self.db.execute("INSERT INTO questions(id,subject_id,question_type,stem,deleted_at)"
                        " VALUES('q1','math','single','原题','2026-01-01T00:00:00Z')")

        @contextlib.contextmanager
        def fake_with_db():
            yield self.db
        import pycore.mixins.questions as questions_module
        self._patched = (questions_module, questions_module.with_db)
        questions_module.with_db = fake_with_db
        self.addCleanup(setattr, self._patched[0], "with_db", self._patched[1])

    class Handler(QuestionsMixin):
        body = {}

        def _body(self):
            return dict(self.body)

        def _sync_question_snapshots(self, conn, id):
            return {"refreshed": 0, "recomputed": 0}

    def deleted_at(self):
        return self.db.execute("SELECT deleted_at FROM questions WHERE id='q1'").fetchone()[0]

    def test_write_question_never_clears_deleted_at(self):
        body = {"subject_id": "math", "question_type": "single", "stem": "改过的题干"}
        QuestionsMixin._write_question(self.db, "q1", body)
        self.assertEqual(self.deleted_at(), "2026-01-01T00:00:00Z")  # 未复活
        stem = self.db.execute("SELECT stem FROM questions WHERE id='q1'").fetchone()[0]
        self.assertEqual(stem, "改过的题干")  # 但允许就地更新（语义与 PUT 一致）

    def test_post_save_question_returns_404_for_archived(self):
        h = self.Handler()
        h.body = {"id": "q1", "subject_id": "math", "question_type": "single", "stem": "x"}
        code, payload = QuestionsMixin._save_question(h)
        self.assertEqual(code, fail(404, "题目不存在")[0])
        self.assertFalse(payload["ok"])
        self.assertEqual(self.deleted_at(), "2026-01-01T00:00:00Z")

    def test_post_save_question_new_id_still_works(self):
        h = self.Handler()
        h.body = {"id": "q-new", "subject_id": "math", "question_type": "single", "stem": "新题"}
        payload = QuestionsMixin._save_question(h)   # 成功路径返回 ok() 裸 dict，不是 (code, body)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["question"]["stem"], "新题")


if __name__ == "__main__":
    unittest.main()
