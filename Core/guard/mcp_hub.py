"""守护中枢 MCP（stdio）：把工具面 `/v1/*` 桥成 MCP 工具，供 AI 侧调用。

这是 AI 侧唯一入口的前半段——后半段是守护进程自己的工具路由。桥本身不做业务：
工具清单来自守护 `guard/tools.py::capabilities()`（唯一真相源），调用只是把 MCP 实参
翻成 GET query / POST body 再转发回环 HTTP，响应原样透出。

2026-11-22 用户定：常驻只留 `memory.write` 一条。检索摘掉是因为记忆库只有 40 篇 16 万字，
按关键词直接定位一遍 10 毫秒，而检索接口要求每个词同篇共现（AND），口语问法命中率只有一半——
常驻名单少一条就少一份每轮固定开销。

2026-11-15（P3.5）：从 Node 实现（原 `mcp-hub/server.mjs`）改为 Python，换来两件事：

- 清单在守护没起来时也能拿到：先问运行中的守护（HTTP，最新），问不到就直接 import
  `guard.tools` 读本地清单。旧实现在守护不在线时以 0 个工具启动，只能靠重启桥恢复。
- 少一跳进程与服务：Agent 侧不必再依赖 Node 运行时，也不再维护一份独立的桥代码。

协议：stdio 上的换行分隔 JSON-RPC（MCP），只走 initialize / tools/list / tools/call / ping。
每个请求一个线程处理（长任务如 B 站转写不阻塞 ping），写 stdout 串行加锁；
日志一律走 stderr——stdout 只能是 JSON-RPC。

回包口径（2026-11-22 用户定）：守护回什么就原样给什么，桥不截断、不去重、不压列表、
不替调用方判断「看够了没有」。检索与取数的自由度归调用方：要多要少由参数决定，
桥只负责把 MCP 实参翻成 HTTP 请求。能力清单走 GET /help（一级菜单 → ?module=某组），
不再通过 op="help" 反复询问。
"""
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
SERVER_INFO = {'name': 'guard-mcp-hub', 'version': config.GATEWAY_VERSION}
CALL_TIMEOUT = 900                      # 秒；最长的一类是 B 站整段转写（上限 840s）
MANIFEST_TTL = 300                      # 清单保鲜：守护侧加了接口，5 分钟内自动跟随
BASE = f'http://{config.LOOPBACK}:{config.TOOL_PORT}'


# ---- 拦截规则（已收窄到插件侧）----
# 2026-11-22 用户定：桥这边不再做回包去重，也不再要求「写之前先检索」。
# 扩展名闸与重复调用熔断都在 agents/opencode/plugins/loop-fuse 里，桥只做转发。


def _log(message):
    sys.stderr.write(f'guard-mcp-hub: {message}\n')
    sys.stderr.flush()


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
    """旧目录（没有 schema）的兜底：由 params 描述拼一个粗略的 object schema。

    2026-11-27 起路由表不再带 params（参数说明只有规格一份），这条路径基本走不到；
    保留是因为桥还能拉到旧守护的 /v1/catalog，那边可能仍在发 dict 形态的 params。
    非 dict 一律当没有，不抛异常——桥不该因一个字段类型不对就整份清单不可用。
    """
    props, required = {}, []
    for key, value in (params if isinstance(params, dict) else {}).items():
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


# ---- 回包口径：守护给什么就转什么 ----
# 2026-11-22 用户定：桥不再截断文本、不再砍列表、不再去掉 data 副本、不再做内容去重。
# 那套「默认精简、要全文传 full=true」等于替调用方决定看多少，实测制造了三类硬伤：
# 必回非法 JSON（长正文被硬切在字符串中间）、同一份内容默认档与 full 档差 7 倍、
# 只读请求 10 分钟内重发只回上次结果的开头（3473 字砍成 684 字）。
# full / refresh 也不再是桥的开关：真的想少要就给参数收窄，桥不做二次加工。


