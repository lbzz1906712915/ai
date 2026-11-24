"""错题本（wrong book）：成员资格回填、交卷挂钩、回忆读取与练习会话。

覆盖四件事：
1. backfill 只收真题/时政/模拟卷（source 权威，题集已删时按标题兜底），AI 出题不入本；
2. 交卷时错题入本、错题练习答对划掉、普通练习答对不划掉；
3. GET /wrong-book 的过滤、倒序与进行中练习状态；
4. POST /wrong-book/practice 建会话/续会话/空本拒绝，练习题面不带解析与正解。
"""
import contextlib
import json
import pathlib
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from pycore.mixins.dashboard import RecordsMixin  # noqa: E402
from pycore.mixins.practice import PracticeMixin  # noqa: E402
from pycore.mixins.wrong_book import WrongBookMixin, backfill, title_eligible  # noqa: E402

SCHEMA = """
CREATE TABLE practice_sessions(
  id TEXT PRIMARY KEY, question_set_id TEXT, subject_id TEXT, status TEXT,
  started_at TEXT, submitted_at TEXT, elapsed_seconds INTEGER NOT NULL DEFAULT 0,
  answered_count INTEGER NOT NULL DEFAULT 0, correct_count INTEGER NOT NULL DEFAULT 0,
  wrong_count INTEGER NOT NULL DEFAULT 0, item_count INTEGER NOT NULL DEFAULT 0,
  unanswered_count INTEGER NOT NULL DEFAULT 0, question_set_title TEXT, printed_at TEXT,
  kind TEXT NOT NULL DEFAULT '', archived_at TEXT, settle_mode TEXT NOT NULL DEFAULT 'deferred');
CREATE TABLE practice_item_settlements(
  session_item_id TEXT PRIMARY KEY, session_id TEXT NOT NULL, question_id TEXT,
  selected_answer TEXT, result TEXT NOT NULL, settled_at TEXT NOT NULL);
CREATE TABLE practice_session_items(
  id TEXT PRIMARY KEY, session_id TEXT NOT NULL, question_id TEXT, topic_id TEXT,
  question_revision INTEGER NOT NULL DEFAULT 1, snapshot_schema_version INTEGER NOT NULL DEFAULT 2,
  question_snapshot TEXT NOT NULL, correct_answer TEXT NOT NULL, sort_order INTEGER NOT NULL,
  UNIQUE(session_id, sort_order));
CREATE TABLE practice_answer_drafts(
  session_item_id TEXT PRIMARY KEY, session_id TEXT, selected_answer TEXT, updated_at TEXT,
  UNIQUE(session_id, session_item_id));
CREATE TABLE practice_item_drafts(
  session_item_id TEXT PRIMARY KEY, session_id TEXT, strokes_json TEXT, updated_at TEXT);
CREATE TABLE practice_answers(
  id TEXT PRIMARY KEY, session_id TEXT, question_id TEXT, question_revision INTEGER,
  question_snapshot TEXT, selected_answer TEXT, result TEXT, answered_at TEXT, session_item_id TEXT);
CREATE TABLE wrong_book(
  question_id TEXT PRIMARY KEY, first_wrong_at TEXT NOT NULL, last_wrong_at TEXT NOT NULL,
  last_session_id TEXT, set_title TEXT, question_number INTEGER,
  snapshot TEXT NOT NULL DEFAULT '{}', selected_answer TEXT, correct_answer TEXT,
  resolved_at TEXT, resolved_session_id TEXT, recall_reviewed_at TEXT);
CREATE TABLE questions(
  id TEXT PRIMARY KEY, subject_id TEXT, topic_id TEXT, question_type TEXT DEFAULT 'single_choice',
  stem TEXT, stem_format TEXT DEFAULT 'plain', explanation TEXT,
  explanation_format TEXT DEFAULT 'plain', weight INTEGER DEFAULT 1, revision INTEGER DEFAULT 1,
  error_tags TEXT DEFAULT '[]', plot_expressions TEXT DEFAULT '[]', deleted_at TEXT);
CREATE TABLE question_options(
  question_id TEXT, option_key TEXT, content TEXT, content_format TEXT DEFAULT 'plain',
  is_correct INTEGER DEFAULT 0, sort_order INTEGER DEFAULT 0);
CREATE TABLE question_assets(
  question_id TEXT, role TEXT, option_key TEXT, path TEXT, mime TEXT,
  sort_order INTEGER DEFAULT 0, alt TEXT);
CREATE TABLE question_sets(id TEXT PRIMARY KEY, source TEXT, title TEXT, difficulty TEXT,
  updated_at TEXT DEFAULT '2026-01-01T00:00:00Z');
CREATE TABLE question_set_items(
  question_set_id TEXT NOT NULL, question_id TEXT NOT NULL, sort_order INTEGER NOT NULL,
  PRIMARY KEY(question_set_id, question_id));
CREATE TABLE topics(id TEXT PRIMARY KEY, name TEXT);
CREATE TABLE wrong_recall_state(
  id INTEGER PRIMARY KEY, recall_index INTEGER, reviewed_ids TEXT);
CREATE TABLE subjects(id TEXT PRIMARY KEY, name TEXT);
CREATE TABLE topic_metrics(topic_id TEXT PRIMARY KEY, answered_count INTEGER DEFAULT 0,
  correct_count INTEGER DEFAULT 0, wrong_count INTEGER DEFAULT 0, updated_at TEXT);
CREATE TABLE weak_points(id TEXT PRIMARY KEY, subject_id TEXT, topic_id TEXT, tag TEXT,
  wrong_count INTEGER DEFAULT 0, correct_streak INTEGER DEFAULT 0, last_wrong_at TEXT,
  sample_question_ids TEXT, updated_at TEXT, UNIQUE(topic_id, tag));
CREATE TABLE daily_metrics(metric_date TEXT PRIMARY KEY, answered_count INTEGER DEFAULT 0,
  correct_count INTEGER DEFAULT 0, wrong_count INTEGER DEFAULT 0, session_count INTEGER DEFAULT 0,
  updated_at TEXT);
CREATE TABLE subject_metrics(subject_id TEXT PRIMARY KEY, answered_count INTEGER DEFAULT 0,
  correct_count INTEGER DEFAULT 0, wrong_count INTEGER DEFAULT 0, updated_at TEXT);
"""


def snap(qid, stem="题干", correct="A"):
    return json.dumps({
        "schema_version": 2, "question_id": qid, "subject_id": "sub1",
        "topic_id": "t1", "topic_name": "考点", "question_type": "single_choice",
        "weight": 1, "stem": stem, "stem_format": "plain",
        "explanation": "解析内容", "explanation_format": "plain", "revision": 1,
        "multi_select_count": 0, "error_tags": [], "plot_expressions": [],
        "options": [{"option_key": "A", "content": "甲", "content_format": "plain", "sort_order": 0},
                    {"option_key": "B", "content": "乙", "content_format": "plain", "sort_order": 1}],
        "assets": [],
    }, ensure_ascii=False)


