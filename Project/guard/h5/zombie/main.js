import { createWorld, step, chooseUpgrade } from './sim.js';
import { createRenderer, cardRects, modeRects, metaRects, endRects } from './render.js';
import { createTilt } from './tilt.js';
import { TALENTS, talentCost } from './config.js';

const canvas = document.getElementById('c');
const R = createRenderer(canvas);
const tilt = createTilt();

const MODE_KEY = 'zombie.control';
function loadMode() {
  try { return localStorage.getItem(MODE_KEY) === 'tilt' ? 'tilt' : 'stick'; } catch { return 'stick'; }
}
function saveMode(m) {
  try { localStorage.setItem(MODE_KEY, m); } catch { /* 某些 WebView 存不了，不影响玩 */ }
}

let mode = loadMode();
const notice = { text: '', t: 0 };
function say(text) { notice.text = text; notice.t = 2.6; }

// 局外成长存档：墨钱 + 三条天赋等级，丢了也能玩，所以读写都吞异常
const META_KEY = 'zombie.meta.v1';
function loadMeta() {
  const m = { coins: 0, power: 0, vigor: 0, swift: 0 };
  try {
    const raw = JSON.parse(localStorage.getItem(META_KEY) || '{}');
    m.coins = Math.max(0, Math.floor(Number(raw.coins) || 0));
    for (const t of TALENTS) m[t.id] = Math.max(0, Math.min(t.max, Math.floor(Number(raw[t.id]) || 0)));
  } catch { /* 存档坏了就当新号 */ }
  return m;
}
function saveMeta() {
  try { localStorage.setItem(META_KEY, JSON.stringify(meta)); } catch { /* 存不了不影响本局 */ }
}

const meta = loadMeta();
let settled = true;

let seed = 20261111;
let world = createWorld(seed, meta);
world.status = 'title';

const input = { x: 0, y: 0 };
const stick = { active: false, id: null, x: 0, y: 0, dx: 0, dy: 0 };
const keys = new Set();

async function enableTilt() {
  const ok = await tilt.enable();
  say(ok ? '感应已开 · 平持手机为静止' : (tilt.denied ? '未获得方向感应权限，仍用摇杆' : '此设备没有可用的方向传感器'));
  return ok;
}

// 打开感应失败就落回摇杆，不把玩家卡在没输入的状态
async function turnOnTilt() {
  if (await enableTilt()) {
    mode = 'tilt';
    saveMode(mode);
    return true;
  }
  mode = 'stick';
  saveMode(mode);
  return false;
}

async function setMode(next) {
  if (next === 'tilt') {
    await turnOnTilt();
    return;
  }
  tilt.disable();
  mode = 'stick';
  saveMode(mode);
  say('已切到摇杆');
}

function startGame() {
  seed = (seed * 1103515245 + 12345) >>> 0;
  world = createWorld(seed, meta);
  world.status = 'playing';
  settled = false;
  input.x = 0; input.y = 0;
  // 每局开头重新归零，把当前握姿当正中
  if (mode === 'tilt') {
    if (tilt.active) tilt.reset();
    else void turnOnTilt();
  }
}

function hit(rects, lx, ly) {
  for (let i = 0; i < rects.length; i++) {
    const r = rects[i];
    if (lx >= r.x && lx <= r.x + r.w && ly >= r.y && ly <= r.y + r.h) return i;
  }
  return -1;
}

function hitRect(r, x, y) {
  return !!r && x >= r.x && x <= r.x + r.w && y >= r.y && y <= r.y + r.h;
}

// 右上角按钮优先于开局/摇杆，避免误触
function handleControls(x, y) {
  const r = modeRects(mode);
  if (hitRect(r.mode, x, y)) {
    void setMode(mode === 'tilt' ? 'stick' : 'tilt');
    return true;
  }
  if (hitRect(r.zero, x, y)) {
    tilt.reset();
    say('已归零');
    return true;
  }
  return false;
}

// 标题页点天赋行就买一级；买不起/已满给个短提示，不弹窗
function handleTalent(x, y) {
  const rows = metaRects();
  for (const r of rows) {
    if (!hitRect(r, x, y)) continue;
    const t = TALENTS.find(v => v.id === r.id);
    const lv = meta[t.id] || 0;
    if (lv >= t.max) { say(`${t.name}已满级`); return true; }
    const cost = talentCost(lv);
    if (meta.coins < cost) { say(`墨钱不足 · 还差 ${cost - meta.coins}`); return true; }
    meta.coins -= cost;
    meta[t.id] = lv + 1;
    saveMeta();
    say(`${t.name} 至 ${lv + 1} 级`);
    return true;
  }
  return false;
}

