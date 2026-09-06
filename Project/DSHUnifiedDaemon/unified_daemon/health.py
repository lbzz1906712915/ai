"""健康探测（带短缓存）。

/status 被频繁查询时（App 开页、Web 刷新）每个端点在 TTL 内只真实探测一次，
避免把服务日志刷满 /health 行。看板对状态延迟不敏感，15s 足够。
"""
import threading
import time
import urllib.request

from . import runtime

HEALTH_TTL = 15
HEALTH_CACHE = {}


def probe_all(tasks):
    """并发执行探测 [(key, callable)]，返回 {key: 结果值}（缺失/异常记 False）。

    串行逐个探测各有 1.5s 超时：服务挂得越多 /status 越慢（6 个全挂最坏 9s），
    而它正是 App 每次开页必拉的接口。并发后总耗时只等于最慢一发（1.5s 封顶）。
    """
    results = {}
    lock = threading.Lock()

    def _run(key, fn):
        try:
            value = fn()
        except Exception:
            value = False
        with lock:
            results[key] = value

    threads = []
    for key, fn in tasks:
        th = threading.Thread(target=_run, args=(key, fn), daemon=True)
        th.start()
        threads.append(th)
    for th in threads:
        th.join(timeout=4)
    return results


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


def reachable(url):
    """可达即可（收到任何 HTTP 响应，含 401 token 门），供服务发现的 healthy 字段。

    Harness 根 URL 无 cookie 永远 401，healthy 的 2xx 语义会让壳认为路由全挂；
    鉴权由 3080 token 门自己负责，这里只回答"路由通不通"。
    """
    now = time.monotonic()
    key = f'reachable:{url}'
    with runtime.LOCK:
        cached = HEALTH_CACHE.get(key)
        if cached and now - cached[0] < HEALTH_TTL:
            return cached[1]
    ok = False
    try:
        req = urllib.request.Request(url, method='GET')
        with urllib.request.urlopen(req, timeout=1.5) as r:
            ok = True
    except urllib.error.HTTPError:
        ok = True  # 4xx/5xx 响应也算网络可达
    except Exception:
        ok = False
    with runtime.LOCK:
        HEALTH_CACHE[key] = (now, ok)
    return ok
