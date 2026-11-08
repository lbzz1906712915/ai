#!/usr/bin/env node
// 中枢 MCP：把守护进程(127.0.0.1:8888)工具面接口桥接为 MCP 工具。
// 零依赖 stdio JSON-RPC；启动时从 /v1/catalog?kind=capabilities 拉接口清单。
// 接口增删只需改守护 tools.py 的 capabilities()，本桥自动跟随。
const BASE = process.env.GUARD_BASE || 'http://127.0.0.1:8888';
const PROTOCOL_FALLBACK = '2024-11-05';

// ---- 清单 -> MCP 工具定义 ----
function toolName(id) { return 'guard_' + id.replace(/[^a-zA-Z0-9]+/g, '_').replace(/_+$/g, ''); }

// 能力目录里的 schema 是 JSON Schema；桥按它决定实参怎么转发、怎么向模型描述。
// 类型来源：properties[name].type（含 oneOf/anyOf 变体）；没有 schema 的旧目录走 legacy 兜底。
function propTypes(prop) {
  if (!prop || typeof prop !== 'object') return [];
  const variants = Array.isArray(prop.oneOf) ? prop.oneOf : Array.isArray(prop.anyOf) ? prop.anyOf : null;
  if (variants) {
    const out = [];
    for (const v of variants) out.push(...propTypes(v));
    return [...new Set(out)];
  }
  if (Array.isArray(prop.type)) return [...new Set(prop.type)];
  if (typeof prop.type === 'string') return [prop.type];
  return [];
}

function legacySchemaFromParams(params) {
  const props = {}, required = [];
  for (const [k, v] of Object.entries(params || {})) {
    if (Array.isArray(v)) { props[k] = { type: 'string', enum: v }; required.push(k); }
    else if (v && typeof v === 'object') {
      // 嵌套子参数摊平成顶层：转发时 GET 拼 query、POST 拼 body 都是平铺键，
      // 子参数里的"必填"是条件必填（如 q 仅 kind=search 时），不进全局 required
      for (const [k2, v2] of Object.entries(v)) {
        if (typeof v2 === 'string' && !props[k2]) props[k2] = { type: 'string', description: `[${k}] ${v2}` };
      }
    } else if (typeof v === 'string') {
      props[k] = { type: 'string', description: v };
      if (/必填/.test(v)) required.push(k);
    }
  }
  const s = { type: 'object', properties: props };
  if (required.length) s.required = [...new Set(required)];
  return s;
}

function schemaFor(cap) {
  if (cap.schema && typeof cap.schema === 'object') {
    const s = { type: 'object', properties: cap.schema.properties || {} };
    if (Array.isArray(cap.schema.required) && cap.schema.required.length) s.required = cap.schema.required;
    if (cap.schema.additionalProperties === false) s.additionalProperties = false;
    return s;
  }
  return legacySchemaFromParams(cap.params);
}

function describeCapability(cap, schema) {
  const lines = [`[${cap.method} ${cap.path}] ${cap.id}` +
    (cap.readOnly ? '（只读）' : '（有副作用·调用前本会话须先执行 guard_memory_search）')];
  if (cap.summary) lines.push(cap.summary);
  const props = schema.properties || {};
  const required = new Set(schema.required || []);
  const names = Object.keys(props);
  if (names.length) {
    lines.push('参数：');
    for (const name of names) {
      const p = props[name] || {};
      const kind = propTypes(p).join('|') || 'string';
      const desc = p.description ? ' — ' + p.description : '';
      lines.push(`- ${name}${required.has(name) ? '（必填）' : ''}: ${kind}${desc}`);
    }
  }
  return lines.join('\n');
}

function pathParamNames(path) {
  const out = [];
  const re = /\{([A-Za-z_][A-Za-z0-9_]*)\}/g;
  let m;
  while ((m = re.exec(path))) out.push(m[1]);
  return out;
}

