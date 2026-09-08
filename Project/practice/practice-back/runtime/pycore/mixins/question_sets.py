"""Question-set handlers."""
from ..util import fail, ok, with_db


class QuestionSetsMixin:
    def _question_sets(self):
        with with_db() as conn:
            rows = conn.execute(
                "SELECT qs.id,qs.subject_id,qs.title,qs.source,qs.status,qs.created_at,qs.updated_at,"
                "COUNT(qsi.question_id) FROM question_sets qs "
                "LEFT JOIN question_set_items qsi ON qsi.question_set_id=qs.id "
                "GROUP BY qs.id ORDER BY qs.updated_at DESC,qs.title"
            ).fetchall()
            subjects = {r[0]: r[1] for r in conn.execute("SELECT id,name FROM subjects").fetchall()}
            # 每套题最近一次有作答的会话进度（按提交/开始时间取最新）。
            # 历史会话大多只存 question_set_title 没有 set id，故按标题关联。
            progress = {}
            for title, answered in conn.execute(
                "SELECT COALESCE(ps.question_set_title, qs.title), ps.answered_count "
                "FROM practice_sessions ps LEFT JOIN question_sets qs ON qs.id=ps.question_set_id "
                "WHERE ps.answered_count>0 "
                "ORDER BY COALESCE(ps.submitted_at, ps.started_at) DESC"
            ).fetchall():
                if title and title not in progress:
                    progress[title] = answered
            sets = []
            for r in rows:
                sets.append({
                    "id": r[0],
                    "subject_id": r[1],
                    "subject_name": subjects.get(r[1]),
                    "title": r[2],
                    "status": r[4],
                    "question_count": r[7],
                    "created_at": r[5],
                    "updated_at": r[6],
                    "answered_count": progress.get(r[2], 0),
                })
            return ok({"question_sets": sets})

    def _delete_question_set(self, id):
        with with_db() as conn:
            c = conn.execute("DELETE FROM question_sets WHERE id=?", (id,))
            conn.execute("DELETE FROM question_set_items WHERE question_set_id=?", (id,))
            conn.commit()
            if c.rowcount == 0:
                return fail(404, "题集不存在")
            return ok({})
