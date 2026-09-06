"""Small HTTP client shared by maintenance tools; never opens Practice SQLite."""
import json
import urllib.error
import urllib.request


CONTROL_URL = "http://127.0.0.1:8888/status"


def _base_url():
    with urllib.request.urlopen(CONTROL_URL, timeout=5) as response:
        status = json.loads(response.read().decode("utf-8"))
    for service in status.get("services", {}).values():
        if service.get("name") == "Practice" and service.get("healthy") and service.get("port"):
            return f"http://127.0.0.1:{int(service['port'])}/api/v1/practice"
    raise RuntimeError("Practice service not found in unified service status")


def request(method, path, body=None):
    url = _base_url() + "/" + path.lstrip("/")
    headers = {"Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json"
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
    else:
        payload = None
    req = urllib.request.Request(url, data=payload, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            raw = response.read().decode("utf-8")
    except urllib.error.HTTPError as error:
        raw = error.read().decode("utf-8", errors="replace")
        try:
            detail = json.loads(raw)
        except json.JSONDecodeError:
            detail = {"error": raw or error.reason}
        raise RuntimeError(f"{method} {path} failed ({error.code}): {detail}") from error
    if not raw:
        return {"ok": True}
    result = json.loads(raw)
    if not result.get("ok", True):
        raise RuntimeError(f"{method} {path} failed: {result}")
    return result
