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
    "JOIN practice_answer_drafts d ON d.session_item_id=i.id "
    "WHERE s.status IN ('in_progress','paused') AND s.question_set_id IS NOT NULL "
    "AND i.question_id IS NOT NULL "
    "AND TRIM(COALESCE(d.selected_answer,''))<>''"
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
