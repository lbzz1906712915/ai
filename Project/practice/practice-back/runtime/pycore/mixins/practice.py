"""Practice-session lifecycle handlers (start / load / answer / draft / submit)."""
from ..util import (
    answer_result, canon_answer, fail, json_encode, json_loads, new_id, now_ts,
    ok, today, with_db,
)
from .dashboard import _record_select


_INCOMPLETE_PRACTICE_SESSIONS_SQL = (
    "SELECT s.id,s.question_set_id,COALESCE(NULLIF(s.question_set_title,''),qs.title),"
    "s.subject_id,sub.name,s.status,s.started_at,s.elapsed_seconds,s.settle_mode,COUNT(i.id),"
    "SUM(CASE WHEN (d.selected_answer IS NOT NULL AND TRIM(d.selected_answer)<>'') "
    "OR st.result IN ('correct','wrong') THEN 1 ELSE 0 END) "
    "FROM practice_sessions s "
    "JOIN practice_session_items i ON i.session_id=s.id "
    "LEFT JOIN practice_answer_drafts d ON d.session_item_id=i.id "
    "LEFT JOIN practice_item_settlements st ON st.session_item_id=i.id "
    "LEFT JOIN question_sets qs ON qs.id=s.question_set_id "
    "LEFT JOIN subjects sub ON sub.id=s.subject_id "
    "WHERE s.status IN ('in_progress','paused') AND s.question_set_id IS NOT NULL "
    "GROUP BY s.id "
    "HAVING SUM(CASE WHEN (d.selected_answer IS NOT NULL AND TRIM(d.selected_answer)<>'') "
    "OR st.result IN ('correct','wrong') THEN 1 ELSE 0 END)>0 "
    "AND SUM(CASE WHEN (d.selected_answer IS NOT NULL AND TRIM(d.selected_answer)<>'') "
    "OR st.result IN ('correct','wrong') THEN 1 ELSE 0 END)<COUNT(i.id) "
    "ORDER BY s.started_at DESC,s.id"
)


def _item_dto(item, snap, selected, draft, settled=None, correct_answer=None, question_id=""):
    """Map a practice_session_items row + parsed snapshot to the API item DTO."""
    qt = snap.get("question_type", "")
    dto = {
        "session_item_id": item[0],
        # 题目在题库里的身份：错题本删除等按 question_id 定位的接口要用。
        "question_id": question_id or "",
        "stem": snap.get("stem", ""),
        "stem_format": snap.get("stem_format", "plain"),
        "question_type": qt,
        "weight": snap.get("weight", 1),
        "plot_expressions": snap.get("plot_expressions", []),
        "multi_select_count": snap.get("multi_select_count", 0) if qt == "multiple_choice" else 0,
        "options": [{"key": o.get("option_key", ""),
                     "content": o.get("content", ""),
                     "content_format": o.get("content_format", "plain")}
                    for o in snap.get("options", [])],
        "assets": [{"role": a.get("role", ""), "option_key": a.get("option_key"),
                    "path": a.get("path", ""), "mime": a.get("mime", ""),
                    "sort_order": a.get("sort_order", 0), "alt": a.get("alt", "")}
                   for a in snap.get("assets", [])],
        "selected_answer": selected,
        "draft": draft,
        # 已结算的对错（即时结算模式翻过这道题后的判定）；未结算为 null。
        "settled_result": settled,
        # 正解常驻下发：答题页的「作答 / 错误作答」需要它来填空（题卡只在揭示/回顾态才画出来）。
        "correct_answer": correct_answer or "",
    }
    if settled in ("wrong", "correct"):
        # 已结算的题（不论对错）：解析一并给出，刷新页面也不会丢。
        dto["explanation"] = snap.get("explanation", "")
        dto["explanation_format"] = snap.get("explanation_format", "plain")
    return dto