class Composed(PracticeMixin, WrongBookMixin, RecordsMixin):
    """按 PracticeHandler 的组合方式拿几个 mixin 的能力；_body 由测试注入。"""

    test_body = {}

    def _body(self):
        return self.test_body


class WrongBookBase(unittest.TestCase):
    def setUp(self):
        import sqlite3
        self.conn = sqlite3.connect(":memory:")
        self.conn.executescript(SCHEMA)

        @contextlib.contextmanager
        def db():
            try:
                yield self.conn
            finally:
                # 与真实 with_db（连接关闭即隐式回滚）同口径。
                if self.conn.in_transaction:
                    self.conn.rollback()

        for target in ("pycore.mixins.practice.with_db", "pycore.mixins.wrong_book.with_db",
                       "pycore.mixins.dashboard.with_db"):
            patcher = mock.patch(target, db)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.api = Composed()

    def add_question(self, qid, stem="题干", deleted=None):
        self.conn.execute(
            "INSERT INTO questions(id,subject_id,topic_id,stem,explanation,deleted_at) "
            "VALUES(?,?,?,?,?,?)",
            (qid, "sub1", "t1", stem, "解析内容", deleted),
        )
        self.conn.execute(
            "INSERT INTO question_options(question_id,option_key,content,is_correct,sort_order) "
            "VALUES(?,?,'甲',1,0),(?,?,'乙',0,1)", (qid, "A", qid, "B"),
        )
        self.conn.execute("INSERT OR IGNORE INTO topics VALUES('t1','考点')")

    def add_entry(self, qid, last="2026-10-19T00:00:00Z", resolved=None, resolved_by=None):
        self.conn.execute(
            "INSERT INTO wrong_book(question_id,first_wrong_at,last_wrong_at,snapshot,"
            "selected_answer,correct_answer,resolved_at,resolved_session_id) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (qid, "2026-10-18T00:00:00Z", last, snap(qid), "B", "A", resolved, resolved_by),
        )

    def commit(self):
        self.conn.commit()


class TitleEligibilityTest(unittest.TestCase):
    def test_import_titles_pass_ai_titles_do_not(self):
        self.assertTrue(title_eligible("公共科目·2015年真题·第1套"))
        self.assertTrue(title_eligible("数学1·模拟预测1"))
        self.assertTrue(title_eligible("时政·2026年1月·第1套"))
        self.assertFalse(title_eligible("数学1·向量·第1套"))
        self.assertFalse(title_eligible("公共基础知识·时事政治·第9套"))
        self.assertFalse(title_eligible("2026时事政治模拟卷（三）"))
        self.assertFalse(title_eligible(""))


class BackfillTest(WrongBookBase):
    def _session(self, sid, title, set_id=None, kind="", at="2026-10-17T00:00:00Z"):
        self.conn.execute(
            "INSERT INTO practice_sessions(id,question_set_id,status,started_at,submitted_at,"
            "question_set_title,kind) VALUES(?,?,'submitted',?,?,?,?)",
            (sid, set_id, at, at, title, kind),
        )

    def _answer(self, aid, sid, qid, at="2026-10-17T00:01:00Z", item=True, number=0):
        self.conn.execute(
            "INSERT INTO practice_answers(id,session_id,question_id,question_revision,"
            "question_snapshot,selected_answer,result,answered_at,session_item_id) "
            "VALUES(?,?,?,?,?,?,'wrong',?,?)",
            (aid, sid, qid, 1, snap(qid), "B", at, f"{sid}:{number}" if item else None),
        )
        if item:
            self.conn.execute(
                "INSERT INTO practice_session_items(id,session_id,question_id,topic_id,"
                "question_revision,question_snapshot,correct_answer,sort_order) "
                "VALUES(?,?,?,'t1',1,?,? ,?)",
                (f"{sid}:{number}", sid, qid, snap(qid), "A", number),
            )

    def test_backfill_keeps_import_wrongs_and_drops_ai_generated(self):
        self.add_question("q15")
        self.add_question("qvector")
        self.add_question("qmonth")
        self.add_question("qmock")
        self.add_question("qai")
        self.add_question("qsim")
        self.conn.execute("INSERT INTO question_sets(id,source,title,difficulty) VALUES('set-ok','current_affairs_import','时政·2026年4月',NULL)")
        self.conn.execute("INSERT INTO question_sets(id,source,title,difficulty) VALUES('set-ai','ai_generated','公共科目·2015年真题·第1套',NULL)")
        self._session("s1", "公共科目·2015年真题·第1套")           # 题集已删：真题标题兜底
        self._answer("a1", "s1", "q15")
        self._session("s2", "数学1·向量·第1套")                    # AI 出题
        self._answer("a2", "s2", "qvector")
        self._session("s3", "时政·2026年3月·第1套")
        self._answer("a3", "s3", "qmonth")
        self._session("s4", "数学1·模拟预测1")
        self._answer("a4", "s4", "qmock")
        self._session("s5", "2026时事政治模拟卷（三）")             # AI 出题（含“模拟”字样但不是导入命名）
        self._answer("a5", "s5", "qsim")
        self._session("s6", "乱标题", set_id="set-ok")             # 题集还在：按 source 判定
        self._answer("a6", "s6", "qai")
        self._session("s7", "公共科目·2015年真题·第1套", set_id="set-ai")  # 题集还在且是 AI：标题不算数
        self._answer("a7", "s7", "qvector")
        self.commit()
        backfill(self.conn)
        self.commit()
        rows = {r[0]: r for r in self.conn.execute("SELECT question_id,last_wrong_at FROM wrong_book")}
        self.assertEqual(sorted(rows), ["q15", "qai", "qmock", "qmonth"])
        self.assertNotIn("qvector", rows)      # 两次都以 source/题集为准被排除
        self.assertNotIn("qsim", rows)

    def test_backfill_folds_duplicates_and_is_idempotent(self):
        self.add_question("q1")
        self._session("s1", "公共科目·2013年真题", at="2026-10-16T00:00:00Z")
        self._answer("a1", "s1", "q1", at="2026-10-16T00:01:00Z", number=3)
        self._session("s2", "公共科目·2013年真题", at="2026-10-19T00:00:00Z")
        self._answer("a2", "s2", "q1", at="2026-10-19T00:01:00Z", number=7)
        self.commit()
        backfill(self.conn)
        self.commit()
        row = self.conn.execute("SELECT first_wrong_at,last_wrong_at,question_number FROM wrong_book").fetchone()
        self.assertEqual((row[0], row[1], row[2]), ("2026-10-16T00:00:00Z", "2026-10-19T00:00:00Z", 8))
        # 已划掉的题重跑回填不复活、不改内容
        self.conn.execute("UPDATE wrong_book SET resolved_at='2026-10-20T00:00:00Z' WHERE question_id='q1'")
        self.commit()
        backfill(self.conn)
        row2 = self.conn.execute("SELECT first_wrong_at,resolved_at FROM wrong_book").fetchone()
        self.assertEqual(row2[1], "2026-10-20T00:00:00Z")
        self.assertEqual(row2[0], "2026-10-16T00:00:00Z")


