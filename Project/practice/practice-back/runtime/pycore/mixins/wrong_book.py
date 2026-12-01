"""错题本（wrong book）：真题 / 时政 / 模拟卷错题的回忆与练习。

错题本只统计「整卷导入」来源的错题（question_sets.source ∈
true_exam_import / current_affairs_import / ai_special_import），AI 出题生成的题集一律不进本。
成员资格在两个时点判定：

- 新交卷：交卷事务里调用 :meth:`WrongBookMixin._wrong_book_apply`，
  此时题集通常还在，按 source 判定；题集已删则退回标题规则兜底。
- 历史回填：:func:`backfill` 在 schema 迁移里跑一次，规则同上。

成员落库在 wrong_book 表（题面快照随条目保存，删记录不丢题面）；
「划掉」= resolved_at 落时间戳，只由错题练习交卷答对触发。
"""
from collections import Counter

from ..util import fail, json_body, json_encode, json_loads, new_id, now_ts, ok, with_db

# 错题本只认整卷导入来源与专项精编：真题与模拟卷共用 true_exam_import，
# 时政月度卷用 current_affairs_import，用户指定考点的专项精编 10 题用
# ai_special_import。ai_generated / manual / restored 一律不算。
WB_SOURCES = frozenset({"true_exam_import", "current_affairs_import", "ai_special_import"})


# 题集已被删除（sessions.question_set_id 被 ON DELETE SET NULL 置空）时的兜底判定：
# 只认整卷导入的既有命名——真题（…·YYYY年真题）、模拟卷（…·模拟预测N）、
# 时政月度（时政·YYYY年M月）。AI 出题的「·第N套 / ·练习 / AI时间戳」都落不进来。
def title_eligible(title):
    t = (title or "").strip()
    return ("真题" in t) or ("模拟预测" in t) or t.startswith("时政·")


def _session_eligible(conn, kind, set_id, title):
    """一个会话的错题是否进错题本；kind=wrong_book 的会话按构造必然属于。"""
    if kind == "wrong_book":
        return True
    if set_id:
        row = conn.execute("SELECT source FROM question_sets WHERE id=?", (set_id,)).fetchone()
        if row:
            return row[0] in WB_SOURCES
    return title_eligible(title)


def backfill(conn):
    """一次性回填历史错题（幂等：已在 wrong_book 里的题不再碰，保住已划掉状态）。

    按交卷时间升序折叠：每题最早一次合格错题记 first_wrong_at，之后每次刷新
    last_* 与题面快照（回忆展示「最近一次怎么错的」）。
    """
    rows = conn.execute(
        "SELECT pa.question_id,pa.question_snapshot,pa.selected_answer,"
        "COALESCE(si.correct_answer,''),ps.submitted_at,ps.id,ps.question_set_title,"
        "ps.question_set_id,ps.kind,qs.source,si.sort_order "
        "FROM practice_answers pa "
        "JOIN practice_sessions ps ON ps.id=pa.session_id AND ps.status='submitted' "
        "LEFT JOIN question_sets qs ON qs.id=ps.question_set_id "
        "LEFT JOIN practice_session_items si ON si.id=pa.session_item_id "
        "WHERE pa.result='wrong' AND pa.question_id IS NOT NULL "
        "AND pa.question_id NOT IN (SELECT question_id FROM wrong_book) "
        "ORDER BY COALESCE(ps.submitted_at,''),COALESCE(pa.answered_at,''),pa.id"
    ).fetchall()
    for r in rows:
        qid, snap, selected, correct, submitted_at, sid, title, set_id, kind, source, sort_order = (
            r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8], r[9], r[10],
        )
        if kind == "wrong_book":
            eligible = True
        elif set_id:
            eligible = source in WB_SOURCES
        else:
            eligible = title_eligible(title)
        if not eligible:
            continue
        stamp = submitted_at or now_ts()
        number = (sort_order + 1) if sort_order is not None else None
        if conn.execute("SELECT 1 FROM wrong_book WHERE question_id=?", (qid,)).fetchone():
            conn.execute(
                "UPDATE wrong_book SET last_wrong_at=?,last_session_id=?,set_title=?,"
                "question_number=?,snapshot=?,selected_answer=?,correct_answer=? WHERE question_id=?",
                (stamp, sid, title, number, snap, selected, correct, qid),
            )
        else:
            conn.execute(
                "INSERT INTO wrong_book(question_id,first_wrong_at,last_wrong_at,last_session_id,"
                "set_title,question_number,snapshot,selected_answer,correct_answer) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (qid, stamp, stamp, sid, title, number, snap, selected, correct),
            )


