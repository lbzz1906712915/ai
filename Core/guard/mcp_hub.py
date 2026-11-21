"""守护中枢 MCP（stdio）：把工具面 `/v1/*` 桥成 MCP 工具，供 AI 侧调用。

这是 AI 侧唯一入口的前半段——后半段是守护进程自己的工具路由。桥本身不做业务：
工具清单来自守护 `guard/tools.py::capabilities()`（唯一真相源），调用只是把 MCP 实参
翻成 GET query / POST body 再转发回环 HTTP，响应原样透出。

2026-11-15（P3.5）：从 Node 实现（原 `mcp-hub/server.mjs`）改为 Python，换来两件事：

- 清单在守护没起来时也能拿到：先问运行中的守护（HTTP，最新），问不到就直接 import
  `guard.tools` 读本地清单。旧实现在守护不在线时以 0 个工具启动，只能靠重启桥恢复。
- 少一跳进程与服务：Agent 侧不必再依赖 Node 运行时，也不再维护一份独立的桥代码。

协议：stdio 上的换行分隔 JSON-RPC（MCP），只走 initialize / tools/list / tools/call / ping。
每个请求一个线程处理（长任务如 B 站转写不阻塞 ping），写 stdout 串行加锁；
日志一律走 stderr——stdout 只能是 JSON-RPC。

回包口径（2026-11-20 用户定）：MCP 一侧只说重要的，不搬全文。默认压掉 600 字以上的字符串
（正文类字段放宽到 4000 字，技能正文 16000 字）、列表只留前 20 项、去掉信封里的 `data` 副本，
并在截断处写「要全文传 full=true」；调用方显式 full=true 才原样透出。读类工具默认让守护走
精简档（lean=1：目录一篇一行路由句、命中只回摘要、取文只回首段），同一请求 10 分钟内重发
只回上次结果的开头（refresh=true 可强制重发）。失败回执单独一档（6000 字），排障证据不能被摘要吃掉。
"""
import hashlib
import json
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from guard import config

PROTOCOL_FALLBACK = '2024-11-05'
SERVER_INFO = {'name': 'guard-mcp-hub', 'version': '2.0.0'}
CALL_TIMEOUT = 900                      # 秒；最长的一类是 B 站整段转写（上限 840s）
MANIFEST_TTL = 300                      # 清单保鲜：守护侧加了接口，5 分钟内自动跟随
BASE = f'http://{config.LOOPBACK}:{config.TOOL_PORT}'


# ---- 拦截规则：与 loop-fuse 插件共用 agents/opencode/gates.json ----
# 两侧管的对象不同（这边管 guard_* MCP 工具，插件管 read/edit/glob/shell），
# 但阈值和门槛是同一件事，所以规则数据只写一份（2026-11-21 用户定）。
# 读不到文件就用内置默认：拦截不能因为缺文件而失效。
# 热加载：改 gates.json 后不必换新 MCP 桥进程，下一次 tools/call 就按新规则判
# （判据只看 mtime，变了才重读；读坏了保留上一份可用规则，不静默回落默认）。
GATES_FILE = config.AI_ROOT / 'agents' / 'opencode' / 'gates.json'

_DEFAULT_DEDUP = {'mcpTtlSec': 600, 'mcpKeep': 200, 'mcpHeadChars': 600}
_DEFAULT_GATE = {
    'requireSearchBeforeWrite': True,
    'unlockTool': 'search',
    'message': {
        'ok': False,
        'gated': '本会话尚未检索，有副作用的工具已被桥拦截',
        'how': '先调 guard_search（必须带 source 指定检索类型：doc/memory/code/component/skill/api/tool），成功后重试本工具',
    },
}


def _log(message):
    sys.stderr.write(f'guard-mcp-hub: {message}\n')
    sys.stderr.flush()


def _load_gates():
    """读规则文件；失败回默认，并只在 stderr 提醒一次（stdout 只能是 JSON-RPC）。"""
    try:
        with open(GATES_FILE, encoding='utf-8') as fh:
            parsed = json.load(fh)
        if not isinstance(parsed, dict):
            raise ValueError('规则文件不是对象')
        return parsed
    except Exception as exc:              # noqa: BLE001 - 缺文件/坏 JSON 都走默认
        _log(f'规则文件不可用({exc})，拦截回落到内置默认：{GATES_FILE}')
        return {}