class SubmitHookTest(WrongBookBase):
    def _seed_session(self, sid, kind, set_id, title, answers):
        """answers: {qid: (item_no, selected, correct)}；selected None 表示未答。"""
        self.conn.execute(
            "INSERT INTO practice_sessions(id,question_set_id,subject_id,status,started_at,"
            "question_set_title,kind,item_count) VALUES(?,?,?,'in_progress','2026-10-20T00:00:00Z',"
            "?,?,?)",
            (sid, set_id, "sub1", title, kind, len(answers)),
        )
        for qid, (no, selected, correct) in answers.items():
            iid = f"{sid}:{no}"
            self.conn.execute(
                "INSERT INTO practice_session_items(id,session_id,question_id,topic_id,"
                "question_revision,question_snapshot,correct_answer,sort_order) "
                "VALUES(?,?,?,'t1',1,?,?,?)",
                (iid, sid, qid, snap(qid), correct, no),
            )
            if selected is not None:
                self.conn.execute(
                    "INSERT INTO practice_answer_drafts(session_item_id,session_id,selected_answer,updated_at) "
                    "VALUES(?,?,?,'2026-10-20T00:00:01Z')",
                    (iid, sid, selected),
                )
        self.conn.commit()

    def test_submit_resolves_wrong_book_and_reacts_upsert(self):
        self.add_question("qok")
        self.add_question("qbad")
        self.add_entry("qok", last="2026-10-19T00:00:00Z")
        self.add_entry("qbad", last="2026-10-19T00:00:00Z", resolved="2026-10-19T10:00:00Z",
                       resolved_by="session-prev")
        # 来源题集名与题号是身份信息：错题练习里再答错也不许被「错题练习」顶掉
        self.conn.execute(
            "UPDATE wrong_book SET set_title='时政·2026年1月·第1套',question_number=16 "
            "WHERE question_id='qbad'"
        )
        self._seed_session("wb1", "wrong_book", None, "错题练习",
                           {"qok": (0, "A", "A"), "qbad": (1, "B", "A")})
        Composed.test_body = {"answers": [], "elapsed_seconds": 30}
        self.addCleanup(setattr, Composed, "test_body", {})
        result = self.api._submit_session("wb1")
        self.assertTrue(result[1]["ok"] if isinstance(result, tuple) else result["ok"])
        ok_row = self.conn.execute("SELECT resolved_at,resolved_session_id FROM wrong_book WHERE question_id='qok'").fetchone()
        self.assertIsNotNone(ok_row[0])
        self.assertEqual(ok_row[1], "wb1")
        bad_row = self.conn.execute(
            "SELECT resolved_at,last_session_id,set_title,question_number "
            "FROM wrong_book WHERE question_id='qbad'"
        ).fetchone()
        self.assertIsNone(bad_row[0])           # 再次答错：已划掉的题被请回错题本
        self.assertEqual(bad_row[1], "wb1")
        self.assertEqual(bad_row[2], "时政·2026年1月·第1套")
        self.assertEqual(bad_row[3], 16)
        sess = self.conn.execute(
            "SELECT status,answered_count,correct_count,wrong_count,item_count,archived_at "
            "FROM practice_sessions WHERE id='wb1'"
        ).fetchone()
        self.assertEqual(tuple(sess[:5]), ("submitted", 2, 1, 1, 2))
        # 错题练习保留（未归档），考点统计照常累计
        self.assertIsNone(sess[5])
        self.assertIsNotNone(self.conn.execute("SELECT 1 FROM topic_metrics WHERE topic_id='t1'").fetchone())

    def test_normal_eligible_submit_enrolls_but_does_not_resolve(self):
        self.add_question("qnew")
        self.add_question("qdone")
        self.add_entry("qdone", last="2026-10-19T00:00:00Z")
        self.conn.execute("INSERT INTO question_sets(id,source,title,difficulty) VALUES('set1','true_exam_import','数学1·2024年真题',NULL)")
        self._seed_session("n1", "", "set1", "数学1·2024年真题",
                           {"qnew": (0, "B", "A"), "qdone": (1, "A", "A")})
        Composed.test_body = {"answers": [], "elapsed_seconds": 10}
        self.addCleanup(setattr, Composed, "test_body", {})
        self.api._submit_session("n1")
        new_row = self.conn.execute("SELECT resolved_at FROM wrong_book WHERE question_id='qnew'").fetchone()
        self.assertIsNotNone(new_row)           # 导入卷的错题入本
        self.assertIsNone(new_row[0])           # 普通练习答对不划掉（只有错题练习才划）
        done_row = self.conn.execute("SELECT resolved_at FROM wrong_book WHERE question_id='qdone'").fetchone()
        self.assertIsNone(done_row[0])
        # 导入卷保留：不归档，考点统计照常
        arch = self.conn.execute("SELECT archived_at FROM practice_sessions WHERE id='n1'").fetchone()
        self.assertIsNone(arch[0])
        self.assertIsNotNone(self.conn.execute("SELECT 1 FROM topic_metrics WHERE topic_id='t1'").fetchone())

    def test_ai_generated_submit_shows_in_records_but_stays_out_of_book(self):
        self.add_question("qai")
        self.conn.execute("INSERT INTO question_sets(id,source,title,difficulty) VALUES('setai','ai_generated','数学1·向量·第1套',NULL)")
        self._seed_session("a1", "", "setai", "数学1·向量·第1套", {"qai": (0, "B", "A")})
        Composed.test_body = {"answers": [], "elapsed_seconds": 10}
        self.addCleanup(setattr, Composed, "test_body", {})
        self.api._submit_session("a1")
        self.assertIsNone(self.conn.execute("SELECT 1 FROM wrong_book WHERE question_id='qai'").fetchone())
        # 2026-11-24 起：任何来源交卷都进练习记录（不归档），考点统计照常累计
        arch = self.conn.execute("SELECT archived_at FROM practice_sessions WHERE id='a1'").fetchone()
        self.assertIsNone(arch[0])
        self.assertIsNotNone(self.conn.execute("SELECT 1 FROM topic_metrics").fetchone())
        self.assertIsNotNone(self.conn.execute(
            "SELECT 1 FROM subject_metrics WHERE subject_id='sub1'").fetchone())
        self.assertIsNotNone(self.conn.execute("SELECT 1 FROM daily_metrics").fetchone())


