// 用无头 Chromium 打开 archify 产物，点它自己的「导出 → SVG」，把下载到的文件落到指定路径。
//
// 为什么走浏览器而不是解析 HTML：archify 的独立 SVG 需要把字体、主题变量、节点样式
// 从 CSSOM 里按当前主题算好再内联（见产物里的 serializeSvg）。用页面自己的导出按钮
// 得到的才是官方口径；自己解析 CSS 迟早会漏规则。
//
// 不依赖 playwright：Chromium 用 --remote-debugging-port=0 起，Node 内置 WebSocket 讲 CDP。
//
// 用法：node diagram-svg-export.mjs <input.html> <out.svg> [light|dark|auto]
// 浏览器路径：$ARCHIFY_CHROME / $GUARD_CHROME_BIN，否则自动找常见位置。
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const [htmlPath, outPath, theme = 'light'] = process.argv.slice(2);
if (!htmlPath || !outPath) {
  fail(2, 'usage: diagram-svg-export.mjs <input.html> <out.svg> [light|dark|auto]');
}
if (!['light', 'dark', 'auto'].includes(theme)) fail(2, `unknown theme: ${theme}`);

function fail(code, message) {
  console.log(JSON.stringify({ ok: false, error: message }));
  process.exit(code);
}

/** 找可用的 Chromium/Chrome：环境变量优先，其次 playwright 缓存与常见安装位置。 */
function findChrome() {
  const direct = [process.env.ARCHIFY_CHROME, process.env.GUARD_CHROME_BIN].filter(Boolean);
  for (const p of direct) if (fs.existsSync(p)) return p;
  const candidates = [];
  const cache = path.join(os.homedir(), 'Library', 'Caches', 'ms-playwright');
  try {
    for (const name of fs.readdirSync(cache).filter((n) => n.startsWith('chromium-')).sort().reverse()) {
      candidates.push(path.join(cache, name, 'chrome-mac', 'Chromium.app', 'Contents', 'MacOS', 'Chromium'));
    }
  } catch { /* 没有 playwright 缓存 */ }
  candidates.push(
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    '/Applications/Chromium.app/Contents/MacOS/Chromium',
    '/usr/bin/google-chrome',
    '/usr/bin/chromium',
    '/usr/bin/chromium-browser',
  );
  for (const p of candidates) if (fs.existsSync(p)) return p;
  return '';
}

const chrome = findChrome();
if (!chrome) fail(3, '没有可用的无头浏览器（设 ARCHIFY_CHROME 指向 Chrome/Chromium）');

const work = fs.mkdtempSync(path.join(os.tmpdir(), 'guard-svg-export-'));
const profile = path.join(work, 'profile');
const downloads = path.join(work, 'downloads');
fs.mkdirSync(downloads);

const child = spawn(chrome, [
  '--headless=new', '--disable-gpu', '--no-sandbox', '--hide-scrollbars',
  '--no-first-run', '--no-default-browser-check', '--disable-extensions',
  '--user-data-dir=' + profile, '--remote-debugging-port=0', 'about:blank',
], { stdio: ['ignore', 'ignore', 'ignore'] });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function readPort() {
  const file = path.join(profile, 'DevToolsActivePort');
  const deadline = Date.now() + 20000;
  while (Date.now() < deadline) {
    try {
      const [port, wsPath] = fs.readFileSync(file, 'utf8').split('\n');
      if (port) return { port: Number(port), wsPath };
    } catch { /* 还没写出来 */ }
    Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 50);
  }
  throw new Error('浏览器没能在 20s 内启动');
}

let nextId = 1;
function makeRpc(ws) {
  const pending = new Map();
  ws.addEventListener('message', (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.id && pending.has(msg.id)) {
      const { resolve, reject } = pending.get(msg.id);
      pending.delete(msg.id);
      msg.error ? reject(new Error(msg.error.message)) : resolve(msg.result);
    }
  });
  return (method, params = {}, sessionId) => new Promise((resolve, reject) => {
    const id = nextId++;
    pending.set(id, { resolve, reject });
    ws.send(JSON.stringify({ id, method, params, ...(sessionId ? { sessionId } : {}) }));
  });
}

function connect(url) {
  return new Promise((resolve, reject) => {
    const ws = new WebSocket(url);
    ws.addEventListener('open', () => resolve(ws));
    ws.addEventListener('error', () => reject(new Error('WebSocket 连接失败')));
  });
}

const watchdog = setTimeout(() => {
  child.kill('SIGKILL');
  fail(4, '导出超时（90s）');
}, 90000);

let ws;
try {
  const { port, wsPath } = readPort();
  ws = await connect(`ws://127.0.0.1:${port}${wsPath || '/devtools/browser'}`);
  const rpc = makeRpc(ws);
  await rpc('Browser.setDownloadBehavior', {
    behavior: 'allow', downloadPath: downloads, eventsEnabled: true,
  });
  const { targetId } = await rpc('Target.createTarget', { url: pathToFileURL(htmlPath).href });
  const { sessionId } = await rpc('Target.attachToTarget', { targetId, flatten: true });
  await rpc('Page.enable', {}, sessionId);
  await rpc('Runtime.enable', {}, sessionId);

  // 等 archify 自己的脚本把导出按钮挂出来（DOM 就绪不等于脚本跑完）
  const ready = await rpc('Runtime.evaluate', {
    expression: `new Promise((resolve) => {
      const t0 = Date.now();
      (function poll() {
        if (document.querySelector('#btn-export') && document.querySelector('.diagram-container svg')) return resolve('ok');
        if (Date.now() - t0 > 20000) return resolve('timeout');
        setTimeout(poll, 100);
      })();
    })`,
    awaitPromise: true, returnByValue: true,
  }, sessionId);
  if (ready.result.value !== 'ok') throw new Error('页面没准备好：' + ready.result.value);

  const clicked = await rpc('Runtime.evaluate', {
    expression: `(() => {
      document.querySelector('#btn-export').click();
      const item = document.querySelector('[data-format="svg-${theme}"]')
        || document.querySelector('[data-format="svg"]');
      if (!item) return 'no-item';
      item.click();
      return 'clicked';
    })()`,
    returnByValue: true,
  }, sessionId);
  if (clicked.result.value !== 'clicked') throw new Error('产物里没有 SVG 导出项');

  let file = '';
  for (let i = 0; i < 300; i++) {
    const names = fs.readdirSync(downloads).filter((n) => n.endsWith('.svg'));
    if (names.length) { file = path.join(downloads, names[0]); break; }
    await sleep(100);
  }
  if (!file || !fs.statSync(file).size) throw new Error('没等到导出的 SVG');

  fs.mkdirSync(path.dirname(path.resolve(outPath)), { recursive: true });
  fs.renameSync(file, path.resolve(outPath));
  console.log(JSON.stringify({ ok: true, path: path.resolve(outPath), bytes: fs.statSync(path.resolve(outPath)).size }));
} catch (err) {
  fail(1, err && err.message ? err.message : String(err));
} finally {
  clearTimeout(watchdog);
  try { if (ws) ws.close(); } catch { /* ignore */ }
  child.kill('SIGKILL');
  setTimeout(() => fs.rmSync(work, { recursive: true, force: true }), 500);
}