def _gates_mtime():
    try:
        return GATES_FILE.stat().st_mtime
    except OSError:
        return 0.0


_GATES = _load_gates()
_GATES_MTIME = _gates_mtime()
_GATES_LOCK = threading.Lock()
_DEDUP_CFG = {**_DEFAULT_DEDUP, **(_GATES.get('dedup') or {})}
_GATE_CFG = {**_DEFAULT_GATE, **(_GATES.get('gate') or {})}
_GATE_MSG = _GATE_CFG.get('message') or _DEFAULT_GATE['message']


def _refresh_gates():
    """文件 mtime 变了就重读，把新值写回模块级配置（每次 tools/call 调一次）。

    多线程下用锁；读坏了就保留上一份可用规则——静默换成默认值，等于改错一个逗号
    就把拦截削弱一半，比不生效危险。
    """
    global _GATES, _GATES_MTIME, _DEDUP_CFG, _GATE_CFG, _GATE_MSG
    stamp = _gates_mtime()
    if not stamp or stamp == _GATES_MTIME:
        return
    with _GATES_LOCK:
        if stamp == _GATES_MTIME:           # 等锁期间别的线程已经换过
            return
        fresh = _load_gates()
        if not fresh:
            _log(f'规则文件重读失败，继续沿用上一份：{GATES_FILE}')
            return
        _GATES = fresh
        _GATES_MTIME = stamp
        _DEDUP_CFG = {**_DEFAULT_DEDUP, **(_GATES.get('dedup') or {})}
        _GATE_CFG = {**_DEFAULT_GATE, **(_GATES.get('gate') or {})}
        _GATE_MSG = _GATE_CFG.get('message') or _DEFAULT_GATE['message']
    _log(f'规则文件已热载：{GATES_FILE}')


# ---- 清单 -> MCP 工具定义 ----

def tool_name(cap):
    """工具名：清单里已带 mcpTool 就用它（生成规则只有 tools.py 一份）。"""
    name = cap.get('mcpTool')
    if name:
        return name
    slug = ''.join(ch if ch.isalnum() else '_' for ch in str(cap.get('id') or ''))
    return 'guard_' + slug.rstrip('_')


def prop_types(prop):
    """JSON Schema 属性 -> 声明类型列表（含 oneOf/anyOf 变体）。"""
    if not isinstance(prop, dict):
        return []
    variants = prop.get('oneOf') if isinstance(prop.get('oneOf'), list) else prop.get('anyOf')
    if isinstance(variants, list):
        out = []
        for item in variants:
            for kind in prop_types(item):
                if kind not in out:
                    out.append(kind)
        return out
    declared = prop.get('type')
    if isinstance(declared, list):
        return [k for k in dict.fromkeys(declared) if isinstance(k, str)]
    if isinstance(declared, str):
        return [declared]
    return []


def legacy_schema_from_params(params):
    """旧目录（没有 schema）的兜底：由 params 描述拼一个粗略的 object schema。"""
    props, required = {}, []
    for key, value in (params or {}).items():
        if isinstance(value, list):
            props[key] = {'type': 'string', 'enum': value}
            required.append(key)
        elif isinstance(value, dict):
            # 嵌套子参数摊平成顶层：GET 拼 query、POST 拼 body 都是平铺键；
            # 子参数里的"必填"是条件必填（如 q 仅 kind=search 时），不进全局 required
            for sub, desc in value.items():
                if isinstance(desc, str) and sub not in props:
                    props[sub] = {'type': 'string', 'description': f'[{key}] {desc}'}
        elif isinstance(value, str):
            props[key] = {'type': 'string', 'description': value}
            if '必填' in value:
                required.append(key)
    schema = {'type': 'object', 'properties': props}
    if required:
        schema['required'] = list(dict.fromkeys(required))
    return schema


def schema_for(cap):
    declared = cap.get('schema')
    if isinstance(declared, dict):
        schema = {'type': 'object', 'properties': declared.get('properties') or {}}
        if isinstance(declared.get('required'), list) and declared['required']:
            schema['required'] = declared['required']
        if declared.get('additionalProperties') is False:
            schema['additionalProperties'] = False
        return schema
    return legacy_schema_from_params(cap.get('params'))


