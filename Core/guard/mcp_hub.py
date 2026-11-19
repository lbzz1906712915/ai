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
"""
import json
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

_GATE_MSG = {
    'ok': False,
    'gated': '本会话尚未检索，有副作用的工具已被桥拦截',
    'how': '先调 guard_search_all（六源一次查，默认含记忆）或 guard_memory_search（kind=search，q=本次任务关键词），成功后重试本工具',
}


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


def describe(cap, schema):
    head = f"[{cap.get('method')} {cap.get('path')}] {cap.get('id')}" + (
        '（只读）' if cap.get('readOnly') else '（有副作用·调用前本会话须先执行 guard_memory_search）')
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


def build_tools(caps):
    out = []
    for cap in caps:
        schema = schema_for(cap)
        out.append({
            'name': tool_name(cap),
            'description': describe(cap, schema),
            'inputSchema': schema,
            'meta': {'id': cap.get('id'), 'method': cap.get('method'), 'path': cap.get('path'),
                     'readOnly': bool(cap.get('readOnly')), 'schema': schema,
                     'typed': bool(cap.get('schema')), 'legacy': not cap.get('schema')},
        })
    return out


class Manifest:
    """工具清单缓存：守护在线走 HTTP（最新），守护不在线退回本地代码（不再是空清单）。"""

    def __init__(self):
        self.tools = []
        self.by_name = {}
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
            built = build_tools(caps)
            if not built:
                return
            self.tools = built
            self.by_name = {tool['name']: tool for tool in built}
            self.fetched_at = time.monotonic()
            _log(f'清单已刷新 {len(built)} tools（来源 {source}）')


# ---- 实参转发 ----

def path_param_names(path):
    """路径模板里的参数名（`/api/v1/schedule/tasks/{id}` -> id）。"""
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


class Bridge:
    def __init__(self, out, manifest=None):
        self.out = out
        self.manifest = manifest or Manifest()
        self.memory_searched = False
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
        text = json.dumps(_compact(payload), ensure_ascii=False, indent=2)[:200000]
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
            tool = self.manifest.by_name.get(name)
            if tool is None:
                self.reply_error(rid, -32602, f'未知工具: {name}')
                return
            meta = tool['meta']
            # 解锁口径：调过一次检索（记忆检索或六源统一检索）就放开有副作用工具。
            # 只认记忆检索时，AI 为了解锁只调 memory.search，压根走不到统一检索。
            if meta['id'] in ('memory.search', 'search.all'):
                self.memory_searched = True
            elif not meta['readOnly'] and not self.memory_searched:
                self.reply(rid, self._text_result(_GATE_MSG, True))
                return
            try:
                is_error, payload = call_capability(meta, params.get('arguments') or {})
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
    if not bridge.manifest.tools:
        _log('0 工具启动：守护与本地清单都不可用，恢复后 5 分钟内自动重试')
    bridge.serve(sys.stdin)


if __name__ == '__main__':
    main()
