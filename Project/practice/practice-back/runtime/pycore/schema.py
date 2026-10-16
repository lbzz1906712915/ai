"""Idempotent runtime schema migrations for practice integrity.

Extracted verbatim from the historical practice_backend.py ``ensure_schema``
(body unchanged aside from using the shared with_db() connection scope and the
shared now_ts() helper).
"""
from .util import now_ts, with_db


def _backfill_session_titles(conn):
    conn.execute(_SESSION_TITLE_BACKFILL_SQL)


# 回填标题的旧写法是「每会话一条 SELECT + 一条 UPDATE」（启动期 N+1，212 会话≈424 条）。
# 现在压成一条 UPDATE：标量子查询取该会话出现次数最多的考点，CASE 复刻原拼接规则
# （有科目名加分科目名、有考点名加分考点名、恒以「练习」结尾）。
# 并列最多考点时与原 LIMIT 1 同扫描序；空子查询经无 FROM 的 SELECT 保证恒有一行。
_SESSION_TITLE_BACKFILL_SQL = (
    "UPDATE practice_sessions SET question_set_title=("
    "SELECT CASE"
    " WHEN sub.name IS NOT NULL AND tp.name IS NOT NULL THEN sub.name||'·'||tp.name||'·练习'"
    " WHEN sub.name IS NOT NULL THEN sub.name||'·练习'"
    " WHEN tp.name IS NOT NULL THEN tp.name||'·练习'"
    " ELSE '练习' END"
    " FROM (SELECT ("
    "SELECT i.topic_id FROM practice_session_items i "
    "WHERE i.session_id=practice_sessions.id AND i.topic_id IS NOT NULL AND i.topic_id!='' "
    "GROUP BY i.topic_id ORDER BY COUNT(*) DESC LIMIT 1"
    ") AS top_topic_id) top"
    " LEFT JOIN subjects sub ON sub.id=practice_sessions.subject_id"
    " LEFT JOIN topics tp ON tp.id=top.top_topic_id"
    ") WHERE question_set_title IS NULL OR question_set_title=''"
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
        if "printed_at" not in cols:
            conn.execute("ALTER TABLE practice_sessions ADD COLUMN printed_at TEXT")
        question_cols = {r[1] for r in conn.execute("PRAGMA table_info(questions)")}
        if "plot_expressions" not in question_cols:
            conn.execute(
                "ALTER TABLE questions ADD COLUMN plot_expressions TEXT NOT NULL DEFAULT '[]'"
            )
        set_cols = {r[1] for r in conn.execute("PRAGMA table_info(question_sets)")}
        if "difficulty" not in set_cols:
            conn.execute("ALTER TABLE question_sets ADD COLUMN difficulty TEXT")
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
        # One open attempt per set. Clean legacy duplicates above, then enforce
        # the invariant even for write paths outside the start-session endpoint.
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_sessions_one_open_per_set "
            "ON practice_sessions(question_set_id) "
            "WHERE status IN ('in_progress','paused') AND question_set_id IS NOT NULL"
        )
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
            "difficulty TEXT NOT NULL DEFAULT 'medium',"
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
        # Only one durable active generation task may exist per topic (按考点模式)。
        # 联合模式（mode='unified'）走自己的并发控制：subject 维度而不是 topic 维度。
        conn.execute("DROP INDEX IF EXISTS idx_generation_tasks_one_active_per_topic")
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
        # 难度字段是向后兼容的小迁移：旧库不依赖 schema_migrations 版本号也能补齐。
        columns = [r[1] for r in conn.execute("PRAGMA table_info(generation_tasks)").fetchall()]
        if columns and "difficulty" not in columns:
            conn.execute("ALTER TABLE generation_tasks ADD COLUMN difficulty TEXT NOT NULL DEFAULT 'medium'")
        # 「联合套题」模式：跨该科目下所有考点合并出题；topic_id 留空字符串占位
        if columns and "mode" not in columns:
            conn.execute("ALTER TABLE generation_tasks ADD COLUMN mode TEXT NOT NULL DEFAULT 'topic'")
        if columns and "question_count" not in columns:
            conn.execute("ALTER TABLE generation_tasks ADD COLUMN question_count INTEGER")
        # 联合模式的并发控制只约束按考点任务，不影响 topic_id=" 的联合任务
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_generation_tasks_one_active_per_topic "
            "ON generation_tasks(topic_id) "
            "WHERE status IN ('pending','running','cancel_requested') AND mode='topic'"
        )
        if ver < 14:
            # 历史同步客户端遗留表：当前源码（含前端/工具）零引用、库内零行，建表语句也不在
            # 本仓库（无 DDL 可删，只清实体）。一次性迁移（version 记账）：万一哪天有旧客户端
            # 重建它们，不会被每次启动反复对抗。material_nodes 仍有引用，保留。
            for legacy in ("sync_files", "sync_conflicts", "app_metadata", "material_edges"):
                conn.execute(f"DROP TABLE IF EXISTS {legacy}")
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations(version,name,applied_at) VALUES(14,?,?)",
                ("drop_legacy_sync_tables", now_ts()),
            )
        conn.commit()
