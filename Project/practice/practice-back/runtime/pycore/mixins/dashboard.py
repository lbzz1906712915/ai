"""Dashboard, health, records, progress and weak-points handlers.

Each mixin class is composed into the single PracticeHandler in
practice_backend.py; methods are pure additions (no dispatch logic here).
Connections use the shared with_db() scope instead of try/finally.
"""
import json

from ..util import (
    fail, ok, ratio, today, with_db, now_ts,
)
from .wrong_book import recall_progress

# Common "submitted session summary" SELECT projection used by records,
# record-detail and dashboard. Kept here so it stays in one obvious place.
_RECORD_SELECT = (
    "SELECT s.id,COALESCE(NULLIF(s.question_set_title,''),qs.title),"
    "s.subject_id,sub.name,s.started_at,COALESCE(s.submitted_at,s.started_at),"
    "s.elapsed_seconds,"
    "CASE WHEN s.status='submitted' THEN s.answered_count ELSE COALESCE((SELECT SUM(st.result!='unanswered') FROM practice_item_settlements st WHERE st.session_id=s.id),0) END,"
    "CASE WHEN s.status='submitted' THEN s.correct_count ELSE COALESCE((SELECT SUM(st.result='correct') FROM practice_item_settlements st WHERE st.session_id=s.id),0) END,"
    "CASE WHEN s.status='submitted' THEN s.wrong_count ELSE COALESCE((SELECT SUM(st.result='wrong') FROM practice_item_settlements st WHERE st.session_id=s.id),0) END,"
    "(SELECT COUNT(*) FROM practice_session_items i WHERE i.session_id=s.id)-"
    "CASE WHEN s.status='submitted' THEN s.answered_count ELSE COALESCE((SELECT SUM(st.result!='unanswered') FROM practice_item_settlements st WHERE st.session_id=s.id),0) END,"
    "qs.difficulty,s.printed_at,s.kind "
    "FROM practice_sessions s LEFT JOIN question_sets qs ON qs.id=s.question_set_id "
    "LEFT JOIN subjects sub ON sub.id=s.subject_id "
)

# 仪表盘「继续练习」的唯一取数口径：只认已经答过题的未完成会话。
# 打开题集就会落一条 in_progress 会话，一题没答不算“在等你继续”。
_TODAY_COMPLETION_COUNTS_SQL = (
    "SELECT COALESCE(SUM(s.answered_count),0),COUNT(*),"
    "COALESCE(SUM(s.correct_count),0),COALESCE(SUM(s.wrong_count),0) "
    "FROM practice_sessions s WHERE s.status='submitted' "
    "AND date(s.submitted_at,'+8 hours')=?"
)


_TODAY_MATH_SESSION_COUNT_SQL = (
    "SELECT COUNT(*) FROM practice_sessions s "
    "LEFT JOIN subjects sub ON sub.id=s.subject_id "
    "WHERE s.status='submitted' AND date(s.submitted_at,'+8 hours')=? "
    "AND (sub.name IN ('高等数学','线性代数','概率论与数理统计') "
    "OR COALESCE(s.question_set_title,'') LIKE '数学1·%')"
)


_ACTIVE_SETTLEMENT_SUMMARY_SQL = (
    "SELECT COALESCE(SUM(st.result!='unanswered'),0),COALESCE(SUM(st.result='correct'),0),"
    "COALESCE(SUM(st.result='wrong'),0) FROM practice_item_settlements st "
    "JOIN practice_sessions s ON s.id=st.session_id "
    "WHERE s.status IN ('in_progress','paused') AND s.settle_mode='immediate'"
)


_LEGACY_RECORD_SELECT = (
    "SELECT s.id,COALESCE(NULLIF(s.question_set_title,''),qs.title),"
    "s.subject_id,sub.name,s.started_at,s.submitted_at,"
    "s.elapsed_seconds,s.answered_count,s.correct_count,s.wrong_count,"
    "(SELECT COUNT(*) FROM practice_session_items i WHERE i.session_id=s.id)-s.answered_count,"
    "qs.difficulty,s.printed_at,s.kind FROM practice_sessions s "
    "LEFT JOIN question_sets qs ON qs.id=s.question_set_id LEFT JOIN subjects sub ON sub.id=s.subject_id "
)


def _record_select(conn):
    exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='practice_item_settlements'").fetchone()
    return _RECORD_SELECT if exists else _LEGACY_RECORD_SELECT


