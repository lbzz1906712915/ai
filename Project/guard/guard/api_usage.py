"""接口调用热度：给「接口文档」页算每个接口的冷暖（蓝=冷清、红=红温）。

数据来源是两面钩子：管理面 control.Handler._flush_api_call、工具面 tools._access_log，
各调一次 record()。内存按 "METHOD path"（剥离 query、归一尾斜杠）计数，
每 60 秒脏刷盘 ~/.guard/api-usage.json（原子写），启动时 load() 恢复。

热度公式（0..1）：recency = exp(-距上次调用天数/10)，
volume = min(1, log1p(近7天调用数)/log1p(50))，heat = 0.5*recency + 0.5*volume。
"""
import math
import re
import threading
import time
import urllib.parse
from datetime import date, timedelta

from . import config, util

_PATH = config.STATE_DIR / 'api-usage.json'
_LOCK = threading.Lock()
_STOP = threading.Event()
_DATA = {}  # key -> {'total': int, 'last': 'YYYY-MM-DD', 'days': {'YYYY-MM-DD': int}}
_DIRTY = False
_DAY_KEEP = 30      # 日粒度只保留最近 30 天
_ENTRY_KEEP = 30    # 30 天没被调过的路径整条丢弃，防无界增长


def _norm(method, path):
    p = urllib.parse.urlparse(path or '').path or '/'
    if len(p) > 1:
        p = p.rstrip('/') or '/'
    return f'{(method or "GET").upper()} {p}'


def load():
    global _DATA
    raw = util.read_json_file(_PATH, default=None)
    if isinstance(raw, dict):
        with _LOCK:
            _DATA = {k: v for k, v in raw.items()
                     if isinstance(v, dict) and 'total' in v}


RECENT_KEEP = 10  # 每条接口留最近 10 笔调用（弹窗展示用）


def record(method, path, src=''):
    """两面钩子统一入口：一次调用记一笔，绝不抛（钩子在响应路径上）。

    src=调用来源（设备型号/本机），进最近调用记录供接口文档弹窗展示。
    """
    global _DIRTY
    try:
        key = _norm(method, path)
        now = time.strftime('%Y-%m-%d %H:%M:%S')
        today = now[:10]
        with _LOCK:
            e = _DATA.get(key)
            if e is None:
                e = _DATA[key] = {'total': 0, 'last': '', 'days': {}, 'recent': []}
            e['total'] = int(e.get('total', 0)) + 1
            e['last'] = today
            days = e.setdefault('days', {})
            days[today] = int(days.get(today, 0)) + 1
            rec = e.setdefault('recent', [])
            rec.insert(0, {'at': now, 'src': src or '本机'})
            del rec[RECENT_KEEP:]
            _DIRTY = True
    except Exception:
        pass


def _flush():
    global _DIRTY
    cutoff = (date.today() - timedelta(days=_ENTRY_KEEP)).isoformat()
    day_cut = (date.today() - timedelta(days=_DAY_KEEP)).isoformat()
    with _LOCK:
        stale = [k for k, v in _DATA.items() if (v.get('last') or '') < cutoff]
        for k in stale:
            _DATA.pop(k)
        for v in _DATA.values():
            days = v.get('days') or {}
            for d in [d for d in days if d < day_cut]:
                days.pop(d)
        snapshot = dict(_DATA)
    util.write_json_file(_PATH, snapshot)
    _DIRTY = False


def _flusher():
    while not _STOP.wait(60):
        if _DIRTY:
            try:
                _flush()
            except Exception:
                pass
    try:
        _flush()
    except Exception:
        pass


def start():
    load()
    threading.Thread(target=_flusher, daemon=True, name='guard-api-usage').start()


def stop():
    _STOP.set()


def _template_re(template):
    segs = re.split(r'(\{[^}]+\})', template)
    pattern = ''.join('([^/]+)' if s.startswith('{') else re.escape(s) for s in segs)
    return re.compile('^' + pattern + '$')


# 热度六档（2026-11-09 定）：阈值是**服务端单一口径**，首页「接口文档」卡的
# 「沸点/过热」计数与「接口文档」页的分档都从这里出；App 侧只做同表的显示拷贝，
# 改这里就等于改全站分档。每档是「小于上限」，最后一档不设上限。
HEAT_LEVELS = (("冰点", 0.12), ("过冷", 0.30), ("微冷", 0.50),
               ("微热", 0.70), ("过热", 0.86), ("沸点", None))


def heat_level(heat: float) -> int:
    """热度值落在第几档（0 起）。heat 一定在 0..1，越界按两端档收。"""
    for i, (_, cap) in enumerate(HEAT_LEVELS):
        if cap is None or heat < cap:
            return i
    return len(HEAT_LEVELS) - 1


def heat_counts(heats):
    """按档位汇总数量，返回 [{name, count}]，顺序与 HEAT_LEVELS 一致（前端按名字取）。"""
    counts = [0] * len(HEAT_LEVELS)
    for h in heats:
        counts[heat_level(float(h or 0))] += 1
    return [{'name': HEAT_LEVELS[i][0], 'count': counts[i]} for i in range(len(HEAT_LEVELS))]


def usage_for(method, template):
    """把一个带 {param} 的路由模板聚合到具体调用计数上。

    返回 {'total', 'lastUsed', 'recent7', 'heat'}；从未调用过 heat=0。
    """
    rx = _template_re(template)
    m = (method or 'GET').upper()
    today = date.today()
    week_cut = (today - timedelta(days=6)).isoformat()
    total = 0
    last = ''
    recent7 = 0
    recent = []
    with _LOCK:
        for key, e in _DATA.items():
            km, _, kp = key.partition(' ')
            if km != m or not rx.match(kp):
                continue
            total += int(e.get('total', 0))
            if (e.get('last') or '') > last:
                last = e.get('last') or ''
            for d, n in (e.get('days') or {}).items():
                if d >= week_cut:
                    recent7 += int(n)
            recent.extend(e.get('recent') or [])
    recent.sort(key=lambda x: x.get('at') or '', reverse=True)
    recent = recent[:RECENT_KEEP]
    if not last:
        return {'total': 0, 'lastUsed': None, 'recent7': 0, 'heat': 0.0, 'recent': []}
    days_since = max(0, (today - date.fromisoformat(last)).days)
    recency = math.exp(-days_since / 10.0)
    volume = min(1.0, math.log1p(recent7) / math.log1p(50))
    return {'total': total, 'lastUsed': last, 'recent7': recent7,
            'heat': round(0.5 * recency + 0.5 * volume, 3), 'recent': recent}