def describe(cap, schema):
    head = f"[{cap.get('method')} {cap.get('path')}] {cap.get('id')}" + (
        '（只读）' if cap.get('readOnly') else '（有副作用）')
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
        schema = schema_for(cap)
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
# 参数说明不在桥里按需生成：能力 id 与用途走 GET /help?module=某组，
# 字段级 schema 见 Core/toolplane/openapi.yaml，AI 需要时自己点名取。


BRIEF_NAMES = {
    'memory.write': '写记忆',
}


def _op_brief(cap):
    """一行摘要：功能名（取 summary 头一截）+ 必带参数名。

    2026-11-22 用户定：常驻清单只留「id、几个字的功能、必带的参数」，
    完整参数说明不在这里重复——GET /help?module=记忆 与 openapi.yaml 里有，按需取。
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
    # 常驻清单只列 mcp 的：密钥库、内部流程、android 配对/重连都不占每轮上下文
    live = [cap for cap in caps if cap.get('mcp') is not False]
    rows = [f"{cap['id']}: {_op_brief(cap)}" for cap in live]
    desc = ('op=能力 id，args=参数，*=必填；能力与参数见 GET /help?module=记忆。\n'
            + '\n'.join(rows))
    return {
        'name': GATEWAY_NAME,
        'description': desc,
        'inputSchema': {
            'type': 'object',
            'properties': {
                'op': {'type': 'string', 'description': '能力 id（见 GET /help?module=记忆）'},
                'args': {'type': 'object', 'description': '该能力的参数对象'},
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


def call_capability(meta, args):
    """把一次 MCP 调用翻成一次 HTTP 请求，返回 (is_error, payload)。"""
    args = dict(args or {})
    cap_id = meta.get('id')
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


class Bridge:
    def __init__(self, out, manifest=None):
        self.out = out
        self.manifest = manifest or Manifest()
        self.write_lock = threading.Lock()

    def send(self, message):
        line = json.dumps(message, ensure_ascii=False) + '\n'
        with self.write_lock:
            self.out.write(line)
            self.out.flush()

    def reply(self, rid, result):
        self.send({'jsonrpc': '2.0', 'id': rid, 'result': result})

    def reply_error(self, rid, code, message):
        self.send({'jsonrpc': '2.0', 'id': rid, 'error': {'code': code, 'message': message}})

    def _text_result(self, payload, is_error):
        """原样 JSON 回包：不截断、不压列表、不剥 data 副本。

        以前这里会硬切到 16000 字符，切在字符串中间就是非法 JSON，调用方解析直接失败；
        默认档与 full 档又是两套压缩参数，同一份内容差 7 倍。2026-11-22 用户定：全删。
        """
        text = json.dumps(payload, ensure_ascii=False, indent=2)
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
            self.manifest.refresh()
            arguments = dict(params.get('arguments') or {})
            meta, is_gateway = self.manifest.resolve(name)
            op = str(arguments.pop('op', '') or '').strip() if is_gateway else ''
            if is_gateway:
                if not op:
                    self.reply_error(rid, -32602,
                                     f'{GATEWAY_NAME} 需要 op（能力 id，清单见 GET /help?module=记忆）')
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
                                     f'未知能力: {op}（当前可用 op 见 GET /help?module=记忆）：'
                                     f'常驻只有写记忆，检索与业务接口是普通 HTTP，'
                                     f'路径用 GET /help?module=某组 取')
                    return
            if meta is None:
                self.reply_error(rid, -32602, f'未知工具: {name}')
                return
            try:
                is_error, payload = call_capability(meta, arguments)
            except Exception as exc:            # noqa: BLE001  调用失败也回一条可读结果
                is_error, payload = True, {'ok': False, 'error': f'{type(exc).__name__}: {exc}'}
            self.reply(rid, self._text_result(payload, is_error))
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
