"""性能清理的回归属实：进度/回填等价性靠数据快照验证，这里钉住各缓存与归档保护的行为契约。

覆盖：
- schema 会话标题单条 UPDATE 回填的四种拼接分支（items 5）
- wenzhi 文件缓存的 LRU 上限与 mtime 失效（items 6）
- plot 渲染结果缓存：命中不重画、调用方改动不污染缓存、参数差异分条目（items 7）
- 归档题不被 _write_question 复活、POST /questions 对归档 id 返回 404（items 4）
- llm provider/选择文件 5 秒 TTL 缓存：TTL 内不重读、mtime 变化立即重读、失败也缓存（items 10）
"""
import contextlib
import os
import pathlib
import shutil
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from pycore import llm, plot, schema, wenzhi  # noqa: E402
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


# ---------------- items 6: wenzhi LRU ----------------

class WenzhiCacheTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="wenzhi-cache-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self._saved = dict(wenzhi._cache)
        wenzhi._cache.clear()
        self.addCleanup(lambda: (wenzhi._cache.clear(), wenzhi._cache.update(self._saved)))

    def touch(self, name, text):
        p = pathlib.Path(self.dir) / name
        p.write_text(text, encoding="utf-8")
        return p

    def test_lru_evicts_oldest_beyond_cap(self):
        paths = [self.touch(f"k{i}.md", f"t{i}") for i in range(wenzhi._CACHE_MAX + 3)]
        for p in paths:
            wenzhi._read_cached(p)
        self.assertLessEqual(len(wenzhi._cache), wenzhi._CACHE_MAX)
        # 最久未用的前 3 个被逐出，最近的还在
        self.assertNotIn(str(paths[0]), wenzhi._cache)
        self.assertIn(str(paths[-1]), wenzhi._cache)

    def test_hit_then_mtime_invalidation(self):
        p = self.touch("a.md", "第一版")
        self.assertEqual(wenzhi._read_cached(p), "第一版")
        st = p.stat()
        p.write_text("第二版", encoding="utf-8")
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))  # 内容变了但 mtime 未动 → 命中旧缓存
        self.assertEqual(wenzhi._read_cached(p), "第一版")
        os.utime(p, ns=(st.st_atime_ns + 10**9, st.st_mtime_ns + 10**9))
        self.assertEqual(wenzhi._read_cached(p), "第二版")


# ---------------- items 7: plot 结果缓存 ----------------

class PlotCacheTest(unittest.TestCase):
    def setUp(self):
        self.draws = []
        self._real_draw = plot._draw
        plot._draw = lambda plotted, x_min, x_max, window, options, colors: (
            self.draws.append((x_min, x_max, options["width"], options["height"])) or b"PNG")
        self.addCleanup(setattr, plot, "_draw", self._real_draw)
        self._saved_cache = dict(plot._plot_cache)
        self._saved_bytes = plot._plot_cache_bytes
        plot._plot_cache.clear()
        plot._plot_cache_bytes = 0

        def restore():
            plot._plot_cache.clear()
            plot._plot_cache.update(self._saved_cache)
            plot._plot_cache_bytes = self._saved_bytes
        self.addCleanup(restore)

    def render(self, formula="x^2", **kw):
        params = {"formula": [formula]}
        params.update({k: [str(v)] for k, v in kw.items()})
        return plot.render(params)

    def test_same_params_hit_without_redraw(self):
        p1, w1 = self.render("sin(x)")
        p2, w2 = self.render("sin(x)")
        self.assertEqual(p1, p2)
        self.assertEqual(w1, w2)
        self.assertEqual(len(self.draws), 1)

    def test_caller_mutation_does_not_poison_cache(self):
        p1, _ = self.render("x^3")
        p1["warnings"] = ["伪造"]          # PlotMixin 会把 warnings 写回 payload
        p2, _ = self.render("x^3")
        self.assertNotIn("warnings", p2)

    def test_distinguishing_params(self):
        self.render("x^2", theme="dark")
        self.render("x^2", theme="light")
        self.render("x^2", width=640)
        self.render("x^2", samples=300)
        self.assertEqual(len(self.draws), 4)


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


# ---------------- items 10: llm 配置缓存 ----------------

