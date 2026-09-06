"""Idempotent runtime schema migrations for practice integrity.

Extracted verbatim from the historical practice_backend.py ``ensure_schema``
(body unchanged aside from using the shared with_db() connection scope and the
shared now_ts() helper).
"""
from .util import now_ts, with_db


def _backfill_session_titles(conn):
    rows = conn.execute(
        "SELECT id, subject_id FROM practice_sessions "
        "WHERE question_set_title IS NULL OR question_set_title=''"
    ).fetchall()
    if not rows:
        return
    subjects = {r[0]: r[1] for r in conn.execute("SELECT id,name FROM subjects")}
    topics = {r[0]: r[1] for r in conn.execute("SELECT id,name FROM topics")}
    for sid, subject_id in rows:
        top = conn.execute(
            "SELECT topic_id, COUNT(*) c FROM practice_session_items "
            "WHERE session_id=? AND topic_id IS NOT NULL AND topic_id!='' "
            "GROUP BY topic_id ORDER BY c DESC LIMIT 1",
            (sid,),
        ).fetchone()
        parts = []
        sname = subjects.get(subject_id or "")
        if sname:
            parts.append(sname)
        if top and top[0] and topics.get(top[0]):
            parts.append(topics[top[0]])
        parts.append("练习")
        title = "·".join(parts)
        conn.execute(
            "UPDATE practice_sessions SET question_set_title=? WHERE id=?",
            (title, sid),
        )


def ensure_schema():
    """Idempotent runtime migrations for practice integrity."""
    with with_db() as conn:
        # 历史库存在已审计的孤儿记录；启动迁移不能因旧数据而失败。
        # 这里只对迁移连接临时兼容，运行时业务连接仍强制开启外键。
        conn.execute("PRAGMA foreign_keys = OFF")
        cols = {r[1] for r in conn.execute("PRAGMA table_info(practice_sessions)")}
        if "question_set_title" not in cols:
            conn.execute(
                "ALTER TABLE practice_sessions ADD COLUMN question_set_title TEXT"
            )
        question_cols = {r[1] for r in conn.execute("PRAGMA table_info(questions)")}
        if "plot_expressions" not in question_cols:
            conn.execute(
                "ALTER TABLE questions ADD COLUMN plot_expressions TEXT NOT NULL DEFAULT '[]'"
            )
        material_cols = {r[1] for r in conn.execute("PRAGMA table_info(materials)")}
        if "category" not in material_cols:
            conn.execute(
                "ALTER TABLE materials ADD COLUMN category TEXT NOT NULL DEFAULT '其他'"
            )
        conn.execute(
            "UPDATE practice_sessions AS s SET question_set_title=("
            "SELECT title FROM question_sets qs WHERE qs.id=s.question_set_id"
            ") WHERE (s.question_set_title IS NULL OR s.question_set_title='') "
            "AND s.question_set_id IS NOT NULL"
        )
        _backfill_session_titles(conn)
        # Drop open sessions whose set is gone; keep one open per remaining set.
        conn.execute(
            "UPDATE practice_sessions SET status='abandoned' "
            "WHERE status IN ('in_progress','paused') AND ("
            "question_set_id IS NULL OR question_set_id NOT IN (SELECT id FROM question_sets))"
        )
        conn.execute(
            "UPDATE practice_sessions SET status='abandoned' WHERE id IN ("
            "SELECT id FROM ("
            "SELECT id, ROW_NUMBER() OVER ("
            "PARTITION BY question_set_id ORDER BY started_at DESC"
            ") AS rn FROM practice_sessions "
            "WHERE status IN ('in_progress','paused') AND question_set_id IS NOT NULL"
            ") WHERE rn > 1)"
        )
        # Session-scoped vector drafts. They are deliberately separate from answers:
        # a draft is saved only when the learner explicitly taps “保存草稿”.
        conn.execute(
            "CREATE TABLE IF NOT EXISTS practice_item_drafts ("
            "session_item_id TEXT PRIMARY KEY REFERENCES practice_session_items(id) ON DELETE CASCADE,"
            "session_id TEXT NOT NULL REFERENCES practice_sessions(id) ON DELETE CASCADE,"
            "strokes_json TEXT NOT NULL DEFAULT '{\"version\":1,\"strokes\":[]}',"
            "updated_at TEXT NOT NULL,"
            "UNIQUE(session_id,session_item_id)"
            ")"
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_item_drafts_session ON practice_item_drafts(session_id)")
        # Query shapes used by the scalable session/record flows.
        conn.execute("CREATE INDEX IF NOT EXISTS idx_set_items_set_order ON question_set_items(question_set_id,sort_order)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_set_status_started ON practice_sessions(question_set_id,status,started_at DESC)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_questions_active_lookup ON questions(subject_id,topic_id,updated_at DESC) WHERE deleted_at IS NULL")
        # 统计表是运行时缓存，只在明确的迁移阶段重建；服务每次启动不再扫描整库。
        # 正常交卷路径会增量维护 subject_metrics/daily_metrics/topic_metrics。
        # AI 出题任务台账：任务状态与各套进度都在后端持久化，前端只轮询。
        conn.execute(
            "CREATE TABLE IF NOT EXISTS generation_tasks ("
            "id TEXT PRIMARY KEY,"
            "subject_id TEXT NOT NULL REFERENCES subjects(id),"
            "topic_id TEXT NOT NULL REFERENCES topics(id),"
            "title_prefix TEXT NOT NULL,"
            "context TEXT NOT NULL DEFAULT '',"
            "set_count INTEGER NOT NULL DEFAULT 1,"
            "allow_overwrite INTEGER NOT NULL DEFAULT 0,"
            "dry_run INTEGER NOT NULL DEFAULT 0,"
            "status TEXT NOT NULL DEFAULT 'pending',"
            "error TEXT,"
            "result TEXT NOT NULL DEFAULT '{}',"
            "created_at TEXT NOT NULL,"
            "updated_at TEXT NOT NULL,"
            "finished_at TEXT"
            ")"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_generation_tasks_created ON generation_tasks(created_at DESC)"
        )
        row = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
        ver = row[0] if row and row[0] is not None else 0
        if ver < 9:
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations(version,name,applied_at) VALUES(9,?,?)",
                ("session_title_and_integrity", now_ts()),
            )
        if ver < 10:
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations(version,name,applied_at) VALUES(10,?,?)",
                ("material_categories", now_ts()),
            )
        if ver < 11:
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations(version,name,applied_at) VALUES(11,?,?)",
                ("question_plot_expressions", now_ts()),
            )
        if ver < 12:
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations(version,name,applied_at) VALUES(12,?,?)",
                ("session_item_drafts_and_query_indexes", now_ts()),
            )
        if ver < 13:
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations(version,name,applied_at) VALUES(13,?,?)",
                ("ai_generation_tasks", now_ts()),
            )
        conn.commit()
