"""Question-set handlers."""
from ..util import fail, json_loads, now_ts, ok, with_db

# 题集「已答」的唯一取数口径：按题集 id 数这套题里已经答过的题（去重到题）。
# 两条来源必须都在：
#   1) 已交卷会话——practice_sessions.answered_count 只在交卷时写，是整段计数；
#   2) 进行中/暂停会话——未交卷的作答逐题存在 practice_answer_drafts，
#      此时 answered_count 列恒为 0（旧写法用这一列过滤，正在做的套题一律显示已答 0，
#      与答题页的「已答 N」自相矛盾）。
# 关联一律走 question_set_id：按标题关联会把已删除旧题集的历史作答算到同名新题集头上
# （题库里出现同标题的题集是常态：删一套再出一套）。
# 题目被软删（归档）后不计入：与下面 question_count 的 q.deleted_at IS NULL 同口径。
_SET_ANSWERED_SQL = (
    "SELECT t.question_set_id,COUNT(DISTINCT t.question_id) "
    "FROM ("
    "SELECT s.question_set_id,i.question_id "
    "FROM practice_sessions s "
    "JOIN practice_session_items i ON i.session_id=s.id "
    "JOIN practice_answers a ON a.session_item_id=i.id "
    "WHERE s.status='submitted' AND s.question_set_id IS NOT NULL "
    "AND i.question_id IS NOT NULL AND a.result IN ('correct','wrong') "
    "UNION ALL "
    "SELECT s.question_set_id,i.question_id "
    "FROM practice_sessions s "
    "JOIN practice_session_items i ON i.session_id=s.id "
    "JOIN practice_item_settlements st ON st.session_item_id=i.id "
    "WHERE s.status IN ('in_progress','paused') AND s.settle_mode='immediate' AND s.question_set_id IS NOT NULL "
    "AND i.question_id IS NOT NULL AND st.result IN ('correct','wrong') "
    ") t "
    "JOIN questions q ON q.id=t.question_id AND q.deleted_at IS NULL "
    "JOIN question_set_items qsi ON qsi.question_set_id=t.question_set_id "
    "AND qsi.question_id=t.question_id "
    "GROUP BY t.question_set_id"
)