class PracticeMixin:
    def _practice_items_for_session(self, conn, session_id):
        items = conn.execute(
            "SELECT i.id,i.question_snapshot,i.sort_order,d.selected_answer,sd.strokes_json,st.result,"
            "i.correct_answer,i.question_id "
            "FROM practice_session_items i LEFT JOIN practice_answer_drafts d "
            "ON d.session_item_id=i.id LEFT JOIN practice_item_drafts sd "
            "ON sd.session_item_id=i.id LEFT JOIN practice_item_settlements st "
            "ON st.session_item_id=i.id WHERE i.session_id=? ORDER BY i.sort_order,i.id",
            (session_id,),
        ).fetchall()
        practice_items = []
        # 题集题号：删除要按「页面上看到的题号」定位，而会话条目里还留着题集外的旧条目，
        # 直接拿下标会错位，所以按题材集顺序现算一份身份→题号的映射。
        set_numbers = {}
        set_row = conn.execute(
            "SELECT question_set_id FROM practice_sessions WHERE id=?", (session_id,)
        ).fetchone()
        if set_row and set_row[0]:
            set_numbers = {
                qid: order + 1 for order, (qid,) in enumerate(conn.execute(
                    "SELECT question_id FROM question_set_items WHERE question_set_id=? "
                    "ORDER BY sort_order,question_id", (set_row[0],)
                ).fetchall())
            }
        for item in items:
            snap = json_loads(item[1], {})
            dto = _item_dto(
                item, snap, item[3],
                json_loads(item[4]) if item[4] else None,
                item[5], item[6], item[7],
            )
            dto["question_set_number"] = set_numbers.get(item[7], 0)
            practice_items.append(dto)
        return practice_items

    def _start_session(self):
        body = self._body()
        now = now_ts()
        qs_id = body.get("question_set_id")
        if not isinstance(qs_id, str) or not qs_id.strip():
            return fail(400, "question_set_id 无效")
        # 结算模式：'immediate' = 翻过这道题就地判分落库；'deferred' = 交卷时统一结算。
        settle_mode = "immediate" if body.get("settle_mode") == "immediate" else "deferred"
        with with_db() as conn:
            # Serialize the read-existing-or-create transition; the unique index in
            # ensure_schema remains the final invariant guard for other writers.
            conn.execute("BEGIN IMMEDIATE")
            qs = conn.execute(
                "SELECT subject_id,title FROM question_sets WHERE id=? AND status='ready'",
                (qs_id,),
            ).fetchone()
            if not qs:
                return fail(400, "题集不存在或尚未就绪")
            subject_id = qs[0]
            qs_title = qs[1] or ""

            questions = conn.execute(
                "SELECT q.id,q.subject_id,q.topic_id,q.question_type,q.stem,q.stem_format,q.explanation,"
                "q.explanation_format,q.weight,q.revision,i.sort_order,q.error_tags,q.plot_expressions "
                "FROM question_set_items i JOIN questions q ON q.id=i.question_id "
                "WHERE i.question_set_id=? AND q.deleted_at IS NULL ORDER BY i.sort_order,q.id",
                (qs_id,)
            ).fetchall()
            if not questions:
                return fail(400, "空题集不能开始练习")

            # Reuse latest open session for this set; abandon older open siblings.
            existing = conn.execute(
                "SELECT id,elapsed_seconds FROM practice_sessions "
                "WHERE question_set_id=? AND status IN ('in_progress','paused') "
                "ORDER BY started_at DESC LIMIT 1",
                (qs_id,),
            ).fetchone()
            if existing:
                session_id = existing[0]
                current_ids = [r[0] for r in conn.execute(
                    "SELECT question_id FROM practice_session_items WHERE session_id=? ORDER BY sort_order",
                    (session_id,),
                )]
                set_ids = [q[0] for q in questions]
                has_attempts = conn.execute(
                    "SELECT (SELECT COUNT(*) FROM practice_answers WHERE session_id=?)"
                    "+(SELECT COUNT(*) FROM practice_answer_drafts WHERE session_id=?)"
                    "+(SELECT COUNT(*) FROM practice_item_drafts WHERE session_id=?)",
                    (session_id, session_id, session_id),
                ).fetchone()[0] > 0
                if current_ids == set_ids or has_attempts:
                    # 题库图片/解析更新时刷新快照，但不触碰答案、草稿或判定记录。
                    self._refresh_session_assets(conn, session_id, set_ids)
                    if current_ids != set_ids:
                        # 题集条目变了（如真题补入多选/系列题）：已有作答痕迹的会话
                        # 只追加新题并按题集顺序重排，作答、草稿与题目绑定一概不动。
                        self._sync_session_to_set(conn, session_id, questions)
                    conn.execute(
                        "UPDATE practice_sessions SET status='abandoned' "
                        "WHERE question_set_id=? AND status IN ('in_progress','paused') AND id!=?",
                        (qs_id, session_id),
                    )
                    # Keep title snapshot even if set is later deleted.
                    conn.execute(
                        "UPDATE practice_sessions SET question_set_title=COALESCE(NULLIF(question_set_title,''),?) "
                        "WHERE id=?",
                        (qs_title, session_id),
                    )
                    # 继续旧会话时按当前开关口径走：一套练习从头到尾一个模式。
                    conn.execute(
                        "UPDATE practice_sessions SET settle_mode=? WHERE id=?",
                        (settle_mode, session_id),
                    )
                    conn.commit()
                    return ok({
                        "practice": {
                            "session_id": session_id,
                            # 会话所属题集：答题页的「删除这道题」按题集题号移除，靠它定位。
                            "question_set_id": qs_id or "",
                            "elapsed_seconds": existing[1] or 0,
                            "settle_mode": settle_mode,
                            "items": self._practice_items_for_session(conn, session_id),
                        }
                    })
                # 没有任何作答痕迹：作废旧会话，按题集现状重建，题号顺序与题集一致。
                conn.execute(
                    "UPDATE practice_sessions SET status='abandoned' "
                    "WHERE question_set_id=? AND status IN ('in_progress','paused')",
                    (qs_id,),
                )

            question_ids = [q[0] for q in questions]
            marks = ",".join("?" for _ in question_ids)
            option_rows = conn.execute(
                "SELECT question_id,option_key,content,content_format,is_correct,sort_order "
                f"FROM question_options WHERE question_id IN ({marks}) "
                "ORDER BY question_id,sort_order,option_key", question_ids
            ).fetchall()
            asset_rows = conn.execute(
                "SELECT question_id,role,option_key,path,mime,sort_order,alt "
                f"FROM question_assets WHERE question_id IN ({marks}) "
                "ORDER BY question_id,role,sort_order", question_ids
            ).fetchall()
            topic_ids = [q[2] for q in questions if q[2]]
            topic_names = {}
            if topic_ids:
                tm = ",".join("?" for _ in topic_ids)
                topic_names = {r[0]: r[1] for r in conn.execute(
                    f"SELECT id,name FROM topics WHERE id IN ({tm})", topic_ids
                ).fetchall()}
            options_by_q = {}
            assets_by_q = {}
            for r in option_rows:
                options_by_q.setdefault(r[0], []).append(r[1:])
            for r in asset_rows:
                assets_by_q.setdefault(r[0], []).append(r[1:])

            session_id = new_id("session")
            conn.execute(
                "INSERT INTO practice_sessions(id,question_set_id,subject_id,status,started_at,"
                "item_count,question_set_title,settle_mode) VALUES(?,?,?,'in_progress',?,?,?,?)",
                (session_id, qs_id, subject_id, now, len(questions), qs_title, settle_mode),
            )
            items = []
            for i, q in enumerate(questions):
                q_id, q_subj_id, t_id, qt, stem, sf, expl, ef, wt, rev, so, et, pe = q
                opts = options_by_q.get(q_id, [])
                assets = assets_by_q.get(q_id, [])
                correct, snap = self._session_snap(q, opts, assets, topic_names)
                item_id = f"{session_id}:{so}"
                conn.execute(
                    "INSERT INTO practice_session_items(id,session_id,question_id,topic_id,"
                    "question_revision,snapshot_schema_version,question_snapshot,correct_answer,sort_order) "
                    "VALUES(?,?,?,?,?,2,?,?,?)",
                    (item_id, session_id, q_id, t_id, rev, json_encode(snap), correct, so)
                )
                items.append({
                    "session_item_id": item_id,
                    "stem": stem,
                    "stem_format": sf,
                    "question_type": qt,
                    "weight": wt,
                    "plot_expressions": json_loads(pe, []),
                    "multi_select_count": snap["multi_select_count"],
                    "options": [{"key": o[0], "content": o[1],
                                 "content_format": o[2]} for o in opts],
                    "assets": [{"role": a[0], "option_key": a[1], "path": a[2],
                                "mime": a[3], "sort_order": a[4], "alt": a[5]} for a in assets],
                    "selected_answer": None,
                    "settled_result": None,
                    # 与续用会话同一口径：题目身份与正解常驻下发，作答辅助键要用。
                    "question_id": q_id,
                    "correct_answer": correct,
                    # 题集题号（1 起）：删除按它定位。
                    "question_set_number": so + 1,
                })
            conn.commit()
            return ok({
                "practice": {
                    "session_id": session_id,
                    "question_set_id": qs_id,
                    "elapsed_seconds": 0,
                    "settle_mode": settle_mode,
                    "items": items,
                }
            })

    def _session_snap(self, q, opts, assets, topic_names):
        """从题库行构建会话题面快照与标准答案；新建会话与追加新题共用同一口径。"""
        q_id, q_subj_id, t_id, qt, stem, sf, expl, ef, wt, rev, so, et, pe = q
        correct = ",".join(o[0] for o in opts if o[3])
        tname = topic_names.get(t_id, "")
        # 多选题在快照里塞 multi_select_count（正解数），供答题页判断「需选几项」；
        # 不会泄露具体哪几项，判分时按正解 set 比较。
        multi_select_count = sum(1 for o in opts if o[3]) if qt == "multiple_choice" else 0
        snap = {
            "schema_version": 2, "question_id": q_id, "subject_id": q_subj_id,
            "topic_id": t_id, "topic_name": tname, "question_type": qt, "weight": wt,
            "stem": stem, "stem_format": sf, "explanation": expl,
            "explanation_format": ef, "revision": rev,
            "multi_select_count": multi_select_count,
            "error_tags": json_loads(et, []),
            "plot_expressions": json_loads(pe, []),
            "options": [{"option_key": o[0], "content": o[1],
                         "content_format": o[2], "sort_order": o[4]} for o in opts],
            "assets": [{"role": a[0], "option_key": a[1], "path": a[2],
                        "mime": a[3], "sort_order": a[4], "alt": a[5]} for a in assets],
        }
        return correct, snap

    def _refresh_session_assets(self, conn, session_id, set_ids):
        """只刷新进行中快照的图片路径，绝不改答案/草稿/判定。"""
        for qid in set_ids:
            row = conn.execute("SELECT id,question_snapshot FROM practice_session_items WHERE session_id=? AND question_id=?", (session_id, qid)).fetchone()
            if not row: continue
            snap = json_loads(row[1], {})
            assets = conn.execute("SELECT role,option_key,path,mime,sort_order,alt FROM question_assets WHERE question_id=? ORDER BY sort_order", (qid,)).fetchall()
            snap["assets"] = [{"role":a[0],"option_key":a[1],"path":a[2],"mime":a[3],"sort_order":a[4],"alt":a[5]} for a in assets]
            conn.execute("UPDATE practice_session_items SET question_snapshot=? WHERE id=?", (json_encode(snap), row[0]))

    def _sync_session_to_set(self, conn, session_id, questions):
        """题集条目变化后同步进行中会话：只追加新题、只改排序，作答与草稿一概不动。
        sort_order 有 UNIQUE(session_id, sort_order)：先整体平移到高位再回填目标位，
        避免换位过程中撞唯一约束。"""
        offset = 1000000
        rows = conn.execute(
            "SELECT id, question_id FROM practice_session_items WHERE session_id=? ORDER BY sort_order",
            (session_id,)).fetchall()
        current_ids = [r[1] for r in rows]
        set_ids = [q[0] for q in questions]
        set_set = set(set_ids)
        conn.execute(
            "UPDATE practice_session_items SET sort_order=sort_order+? WHERE session_id=?",
            (offset, session_id))
        missing = [q for q in questions if q[0] not in set(current_ids)]
        if missing:
            mids = [q[0] for q in missing]
            marks = ",".join("?" for _ in mids)
            option_rows = conn.execute(
                "SELECT question_id,option_key,content,content_format,is_correct,sort_order "
                f"FROM question_options WHERE question_id IN ({marks}) "
                "ORDER BY question_id,sort_order,option_key", mids).fetchall()
            asset_rows = conn.execute(
                "SELECT question_id,role,option_key,path,mime,sort_order,alt "
                f"FROM question_assets WHERE question_id IN ({marks}) "
                "ORDER BY question_id,role,sort_order", mids).fetchall()
            tids = [q[2] for q in missing if q[2]]
            topic_names = {}
            if tids:
                tm = ",".join("?" for _ in tids)
                topic_names = {r[0]: r[1] for r in conn.execute(
                    f"SELECT id,name FROM topics WHERE id IN ({tm})", tids).fetchall()}
            options_by_q = {}
            assets_by_q = {}
            for r in option_rows:
                options_by_q.setdefault(r[0], []).append(r[1:])
            for r in asset_rows:
                assets_by_q.setdefault(r[0], []).append(r[1:])
            for pos, q in enumerate(missing):
                q_id, t_id, rev = q[0], q[2], q[9]
                opts = options_by_q.get(q_id, [])
                assets = assets_by_q.get(q_id, [])
                correct, snap = self._session_snap(q, opts, assets, topic_names)
                conn.execute(
                    "INSERT INTO practice_session_items(id,session_id,question_id,topic_id,"
                    "question_revision,snapshot_schema_version,question_snapshot,correct_answer,sort_order) "
                    "VALUES(?,?,?,?,?,2,?,?,?)",
                    (f"{session_id}:m{set_ids.index(q_id)}:{new_id('session_item')}", session_id, q_id, t_id, rev,
                     json_encode(snap), correct, 2 * offset + pos))
        # 回填：题集内的条目按题集顺序占 0..n-1，题集外的旧条目（如题集收缩）依次排在后面。
        for pos, qid in enumerate(set_ids):
            conn.execute(
                "UPDATE practice_session_items SET sort_order=? WHERE session_id=? AND question_id=?",
                (pos, session_id, qid))
        extra_ids = [r[0] for r in rows if r[1] not in set_set]
        # 题集被重新导入后，旧会话可能残留已不属于当前题集的重复题。
        # 当前题集是唯一权威范围：删除旧会话题及其草稿/作答关联，保证界面题数等于题集题数。
        if extra_ids:
            marks = ",".join("?" for _ in extra_ids)
            conn.execute(f"DELETE FROM practice_answer_drafts WHERE session_item_id IN ({marks})", extra_ids)
            conn.execute(f"DELETE FROM practice_answers WHERE session_item_id IN ({marks})", extra_ids)
            conn.execute(f"DELETE FROM practice_item_settlements WHERE session_item_id IN ({marks})", extra_ids)
            conn.execute(f"DELETE FROM practice_item_drafts WHERE session_item_id IN ({marks})", extra_ids)
            conn.execute(f"DELETE FROM practice_session_items WHERE id IN ({marks})", extra_ids)
        conn.execute(
            "UPDATE practice_sessions SET item_count="
            "(SELECT COUNT(*) FROM practice_session_items WHERE session_id=?) WHERE id=?",
            (session_id, session_id))

    def _incomplete_practice_sessions(self):
        """Return summaries for every open question-set session with partial answers."""
        with with_db() as conn:
            rows = conn.execute(_INCOMPLETE_PRACTICE_SESSIONS_SQL).fetchall()
            sessions = [{
                "session_id": row[0],
                "question_set_id": row[1],
                "question_set_title": row[2] or "未命名练习",
                "subject_id": row[3],
                "subject_name": row[4] or "",
                "status": row[5],
                "started_at": row[6],
                "elapsed_seconds": row[7] or 0,
                "settle_mode": row[8] or "deferred",
                "answered_count": row[10] or 0,
                "item_count": row[9],
                "unanswered_count": row[9] - (row[10] or 0),
            } for row in rows]
            return ok({"sessions": sessions, "count": len(sessions)})

    def _clear_answer(self, session_id, item_id):
        """Clear one answer in an open session without touching the question or pen draft."""
        with with_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            sess = conn.execute(
                "SELECT status,settle_mode FROM practice_sessions WHERE id=?",
                (session_id,),
            ).fetchone()
            if not sess or sess[0] not in ("in_progress", "paused"):
                conn.rollback()
                return fail(404, "进行中的练习会话不存在")
            exists = conn.execute(
                "SELECT 1 FROM practice_session_items WHERE id=? AND session_id=?",
                (item_id, session_id),
            ).fetchone()
            if not exists:
                conn.rollback()
                return fail(404, "该题不属于本次练习")
            conn.execute(
                "DELETE FROM practice_answer_drafts WHERE session_item_id=? AND session_id=?",
                (item_id, session_id),
            )
            conn.execute(
                "DELETE FROM practice_item_settlements WHERE session_item_id=? AND session_id=?",
                (item_id, session_id),
            )
            if sess[1] == "immediate":
                self._refresh_session_counts(conn, session_id)
            conn.commit()
            return ok({
                "cleared": True,
                "session_id": session_id,
                "session_item_id": item_id,
            })

    def _load_session(self, session_id):
        with with_db() as conn:
            sess = conn.execute(
                "SELECT question_set_id,subject_id,status,started_at,elapsed_seconds,kind,settle_mode "
                "FROM practice_sessions WHERE id=?", (session_id,)
            ).fetchone()
            if not sess:
                return fail(404, "练习会话不存在")
            return ok({
                "practice": {
                    "session_id": session_id,
                    # 会话所属题集：答题页的「删除这道题」要按题集题号移除，靠它定位。
                    "question_set_id": sess[0] or "",
                    "elapsed_seconds": sess[4],
                    "kind": sess[5] or "",
                    "settle_mode": sess[6] or "deferred",
                    "items": self._practice_items_for_session(conn, session_id),
                }
            })

    def _settle_item(self, session_id):
        """即时结算：把这道题当场判分并落库（翻过这道题时调用）。

        判定写进 practice_item_settlements，不写 practice_answers：那张表是
        「已交卷记录」的正文，统计与考点汇总都按已交卷口径取它。交卷时这里的
        判定被并入 practice_answers，这张表的行随之清掉。
        """
        body = self._body()
        item_id = body.get("session_item_id")
        if not isinstance(item_id, str) or not item_id.strip():
            return fail(400, "session_item_id 无效")
        with with_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            sess = conn.execute(
                "SELECT status FROM practice_sessions WHERE id=?", (session_id,)
            ).fetchone()
            if not sess or sess[0] not in ("in_progress", "paused"):
                conn.rollback()
                return fail(404, "练习会话不存在或已交卷")
            item = conn.execute(
                "SELECT i.id,i.question_id,i.correct_answer,d.selected_answer,i.question_snapshot "
                "FROM practice_session_items i LEFT JOIN practice_answer_drafts d "
                "ON d.session_item_id=i.id WHERE i.id=? AND i.session_id=?",
                (item_id, session_id),
            ).fetchone()
            if not item:
                conn.rollback()
                return fail(404, "该题不属于本次练习")
            if "selected_answer" in body:
                # 请求体里带了这一项就以它为准（显式 null = 这题没作答）。
                selected = body.get("selected_answer")
            else:
                # 没带就以已存的作答草稿为准。
                selected = item[3]
            if selected is not None:
                selected = str(selected).strip() or None
            result = answer_result(selected, item[2])
            stamp = now_ts()
            if result == "unanswered":
                # 没作答就不留结算行：未答题在交卷时才算未答。
                conn.execute(
                    "DELETE FROM practice_item_settlements WHERE session_item_id=?",
                    (item_id,),
                )
                self._refresh_session_counts(conn, session_id)
                conn.commit()
                return ok({"settlement": {
                    "session_item_id": item_id,
                    "selected_answer": None,
                    "result": "unanswered",
                }})
            conn.execute(
                "INSERT INTO practice_item_settlements(session_item_id,session_id,question_id,"
                "selected_answer,result,settled_at) VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(session_item_id) DO UPDATE SET "
                "selected_answer=excluded.selected_answer,result=excluded.result,"
                "settled_at=excluded.settled_at",
                (item_id, session_id, item[1], selected, result, stamp),
            )
            # 会话的实时计数跟着结算走，交卷时还会按最终答案再算一遍。
            self._refresh_session_counts(conn, session_id)
            conn.commit()
            settlement = {
                "session_item_id": item_id,
                "selected_answer": selected,
                "result": result,
            }
            if result in ("wrong", "correct"):
                # 判完就把正解和解析一并给回去（不论对错）：前端当场标出正确选项、
                # 出解析，这道题就此定案，不再让用户改选。
                snap = json_loads(item[4], {})
                settlement["correct_answer"] = item[2]
                settlement["explanation"] = snap.get("explanation", "")
                settlement["explanation_format"] = snap.get("explanation_format", "plain")
            return ok({"settlement": settlement})

    def _refresh_session_counts(self, conn, session_id):
        """按已结算的题目刷新会话的实时计数（进行中可见）。"""
        row = conn.execute(
            "SELECT COALESCE(SUM(result!='unanswered'),0),COALESCE(SUM(result='correct'),0),"
            "COALESCE(SUM(result='wrong'),0) FROM practice_item_settlements WHERE session_id=?",
            (session_id,),
        ).fetchone()
        conn.execute(
            "UPDATE practice_sessions SET answered_count=?,correct_count=?,wrong_count=? WHERE id=?",
            (row[0], row[1], row[2], session_id),
        )

    def _save_answers(self, session_id):
        """批量保存作答：一次请求写入整批 session_item_id→答案，不再逐题发请求。"""
        body = self._body()
        answers = body.get("answers")
        if not isinstance(answers, list) or not answers:
            return fail(400, "answers 必须是非空数组")
        parsed = []
        for entry in answers:
            if not isinstance(entry, dict):
                return fail(400, "answers 里的每一项都必须是对象")
            item_id = entry.get("session_item_id")
            if not isinstance(item_id, str) or not item_id.strip():
                return fail(400, "session_item_id 无效")
            selected = entry.get("selected_answer")
            if selected is not None and not isinstance(selected, str):
                return fail(400, "selected_answer 必须是字符串或 null")
            if selected is not None:
                selected = selected.strip() or None
            parsed.append((item_id.strip(), selected))
        with with_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            sess = conn.execute(
                "SELECT status FROM practice_sessions WHERE id=?", (session_id,)
            ).fetchone()
            if not sess or sess[0] not in ("in_progress", "paused"):
                conn.rollback()
                return fail(404, "进行中的练习会话不存在")
            ids = [item_id for item_id, _ in parsed]
            marks = ",".join("?" for _ in ids)
            found = {r[0] for r in conn.execute(
                "SELECT id FROM practice_session_items WHERE session_id=? AND id IN (%s)" % marks,
                [session_id] + ids,
            ).fetchall()}
            missing = [item_id for item_id in ids if item_id not in found]
            if missing:
                conn.rollback()
                return fail(404, "以下题目不属于本次练习：" + ", ".join(missing), missing=missing)
            stamp = now_ts()
            for item_id, selected in parsed:
                conn.execute(
                    "INSERT INTO practice_answer_drafts(session_item_id,session_id,selected_answer,updated_at) "
                    "VALUES(?,?,?,?) ON CONFLICT(session_item_id) DO UPDATE SET "
                    "selected_answer=excluded.selected_answer,updated_at=excluded.updated_at",
                    (item_id, session_id, selected, stamp),
                )
            conn.commit()
            return ok({"saved": len(parsed)})

    def _save_draft(self, session_id, item_id):
        body = self._body()
        strokes = body.get("draft")
        if not isinstance(strokes, dict) or not isinstance(strokes.get("strokes"), list):
            return fail(400, "草稿格式无效")
        raw = json_encode(strokes)
        if len(raw.encode("utf-8")) > 512 * 1024:
            return fail(413, "单题草稿超过 512KB，请清理后再保存")
        with with_db() as conn:
            changed = conn.execute(
                "INSERT INTO practice_item_drafts(session_item_id,session_id,strokes_json,updated_at) "
                "SELECT i.id,i.session_id,?3,?4 FROM practice_session_items i JOIN practice_sessions s "
                "ON s.id=i.session_id WHERE i.id=?2 AND i.session_id=?1 AND s.status IN ('in_progress','paused','submitted') "
                "ON CONFLICT(session_item_id) DO UPDATE SET strokes_json=excluded.strokes_json,updated_at=excluded.updated_at",
                (session_id, item_id, raw, now_ts())
            )
            conn.commit()
            if changed.rowcount == 0:
                return fail(404, "练习题目不存在")
            return ok({})

    def _save_practice_state(self, session_id):
        body = self._body()
        status = body.get("status")
        elapsed = body.get("elapsed_seconds")
        if status not in ("in_progress", "paused"):
            return fail(400, "练习状态无效")
        if not isinstance(elapsed, (int, float)) or elapsed < 0:
            return fail(400, "用时无效")
        with with_db() as conn:
            changed = conn.execute(
                "UPDATE practice_sessions SET status=?,elapsed_seconds=? "
                "WHERE id=? AND status IN ('in_progress','paused')",
                (status, int(elapsed), session_id),
            )
            conn.commit()
            if changed.rowcount == 0:
                return fail(404, "练习会话不存在或已交卷")
            return ok({"status": status, "elapsed_seconds": int(elapsed)})

    def _submit_session(self, session_id):
        body = self._body()
        submitted_at = now_ts()
        metric_date = today()
        with with_db() as conn:
            # Claim the session before reading drafts or updating aggregates so two
            # simultaneous submit requests cannot count the same answers twice.
            conn.execute("BEGIN IMMEDIATE")
            sess = conn.execute(
                "SELECT status,kind,question_set_id,question_set_title "
                "FROM practice_sessions WHERE id=?", (session_id,)
            ).fetchone()
            if not sess or sess[0] not in ("in_progress", "paused"):
                return fail(400, "练习会话不存在或已交卷")
            sess_kind = sess[1] or ""
            sess_set_id = sess[2]
            sess_title = sess[3] or ""
            # 记录可见口径（用户 2026-11-24 定）：任何来源交卷都进练习记录，
            # 不再按题集来源/标题归档；archived_at 列保留给历史数据标记用。
            sess_archived = None

            items = conn.execute(
                "SELECT i.id,i.question_id,i.topic_id,i.question_revision,i.question_snapshot,"
                "i.correct_answer,d.selected_answer,i.sort_order "
                "FROM practice_session_items i LEFT JOIN practice_answer_drafts d "
                "ON d.session_item_id=i.id WHERE i.session_id=? ORDER BY i.sort_order,i.id",
                (session_id,)
            ).fetchall()
            if not items:
                return fail(400, "空练习不能交卷")

            supplied = {}
            valid_item_ids = {item[0] for item in items}
            for ans in body.get("answers", []):
                sid = ans.get("session_item_id")
                if sid not in valid_item_ids:
                    continue
                selected = ans.get("selected_answer")
                if selected is not None:
                    selected = str(selected).strip() or None
                # 交卷 payload 只覆盖前端明确提交的题；未提交的题保留已保存草稿。
                if selected:
                    supplied[sid] = selected

            # 提前交卷（答够门槛就能交）只结算已作答的题：先按最终作答算一遍判定，
            # 未答的题不进记录；一题都没答就当场退回，避免落一条空记录。
            graded, skipped_item_ids = [], []
            for item in items:
                iid, qid, tid, rev, snap_raw, correct_ans, draft, sort_order = item
                selected = supplied[iid] if iid in supplied else draft
                result = answer_result(selected, correct_ans)
                if result == "unanswered":
                    skipped_item_ids.append(iid)
                    continue
                graded.append((item, selected, result))
            if not graded:
                return fail(400, "至少作答一道题才能交卷")

            answered = correct = wrong = 0
            answered_question_ids = []
            wb_wrongs, wb_corrects = [], []
            for item, selected, result in graded:
                iid, qid, tid, rev, snap_raw, correct_ans, draft, sort_order = item
                snap = json_loads(snap_raw, {})
                answered += 1
                answered_question_ids.append(qid)
                if result == "correct":
                    correct += 1
                else:
                    wrong += 1
                # 错题本成员与「划掉」都在这条事务里判定（见 wrong_book.py）。
                if result == "wrong":
                    wb_wrongs.append((qid, snap_raw, selected, correct_ans,
                                      (sort_order + 1) if sort_order is not None else None))
                elif sess_kind == "wrong_book":
                    wb_corrects.append(qid)

                aid = f"{session_id}:{iid}"
                conn.execute(
                    "INSERT INTO practice_answers(id,session_id,question_id,question_revision,"
                    "question_snapshot,selected_answer,result,answered_at,session_item_id) "
                    "VALUES(?,?,?,?,?,?,?,?,?)",
                    (aid, session_id, qid, rev, snap_raw, selected, result,
                     submitted_at, iid)
                )
                # 考点统计只算保留会话；归档练习的 subject/daily（仪表盘口径）照常累计。
                if tid and sess_archived is None:
                    c_inc = 1 if result == "correct" else 0
                    w_inc = 1 if result == "wrong" else 0
                    conn.execute(
                        "INSERT INTO topic_metrics(topic_id,answered_count,correct_count,wrong_count,updated_at) "
                        "VALUES(?,?,?,?,?) ON CONFLICT(topic_id) DO UPDATE SET "
                        "answered_count=answered_count+excluded.answered_count,"
                        "correct_count=correct_count+excluded.correct_count,"
                        "wrong_count=wrong_count+excluded.wrong_count,updated_at=excluded.updated_at",
                        (tid, 1, c_inc, w_inc, submitted_at)
                    )
                    error_tags = snap.get("error_tags", [])
                    if error_tags and result == "wrong":
                        for tag in error_tags:
                            wid = f"weak:{tid}:{tag}"
                            conn.execute(
                                "INSERT INTO weak_points(id,subject_id,topic_id,tag,wrong_count,correct_streak,"
                                "last_wrong_at,sample_question_ids,updated_at) VALUES(?,?,?,?,1,0,?,?,?) "
                                "ON CONFLICT(topic_id, tag) DO UPDATE SET wrong_count=wrong_count+1,correct_streak=0,"
                                "last_wrong_at=excluded.last_wrong_at,updated_at=excluded.updated_at",
                                (wid, snap.get("subject_id", ""), tid, tag, submitted_at,
                                 json_encode([qid]), submitted_at)
                            )
                    elif error_tags and result == "correct":
                        for tag in error_tags:
                            row = conn.execute(
                                "SELECT id,correct_streak FROM weak_points WHERE topic_id=? AND tag=?",
                                (tid, tag)
                            ).fetchone()
                            if row:
                                # 连续答对 3 次才视为已纠正，避免一次偶然答对就清除薄弱细点。
                                if row[1] >= 2:
                                    conn.execute("DELETE FROM weak_points WHERE id=?", (row[0],))
                                else:
                                    conn.execute(
                                        "UPDATE weak_points SET correct_streak=correct_streak+1,updated_at=? WHERE id=?",
                                        (submitted_at, row[0])
                                    )

            # 错题本：合格来源的错题入本；错题练习答对的题在这里被划掉。
            self._wrong_book_apply(conn, sess_kind, sess_set_id, sess_title,
                                   submitted_at, session_id, wb_wrongs, wb_corrects)

            # 只归档已作答的题：记录里的总题数就是已答题数，没有未答占位。
            item_total = answered
            unanswered = 0
            subject_row = conn.execute(
                "SELECT subject_id FROM practice_sessions WHERE id=?", (session_id,)
            ).fetchone()
            subject_id = subject_row[0] if subject_row else None

            conn.execute(
                "UPDATE practice_sessions SET status='submitted',submitted_at=?,elapsed_seconds=?,"
                "answered_count=?,correct_count=?,wrong_count=?,item_count=?,unanswered_count=?,"
                "archived_at=? "
                "WHERE id=? AND status IN ('in_progress','paused')",
                (submitted_at, body.get("elapsed_seconds", 0),
                 answered, correct, wrong, item_total, unanswered, sess_archived, session_id)
            )
            conn.execute(
                "INSERT INTO daily_metrics(metric_date,answered_count,correct_count,wrong_count,"
                "session_count,updated_at) VALUES(?,?,?,?,1,?) "
                "ON CONFLICT(metric_date) DO UPDATE SET "
                "answered_count=answered_count+excluded.answered_count,"
                "correct_count=correct_count+excluded.correct_count,"
                "wrong_count=wrong_count+excluded.wrong_count,"
                "session_count=session_count+1,updated_at=excluded.updated_at",
                (metric_date, answered, correct, wrong, submitted_at)
            )
            if subject_id:
                conn.execute(
                    "INSERT INTO subject_metrics(subject_id,answered_count,correct_count,wrong_count,updated_at) "
                    "VALUES(?,?,?,?,?) ON CONFLICT(subject_id) DO UPDATE SET "
                    "answered_count=answered_count+excluded.answered_count,"
                    "correct_count=correct_count+excluded.correct_count,"
                    "wrong_count=wrong_count+excluded.wrong_count,updated_at=excluded.updated_at",
                    (subject_id, answered, correct, wrong, submitted_at)
                )
            conn.execute("DELETE FROM practice_answer_drafts WHERE session_id=?", (session_id,))
            # 即时结算的台账到此为止：最终判定已经写进 practice_answers（记录正文），
            # 留着两份只会让同一道题有两个口径。
            conn.execute("DELETE FROM practice_item_settlements WHERE session_id=?", (session_id,))
            # 未作答的题不进记录、也不留在会话里：记录列表的未答数按会话题目行数算。
            if skipped_item_ids:
                marks = ",".join("?" for _ in skipped_item_ids)
                conn.execute(
                    "DELETE FROM practice_item_drafts WHERE session_item_id IN (%s)" % marks,
                    skipped_item_ids,
                )
                conn.execute(
                    "DELETE FROM practice_session_items WHERE id IN (%s)" % marks,
                    skipped_item_ids,
                )

            # 原题集：已作答的题移出，题集里留下的是还没做的题，下次打开接着做；
            # 整套都做完了才删题集，题库不留空壳。错题练习不挂题集，这里自然跳过。
            set_remaining = None
            if sess_set_id and answered_question_ids:
                has_set = conn.execute(
                    "SELECT 1 FROM question_sets WHERE id=?", (sess_set_id,)
                ).fetchone()
                if has_set:
                    marks = ",".join("?" for _ in answered_question_ids)
                    conn.execute(
                        "DELETE FROM question_set_items WHERE question_set_id=? "
                        "AND question_id IN (%s)" % marks,
                        [sess_set_id] + answered_question_ids,
                    )
                    left_ids = [r[0] for r in conn.execute(
                        "SELECT question_id FROM question_set_items "
                        "WHERE question_set_id=? ORDER BY sort_order,question_id",
                        (sess_set_id,),
                    ).fetchall()]
                    if not left_ids:
                        conn.execute("DELETE FROM question_set_items WHERE question_set_id=?",
                                     (sess_set_id,))
                        conn.execute("DELETE FROM question_sets WHERE id=?", (sess_set_id,))
                        set_remaining = 0
                    else:
                        # 剩余题按原顺序重排题号；先整体抬到高位，避免唯一序号约束冲突。
                        conn.execute(
                            "UPDATE question_set_items SET sort_order=sort_order+1000000 "
                            "WHERE question_set_id=?", (sess_set_id,)
                        )
                        for order, qid in enumerate(left_ids):
                            conn.execute(
                                "UPDATE question_set_items SET sort_order=? "
                                "WHERE question_set_id=? AND question_id=?",
                                (order, sess_set_id, qid)
                            )
                        conn.execute(
                            "UPDATE question_sets SET updated_at=? WHERE id=?",
                            (submitted_at, sess_set_id)
                        )
                        set_remaining = len(left_ids)
            conn.commit()
            return ok({
                "result": {
                    "answered_count": answered,
                    "correct_count": correct,
                    "wrong_count": wrong,
                    "unanswered_count": unanswered,
                },
                "question_set": {
                    "id": sess_set_id,
                    "remaining": set_remaining,
                },
            })

    def _delete_record(self, session_id):
        """只删除已提交的练习记录；还原题集不是删除记录的副作用。"""
        with with_db() as conn:
            row = conn.execute(
                "SELECT status,subject_id,submitted_at FROM practice_sessions WHERE id=?",
                (session_id,),
            ).fetchone()
            if not row:
                return fail(404, "练习记录不存在")
            status, subject_id, submitted_at = row
            if status != "submitted":
                return fail(400, "只有已提交的练习记录可以删除")
            answers = conn.execute(
                "SELECT result FROM practice_answers WHERE session_id=?", (session_id,)
            ).fetchall()
            answered = sum(1 for r in answers if r[0] in ("correct", "wrong"))
            correct = sum(1 for r in answers if r[0] == "correct")
            wrong = sum(1 for r in answers if r[0] == "wrong")
            stamp = now_ts()
            if subject_id:
                conn.execute(
                    "UPDATE subject_metrics SET answered_count=MAX(answered_count-?,0),"
                    "correct_count=MAX(correct_count-?,0),wrong_count=MAX(wrong_count-?,0),updated_at=? WHERE subject_id=?",
                    (answered, correct, wrong, stamp, subject_id),
                )
            conn.execute(
                "UPDATE daily_metrics SET answered_count=MAX(answered_count-?,0),"
                "correct_count=MAX(correct_count-?,0),wrong_count=MAX(wrong_count-?,0),"
                "session_count=MAX(session_count-1,0),updated_at=? WHERE metric_date=date(?)",
                (answered, correct, wrong, stamp, submitted_at or stamp),
            )
            for table in ("practice_item_settlements", "practice_answers", "practice_answer_drafts", "practice_item_drafts", "practice_session_items"):
                conn.execute("DELETE FROM %s WHERE session_id=?" % table, (session_id,))
            # 这条记录若划掉过错题，删除记录等于那次练习没发生：把题请回错题本。
            self._wrong_book_revert_session(conn, session_id)
            conn.execute("DELETE FROM practice_sessions WHERE id=?", (session_id,))
            conn.commit()
            return ok({"deleted": True, "session_id": session_id})

    def _delete_record_question(self, session_id, question_number):
        """从一条已提交记录里删掉第 N 题（题号按记录详情里显示的 1 起顺序）。

        题集不动：交卷时已作答的题就已从题集移出，记录里删题只影响这条历史记录。
        口径与删除整条记录一致——科目/每日/考点统计同步回扣，错题本按剩余历史重算；
        删到最后一题时整条记录一起删除，不留空壳。
        """
        try:
            position = int(question_number)
        except (TypeError, ValueError):
            return fail(400, "question_number 必须是正整数", error_code="INVALID_QUESTION_NUMBER")
        if position < 1:
            return fail(400, "question_number 必须是正整数", error_code="INVALID_QUESTION_NUMBER")

        with with_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            sess = conn.execute(
                "SELECT status,subject_id,submitted_at,archived_at FROM practice_sessions WHERE id=?",
                (session_id,),
            ).fetchone()
            if not sess:
                conn.rollback()
                return fail(404, "练习记录不存在")
            status, subject_id, submitted_at, archived_at = sess
            if status != "submitted":
                conn.rollback()
                return fail(400, "只有已提交的练习记录可以删除题目",
                            error_code="RECORD_NOT_SUBMITTED")

            items = conn.execute(
                "SELECT i.id,i.question_id,i.topic_id,i.sort_order,i.correct_answer,"
                "a.id,a.result,a.selected_answer "
                "FROM practice_session_items i "
                "JOIN practice_answers a ON a.session_item_id=i.id AND a.session_id=i.session_id "
                "WHERE i.session_id=? ORDER BY i.sort_order,i.id",
                (session_id,),
            ).fetchall()
            if position > len(items):
                conn.rollback()
                return fail(404, f"这条记录没有第 {position} 题", error_code="QUESTION_NOT_FOUND")
            item_id, question_id, topic_id, sort_order, correct_answer, answer_id, result, selected = items[position - 1]

            stamp = now_ts()
            # 先删作答（answers.session_item_id 是 RESTRICT），再删会话明细（草稿与结算 CASCADE）。
            conn.execute("DELETE FROM practice_answers WHERE id=?", (answer_id,))
            conn.execute("DELETE FROM practice_session_items WHERE id=?", (item_id,))
            conn.execute("DELETE FROM practice_answer_drafts WHERE session_item_id=?", (item_id,))
            conn.execute("DELETE FROM practice_item_drafts WHERE session_item_id=?", (item_id,))
            conn.execute("DELETE FROM practice_item_settlements WHERE session_item_id=?", (item_id,))

            answered = 1 if result in ("correct", "wrong") else 0
            correct = 1 if result == "correct" else 0
            wrong = 1 if result == "wrong" else 0
            if answered:
                # 未归属科目的会话在 subject_metrics 里是 subject_id IS NULL 那一行，
                # 用 IS 比较才能同时命中具体科目与空归属（与 _rebuild_answer_metrics 同口径）。
                conn.execute(
                    "UPDATE subject_metrics SET answered_count=MAX(answered_count-?,0),"
                    "correct_count=MAX(correct_count-?,0),wrong_count=MAX(wrong_count-?,0),"
                    "updated_at=? WHERE subject_id IS ?",
                    (answered, correct, wrong, stamp, subject_id),
                )
                conn.execute(
                    "UPDATE daily_metrics SET answered_count=MAX(answered_count-?,0),"
                    "correct_count=MAX(correct_count-?,0),wrong_count=MAX(wrong_count-?,0),"
                    "updated_at=? WHERE metric_date=substr(?,1,10)",
                    (answered, correct, wrong, stamp, submitted_at or stamp),
                )
                # 考点口径只算保留会话，与 _rebuild_topic_metrics 的 WHERE 保持一致。
                if topic_id and archived_at is None:
                    conn.execute(
                        "UPDATE topic_metrics SET answered_count=MAX(answered_count-?,0),"
                        "correct_count=MAX(correct_count-?,0),wrong_count=MAX(wrong_count-?,0),"
                        "updated_at=? WHERE topic_id=?",
                        (answered, correct, wrong, stamp, topic_id),
                    )
                # 错题本：这道题若由本次记录进的错题本，按剩余历史重新推一遍。
                self._wrong_book_revert_answer(conn, session_id, question_id)
                # 薄弱点用整卷回放重算（与原库现值逐条一致，等于只摘掉这一题的影响）。
                if topic_id:
                    self._rebuild_weak_points(conn)
            self._rebuild_session_counts(conn, session_id)

            # 剩下的题按原顺序重排 sort_order：题号是「第 N 题」的唯一口径
            # （记录详情的显示序号、打印纸面题号、/answer-edits 的 question_number 都按它），
            # 留空洞会让删掉的题号被后续题目占着，改答案就指错题。
            left_items = conn.execute(
                "SELECT id FROM practice_session_items WHERE session_id=? ORDER BY sort_order,id",
                (session_id,),
            ).fetchall()
            if left_items:
                # 先整体抬到高位，避免 UNIQUE(session_id,sort_order) 中途撞号。
                conn.execute(
                    "UPDATE practice_session_items SET sort_order=sort_order+1000000 WHERE session_id=?",
                    (session_id,),
                )
                for order, row_item in enumerate(left_items):
                    conn.execute(
                        "UPDATE practice_session_items SET sort_order=? WHERE id=?",
                        (order, row_item[0]),
                    )

            left = conn.execute(
                "SELECT COUNT(*) FROM practice_answers WHERE session_id=?", (session_id,)
            ).fetchone()[0]
            conn.commit()
            if left:
                row = conn.execute(
                    _record_select(conn) + "WHERE s.id=? AND s.status='submitted'",
                    (session_id,),
                ).fetchone()
                return ok({"deleted": True, "session_id": session_id,
                           "question_number": position, "record_deleted": False,
                           "remaining": left, "summary": self._record_dto(row)})
            # 最后一题：记录没有内容了，整条删除（统计已按这一题回扣，剩下 0 不用再动）。
            return self._delete_record(session_id)

    def _restore_session_to_unanswered(self, session_id):
        """把练习中的题目恢复到题库，并删除这次练习记录。

        “还原”的含义是恢复题目归属，而不是把原会话改回进行中：先用会话快照
        中的题目和顺序重建题集，再清理答案、草稿、会话明细和会话本身。
        """
        with with_db() as conn:
            sess = conn.execute(
                "SELECT status,subject_id,question_set_id,item_count,question_set_title,submitted_at "
                "FROM practice_sessions WHERE id=?", (session_id,),
            ).fetchone()
            if not sess:
                return fail(404, "练习会话不存在")
            status, subject_id, old_qs_id, item_count, qs_title, submitted_at = sess
            if status not in ("submitted", "abandoned", "in_progress", "paused"):
                return fail(400, "当前练习不能还原")

            session_items = conn.execute(
                "SELECT question_id,sort_order FROM practice_session_items "
                "WHERE session_id=? ORDER BY sort_order,id", (session_id,)
            ).fetchall()
            question_ids = [r[0] for r in session_items if r[0]]
            if not question_ids:
                return fail(400, "这次练习没有可恢复的题目")
            title = qs_title or "恢复题集"
            now = now_ts()

            # 优先复用同名的正式题集；不存在时才新建，避免题库出现重复标题。
            existing = conn.execute(
                "SELECT id FROM question_sets WHERE title=? AND status='ready' "
                "ORDER BY updated_at DESC LIMIT 1", (title,)
            ).fetchone()
            set_id = existing[0] if existing else new_id("set")
            if existing:
                # 提前交卷只把已答的题移出题集，没答的题还留在里面；还原是「并回去」，
                # 先清空会把那些没答的题一起抹掉。按 sort_order 合并后统一重排题号。
                merged = {}
                for q_id, so in conn.execute(
                    "SELECT question_id,sort_order FROM question_set_items WHERE question_set_id=?",
                    (set_id,)
                ).fetchall():
                    if q_id:
                        merged[q_id] = so
                for q_id, so in session_items:
                    if q_id and q_id not in merged:
                        merged[q_id] = so
                conn.execute("DELETE FROM question_set_items WHERE question_set_id=?", (set_id,))
                conn.execute(
                    "UPDATE question_sets SET subject_id=?,source='restored',updated_at=? WHERE id=?",
                    (subject_id, now, set_id),
                )
                ordered = sorted(
                    merged.items(),
                    key=lambda kv: (kv[1] if isinstance(kv[1], int) else 0, kv[0]),
                )
                for order, (question_id, _so) in enumerate(ordered):
                    conn.execute(
                        "INSERT OR IGNORE INTO question_set_items(question_set_id,question_id,sort_order) "
                        "VALUES(?,?,?)", (set_id, question_id, order),
                    )
            else:
                conn.execute(
                    "INSERT INTO question_sets(id,subject_id,title,source,status,created_at,updated_at) "
                    "VALUES(?,?,?,'restored','ready',?,?)",
                    (set_id, subject_id, title, now, now),
                )
                for order, question_id in enumerate(question_ids):
                    conn.execute(
                        "INSERT OR IGNORE INTO question_set_items(question_set_id,question_id,sort_order) "
                        "VALUES(?,?,?)", (set_id, question_id, order),
                    )

            # 已交卷记录产生过统计，删除记录前把统计扣回；其他状态通常没有统计。
            if status == "submitted":
                answers = conn.execute(
                    "SELECT result FROM practice_answers WHERE session_id=?", (session_id,)
                ).fetchall()
                answered = sum(1 for r in answers if r[0] in ("correct", "wrong"))
                correct = sum(1 for r in answers if r[0] == "correct")
                wrong = sum(1 for r in answers if r[0] == "wrong")
                if subject_id:
                    conn.execute(
                        "UPDATE subject_metrics SET answered_count=MAX(answered_count-?,0),"
                        "correct_count=MAX(correct_count-?,0),wrong_count=MAX(wrong_count-?,0),updated_at=? "
                        "WHERE subject_id=?", (answered, correct, wrong, now, subject_id)
                    )
                conn.execute(
                    "UPDATE daily_metrics SET answered_count=MAX(answered_count-?,0),"
                    "correct_count=MAX(correct_count-?,0),wrong_count=MAX(wrong_count-?,0),"
                    "session_count=MAX(session_count-1,0),updated_at=? "
                    "WHERE metric_date=date(?)", (answered, correct, wrong, now, submitted_at or now)
                )

            # 明确清理所有会话相关数据；不能依赖 SQLite 外键开关状态。
            conn.execute("DELETE FROM practice_answers WHERE session_id=?", (session_id,))
            conn.execute("DELETE FROM practice_answer_drafts WHERE session_id=?", (session_id,))
            conn.execute("DELETE FROM practice_item_settlements WHERE session_id=?", (session_id,))
            conn.execute("DELETE FROM practice_item_drafts WHERE session_id=?", (session_id,))
            conn.execute("DELETE FROM practice_session_items WHERE session_id=?", (session_id,))
            # 与删除记录同口径：这条会话划掉的题请回错题本。
            self._wrong_book_revert_session(conn, session_id)
            conn.execute("DELETE FROM practice_sessions WHERE id=?", (session_id,))
            conn.commit()
            return ok({
                "question_set_id": set_id,
                "question_set_title": title,
                "item_count": len(question_ids),
                "restored": True,
            })