# ---- 回包口径：MCP 只送重要信息，全文必须显式要 ----
# 2026-11-20 用户定：默认截断长文本、长列表只列前若干项，并在截断处写明「要全文传 full=true」。
# 理由是本会话实测 MCP 回包 24.6 万字符，大半是重复信封、整段主张正文与 60 行 UP-TO-DATE。
TEXT_LIMIT = 600            # 单个字符串默认保留的字符数
BODY_TEXT_LIMIT = 4000      # 正文类字段（content/markdown…）单独放宽：按段取数时会超过 600 字
SKILL_BODY_LIMIT = 16000    # 技能正文就是执行说明，默认按全文给（也给到硬上限）
LIST_LIMIT = 20             # 长列表默认保留的项数
HARD_LIMIT = 16000          # 压缩后仍超过这个长度，再降一档（300 字 / 8 项）
# 失败回执是排障的唯一证据，压到 600 字就没法用了：单独给一档更宽的额度（仍可 full=true 要全量）
ERROR_TEXT_LIMIT = 6000
ERROR_LIST_LIMIT = 50
_TRANSPORT_KEYS = frozenset(('schemaVersion', 'requestId', 'fetchedAt', 'service', 'operation'))
_BODY_KEYS = frozenset(('content', 'markdown', 'body', 'text', 'snippet'))
_FULL_PROP = {
    'type': 'boolean',
    'description': 'true=回完整原文（默认截断摘要、列表前 20 项）',
}
_REFRESH_PROP = {
    'type': 'boolean',
    'description': 'true=忽略 10 分钟去重，强制重发',
}


def _condense(value, text_limit=TEXT_LIMIT, list_limit=LIST_LIMIT, body_limit=BODY_TEXT_LIMIT):
    """把回包压成「结论 + 定位信息」：长文本截断、长列表留头部、去掉纯传输字段。"""
    if isinstance(value, dict):
        return {key: _condense(item, body_limit if key in _BODY_KEYS else text_limit,
                              list_limit, body_limit)
                for key, item in value.items() if key not in _TRANSPORT_KEYS}
    if isinstance(value, list):
        out = [_condense(item, text_limit, list_limit, body_limit) for item in value[:list_limit]]
        if len(value) > list_limit:
            out.append(f'…（另有 {len(value) - list_limit} 项；要全文传 full=true）')
        return out
    if isinstance(value, str) and len(value) > text_limit:
        return (value[:text_limit]
                + f'…（已截断，共 {len(value)} 字符；要全文传 full=true）')
    return value


def _accepts_full(schema):
    """所有工具都接受 full（默认精要）与 refresh（读类去重逃生门）。"""
    props = dict(schema.get('properties') or {})
    props.setdefault('full', dict(_FULL_PROP))
    props.setdefault('refresh', dict(_REFRESH_PROP))
    schema = dict(schema)
    schema['properties'] = props
    return schema


def describe(cap, schema):
    gate = '（有副作用·调用前本会话须先执行 guard(op="search")）' \
        if _GATE_CFG.get('requireSearchBeforeWrite', False) else '（有副作用）'
    head = f"[{cap.get('method')} {cap.get('path')}] {cap.get('id')}" + (
        '（只读）' if cap.get('readOnly') else gate)
    lines = [head]
    if cap.get('summary'):
        lines.append(cap['summary'])
    props = schema.get('properties') or {}
    required = set(schema.get('required') or [])
    if props:
        lines.append('参数：')
        for name, prop in props.items():
            prop = prop if isinstance(prop, dict) else {}
            kind = '|'.join(prop_types(prop)) or 'string'
            desc = f" — {prop['description']}" if prop.get('description') else ''
            lines.append(f"- {name}{'（必填）' if name in required else ''}: {kind}{desc}")
    return '\n'.join(lines)


def _meta_for(cap, schema):
    return {'id': cap.get('id'), 'method': cap.get('method'), 'path': cap.get('path'),
            'readOnly': bool(cap.get('readOnly')), 'schema': schema,
            'typed': bool(cap.get('schema')), 'legacy': not cap.get('schema')}


def build_tools(caps):
    """逐能力一个工具（旧口径）。网关模式下只用作别名表与自测，不再进 tools/list。"""
    out = []
    for cap in caps:
        if cap.get('mcp') is False:
            continue
        schema = _accepts_full(schema_for(cap))
        out.append({
            'name': tool_name(cap),
            'description': describe(cap, schema),
            'inputSchema': schema,
            'meta': _meta_for(cap, schema),
        })
    return out