_ACTIVE_SESSION_SELECT = (
    "SELECT s.id,s.question_set_id,COALESCE(NULLIF(s.question_set_title,''),qs.title),"
    "COALESCE((SELECT COUNT(*) FROM practice_answer_drafts d "
    "WHERE d.session_id=s.id AND d.selected_answer IS NOT NULL AND d.selected_answer<>''),0),"
    "s.item_count,s.elapsed_seconds,s.status "
    "FROM practice_sessions s LEFT JOIN question_sets qs ON qs.id=s.question_set_id "
    "WHERE s.status IN ('in_progress','paused') AND s.question_set_id IS NOT NULL "
    "AND EXISTS (SELECT 1 FROM practice_answer_drafts d "
    "WHERE d.session_id=s.id AND d.selected_answer IS NOT NULL AND d.selected_answer<>'') "
    "ORDER BY s.started_at DESC LIMIT 1"
)



class HealthMixin:
    def _health(self):
        # 健康检查只反映进程可用性，不因业务统计/迁移异常误报 500。
        # 曾经的 schema_version 字段恒为 None 且无人读取，已删（前端只把 /health 当存活探测）。
        return ok({})


class DashboardMixin:
    def _dashboard(self):
        with with_db() as conn:
            total = conn.execute(
                "SELECT COALESCE(SUM(answered_count),0),COALESCE(SUM(correct_count),0),"
                "COALESCE(SUM(wrong_count),0),COALESCE(SUM(session_count),0) FROM daily_metrics"
            ).fetchone()
            live = conn.execute(
                "SELECT COALESCE(SUM(st.result!='unanswered'),0),COALESCE(SUM(st.result='correct'),0),"
                "COALESCE(SUM(st.result='wrong'),0) FROM practice_item_settlements st "
                "JOIN practice_sessions s ON s.id=st.session_id "
                "WHERE s.status IN ('in_progress','paused') AND s.settle_mode='immediate'"
            ).fetchone()
            total = (total[0] + live[0], total[1] + live[1], total[2] + live[2], total[3])
            # 今日统计按用户本地自然日从已提交会话聚合；不要使用 UTC 日汇总表，
            # 否则本地 00:00–07:59 完成的会话会落在前一天。
            today_v = conn.execute(
                _TODAY_COMPLETION_COUNTS_SQL, (today(),)
            ).fetchone() or (0, 0, 0, 0)
            # 数学完成套数也从全部已完成会话聚合，不能依赖 records 最近 200 条列表。
            today_math_sessions = conn.execute(
                _TODAY_MATH_SESSION_COUNT_SQL, (today(),)
            ).fetchone()[0]
            overview = {
                "answered_count": total[0],
                "correct_count": total[1],
                "wrong_count": total[2],
                "session_count": total[3],
                "accuracy": ratio(total[1], total[0]),
                "today_answered_count": today_v[0],
                "today_correct_count": today_v[2],
                "today_wrong_count": today_v[3],
                "today_session_count": today_v[1],
                "today_math_session_count": today_math_sessions,
            }
            # 仪表盘统计（overview/today/subjects）是全量口径；这里的「最近记录」
            # 是展示列表，与答题记录页同口径：归档（生成题时代）的记录不展示。
            records = conn.execute(
                _record_select(conn) + "WHERE (s.status='submitted' OR (s.status IN ('in_progress','paused') AND s.settle_mode='immediate' "
                "AND EXISTS (SELECT 1 FROM practice_item_settlements st WHERE st.session_id=s.id))) "
                "AND (s.status<>'submitted' OR s.archived_at IS NULL) "
                "ORDER BY s.submitted_at DESC LIMIT 200"
            ).fetchall()
            active_session = conn.execute(_ACTIVE_SESSION_SELECT).fetchone()
            subjects = conn.execute(
                _SUBJECT_SUMMARY_SQL
            ).fetchall()
            live_subjects = conn.execute(
                "SELECT s.subject_id,COALESCE(SUM(st.result!='unanswered'),0),"
                "COALESCE(SUM(st.result='correct'),0),COALESCE(SUM(st.result='wrong'),0) "
                "FROM practice_item_settlements st JOIN practice_sessions s ON s.id=st.session_id "
                "WHERE s.status IN ('in_progress','paused') AND s.settle_mode='immediate' GROUP BY s.subject_id"
            ).fetchall()
            live_by_subject = {r[0]: r[1:] for r in live_subjects}
            subjects = [tuple(list(s[:2]) + [s[2] + live_by_subject.get(s[0], (0, 0, 0))[0],
                                              s[3] + live_by_subject.get(s[0], (0, 0, 0))[1],
                                              s[4] + live_by_subject.get(s[0], (0, 0, 0))[2]]) for s in subjects]
            subj_dtos = []
            for s in subjects:
                a, c = s[2], s[3]
                subj_dtos.append({
                    "subject_id": s[0],
                    "subject_name": s[1],
                    "answered_count": a,
                    "correct_count": c,
                    "wrong_count": s[4],
                    "accuracy": ratio(c, a),
                    "topics": [],
                })
            return ok({
                "overview": overview,
                # 错题回顾进度：今日任务卡显示"已回顾 x / y 题"，全部标记完即回顾任务完成。
                "wrong_recall": recall_progress(conn),
                "active_session": ({
                    "session_id": active_session[0], "question_set_id": active_session[1],
                    "question_set_title": active_session[2] or "未命名练习",
                    "answered_count": active_session[3] or 0, "item_count": active_session[4] or 0,
                    "elapsed_seconds": active_session[5] or 0, "status": active_session[6],
                } if active_session else None),
                "records": [self._record_dto(r) for r in records],
                "subjects": subj_dtos,
                # 考点明细不在这里返回：前端考点图读 /progress，
                # 曾经附带的 2000 条 topic_history 只被当成"有没有数据"用，白占一半流量。
            })


