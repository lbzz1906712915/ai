"""Questions handlers."""
from ..util import (
    fail, json_encode, new_id, now_ts, ok, question_row_dto, with_db,
)

_QUESTION_COLUMNS = (
    "id,subject_id,topic_id,question_type,stem,stem_format,explanation,"
    "explanation_format,weight,revision,created_at,updated_at,error_tags,plot_expressions"
)


class QuestionsMixin:
    def _load_question_row(self, conn, id):
        return conn.execute(
            f"SELECT {_QUESTION_COLUMNS} FROM questions WHERE id=? AND deleted_at IS NULL",
            (id,)
        ).fetchone()

    @staticmethod
    def _question_parts(conn, id):
        options = conn.execute(
            "SELECT id,question_id,option_key,content,content_format,is_correct,sort_order "
            "FROM question_options WHERE question_id=? ORDER BY sort_order,option_key", (id,)
        ).fetchall()
        assets = [a[1:] for a in conn.execute(
            "SELECT question_id,role,option_key,path,mime,sort_order,alt "
            "FROM question_assets WHERE question_id=? ORDER BY role,sort_order", (id,)
        ).fetchall()]
        return options, assets

    def _question_payload(self, conn, id):
        row = self._load_question_row(conn, id)
        options, assets = self._question_parts(conn, id)
        return question_row_dto(row, options, assets)

    def _list_questions(self, subject_id, topic_id):
        with with_db() as conn:
            if topic_id:
                rows = conn.execute(
                    f"SELECT {_QUESTION_COLUMNS} "
                    "FROM questions WHERE subject_id=? AND topic_id=? AND deleted_at IS NULL ORDER BY updated_at DESC",
                    (subject_id, topic_id)
                ).fetchall()
            else:
                rows = conn.execute(
                    f"SELECT {_QUESTION_COLUMNS} "
                    "FROM questions WHERE subject_id=? AND deleted_at IS NULL ORDER BY updated_at DESC",
                    (subject_id,)
                ).fetchall()
            ids = [r[0] for r in rows]
            options_by_q = {}
            assets_by_q = {}
            if ids:
                marks = ",".join("?" for _ in ids)
                option_rows = conn.execute(
                    "SELECT id,question_id,option_key,content,content_format,is_correct,sort_order "
                    f"FROM question_options WHERE question_id IN ({marks}) "
                    "ORDER BY question_id,sort_order,option_key", ids
                ).fetchall()
                asset_rows = conn.execute(
                    "SELECT question_id,role,option_key,path,mime,sort_order,alt "
                    f"FROM question_assets WHERE question_id IN ({marks}) "
                    "ORDER BY question_id,role,sort_order", ids
                ).fetchall()
                for option in option_rows:
                    options_by_q.setdefault(option[1], []).append(option)
                for asset in asset_rows:
                    assets_by_q.setdefault(asset[0], []).append(asset[1:])
            qs = []
            for r in rows:
                qs.append(question_row_dto(r, options_by_q.get(r[0], []), assets_by_q.get(r[0], [])))
            return ok({"questions": qs})

    @staticmethod
    def _write_question(conn, id, body, replace_options=True, replace_assets=True):
        now = now_ts()
        conn.execute(
            "INSERT INTO questions(id,subject_id,topic_id,question_type,stem,stem_format,"
            "explanation,explanation_format,weight,revision,created_at,updated_at,error_tags,plot_expressions) "
            "VALUES(?,?,?,?,?,?,?,?,?,1,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
            "subject_id=excluded.subject_id,topic_id=excluded.topic_id,"
            "question_type=excluded.question_type,stem=excluded.stem,stem_format=excluded.stem_format,"
            "explanation=excluded.explanation,explanation_format=excluded.explanation_format,"
            "weight=excluded.weight,revision=revision+1,updated_at=excluded.updated_at,error_tags=excluded.error_tags,"
            "plot_expressions=excluded.plot_expressions",
            (id, body["subject_id"], body.get("topic_id"), body["question_type"],
             body["stem"], body.get("stem_format", "plain"),
             body.get("explanation", ""), body.get("explanation_format", "plain"),
             body.get("weight", 1), now, now,
             json_encode(body.get("error_tags", [])),
             json_encode(body.get("plot_expressions", []))))
        if replace_options:
            conn.execute("DELETE FROM question_options WHERE question_id=?", (id,))
            for i, opt in enumerate(body.get("options", [])):
                oid = opt.get("id") or new_id("option")
                conn.execute(
                    "INSERT INTO question_options(id,question_id,option_key,content,content_format,is_correct,sort_order) "
                    "VALUES(?,?,?,?,?,?,?)",
                    (oid, id, opt["option_key"], opt["content"],
                     opt.get("content_format", "plain"),
                     1 if opt.get("is_correct") else 0,
                     opt.get("sort_order", i)))
        if replace_assets:
            conn.execute("DELETE FROM question_assets WHERE question_id=?", (id,))
            for i, a in enumerate(body.get("assets", [])):
                aid = a.get("id") or new_id("asset")
                conn.execute(
                    "INSERT INTO question_assets(id,question_id,option_key,role,path,mime,sort_order,alt) VALUES(?,?,?,?,?,?,?,?)",
                    (aid, id, a.get("option_key"), a["role"], a["path"],
                     a.get("mime", ""), a.get("sort_order", i), a.get("alt", "")))

    def _save_question(self):
        """POST /questions：新建或按 id 整体覆盖保存（options/assets 必须整组提供）。

        已归档（deleted_at 非空）的题视为不存在：保存不复活归档题，返回 404。
        """
        body = self._body()
        id = body.get("id") or new_id("question")
        with with_db() as conn:
            archived = conn.execute(
                "SELECT 1 FROM questions WHERE id=? AND deleted_at IS NOT NULL", (id,)
            ).fetchone()
            if archived:
                return fail(404, "题目不存在")
            self._write_question(conn, id, body)
            snapshot_sync = self._sync_question_snapshots(conn, id)
            conn.commit()
            return ok({"written": True, "question": self._question_payload(conn, id),
                       "snapshot_sync": {"refreshed": snapshot_sync["refreshed"],
                                         "recomputed": snapshot_sync["recomputed"]}})

    def _get_question(self, id):
        """GET /questions/{id}：查询单道题目（含选项与素材）。"""
        with with_db() as conn:
            if not self._load_question_row(conn, id):
                return fail(404, "题目不存在")
            return ok({"question": self._question_payload(conn, id)})

    def _update_question(self, id):
        """PUT /questions/{id}：局部更新；仅 body 中出现的字段会被修改。"""
        body = self._body()
        with with_db() as conn:
            row = self._load_question_row(conn, id)
            if not row:
                return fail(404, "题目不存在")
            current = question_row_dto(row, [], [])
            merged = {
                "subject_id": body.get("subject_id", current["subject_id"]),
                "topic_id": body["topic_id"] if "topic_id" in body else current["topic_id"],
                "question_type": body.get("question_type", current["question_type"]),
                "stem": body.get("stem", current["stem"]),
                "stem_format": body.get("stem_format", current["stem_format"]),
                "explanation": body.get("explanation", current["explanation"]),
                "explanation_format": body.get("explanation_format", current["explanation_format"]),
                "weight": body.get("weight", current["weight"]),
                "error_tags": body.get("error_tags", current["error_tags"]),
                "plot_expressions": body.get("plot_expressions", current["plot_expressions"]),
            }
            # options/assets 仅在显式提供时整组替换；必须原样透传给写入函数。
            for part in ("options", "assets"):
                if part in body:
                    merged[part] = body[part]
            self._write_question(conn, id, merged,
                                 replace_options="options" in body,
                                 replace_assets="assets" in body)
            snapshot_sync = self._sync_question_snapshots(conn, id)
            conn.commit()
            return ok({"written": True, "question": self._question_payload(conn, id),
                       "snapshot_sync": {"refreshed": snapshot_sync["refreshed"],
                                         "recomputed": snapshot_sync["recomputed"]}})

    def _archive_question(self, id):
        now = now_ts()
        with with_db() as conn:
            c = conn.execute("UPDATE questions SET deleted_at=? WHERE id=?", (now, id))
            conn.commit()
            if c.rowcount == 0:
                return fail(404, "题目不存在")
            return ok({})