# ---- 单一网关（2026-11-21 用户定） ----
# 22 个具名工具的定义共 21777 字符，每轮请求都要重发一遍，约 1 万 token 固定开销。
# 现在只暴露 1 个工具 guard：op=能力 id、args=该能力的参数，清单降到约 1.5 千字符。
# 旧工具名（guard_market_query 等）仍可在 tools/call 里直接调用——技能与文档里的写法不用改。
GATEWAY_NAME = 'guard'
HELP_OP = 'help'


BRIEF_NAMES = {
    'opencode.sessions.list': '列会话',
    'opencode.session.digest': '读会话正文',
    'opencode.session.delete': '删会话',
}


def _op_brief(cap):
    """一行摘要：功能名（取 summary 头一截）+ 必带参数名。可选参数不在这里列，走 op=help。

    2026-11-22 用户定：清单只留「id、几个字的功能、必带的参数」，
    其余说明一律不进常驻上下文——每轮都要重发，写多了就是白烧。
    """
    cid = cap['id']
    # summary 头一截够短就直接用；少数名字被前缀占满，给它一个准话
    head = BRIEF_NAMES.get(cid) or re.split(
        r'[：:（(，,。；;/]', str(cap.get('summary') or '').strip(), maxsplit=1)[0].strip()[:10]
    schema = schema_for(cap)
    props = schema.get('properties') or {}
    required = [k for k in (schema.get('required') or []) if k in props]
    return f"{head} {' '.join(k + '*' for k in required)}".strip()


def build_gateway(caps):
    # 常驻清单只列 listed 的：慢活/低频活仍在 index 里可按 id 调，只是不占每轮上下文
    live = [cap for cap in caps if cap.get('mcp') is not False and cap.get('listed') is not False]
    rows = [f"{cap['id']}: {_op_brief(cap)}" for cap in live]
    desc = ('op=能力 id，args=参数，*=必填；细节用 op="help"，长正文 full=true。\n'
            + '\n'.join(rows))
    return {
        'name': GATEWAY_NAME,
        'description': desc,
        'inputSchema': {
            'type': 'object',
            'properties': {
                'op': {'type': 'string', 'description': '能力 id，或 help（查某项参数说明）'},
                'args': {'type': 'object', 'description': '该能力的参数对象；可带 full=true 要完整回包'},
            },
            'required': ['op'],
        },
        'meta': {'gateway': True, 'ops': [cap['id'] for cap in live]},
    }


def build_capability_index(caps):
    """网关的解析表：能力 id 与旧工具名都指向同一份 meta。"""
    index, legacy = {}, {}
    for cap in caps:
        if cap.get('mcp') is False:
            continue
        schema = schema_for(cap)
        index[cap['id']] = _meta_for(cap, schema)
        legacy[tool_name(cap)] = cap['id']
    return index, legacy


class Manifest:
    """工具清单缓存：守护在线走 HTTP（最新），守护不在线退回本地代码（不再是空清单）。"""

    def __init__(self):
        self.tools = []
        self.by_name = {}
        self.index = {}
        self.legacy = {}
        self.fetched_at = 0.0
        self.lock = threading.Lock()

    # ---- 两个来源 ----

    @staticmethod
    def _fetch_http():
        with urllib.request.urlopen(f'{BASE}/v1/catalog?kind=capabilities', timeout=15) as res:
            body = json.loads(res.read().decode('utf-8'))
        return ((body.get('data') or {}).get('capabilities')) or []

    @staticmethod
    def _local():
        from guard import tools as gateway
        return gateway.capabilities()

    def refresh(self, force=False):
        with self.lock:
            if not force and self.tools and time.monotonic() - self.fetched_at < MANIFEST_TTL:
                return
            try:
                caps = self._fetch_http()
                source = 'daemon'
            except Exception as exc:            # noqa: BLE001  守护不在线是常态，不抛给客户端
                if self.tools:
                    # 失败节流：沿用上次清单，半程后再试，别每来一个请求就打一次上游
                    self.fetched_at = time.monotonic() - MANIFEST_TTL / 2
                    _log(f'清单刷新失败({exc})，沿用上次清单')
                    return
                try:
                    caps = self._local()
                    source = 'local'
                except Exception as local_exc:  # noqa: BLE001
                    _log(f'清单拉取失败({exc})；本地清单也不可用({local_exc})')
                    return
            if not caps:
                _log('守护与本地清单都为空，继续沿用上次清单')
                return
            gateway = build_gateway(caps)
            index, legacy = build_capability_index(caps)
            if not gateway or not index:
                return
            self.tools = [gateway]
            self.by_name = {gateway['name']: gateway}
            self.index = index
            self.legacy = legacy
            self.fetched_at = time.monotonic()
            _log(f'网关已刷新 {len(index)} 项能力（来源 {source}）')

    def resolve(self, name):
        """工具名 → (meta, 网关参数否)。认网关名与旧具名工具两种写法。"""
        if name in (GATEWAY_NAME, 'guard_hub'):
            return None, True
        cap_id = self.legacy.get(name, name)
        meta = self.index.get(cap_id)
        return (meta, False) if meta else (None, False)


