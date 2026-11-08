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
        # 错题本（真题/时政/模拟卷错题的回忆与练习）：条目表 + 会话类型标记。
        # 必须建在下面「孤儿开放会话清理」之前：错题练习会话 question_set_id 恒为空，
        # 清理规则要按 kind 把它排除掉，否则每次启动都会把进行中的练习作废。
        # 条目在交卷事务与版本回填里维护，题面快照随条目保存，删记录不丢题面。
        conn.execute(
            "CREATE TABLE IF NOT EXISTS wrong_book ("
            "question_id TEXT PRIMARY KEY,"
            "first_wrong_at TEXT NOT NULL,"
            "last_wrong_at TEXT NOT NULL,"
            "last_session_id TEXT,"
            "set_title TEXT,"
            "question_number INTEGER,"
            "snapshot TEXT NOT NULL DEFAULT '{}',"
            "selected_answer TEXT,"
            "correct_answer TEXT,"
            "resolved_at TEXT,"
            "resolved_session_id TEXT,"
            "recall_reviewed_at TEXT)"
        )
        # 列清单必须在建表之后读：全新库 CREATE 已带该列，建表前读到的是空集，
        # 再跑 ALTER 会报 duplicate column。
        wb_cols = {r[1] for r in conn.execute("PRAGMA table_info(wrong_book)").fetchall()}
        if "recall_reviewed_at" not in wb_cols:
            conn.execute("ALTER TABLE wrong_book ADD COLUMN recall_reviewed_at TEXT")
        # 错题回忆状态表：存储当前位置和已读列表
        conn.execute(
            "CREATE TABLE IF NOT EXISTS wrong_recall_state ("
            "id INTEGER PRIMARY KEY CHECK (id=1),"
            "recall_index INTEGER NOT NULL DEFAULT 0,"
            "reviewed_ids TEXT NOT NULL DEFAULT '[]')"
        )
        # 初始化状态行（如不存在）
        if not conn.execute("SELECT 1 FROM wrong_recall_state WHERE id=1").fetchone():
            conn.execute("INSERT INTO wrong_recall_state(id,recall_index,reviewed_ids) VALUES(1,0,'[]')")
        if "kind" not in cols:
            conn.execute(
                "ALTER TABLE practice_sessions ADD COLUMN kind TEXT NOT NULL DEFAULT ''"
            )
        # 归档标记：非空 = 这条提交记录是「生成题」时代的练习——数据全量保留
        # （题目、记录、仪表盘统计都在），但不出现在答题记录列表，也不进考点统计。
        if "archived_at" not in cols:
            conn.execute(
                "ALTER TABLE practice_sessions ADD COLUMN archived_at TEXT"
            )
        # 结算模式：'deferred' = 交卷时统一结算（老口径）；'immediate' = 翻过这道题
        # 就地判分并落库。列挂在会话上，一套练习从头到尾一个口径。
        if "settle_mode" not in cols:
            conn.execute(
                "ALTER TABLE practice_sessions ADD COLUMN settle_mode TEXT NOT NULL DEFAULT 'deferred'"
            )
        conn.execute(
            "UPDATE practice_sessions AS s SET question_set_title=("
            "SELECT title FROM question_sets qs WHERE qs.id=s.question_set_id"
            ") WHERE (s.question_set_title IS NULL OR s.question_set_title='') "
            "AND s.question_set_id IS NOT NULL"
        )
        _backfill_session_titles(conn)
        # Drop open sessions whose set is gone; keep one open per remaining set.
        # 错题练习会话（kind='wrong_book'）本来就不挂题集，不在此列。
        conn.execute(
            "UPDATE practice_sessions SET status='abandoned' "
            "WHERE status IN ('in_progress','paused') AND ("
            "(question_set_id IS NULL AND kind<>'wrong_book') OR "
            "(question_set_id IS NOT NULL AND question_set_id NOT IN (SELECT id FROM question_sets)))"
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
        # 即时结算台账：翻过一道题就地判分、立刻落库的结果。
        # 单独一张表，不写进 practice_answers：那张表的行是「已交卷记录」的正文，
        # 统计、考点汇总、错题回填都按已交卷口径取它，进行中的判定混进去会把
        # 各处口径搅乱。交卷时这里的判定被并入 practice_answers，行随之清掉。
        conn.execute(
            "CREATE TABLE IF NOT EXISTS practice_item_settlements ("
            "session_item_id TEXT PRIMARY KEY REFERENCES practice_session_items(id) ON DELETE CASCADE,"
            "session_id TEXT NOT NULL REFERENCES practice_sessions(id) ON DELETE CASCADE,"
            "question_id TEXT,"
            "selected_answer TEXT,"
            "result TEXT NOT NULL CHECK(result IN ('correct','wrong','unanswered')),"
            "settled_at TEXT NOT NULL)"
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_settlements_session ON practice_item_settlements(session_id)")
        # 用户设置（偏好）：跨端持久化，不放浏览器本地存储。
        conn.execute(
            "CREATE TABLE IF NOT EXISTS practice_settings ("
            "key TEXT PRIMARY KEY,"
            "value TEXT NOT NULL,"
            "updated_at TEXT NOT NULL)"
        )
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
        if ver < 15:
            # 一次性回填历史错题进错题本（真题/时政/模拟卷口径见 wrong_book.backfill）。
            # 幂等由「题已在 wrong_book 就跳过」保证，重复执行不会复活已划掉的题。
            from .mixins.wrong_book import backfill as _wrong_book_backfill
            _wrong_book_backfill(conn)
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations(version,name,applied_at) VALUES(15,?,?)",
                ("wrong_book", now_ts()),
            )
        if ver < 16:
            # 数据归档（用户口径：最近 5 套已提交练习 = 真题/模拟/时政，其余全是生成题）：
            # 只打归档标记 + 软删题目，任何数据都不物理删除；仪表盘统计仍用全量。
            stamp16 = now_ts()
            # 1) 最近 5 套已提交练习保留，其余提交记录整体归档（含标题像真题的旧生成套）。
            conn.execute(
                "UPDATE practice_sessions SET archived_at=? WHERE status='submitted' "
                "AND id NOT IN (SELECT id FROM practice_sessions WHERE status='submitted' "
                "ORDER BY submitted_at DESC,id DESC LIMIT 5)",
                (stamp16,),
            )
            # 2) 题目归档：不在导入题集、不在保留会话的题 → 软删（deleted_at）。
            #    保留会话的题哪怕同时出现在旧生成套里也保留；错题本条目不豁免
            #    （已归档题的错题本行自然隐藏，数据仍在表里）。
            conn.execute(
                "UPDATE questions SET deleted_at=? WHERE deleted_at IS NULL "
                "AND id NOT IN (SELECT qsi.question_id FROM question_set_items qsi "
                "JOIN question_sets qs ON qs.id=qsi.question_set_id "
                "WHERE qs.source IN ('true_exam_import','current_affairs_import','ai_special_import')) "
                "AND id NOT IN (SELECT DISTINCT si.question_id FROM practice_session_items si "
                "JOIN practice_sessions ps ON ps.id=si.session_id "
                "WHERE ps.status='submitted' AND ps.archived_at IS NULL)",
                (stamp16,),
            )
            # 3) 进行中的会话把刚归档的题清出去（作答/草稿随题一起清，题数对齐）；
            #    已提交记录的题目快照一律不动——记录是数据本体，不删。
            stale = conn.execute(
                "SELECT i.id,i.session_id FROM practice_session_items i "
                "JOIN questions q ON q.id=i.question_id "
                "WHERE q.deleted_at IS NOT NULL AND i.session_id IN "
                "(SELECT id FROM practice_sessions WHERE status IN ('in_progress','paused'))"
            ).fetchall()
            if stale:
                item_ids = [r[0] for r in stale]
                for start in range(0, len(item_ids), 400):
                    chunk = item_ids[start:start + 400]
                    marks = ",".join("?" for _ in chunk)
                    for table in ("practice_answer_drafts", "practice_item_drafts", "practice_item_settlements"):
                        conn.execute(f"DELETE FROM {table} WHERE session_item_id IN ({marks})", chunk)
                    conn.execute(f"DELETE FROM practice_session_items WHERE id IN ({marks})", chunk)
                for sid in sorted({r[1] for r in stale}):
                    conn.execute(
                        "UPDATE practice_sessions SET item_count="
                        "(SELECT COUNT(*) FROM practice_session_items WHERE session_id=?) WHERE id=?",
                        (sid, sid),
                    )
            # 4) 考点统计（topic_metrics / 薄弱点）只按保留会话重算；
            #    subject/daily（仪表盘口径）保持全量，不重建。
            from .mixins.answer_edits import AnswerEditsMixin
            editor = AnswerEditsMixin()
            editor._rebuild_topic_metrics(conn, stamp16)
            editor._rebuild_weak_points(conn)
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations(version,name,applied_at) VALUES(16,?,?)",
                ("archive_generated_keep_recent5", stamp16),
            )
        if ver < 17:
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations(version,name,applied_at) VALUES(17,?,?)",
                ("immediate_settlement", now_ts()),
            )
        if ver < 18:
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations(version,name,applied_at) VALUES(18,?,?)",
                ("practice_settings", now_ts()),
            )
        conn.commit()