_FAKE_PROVIDERS = [{"id": "x", "name": "X", "base_url": "http://u", "api_key": "k",
                    "models": ["m1", "m2"]}]


class LlmCacheTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="llm-cache-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.vault = pathlib.Path(self.dir) / "vault.json"
        self.vault.write_text("{}", encoding="utf-8")
        self.selection = pathlib.Path(self.dir) / "sel.json"
        saved = {k: getattr(llm, k) for k in
                 ("VAULT_PATH", "SELECTION_PATH", "_providers_from_tool_service",
                  "_providers_from_vault", "_read_selection_file")}
        self.addCleanup(lambda: [setattr(llm, k, v) for k, v in saved.items()])
        self._pv = dict(llm._providers_cache)
        self._sl = dict(llm._selection_cache)

        def restore_caches():
            llm._providers_cache.clear(); llm._providers_cache.update(self._pv)
            llm._selection_cache.clear(); llm._selection_cache.update(self._sl)
        self.addCleanup(restore_caches)
        llm._providers_cache.clear(); llm._selection_cache.clear()

        for var in ("PRACTICE_LLM_PROVIDER", "PRACTICE_LLM_MODEL"):
            old = os.environ.pop(var, None)
            self.addCleanup(lambda v=var, o=old: os.environ.update({v: o}) if o is not None
                            else os.environ.pop(v, None))
        llm.VAULT_PATH = self.vault
        llm.SELECTION_PATH = self.selection
        self.tool_calls = 0

        def fake_tool():
            self.tool_calls += 1
            return [dict(p, models=list(p["models"])) for p in _FAKE_PROVIDERS]
        llm._providers_from_tool_service = fake_tool
        llm._providers_from_vault = lambda: None
        self.read_calls = 0
        real_read = llm._read_selection_file

        def counted_read():
            self.read_calls += 1
            return real_read()
        llm._read_selection_file = counted_read

    def test_providers_not_reread_within_ttl(self):
        p1 = llm.load_provider()
        p2 = llm.load_provider()
        self.assertEqual(self.tool_calls, 1)      # TTL 内不重读
        self.assertEqual(p1["api_key"], "k")
        self.assertEqual(p1["model"], "m1")        # 形状与原实现一致

    def test_vault_mtime_change_forces_reread(self):
        llm.load_provider()
        st = self.vault.stat()
        os.utime(self.vault, ns=(st.st_atime_ns + 10**9, st.st_mtime_ns + 10**9))
        llm.load_provider()
        self.assertEqual(self.tool_calls, 2)      # mtime 一变立刻重读

    def test_ttl_expiry_forces_reread(self):
        llm.load_provider()
        llm._providers_cache["at"] -= llm._CONFIG_TTL_SECONDS + 1
        llm.load_provider()
        self.assertEqual(self.tool_calls, 2)

    def test_unresolved_failure_cached_within_ttl(self):
        llm._providers_from_tool_service = lambda: None
        with self.assertRaises(llm.LLMError):
            llm.load_provider()
        first = self.tool_calls
        with self.assertRaises(llm.LLMError):
            llm.load_provider()
        self.assertEqual(self.tool_calls, first)  # 失败也只每 TTL 重试一次

    def test_selection_file_cached_and_invalidated(self):
        self.selection.write_text('{"provider":"x","model":"m2"}', encoding="utf-8")
        self.assertEqual(llm.load_selection(), {"provider": "x", "model": "m2"})
        llm.load_selection()
        self.assertEqual(self.read_calls, 1)
        # 外部改文件（mtime 变化）→ 立即读到新内容
        self.selection.write_text('{"provider":"x","model":"m1"}', encoding="utf-8")
        st = self.selection.stat()
        os.utime(self.selection, ns=(st.st_atime_ns + 10**9, st.st_mtime_ns + 10**9))
        self.assertEqual(llm.load_selection()["model"], "m1")

    def test_save_selection_immediately_visible(self):
        self.assertEqual(llm.save_selection("x", "m2"), {"provider": "x", "model": "m2"})
        self.assertEqual(llm.load_selection(), {"provider": "x", "model": "m2"})
        # 返回值不被后续调用方改动污染缓存
        got = llm.load_selection()
        got["provider"] = "篡改"
        self.assertEqual(llm.load_selection()["provider"], "x")


if __name__ == "__main__":
    unittest.main()
