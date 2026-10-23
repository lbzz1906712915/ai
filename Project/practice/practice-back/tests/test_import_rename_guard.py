"""题集改名后，重导同一卷必须仍被「已导入过」拦住（_validate_question_set / _import_question_set_core）。

题集 id 与题目 id 都由标题哈希派生：题集改名后 id 与新标题脱钩。只按 id 查，
同一卷换个标题再导一次就会绕过拦截、造出第二套重复题集。按「同科目同名」认同一份卷子，
并让覆盖导入落回原题集与原题目 id，题库与作答记录不分裂。
"""
import contextlib
import pathlib
import sqlite3
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

import pycore.mixins.ai_question_sets as ai_sets_module  # noqa: E402
from pycore.mixins.ai_question_sets import AIQuestionSetsMixin  # noqa: E402

DDL = (
    "CREATE TABLE subjects(id TEXT PRIMARY KEY, name TEXT)",
    "CREATE TABLE topics(id TEXT PRIMARY KEY, subject_id TEXT, name TEXT)",
    "CREATE TABLE questions(id TEXT PRIMARY KEY, subject_id TEXT, topic_id TEXT, stem TEXT, deleted_at TEXT)",
    "CREATE TABLE question_sets(id TEXT PRIMARY KEY, subject_id TEXT, title TEXT)",
    "CREATE TABLE question_set_items(question_set_id TEXT, question_id TEXT, sort_order INTEGER)",
)

OLD_TITLE = "时政·2026年1月·第1套"
NEW_TITLE = "时政·2026年1月"


def make_question(stem="题干内容要足够长", answer="A", topic_id="tp-1"):
    return {
        "stem": stem,
        "explanation": "解析说明这道题为什么选 A。",
        "answer": answer,
        "weight": 1,
        "question_type": "single_choice",
        "topic_id": topic_id,
        "options": [
            {"key": "A", "content": "选项甲"},
            {"key": "B", "content": "选项乙"},
            {"key": "C", "content": "选项丙"},
            {"key": "D", "content": "选项丁"},
        ],
    }


class RenamedSetImportGuardTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        for stmt in DDL:
            self.db.execute(stmt)
        self.db.execute("INSERT INTO subjects VALUES('sub-1','时政')")
        self.db.execute("INSERT INTO topics VALUES('tp-1','sub-1','2026年1月')")
        self.validator = AIQuestionSetsMixin()
        # 已导入的一套：id 与题目 id 都按改名前的旧标题算，标题已被改成新名。
        old_set_id = self.validator._stable_id("set", f"sub-1:tp-1:{OLD_TITLE}")
        old_qid = self.validator._stable_id("question", f"{OLD_TITLE}:1:第一道题")
        self.db.execute("INSERT INTO question_sets VALUES(?,'sub-1',?)", (old_set_id, NEW_TITLE))
        self.db.execute("INSERT INTO questions VALUES(?,'sub-1','tp-1','第一道题',NULL)", (old_qid,))
        self.db.execute("INSERT INTO question_set_items VALUES(?,?,0)", (old_set_id, old_qid))
        self.db.commit()
        self.old_set_id = old_set_id
        self.old_qid = old_qid

        @contextlib.contextmanager
        def fake_with_db():
            yield self.db
        self._patched = (ai_sets_module, ai_sets_module.with_db)
        ai_sets_module.with_db = fake_with_db
        self.addCleanup(setattr, self._patched[0], "with_db", self._patched[1])

    def payload(self, title=NEW_TITLE, count=1, allow_overwrite=False):
        body = {
            "subject_id": "sub-1",
            "topic_id": "tp-1",
            "title": title,
            "source": "current_affairs_import",
            "questions": [make_question(stem=f"第 {i} 道题") for i in range(1, count + 1)],
        }
        if allow_overwrite:
            body["allow_overwrite"] = True
        return body

    def codes(self, body):
        errors, _warnings, _summary = self.validator._validate_question_set(self.db, body)
        return [e.get("code") for e in errors]

    def test_reimport_of_renamed_set_is_refused(self):
        """改名后同一卷再导入：标题与库里一致，必须报「已存在」，不能造出第二套。"""
        self.assertIn("OVERWRITE_REQUIRED", self.codes(self.payload()))

    def test_reimport_under_old_title_is_refused(self):
        """用改名前的旧名再导入同样要拦住（id 命中，题目 id 也命中）。"""
        self.assertIn("OVERWRITE_REQUIRED", self.codes(self.payload(title=OLD_TITLE)))

    def test_different_paper_is_not_blocked(self):
        """另一份卷子（不同标题）不受影响，仍可导入。"""
        self.assertNotIn("OVERWRITE_REQUIRED", self.codes(self.payload(title="时政·2026年2月")))

    def test_overwrite_lands_on_the_existing_renamed_set(self):
        """允许覆盖时落回原题集 id：改名后 id 不再等于标题哈希，但同一份卷子仍是它。"""
        body = self.payload(allow_overwrite=True)
        self.assertNotIn("OVERWRITE_REQUIRED", self.codes(body))
        title_hash_id = self.validator._stable_id("set", f"sub-1:tp-1:{NEW_TITLE}")
        self.assertNotEqual(title_hash_id, self.old_set_id)
        row = self.db.execute(
            "SELECT id FROM question_sets WHERE subject_id=? AND title=?", ("sub-1", NEW_TITLE)
        ).fetchone()
        self.assertEqual(row[0], self.old_set_id)

    def test_unchanged_stem_keeps_question_id_on_overwrite(self):
        """题干没变的题沿用原题 id：作答记录与统计继续指向同一道题。"""
        existing = {row["stem"]: row["id"] for row in self.db.execute(
            "SELECT q.stem,q.id FROM question_set_items qsi JOIN questions q ON q.id=qsi.question_id "
            "WHERE qsi.question_set_id=? AND q.deleted_at IS NULL", (self.old_set_id,))}
        self.assertEqual(existing, {"第一道题": self.old_qid})


if __name__ == "__main__":
    unittest.main()