canvas.addEventListener('pointerdown', e => {
  e.preventDefault();
  canvas.setPointerCapture(e.pointerId);
  const { x, y } = R.toLogical(e.clientX, e.clientY);

  // 按钮只在标题页和对局中画出来，其它状态不拦点击
  if ((world.status === 'title' || world.status === 'playing') && handleControls(x, y)) return;

  if (world.status === 'title') {
    if (handleTalent(x, y)) return;
    startGame();
    return;
  }
  if (world.status === 'dead' || world.status === 'win') {
    const er = endRects();
    if (hitRect(er[1], x, y)) {
      world = createWorld(seed, meta);
      world.status = 'title';
      return;
    }
    startGame();
    return;
  }
  if (world.status === 'levelup') {
    const i = hit(cardRects(), x, y);
    if (i >= 0 && world.choices[i]) chooseUpgrade(world, world.choices[i].id);
    return;
  }
  stick.active = true;
  stick.id = e.pointerId;
  stick.x = x; stick.y = y;
  stick.dx = 0; stick.dy = 0;
}, { passive: false });

canvas.addEventListener('pointermove', e => {
  if (!stick.active || e.pointerId !== stick.id) return;
  e.preventDefault();
  const { x, y } = R.toLogical(e.clientX, e.clientY);
  let dx = (x - stick.x) / 46;
  let dy = (y - stick.y) / 46;
  const len = Math.hypot(dx, dy);
  if (len > 1) { dx /= len; dy /= len; }
  stick.dx = dx; stick.dy = dy;
  input.x = dx; input.y = dy;
}, { passive: false });

function endStick(e) {
  if (e && stick.id !== null && e.pointerId !== stick.id) return;
  stick.active = false;
  stick.id = null;
  stick.dx = stick.dy = 0;
  input.x = 0; input.y = 0;
}
canvas.addEventListener('pointerup', endStick);
canvas.addEventListener('pointercancel', endStick);

window.addEventListener('keydown', e => {
  const k = e.key.toLowerCase();
  keys.add(k);
  if (['w', 'a', 's', 'd', 'arrowup', 'arrowdown', 'arrowleft', 'arrowright'].includes(k)) e.preventDefault();
});
window.addEventListener('keyup', e => keys.delete(e.key.toLowerCase()));

function keyboardInput() {
  let x = 0, y = 0;
  if (keys.has('a') || keys.has('arrowleft')) x -= 1;
  if (keys.has('d') || keys.has('arrowright')) x += 1;
  if (keys.has('w') || keys.has('arrowup')) y -= 1;
  if (keys.has('s') || keys.has('arrowdown')) y += 1;
  if (x || y) return { x, y };
  return null;
}

window.addEventListener('resize', () => R.resize());
window.addEventListener('orientationchange', () => setTimeout(() => R.resize(), 120));
// 全屏切换时 WebView 只是容器变高，某些版本不派发 resize：直接盯容器尺寸
if (typeof ResizeObserver === 'function') {
  new ResizeObserver(() => R.resize()).observe(document.documentElement);
}
document.addEventListener('contextmenu', e => e.preventDefault());

R.resize();

// 调试入口：?auto=1 直接开战（给无头截图/冒烟用）
if (new URLSearchParams(location.search).get('auto')) startGame();

let last = performance.now();
function frame(now) {
  const dt = Math.min(0.06, (now - last) / 1000);
  last = now;
  const tv = mode === 'tilt' ? tilt.vector() : { x: 0, y: 0 };
  if (world.status === 'playing') {
    let move = keyboardInput();
    if (!move) move = stick.active ? input : (mode === 'tilt' ? tv : input);
    step(world, dt, move);
  }
  // 局终入账只做一次，避免每帧重复加钱
  if (!settled && (world.status === 'dead' || world.status === 'win')) {
    settled = true;
    meta.coins += world.coins;
    saveMeta();
  }
  if (notice.t > 0) notice.t = Math.max(0, notice.t - dt);
  R.draw(world, dt, { stick, now: now / 1000, mode, tiltVec: tv, notice, meta });
  requestAnimationFrame(frame);
}
requestAnimationFrame(frame);

window.__game = {
  get world() { return world; },
  get mode() { return mode; },
  get meta() { return meta; },
  setMode,
  get notice() { return notice; },
};