class EarlySubmitTest(WrongBookBase):
    """提前交卷：只结算已作答的题，原题集只移出已答的题。"""

    def _seed(self, sid, set_id, title, answers):
        self.conn.execute(
            "INSERT INTO practice_sessions(id,question_set_id,subject_id,status,started_at,"
            "question_set_title,kind,item_count) VALUES(?,?,?,'in_progress','2026-11-01T00:00:00Z',"
            "?,'',?)",
            (sid, set_id, "sub1", title, len(answers)),
        )
        for qid, (no, selected, correct) in answers.items():
            iid = f"{sid}:{no}"
            self.conn.execute(
                "INSERT INTO practice_session_items(id,session_id,question_id,topic_id,"
                "question_revision,question_snapshot,correct_answer,sort_order) "
                "VALUES(?,?,?,'t1',1,?,?,?)",
                (iid, sid, qid, snap(qid), correct, no),
            )
            if selected is not None:
                self.conn.execute(
                    "INSERT INTO practice_answer_drafts(session_item_id,session_id,selected_answer,updated_at) "
                    "VALUES(?,?,?,'2026-11-01T00:00:01Z')",
                    (iid, sid, selected),
                )
        self.conn.execute(
            "INSERT INTO question_sets(id,source,title) VALUES(?,'true_exam_import',?)",
            (set_id, title),
        )
        for qid, (no, _selected, _correct) in answers.items():
            self.conn.execute(
                "INSERT INTO question_set_items(question_set_id,question_id,sort_order) "
                "VALUES(?,?,?)", (set_id, qid, no),
            )
        self.conn.commit()

    def _submit(self, sid, answers=None):
        Composed.test_body = {"answers": answers or [], "elapsed_seconds": 60}
        self.addCleanup(setattr, Composed, "test_body", {})
        return self.api._submit_session(sid)

    def test_partial_submit_settles_only_answered_and_keeps_rest_in_set(self):
        for qid in ("q1", "q2", "q3", "q4"):
            self.add_question(qid)
        self._seed("p1", "set-part", "公共科目·2019年真题",
                   {"q1": (0, "A", "A"), "q2": (1, "B", "A"),
                    "q3": (2, None, "A"), "q4": (3, None, "A")})
        result = self._submit("p1")
        self.assertTrue(result["ok"])
        self.assertEqual(result["question_set"], {"id": "set-part", "remaining": 2})
        sess = self.conn.execute(
            "SELECT status,answered_count,correct_count,wrong_count,item_count,unanswered_count "
            "FROM practice_sessions WHERE id='p1'"
        ).fetchone()
        self.assertEqual(tuple(sess), ("submitted", 2, 1, 1, 2, 0))
        # 未答的题不写记录、不占会话行
        rows = self.conn.execute(
            "SELECT question_id,result FROM practice_answers WHERE session_id='p1' "
            "ORDER BY question_id"
        ).fetchall()
        self.assertEqual(rows, [("q1", "correct"), ("q2", "wrong")])
        self.assertEqual(
            [r[0] for r in self.conn.execute(
                "SELECT question_id FROM practice_session_items WHERE session_id='p1'")],
            ["q1", "q2"],
        )
        # 原题集只移出已答的题，剩下的题保留并重排题号
        left = self.conn.execute(
            "SELECT question_id,sort_order FROM question_set_items "
            "WHERE question_set_id='set-part' ORDER BY sort_order"
        ).fetchall()
        self.assertEqual(left, [("q3", 0), ("q4", 1)])

    def test_full_submit_removes_question_set(self):
        for qid in ("q1", "q2"):
            self.add_question(qid)
        self._seed("p2", "set-full", "公共科目·2020年真题",
                   {"q1": (0, "A", "A"), "q2": (1, "A", "A")})
        result = self._submit("p2")
        self.assertTrue(result["ok"])
        self.assertEqual(result["question_set"], {"id": "set-full", "remaining": 0})
        self.assertIsNone(self.conn.execute(
            "SELECT 1 FROM question_sets WHERE id='set-full'").fetchone())
        self.assertIsNone(self.conn.execute(
            "SELECT 1 FROM question_set_items WHERE question_set_id='set-full'").fetchone())

    def test_submit_without_any_answer_is_rejected(self):
        for qid in ("q1", "q2"):
            self.add_question(qid)
        self._seed("p3", "set-empty", "公共科目·2021年真题",
                   {"q1": (0, None, "A"), "q2": (1, None, "A")})
        result = self._submit("p3")
        payload = result[1] if isinstance(result, tuple) else result
        self.assertFalse(payload["ok"])
        status = self.conn.execute(
            "SELECT status,item_count FROM practice_sessions WHERE id='p3'").fetchone()
        self.assertEqual(tuple(status), ("in_progress", 2))
        self.assertEqual(
            self.conn.execute(
                "SELECT COUNT(*) FROM question_set_items WHERE question_set_id='set-empty'"
            ).fetchone()[0],
            2,
        )