// 按声明类型转发实参：只有声明为结构化数据（array/object）的字段才解析 JSON，
// 自由文本（string）原样透传——不能因为内容长得像 JSON 就改写它。
function coerceValue(name, value, types) {
  if (value === undefined || value === null) return undefined;
  if (!types.length) return value;                    // 未声明类型：原样透传
  if (types.includes('boolean')) {
    if (typeof value === 'boolean') return value;
    if (typeof value === 'string') {
      const s = value.trim().toLowerCase();
      if (s === 'true') return true;
      if (s === 'false') return false;
    }
    throw new Error(`${name} 必须是布尔值 true/false`);
  }
  if (types.includes('integer') || types.includes('number')) {
    if (typeof value === 'number' && Number.isFinite(value)) return value;
    if (typeof value === 'string' && value.trim() !== '' && Number.isFinite(Number(value))) return Number(value);
    throw new Error(`${name} 必须是数字`);
  }
  if (types.includes('array') && !types.includes('object')) {
    if (Array.isArray(value)) return value;
    if (typeof value === 'string') {
      try { const parsed = JSON.parse(value); if (Array.isArray(parsed)) return parsed; } catch { /* 非 JSON */ }
    }
    throw new Error(`${name} 必须是数组`);
  }
  if (types.includes('object') || types.includes('array')) {
    if (typeof value === 'object' && value !== null) return value;
    if (typeof value === 'string') {
      try { const parsed = JSON.parse(value); if (parsed && typeof parsed === 'object') return parsed; } catch { /* 非 JSON */ }
    }
    throw new Error(`${name} 必须是对象或数组`);
  }
  return value;                                        // string：原样透传
}

async function fetchManifest() {
  const res = await fetch(BASE + '/v1/catalog?kind=capabilities');
  if (!res.ok) throw new Error('catalog HTTP ' + res.status);
  const body = await res.json();
  return (body.data && body.data.capabilities) || [];
}

// 清单保鲜：守护 tools.py 是唯一真相源，接口增删后本桥 5 分钟内自动跟随，
// 不用重启桥（宿主的 MCP 连接保持不断）。失败时沿用最近一次成功清单。
const MANIFEST_TTL_MS = 5 * 60 * 1000;
let manifestFetchedAt = 0;
async function freshTools() {
  if (tools.list.length === 0 || Date.now() - manifestFetchedAt > MANIFEST_TTL_MS) {
    try {
      const caps = await fetchManifest();
      const list = buildTools(caps);
      if (list.length) {
        tools.list = list;
        tools.byName = new Map(list.map(t => [t.name, t]));
        manifestFetchedAt = Date.now();
        process.stderr.write(`guard-mcp-hub: 清单已刷新 ${tools.list.length} tools\n`);
      }
    } catch (e) {
      process.stderr.write(`guard-mcp-hub: 清单刷新失败(${e.message})，沿用上次清单\n`);
      if (tools.list.length) manifestFetchedAt = Date.now() - MANIFEST_TTL_MS / 2; // 失败节流
    }
  }
}

function buildTools(caps) {
  return caps.map(c => {
    const schema = schemaFor(c);
    return {
      name: toolName(c.id),
      description: describeCapability(c, schema),
      inputSchema: schema,
      _meta: { id: c.id, method: c.method, path: c.path, readOnly: !!c.readOnly,
               schema, typed: !!c.schema, legacy: !c.schema },
    };
  });
}

// ---- 记忆前置门槛（按会话生效：Trae 每会话一个桥进程，本标记即会话级）----
// 没检索过记忆就调有副作用的工具，桥直接拒绝，不转发网关；
// memory.search 调用一次（无论命中与否）即解锁本会话的写类工具。
let memorySearched = false;
const GATE_MSG = {
  ok: false,
  gated: '本会话尚未检索记忆，有副作用的工具已被桥拦截',
  how: '先调用 guard_memory_search（kind=search，q=本次任务关键词），成功后重试本工具',
};