class RecordsMixin:
    def _record_dto(self, r):
        return {
            "session_id": r[0],
            "question_set_title": r[1],
            "subject_id": r[2],
            "subject_name": r[3],
            "started_at": r[4],
            "submitted_at": r[5] or "",
            "elapsed_seconds": r[6],
            "answered_count": r[7],
            "correct_count": r[8],
            "wrong_count": r[9],
            "unanswered_count": r[10],
            "difficulty": r[11],
            "printed_at": r[12],
            "printed": bool(r[12]),
            # 'wrong_book' 表示错题练习产生的记录：记录页据此归进「错题」Tab。
            "kind": r[13] or "",
        }

    def _records(self, query):
        subject_id = query.get("subject_id", [None])[0]
        try:
            limit = int(query.get("limit", [200])[0])
            offset = int(query.get("offset", [0])[0])
        except (TypeError, ValueError):
            return fail(400, "分页参数必须是整数")
        # 上限 1000：前端记录页按 limit=500 一次拉取，留一倍余量；超出直接 400，不再静默截断。
        if not 1 <= limit <= 1000 or offset < 0:
            return fail(400, "分页参数超出范围")
        with with_db() as conn:
            # 答题记录列表只展示保留的会话；归档记录（生成题时代）数据仍在，
            # 仅从列表隐藏，其统计照常进仪表盘的 subject/daily 口径。
            select = _record_select(conn)
            if select is _LEGACY_RECORD_SELECT:
                where = "WHERE s.status='submitted' AND s.archived_at IS NULL AND (?1 IS NULL OR s.subject_id=?1) "
            else:
                where = "WHERE (s.status='submitted' OR (s.status IN ('in_progress','paused') AND s.settle_mode='immediate' " \
                        "AND EXISTS (SELECT 1 FROM practice_item_settlements st WHERE st.session_id=s.id))) " \
                        "AND (s.status<>'submitted' OR s.archived_at IS NULL) AND (?1 IS NULL OR s.subject_id=?1) "
            rows = conn.execute(
                select + where + "ORDER BY s.submitted_at DESC LIMIT ?2 OFFSET ?3",
                (subject_id, limit, offset)
            ).fetchall()
            return ok({"records": [self._record_dto(r) for r in rows]})

    def _record_printed(self, session_id):
        """Mark that printing was triggered; idempotent and preserves the first trigger time."""
        with with_db() as conn:
            cur = conn.execute(
                "UPDATE practice_sessions SET printed_at=COALESCE(printed_at,?) "
                "WHERE id=? AND status='submitted'",
                (now_ts(), session_id),
            )
            if cur.rowcount == 0:
                exists = conn.execute(
                    "SELECT 1 FROM practice_sessions WHERE id=? AND status='submitted'", (session_id,)
                ).fetchone()
                if not exists:
                    return fail(404, "已完成练习记录不存在")
            conn.commit()
            row = conn.execute(_record_select(conn) + "WHERE s.id=? AND s.status='submitted'", (session_id,)).fetchone()
            return ok({"record": self._record_dto(row)})

    def _record_detail(self, session_id):
        with with_db() as conn:
            row = conn.execute(
                _record_select(conn) + "WHERE s.id=? AND s.status='submitted'",
                (session_id,)
            ).fetchone()
            if not row:
                return fail(404, "已完成练习记录不存在")
            topic_names = {
                r[0]: r[1]
                for r in conn.execute("SELECT id,name FROM topics").fetchall()
            }
            answers = conn.execute(
                "SELECT a.session_item_id,a.question_id,a.question_revision,a.question_snapshot,sd.strokes_json,"
                "i.correct_answer,a.selected_answer,a.result,a.answered_at,i.sort_order,i.topic_id "
                "FROM practice_answers a JOIN practice_session_items i ON i.id=a.session_item_id "
                "LEFT JOIN practice_item_drafts sd ON sd.session_item_id=i.id "
                "WHERE a.session_id=? ORDER BY i.sort_order,i.id",
                (session_id,)
            ).fetchall()
            questions = []
            for a in answers:
                snap = json.loads(a[3])
                opts = snap.get("options", [])
                assets = snap.get("assets", [])
                tid = a[10] or snap.get("topic_id") or ""
                tname = topic_names.get(tid) or snap.get("topic_name") or ""
                questions.append({
                    # 历史草稿与本次会话中的同一题绑定，前端保存时必须用该 ID。
                    "session_item_id": a[0],
                    "id": snap.get("question_id"),
                    "topic": tname or tid,
                    "topic_id": tid,
                    "topic_name": tname,
                    "stem": snap.get("stem", ""),
                    "stem_format": snap.get("stem_format", "plain"),
                    "question_type": snap.get("question_type", ""),
                    "weight": snap.get("weight", 1),
                    "plot_expressions": snap.get("plot_expressions", []),
                    "multi_select_count": snap.get("multi_select_count", 0) if snap.get("question_type") == "multiple_choice" else 0,
                    "options": [{"key": o.get("option_key", ""), "content": o.get("content", ""),
                                 "content_format": o.get("content_format", "plain")} for o in opts],
                    "assets": [{"role": a2.get("role", ""), "option_key": a2.get("option_key"),
                                "path": a2.get("path", ""), "mime": a2.get("mime", ""),
                                "sort_order": a2.get("sort_order", 0), "alt": a2.get("alt", "")}
                               for a2 in assets],
                    "draft": json.loads(a[4]) if a[4] else None,
                    "correct_answer": a[5],
                    "explanation": snap.get("explanation", ""),
                    "explanation_format": snap.get("explanation_format", "plain"),
                    "selected_answer": a[6],
                    "result": a[7],
                })
            return ok({
                "record": {
                    "summary": self._record_dto(row),
                    "questions": questions,
                }
            })


