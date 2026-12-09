"""Question-set handlers."""
from ..util import fail, new_id, now_ts, ok, with_db

# 题集来源里允许 AI 调用方声明的取值：ai_special_import（考点专项精编 10 题）
# 会进错题本，其余（manual / ai_generated）只做题不入本。
CREATE_SOURCES = frozenset({"manual", "ai_generated", "ai_special_import"})
DIFFICULTIES = frozenset({"low", "medium", "high"})

# 题集「已答」的唯一取数口径：按题集 id 数这套题里已经答过的题（去重到题）。
# 两条来源必须都在：
#   1) 已交卷会话——practice_sessions.answered_count 只在交卷时写，是整段计数；
#   2) 进行中/暂停会话——未交卷的作答逐题存在 practice_answer_drafts，
#      此时 answered_count 列恒为 0（旧写法用这一列过滤，正在做的套题一律显示已答 0，
#      与答题页的「已答 N」自相矛盾）。
# 关联一律走 question_set_id：按标题关联会把已删除旧题集的历史作答算到同名新题集头上
# （题库里出现同标题的题集是常态：删一套再出一套）。
# 题目被软删（归档）后不计入：与下面 question_count 的 q.deleted_at IS NULL 同口径。
_SET_ANSWERED_SQL = (
    "SELECT t.question_set_id,COUNT(DISTINCT t.question_id) "
    "FROM ("
    "SELECT s.question_set_id,i.question_id "
    "FROM practice_sessions s "
    "JOIN practice_session_items i ON i.session_id=s.id "
    "JOIN practice_answers a ON a.session_item_id=i.id "
    "WHERE s.status='submitted' AND s.question_set_id IS NOT NULL "
    "AND i.question_id IS NOT NULL AND a.result IN ('correct','wrong') "
    "UNION ALL "
    "SELECT s.question_set_id,i.question_id "
    "FROM practice_sessions s "
    "JOIN practice_session_items i ON i.session_id=s.id "
    "JOIN practice_item_settlements st ON st.session_item_id=i.id "
    "WHERE s.status IN ('in_progress','paused') AND s.settle_mode='immediate' AND s.question_set_id IS NOT NULL "
    "AND i.question_id IS NOT NULL AND st.result IN ('correct','wrong') "
    ") t "
    "JOIN questions q ON q.id=t.question_id AND q.deleted_at IS NULL "
    "JOIN question_set_items qsi ON qsi.question_set_id=t.question_set_id "
    "AND qsi.question_id=t.question_id "
    "GROUP BY t.question_set_id"
)


