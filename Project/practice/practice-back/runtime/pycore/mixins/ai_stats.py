"""AI-facing read-only statistics: set detail, session/weak-point/progress summaries.

出题与题集导入已下线，只保留答题侧的只读聚合口径；前端学习模式与错题页都走这里。
"""
from __future__ import annotations

from ..util import fail, json_loads, ok, ratio, with_db


class AIStatsMixin:
    """Read-only statistics for AI callers and the quiz/progress pages."""

    def _ai_question_set_detail(self, set_id):
        with with_db() as conn:
            row = conn.execute(
                "SELECT qs.id,qs.subject_id,s.name,qs.title,qs.source,qs.status,qs.created_at,qs.updated_at "
                "FROM question_sets qs LEFT JOIN subjects s ON s.id=qs.subject_id WHERE qs.id=?",
                (set_id,),
            ).fetchone()
            if not row:
                return fail(404, "题集不存在", error_code="QUESTION_SET_NOT_FOUND")
            rows = conn.execute(
                "SELECT q.id,q.stem,q.stem_format,q.question_type,q.weight,q.explanation,q.explanation_format,q.error_tags,"
                "qsi.sort_order FROM question_set_items qsi JOIN questions q ON q.id=qsi.question_id "
                "WHERE qsi.question_set_id=? AND q.deleted_at IS NULL ORDER BY qsi.sort_order",
                (set_id,),
            ).fetchall()
            questions = []
            for q in rows:
                options = conn.execute(
                    "SELECT option_key,content,content_format,is_correct FROM question_options WHERE question_id=? ORDER BY sort_order",
                    (q[0],),
                ).fetchall()
                correct_keys = [o[0] for o in options if o[3]]
                assets = conn.execute(
                    "SELECT role,option_key,path,mime,sort_order,alt FROM question_assets WHERE question_id=? ORDER BY sort_order",
                    (q[0],),
                ).fetchall()
                questions.append({
                    "question_number": q[8] + 1, "question_id": q[0], "stem": q[1],
                    "stem_format": q[2], "question_type": q[3], "weight": q[4],
                    "explanation": q[5], "explanation_format": q[6],
                    "error_tags": json_loads(q[7], []),
                    "correct_answer": ",".join(correct_keys),
                    "multi_select_count": len(correct_keys) if q[3] == "multiple_choice" else 0,
                    "options": [{"key": o[0], "content": o[1], "content_format": o[2], "is_correct": bool(o[3])} for o in options],
                    "assets": [{"role": a[0], "option_key": a[1], "path": a[2], "mime": a[3], "sort_order": a[4], "alt": a[5]} for a in assets],
                })
            return ok({
                "operation": "question_set_detail",
                "question_set": {"id": row[0], "subject_id": row[1], "subject_name": row[2],
                                 "title": row[3], "source": row[4], "status": row[5],
                                 "created_at": row[6], "updated_at": row[7],
                                 "question_count": len(questions), "questions": questions},
            })

    def _ai_latest_session_detail(self):
        with with_db() as conn:
            row = conn.execute(
                "SELECT id FROM practice_sessions WHERE status='submitted' AND submitted_at IS NOT NULL "
                "AND archived_at IS NULL "
                "ORDER BY submitted_at DESC LIMIT 1"
            ).fetchone()
            if not row:
                return fail(404, "没有已提交的练习记录", error_code="NO_SUBMITTED_SESSION")
        return self._record_detail(row[0])

    def _ai_weak_points_summary(self, query):
        subject_id = query.get("subject_id", [None])[0]
        result = self._weak_points(subject_id)
        if isinstance(result, tuple):
            return result
        return ok({"operation": "weak_points_summary", "summary": result.get("summary", []), "items": result.get("items", [])})

    def _ai_topic_summary(self, topic_id):
        with with_db() as conn:
            topic = conn.execute("SELECT t.id,t.name,s.id,s.name FROM topics t JOIN subjects s ON s.id=t.subject_id WHERE t.id=?", (topic_id,)).fetchone()
            if not topic:
                return fail(404, "考点不存在", error_code="TOPIC_NOT_FOUND")
            rows = conn.execute("SELECT q.id,q.stem,q.weight,q.error_tags,COUNT(pa.id),COALESCE(SUM(pa.result='correct'),0),COALESCE(SUM(pa.result='wrong'),0) FROM questions q LEFT JOIN practice_session_items si ON si.question_id=q.id LEFT JOIN practice_answers pa ON pa.session_item_id=si.id LEFT JOIN practice_sessions ps ON ps.id=pa.session_id AND ps.status='submitted' WHERE q.topic_id=? AND q.deleted_at IS NULL GROUP BY q.id ORDER BY q.created_at,q.id", (topic_id,)).fetchall()
            questions = [{"question_id": r[0], "stem": r[1], "weight": r[2], "error_tags": json_loads(r[3], []), "answered_count": r[4], "correct_count": r[5], "wrong_count": r[6], "accuracy": ratio(r[5], r[4])} for r in rows]
            return ok({"operation": "topic_question_summary", "topic": {"topic_id": topic[0], "topic_name": topic[1], "subject_id": topic[2], "subject_name": topic[3]}, "question_count": len(questions), "questions": questions})

    def _ai_progress_summary(self):
        result = self._progress()
        if isinstance(result, tuple):
            return result
        return ok({"operation": "progress_summary", "summary": result.get("subjects", [])})

    def _ai_latest_wrong(self, query):
        try:
            limit = min(max(int(query.get("limit", [50])[0]), 1), 200)
        except (TypeError, ValueError):
            return fail(400, "limit 必须是整数", error_code="INVALID_LIMIT")
        with with_db() as conn:
            # 最近错题是考点口径：归档的作答不展示。
            rows = conn.execute("SELECT ps.id,ps.question_set_title,ps.submitted_at,si.sort_order,si.topic_id,si.question_snapshot,pa.selected_answer,si.correct_answer FROM practice_answers pa JOIN practice_sessions ps ON ps.id=pa.session_id AND ps.status='submitted' AND ps.archived_at IS NULL JOIN practice_session_items si ON si.id=pa.session_item_id WHERE pa.result='wrong' ORDER BY ps.submitted_at DESC,si.sort_order LIMIT ?", (limit,)).fetchall()
            items = []
            for r in rows:
                snap = json_loads(r[5], {})
                items.append({"session_id": r[0], "question_set_title": r[1], "submitted_at": r[2], "question_number": r[3] + 1, "topic_id": r[4], "stem": snap.get("stem", ""), "selected_answer": r[6], "correct_answer": r[7], "error_tags": snap.get("error_tags", [])})
            return ok({"operation": "latest_wrong_review", "count": len(items), "items": items})