def recall_progress(conn):
    """错题回忆进度：错题本里未划掉的题有多少、其中已标记回顾的有多少。

    标记状态有两处来源，取并集：wrong_book.recall_reviewed_at（逐题落库）
    和 wrong_recall_state.reviewed_ids（回忆页的已读名单）。只用其中一处会
    漏计——名单里可能有从未落时间戳的 id。口径与回忆页一致：按题目 id 计数，
    不按名单长度（名单里混着不属于当前错题本的残留 id）。
    """
    rows = conn.execute(
        "SELECT w.question_id,w.recall_reviewed_at FROM wrong_book w JOIN questions q "
        "ON q.id=w.question_id AND q.deleted_at IS NULL WHERE w.resolved_at IS NULL"
    ).fetchall()
    state = None
    if conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='wrong_recall_state'"
    ).fetchone():
        state = conn.execute(
            "SELECT reviewed_ids FROM wrong_recall_state WHERE id=1"
        ).fetchone()
    reviewed = set(json_loads(state[0], []) or []) if state else set()
    total = len(rows)
    marked = sum(1 for qid, stamp in rows if stamp or qid in reviewed)
    return {"total": total, "marked": marked, "unmarked": total - marked,
            "completed": total > 0 and marked >= total}


def _wb_item_dto(row, extra=None):
    """wrong_book 行 → 回忆条目：字段名对齐记录明细，前端复用同一套题面渲染。

    extra = (session_item_id, strokes_json)：错题本是原题的映射，带上原始会话条目 id
    和已存草稿，前端翻页时把草稿写回原题，而不是写进一个假会话。
    """
    snap = json_loads(row[6], {}) or {}
    item_id, draft_json = extra if extra else (None, None)
    qt = snap.get("question_type", "")
    return {
        "question_id": row[0],
        "question_number": row[5],
        "question_set_title": row[4] or "",
        "first_wrong_at": row[1],
        "submitted_at": row[2],
        "session_id": row[3],
        "stem": snap.get("stem", ""),
        "stem_format": snap.get("stem_format", "plain"),
        "question_type": qt,
        "weight": snap.get("weight", 1),
        "plot_expressions": snap.get("plot_expressions", []),
        "multi_select_count": snap.get("multi_select_count", 0) if qt == "multiple_choice" else 0,
        "options": [{"key": o.get("option_key", ""), "content": o.get("content", ""),
                     "content_format": o.get("content_format", "plain")}
                    for o in snap.get("options", [])],
        "assets": [{"role": a.get("role", ""), "option_key": a.get("option_key"),
                    "path": a.get("path", ""), "mime": a.get("mime", ""),
                    "sort_order": a.get("sort_order", 0), "alt": a.get("alt", "")}
                   for a in snap.get("assets", [])],
        "topic_id": snap.get("topic_id", ""),
        "topic_name": snap.get("topic_name", ""),
        "selected_answer": row[7],
        "correct_answer": row[8],
        "explanation": snap.get("explanation", ""),
        "explanation_format": snap.get("explanation_format", "plain"),
        "result": "wrong",
        "recall_reviewed_at": row[9] or None,
        "session_item_id": item_id,
        "draft": json_loads(draft_json) if draft_json else None,
    }


