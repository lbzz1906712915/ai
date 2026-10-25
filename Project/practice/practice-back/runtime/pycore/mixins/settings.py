"""用户设置（跨端持久化的偏好，不是本机浏览器状态）。

口径：偏好走接口，不走 localStorage——换端、换浏览器都要一致。
目前只有一项：答题结算模式
- ``deferred``（默认）：老口径，交卷时统一结算；
- ``immediate``：翻过一道题就当场判分并落库。
"""
from ..util import fail, now_ts, ok, with_db

SETTLE_MODES = ("deferred", "immediate")
DEFAULT_SETTLE_MODE = "deferred"

# 允许落库的设置项：键 → 取值口径。
SETTINGS_KEYS = ("settle_mode",)


def _normalize(key, value):
    if key == "settle_mode":
        return "immediate" if value == "immediate" else "deferred"
    return None


class SettingsMixin:
    def _settings(self):
        with with_db() as conn:
            rows = conn.execute("SELECT key,value FROM practice_settings").fetchall()
            stored = {r[0]: r[1] for r in rows}
        settings = {"settle_mode": DEFAULT_SETTLE_MODE}
        if stored.get("settle_mode") in SETTLE_MODES:
            settings["settle_mode"] = stored["settle_mode"]
        return ok({"settings": settings})

    def _save_settings(self):
        body = self._body()
        updates = []
        for key in SETTINGS_KEYS:
            if key not in body:
                continue
            value = _normalize(key, body.get(key))
            if value is None:
                return fail(400, "设置项取值无效", error_code="INVALID_SETTING")
            updates.append((key, value))
        if not updates:
            return fail(400, "没有可保存的设置项", error_code="NO_SETTING")
        stamp = now_ts()
        with with_db() as conn:
            for key, value in updates:
                conn.execute(
                    "INSERT INTO practice_settings(key,value,updated_at) VALUES(?,?,?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at",
                    (key, value, stamp),
                )
            conn.commit()
            rows = conn.execute("SELECT key,value FROM practice_settings").fetchall()
        stored = {r[0]: r[1] for r in rows}
        settings = {"settle_mode": DEFAULT_SETTLE_MODE}
        if stored.get("settle_mode") in SETTLE_MODES:
            settings["settle_mode"] = stored["settle_mode"]
        return ok({"settings": settings, "saved": True})