class WrongBookEndpointsTest(WrongBookBase):
    def test_get_wrong_book_orders_filters_and_reports_open_session(self):
        self.add_question("qa", stem="甲题干")
        self.add_question("qb")
        self.add_question("qdone")
        self.add_question("qgone", deleted="2026-10-19T00:00:00Z")
        self.add_entry("qa", last="2026-10-19T12:00:00Z")
        self.add_entry("qb", last="2026-10-19T08:00:00Z")
        # 已划掉的题不进回忆，它的作答也不该算错题练习进度（分母是错题本未划掉数）
        self.add_entry("qdone", last="2026-10-19T07:00:00Z",
                       resolved="2026-10-20T01:00:00Z", resolved_by="wbopen")
        # 已软删的题（qgone）不进回忆；回忆展示的是错题当时的题面快照
        self.add_entry("qgone", last="2026-10-19T13:00:00Z")
        self.conn.execute(
            "INSERT INTO practice_sessions(id,question_set_id,subject_id,status,started_at,"
            "question_set_title,kind,item_count,elapsed_seconds) "
            "VALUES('wbopen',NULL,'sub1','paused','2026-10-20T02:00:00Z','错题练习','wrong_book',3,15)"
        )
        # 已答数按「会话条目 ∩ 错题本未划掉」联查（与回忆行同源），所以夹具要建会话条目行：
        # wbopen:0 答 qa（在本，计入）、wbopen:1 答 qb（在本，计入）、wbopen:2 答 qdone（已划掉，不计入）
        self.conn.execute(
            "INSERT INTO practice_session_items(id,session_id,question_id,topic_id,"
            "question_revision,question_snapshot,correct_answer,sort_order) "
            "VALUES('wbopen:0','wbopen','qa','t1',1,?,'A',0),"
            "('wbopen:1','wbopen','qb','t1',1,?,'A',1),"
            "('wbopen:2','wbopen','qdone','t1',1,?,'A',2)",
            (snap("qa"), snap("qb"), snap("qdone")),
        )
        self.conn.execute(
            "INSERT INTO practice_answer_drafts(session_item_id,session_id,selected_answer,updated_at) "
            "VALUES('wbopen:0','wbopen','A','2026-10-20T02:10:00Z'),"
            "('wbopen:1','wbopen','B','2026-10-20T02:11:00Z'),"
            "('wbopen:2','wbopen','A','2026-10-20T02:12:00Z')"
        )
        self.commit()
        resp = self.api._wrong_book({})
        self.assertTrue(resp["ok"])
        book = resp["wrong_book"]
        self.assertEqual(book["count"], 2)
        self.assertEqual([i["question_id"] for i in book["items"]], ["qa", "qb"])
        first = book["items"][0]
        self.assertEqual(first["stem"], "题干")     # 展示的是入本时的题面快照（add_entry 时的默认快照）
        self.assertEqual(first["selected_answer"], "B")
        self.assertEqual(first["correct_answer"], "A")
        self.assertEqual(first["result"], "wrong")
        self.assertIn("解析内容", first["explanation"])
        self.assertEqual(book["open_session"]["session_id"], "wbopen")
        # 3 条作答里只有 2 道还在错题本：已划掉的 qdone 不计入，与回忆行题数对得上
        self.assertEqual(book["open_session"]["answered_count"], 2)

    def test_start_creates_resumable_session_without_leaking_answers(self):
        specs = [("q1", "题一", "2026-10-19T10:00:00Z"),
                 ("q2", "题二", "2026-10-19T11:00:00Z"),
                 ("q3", "题三", "2026-10-19T12:00:00Z")]
        for qid, stem, _ in specs:
            self.add_question(qid, stem=stem)
        for qid, _, last in specs:
            self.add_entry(qid, last=last)
        self.commit()
        resp = self.api._start_wrong_book()
        self.assertTrue(resp["ok"])
        practice = resp["practice"]
        self.assertEqual(practice["kind"], "wrong_book")
        # 练习顺序 = 错题本倒序（最近错的在前）
        self.assertEqual([i["stem"] for i in practice["items"]], ["题三", "题二", "题一"])
        self.assertEqual(len(practice["items"]), 3)
        item = practice["items"][0]
        self.assertNotIn("explanation", item, "练习题面不得带解析")
        self.assertNotIn("correct_answer", item, "练习题面不得带正解")
        self.assertIsNone(item["selected_answer"])
        sess = self.conn.execute(
            "SELECT kind,question_set_title,question_set_id,status,item_count FROM practice_sessions WHERE id=?",
            (practice["session_id"],),
        ).fetchone()
        self.assertEqual(tuple(sess), ("wrong_book", "错题练习", None, "in_progress", 3))

        # 存一题作答再开始：同一会话继续，作答还在
        iid = practice["items"][0]["session_item_id"]
        self.conn.execute(
            "INSERT INTO practice_answer_drafts(session_item_id,session_id,selected_answer,updated_at) "
            "VALUES(?,?,?,'2026-10-20T02:00:00Z')",
            (iid, practice["session_id"], "A"),
        )
        self.commit()
        again = self.api._start_wrong_book()
        self.assertEqual(again["practice"]["session_id"], practice["session_id"])
        resumed = {i["session_item_id"]: i for i in again["practice"]["items"]}
        self.assertEqual(resumed[iid]["selected_answer"], "A")

        # 新错题进本后继续练习：追加新题并按错题本倒序重排题序（更新的 q4 排到最前，
        # 与回忆列表同序），条目 id 不变，旧作答跟着原条目不丢
        self.add_question("q4")
        self.add_entry("q4", last="2026-10-20T00:00:00Z")
        self.commit()
        third = self.api._start_wrong_book()
        ids = [i["session_item_id"] for i in third["practice"]["items"]]
        self.assertEqual(len(ids), 4)
        self.assertEqual([i["stem"] for i in third["practice"]["items"]],
                         ["题干", "题三", "题二", "题一"])
        resumed_third = {i["session_item_id"]: i for i in third["practice"]["items"]}
        self.assertEqual(resumed_third[iid]["selected_answer"], "A")
        self.assertEqual(third["practice"]["items"][0]["selected_answer"], None)

    def test_start_rejects_empty_book(self):
        resp = self.api._start_wrong_book()
        self.assertEqual(resp[0], 400)
        self.assertEqual(resp[1]["error_code"], "WRONG_BOOK_EMPTY")

    def test_start_resumes_session_with_sort_order_gaps(self):
        """号洞回归（2026-10-22 的 500）：删过条目的会话 sort_order 不连续，
        续会话必须从 MAX(sort_order)+1 续号；按条目数当序号会撞 UNIQUE 约束。"""
        for qid in ("q1", "q2", "q3", "q4", "q5"):
            self.add_question(qid, stem="题" + qid[-1])
        for qid in ("q1", "q2", "q3", "q4", "q5"):
            self.add_entry(qid, last="2026-10-20T0%d:00:00Z" % int(qid[-1]))
        # 进行中会话：条目序号 1,2,4,5 —— 3 号被删过（号洞），共 4 条
        self.conn.execute(
            "INSERT INTO practice_sessions(id,question_set_id,subject_id,status,started_at,"
            "question_set_title,kind,item_count) VALUES('wbgap',NULL,'sub1','in_progress',"
            "'2026-10-21T00:00:00Z','错题练习','wrong_book',4)"
        )
        for no, qid in ((1, "q1"), (2, "q2"), (4, "q4"), (5, "q5")):
            self.conn.execute(
                "INSERT INTO practice_session_items(id,session_id,question_id,topic_id,"
                "question_revision,question_snapshot,correct_answer,sort_order) "
                "VALUES(?,?,?,'t1',1,?,?,?)",
                (f"wbgap:{no}", "wbgap", qid, snap(qid), "A", no),
            )
        self.commit()
        # 旧代码按 len(have)=4 续号 → 撞 wbgap:4 / sort_order=4 → IntegrityError 500
        resp = self.api._start_wrong_book()
        self.assertTrue(resp["ok"], resp)
        ids = [i["session_item_id"] for i in resp["practice"]["items"]]
        self.assertEqual(len(ids), 5, "错题本5题应全部进入会话")
        self.assertEqual(len(set(ids)), 5, "条目 id 不得重复")
        sess = self.conn.execute(
            "SELECT item_count FROM practice_sessions WHERE id='wbgap'").fetchone()
        self.assertEqual(sess[0], 5)
        # 补进来的应是缺的那道（q3），旧作答/条目一条不动
        have_qids = {r[0] for r in self.conn.execute(
            "SELECT question_id FROM practice_session_items WHERE session_id='wbgap'")}
        self.assertEqual(have_qids, {"q1", "q2", "q3", "q4", "q5"})

    def test_start_drops_session_items_no_longer_in_book(self):
        """会话与错题本双向同步：题被划掉/删除后，续会话把它撤下，两处题数一致。"""
        for qid in ("qa", "qb"):
            self.add_question(qid)
            self.add_entry(qid, last="2026-10-20T01:00:00Z")
        self.add_question("qgone")
        self.add_entry("qgone", last="2026-10-20T02:00:00Z")
        self.conn.execute(
            "INSERT INTO practice_sessions(id,question_set_id,subject_id,status,started_at,"
            "question_set_title,kind,item_count) VALUES('wbsync',NULL,'sub1','in_progress',"
            "'2026-10-21T00:00:00Z','错题练习','wrong_book',3)"
        )
        for no, qid in ((0, "qa"), (1, "qb"), (2, "qgone")):
            self.conn.execute(
                "INSERT INTO practice_session_items(id,session_id,question_id,topic_id,"
                "question_revision,question_snapshot,correct_answer,sort_order) "
                "VALUES(?,?,?,'t1',1,?,?,?)",
                (f"wbsync:{no}", "wbsync", qid, snap(qid), "A", no),
            )
        self.conn.execute(
            "INSERT INTO practice_answer_drafts(session_item_id,session_id,selected_answer,updated_at) "
            "VALUES('wbsync:2','wbsync','B','2026-10-21T00:30:00Z')"
        )
        self.commit()
        # qgone 已划掉 → 不在错题本 → 续会话时从会话撤下（含它的草稿）
        self.conn.execute(
            "UPDATE wrong_book SET resolved_at='2026-10-21T01:00:00Z' WHERE question_id='qgone'")
        self.commit()
        resp = self.api._start_wrong_book()
        self.assertTrue(resp["ok"], resp)
        have_qids = [r[0] for r in self.conn.execute(
            "SELECT question_id FROM practice_session_items WHERE session_id='wbsync' "
            "ORDER BY sort_order")]
        self.assertEqual(sorted(have_qids), ["qa", "qb"], "已划掉的题应从会话撤下")
        sess = self.conn.execute(
            "SELECT item_count FROM practice_sessions WHERE id='wbsync'").fetchone()
        self.assertEqual(sess[0], 2, "会话题数应与错题本一致")
        # 被撤下条目的草稿一并清掉，剩下的作答不受影响
        drafts = [r[0] for r in self.conn.execute(
            "SELECT session_item_id FROM practice_answer_drafts WHERE session_id='wbsync'")]
        self.assertEqual(drafts, [])