# ---- 实参转发 ----

def path_param_names(path):
    """路径模板里的参数名（`/api/v1/units/{id}` -> id）。"""
    out, buf, inside = [], '', False
    for ch in str(path or ''):
        if ch == '{':
            inside, buf = True, ''
        elif ch == '}' and inside:
            inside = False
            if buf:
                out.append(buf)
            buf = ''
        elif inside:
            buf += ch
    return out


def coerce_value(name, value, types):
    """按声明类型转发实参：只有 array/object 才解析 JSON，自由文本原样透传。"""
    if value is None:
        return None
    if not types:
        return value
    if 'boolean' in types:
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            text = value.strip().lower()
            if text == 'true':
                return True
            if text == 'false':
                return False
        raise ValueError(f'{name} 必须是布尔值 true/false')
    if 'integer' in types or 'number' in types:
        if isinstance(value, bool):
            raise ValueError(f'{name} 必须是数字')
        if isinstance(value, (int, float)):
            return value
        if isinstance(value, str) and value.strip():
            try:
                return float(value) if '.' in value else int(value)
            except ValueError:
                pass
        raise ValueError(f'{name} 必须是数字')
    if 'array' in types and 'object' not in types:
        if isinstance(value, list):
            return value
        if isinstance(value, str):
            try:
                parsed = json.loads(value)
                if isinstance(parsed, list):
                    return parsed
            except ValueError:
                pass
        raise ValueError(f'{name} 必须是数组')
    if 'object' in types or 'array' in types:
        if isinstance(value, (dict, list)):
            return value
        if isinstance(value, str):
            try:
                parsed = json.loads(value)
                if isinstance(parsed, (dict, list)):
                    return parsed
            except ValueError:
                pass
        raise ValueError(f'{name} 必须是对象或数组')
    return value


def _encode(value):
    """query 里的一格：布尔压成 true/false，结构化数据压成紧凑 JSON。"""
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, separators=(',', ':'))
    return str(value)


def _quote(text):
    return urllib.parse.quote(str(text), safe='')


# 精简档：守护侧按 lean=1 只回路由句/标题树/首段；search 默认就不带正文，full 才 detail=1
LEAN_IDS = frozenset(('memory.search', 'docs.get', 'skill.get'))


