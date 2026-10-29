#!/usr/bin/env node
// MCP 桥自测：起一个假网关，按 MCP 协议驱动 server.mjs，断言它转发出去的请求体/路径。
// 覆盖四类历史缺陷：布尔值、路径模板 {category}、数组参数、自由文本被误当 JSON。
// 用法：node mcp-hub/test-bridge.mjs   （需要守护网关 127.0.0.1:8888 在跑，能力目录从它取）
import http from 'node:http';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const UPSTREAM = process.env.GUARD_BASE || 'http://127.0.0.1:8888';

const captured = [];
let catalog = [];

const mock = http.createServer((req, res) => {
  const url = new URL(req.url, 'http://x');
  if (url.pathname === '/v1/catalog') {
    res.writeHead(200, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify({ ok: true, data: { capabilities: catalog } }));
    return;
  }
  let raw = '';
  req.on('data', c => { raw += c; });
  req.on('end', () => {
    captured.push({ method: req.method, path: url.pathname, query: url.search, body: raw ? JSON.parse(raw) : null });
    res.writeHead(200, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify({ ok: true, data: { seen: true } }));
  });
});

function rpc(child, method, params) {
  const id = rpc.nextId++;
  const payload = { jsonrpc: '2.0', id, method, params };
  child.stdin.write(JSON.stringify(payload) + '\n');
  return new Promise((resolve, reject) => {
    rpc.waiters.set(id, { resolve, reject });
    setTimeout(() => reject(new Error('timeout ' + method)), 10000);
  });
}
rpc.nextId = 1;
rpc.waiters = new Map();

let child;
let buf = '';
function startBridge() {
  child = spawn(process.execPath, [path.join(HERE, 'server.mjs')], {
    env: { ...process.env, GUARD_BASE: `http://127.0.0.1:${mock.address().port}` },
    stdio: ['pipe', 'pipe', 'inherit'],
  });
  child.stdout.on('data', chunk => {
    buf += chunk;
    let nl;
    while ((nl = buf.indexOf('\n')) >= 0) {
      const line = buf.slice(0, nl).trim();
      buf = buf.slice(nl + 1);
      if (!line) continue;
      const msg = JSON.parse(line);
      const waiter = rpc.waiters.get(msg.id);
      if (waiter) { rpc.waiters.delete(msg.id); waiter.resolve(msg.result); }
    }
  });
}

let failures = 0;
function check(name, cond, detail) {
  if (cond) { console.log(`ok   ${name}`); return; }
  failures++;
  console.log(`FAIL ${name}${detail ? ' :: ' + detail : ''}`);
}

const last = () => captured[captured.length - 1];

async function call(name, args) {
  const res = await rpc(child, 'tools/call', { name, arguments: args });
  return res;
}

