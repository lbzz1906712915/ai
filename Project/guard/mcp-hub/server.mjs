#!/usr/bin/env node
// 中枢 MCP：把守护进程(127.0.0.1:8888)工具面接口桥接为 MCP 工具。
// 零依赖 stdio JSON-RPC；启动时从 /v1/catalog?kind=capabilities 拉接口清单。
// 接口增删只需改守护 tools.py 的 capabilities()，本桥自动跟随。
const BASE = process.env.GUARD_BASE || 'http://127.0.0.1:8888';
const PROTOCOL_FALLBACK = '2024-11-05';

// ---- 清单 -> MCP 工具定义 ----
function toolName(id) { return 'guard_' + id.replace(/[^a-zA-Z0-9]+/g, '_').replace(/_+$/g, ''); }

function schemaFromParams(params) {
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

async function fetchManifest() {
  const res = await fetch(BASE + '/v1/catalog?kind=capabilities');
  if (!res.ok) throw new Error('catalog HTTP ' + res.status);
  const body = await res.json();
  return (body.data && body.data.capabilities) || [];
}

function buildTools(caps) {
  return caps.map(c => ({
    name: toolName(c.id),
    description: `[${c.method} ${c.path}] ${c.id}` + (c.readOnly ? '（只读）' : '（有副作用·调用前本会话须先执行 guard_memory_search）') +
      (c.params ? ' 参数: ' + JSON.stringify(c.params, null, 0).slice(0, 600) : ''),
    inputSchema: schemaFromParams(c.params),
    _meta: { id: c.id, method: c.method, path: c.path, readOnly: !!c.readOnly },
  }));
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
  let url = BASE + meta.path;
  const init = {};
  if (meta.method === 'GET') {
    const q = new URLSearchParams();
    for (const [k, v] of Object.entries(args || {})) {
      if (v === undefined || v === null) continue;
      // 清单里的"子参数"约定为 JSON 字符串（如 search={"q":"..."}），网关要的是顶层键，
      // 这里解析后摊平进 query；非 JSON 原样透传。
      let flat = null;
      if (typeof v === 'string' && v.trim().startsWith('{')) {
        try { flat = JSON.parse(v); } catch { flat = null; }
      }
      if (flat && typeof flat === 'object') {
        for (const [k2, v2] of Object.entries(flat)) if (v2 !== undefined && v2 !== null) q.set(k2, String(v2));
      } else {
        q.set(k, String(v));
      }
    }
    const qs = q.toString();
    if (qs) url += '?' + qs;
  } else {
    init.method = 'POST';
    init.headers = { 'Content-Type': 'application/json' };
    init.body = JSON.stringify(args || {});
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
    reply(id, { tools: tools.list.map(t => ({ name: t.name, description: t.description, inputSchema: t.inputSchema })) });
    return;
  }
  if (method === 'tools/call') {
    const name = params && params.name;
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
  try {
    const caps = await fetchManifest();
    tools.list = buildTools(caps);
    for (const t of tools.list) tools.byName.set(t.name, t);
    process.stderr.write(`guard-mcp-hub: ${tools.list.length} tools from ${BASE}\n`);
  } catch (e) {
    process.stderr.write(`guard-mcp-hub: 清单拉取失败(${e.message})，0 工具启动，重启本服务可恢复\n`);
  }
})();
process.stdin.resume();