def call_capability(meta, args):
    """把一次 MCP 调用翻成一次 HTTP 请求，返回 (is_error, payload)。"""
    args = dict(args or {})
    # full / refresh 是桥自己的开关：默认让守护走精简档，显式 full=true 才要整篇
    full = bool(args.pop('full', False))
    args.pop('refresh', None)
    cap_id = meta.get('id')
    if cap_id in LEAN_IDS:
        if full:
            args.pop('lean', None)
            if cap_id == 'memory.search':
                args['whole'] = True     # 记忆取整篇：lean 关掉后由 whole 决定是否给全文
        else:
            args.setdefault('lean', True)
    elif cap_id == 'search' and full:
        # 记忆正文（file=）走 whole 取整篇；全源检索走 detail 带命中的那一节
        if (args.get('file') or '').strip():
            args['whole'] = True
        else:
            args['detail'] = True
    elif cap_id == 'system.help' and full:
        # 桥的 full 是「回原文」的口径，而 /help 默认只回菜单：
        # 要全量接口必须把 full 落到守护侧，否则 full=true 只解掉了截断、还是菜单。
        args['full'] = True
    schema = meta.get('schema') or {'type': 'object', 'properties': {}}
    props = schema.get('properties') or {}
    in_path = path_param_names(meta.get('path'))
    url = BASE + str(meta.get('path') or '')
    rest = {}
    for key, value in (args or {}).items():
        if value is None:
            continue
        if key in in_path:
            url = url.replace('{' + key + '}', _quote(value))
            continue
        rest[key] = value
    body = None
    if meta.get('method') == 'GET':
        pairs = []
        for key, value in rest.items():
            coerced = coerce_value(key, value, prop_types(props.get(key)))
            if coerced is None:
                continue
            if meta.get('legacy') and isinstance(coerced, str) and coerced.strip().startswith('{'):
                # 旧目录（守护端未升级）没有类型声明：值为 JSON 字符串时按旧约定摊平进 query
                try:
                    flat = json.loads(coerced)
                except ValueError:
                    flat = None
                if isinstance(flat, dict):
                    for sub, sub_value in flat.items():
                        if sub_value is not None and not isinstance(sub_value, (dict, list)):
                            pairs.append((sub, _encode(sub_value)))
                    continue
            pairs.append((key, _encode(coerced)))
        if pairs:
            url += '?' + urllib.parse.urlencode(pairs)
    else:
        payload = {}
        for key, value in rest.items():
            if meta.get('legacy') and isinstance(value, str) and value.strip()[:1] in ('[', '{'):
                try:
                    payload[key] = json.loads(value)
                    continue
                except ValueError:
                    pass
            coerced = coerce_value(key, value, prop_types(props.get(key)))
            if coerced is None:
                continue
            payload[key] = coerced
        body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    request = urllib.request.Request(url, data=body, method='POST' if body is not None else 'GET')
    if body is not None:
        request.add_header('Content-Type', 'application/json')
    try:
        with urllib.request.urlopen(request, timeout=CALL_TIMEOUT) as res:
            text, ok = res.read().decode('utf-8', 'replace'), True
    except urllib.error.HTTPError as exc:
        text, ok = exc.read().decode('utf-8', 'replace'), False
    try:
        payload = json.loads(text)
    except ValueError:
        payload = {'ok': ok, 'raw': text[:4000]}
    return (not ok), payload


# ---- JSON-RPC over stdio ----

_ENVELOPE_KEYS = frozenset(('schemaVersion', 'ok', 'requestId', 'operation', 'service',
                            'fetchedAt', 'warnings', 'error', 'data'))


def _compact(payload):
    """Envelope 的 `data` 与顶层平铺副本是同一份内容，MCP 只送平铺那份，体积直接减半。

    工具面把 payload 同时放在 `data` 和顶层（方便取数），AI 侧两份都读等于白烧一半 token。
    只在确有平铺副本时去掉 `data`；顶层没副本（如整个响应就是一个 list）时原样返回。
    """
    if not isinstance(payload, dict) or not isinstance(payload.get('data'), dict):
        return payload
    if not set(payload) - _ENVELOPE_KEYS:
        return payload
    return {key: value for key, value in payload.items() if key != 'data'}


# ---- 回包去重：同一只读请求 10 分钟内重发，回上次结果的开头（2026-11-20 用户定） ----
# 阈值来自 gates.json 的 dedup 节（与插件共用一份规则），缺文件时用 _DEFAULT_DEDUP。
# 每次用时现读 _DEDUP_CFG（而不是 import 时算成常量），否则热加载改阈值对这个进程无效。


def _dedupe_ttl():
    return _DEDUP_CFG['mcpTtlSec']           # 秒；小于这个间隔的同一请求视为重复


def _dedupe_keep():
    return _DEDUP_CFG['mcpKeep']             # 缓存条数上限，超了先清最旧的一批


def _dedupe_head():
    return _DEDUP_CFG['mcpHeadChars']        # 去重时仍然回上次结果的开头这么多字符