try {
  await new Promise(r => mock.listen(0, '127.0.0.1', r));
  startBridge();
  const catRes = await fetch(UPSTREAM + '/v1/catalog?kind=capabilities');
  const catBody = await catRes.json();
  catalog = catBody.data.capabilities;
  if (!catalog.length) throw new Error('能力目录为空：守护网关没起来？');

  await rpc(child, 'initialize', { protocolVersion: '2024-11-05', capabilities: {} });
  const list = await rpc(child, 'tools/list', {});
  const tools = new Map(list.tools.map(t => [t.name, t]));

  // 1) 工具声明的 schema 是真类型，不是清一色 string
  const verify = tools.get('guard_memory_verify');
  check('memory.verify 的 files 声明为 array', verify.inputSchema.properties.files.type === 'array',
    JSON.stringify(verify.inputSchema.properties.files));
  const gitSync = tools.get('guard_git_sync');
  check('git.sync 的 repos 声明为 array', gitSync.inputSchema.properties.repos.type === 'array');
  check('git.sync 的 apply 声明为 boolean', gitSync.inputSchema.properties.apply.type === 'boolean');
  const busy = tools.get('guard_android_busy_set');
  check('android.busy.set 的 busy 声明为 boolean', busy.inputSchema.properties.busy.type === 'boolean');
  const secretGet = tools.get('guard_secret_get');
  check('secret.get 的 category 声明为 string', secretGet.inputSchema.properties.category.type === 'string');

  // 2) 写类工具在检索记忆前被拦（会话级门槛）
  const gated = await call('guard_git_sync', { repos: ['ai'] });
  check('未检索记忆时写类工具被拦', gated.isError === true && /gated/.test(gated.content[0].text));
  await call('guard_memory_search', { kind: 'index' });

  // 3) 布尔值：字符串 "false"/"true" 要归一成真布尔
  await call('guard_android_busy_set', { deviceSerial: 'probe-serial', busy: 'false' });
  check('busy:"false" 转发成布尔 false', last().body.busy === false, JSON.stringify(last().body));
  await call('guard_android_busy_set', { deviceSerial: 'probe-serial', busy: true });
  check('busy:true 转发成布尔 true', last().body.busy === true);
  await call('guard_git_sync', { repos: ['ai'], apply: 'true', message: 'x' });
  check('apply:"true" 转发成布尔 true', last().body.apply === true, JSON.stringify(last().body));
  await call('guard_git_sync', { repos: ['ai'], apply: false, message: 'x' });
  check('apply:false 转发成布尔 false', last().body.apply === false);

  // 4) 路径模板：{category} 要被替换并编码，不能原样发出去
  await call('guard_secret_get', { category: 'llm' });
  check('secret.get 路径模板被替换', last().path === '/v1/secret/llm', last().path);
  check('secret.get 不再把 category 塞进 query', !last().query.includes('category'), last().query);
  await call('guard_secret_set', { category: 'llm', data: { a: 1 }, note: 'hi' });
  check('secret.set 路径模板被替换', last().path === '/v1/secret/llm', last().path);
  check('secret.set 的 data 是对象', last().body.data && last().body.data.a === 1, JSON.stringify(last().body));

  // 5) 数组参数：真数组与旧式 JSON 字符串都要转成数组
  await call('guard_memory_verify', { files: ['a.md', 'b.md'] });
  check('memory.verify 的 files 是数组', Array.isArray(last().body.files), JSON.stringify(last().body));
  await call('guard_memory_verify', { files: '["a.md"]' });
  check('旧式 JSON 字符串数组也能转成数组', Array.isArray(last().body.files), JSON.stringify(last().body));

  // 6) 自由文本：长得像 JSON 也必须保持字符串
  await call('guard_archive_ledger_set', { sessionId: 'session-test-1', memoryFiles: [], note: '{"a":1}' });
  check('note 保持字符串不被解析', last().body.note === '{"a":1}', JSON.stringify(last().body));
  await call('guard_android_busy_set', { deviceSerial: 'probe-serial', busy: false, note: '{"b":[1,2]}' });
  check('busy.note 保持字符串不被解析', last().body.note === '{"b":[1,2]}', JSON.stringify(last().body));
  await call('guard_git_sync', { repos: ['ai'], apply: false, message: '{"c":3}' });
  check('git.message 保持字符串不被解析', last().body.message === '{"c":3}', JSON.stringify(last().body));

  // 7) GET：布尔进 query 是 true/false，自由文本不摊平
  await call('guard_market_query', { kind: 'quote', symbol: '600519', analysis: true });
  check('market.query 的 analysis 进 query 是 true', last().query.includes('analysis=true'), last().query);
  await call('guard_memory_search', { kind: 'search', q: '{"x":1}' });
  check('memory.search 的 q 不被摊平成 query 键', last().query.includes('q=%7B%22x%22%3A1%7D'), last().query);
} finally {
  child.kill();
  mock.close();
}

console.log(failures ? `\n${failures} 项失败` : '\n全部通过');
process.exit(failures ? 1 : 0);