class ProgressMixin:
    def _progress(self):
        # 批量口径：整棵 科目→考点 树一次取回、内存里按科目分组，
        # 与历史「每科目 3 条 SQL」的 N+1 写法逐字段等价（返回结构不变）。
        # 考点视图只算保留会话（科目汇总与 topic_metrics 同口径）。
        with with_db() as conn:
            subjs = conn.execute(
                _SUBJECT_SUMMARY_KEPT_SQL
            ).fetchall()
            topics_by_subject = {}
            for r in conn.execute(_PROGRESS_TOPICS_SQL).fetchall():
                topics_by_subject.setdefault(r[0], []).append(r)
            recent_map = {
                r[0]: (r[1], r[2]) for r in conn.execute(_PROGRESS_RECENT_SQL).fetchall()
            }
            weak_map = {
                r[0]: r[1] for r in conn.execute(
                    "SELECT topic_id,COUNT(*) FROM weak_points GROUP BY topic_id"
                ).fetchall()
            }
            subjects = []
            for s in subjs:
                tdtos = []
                for t in topics_by_subject.get(s[0], []):
                    ta, tc = t[3], t[4]
                    accuracy = ratio(tc, ta)
                    recent_count, recent_correct = recent_map.get(t[1], (0, 0))
                    recent_accuracy = ratio(recent_correct, recent_count)
                    weak_count = weak_map.get(t[1], 0)
                    if ta == 0:
                        mastery = "not_started"
                    elif weak_count or (recent_count >= 40 and recent_accuracy < 0.90):
                        mastery = "needs_review"
                    elif ta >= 80 and recent_count >= 80 and recent_accuracy >= 0.90:
                        mastery = "mastered"
                    elif ta >= 40 and recent_count >= 40 and recent_accuracy >= 0.90:
                        mastery = "familiar"
                    else:
                        mastery = "learning"
                    tdtos.append({
                        "topic_id": t[1], "topic_name": t[2],
                        "answered_count": ta, "correct_count": tc,
                        "wrong_count": t[5], "accuracy": accuracy,
                        "recent_answered_count": recent_count,
                        "recent_accuracy": recent_accuracy, "weak_count": weak_count,
                        "mastery_level": mastery,
                    })
                a, c = s[2], s[3]
                subjects.append({
                    "subject_id": s[0], "subject_name": s[1],
                    "answered_count": a, "correct_count": c,
                    "wrong_count": s[4], "accuracy": ratio(c, a),
                    "topics": tdtos,
                })
            return ok({"subjects": subjects})