class DeleteWrongBookItemTest(WrongBookBase):
    """删除错题本里的单道题：同时从错题本和进行中的错题练习会话删除"""

    def test_delete_removes_from_wrong_book(self):
        self.add_question("q1")
        self.add_question("q2")
        self.add_entry("q1", last="2026-10-20T01:00:00Z")
        self.add_entry("q2", last="2026-10-20T02:00:00Z")
        self.commit()

        # 验证错题本有2道题
        wb = self.api._wrong_book({})
        self.assertTrue(wb["ok"])
        self.assertEqual(wb["wrong_book"]["count"], 2)

        # 删除q1 - ok()返回dict
        resp = self.api._delete_wrong_book_item("q1")
        self.assertTrue(resp["ok"])
        self.assertTrue(resp["deleted"])
        self.assertEqual(resp["question_id"], "q1")

        # 验证错题本只剩1道题
        wb = self.api._wrong_book({})
        self.assertEqual(wb["wrong_book"]["count"], 1)
        remaining_ids = [item["question_id"] for item in wb["wrong_book"]["items"]]
        self.assertNotIn("q1", remaining_ids)
        self.assertIn("q2", remaining_ids)

    def test_delete_removes_from_open_practice_session(self):
        self.add_question("q1")
        self.add_question("q2")
        self.add_question("q3")
        self.add_entry("q1", last="2026-10-20T01:00:00Z")
        self.add_entry("q2", last="2026-10-20T02:00:00Z")
        self.add_entry("q3", last="2026-10-20T03:00:00Z")
        self.commit()

        # 开始错题练习
        practice = self.api._start_wrong_book()
        self.assertEqual(len(practice["practice"]["items"]), 3)
        session_id = practice["practice"]["session_id"]

        # 删除q2 - ok()返回dict
        resp = self.api._delete_wrong_book_item("q2")
        self.assertTrue(resp["ok"])

        # 验证会话里的题量减1
        items = self.conn.execute(
            "SELECT COUNT(*) FROM practice_session_items WHERE session_id=?", (session_id,)
        ).fetchone()[0]
        self.assertEqual(items, 2)

        # 验证q2不在会话里
        qids = [r[0] for r in self.conn.execute(
            "SELECT question_id FROM practice_session_items WHERE session_id=?", (session_id,)
        ).fetchall()]
        self.assertNotIn("q2", qids)
        self.assertIn("q1", qids)
        self.assertIn("q3", qids)

    def test_delete_nonexistent_returns_error(self):
        # fail()返回tuple (code, payload)
        resp = self.api._delete_wrong_book_item("nonexistent")
        self.assertFalse(resp[1]["ok"])
        self.assertEqual(resp[0], 404)
        self.assertEqual(resp[1]["error_code"], "NOT_IN_WRONG_BOOK")

    def test_delete_empty_id_returns_error(self):
        # fail()返回tuple (code, payload)
        resp = self.api._delete_wrong_book_item("")
        self.assertFalse(resp[1]["ok"])
        self.assertEqual(resp[0], 400)
        self.assertEqual(resp[1]["error_code"], "INVALID_QUESTION_ID")

    def test_delete_resolved_item_returns_error(self):
        """已划掉的题不在错题本里，应返回404"""
        self.add_question("q1")
        self.add_entry("q1", resolved="2026-10-20T03:00:00Z")
        self.commit()

        # fail()返回tuple (code, payload)
        resp = self.api._delete_wrong_book_item("q1")
        self.assertFalse(resp[1]["ok"])
        self.assertEqual(resp[0], 404)
        self.assertEqual(resp[1]["error_code"], "NOT_IN_WRONG_BOOK")


class RecordsFilterTest(WrongBookBase):
    def _add_submitted(self, sid, title, submitted_at, archived=None):
        self.conn.execute(
            "INSERT INTO practice_sessions(id,question_set_id,subject_id,status,started_at,"
            "submitted_at,elapsed_seconds,answered_count,correct_count,wrong_count,item_count,"
            "unanswered_count,question_set_title,archived_at) "
            "VALUES(?,?,?,'submitted',?,?,30,1,1,0,2,1,?,?)",
            (sid, None, "sub1", "2026-10-19T00:00:00Z", submitted_at, title, archived),
        )

    def test_list_hides_archived_but_detail_stays_readable(self):
        self._add_submitted("r-keep", "时政·2026年1月·第1套", "2026-10-19T13:34:02Z")
        self._add_submitted("r-arch", "数学1·向量·第1套", "2026-10-16T08:26:14Z",
                            archived="2026-10-20T00:00:00Z")
        self.commit()
        resp = self.api._records({"limit": ["50"], "offset": ["0"]})
        self.assertTrue(resp["ok"])
        self.assertEqual([r["session_id"] for r in resp["records"]], ["r-keep"])
        # 归档只影响列表：数据本体保留，详情接口照常可读
        detail = self.api._record_detail("r-arch")
        payload = detail[1] if isinstance(detail, tuple) else detail
        self.assertTrue(payload["ok"])