class Bridge:
    def __init__(self, out, manifest=None):
        self.out = out
        self.manifest = manifest or Manifest()
        self.memory_searched = False
        self.write_lock = threading.Lock()
        self.cache = {}
        self.cache_lock = threading.Lock()

    # ---- 去重缓存 ----

    @staticmethod
    def _cache_key(name, args):
        try:
            blob = json.dumps(args, ensure_ascii=False, sort_keys=True, default=str)
        except (TypeError, ValueError):
            return None
        return name + '|' + hashlib.sha1(blob.encode('utf-8')).hexdigest()

    def _cache_get(self, key):
        with self.cache_lock:
            hit = self.cache.get(key)
            if not hit:
                return None
            stamp, text = hit
            if time.monotonic() - stamp > _dedupe_ttl():
                self.cache.pop(key, None)
                return None
            return text

    def _cache_put(self, key, text):
        with self.cache_lock:
            keep = _dedupe_keep()
            if len(self.cache) >= keep:
                for old in sorted(self.cache, key=lambda k: self.cache[k][0])[:keep // 4]:
                    self.cache.pop(old, None)
            self.cache[key] = (time.monotonic(), text)

    @staticmethod
    def _cache_result(text):
        head_chars = _dedupe_head()
        head = text[:head_chars]
        tail = '' if len(text) <= head_chars else '\n…（下面还有，已省）'
        note = (f'[去重] 同一请求 {_dedupe_ttl() // 60} 分钟内已调过，结果未变，这次只回上次的开头：\n'
                + head + tail + '\n（要原样重发传 refresh=true；要全文传 full=true）')
        return {'content': [{'type': 'text', 'text': note}], 'isError': False}

    def send(self, message):
        line = json.dumps(message, ensure_ascii=False) + '\n'
        with self.write_lock:
            self.out.write(line)
            self.out.flush()

    def reply(self, rid, result):
        self.send({'jsonrpc': '2.0', 'id': rid, 'result': result})

    def reply_error(self, rid, code, message):
        self.send({'jsonrpc': '2.0', 'id': rid, 'error': {'code': code, 'message': message}})

    def _help_payload(self, wanted=''):
        """op=help：列能力与参数。带 wanted 就只给那一项的完整参数说明。"""
        if wanted:
            meta = self.manifest.index.get(wanted, self.manifest.index.get(self.manifest.legacy.get(wanted, '')))
            if meta is None:
                return {'ok': False, 'error': f'未知能力: {wanted}', 'ops': sorted(self.manifest.index)}
            cap = {'id': meta['id'], 'method': meta['method'], 'path': meta['path'],
                   'readOnly': meta['readOnly'], 'schema': _accepts_full(meta['schema'])}
            return {'ok': True, 'op': meta['id'], 'call': describe(cap, cap['schema']),
                    'example': {'op': meta['id'], 'args': {}}}
        return {'ok': True,
                'how': 'guard(op="能力 id", args={...})；本接口 op="help" 且 args={"op":"能力 id"} 看单项参数',
                'ops': sorted(self.manifest.index)}

    def _text_result(self, payload, is_error, full=False, body_limit=BODY_TEXT_LIMIT):
        if full:
            body = payload
        elif is_error:
            # 排障需要原始证据：只去掉信封副本，别把 stderr 掐到 600 字
            body = _condense(_compact(payload), ERROR_TEXT_LIMIT, ERROR_LIST_LIMIT, ERROR_TEXT_LIMIT)
        else:
            body = _condense(_compact(payload), TEXT_LIMIT, LIST_LIMIT, body_limit)
        text = json.dumps(body, ensure_ascii=False, indent=2)
        if not full and not is_error and len(text) > HARD_LIMIT:
            # 条目多到 600 字/20 项还压不住：再降一档，宁可少给也要保住「结论先到」
            text = json.dumps(_condense(_compact(payload), 300, 8, body_limit),
                              ensure_ascii=False, indent=2)
        if not full and len(text) > HARD_LIMIT:
            # full=true 是「回原文」的口径，再砍一刀等于没让步：显式要全量就整篇给
            text = text[:HARD_LIMIT] + '\n…（回包超过上限，已截断；要全文传 full=true）'
        return {'content': [{'type': 'text', 'text': text}], 'isError': bool(is_error)}

    def handle(self, req):
        method = req.get('method')
        rid = req.get('id')
        params = req.get('params') or {}
        if method == 'initialize':
            self.reply(rid, {'protocolVersion': params.get('protocolVersion') or PROTOCOL_FALLBACK,
                             'capabilities': {'tools': {}}, 'serverInfo': dict(SERVER_INFO)})
            return
        if method in ('notifications/initialized', 'notifications/cancelled'):
            return
        if method == 'ping':
            self.reply(rid, {})
            return
        if method == 'tools/list':
            self.manifest.refresh()
            self.reply(rid, {'tools': [{'name': t['name'], 'description': t['description'],
                                        'inputSchema': t['inputSchema']}
                                       for t in self.manifest.tools]})
            return
        if method == 'tools/call':
            name = params.get('name')
            # 规则文件改过就重读（只看 mtime），改完不必重启 MCP 桥
            _refresh_gates()
            self.manifest.refresh()
            arguments = dict(params.get('arguments') or {})
            meta, is_gateway = self.manifest.resolve(name)
            op = str(arguments.pop('op', '') or '').strip() if is_gateway else ''
            if is_gateway:
                if not op:
                    self.reply_error(rid, -32602,
                                     f'{GATEWAY_NAME} 需要 op（能力 id，取值为 '
                                     f'{", ".join(sorted(self.manifest.index)[:8])} …）；'
                                     f'op="help" 查某项参数说明')
                    return
                if op == HELP_OP:
                    wanted = str((arguments.get('args') or {}).get('op') or '').strip() \
                        if isinstance(arguments.get('args'), dict) else ''
                    self.reply(rid, self._text_result(self._help_payload(wanted), False, True))
                    return
                meta = self.manifest.index.get(op, self.manifest.index.get(self.manifest.legacy.get(op, '')))
                # args 支持两种写法：{"op":x,"args":{...}} 或 {"op":x, ...平铺参数}，两种都收
                nested = arguments.pop('args', None)
                if isinstance(nested, dict):
                    arguments = {**nested, **arguments}
                elif nested is not None:
                    self.reply_error(rid, -32602, 'args 必须是对象（该能力的参数）')
                    return
                if meta is None:
                    self.reply_error(rid, -32602,
                                     f'未知能力: {op}（op="help" 不带 args 可列出全部能力与参数）')
                    return
            if meta is None:
                self.reply_error(rid, -32602, f'未知工具: {name}')
                return
            # 解锁口径（2026-11-21 用户定「MCP 非强制调用」）：规则文件的 gate 开关
            # requireSearchBeforeWrite 置 false 后不再强制先检索，写类工具直接可用；
            # 仍想保留旧口径就把该开关改回 true（与插件共用同一份 gates.json）。
            if meta['id'] == _GATE_CFG.get('unlockTool'):
                self.memory_searched = True
            elif (
                _GATE_CFG.get('requireSearchBeforeWrite', False)
                and not meta['readOnly']
                and not self.memory_searched
            ):
                self.reply(rid, self._text_result(_GATE_MSG, True))
                return
            try:
                args = arguments
                full = bool(args.get('full'))
                refresh = bool(args.get('refresh'))
                key = None
                if meta['readOnly'] and not full and not refresh:
                    # 键要按能力 id 算：网关模式下工具名恒为 guard，只按名字算会把不同 op 混成同一条
                    key = self._cache_key(meta['id'], args)
                    cached = self._cache_get(key) if key else None
                    if cached:
                        self.reply(rid, self._cache_result(cached))
                        return
                is_error, payload = call_capability(meta, args)
            except Exception as exc:            # noqa: BLE001  调用失败也回一条可读结果
                full = False
                key = None
                is_error, payload = True, {'ok': False, 'error': f'{type(exc).__name__}: {exc}'}
            result = self._text_result(payload, is_error, full,
                                       SKILL_BODY_LIMIT if meta['id'] == 'skill.get' else BODY_TEXT_LIMIT)
            if key and not is_error:
                self._cache_put(key, result['content'][0]['text'])
            self.reply(rid, result)
            return
        if rid is not None:
            self.reply_error(rid, -32601, f'不支持的方法: {method}')

    def serve(self, stdin):
        workers = []
        for line in stdin:
            line = line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except ValueError:
                continue
            worker = threading.Thread(target=self._handle_safely, args=(message,), daemon=True)
            worker.start()
            workers.append(worker)
            if len(workers) > 64:               # 长跑会话：清掉已完成的句柄，别无限堆
                workers = [w for w in workers if w.is_alive()]
        # stdin 关闭（宿主退出）：等在跑的请求收尾，否则进程先走、回包丢失
        for worker in workers:
            worker.join()

    def _handle_safely(self, message):
        rid = message.get('id')
        try:
            self.handle(message)
        except Exception as exc:                # noqa: BLE001  协议层异常不能让桥进程死掉
            if rid is not None:
                self.reply_error(rid, -32603, f'{type(exc).__name__}: {exc}')


def main():
    for stream in (sys.stdin, sys.stdout):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except (AttributeError, ValueError):
            pass
    bridge = Bridge(sys.stdout)
    bridge.manifest.refresh(force=True)
    if not bridge.manifest.index:
        _log('0 项能力启动：守护与本地清单都不可用，恢复后 5 分钟内自动重试')
    bridge.serve(sys.stdin)


if __name__ == '__main__':
    main()
