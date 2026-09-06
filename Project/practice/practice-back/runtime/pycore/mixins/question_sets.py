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