class QuestionSetsMixin:
    def _question_sets(self):
        with with_db() as conn:
            rows = conn.execute(
                "SELECT qs.id,qs.subject_id,qs.title,qs.source,qs.status,qs.created_at,qs.updated_at,"
                "COUNT(q.id), qs.difficulty "
                "FROM question_sets qs "
                "LEFT JOIN question_set_items qsi ON qsi.question_set_id=qs.id "
                # 归档题不计入题集统计：与 /ai/question-sets/{id}/detail 的
                # q.deleted_at IS NULL 口径保持一致（题目计数、考点归属同出一源）。
                "LEFT JOIN questions q ON q.id=qsi.question_id AND q.deleted_at IS NULL "
                "GROUP BY qs.id ORDER BY qs.updated_at DESC,qs.title"
            ).fetchall()
            subjects = {r[0]: r[1] for r in conn.execute("SELECT id,name FROM subjects").fetchall()}
            # 每题集已答题数：见 _SET_ANSWERED_SQL（进行中草稿 + 已交卷作答，按题集 id 归集）
            progress = {r[0]: r[1] for r in conn.execute(_SET_ANSWERED_SQL).fetchall()}
            # 进行中/暂停会话按题集归集：前端据此区分"做完未交卷"和"纯做完的旧题集"，
            # 否则已答=总题时进度条消失，用户会以为自己的作答丢了。
            active_sets = {
                r[0]
                for r in conn.execute(
                    "SELECT DISTINCT question_set_id FROM practice_sessions "
                    "WHERE status IN ('in_progress','paused') AND question_set_id IS NOT NULL"
                ).fetchall()
            }
            sets = []
            for r in rows:
                sets.append({
                    "id": r[0],
                    "subject_id": r[1],
                    "subject_name": subjects.get(r[1]),
                    "title": r[2],
                    "source": r[3],
                    "status": r[4],
                    "question_count": r[7],
                    "difficulty": r[8],
                    "created_at": r[5],
                    "updated_at": r[6],
                    "answered_count": progress.get(r[0], 0),
                    "has_active_session": r[0] in active_sets,
                })
            return ok({"question_sets": sets})

    def _reset_question_set(self, id):
        """清空指定题集的所有练习作答，保留题集和题目。"""
        with with_db() as conn:
            row = conn.execute(
                "SELECT 1 FROM question_sets WHERE id=? AND status='ready'", (id,)
            ).fetchone()
            if not row:
                return fail(404, "题集不存在")
            session_rows = conn.execute(
                "SELECT id,status FROM practice_sessions WHERE question_set_id=?", (id,)
            ).fetchall()
            session_ids = [r[0] for r in session_rows]
            if session_ids:
                marks = ",".join("?" for _ in session_ids)
                for table in ("practice_answers", "practice_answer_drafts", "practice_item_drafts", "practice_session_items"):
                    conn.execute("DELETE FROM %s WHERE session_id IN (%s)" % (table, marks), session_ids)
                conn.execute("DELETE FROM practice_sessions WHERE id IN (%s)" % marks, session_ids)
            # 统计表是可重建缓存；清理记录后按剩余已提交历史重算，避免累计数残留。
            stamp = now_ts()
            self._rebuild_answer_metrics(conn, stamp)
            self._rebuild_weak_points(conn)
            conn.commit()
            return ok({"reset": True, "question_set_id": id, "session_count": len(session_ids)})

    def _remove_question_from_set(self, set_id, question_number):
        """Remove one 1-based question from a set without deleting the question globally."""
        try:
            position = int(question_number)
        except (TypeError, ValueError):
            return fail(400, "question_number 必须是正整数", error_code="INVALID_QUESTION_NUMBER")
        if position < 1:
            return fail(400, "question_number 必须是正整数", error_code="INVALID_QUESTION_NUMBER")

        with with_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            set_row = conn.execute(
                "SELECT title,status FROM question_sets WHERE id=?", (set_id,)
            ).fetchone()
            if not set_row or set_row[1] != "ready":
                conn.rollback()
                return fail(404, "题集不存在", error_code="QUESTION_SET_NOT_FOUND")

            set_items = conn.execute(
                "SELECT question_id FROM question_set_items "
                "WHERE question_set_id=? ORDER BY sort_order,question_id", (set_id,)
            ).fetchall()
            if position > len(set_items):
                conn.rollback()
                return fail(404, "题集内没有这道题", error_code="QUESTION_NOT_IN_SET")
            if len(set_items) == 1:
                conn.rollback()
                return fail(400, "题集至少保留一道题，不能移除最后一道题", error_code="EMPTY_QUESTION_SET")

            question_id = set_items[position - 1][0]
            conn.execute(
                "DELETE FROM question_set_items WHERE question_set_id=? AND question_id=?",
                (set_id, question_id),
            )

            # 重新编号，保持题集页面题号连续；先整体移到高位，避免唯一序号约束冲突。
            offset = 1000000
            conn.execute(
                "UPDATE question_set_items SET sort_order=sort_order+? WHERE question_set_id=?",
                (offset, set_id),
            )
            remaining_ids = [r[0] for r in conn.execute(
                "SELECT question_id FROM question_set_items "
                "WHERE question_set_id=? ORDER BY sort_order,question_id", (set_id,)
            ).fetchall()]
            for order, qid in enumerate(remaining_ids):
                conn.execute(
                    "UPDATE question_set_items SET sort_order=? "
                    "WHERE question_set_id=? AND question_id=?",
                    (order, set_id, qid),
                )

            # 当前进行中的会话是答题页正在看的题集：同步移除这道题及其作答、即时判定、手写草稿。
            open_sessions = [r[0] for r in conn.execute(
                "SELECT id FROM practice_sessions WHERE question_set_id=? "
                "AND status IN ('in_progress','paused')", (set_id,)
            ).fetchall()]
            removed_session_items = 0
            for session_id in open_sessions:
                item_ids = [r[0] for r in conn.execute(
                    "SELECT id FROM practice_session_items "
                    "WHERE session_id=? AND question_id=?", (session_id, question_id)
                ).fetchall()]
                if not item_ids:
                    continue
                marks = ",".join("?" for _ in item_ids)
                for table in (
                    "practice_answer_drafts", "practice_item_settlements", "practice_item_drafts",
                ):
                    conn.execute(
                        f"DELETE FROM {table} WHERE session_item_id IN ({marks})", item_ids
                    )
                conn.execute(
                    f"DELETE FROM practice_session_items WHERE id IN ({marks})", item_ids
                )
                removed_session_items += len(item_ids)

                # 进行中会话也按题集顺序重排，保证答题页题号和题集题号一致。
                session_items = conn.execute(
                    "SELECT id,question_id FROM practice_session_items "
                    "WHERE session_id=? ORDER BY sort_order,id", (session_id,)
                ).fetchall()
                conn.execute(
                    "UPDATE practice_session_items SET sort_order=sort_order+? WHERE session_id=?",
                    (offset, session_id),
                )
                order_by_question = {qid: order for order, qid in enumerate(remaining_ids)}
                next_extra = len(remaining_ids)
                for item_id, qid in session_items:
                    order = order_by_question.get(qid)
                    if order is None:
                        order = next_extra
                        next_extra += 1
                    conn.execute(
                        "UPDATE practice_session_items SET sort_order=? WHERE id=?",
                        (order, item_id),
                    )
                conn.execute(
                    "UPDATE practice_sessions SET item_count="
                    "(SELECT COUNT(*) FROM practice_session_items WHERE session_id=?) "
                    "WHERE id=?", (session_id, session_id),
                )
                settle_mode = conn.execute(
                    "SELECT settle_mode FROM practice_sessions WHERE id=?", (session_id,)
                ).fetchone()[0]
                if settle_mode == "immediate":
                    counts = conn.execute(
                        "SELECT COALESCE(SUM(result!='unanswered'),0),"
                        "COALESCE(SUM(result='correct'),0),COALESCE(SUM(result='wrong'),0) "
                        "FROM practice_item_settlements WHERE session_id=?", (session_id,)
                    ).fetchone()
                    conn.execute(
                        "UPDATE practice_sessions SET answered_count=?,correct_count=?,wrong_count=? "
                        "WHERE id=?", (*counts, session_id),
                    )

            stamp = now_ts()
            conn.execute(
                "UPDATE question_sets SET updated_at=? WHERE id=?", (stamp, set_id)
            )
            conn.commit()
            return ok({
                "operation": "question_set_remove_question",
                "question_set_id": set_id,
                "question_number": position,
                "question_id": question_id,
                "question_count": len(remaining_ids),
                "removed_session_items": removed_session_items,
                "historical_records_preserved": True,
                "verified": True,
            })

    def _create_question_set(self):
        """POST /question-sets：用已有题目拼一套题集（题目本身走 POST /questions）。

        题集身份由 new_id 生成，不按标题哈希；同标题可以并存（删一套再出一套是常态）。
        只收题库里现存的、未归档的题：任一 id 不存在整批不写，返回 404 + missing。
        """
        body = self._body()
        subject_id = body.get("subject_id")
        title = body.get("title")
        question_ids = body.get("question_ids")
        source = body.get("source") or "manual"
        difficulty = body.get("difficulty")

        if not isinstance(subject_id, str) or not subject_id.strip():
            return fail(400, "subject_id 必填", error_code="SUBJECT_REQUIRED")
        if not isinstance(title, str) or not title.strip():
            return fail(400, "title 必填", error_code="TITLE_REQUIRED")
        title = title.strip()
        if len(title) > 100:
            return fail(400, "title 超长（最多 100 字）", error_code="TITLE_TOO_LONG")
        if source not in CREATE_SOURCES:
            return fail(400, f"source 必须是 {'/'.join(sorted(CREATE_SOURCES))} 之一",
                        error_code="INVALID_SOURCE")
        if difficulty is not None and difficulty not in DIFFICULTIES:
            return fail(400, "difficulty 必须是 low/medium/high 或 null",
                        error_code="INVALID_DIFFICULTY")
        if not isinstance(question_ids, list) or not question_ids:
            return fail(400, "question_ids 必填：非空的题目 id 数组", error_code="QUESTIONS_REQUIRED")
        if any(not isinstance(qid, str) or not qid.strip() for qid in question_ids):
            return fail(400, "question_ids 里的每一项都必须是非空字符串", error_code="INVALID_QUESTION_ID")
        question_ids = [qid.strip() for qid in question_ids]
        if len(set(question_ids)) != len(question_ids):
            return fail(400, "question_ids 里不能有重复题目", error_code="DUPLICATE_QUESTION")
        if len(question_ids) > 200:
            return fail(400, "一套题集最多 200 题", error_code="TOO_MANY_QUESTIONS")

        stamp = now_ts()
        with with_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if not conn.execute("SELECT 1 FROM subjects WHERE id=?", (subject_id,)).fetchone():
                conn.rollback()
                return fail(404, "科目不存在", error_code="SUBJECT_NOT_FOUND", written=False)
            marks = ",".join("?" for _ in question_ids)
            found = {
                r[0] for r in conn.execute(
                    f"SELECT id FROM questions WHERE id IN ({marks}) AND deleted_at IS NULL",
                    question_ids,
                ).fetchall()
            }
            missing = [qid for qid in question_ids if qid not in found]
            if missing:
                conn.rollback()
                return fail(404, f"题目不存在：{', '.join(missing)}", error_code="QUESTION_NOT_FOUND",
                            missing=missing, written=False)
            # 科目不一致的题会让统计与薄弱点归错科目，直接拦下。
            wrong_subject = [
                r[0] for r in conn.execute(
                    f"SELECT id FROM questions WHERE id IN ({marks}) AND subject_id<>?",
                    (*question_ids, subject_id),
                ).fetchall()
            ]
            if wrong_subject:
                conn.rollback()
                return fail(400, f"题目不属于该科目：{', '.join(wrong_subject)}",
                            error_code="SUBJECT_MISMATCH", mismatch=wrong_subject, written=False)

            set_id = new_id("set")
            conn.execute(
                "INSERT INTO question_sets(id,subject_id,title,source,status,created_at,updated_at,difficulty) "
                "VALUES(?,?,?,?,'ready',?,?,?)",
                (set_id, subject_id, title, source, stamp, stamp, difficulty),
            )
            for order, qid in enumerate(question_ids):
                conn.execute(
                    "INSERT INTO question_set_items(question_set_id,question_id,sort_order) VALUES(?,?,?)",
                    (set_id, qid, order),
                )
            conn.commit()
            return ok({"operation": "question_set_create", "written": True, "verified": True,
                       "question_set": {"id": set_id, "subject_id": subject_id, "title": title,
                                        "source": source, "difficulty": difficulty,
                                        "question_count": len(question_ids),
                                        "question_ids": question_ids}})

    def _delete_question_set(self, id):
        with with_db() as conn:
            # 先删关联项再删题集，避免外键约束阻止父记录删除。
            conn.execute("DELETE FROM question_set_items WHERE question_set_id=?", (id,))
            c = conn.execute("DELETE FROM question_sets WHERE id=?", (id,))
            if c.rowcount == 0:
                return fail(404, "题集不存在")
            conn.commit()
            return ok({})

    def _rename_question_sets(self):
        """批量改题集标题：只动显示名，题集与题目身份一律不变。

        题集 id 与题目 id 都不改（改名不是重建题集），所以题目、作答、
        统计、历史快照全部原地保留；历史记录页显示的题集名来自
        practice_sessions.question_set_title，会话快照一并同步，避免
        同一套题在题库页和记录页出现两个名字。
        """
        body = self._body()
        items = body.get("sets")
        if not isinstance(items, list) or not items:
            return fail(400, "sets 必填：[{id, title}] 形式的批量改名列表")
        if len(items) > 200:
            return fail(400, "一次最多改 200 个题集")
        pairs = []
        for index, item in enumerate(items):
            if not isinstance(item, dict):
                return fail(400, f"sets[{index}] 必须是对象")
            set_id = item.get("id")
            title = item.get("title")
            if not isinstance(set_id, str) or not set_id.strip():
                return fail(400, f"sets[{index}].id 必填")
            if not isinstance(title, str) or not title.strip():
                return fail(400, f"sets[{index}].title 必填")
            title = title.strip()
            if len(title) > 100:
                return fail(400, f"sets[{index}].title 超长（最多 100 字）")
            pairs.append((set_id.strip(), title))
        # 同一批次里出现两个同名题集会让题库页和恢复练习按标题找题集时挑错，
        # 直接拦下；与库内其它题集同名不拦（删一套再出一套是题库常态）。
        titles = [t for _, t in pairs]
        if len(set(titles)) != len(titles):
            return fail(400, "同一次批量改名里不能有两个题集改成同一个名字")
        stamp = now_ts()
        with with_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            renamed = []
            missing = []
            for set_id, title in pairs:
                row = conn.execute(
                    "SELECT title FROM question_sets WHERE id=?", (set_id,)
                ).fetchone()
                if not row:
                    missing.append(set_id)
                    continue
                old_title = row[0]
                if old_title == title:
                    renamed.append({"id": set_id, "title": title, "old_title": old_title, "changed": False})
                    continue
                conn.execute(
                    "UPDATE question_sets SET title=?,updated_at=? WHERE id=?", (title, stamp, set_id)
                )
                # 会话里的题集名是快照：历史记录页按它显示，题集改名后一并跟上。
                conn.execute(
                    "UPDATE practice_sessions SET question_set_title=? WHERE question_set_id=?", (title, set_id)
                )
                renamed.append({"id": set_id, "title": title, "old_title": old_title, "changed": True})
            if missing:
                conn.rollback()
                return fail(404, f"题集不存在：{', '.join(missing)}", error_code="QUESTION_SET_NOT_FOUND",
                            missing=missing, written=False)
            conn.commit()
            return ok({"operation": "question_set_rename", "written": True,
                       "renamed": renamed, "renamed_count": sum(1 for r in renamed if r["changed"])})