class WrongBookMixin:
    # ---- 读：错题本条目 + 进行中的错题练习状态 ---------------------------
    def _wrong_book(self, query):
        try:
            limit = min(max(int(query.get("limit", [200])[0]), 1), 500)
        except (TypeError, ValueError):
            return fail(400, "limit 必须是整数", error_code="INVALID_LIMIT")
        with with_db() as conn:
            total = conn.execute(
                "SELECT COUNT(*) FROM wrong_book w JOIN questions q "
                "ON q.id=w.question_id AND q.deleted_at IS NULL WHERE w.resolved_at IS NULL"
            ).fetchone()[0]
            rows = conn.execute(
                "SELECT w.question_id,w.first_wrong_at,w.last_wrong_at,w.last_session_id,"
                "w.set_title,w.question_number,w.snapshot,w.selected_answer,w.correct_answer,w.recall_reviewed_at "
                "FROM wrong_book w JOIN questions q ON q.id=w.question_id AND q.deleted_at IS NULL "
                "WHERE w.resolved_at IS NULL ORDER BY w.last_wrong_at DESC,w.question_id LIMIT ?",
                (limit,),
            ).fetchall()
            # 错题本是原题的映射：一次批量取回每题在原会话里的条目 id 和已存草稿，
            # 前端翻页保存草稿要写回这两个身份，缺一不可。
            extras = {}
            pairs = [(r[3], r[0]) for r in rows if r[3]]
            if pairs:
                ph = ",".join("(?,?)" for _ in pairs)
                flat = [v for p in pairs for v in p]
                for sid, qid, iid, draft_json in conn.execute(
                    "SELECT i.session_id,i.question_id,i.id,d.strokes_json "
                    "FROM practice_session_items i "
                    "LEFT JOIN practice_item_drafts d ON d.session_item_id=i.id "
                    f"WHERE (i.session_id,i.question_id) IN ({ph})", flat,
                ):
                    extras[(sid, qid)] = (iid, draft_json)
            open_row = conn.execute(
                "SELECT id,status,elapsed_seconds,item_count FROM practice_sessions "
                "WHERE kind='wrong_book' AND status IN ('in_progress','paused') "
                "ORDER BY started_at DESC LIMIT 1"
            ).fetchone()
            open_session = None
            if open_row:
                # 题数与回忆同源是硬要求：进行中会话是错题本的快照，新错题入本后它会落后，
                # 所以已答数只数「会话里且仍在错题本、题未删」的题——两行进度才对得上。
                # 只读联查，不在 GET 里写库；进入练习时由 POST /wrong-book/practice 双向补齐。
                answered = conn.execute(
                    "SELECT COUNT(*) FROM practice_answer_drafts d "
                    "JOIN practice_session_items i ON i.id=d.session_item_id "
                    "JOIN wrong_book w ON w.question_id=i.question_id AND w.resolved_at IS NULL "
                    "JOIN questions q ON q.id=w.question_id AND q.deleted_at IS NULL "
                    "WHERE d.session_id=? AND d.selected_answer IS NOT NULL AND d.selected_answer<>''",
                    (open_row[0],),
                ).fetchone()[0]
                open_session = {
                    "session_id": open_row[0], "status": open_row[1],
                    "elapsed_seconds": open_row[2] or 0, "item_count": open_row[3] or 0,
                    "answered_count": answered,
                }
            # 回顾进度（已标记/总数）：记录页把错题回忆与错题练习并排放在一个容器里，
            # 两行各显示自己的进度，不再重复报同一道题数。必须在 with_db 块内取，连接出了块就关了。
            recall = recall_progress(conn)
        return ok({"wrong_book": {
            "count": total,
            "items": [_wb_item_dto(r, extras.get((r[3], r[0]))) for r in rows],
            "open_session": open_session,
            "recall": recall,
        }})

    # ---- 写：开始 / 继续错题练习 ----------------------------------------
    def _start_wrong_book(self):
        # 结算模式与普通练习同一口径：'immediate' = 翻过一道题就地判分落库。
        # 请求体读不到时按默认口径走（单测直调 handler，没有 HTTP 正文）。
        try:
            body = json_body(self)
        except (ValueError, AttributeError, TypeError):
            body = {}
        settle_mode = "immediate" if body.get("settle_mode") == "immediate" else "deferred"
        with with_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            book = conn.execute(
                "SELECT w.question_id FROM wrong_book w JOIN questions q "
                "ON q.id=w.question_id AND q.deleted_at IS NULL "
                "WHERE w.resolved_at IS NULL ORDER BY w.last_wrong_at DESC,w.question_id"
            ).fetchall()
            if not book:
                conn.rollback()
                return fail(400, "错题本已清空，没有待练习的错题", error_code="WRONG_BOOK_EMPTY")
            book_ids = [r[0] for r in book]

            existing = conn.execute(
                "SELECT id,elapsed_seconds FROM practice_sessions "
                "WHERE kind='wrong_book' AND status IN ('in_progress','paused') "
                "ORDER BY started_at DESC LIMIT 1"
            ).fetchone()
            if existing:
                session_id = existing[0]
                rows = conn.execute(
                    "SELECT id,question_id FROM practice_session_items WHERE session_id=? "
                    "ORDER BY sort_order",
                    (session_id,),
                ).fetchall()
                have = [r[1] for r in rows]
                # 错题本是唯一权威：本里已没有的题（被划掉、被删题）从进行中会话撤下，
                # 草稿与作答随条目一起清（外键未启用的库也显式删，口径一致）。
                # 否则练习题数会一直多于回忆题数，两者对不上。
                stale = [r[0] for r in rows if r[1] not in set(book_ids)]
                if stale:
                    marks = ",".join("?" for _ in stale)
                    conn.execute(f"DELETE FROM practice_answer_drafts WHERE session_item_id IN ({marks})", stale)
                    conn.execute(f"DELETE FROM practice_answers WHERE session_item_id IN ({marks})", stale)
                    conn.execute(f"DELETE FROM practice_item_settlements WHERE session_item_id IN ({marks})", stale)
                    conn.execute(f"DELETE FROM practice_item_drafts WHERE session_item_id IN ({marks})", stale)
                    conn.execute(f"DELETE FROM practice_session_items WHERE id IN ({marks})", stale)
                missing = [qid for qid in book_ids if qid not in set(have)]
                if missing:
                    # 新题序号必须从现有最大 sort_order 续号：删过条目的会话留有号洞
                    # （条目数 < 最大序号），按条目数当序号会撞
                    # UNIQUE(session_id, id) 与 UNIQUE(session_id, sort_order)——2026-10-22 的 500 根因。
                    next_order = conn.execute(
                        "SELECT COALESCE(MAX(sort_order),-1)+1 FROM practice_session_items WHERE session_id=?",
                        (session_id,)).fetchone()[0]
                    used_ids = {r[0] for r in conn.execute(
                        "SELECT id FROM practice_session_items WHERE session_id=?",
                        (session_id,)).fetchall()}
                    while f"{session_id}:{next_order}" in used_ids:
                        next_order += 1
                    questions = self._wrong_book_question_rows(conn, missing, next_order)
                    self._wrong_book_insert_items(conn, session_id, questions, next_order)
                # 题序与回忆同源：回忆列表恒按 last_wrong_at 倒序，而新错题入进行中会话
                # 只会追加到尾部，最新错的那道在练习里反而排最后，两边第一题对不上。
                # 进入练习时按错题本权威顺序重排 sort_order（条目 id 不变，作答与草稿不动；
                # UNIQUE(session_id, sort_order)，先整体平移到高位再回填，同 _sync_session_to_set）。
                conn.execute(
                    "UPDATE practice_session_items SET sort_order=sort_order+1000000 WHERE session_id=?",
                    (session_id,))
                for pos, qid in enumerate(book_ids):
                    conn.execute(
                        "UPDATE practice_session_items SET sort_order=? WHERE session_id=? AND question_id=?",
                        (pos, session_id, qid))
                # 题库图片更新时只刷快照图片，不碰作答与判定；按同步后的现有条目全量刷。
                current = [r[0] for r in conn.execute(
                    "SELECT question_id FROM practice_session_items WHERE session_id=? "
                    "ORDER BY sort_order",
                    (session_id,)).fetchall()]
                self._refresh_session_assets(conn, session_id, current)
                conn.execute(
                    "UPDATE practice_sessions SET item_count="
                    "(SELECT COUNT(*) FROM practice_session_items WHERE session_id=?),"
                    "settle_mode=? WHERE id=?",
                    (session_id, settle_mode, session_id),
                )
                conn.commit()
                return ok({"practice": {
                    "session_id": session_id,
                    "kind": "wrong_book",
                    "elapsed_seconds": existing[1] or 0,
                    "settle_mode": settle_mode,
                    "items": self._practice_items_for_session(conn, session_id),
                }})

            session_id = self._wrong_book_create(conn, book_ids, settle_mode)
            conn.commit()
            return ok({"practice": {
                "session_id": session_id,
                "kind": "wrong_book",
                "elapsed_seconds": 0,
                "settle_mode": settle_mode,
                "items": self._practice_items_for_session(conn, session_id),
            }})

    def _wrong_book_question_rows(self, conn, question_ids, start_order=0):
        """按错题本顺序取回题库现状行（与 /practice-sessions 建会话同一列口径）。

        返回 13 元组，第 11 列是条目序号——_session_snap 的解包需要它。
        """
        if not question_ids:
            return []
        marks = ",".join("?" for _ in question_ids)
        rows = conn.execute(
            "SELECT q.id,q.subject_id,q.topic_id,q.question_type,q.stem,q.stem_format,"
            "q.explanation,q.explanation_format,q.weight,q.revision,q.error_tags,q.plot_expressions "
            f"FROM questions q WHERE q.id IN ({marks}) AND q.deleted_at IS NULL",
            question_ids,
        ).fetchall()
        by_id = {r[0]: r for r in rows}
        ordered = []
        for qid in question_ids:
            r = by_id.get(qid)
            if r:
                ordered.append((r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7],
                                r[8], r[9], start_order + len(ordered), r[10], r[11]))
        return ordered

    def _wrong_book_insert_items(self, conn, session_id, questions, start_order):
        options_by_q, assets_by_q, topic_names = self._wrong_book_materials(conn, questions)
        for offset, q in enumerate(questions):
            opts = options_by_q.get(q[0], [])
            assets = assets_by_q.get(q[0], [])
            correct, snap = self._session_snap(q, opts, assets, topic_names)
            order = start_order + offset
            conn.execute(
                "INSERT INTO practice_session_items(id,session_id,question_id,topic_id,"
                "question_revision,snapshot_schema_version,question_snapshot,correct_answer,sort_order) "
                "VALUES(?,?,?,?,?,2,?,?,?)",
                (f"{session_id}:{order}", session_id, q[0], q[2], q[9],
                 json_encode(snap), correct, order),
            )

    @staticmethod
    def _wrong_book_materials(conn, questions):
        """批取选项 / 图片 / 考点名，避免逐题 N+1。"""
        qids = [q[0] for q in questions]
        if not qids:
            return {}, {}, {}
        marks = ",".join("?" for _ in qids)
        options_by_q, assets_by_q = {}, {}
        for r in conn.execute(
            "SELECT question_id,option_key,content,content_format,is_correct,sort_order "
            f"FROM question_options WHERE question_id IN ({marks}) "
            "ORDER BY question_id,sort_order,option_key", qids,
        ).fetchall():
            options_by_q.setdefault(r[0], []).append(r[1:])
        for r in conn.execute(
            "SELECT question_id,role,option_key,path,mime,sort_order,alt "
            f"FROM question_assets WHERE question_id IN ({marks}) "
            "ORDER BY question_id,role,sort_order", qids,
        ).fetchall():
            assets_by_q.setdefault(r[0], []).append(r[1:])
        topic_ids = [q[2] for q in questions if q[2]]
        topic_names = {}
        if topic_ids:
            tmarks = ",".join("?" for _ in topic_ids)
            topic_names = {r[0]: r[1] for r in conn.execute(
                f"SELECT id,name FROM topics WHERE id IN ({tmarks})", topic_ids,
            ).fetchall()}
        return options_by_q, assets_by_q, topic_names

    def _wrong_book_create(self, conn, question_ids, settle_mode="deferred"):
        questions = self._wrong_book_question_rows(conn, question_ids)
        if not questions:
            raise RuntimeError("错题本没有可练习的题")
        # 混科目的错题练习取题量最多的科目作会话归属，记录页的科目药丸才不空。
        subject_id = Counter(q[1] for q in questions).most_common(1)[0][0]
        session_id = new_id("session")
        conn.execute(
            "INSERT INTO practice_sessions(id,question_set_id,subject_id,status,started_at,"
            "item_count,question_set_title,kind,settle_mode) VALUES(?,?,?,'in_progress',?,?,?,'wrong_book',?)",
            (session_id, None, subject_id, now_ts(), len(questions), "错题练习", settle_mode),
        )
        self._wrong_book_insert_items(conn, session_id, questions, 0)
        return session_id

    # ---- 交卷挂钩：成员入库 + 错题练习答对划掉 ---------------------------
    def _wrong_book_apply(self, conn, kind, set_id, title, stamp, session_id, wrongs, corrects):
        """wrongs: [(qid, snap_raw, selected, correct, number)]；corrects: [qid]。

        只有错题练习（kind=wrong_book）的答对才划掉；普通练习答对不改错题本。
        再次答错会把已划掉的题重新请回错题本（清掉 resolved_at）。
        """
        if not wrongs and not (kind == "wrong_book" and corrects):
            return
        eligible = _session_eligible(conn, kind, set_id, title)
        if eligible:
            for qid, snap_raw, selected, correct, number in wrongs:
                if not qid:
                    continue
                # 错题练习里再答错：只刷新「最近一次怎么错的」，原始来源题集名与题号
                # 保留（回忆行要一直显示这道题是哪套卷的第几题）；普通练习按本次记录写。
                out_title = "" if kind == "wrong_book" else (title or "")
                out_number = None if kind == "wrong_book" else number
                conn.execute(
                    "INSERT INTO wrong_book(question_id,first_wrong_at,last_wrong_at,last_session_id,"
                    "set_title,question_number,snapshot,selected_answer,correct_answer) "
                    "VALUES(?,?,?,?,?,?,?,?,?) "
                    "ON CONFLICT(question_id) DO UPDATE SET "
                    "last_wrong_at=excluded.last_wrong_at,last_session_id=excluded.last_session_id,"
                    "set_title=CASE WHEN excluded.set_title='' THEN wrong_book.set_title "
                    "ELSE excluded.set_title END,"
                    "question_number=COALESCE(excluded.question_number,wrong_book.question_number),"
                    "snapshot=excluded.snapshot,selected_answer=excluded.selected_answer,"
                    "correct_answer=excluded.correct_answer,resolved_at=NULL,resolved_session_id=NULL",
                    (qid, stamp, stamp, session_id, out_title, out_number, snap_raw, selected, correct),
                )
        if kind == "wrong_book":
            for qid in corrects:
                if not qid:
                    continue
                conn.execute(
                    "UPDATE wrong_book SET resolved_at=?,resolved_session_id=? "
                    "WHERE question_id=? AND resolved_at IS NULL",
                    (stamp, session_id, qid),
                )

    # ---- 历史答案修正后的重判同步 ---------------------------------------
    def _wrong_book_reconcile(self, conn, question_id, stamp=None):
        """题库正解 / 作答被修正后，以该题最近一次错题练习交卷结果为准。"""
        if not question_id:
            return
        row = conn.execute(
            "SELECT pa.result,pa.answered_at,ps.submitted_at,ps.id FROM practice_answers pa "
            "JOIN practice_sessions ps ON ps.id=pa.session_id AND ps.status='submitted' "
            "AND ps.kind='wrong_book' WHERE pa.question_id=? "
            "ORDER BY COALESCE(ps.submitted_at,'') DESC,COALESCE(pa.answered_at,'') DESC,pa.id DESC "
            "LIMIT 1",
            (question_id,),
        ).fetchone()
        if not row:
            return
        stamp = stamp or now_ts()
        if row[0] == "correct":
            conn.execute(
                "UPDATE wrong_book SET resolved_at=?,resolved_session_id=? "
                "WHERE question_id=? AND resolved_at IS NULL",
                (stamp, row[3], question_id),
            )
        elif row[0] == "wrong":
            conn.execute(
                "UPDATE wrong_book SET resolved_at=NULL,resolved_session_id=NULL "
                "WHERE question_id=?",
                (question_id,),
            )

    # ---- 记录删除：撤销由该记录产生的「划掉」 ---------------------------
    def _wrong_book_revert_answer(self, conn, session_id, question_id):
        """记录里删掉单题后，只按剩余作答重算这一道题的错题本状态。

        与 :meth:`_wrong_book_revert_session` 的差别是作用面：整条记录删除时其余
        题目的历史不受影响，所以这里不能一把清掉，得把这道题的成员资格、最近一次
        错法、划掉状态按仍存在的历史答案重新推一遍（规则与 backfill 一致）。
        已回顾标记（recall_reviewed_at）保留：题目还在本子里就还读过。
        """
        if not question_id:
            return
        rows = conn.execute(
            "SELECT pa.selected_answer,si.correct_answer,pa.question_snapshot,si.sort_order,"
            "ps.id,ps.question_set_title,ps.question_set_id,ps.kind,"
            "COALESCE(ps.submitted_at,''),COALESCE(pa.answered_at,'') "
            "FROM practice_answers pa "
            "JOIN practice_sessions ps ON ps.id=pa.session_id AND ps.status='submitted' "
            "JOIN practice_session_items si ON si.id=pa.session_item_id "
            "WHERE pa.question_id=? AND pa.result='wrong' "
            "ORDER BY 9,10,pa.id",
            (question_id,),
        ).fetchall()
        eligible = [r for r in rows if _session_eligible(conn, r[7], r[6], r[5])]
        current = conn.execute(
            "SELECT resolved_at,resolved_session_id FROM wrong_book WHERE question_id=?",
            (question_id,),
        ).fetchone()
        if not eligible:
            # 这道题再没有任何一次合格错题：本子里的条目失去依据，整条移除。
            conn.execute("DELETE FROM wrong_book WHERE question_id=?", (question_id,))
            return
        first = eligible[0]
        last = eligible[-1]
        # 最近一次有效错题决定「最近一次怎么错的」；错题练习不覆盖原始来源题集与题号。
        is_wb = last[7] == "wrong_book"
        title = "" if is_wb else (last[5] or "")
        number = None if is_wb else ((last[3] + 1) if last[3] is not None else None)
        if current:
            conn.execute(
                "UPDATE wrong_book SET last_wrong_at=?,last_session_id=?,"
                "set_title=CASE WHEN ?='' THEN set_title ELSE ? END,"
                "question_number=COALESCE(?,question_number),snapshot=?,selected_answer=?,"
                "correct_answer=? WHERE question_id=?",
                (last[8] or now_ts(), last[4], title, title, number,
                 last[2], last[0], last[1], question_id),
            )
        else:
            conn.execute(
                "INSERT INTO wrong_book(question_id,first_wrong_at,last_wrong_at,last_session_id,"
                "set_title,question_number,snapshot,selected_answer,correct_answer) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (question_id, first[8] or now_ts(), last[8] or now_ts(), last[4],
                 title, number, last[2], last[0], last[1]),
            )
        # 划掉状态看最近一次错题练习的判定（与 _wrong_book_reconcile 同一口径）；
        # 一次错题练习都没做过时，若本条目的划掉记录正是刚被删掉的那次，就撤回划掉。
        wb = conn.execute(
            "SELECT pa.result,ps.submitted_at,ps.id FROM practice_answers pa "
            "JOIN practice_sessions ps ON ps.id=pa.session_id AND ps.status='submitted' "
            "AND ps.kind='wrong_book' WHERE pa.question_id=? "
            "ORDER BY COALESCE(ps.submitted_at,'') DESC,COALESCE(pa.answered_at,'') DESC,pa.id DESC "
            "LIMIT 1",
            (question_id,),
        ).fetchone()
        if wb and wb[0] == "correct":
            conn.execute(
                "UPDATE wrong_book SET resolved_at=?,resolved_session_id=? WHERE question_id=?",
                (wb[1] or now_ts(), wb[2], question_id),
            )
        elif wb or (current and current[1] == session_id):
            conn.execute(
                "UPDATE wrong_book SET resolved_at=NULL,resolved_session_id=NULL WHERE question_id=?",
                (question_id,),
            )

    def _wrong_book_revert_session(self, conn, session_id):
        """删记录只撤销划掉（resolved_* 清空），条目本身留在错题本里。"""
        conn.execute(
            "UPDATE wrong_book SET resolved_at=NULL,resolved_session_id=NULL "
            "WHERE resolved_session_id=?",
            (session_id,),
        )

    # ---- 错题回忆状态：读 -----------------------------------------------
    def _wrong_recall_state(self):
        """返回错题回忆的已读题 ID 列表。"""
        with with_db() as conn:
            row = conn.execute(
                "SELECT reviewed_ids FROM wrong_recall_state WHERE id=1"
            ).fetchone()
            reviewed_ids = json_loads(row[0]) if row else []
            return ok({"reviewed_ids": reviewed_ids or []})

    # ---- 错题回忆状态：写 -----------------------------------------------
    def _update_wrong_recall_state(self):
        """合并标记已读的题 ID 列表到错题回忆状态。"""
        try:
            body = json_body(self)
        except ValueError as e:
            return fail(400, str(e))
        with with_db() as conn:
            # 获取当前已读集合
            row = conn.execute(
                "SELECT reviewed_ids FROM wrong_recall_state WHERE id=1"
            ).fetchone()
            current_reviewed = set(json_loads(row[0]) if row else "[]") or set()

            # 合并新标记（如提供）
            mark_read = body.get("mark_read") or []
            if isinstance(mark_read, list):
                current_reviewed.update(mark_read)

            # 写入题目的 recall_reviewed_at
            stamp = now_ts()
            for qid in mark_read:
                conn.execute(
                    "UPDATE wrong_book SET recall_reviewed_at=? "
                    "WHERE question_id=? AND recall_reviewed_at IS NULL",
                    (stamp, qid),
                )

            # 保存状态（recall_index 列保留但不再更新，前端改用"第一条未标记"逻辑）
            reviewed_json = json_encode(list(current_reviewed))
            conn.execute(
                "INSERT OR REPLACE INTO wrong_recall_state(id,recall_index,reviewed_ids) VALUES(1,0,?)",
                (reviewed_json,),
            )
            conn.commit()
        return ok({"reviewed_ids": list(current_reviewed)})

    # ---- 删除单道错题：错题本 + 进行中错题练习会话同步删除 ----------------
    def _delete_wrong_book_item(self, question_id):
        """从错题本和进行中的错题练习会话里同步删除指定题目。"""
        if not question_id:
            return fail(400, "question_id 不能为空", error_code="INVALID_QUESTION_ID")
        with with_db() as conn:
            # 验证题目存在于错题本
            exists = conn.execute(
                "SELECT 1 FROM wrong_book WHERE question_id=? AND resolved_at IS NULL",
                (question_id,),
            ).fetchone()
            if not exists:
                return fail(404, "该题不在错题本中或已被划掉", error_code="NOT_IN_WRONG_BOOK")

            # 同步删除进行中错题练习会话里的该题
            open_session = conn.execute(
                "SELECT id FROM practice_sessions "
                "WHERE kind='wrong_book' AND status IN ('in_progress','paused') "
                "ORDER BY started_at DESC LIMIT 1"
            ).fetchone()
            if open_session:
                session_id = open_session[0]
                # 删除会话条目
                conn.execute(
                    "DELETE FROM practice_session_items WHERE session_id=? AND question_id=?",
                    (session_id, question_id),
                )
                # 更新会话题量
                conn.execute(
                    "UPDATE practice_sessions SET item_count="
                    "(SELECT COUNT(*) FROM practice_session_items WHERE session_id=?) "
                    "WHERE id=?",
                    (session_id, session_id),
                )

            # 从错题本删除该题
            conn.execute(
                "DELETE FROM wrong_book WHERE question_id=?",
                (question_id,),
            )

            # 同时清理回忆状态里的标记
            row = conn.execute(
                "SELECT reviewed_ids FROM wrong_recall_state WHERE id=1"
            ).fetchone()
            if row:
                reviewed = json_loads(row[0], []) or []
                if question_id in reviewed:
                    reviewed.remove(question_id)
                    conn.execute(
                        "UPDATE wrong_recall_state SET reviewed_ids=? WHERE id=1",
                        (json_encode(reviewed),),
                    )

            conn.commit()
        return ok({"deleted": True, "question_id": question_id})