class WeakPointsMixin:
    def _weak_points(self, subject_id):
        with with_db() as conn:
            sql = (
                "SELECT w.subject_id,w.topic_id,w.tag,w.wrong_count,w.correct_streak,"
                "w.last_wrong_at,w.sample_question_ids,t.name AS topic_name,s.name AS subject_name "
                "FROM weak_points w "
                "JOIN topics t ON t.id=w.topic_id "
                "JOIN subjects s ON s.id=w.subject_id "
            )
            if subject_id:
                rows = conn.execute(
                    sql + "WHERE w.subject_id=? ORDER BY w.last_wrong_at DESC",
                    (subject_id,),
                ).fetchall()
            else:
                rows = conn.execute(sql + "ORDER BY w.last_wrong_at DESC").fetchall()
            summary_map = {}
            items = []
            for w in rows:
                sid = w["subject_id"]
                sname = w["subject_name"]
                if sid not in summary_map:
                    summary_map[sid] = {
                        "subject_id": sid,
                        "subject_name": sname,
                        "count": 0,
                    }
                summary_map[sid]["count"] += 1
                samples = w["sample_question_ids"]
                if isinstance(samples, str):
                    try:
                        samples = json.loads(samples)
                    except Exception:
                        samples = []
                items.append({
                    "topic_id": w["topic_id"],
                    "topic_name": w["topic_name"],
                    "subject_id": sid,
                    "subject_name": sname,
                    "tag": w["tag"],
                    "wrong_count": w["wrong_count"],
                    "correct_streak": w["correct_streak"],
                    "last_wrong_at": w["last_wrong_at"],
                    "sample_question_ids": samples or [],
                })
            return ok({
                "summary": list(summary_map.values()),
                "items": items,
            })


# /progress 的两条批量取数：全部考点指标 / 每考点最近 80 次作答。
# ROW_NUMBER 按 topic 分区，与逐科目 IN(...) 过滤的旧写法结果一致（跨科目互不影响）。
_PROGRESS_TOPICS_SQL = (
    "SELECT t.subject_id,t.id,t.name,COALESCE(m.answered_count,0),"
    "COALESCE(m.correct_count,0),COALESCE(m.wrong_count,0) FROM topics t "
    "LEFT JOIN topic_metrics m ON m.topic_id=t.id "
    "WHERE t.id NOT LIKE 'unified-slot-%' "
    "ORDER BY t.subject_id,t.sort_order,t.name"
)

_PROGRESS_RECENT_SQL = (
    "WITH ranked AS (SELECT i.topic_id,a.result,"
    "ROW_NUMBER() OVER (PARTITION BY i.topic_id ORDER BY a.answered_at DESC,a.id DESC) rn "
    "FROM practice_answers a JOIN practice_session_items i ON i.id=a.session_item_id "
    "WHERE i.topic_id IS NOT NULL AND a.result!='unanswered') "
    "SELECT topic_id,COUNT(*),COALESCE(SUM(result='correct'),0) FROM ranked "
    "WHERE rn<=80 GROUP BY topic_id"
)

# Shared subject roll-up used by dashboard and progress.
# 仪表盘科目卡是「统计」→ 全量（含归档）；学习进度是「考点」→ 只算保留会话，
# 见 _SUBJECT_SUMMARY_KEPT_SQL。两份口径有意不同，不要互相替换。
_SUBJECT_SUMMARY_SQL = (
    "SELECT sub.id,sub.name,COALESCE(SUM(ps.answered_count),0),"
    "COALESCE(SUM(ps.correct_count),0),COALESCE(SUM(ps.wrong_count),0) "
    "FROM subjects sub LEFT JOIN practice_sessions ps ON ps.subject_id=sub.id "
    "AND ps.status='submitted' GROUP BY sub.id ORDER BY sub.sort_order,sub.name"
)

# 学习进度页（考点视图）的科目汇总：只统计保留的提交会话。
_SUBJECT_SUMMARY_KEPT_SQL = (
    "SELECT sub.id,sub.name,COALESCE(SUM(ps.answered_count),0),"
    "COALESCE(SUM(ps.correct_count),0),COALESCE(SUM(ps.wrong_count),0) "
    "FROM subjects sub LEFT JOIN practice_sessions ps ON ps.subject_id=sub.id "
    "AND ps.status='submitted' AND ps.archived_at IS NULL "
    "GROUP BY sub.id ORDER BY sub.sort_order,sub.name"
)
