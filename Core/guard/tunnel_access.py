"""隧道逐接口放行表：一条接口一个开关，默认按「手机真的会调」校准。

为什么要有它：隧道把 8888 直接挂到公网，而守护里既有给人用的管理接口，也有只给
AI/脚本用的工具接口。用户要的是「接口行上一个开关，开了就能从外网调，关了就只在本机」，
不是按路径写死的特例。所以放行状态落盘、由接口页的开关改，闸门只查这一张表。

默认值 DEFAULT_ON 是 2026-12-16 按客户端源码校准的结果：扫 App（方寸/浏览器）的 Kotlin
与 H5 页里真实发出的请求，命中的接口才默认开；只给电脑上 AI/运维用的（安装包、运行时修复、
重启、分享、模型增删、联网搜索抓取）一律默认关。加新接口默认关——确认手机会不会在外网
点它，再决定开不开。

状态文件写的是完整清单（不是增量）：删掉文件就回到 DEFAULT_ON；改一次就整表落盘，
之后以文件为准。ALWAYS_ON 是不受开关控制的连接与自述入口，否则出门在外改错一条就再也连不回来。
"""
import datetime
import json
import pathlib
import re
import threading

from . import config

DEFAULT_ON = frozenset({
    # 自述与首页：App 启动先探这几条（跨机写记忆默认关：外部电脑直接调会破坏记忆结构，
    # 改由它把上下文总结回来，本机守护写）
    'GET /api/v1/discovery',
    'GET /api/v1/snapshot',
    'GET /api/v1/tools',
    'GET /api/v1/api-docs',
    'GET /api/v1/api-docs/md',
    'GET /api/v1/memory',
    # 受管单元与进程：首页/排班页列单元、启停动作、关进程、看磁盘
    'GET /api/v1/units',
    'GET /api/v1/units/{id}',
    'POST /api/v1/units/{id}/actions/{verb}',
    'GET /api/v1/asset-graph',
    'GET /api/v1/mac/processes',
    'POST /api/v1/mac/processes/close',
    'GET /api/v1/mac/volume',
    'POST /api/v1/mac/volume',
    # 日志：日志页与实时流
    'GET /api/v1/logs',
    'GET /api/v1/logs/detail',
    'GET /api/v1/logs/stream',
    # 文件：手机读写电脑文件、上传、压缩、预览
    'GET /api/v1/files',
    'GET /api/v1/files/content',
    'GET /api/v1/files/preview',
    'GET /api/v1/files/raw',
    'GET /api/v1/files/zip-list',
    'GET /api/v1/files/zip-entry',
    'POST /api/v1/files/upload',
    'POST /api/v1/files/rename',
    'POST /api/v1/files/delete',
    'POST /api/v1/files/write',
    'POST /api/v1/files/compress',
    # 规则、技能、设置、模型清单、密钥、额度基线
    'GET /api/v1/rules',
    'POST /api/v1/rules/edit',
    'POST /api/v1/rules/delete',
    'GET /api/v1/skills',
    'GET /api/v1/skills/{name}',
    'GET /api/v1/settings',
    'POST /api/v1/settings',
    'GET /api/v1/models',
    'GET /api/v1/providers/credentials',
    'GET /api/v1/quota/baseline',
    'POST /api/v1/quota/baseline',
    # 语音听写：出门在外也用手机说话
    'POST /api/v1/asr/warm',
    'POST /api/v1/asr/dictate',
    'GET /api/v1/asr/hotwords',
    'POST /api/v1/asr/hotwords',
    # Bridge 聊天（App 的会话页，防串 APP 要靠它拿自己的列表）
    'GET /api/v1/bridge/sessions',
    'GET /api/v1/bridge/session',
    'POST /api/v1/bridge/session/delete',
    'POST /api/v1/bridge/session/fork',
    'POST /api/v1/bridge/session/lock',
    'POST /api/v1/bridge/prompt',
    'POST /api/v1/bridge/abort',
    'POST /api/v1/bridge/revert',
    'POST /api/v1/bridge/compact',
    'GET /api/v1/bridge/model',
    'POST /api/v1/bridge/model',
    'GET /api/v1/bridge/inbox',
    'POST /api/v1/bridge/inbox/remove',
    'GET /api/v1/bridge/events',
    'POST /api/v1/bridge/question/reply',
    'POST /api/v1/bridge/question/reject',
    'POST /api/v1/bridge/permission/reply',
    'GET /api/v1/chat/events',
    'GET /api/v1/chat/snapshot',
    'POST /api/v1/voice/stop',
    # 浏览器：书签与下载
    'GET /api/v1/browser/bookmarks',
    'POST /api/v1/browser/bookmarks/save',
    'POST /api/v1/browser/bookmarks/delete',
    'POST /api/v1/browser/download',
    # 密钥夹
    'GET /api/v1/vault/items',
    'POST /api/v1/vault/token',
    'POST /api/v1/vault/item',
    'POST /api/v1/vault/item/save',
    # 漫剧 H5（手机 WebView 里跑，取数全在本机）
    'GET /api/v1/manju/follows',
    'GET /api/v1/manju/search',
    'POST /api/v1/manju/follow',
    'POST /api/v1/manju/unfollow',
    'POST /api/v1/manju/ack',
    'POST /api/v1/manju/check',
    'POST /api/v1/manju/covers',
    # 隧道自身：总览、签到、逐接口开关（App 的接口页要能改）
    'GET /api/v1/tunnel/overview',
    'POST /api/v1/tunnel/checkin',
    'POST /api/v1/tunnel/route',
    # H5 容器页
    'GET /api/v1/h5/tools',
    'GET /api/v1/h5/pull',
})