class QuestionSetsMixin:
    def _question_sets(self):
        with with_db() as conn:
            rows = conn.execute(
                "SELECT qs.id,qs.subject_id,qs.title,qs.source,qs.status,qs.created_at,qs.updated_at,"
                "COUNT(q.id), MIN(q.topic_id), qs.difficulty "
                "FROM question_sets qs "
                "LEFT JOIN question_set_items qsi ON qsi.question_set_id=qs.id "
                # 归档题不计入题集统计：与 /ai/question-sets/{id}/detail 的
                # q.deleted_at IS NULL 口径保持一致（题目计数、考点归属同出一源）。
                "LEFT JOIN questions q ON q.id=qsi.question_id AND q.deleted_at IS NULL "
                "GROUP BY qs.id ORDER BY qs.updated_at DESC,qs.title"
            ).fetchall()
            subjects = {r[0]: r[1] for r in conn.execute("SELECT id,name FROM subjects").fetchall()}
            # 每题集已答题数：见 _SET_ANSWERED_SQL（进行中草稿 + 已交卷作答，按题集 id 归集）
            progress = {r[0]: r[1] for r in conn.execute(_SET_ANSWERED_SQL).fetchall()}
            active_models = {}
            for topic_id, result_json in conn.execute("SELECT topic_id,result FROM generation_tasks WHERE status IN ('pending','running','cancel_requested')").fetchall():
                model = (json_loads(result_json, {}) or {}).get("model") or {}
                if model: active_models[topic_id] = model
            sets = []
            for r in rows:
                sets.append({
                    "id": r[0],
                    "subject_id": r[1],
                    "subject_name": subjects.get(r[1]),
                    "title": r[2],
                    "source": r[3],
                    "status": r[4],
                    "generation_model": active_models.get(r[8]) or {},
                    "question_count": r[7],
                    "difficulty": r[9],
                    "created_at": r[5],
                    "updated_at": r[6],
                    "answered_count": progress.get(r[0], 0),
                })
            return ok({"question_sets": sets})

    def _reset_question_set(self, id):
        """清空指定题集的所有练习作答，保留题集和题目。"""
        with with_db() as conn:
            row = conn.execute(
                "SELECT 1 FROM question_sets WHERE id=? AND status='ready'", (id,)
            ).fetchone()
            if not row:
                return fail(404, "题集不存在")
            session_rows = conn.execute(
                "SELECT id,status FROM practice_sessions WHERE question_set_id=?", (id,)
            ).fetchall()
            session_ids = [r[0] for r in session_rows]
            if session_ids:
                marks = ",".join("?" for _ in session_ids)
                for table in ("practice_answers", "practice_answer_drafts", "practice_item_drafts", "practice_session_items"):
                    conn.execute("DELETE FROM %s WHERE session_id IN (%s)" % (table, marks), session_ids)
                conn.execute("DELETE FROM practice_sessions WHERE id IN (%s)" % marks, session_ids)
            # 统计表是可重建缓存；清理记录后按剩余已提交历史重算，避免累计数残留。
            stamp = now_ts()
            self._rebuild_answer_metrics(conn, stamp)
            self._rebuild_weak_points(conn)
            conn.commit()
            return ok({"reset": True, "question_set_id": id, "session_count": len(session_ids)})

    def _delete_question_set(self, id):
        with with_db() as conn:
            # 先删关联项再删题集，避免外键约束阻止父记录删除。
            conn.execute("DELETE FROM question_set_items WHERE question_set_id=?", (id,))
            c = conn.execute("DELETE FROM question_sets WHERE id=?", (id,))
            if c.rowcount == 0:
                return fail(404, "题集不存在")
            conn.commit()
            return ok({})

    def _rename_question_sets(self):
        """批量改题集标题：只动显示名，题集与题目身份一律不变。

        题集 id 与题目 id 都不改（改名不是重建题集），所以题目、作答、
        统计、历史快照全部原地保留；历史记录页显示的题集名来自
        practice_sessions.question_set_title，会话快照一并同步，避免
        同一套题在题库页和记录页出现两个名字。
        """
        body = self._body()
        items = body.get("sets")
        if not isinstance(items, list) or not items:
            return fail(400, "sets 必填：[{id, title}] 形式的批量改名列表")
        if len(items) > 200:
            return fail(400, "一次最多改 200 个题集")
        pairs = []
        for index, item in enumerate(items):
            if not isinstance(item, dict):
                return fail(400, f"sets[{index}] 必须是对象")
            set_id = item.get("id")
            title = item.get("title")
            if not isinstance(set_id, str) or not set_id.strip():
                return fail(400, f"sets[{index}].id 必填")
            if not isinstance(title, str) or not title.strip():
                return fail(400, f"sets[{index}].title 必填")
            title = title.strip()
            if len(title) > 100:
                return fail(400, f"sets[{index}].title 超长（最多 100 字）")
            pairs.append((set_id.strip(), title))
        # 同一批次里出现两个同名题集会让题库页和恢复练习按标题找题集时挑错，
        # 直接拦下；与库内其它题集同名不拦（删一套再出一套是题库常态）。
        titles = [t for _, t in pairs]
        if len(set(titles)) != len(titles):
            return fail(400, "同一次批量改名里不能有两个题集改成同一个名字")
        stamp = now_ts()
        with with_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            renamed = []
            missing = []
            for set_id, title in pairs:
                row = conn.execute(
                    "SELECT title FROM question_sets WHERE id=?", (set_id,)
                ).fetchone()
                if not row:
                    missing.append(set_id)
                    continue
                old_title = row[0]
                if old_title == title:
                    renamed.append({"id": set_id, "title": title, "old_title": old_title, "changed": False})
                    continue
                conn.execute(
                    "UPDATE question_sets SET title=?,updated_at=? WHERE id=?", (title, stamp, set_id)
                )
                # 会话里的题集名是快照：历史记录页按它显示，题集改名后一并跟上。
                conn.execute(
                    "UPDATE practice_sessions SET question_set_title=? WHERE question_set_id=?", (title, set_id)
                )
                renamed.append({"id": set_id, "title": title, "old_title": old_title, "changed": True})
            if missing:
                conn.rollback()
                return fail(404, f"题集不存在：{', '.join(missing)}", error_code="QUESTION_SET_NOT_FOUND",
                            missing=missing, written=False)
            conn.commit()
            return ok({"operation": "question_set_rename", "written": True,
                       "renamed": renamed, "renamed_count": sum(1 for r in renamed if r["changed"])})
