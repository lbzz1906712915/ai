"""Shared helpers for the practice backend.

Consolidates the timestamp / id / response / json helpers that were previously
top-level functions of practice_backend.py, and adds a ``with_db()`` context
manager to remove the repeated ``conn = db(); try: ... finally: conn.close()``
boilerplate scattered across every handler.
"""
import datetime
import gzip
import json
import sqlite3
import uuid

from . import config

# 响应体小于该字节数时不压缩：gzip 自身的开销比省下的流量更贵。
GZIP_MIN_BYTES = 860


def now_ts():
    return datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")


def today():
    return datetime.datetime.utcnow().strftime("%Y-%m-%d")


def new_id(prefix="id"):
    return f"{prefix}-{uuid.uuid4().hex}"


def json_encode(value):
    """JSON-encode a value for storage in a TEXT column (ensure_ascii=False)."""
    return json.dumps(value, ensure_ascii=False)


def json_loads(value, default=None):
    """Tolerant JSON parse for a TEXT column; falls back to ``default``."""
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except Exception:
        return default


def ratio(n, d):
    return 0.0 if d == 0 else round(n / d, 4)


def ok(data):
    return {"ok": True, **data}


def fail(code, error, detail=None, error_code=None, **extra):
    """唯一的失败响应形状。

    - ``error`` 与 ``message`` 恒为同一句人话：前端只读 error，AI 侧读 message；
    - ``error_code`` 供调用方按分支处理，只有能给出机器码时才带；
    - ``detail`` / ``errors`` / ``written`` 等附加字段原样并入。
    """
    payload = {"ok": False, "error": error, "message": error}
    if error_code:
        payload["error_code"] = error_code
    if detail is not None:
        payload["detail"] = detail
    # 附加字段（常来自请求体 splat）不得顶掉契约字段，否则前端读不到错误。
    payload.update({k: v for k, v in extra.items() if k not in ("ok", "error", "message")})
    return code, payload


def _accepts_gzip(handler):
    return "gzip" in (handler.headers.get("Accept-Encoding") or "").lower()


def send_json(handler, code, data):
    raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
    # API 日志按这条记录响应正文；体积在此记下，避免日志再把大对象序列化一遍。
    handler._resp = {'status': code, 'out': data, 'bytes': len(raw)}
    body = raw
    encoded = False
    # 只对客户端明确支持 gzip 的大响应压缩；Vary 必带，避免缓存把两种变体混用。
    if len(body) >= GZIP_MIN_BYTES and _accepts_gzip(handler):
        body = gzip.compress(body, 6)
        encoded = True
    try:
        handler.send_response(code)
        handler.send_header("Content-Type", "application/json; charset=utf-8")
        handler.send_header("Content-Length", str(len(body)))
        handler.send_header("Cache-Control", "no-cache")
        handler.send_header("Vary", "Accept-Encoding")
        if encoded:
            handler.send_header("Content-Encoding", "gzip")
        handler.end_headers()
        if not getattr(handler, "_head_only", False):
            handler.wfile.write(body)
    except OSError:
        pass


def db():
    conn = sqlite3.connect(str(config.DB), timeout=5.0)
    # 每条连接都显式设置，避免不同调用路径行为不一致。
    # WAL 让并发读不再被写事务挡下（原先只靠数据文件遗留属性，重建库即退化）；
    # synchronous=NORMAL 在 WAL 下仍保证已提交事务断电不丢，只省去每次提交刷盘。
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.row_factory = sqlite3.Row
    return conn


class _DbScope:
    """Context manager that yields a connection and closes it on exit."""

    def __enter__(self):
        self._conn = db()
        return self._conn

    def __exit__(self, exc_type, exc, tb):
        self._conn.close()
        return False


def with_db():
    """Use as ``with with_db() as conn:`` — closes the connection afterwards."""
    return _DbScope()


def json_body(handler):
    # 已在 _capture_req_in 读过一次并缓存时直接复用，避免重复读取请求流。
    if getattr(handler, '_body_cache', None) is not None:
        return handler._body_cache
    # 读取阶段已判定非法时绝不再去读请求流：正文可能已被消费掉，
    # 再读会一直等下去，把一个坏客户端拖成一个卡死的服务线程。
    if getattr(handler, '_body_error', None):
        raise ValueError("请求体无效")
    raw_length = handler.headers.get("Content-Length", "0")
    try:
        length = int(raw_length)
    except (TypeError, ValueError):
        raise ValueError("请求体长度无效")
    if length < 0 or length > 2 * 1024 * 1024:
        raise ValueError("请求体过大")
    raw = handler.rfile.read(length) if length else b"{}"
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("请求体必须是有效 JSON")
    if not isinstance(body, dict):
        raise ValueError("请求体必须是 JSON 对象")
    handler._body_cache = body
    return body


# ---- row -> DTO mapping helpers -------------------------------------------
# These keep the "SELECT row tuple -> response dict" conversion in one place
# instead of being inlined in every handler.


def question_row_dto(r, options, assets):
    """Map a questions row plus its options/assets rows to the /questions DTO."""
    return {
        "id": r[0],
        "subject_id": r[1],
        "topic_id": r[2],
        "question_type": r[3],
        "stem": r[4],
        "stem_format": r[5],
        "explanation": r[6],
        "explanation_format": r[7],
        "weight": r[8],
        "revision": r[9],
        "created_at": r[10],
        "updated_at": r[11],
        "error_tags": json_loads(r[12], []),
        "plot_expressions": json_loads(r[13], []),
        "options": [{
            "id": o[0], "option_key": o[2], "content": o[3],
            "content_format": o[4], "is_correct": bool(o[5]), "sort_order": o[6],
        } for o in options],
        "assets": [{
            "role": a[0], "option_key": a[1], "path": a[2], "mime": a[3],
            "sort_order": a[4], "alt": a[5],
        } for a in assets],
    }


def subject_dto(r):
    return {
        "id": r[0], "name": r[1], "sort_order": r[2],
        "created_at": r[3], "updated_at": r[4],
    }


def topic_dto(r):
    return {
        "id": r[0], "subject_id": r[1], "name": r[2],
        "sort_order": r[3], "created_at": r[4], "updated_at": r[5],
    }