// ---- 调用转发 ----
async function callCapability(meta, args) {
  const schema = meta.schema || { type: 'object', properties: {} };
  const props = schema.properties || {};
  const pathNames = pathParamNames(meta.path);
  let url = BASE + meta.path;
  const init = {};
  const rest = {};
  for (const [k, v] of Object.entries(args || {})) {
    if (v === undefined || v === null) continue;
    if (pathNames.includes(k)) {
      // 路径参数：替换模板并 URL 编码，不再当 query/body 键传下去
      url = url.replace(new RegExp(`\\{${k}\\}`, 'g'), encodeURIComponent(String(v)));
      continue;
    }
    rest[k] = v;
  }
  if (meta.method === 'GET') {
    const q = new URLSearchParams();
    for (const [k, v] of Object.entries(rest)) {
      const value = coerceValue(k, v, propTypes(props[k]));
      if (value === undefined) continue;
      if (meta.legacy) {
        // 旧目录（守护端未升级）没有类型声明：值为 JSON 字符串时按旧约定摊平进 query
        let flat = null;
        if (typeof value === 'string' && value.trim().startsWith('{')) {
          try { flat = JSON.parse(value); } catch { flat = null; }
        }
        if (flat && typeof flat === 'object') {
          for (const [k2, v2] of Object.entries(flat)) {
            if (v2 !== undefined && v2 !== null && typeof v2 !== 'object') q.set(k2, String(v2));
          }
          continue;
        }
      }
      if (typeof value === 'boolean') { q.set(k, value ? 'true' : 'false'); continue; }
      if (typeof value === 'object') { q.set(k, JSON.stringify(value)); continue; }
      q.set(k, String(value));
    }
    const qs = q.toString();
    if (qs) url += '?' + qs;
  } else {
    init.method = 'POST';
    init.headers = { 'Content-Type': 'application/json' };
    const body = {};
    for (const [k, v] of Object.entries(rest)) {
      if (meta.legacy && typeof v === 'string' && /^[[{]/.test(v.trim())) {
        // 旧目录（守护端未升级）没有类型声明：按旧约定把看起来像 JSON 的字符串解析后回送
        try { body[k] = JSON.parse(v); continue; } catch { /* 不是 JSON，原样透传 */ }
      }
      const value = coerceValue(k, v, propTypes(props[k]));
      if (value === undefined) continue;
      body[k] = value;
    }
    init.body = JSON.stringify(body);
  }
  const res = await fetch(url, init);
  const text = await res.text();
  let payload;
  try { payload = JSON.parse(text); } catch { payload = { ok: res.ok, raw: text.slice(0, 4000) }; }
  return { isError: !res.ok, payload };
}

// ---- JSON-RPC over stdio ----
const tools = { list: [], byName: new Map() };

function send(msg) { process.stdout.write(JSON.stringify(msg) + '\n'); }
function reply(id, result) { send({ jsonrpc: '2.0', id, result }); }
function replyErr(id, code, message) { send({ jsonrpc: '2.0', id, error: { code, message } }); }

async function handle(req) {
  await ready;
  const { id, method, params } = req;
  if (method === 'initialize') {
    reply(id, {
      protocolVersion: (params && params.protocolVersion) || PROTOCOL_FALLBACK,
      capabilities: { tools: {} },
      serverInfo: { name: 'guard-mcp-hub', version: '1.0.0' },
    });
    return;
  }
  if (method === 'notifications/initialized' || method === 'notifications/cancelled') return;
  if (method === 'ping') { reply(id, {}); return; }
  if (method === 'tools/list') {
    await freshTools();
    reply(id, { tools: tools.list.map(t => ({ name: t.name, description: t.description, inputSchema: t.inputSchema })) });
    return;
  }
  if (method === 'tools/call') {
    const name = params && params.name;
    await freshTools();
    const tool = tools.byName.get(name);
    if (!tool) { replyErr(id, -32602, '未知工具: ' + name); return; }
    if (tool._meta.id === 'memory.search') memorySearched = true;
    else if (!tool._meta.readOnly && !memorySearched) {
      reply(id, { content: [{ type: 'text', text: JSON.stringify(GATE_MSG, null, 2) }], isError: true });
      return;
    }
    let out;
    try { out = await callCapability(tool._meta, params.arguments || {}); }
    catch (e) { out = { isError: true, payload: { ok: false, error: String(e.message || e) } }; }
    reply(id, {
      content: [{ type: 'text', text: JSON.stringify(out.payload, null, 2).slice(0, 200000) }],
      isError: out.isError,
    });
    return;
  }
  if (id !== undefined) replyErr(id, -32601, '不支持的方法: ' + method);
}

let buf = '';
process.stdin.on('data', chunk => {
  buf += chunk;
  let nl;
  while ((nl = buf.indexOf('\n')) >= 0) {
    const line = buf.slice(0, nl).trim();
    buf = buf.slice(nl + 1);
    if (!line) continue;
    let msg;
    try { msg = JSON.parse(line); } catch { continue; }
    handle(msg).catch(e => { if (msg.id !== undefined) replyErr(msg.id, -32603, String(e.message || e)); });
  }
});

const ready = (async () => {
  await freshTools();
  if (tools.list.length === 0) {
    process.stderr.write('guard-mcp-hub: 清单拉取失败，0 工具启动，重试/重启本服务可恢复\n');
  } else {
    process.stderr.write(`guard-mcp-hub: ${tools.list.length} tools from ${BASE}\n`);
  }
})();
process.stdin.resume();
