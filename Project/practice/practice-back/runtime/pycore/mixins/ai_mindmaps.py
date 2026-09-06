"""AI-facing CRUD for Practice mindmap materials."""
from __future__ import annotations

import hashlib

from ..util import fail, json_encode, json_loads, new_id, now_ts, ok, with_db


class AIMindmapsMixin:
    """Expose mindmap CRUD without making AI callers know storage details."""

    def _mindmap_payload(self, value):
        if isinstance(value, str):
            value = json_loads(value)
        if not isinstance(value, dict):
            raise ValueError("content 必须是思维导图对象")
        if value.get("type", "mindmap") != "mindmap":
            raise ValueError("content.type 必须是 mindmap")
        nodes = value.get("nodes")
        if not isinstance(nodes, list) or not nodes:
            raise ValueError("思维导图至少需要一个节点")
        ids = [n.get("id") for n in nodes if isinstance(n, dict)]
        if len(ids) != len(nodes) or any(not isinstance(node_id, str) or not node_id.strip() for node_id in ids):
            raise ValueError("每个节点都必须有非空字符串 id")
        if len(set(ids)) != len(ids):
            raise ValueError("节点 id 不能重复")
        node_ids = set(ids)
        roots = value.get("roots")
        if not isinstance(roots, list):
            roots = [n["id"] for n in nodes if not n.get("parent_id")]
        if not roots or any(root not in node_ids for root in roots):
            raise ValueError("roots 必须引用存在的节点")
        for node in nodes:
            if not isinstance(node, dict):
                raise ValueError("nodes 的每一项必须是对象")
            parent_id = node.get("parent_id")
            if parent_id is not None and parent_id not in node_ids:
                raise ValueError(f"节点 parent_id 不存在：{parent_id}")
        normalized = dict(value)
        normalized["type"] = "mindmap"
        normalized["schema_version"] = value.get("schema_version", 1)
        normalized["roots"] = roots
        normalized["nodes"] = nodes
        return normalized

    def _mindmap_dto(self, row):
        return {
            "id": row[0], "title": row[1], "remark": row[2],
            "category": row[3], "material_type": row[4],
            "content": json_loads(row[5], {}), "revision": row[6],
            "created_at": row[7], "updated_at": row[8],
        }

    def _list_ai_mindmaps(self):
        with with_db() as conn:
            rows = conn.execute(
                "SELECT id,title,remark,category,material_type,revision,created_at,updated_at "
                "FROM materials WHERE material_type='mindmap' AND deleted_at IS NULL "
                "ORDER BY category,updated_at DESC,title"
            ).fetchall()
            return ok({"mindmaps": [{
                "id": r[0], "title": r[1], "remark": r[2], "category": r[3],
                "material_type": r[4], "revision": r[5], "created_at": r[6], "updated_at": r[7],
            } for r in rows]})

    def _get_ai_mindmap(self, mindmap_id):
        with with_db() as conn:
            row = conn.execute(
                "SELECT id,title,remark,category,material_type,content,revision,created_at,updated_at "
                "FROM materials WHERE id=? AND material_type='mindmap' AND deleted_at IS NULL",
                (mindmap_id,),
            ).fetchone()
            if not row:
                return fail(404, "思维导图不存在")
            return ok({"mindmap": self._mindmap_dto(row)})

    def _create_ai_mindmap(self):
        body = self._body()
        title = body.get("title")
        if not isinstance(title, str) or not title.strip():
            return fail(400, "title 必填")
        content = self._mindmap_payload(body.get("content"))
        mindmap_id = body.get("id") or new_id("mindmap")
        now = now_ts()
        payload = json_encode(content)
        content_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        with with_db() as conn:
            if conn.execute("SELECT 1 FROM materials WHERE id=?", (mindmap_id,)).fetchone():
                return fail(409, "思维导图 id 已存在")
            conn.execute(
                "INSERT INTO materials(id,title,remark,material_type,category,content,revision,content_hash,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?)",
                (mindmap_id, title.strip(), body.get("remark", ""), "mindmap",
                 body.get("category", "其他"), payload, 1, content_hash, now, now),
            )
            conn.commit()
            result = self._get_ai_mindmap(mindmap_id)
            result["written"] = True
            return result

    def _update_ai_mindmap(self, mindmap_id):
        body = self._body()
        content = self._mindmap_payload(body.get("content"))
        now = now_ts()
        payload = json_encode(content)
        content_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        with with_db() as conn:
            row = conn.execute(
                "SELECT revision,title,remark,category FROM materials "
                "WHERE id=? AND material_type='mindmap' AND deleted_at IS NULL",
                (mindmap_id,),
            ).fetchone()
            if not row:
                return fail(404, "思维导图不存在")
            expected = body.get("expected_revision")
            if expected is not None and expected != row[0]:
                return fail(409, "思维导图版本已变化，请先重新读取", {"current_revision": row[0]})
            title = body.get("title", row[1])
            if not isinstance(title, str) or not title.strip():
                return fail(400, "title 必须是非空字符串")
            next_revision = row[0] + 1
            conn.execute(
                "UPDATE materials SET title=?,remark=?,category=?,content=?,revision=?,content_hash=?,updated_at=? WHERE id=?",
                (title.strip(), body.get("remark", row[2]), body.get("category", row[3]),
                 payload, next_revision, content_hash, now, mindmap_id),
            )
            conn.commit()
            refreshed = conn.execute(
                "SELECT id,title,remark,category,material_type,content,revision,created_at,updated_at "
                "FROM materials WHERE id=?", (mindmap_id,)
            ).fetchone()
            return ok({"written": True, "mindmap": self._mindmap_dto(refreshed)})

    def _delete_ai_mindmap(self, mindmap_id):
        body = self._body()
        now = now_ts()
        with with_db() as conn:
            row = conn.execute(
                "SELECT revision FROM materials WHERE id=? AND material_type='mindmap' AND deleted_at IS NULL",
                (mindmap_id,),
            ).fetchone()
            if not row:
                return fail(404, "思维导图不存在")
            expected = body.get("expected_revision")
            if expected is not None and expected != row[0]:
                return fail(409, "思维导图版本已变化，请先重新读取", {"current_revision": row[0]})
            conn.execute("UPDATE materials SET deleted_at=?,updated_at=? WHERE id=?", (now, now, mindmap_id))
            conn.commit()
            return ok({"written": True, "deleted": True, "id": mindmap_id})
