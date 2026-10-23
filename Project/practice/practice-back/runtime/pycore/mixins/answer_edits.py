"""Interfaces for locating and revising answers in a submitted practice.

目标会话默认取最近一套已提交练习；调用方显式传 session_id 可指定任意一套
已提交练习，题号仍按该会话的页面题号定位。
"""
from pathlib import Path
import sqlite3

from .. import config
from ..util import canon_answer, fail, json_encode, json_loads, now_ts, ok, with_db


class AnswerEditsMixin:
    """Submitted-session answer lookup and the unified answer fix endpoint."""

    @staticmethod
    def _normalize_session_id(value):
        """session_id 归一化：缺省返回 None；必须是非空字符串。"""
        if value is None:
            return None
        if not isinstance(value, str) or not value.strip():
            return fail(400, "session_id 必须是非空字符串")
        return value.strip()

    def _latest_answer_target(self, conn, question_number, session_id=None):
        """定位目标作答：session_id 缺省取最近一套已提交练习，否则按会话直查。

        session_id 校验失败时返回 (None, fail响应)；会话不存在、未提交或该
        会话没有第 N 题都按 404 报告。
        """
        if not isinstance(question_number, int) or question_number < 1:
            raise ValueError("question_number 必须是从 1 开始的题号")
        session_id = self._normalize_session_id(session_id)
        if not (session_id is None or isinstance(session_id, str)):
            return None, session_id
        if session_id is not None:
            # 占位符顺序：会话条件在前，题号在后。
            params = [session_id, question_number - 1]
            session_filter = "AND ps.id=? AND ps.status='submitted' AND ps.submitted_at IS NOT NULL"
        else:
            params = [question_number - 1]
            session_filter = (
                "AND ps.id=(SELECT id FROM practice_sessions "
                "WHERE status='submitted' AND submitted_at IS NOT NULL "
                "ORDER BY submitted_at DESC LIMIT 1)"
            )
        row = conn.execute(
            f"""
            SELECT ps.id AS session_id, ps.question_set_title, ps.status,
                   ps.submitted_at, ps.subject_id, si.id AS session_item_id,
                   si.sort_order, si.question_id, si.topic_id,
                   si.question_snapshot, si.correct_answer,
                   pa.id AS answer_id, pa.selected_answer, pa.result
            FROM practice_sessions ps
            JOIN practice_session_items si ON si.session_id=ps.id
            LEFT JOIN practice_answers pa ON pa.session_item_id=si.id
            WHERE 1=1 {session_filter} AND si.sort_order=?
            """,
            tuple(params),
        ).fetchone()
        if not row:
            if session_id is not None:
                session = conn.execute(
                    "SELECT status, question_set_title FROM practice_sessions WHERE id=?",
                    (session_id,),
                ).fetchone()
                if not session:
                    return None, fail(404, f"练习会话 {session_id} 不存在")
                if session["status"] != "submitted":
                    return None, fail(404, f"练习《{session['question_set_title']}》尚未提交，只能修改已提交练习")
                return None, fail(404, f"《{session['question_set_title']}》没有第 {question_number} 题")
            latest = conn.execute(
                """SELECT question_set_title,submitted_at,item_count
                   FROM practice_sessions
                   WHERE status='submitted' AND submitted_at IS NOT NULL
                   ORDER BY submitted_at DESC LIMIT 1"""
            ).fetchone()
            if not latest:
                return None, fail(404, "没有已提交的练习记录")
            return None, fail(404, f"最近一套题没有第 {question_number} 题")
        return row, None

    def _answer_target_dto(self, conn, row):
        # 定位失败时返回 None，而不是抛 TypeError 冒成 500：commit 之后的 500
        # 会让调用方误判「修改没生效」，而数据其实已经写进去了。
        if row is None:
            return None
        snapshot = json_loads(row["question_snapshot"], {})
        options = snapshot.get("options", [])
        if row["question_id"]:
            live = conn.execute(
                "SELECT option_key,content FROM question_options WHERE question_id=? ORDER BY sort_order,option_key",
                (row["question_id"],),
            ).fetchall()
            if live:
                options = [{"option_key": x[0], "content": x[1]} for x in live]
        impact = conn.execute(
            "SELECT COUNT(DISTINCT pa.session_id), COUNT(*) FROM practice_answers pa WHERE pa.question_id=?",
            (row["question_id"],),
        ).fetchone()
        return {
            "session_id": row["session_id"],
            "question_set_title": row["question_set_title"],
            "submitted_at": row["submitted_at"],
            "position": row["sort_order"] + 1,
            "sort_order": row["sort_order"],
            "question_id": row["question_id"],
            "stem": snapshot.get("stem", ""),
            "options": options,
            "selected_answer": row["selected_answer"],
            "result": row["result"],
            "correct_answer": row["correct_answer"],
            "historical_impact": {"session_count": impact[0], "answer_count": impact[1]},
        }

    def _answer_query(self, question_number, session_id=None):
        with with_db() as conn:
            row, error = self._latest_answer_target(conn, question_number, session_id)
            if error:
                return error
            return ok({"answer": self._answer_target_dto(conn, row)})

    # 写入端点自带的反悔开关：调用方在 body 里写 expect，任一字段与实际不符就拒绝写入。
    # 这样"先 GET 核对再 POST"塌缩成一次请求，同时保留写前确认的能力。
    _EXPECT_FIELDS = (
        "question_id", "question_set_title", "position", "result",
        "selected_answer", "correct_answer", "stem",
    )

    @staticmethod
    def _normalize_option(value):
        """未作答统一成 None，选项字母统一成大写，便于 expect 比较。"""
        if value is None:
            return None
        text = str(value).strip()
        return text.upper() or None

    @staticmethod
    def _canon_selection(value):
        """答案修正沿用交卷的唯一选项集合归一化实现。"""
        return canon_answer(value)

    def _same_selection(self, left, right):
        return self._canon_selection(left) == self._canon_selection(right)

    def _result_for(self, selected, correct_set):
        """按正解集合判定某条作答的结果，未作答保持 unanswered。"""
        if not selected:
            return "unanswered"
        return "correct" if self._canon_selection(selected) == correct_set else "wrong"

    def _check_expect(self, body, before):
        """expect 缺省即跳过；写了的字段必须全部命中，否则返回失败响应。"""
        expect = body.get("expect")
        if expect is None:
            return None
        if not isinstance(expect, dict):
            return fail(400, "expect 必须是对象")
        if not expect:
            return fail(400, "expect 不能是空对象，要么省略要么至少写一项")
        unknown = sorted(set(expect) - set(self._EXPECT_FIELDS))
        if unknown:
            return fail(400, f"expect 含未知字段：{'、'.join(unknown)}；"
                             f"可用字段：{'、'.join(self._EXPECT_FIELDS)}")
        mismatched = {}
        for key, wanted in expect.items():
            current = before.get(key)
            if key == "stem":
                # 空题干是请求写错了，不是状态对不上，必须先分出去，否则 400 会被误报成 409。
                if not isinstance(wanted, str) or not wanted.strip():
                    return fail(400, "expect.stem 必须是非空字符串（题干片段）")
                # 题干按片段包含比较：调用方通常只记得开头几个字。
                hit = wanted in (current or "")
            elif key in ("selected_answer", "correct_answer"):
                hit = self._normalize_option(wanted) == self._normalize_option(current)
            elif key == "result":
                hit = isinstance(wanted, str) and wanted.strip().lower() == current
            elif key == "position":
                hit = isinstance(wanted, int) and not isinstance(wanted, bool) and wanted == current
            else:
                hit = wanted == current
            if not hit:
                mismatched[key] = {"expected": wanted, "actual": current}
        if not mismatched:
            return None
        return fail(409, "实际作答与 expect 不符，未做任何修改",
                    error_code="EXPECT_MISMATCH", mismatch=mismatched, answer=before)

    def _rebuild_session_counts(self, conn, session_id):
        c = conn.execute(
            """SELECT COUNT(*) AS item_count,
                      COALESCE(SUM(result!='unanswered'),0) AS answered_count,
                      COALESCE(SUM(result='correct'),0) AS correct_count,
                      COALESCE(SUM(result='wrong'),0) AS wrong_count
               FROM practice_answers WHERE session_id=?""", (session_id,)
        ).fetchone()
        conn.execute(
            """UPDATE practice_sessions
               SET item_count=?,answered_count=?,correct_count=?,wrong_count=?,
                   unanswered_count=? WHERE id=?""",
            (c["item_count"], c["answered_count"], c["correct_count"],
             c["wrong_count"], c["item_count"] - c["answered_count"], session_id),
        )

    def _rebuild_weak_points(self, conn):
        """Replay submitted answer snapshots so weak points match answer history.

        薄弱点属考点口径：只回放保留的提交会话，归档记录不产生薄弱细点。
        """
        conn.execute("DELETE FROM weak_points")
        rows = conn.execute(
            """SELECT ps.submitted_at, ps.subject_id, si.topic_id, si.question_id,
                      pa.result, si.question_snapshot
               FROM practice_answers pa
               JOIN practice_sessions ps ON ps.id=pa.session_id AND ps.status='submitted'
                  AND ps.archived_at IS NULL
               JOIN practice_session_items si ON si.id=pa.session_item_id
               WHERE ps.submitted_at IS NOT NULL
               ORDER BY ps.submitted_at, si.sort_order, pa.id"""
        ).fetchall()
        for row in rows:
            snapshot = json_loads(row[5], {})
            tags = snapshot.get("error_tags", []) or []
            if not row[2] or not tags:
                continue
            for tag in tags:
                if row[4] == "wrong":
                    conn.execute(
                        """INSERT INTO weak_points(
                               id,subject_id,topic_id,tag,wrong_count,correct_streak,
                               last_wrong_at,sample_question_ids,updated_at)
                           VALUES(?,?,?,?,1,0,?,?,?)
                           ON CONFLICT(topic_id,tag) DO UPDATE SET
                               wrong_count=wrong_count+1,correct_streak=0,
                               last_wrong_at=excluded.last_wrong_at,
                               updated_at=excluded.updated_at""",
                        (f"weak:{row[2]}:{tag}", row[1] or "", row[2], tag,
                         row[0], json_encode([row[3]]), row[0]),
                    )
                elif row[4] == "correct":
                    weak = conn.execute(
                        "SELECT id,correct_streak FROM weak_points WHERE topic_id=? AND tag=?",
                        (row[2], tag),
                    ).fetchone()
                    if weak:
                        if weak[1] >= 2:
                            conn.execute("DELETE FROM weak_points WHERE id=?", (weak[0],))
                        else:
                            conn.execute(
                                "UPDATE weak_points SET correct_streak=correct_streak+1,updated_at=? WHERE id=?",
                                (row[0], weak[0]),
                            )

    def _rebuild_topic_metrics(self, conn, stamp):
        """考点（topic_metrics）只统计保留的提交会话：归档记录属于仪表盘口径。

        生成题时代的练习在归档后不再进入考点数字；subject/daily（仪表盘）
        仍按全量重建，见 _rebuild_answer_metrics。
        """
        conn.execute("DELETE FROM topic_metrics")
        conn.execute(
            """INSERT INTO topic_metrics(topic_id,answered_count,correct_count,wrong_count,updated_at)
               SELECT si.topic_id,
                      COALESCE(SUM(pa.result!='unanswered'),0),
                      COALESCE(SUM(pa.result='correct'),0),
                      COALESCE(SUM(pa.result='wrong'),0), ?
               FROM practice_answers pa
               JOIN practice_sessions ps ON ps.id=pa.session_id AND ps.status='submitted'
                  AND ps.archived_at IS NULL
               JOIN practice_session_items si ON si.id=pa.session_item_id
               WHERE si.topic_id IS NOT NULL
               GROUP BY si.topic_id""", (stamp,),
        )

    def _rebuild_answer_metrics(self, conn, stamp):
        """Rebuild all derived answer metrics from submitted answer history."""
        # 考点口径只算保留会话；subject/daily 是仪表盘统计，全量照算。
        self._rebuild_topic_metrics(conn, stamp)
        conn.execute("DELETE FROM subject_metrics")
        conn.execute(
            """INSERT INTO subject_metrics(subject_id,answered_count,correct_count,wrong_count,updated_at)
               SELECT ps.subject_id,
                      COALESCE(SUM(pa.result!='unanswered'),0),
                      COALESCE(SUM(pa.result='correct'),0),
                      COALESCE(SUM(pa.result='wrong'),0), ?
               FROM practice_answers pa
               JOIN practice_sessions ps ON ps.id=pa.session_id AND ps.status='submitted'
               GROUP BY ps.subject_id""", (stamp,),
        )
        conn.execute("DELETE FROM daily_metrics")
        conn.execute(
            """INSERT INTO daily_metrics(metric_date,answered_count,correct_count,wrong_count,session_count,updated_at)
               SELECT substr(ps.submitted_at,1,10),
                      COALESCE(SUM(pa.result!='unanswered'),0),
                      COALESCE(SUM(pa.result='correct'),0),
                      COALESCE(SUM(pa.result='wrong'),0),
                      COUNT(DISTINCT ps.id), ?
               FROM practice_answers pa
               JOIN practice_sessions ps ON ps.id=pa.session_id AND ps.status='submitted'
               WHERE ps.submitted_at IS NOT NULL
               GROUP BY substr(ps.submitted_at,1,10)""", (stamp,),
        )

    def _answer_edit_backup(self):
        db_path = Path(config.DB)
        backup_dir = config.TMP_DIR
        backup_dir.mkdir(parents=True, exist_ok=True)
        # 使用单一滚动备份文件，后一次答案修改会覆盖前一次备份，避免产生大量分散文件。
        target = backup_dir / f"{db_path.name}.answer-edit.bak"
        source = sqlite3.connect(str(db_path))
        try:
            target_conn = sqlite3.connect(str(target))
            try:
                source.backup(target_conn)
            finally:
                target_conn.close()
        finally:
            source.close()
        return str(target)

    def _verify_latest_answer(self):
        """只读核实已提交练习某题：不写库，比较题库正解与用户复核答案/作答。"""
        body = self._body()
        number = body.get("question_number")
        reviewed = body.get("correct_answer")
        session_id = self._normalize_session_id(body.get("session_id"))
        if not (session_id is None or isinstance(session_id, str)):
            return session_id
        with with_db() as conn:
            row, error = self._latest_answer_target(conn, number, session_id)
            if error:
                return error
            before = self._answer_target_dto(conn, row)
            keys = {x[0] for x in conn.execute(
                "SELECT option_key FROM question_options WHERE question_id=?", (row["question_id"],)
            ).fetchall()}
            result = {
                "question_number": number,
                "answer": before,
                "database_answer": before["correct_answer"],
                "selected_answer": before["selected_answer"],
                "selection_matches_database": self._same_selection(before["selected_answer"], before["correct_answer"]),
                "reviewed_answer": None,
                "database_answer_matches_review": None,
                "reviewed_selection_matches": None,
                "can_fix": False,
            }
            if reviewed is not None:
                if not isinstance(reviewed, str) or not reviewed.strip():
                    return fail(400, "correct_answer 必须是非空选项字母或逗号串")
                reviewed = ",".join(sorted(self._canon_selection(reviewed)))
                unknown = [k for k in reviewed.split(",") if k not in keys]
                if unknown:
                    return fail(400, f"选项 {unknown[0]} 不存在，可选：{','.join(sorted(keys))}")
                result["reviewed_answer"] = reviewed
                result["database_answer_matches_review"] = self._same_selection(before["correct_answer"], reviewed)
                result["reviewed_selection_matches"] = self._same_selection(before["selected_answer"], reviewed)
                result["can_fix"] = not result["database_answer_matches_review"] or not result["reviewed_selection_matches"]
            result["verified"] = True
            result["audit"] = "answer_verify"
            return ok(result)

    def _fix_latest_answer(self):
        """统一改答案入口：一次请求里先纠正题库正解，再纠正用户作答。

        目标是最近一套已提交练习，或 body.session_id 指定的那套。
        correct_answer 是调用方复核后的正解，整个请求的判断基准：与题库不一致
        就改题库并按新正解重算同题全部历史；用户作答随后默认对齐到它，答对了
        就记对。selected_answer 只在想把本次作答改成与正解不同（保持答错）时传。
        """
        body = self._body()
        number = body.get("question_number")
        new_correct = body.get("correct_answer")
        new_selected = body.get("selected_answer")
        session_id = self._normalize_session_id(body.get("session_id"))
        if not (session_id is None or isinstance(session_id, str)):
            return session_id
        if not isinstance(new_correct, str) or not new_correct.strip():
            return fail(400, "correct_answer 必填：这是你复核后的正确答案，接口拿它判断题库正解与你的作答各自错没错")
        new_correct = ",".join(sorted(self._canon_selection(new_correct)))
        with with_db() as conn:
            row, error = self._latest_answer_target(conn, number, session_id)
            if error:
                return error
            if row["status"] != "submitted":
                return fail(400, "只能修改已提交练习")
            qid = row["question_id"]
            keys = {x[0] for x in conn.execute(
                "SELECT option_key FROM question_options WHERE question_id=?", (qid,)
            ).fetchall()}
            unknown = [k for k in new_correct.split(",") if k not in keys]
            if unknown:
                return fail(400, f"选项 {unknown[0]} 不存在，可选：{','.join(sorted(keys))}")
            has_selected = new_selected is not None
            if has_selected:
                if not isinstance(new_selected, str):
                    return fail(400, "selected_answer 必须是选项字母（或逗号串）")
                unknown = [k for k in self._canon_selection(new_selected) if k not in keys]
                if unknown:
                    return fail(400, f"选项 {unknown[0]} 不存在，可选：{','.join(sorted(keys))}")
            before = self._answer_target_dto(conn, row)
            guard = self._check_expect(body, before)
            if guard:
                return guard
            # correct_answer 是判断基准：与题库正解不一致才改题库；一致就视为题库本来没错。
            key_changed = not self._same_selection(row["correct_answer"], new_correct)
            # 我的作答默认对齐到基准正解：现在答的与基准不一致才改；显式传 selected_answer 可只改作答。
            selection = new_selected.strip() if has_selected else new_correct
            answer_changed = not self._same_selection(row["selected_answer"], selection)
            if not key_changed and not answer_changed:
                return fail(409, "正解与作答都已是目标值，无需修改",
                            error_code="ALREADY_AT_TARGET", answer=before)
            backup = self._answer_edit_backup()
            stamp = now_ts()
            conn.execute("BEGIN IMMEDIATE")
            affected_sessions = set()
            if answer_changed:
                # 先改作答并用乐观锁守卫：改写条件锁定读取到的原值，并发改动会 409 回滚。
                result = "correct" if self._same_selection(selection, new_correct) else "wrong"
                changed = conn.execute(
                    "UPDATE practice_answers SET selected_answer=?,result=?,answered_at=? "
                    "WHERE id=? AND selected_answer IS ? AND result=?",
                    (selection, result, stamp, row["answer_id"], row["selected_answer"], row["result"]),
                ).rowcount
                if changed != 1:
                    conn.rollback()
                    return fail(409, "答案在修改前已发生变化，请重新查询")
                affected_sessions.add(row["session_id"])
            if key_changed:
                conn.execute("UPDATE question_options SET is_correct=0 WHERE question_id=?", (qid,))
                for key in new_correct.split(","):
                    conn.execute("UPDATE question_options SET is_correct=1 WHERE question_id=? AND option_key=?", (qid, key))
                conn.execute("UPDATE questions SET revision=revision+1,updated_at=? WHERE id=?", (stamp, qid))
                # 修正题库正解后，同题历史快照的标准答案与判定一起重算，避免历史记录继续使用旧正解。
                conn.execute("UPDATE practice_session_items SET correct_answer=? WHERE question_id=?", (new_correct, qid))
                answers = conn.execute(
                    "SELECT id,session_id,selected_answer FROM practice_answers WHERE question_id=?", (qid,)
                ).fetchall()
                correct_set = self._canon_selection(new_correct)
                for answer in answers:
                    result = self._result_for(answer["selected_answer"], correct_set)
                    conn.execute("UPDATE practice_answers SET result=? WHERE id=?", (result, answer["id"]))
                affected_sessions.update(x["session_id"] for x in answers)
            # 错题本：作答或正解改动可能翻转错题练习的判定，按最近一次错题练习结果对齐。
            self._wrong_book_reconcile(conn, qid, stamp)
            # 循环变量不得复用 session_id：它会顶掉本次请求的会话，
            # 下一步的 after 快照就会读到别的会话（甚至读不到 → 500）。
            for touched_session_id in affected_sessions:
                self._rebuild_session_counts(conn, touched_session_id)
            if affected_sessions:
                self._rebuild_answer_metrics(conn, stamp)
                self._rebuild_weak_points(conn)
            conn.commit()
            after_row, _ = self._latest_answer_target(conn, number, session_id)
            return ok({"mode": "fix", "before": before,
                       "after": self._answer_target_dto(conn, after_row),
                       "key_changed": key_changed, "answer_changed": answer_changed,
                       "affected_session_count": len(affected_sessions),
                       "backup": backup, "verified": True, "audit": "answer_edit"})

    def _sync_question_snapshots(self, conn, question_id, stamp=None):
        """题库题目更新后，同步所有作答记录中的题面快照与标准答案。"""
        stamp = stamp or now_ts()
        items = conn.execute(
            "SELECT id,session_id FROM practice_session_items WHERE question_id=?",
            (question_id,),
        ).fetchall()
        q = conn.execute(
            "SELECT id,subject_id,topic_id,question_type,stem,stem_format,explanation,"
            "explanation_format,weight,revision,error_tags,plot_expressions "
            "FROM questions WHERE id=? AND deleted_at IS NULL", (question_id,)
        ).fetchone()
        if q is None:
            return {"refreshed": 0, "recomputed": [], "sessions": set()}
        opts = conn.execute(
            "SELECT option_key,content,content_format,is_correct,sort_order "
            "FROM question_options WHERE question_id=? ORDER BY sort_order,option_key",
            (question_id,),
        ).fetchall()
        assets = conn.execute(
            "SELECT role,option_key,path,mime,sort_order,alt "
            "FROM question_assets WHERE question_id=? ORDER BY sort_order",
            (question_id,),
        ).fetchall()
        topic = conn.execute("SELECT name FROM topics WHERE id=?", (q[2],)).fetchone() if q[2] else None
        snap = {
            "schema_version": 2, "question_id": q[0], "subject_id": q[1],
            "topic_id": q[2], "topic_name": topic[0] if topic else "",
            "question_type": q[3], "weight": q[8], "stem": q[4], "stem_format": q[5],
            "explanation": q[6], "explanation_format": q[7], "revision": q[9],
            "error_tags": json_loads(q[10], []), "plot_expressions": json_loads(q[11], []),
            "options": [{"option_key": o[0], "content": o[1], "content_format": o[2], "sort_order": o[4]} for o in opts],
            "assets": [{"role": a[0], "option_key": a[1], "path": a[2], "mime": a[3], "sort_order": a[4], "alt": a[5]} for a in assets],
        }
        correct = ",".join(sorted(o[0] for o in opts if o[3]))
        recomputed, sessions = [], set()
        for item in items:
            payload = json_encode(snap)
            conn.execute("UPDATE practice_session_items SET question_revision=?,question_snapshot=?,correct_answer=? WHERE id=?", (q[9], payload, correct, item[0]))
            conn.execute("UPDATE practice_answers SET question_revision=?,question_snapshot=? WHERE session_item_id=?", (q[9], payload, item[0]))
            answer = conn.execute("SELECT id,selected_answer,result FROM practice_answers WHERE session_item_id=?", (item[0],)).fetchone()
            if answer and answer[1]:
                new_result = self._result_for(answer[1], self._canon_selection(correct))
                if new_result != answer[2]:
                    conn.execute("UPDATE practice_answers SET result=? WHERE id=?", (new_result, answer[0]))
                    recomputed.append({"question_id": question_id, "selected_answer": answer[1], "old_result": answer[2], "new_result": new_result})
            sessions.add(item[1])
        if recomputed:
            for session_id in sessions:
                self._rebuild_session_counts(conn, session_id)
            self._rebuild_answer_metrics(conn, stamp)
            self._rebuild_weak_points(conn)
            # 正解变了会翻转历史判定，错题本按最近一次错题练习结果对齐。
            self._wrong_book_reconcile(conn, question_id, stamp)
        return {"refreshed": len(items), "recomputed": recomputed, "sessions": sessions}

    def _refresh_snapshots(self):
        """把一套已提交练习的题面快照刷新为题库当前内容。

        题库题干/解析/选项被修正后，历史记录仍显示做题当时的旧快照；
        本接口按题库现状重写每题快照并同步标准答案，只改题面呈现，
        不动用户作答、判定与统计。body.session_id 缺省取最近一套已提交练习。
        """
        body = self._body()
        session_id = self._normalize_session_id(body.get("session_id"))
        if not (session_id is None or isinstance(session_id, str)):
            return session_id
        with with_db() as conn:
            if session_id is None:
                row = conn.execute(
                    "SELECT id FROM practice_sessions WHERE status='submitted' AND submitted_at IS NOT NULL "
                    "ORDER BY submitted_at DESC LIMIT 1"
                ).fetchone()
                if not row:
                    return fail(404, "没有已提交的练习记录", error_code="NO_SUBMITTED_SESSION")
                session_id = row[0]
            else:
                row = conn.execute(
                    "SELECT id FROM practice_sessions WHERE id=? AND status='submitted'",
                    (session_id,),
                ).fetchone()
                if not row:
                    return fail(404, "已提交练习不存在", error_code="SESSION_NOT_FOUND")
            items = conn.execute(
                "SELECT id,question_id FROM practice_session_items WHERE session_id=? ORDER BY sort_order",
                (session_id,),
            ).fetchall()
            refreshed = 0
            missing = []
            recomputed = []
            backup = self._answer_edit_backup()
            stamp = now_ts()
            conn.execute("BEGIN IMMEDIATE")
            for item in items:
                qid = item["question_id"]
                q = conn.execute(
                    "SELECT id,subject_id,topic_id,question_type,stem,stem_format,explanation,"
                    "explanation_format,weight,revision,error_tags,plot_expressions "
                    "FROM questions WHERE id=? AND deleted_at IS NULL",
                    (qid,),
                ).fetchone()
                if q is None:
                    missing.append(qid)
                    continue
                opts = conn.execute(
                    "SELECT option_key,content,content_format,is_correct,sort_order "
                    "FROM question_options WHERE question_id=? ORDER BY sort_order,option_key",
                    (qid,),
                ).fetchall()
                assets = conn.execute(
                    "SELECT role,option_key,path,mime,sort_order,alt "
                    "FROM question_assets WHERE question_id=? ORDER BY sort_order",
                    (qid,),
                ).fetchall()
                tname = None
                if q[2]:
                    t = conn.execute("SELECT name FROM topics WHERE id=?", (q[2],)).fetchone()
                    tname = t[0] if t else None
                snap = {
                    "schema_version": 2, "question_id": q[0], "subject_id": q[1],
                    "topic_id": q[2], "topic_name": tname or "", "question_type": q[3],
                    "weight": q[8], "stem": q[4], "stem_format": q[5],
                    "explanation": q[6], "explanation_format": q[7], "revision": q[9],
                    "error_tags": json_loads(q[10], []),
                    "plot_expressions": json_loads(q[11], []),
                    "options": [{"option_key": o[0], "content": o[1],
                                 "content_format": o[2], "sort_order": o[4]} for o in opts],
                    "assets": [{"role": a[0], "option_key": a[1], "path": a[2],
                                "mime": a[3], "sort_order": a[4], "alt": a[5]} for a in assets],
                }
                correct = ",".join(sorted(o[0] for o in opts if o[3]))
                conn.execute(
                    "UPDATE practice_session_items SET question_revision=?,question_snapshot=?,correct_answer=? "
                    "WHERE id=?",
                    (q[9], json_encode(snap), correct, item["id"]),
                )
                # 历史作答行也带一份题面快照，记录详情页读的是这一份，必须同步刷新。
                conn.execute(
                    "UPDATE practice_answers SET question_revision=?,question_snapshot=? "
                    "WHERE session_item_id=?",
                    (q[9], json_encode(snap), item["id"]),
                )
                # 标准答案若在题库修正中变过，作答判定按新正解重算，保证题面与判定一致。
                answer_row = conn.execute(
                    "SELECT id,selected_answer,result FROM practice_answers WHERE session_item_id=?",
                    (item["id"],),
                ).fetchone()
                if answer_row and answer_row["selected_answer"]:
                    correct_set = self._canon_selection(correct)
                    new_result = self._result_for(answer_row["selected_answer"], correct_set)
                    if new_result != answer_row["result"]:
                        conn.execute(
                            "UPDATE practice_answers SET result=? WHERE id=?",
                            (new_result, answer_row["id"]),
                        )
                        recomputed.append({"question_id": qid, "selected_answer": answer_row["selected_answer"],
                                           "old_result": answer_row["result"], "new_result": new_result})
                refreshed += 1
            if recomputed:
                self._rebuild_session_counts(conn, session_id)
                self._rebuild_answer_metrics(conn, stamp)
                self._rebuild_weak_points(conn)
                # 判定被新正解重算后，错题本按最近一次错题练习结果对齐。
                for touched in {r["question_id"] for r in recomputed}:
                    self._wrong_book_reconcile(conn, touched, stamp)
            conn.commit()
            return ok({"mode": "refresh_snapshots", "session_id": session_id,
                       "refreshed": refreshed, "missing": missing, "recomputed": recomputed,
                       "backup": backup, "verified": True, "audit": "snapshot_refresh"})

    @staticmethod
    def _patch_snapshot_text(snap, stem=None, explanation=None):
        """快照 JSON 的外科手术式文字替换：只动 stem/explanation 两个键。

        选项、错因标签、正解信息等其余键原样保留；值与现状一致视为无变化。
        返回是否有实际变化。
        """
        changed = False
        if stem is not None and snap.get("stem") != stem:
            snap["stem"] = stem
            changed = True
        if explanation is not None and snap.get("explanation") != explanation:
            snap["explanation"] = explanation
            changed = True
        return changed

    def _fix_stem(self):
        """修改题干/解析文字：题库与全部历史快照一起改，作答、判定、统计一概不动。

        定位：body.question_id 直接指定题库题目，或 question_number（+session_id，
        缺省最近一套已提交练习）按页面题号定位，两者必传其一。expect.stem 可选，
        当前题干必须包含该片段，否则 409 不写入。不重建任何统计——判定与统计
        只依赖作答和正解，本接口一概不碰。
        """
        body = self._body()
        stem = body.get("stem")
        explanation = body.get("explanation")
        if stem is None and explanation is None:
            return fail(400, "stem 与 explanation 至少传一项")
        if stem is not None and (not isinstance(stem, str) or not stem.strip()):
            return fail(400, "stem 必须是非空字符串")
        if explanation is not None and not isinstance(explanation, str):
            return fail(400, "explanation 必须是字符串（可传空串清空）")
        expect = body.get("expect")
        if expect is not None and not isinstance(expect, dict):
            return fail(400, "expect 必须是对象")
        expect = expect or {}
        session_id = self._normalize_session_id(body.get("session_id"))
        if not (session_id is None or isinstance(session_id, str)):
            return session_id
        with with_db() as conn:
            qid = body.get("question_id")
            if qid is not None:
                if not isinstance(qid, str) or not qid.strip():
                    return fail(400, "question_id 必须是题目 ID")
                qid = qid.strip()
            elif body.get("question_number") is not None:
                try:
                    number = int(body.get("question_number"))
                except (TypeError, ValueError):
                    return fail(400, "question_number 必须是从 1 开始的题号")
                row, error = self._latest_answer_target(conn, number, session_id)
                if error:
                    return error
                qid = row["question_id"]
            else:
                return fail(400, "question_id 或 question_number 必传其一")
            cur = conn.execute(
                "SELECT stem,explanation FROM questions WHERE id=? AND deleted_at IS NULL", (qid,)
            ).fetchone()
            if not cur:
                return fail(404, "题目不存在或已删除", error_code="QUESTION_NOT_FOUND")
            expect_stem = expect.get("stem")
            if expect_stem is not None and (not isinstance(expect_stem, str) or expect_stem not in cur[0]):
                return fail(409, "expect.stem 与当前题干不符",
                            error_code="EXPECT_MISMATCH", current_stem=cur[0])
            unchanged = (stem is None or stem == cur[0]) and (explanation is None or explanation == cur[1])
            if unchanged:
                return fail(409, "题干与解析都已是目标值，无需修改", error_code="ALREADY_AT_TARGET",
                            current_stem=cur[0], current_explanation=cur[1])
            backup = self._answer_edit_backup()
            stamp = now_ts()
            conn.execute("BEGIN IMMEDIATE")
            sets, vals = [], []
            if stem is not None:
                sets.append("stem=?")
                vals.append(stem)
            if explanation is not None:
                sets.append("explanation=?")
                vals.append(explanation)
            sets.append("revision=revision+1")
            sets.append("updated_at=?")
            vals.append(stamp)
            vals.append(qid)
            conn.execute(f"UPDATE questions SET {','.join(sets)} WHERE id=?", tuple(vals))
            new_rev = conn.execute("SELECT revision FROM questions WHERE id=?", (qid,)).fetchone()[0]
            items = conn.execute(
                "SELECT id,session_id,question_snapshot FROM practice_session_items WHERE question_id=?",
                (qid,),
            ).fetchall()
            items_updated = answers_updated = 0
            sessions_affected = set()
            for item in items:
                snap = json_loads(item["question_snapshot"], {})
                if not self._patch_snapshot_text(snap, stem, explanation):
                    continue
                payload = json_encode(snap)
                conn.execute(
                    "UPDATE practice_session_items SET question_revision=?,question_snapshot=? WHERE id=?",
                    (new_rev, payload, item["id"]),
                )
                conn.execute(
                    "UPDATE practice_answers SET question_revision=?,question_snapshot=? WHERE session_item_id=?",
                    (new_rev, payload, item["id"]),
                )
                answers_updated += conn.execute(
                    "SELECT COUNT(*) FROM practice_answers WHERE session_item_id=?", (item["id"],)
                ).fetchone()[0]
                items_updated += 1
                sessions_affected.add(item["session_id"])
            conn.commit()
            return ok({"mode": "fix_stem", "question_id": qid, "bank_updated": True,
                       "snapshot_items_updated": items_updated,
                       "snapshot_answers_updated": answers_updated,
                       "sessions_affected": sorted(sessions_affected),
                       "statistics_touched": False, "backup": backup,
                       "verified": True, "audit": "stem_edit"})