class ReconcileTest(WrongBookBase):
    def test_latest_wrong_book_answer_decides_resolution(self):
        self.add_question("q1")
        self.add_entry("q1", resolved="2026-10-20T03:00:00Z", resolved_by="wb1")
        self.conn.execute(
            "INSERT INTO practice_sessions(id,question_set_id,status,started_at,submitted_at,"
            "question_set_title,kind) VALUES('wb1',NULL,'submitted','2026-10-20T02:00:00Z',"
            "'2026-10-20T03:00:00Z','错题练习','wrong_book')"
        )
        self.conn.execute(
            "INSERT INTO practice_answers(id,session_id,question_id,question_revision,"
            "question_snapshot,selected_answer,result,answered_at,session_item_id) "
            "VALUES('ans1','wb1','q1',1,?,'A','correct','2026-10-20T03:00:01Z','wb1:0')",
            (snap("q1"),),
        )
        self.commit()
        # 判定被答案修正翻成错 → 划掉撤销
        self.conn.execute("UPDATE practice_answers SET result='wrong',selected_answer='B' WHERE id='ans1'")
        self.commit()
        self.api._wrong_book_reconcile(self.conn, "q1", "2026-10-20T04:00:00Z")
        row = self.conn.execute("SELECT resolved_at FROM wrong_book WHERE question_id='q1'").fetchone()
        self.assertIsNone(row[0])
        # 改回对 → 重新划掉
        self.conn.execute("UPDATE practice_answers SET result='correct',selected_answer='A' WHERE id='ans1'")
        self.api._wrong_book_reconcile(self.conn, "q1", "2026-10-20T05:00:00Z")
        row = self.conn.execute("SELECT resolved_at,resolved_session_id FROM wrong_book WHERE question_id='q1'").fetchone()
        self.assertEqual(row[1], "wb1")

    def test_no_wrong_book_history_is_a_noop(self):
        self.add_question("q1")
        self.add_entry("q1", resolved="2026-10-20T03:00:00Z", resolved_by="gone")
        self.commit()
        self.api._wrong_book_reconcile(self.conn, "q1", "2026-10-20T06:00:00Z")
        row = self.conn.execute("SELECT resolved_at FROM wrong_book WHERE question_id='q1'").fetchone()
        self.assertEqual(row[0], "2026-10-20T03:00:00Z")

    def test_record_delete_reverts_resolutions(self):
        self.add_question("q1")
        self.add_entry("q1", resolved="2026-10-20T03:00:00Z", resolved_by="wb1")
        self.commit()
        self.api._wrong_book_revert_session(self.conn, "wb1")
        row = self.conn.execute("SELECT resolved_at FROM wrong_book WHERE question_id='q1'").fetchone()
        self.assertIsNone(row[0])


