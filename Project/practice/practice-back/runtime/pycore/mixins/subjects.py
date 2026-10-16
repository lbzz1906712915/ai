"""Subjects and topics handlers."""
from ..util import (
    fail, new_id, now_ts, ok, subject_dto, topic_dto, with_db,
)


class SubjectsMixin:
    def _list_subjects(self):
        with with_db() as conn:
            rows = conn.execute(
                "SELECT id,name,sort_order,created_at,updated_at FROM subjects ORDER BY sort_order,name"
            ).fetchall()
            return ok({"subjects": [subject_dto(r) for r in rows]})

    def _create_subject(self):
        body = self._body()
        now = now_ts()
        id = new_id("subject")
        with with_db() as conn:
            conn.execute("INSERT INTO subjects(id,name,sort_order,created_at,updated_at) VALUES(?,?,?,?,?)",
                         (id, body["name"], body.get("sort_order", 0), now, now))
            conn.commit()
            return ok({})

    def _update_subject(self, id):
        body = self._body()
        now = now_ts()
        with with_db() as conn:
            conn.execute("UPDATE subjects SET name=?,sort_order=?,updated_at=? WHERE id=?",
                         (body["name"], body.get("sort_order", 0), now, id))
            conn.commit()
            return ok({})

    def _delete_subject(self, id):
        with with_db() as conn:
            c = conn.execute("DELETE FROM subjects WHERE id=?", (id,))
            conn.commit()
            if c.rowcount == 0:
                return fail(404, "科目不存在")
            return ok({})

    def _list_topics(self, subject_id):
        with with_db() as conn:
            rows = conn.execute(
                "SELECT id,subject_id,name,sort_order,created_at,updated_at FROM topics "
                "WHERE subject_id=? AND id NOT LIKE 'unified-slot-%' "
                "ORDER BY sort_order,name",
                (subject_id,)
            ).fetchall()
            return ok({"topics": [topic_dto(r) for r in rows]})

    def _create_topic(self, subject_id):
        body = self._body()
        now = now_ts()
        id = new_id("topic")
        with with_db() as conn:
            conn.execute("INSERT INTO topics(id,subject_id,name,sort_order,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                         (id, subject_id, body["name"], body.get("sort_order", 0), now, now))
            conn.commit()
            return ok({})

    def _update_topic(self, subject_id, id):
        body = self._body()
        now = now_ts()
        with with_db() as conn:
            conn.execute("UPDATE topics SET name=?,sort_order=?,updated_at=? WHERE id=? AND subject_id=?",
                         (body["name"], body.get("sort_order", 0), now, id, subject_id))
            conn.commit()
            return ok({})

    def _delete_topic(self, subject_id, id):
        with with_db() as conn:
            c = conn.execute("DELETE FROM topics WHERE id=? AND subject_id=?", (id, subject_id))
            conn.commit()
            if c.rowcount == 0:
                return fail(404, "考点不存在")
            return ok({})
