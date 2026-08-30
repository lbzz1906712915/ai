"""健康探测（带短缓存）。

/status 被频繁查询时（App 开页、Web 刷新）每个端点在 TTL 内只真实探测一次，
避免把服务日志刷满 /health 行。看板对状态延迟不敏感，15s 足够。
"""
import time
import urllib.request

from . import runtime

HEALTH_TTL = 15
HEALTH_CACHE = {}


def healthy(url):
    now = time.monotonic()
    with runtime.LOCK:
        cached = HEALTH_CACHE.get(url)
        if cached and now - cached[0] < HEALTH_TTL:
            return cached[1]
    ok = False
    try:
        with urllib.request.urlopen(url, timeout=1.5) as r:
            ok = 200 <= r.status < 300
    except Exception:
        ok = False
    with runtime.LOCK:
        HEALTH_CACHE[url] = (now, ok)
    return ok
