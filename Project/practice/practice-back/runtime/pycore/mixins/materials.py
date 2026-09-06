"""Materials handlers."""
from ..util import (
    fail, json_encode, json_loads, material_edge_dto, material_node_dto,
    now_ts, ok, with_db,
)


class MaterialsMixin:
    def _list_materials(self):
        with with_db() as conn:
            rows = conn.execute(
                "SELECT id,title,remark,material_type,category,revision,created_at,updated_at "
                "FROM materials WHERE deleted_at IS NULL ORDER BY category,updated_at DESC,title"
            ).fetchall()
            return ok({"materials": [{
                "id": r[0], "title": r[1], "remark": r[2],
                "material_type": r[3], "category": r[4], "revision": r[5],
                "created_at": r[6], "updated_at": r[7],
            } for r in rows]})

    def _get_material(self, id):
        with with_db() as conn:
            row = conn.execute(
                "SELECT id,title,remark,material_type,category,content,revision,created_at,updated_at "
                "FROM materials WHERE id=? AND deleted_at IS NULL",
                (id,)
            ).fetchone()
            if not row:
                return fail(404, "资料不存在")
            content = json_loads(row[5])
            return ok({
                "material": {
                    "id": row[0],
                    "title": row[1],
                    "remark": row[2],
                    "material_type": row[3],
                    "category": row[4],
                    "content": content,
                    "revision": row[6],
                    "created_at": row[7],
                    "updated_at": row[8],
                }
            })

    def _save_material(self, id):
        body = self._body()
        now = now_ts()
        content = body.get("content", "{}")
        if isinstance(content, dict):
            content = json_encode(content)
        with with_db() as conn:
            current = conn.execute("SELECT category FROM materials WHERE id=?", (id,)).fetchone()
            category = body.get("category")
            if category is None:
                category = current[0] if current else "其他"
            conn.execute(
                "INSERT INTO materials(id,title,remark,material_type,category,content,revision,content_hash,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
                "title=excluded.title,remark=excluded.remark,material_type=excluded.material_type,"
                "category=excluded.category,content=excluded.content,revision=excluded.revision,updated_at=excluded.updated_at",
                (id, body["title"], body.get("remark", ""), body.get("material_type", "normal"),
                 category, content, body.get("expected_revision", 1) + 1, "", now, now))
            conn.commit()
            return ok({})