class SchemaMigrationTest(unittest.TestCase):
    """启动清理规则必须放过进行中的错题练习（question_set_id 恒空的唯一合法会话）。"""

    MIN_SCHEMA = """
    CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY, name TEXT NOT NULL,
      applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE subjects(id TEXT PRIMARY KEY, name TEXT, sort_order INTEGER DEFAULT 0,
      created_at TEXT, updated_at TEXT);
    CREATE TABLE topics(id TEXT PRIMARY KEY, subject_id TEXT, name TEXT, sort_order INTEGER DEFAULT 0,
      created_at TEXT, updated_at TEXT);
    CREATE TABLE practice_sessions(
      id TEXT PRIMARY KEY, question_set_id TEXT, subject_id TEXT, status TEXT,
      started_at TEXT, submitted_at TEXT, elapsed_seconds INTEGER DEFAULT 0,
      answered_count INTEGER DEFAULT 0, correct_count INTEGER DEFAULT 0,
      wrong_count INTEGER DEFAULT 0, item_count INTEGER DEFAULT 0,
      unanswered_count INTEGER DEFAULT 0, question_set_title TEXT, printed_at TEXT,
      kind TEXT NOT NULL DEFAULT '');
    CREATE TABLE practice_session_items(
      id TEXT PRIMARY KEY, session_id TEXT, question_id TEXT, topic_id TEXT,
      question_revision INTEGER DEFAULT 1, snapshot_schema_version INTEGER DEFAULT 2,
      question_snapshot TEXT DEFAULT '{}', correct_answer TEXT DEFAULT '', sort_order INTEGER DEFAULT 0);
    CREATE TABLE questions(
      id TEXT PRIMARY KEY, subject_id TEXT, topic_id TEXT, question_type TEXT,
      stem TEXT, stem_format TEXT DEFAULT 'plain', explanation TEXT,
      explanation_format TEXT DEFAULT 'plain', weight INTEGER DEFAULT 1,
      revision INTEGER DEFAULT 1, error_tags TEXT DEFAULT '[]', created_at TEXT,
      updated_at TEXT, deleted_at TEXT);
    CREATE TABLE question_sets(
      id TEXT PRIMARY KEY, subject_id TEXT, title TEXT, source TEXT DEFAULT 'manual',
      status TEXT DEFAULT 'ready', created_at TEXT, updated_at TEXT);
    CREATE TABLE question_set_items(question_set_id TEXT, question_id TEXT, sort_order INTEGER DEFAULT 0);
    CREATE TABLE materials(id TEXT PRIMARY KEY, title TEXT, content TEXT);
    CREATE TABLE practice_answers(
      id TEXT PRIMARY KEY, session_id TEXT, question_id TEXT, question_revision INTEGER DEFAULT 1,
      question_snapshot TEXT DEFAULT '{}', selected_answer TEXT, result TEXT, answered_at TEXT,
      session_item_id TEXT);
    CREATE TABLE practice_answer_drafts(
      session_item_id TEXT PRIMARY KEY, session_id TEXT, selected_answer TEXT, updated_at TEXT,
      UNIQUE(session_id, session_item_id));
    CREATE TABLE practice_item_drafts(
      session_item_id TEXT PRIMARY KEY, session_id TEXT, strokes_json TEXT, updated_at TEXT);
    CREATE TABLE topic_metrics(topic_id TEXT PRIMARY KEY, answered_count INTEGER DEFAULT 0,
      correct_count INTEGER DEFAULT 0, wrong_count INTEGER DEFAULT 0, updated_at TEXT);
    CREATE TABLE weak_points(id TEXT PRIMARY KEY, subject_id TEXT, topic_id TEXT, tag TEXT,
      wrong_count INTEGER DEFAULT 0, correct_streak INTEGER DEFAULT 0, last_wrong_at TEXT,
      sample_question_ids TEXT, updated_at TEXT, UNIQUE(topic_id, tag));
    """

    def setUp(self):
        import sqlite3
        self.conn = sqlite3.connect(":memory:")
        self.conn.executescript(self.MIN_SCHEMA)
        self.conn.execute("INSERT INTO schema_migrations(version,name) VALUES(8,'old')")
        # 三种开放会话：无题集的普通旧会话（该作废）、题集已删的（该作废）、错题练习（必须活着）
        for sid, set_id, kind in (
            ("s-null", None, ""),
            ("s-orphan", "set-gone", ""),
            ("s-wrongbook", None, "wrong_book"),
        ):
            self.conn.execute(
                "INSERT INTO practice_sessions(id,question_set_id,status,started_at,"
                "question_set_title,kind) VALUES(?,?,'in_progress','2026-10-20T00:00:00Z',?,?)",
                (sid, set_id, "错题练习" if kind else "自由练习", kind),
            )
        self.conn.commit()

        @contextlib.contextmanager
        def db():
            try:
                yield self.conn
            finally:
                if self.conn.in_transaction:
                    self.conn.rollback()

        patcher = mock.patch("pycore.schema.with_db", db)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_startup_keeps_wrong_book_session_and_abandons_orphans(self):
        from pycore.schema import ensure_schema
        ensure_schema()
        status = {r[0]: r[1] for r in self.conn.execute(
            "SELECT id,status FROM practice_sessions"
        )}
        self.assertEqual(status["s-wrongbook"], "in_progress", "错题练习会话被启动清理作废了")
        self.assertEqual(status["s-null"], "abandoned")
        self.assertEqual(status["s-orphan"], "abandoned")
        # kind 列与 wrong_book 表由同一次迁移补齐
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(practice_sessions)")}
        self.assertIn("kind", cols)
        table = self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='wrong_book'"
        ).fetchone()
        self.assertIsNotNone(table)

    # ---- v16：数据归档（保留最近 5 套，其余软归档，数据只进仪表盘统计） ----

    def _submitted(self, sid, title, at):
        self.conn.execute(
            "INSERT INTO practice_sessions(id,question_set_id,subject_id,status,started_at,"
            "submitted_at,question_set_title) VALUES(?,NULL,NULL,'submitted',?,?,?)",
            (sid, at, at, title),
        )

    def _item(self, iid, sid, qid, topic, snapshot):
        self.conn.execute(
            "INSERT INTO practice_session_items(id,session_id,question_id,topic_id,"
            "question_snapshot,correct_answer,sort_order) VALUES(?,?,?,?,?,'A',0)",
            (iid, sid, qid, topic, snapshot),
        )

    def test_v16_keeps_recent5_archives_rest_and_splits_stats(self):
        from pycore.schema import ensure_schema
        # 最近 5 套（按交卷时间）= 保留；第 6 套标题含「真题」也按时间归档；第 7 套是生成题
        for sid, title, at in [
            ("k1", "时政·2026年1月·第1套", "2026-10-19T13:34:02Z"),
            ("k2", "数学1·模拟预测1", "2026-10-19T11:47:40Z"),
            ("k3", "公共科目·2014年真题·第1套", "2026-10-18T10:51:12Z"),
            ("k4", "时政·2026年3月·第1套", "2026-10-18T09:52:25Z"),
            ("k5", "公共科目·2015年真题·第1套", "2026-10-17T09:33:15Z"),
            ("k7", "数学1·向量·第1套", "2026-10-16T08:26:14Z"),
            ("k6", "公共基础知识·综合科目真题·第1套", "2026-10-15T12:00:24Z"),
        ]:
            self._submitted(sid, title, at)
        # 题目四类：活导入题集、保留会话、归档会话（带错题本条目）、无人见过
        for qid in ("q-live", "q-kept", "q-old", "q-orphan"):
            self.conn.execute("INSERT INTO questions(id,stem) VALUES(?,'题干')", (qid,))
        self.conn.execute(
            "INSERT INTO question_sets(id,title,source) VALUES('set-live','数学1·2018年真题','true_exam_import')"
        )
        self.conn.execute("INSERT INTO question_set_items VALUES('set-live','q-live',0)")
        self._item("k1:0", "k1", "q-kept", "t-keep", '{"error_tags":[]}')
        self._item("k6:0", "k6", "q-old", "t-old", '{"error_tags":["tag1"]}')
        self.conn.execute(
            "INSERT INTO practice_answers(id,session_id,question_id,question_snapshot,"
            "selected_answer,result,answered_at,session_item_id) "
            "VALUES('ans-kept','k1','q-kept','{}','A','correct','2026-10-19T13:40:00Z','k1:0')"
        )
        self.conn.execute(
            "INSERT INTO practice_answers(id,session_id,question_id,question_snapshot,"
            "selected_answer,result,answered_at,session_item_id) "
            "VALUES('ans-old','k6','q-old','{}','B','wrong','2026-10-15T12:30:00Z','k6:0')"
        )
        # 进行中的保留会话里有即将归档的题：迁移要把它清出去，会话本身不作废
        self.conn.execute(
            "INSERT INTO practice_sessions(id,question_set_id,status,started_at,"
            "question_set_title,item_count) VALUES('open1','set-live','in_progress',"
            "'2026-10-20T00:00:00Z','数学1·2018年真题',1)"
        )
        self._item("open1:0", "open1", "q-old", "t-old", '{"error_tags":["tag1"]}')
        self.conn.commit()
        ensure_schema()

        flags = {r[0]: r[1] for r in self.conn.execute(
            "SELECT id,archived_at FROM practice_sessions WHERE status='submitted'"
        )}
        for sid in ("k1", "k2", "k3", "k4", "k5"):
            self.assertIsNone(flags[sid], f"{sid} 应保留")
        self.assertIsNotNone(flags["k6"], "第6套（标题含真题但不在最近5套）也归档")
        self.assertIsNotNone(flags["k7"], "生成题会话归档")

        qflags = {r[0]: r[1] for r in self.conn.execute(
            "SELECT id,deleted_at FROM questions"
        )}
        self.assertIsNone(qflags["q-live"], "活导入题集的题保留")
        self.assertIsNone(qflags["q-kept"], "保留会话的题保留")
        self.assertIsNotNone(qflags["q-old"], "归档会话的题软删")
        self.assertIsNotNone(qflags["q-orphan"], "无人见过的题软删")

        # 归档只是隐藏：q-old 的错题本条目与 k6 的记录数据都还在
        self.assertIsNotNone(self.conn.execute(
            "SELECT 1 FROM wrong_book WHERE question_id='q-old'").fetchone())
        self.assertIsNotNone(self.conn.execute(
            "SELECT 1 FROM practice_sessions WHERE id='k6'").fetchone())

        # 考点统计只留保留会话；归档会话带 error_tags 也不产生薄弱点
        topics = {r[0] for r in self.conn.execute("SELECT topic_id FROM topic_metrics")}
        self.assertEqual(topics, {"t-keep"})
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM weak_points").fetchone()[0], 0)

        # 进行中会话：归档题被清出、题数对齐，会话不作废
        open_row = self.conn.execute(
            "SELECT status,item_count FROM practice_sessions WHERE id='open1'").fetchone()
        self.assertEqual(tuple(open_row), ("in_progress", 0))
        self.assertIsNone(self.conn.execute(
            "SELECT 1 FROM practice_session_items WHERE session_id='open1'").fetchone())


if __name__ == "__main__":
    unittest.main()