# 连接探测、接口清单与开关本身不受开关控制：关掉就再也改不回来。
ALWAYS_ON = frozenset({
    'GET /api/v1/discovery',
    'GET /api/v1/api-docs',
    'GET /api/v1/api-docs/md',
    'POST /api/v1/tunnel/route',
})

_LOCK = threading.RLock()
_CACHE = {'stamp': None, 'allowed': None}
_PATTERNS = {}


def _state_file():
    return pathlib.Path(config.TUNNEL_ACCESS_FILE).expanduser()


def _split(key):
    method, _, path = str(key or '').strip().partition(' ')
    return method.upper(), path.strip()


def _pattern(path):
    """把 `{id}` 这类占位符变成一段路径，开关按模板开、按真实路径命中。"""
    hit = _PATTERNS.get(path)
    if hit is None:
        parts = re.split(r'\{[^/]+\}', path)
        hit = re.compile('^' + '[^/]+'.join(re.escape(part) for part in parts) + '$')
        _PATTERNS[path] = hit
    return hit


def _read_file():
    try:
        raw = json.loads(_state_file().read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    items = raw.get('allowed') if isinstance(raw, dict) else None
    if not isinstance(items, list):
        return None
    return {str(item).strip() for item in items if str(item or '').strip()}


def _allowed_set():
    """完整放行清单；文件不存在或坏了就回默认快照，不把接口全关死。"""
    path = _state_file()
    try:
        stat = path.stat()
        stamp = (stat.st_mtime_ns, stat.st_size)
    except OSError:
        return set(DEFAULT_ON)
    if _CACHE['stamp'] == stamp:
        return set(_CACHE['allowed'])
    values = _read_file()
    if values is None:
        return set(DEFAULT_ON)
    _CACHE['stamp'] = stamp
    _CACHE['allowed'] = values
    return set(values)


def allowed(method, path):
    """这条接口能不能从隧道进来：先看固定入口，再按 METHOD + 路径模板匹配。"""
    method = str(method or '').upper()
    path = str(path or '')
    if f'{method} {path}' in ALWAYS_ON:
        return True
    for item in _allowed_set():
        m, p = _split(item)
        if m == method and _pattern(p).match(path):
            return True
    return False


def locked(method, path):
    """不受开关控制的接口：App 里显示为固定开。"""
    return f"{str(method or '').upper()} {path}" in ALWAYS_ON


def state_of(method, path):
    return {'tunnel': allowed(method, path), 'tunnelLocked': locked(method, path)}


def _registry_keys():
    """合法路由只能是登记过的（管理面 + 工具面），不让开关表变成任意路径白名单。"""
    from . import control as _control
    from . import tools as _tools
    routes = _control.control_help()['routes'] + _tools.tool_routes()['routes']
    return {f"{str(r['method']).upper()} {r['path']}" for r in routes}


def set_route(method, path, flag):
    """改一条接口的开关并整表落盘；返回改后的状态。"""
    method = str(method or '').strip().upper()
    path = str(path or '').strip()
    key = f'{method} {path}'
    if key not in _registry_keys():
        raise ValueError(f'没有这条接口：{key}')
    if locked(method, path):
        raise ValueError(f'{key} 是连接/自述入口，固定开着，不能关')
    with _LOCK:
        values = _allowed_set()
        if flag:
            values.add(key)
        else:
            values.discard(key)
        path_file = _state_file()
        path_file.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            'allowed': sorted(values),
            'updated': datetime.datetime.now().strftime('%Y-%m-%dT%H:%M:%S'),
        }
        tmp = path_file.with_name(path_file.name + '.tmp')
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        tmp.replace(path_file)
        stat = path_file.stat()
        _CACHE['stamp'] = (stat.st_mtime_ns, stat.st_size)
        _CACHE['allowed'] = values
    return state_of(method, path)
