#!/usr/bin/env node
/**
 * DSH 守护「静默播放」引擎（创作者任务自循环）。
 *
 * 用缓存的 Playwright Chromium 静音加载网易云官方 H5 单曲页——走官方播放器的
 * 正常播放与上报链路，只把声音关掉，不放伪造请求、不签名重放。
 *
 * 两种模式：
 *   node loop.mjs --run   --song <id> --target 650   循环播放直到达标（默认无头）
 *   node loop.mjs --auth                               有头窗口，用户扫码登录一次
 *
 * 状态原子写入 --state 文件（JSON），守护与守护 App 只读它。
 */
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { createRequire } from 'node:module';
import { chromium } from 'playwright-core';

const require = createRequire(import.meta.url);
const args = process.argv.slice(2);
const flag = (name, def = null) => {
  const i = args.indexOf(`--${name}`);
  return i >= 0 && i + 1 < args.length && !args[i + 1].startsWith('--') ? args[i + 1] : def;
};
const has = (name) => args.includes(`--${name}`);

const MODE = has('auth') ? 'auth' : 'run';
const PLAYLIST = flag('playlist', '');          // 歌单文件路径：JSON {songs:[{id,name,durationSec}]}；空 = 单曲模式（兼容旧入口）
const SONG = flag('song', '');
const TARGET = parseInt(flag('target', '650'), 10);
const GAP = parseInt(flag('gap', '20'), 10);          // 两遍之间的人为间隔（秒）
const STATE = flag('state', path.join(os.homedir(), '.guard/netease-loop/state.json'));
const PROFILE = flag('profile', path.join(os.homedir(), '.guard/netease-loop/profile'));

function findChromium() {
  const override = process.env.GUARD_CHROME_EXE;
  if (override && fs.existsSync(override)) return override;
  const cache = path.join(os.homedir(), 'Library/Caches/ms-playwright');
  const dirs = fs.readdirSync(cache).filter((d) => /^chromium-\d+$/.test(d)).sort((a, b) => parseInt(b.split('-')[1], 10) - parseInt(a.split('-')[1], 10));
  for (const d of dirs) {
    const exe = path.join(cache, d, 'chrome-mac/Chromium.app/Contents/MacOS/Chromium');
    if (fs.existsSync(exe)) return exe;
  }
  throw new Error('找不到缓存的 Playwright Chromium（期望 ~/Library/Caches/ms-playwright/chromium-*/…/Chromium），可设 GUARD_CHROME_EXE 指定');
}

const say = (...a) => console.log(new Date().toISOString().replace('T', ' ').slice(0, 19), ...a);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

let lastWrite = 0;
function writeState(patch, force = false) {
  const cur = readState() || {};
  const next = { ...cur, ...patch, tickAt: Math.floor(Date.now() / 1000) };
  if (!force && Date.now() - lastWrite < 3000 && patch.count === undefined) return;
  lastWrite = Date.now();
  const tmp = `${STATE}.tmp`;
  fs.mkdirSync(path.dirname(STATE), { recursive: true });
  fs.writeFileSync(tmp, JSON.stringify(next, null, 1));
  fs.renameSync(tmp, STATE);
}
function readState() {
  try { return JSON.parse(fs.readFileSync(STATE, 'utf8')); } catch { return null; }
}

process.on('SIGTERM', () => { say('SIGTERM'); process.exit(0); });

const UA = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36';

async function launch(headless) {
  return chromium.launchPersistentContext(PROFILE, {
    executablePath: findChromium(),
    headless,
    viewport: { width: 1280, height: 860 },
    userAgent: UA,
    args: ['--mute-audio', '--autoplay-policy=no-user-gesture-required', '--disable-dev-shm-usage'],
  });
}

async function audioProbe(page) {
  return page.evaluate(() => {
    const a = document.querySelector('audio');
    if (!a) return null;
    return { cur: a.currentTime, dur: a.duration || 0, paused: a.paused, err: a.error ? a.error.code : 0, src: (a.currentSrc || a.src || '').length };
  }).catch(() => null);
}

async function clickPlay(page) {
  await page.evaluate(() => {
    const cand = [...document.querySelectorAll('div,span,i,em,button,a')]
      .filter((el) => el.offsetParent !== null && /ply|pbtn|play|u-btn0|j-play|btn--pl/i.test(`${el.id} ${el.className || ''}`));
    for (const el of cand) { el.click(); }
    const a = document.querySelector('audio');
    if (a && a.paused && a.src) { a.muted = true; a.play().catch(() => {}); }
  }).catch(() => {});
}

async function cookieLoginOk(ctx) {
  const cookies = await ctx.cookies('https://music.163.com').catch(() => []);
  return cookies.some((c) => (c.name === 'MUSIC_U' || c.name === 'MUSIC_A') && c.value && c.value !== 'null');
}

async function authMode() {
  say('AUTH：打开有头窗口，请在窗口里点右上角「登录」并扫码');
  writeState({ state: 'auth-open', message: '等待扫码登录（Mac 屏幕上已开窗口）' }, true);
  const ctx = await launch(false);
  const page = ctx.pages()[0] || await ctx.newPage();
  await page.goto('https://music.163.com/#/', { waitUntil: 'commit', timeout: 30000 }).catch(() => {});
  const deadline = Date.now() + 5 * 60 * 1000;
  while (Date.now() < deadline) {
    await sleep(2000);
    if (await cookieLoginOk(ctx)) {
      say('AUTH：登录态已保存，窗口关闭');
      await ctx.close().catch(() => {});
      writeState({ state: 'idle', loginOk: true, message: '登录成功，可以启动了' }, true);
      process.exit(0);
    }
  }
  await ctx.close().catch(() => {});
  writeState({ state: 'idle', loginOk: false, message: '5 分钟内没有完成登录' }, true);
  process.exit(2);
}

async function runMode() {
  // 两种模式：--playlist 给文件 → 在歌单内顺序循环（target = 整张歌单循环 N 遍）；
  // 只给 --song → 兼容旧入口，单曲循环（target = 同一首循环 N 遍）。
  let songs = [];
  if (PLAYLIST) {
    try {
      const raw = JSON.parse(fs.readFileSync(PLAYLIST, 'utf8'));
      songs = Array.isArray(raw?.songs) ? raw.songs : [];
    } catch (e) {
      writeState({ state: 'error', message: `playlist 文件读不出来：${e.message}` }, true); process.exit(1);
    }
  }
  if (songs.length === 0) {
    if (!SONG || !/^\d{5,}$/.test(SONG)) { writeState({ state: 'error', message: '需要 --playlist 或（兼容旧入口）—song <id>' }, true); process.exit(1); }
    songs = [{ id: SONG, name: '' }];
  }
  const prev = readState() || {};
  // 同歌单续播：kind/name 一致且不是 done 才允许续 count
  const sameTask = prev.kind === 'playlist' && PLAYLIST && prev.playlistSize === songs.length && prev.state !== 'done';
  const count = sameTask && typeof prev.count === 'number' ? prev.count : 0;
  const startedAt = sameTask && prev.startedAt ? prev.startedAt : Math.floor(Date.now() / 1000);
  const base = {
    state: 'running',
    kind: PLAYLIST ? 'playlist' : 'song',
    name: PLAYLIST ? `${songs.length} 首` : '',
    target: TARGET, gap: GAP, count,
    playlistSize: songs.length, playlistIndex: 0, playlistRound: count,
    startedAt,
    message: '',
  };
  writeState(base, true);
  say(`RUN playlist_size=${songs.length} target=${TARGET} 从 ${count} 继续`);
  const ctx = await launch(true);
  const page = ctx.pages()[0] || await ctx.newPage();
  let streamDenied = false;
  page.on('response', async (r) => {
    if (/player\/url/.test(r.url())) {
      try { const j = await r.json(); const u = j?.data?.urls?.[0]; if (!u?.url) streamDenied = true; } catch { /* 忽略解析失败 */ }
    }
  });
  let lastCountAt = Date.now();
  const idleStop = setInterval(async () => {
    if (Date.now() - lastCountAt > 25 * 60 * 1000) {
      say('看门狗：25 分钟没完成一遍，自杀退出（守护会重拉）');
      await ctx.close().catch(() => {});
      process.exit(4);
    }
  }, 60000);

  outer: while (count < TARGET) {
    for (let i = 0; i < songs.length; i++) {
      if (count >= TARGET) break outer;
      const song = songs[i];
      const songId = String(song.id || '');
      if (!/^\d{5,}$/.test(songId)) continue;
      writeState({ playlistIndex: i, playlistRound: count, songName: song.name || songId, message: `第 ${count + 1}/${TARGET} 遍 · 第 ${i + 1}/${songs.length} 首` });
      streamDenied = false;
      const url = `https://music.163.com/song?id=${songId}`;
      await page.goto(url, { waitUntil: 'commit', timeout: 30000 }).catch((e) => say('nav-err', e.message));
      await sleep(4500);
      if (!(await cookieLoginOk(ctx))) {
        writeState({ state: 'login-required', message: '未登录或登录态过期：请用「扫码登录」按钮重开窗口' }, true);
        await ctx.close().catch(() => {});
        process.exit(2);
      }
      const songName = song.name || await page.evaluate(() => document.title).catch(() => '') || songId;
      let audio = await audioProbe(page);
      if (!audio && streamDenied) {
        writeState({ state: 'error', message: `音频地址被拒（登录/版权）：${songName}` }, true);
        await ctx.close().catch(() => {});
        process.exit(3);
      }
      if (!audio) { await clickPlay(page); await sleep(3000); audio = await audioProbe(page); }
      if (!audio) { writeState({ state: 'running', message: `${songName} 播放器没出来，重试` }); await sleep(6000); continue; }
      // 等音频真正推进（登录/版权墙会静默失败）
      let progressDeadline = Date.now() + 40000;
      while (Date.now() < progressDeadline) {
        const a = await audioProbe(page);
        if (a && (a.cur > 0.5 || (a.dur > 0 && a.err > 0))) break;
        await clickPlay(page);
        await sleep(3000);
      }
      const a2 = await audioProbe(page);
      if (!a2 || (a2.cur <= 0.5 && a2.err === 0)) {
        writeState({ state: 'stalled', message: streamDenied ? '音频地址被拒（登录/版权）' : `${songName} 音频未推进`, songName });
        await sleep(15000);
        continue;
      }
      // 盯完播：cur >= dur-2 或 ended 后停 5 秒
      let lastCur = -1, stuckSince = Date.now();
      while (true) {
        const a = await audioProbe(page);
        if (!a) break;
        if (a.cur > lastCur + 0.5) { lastCur = a.cur; stuckSince = Date.now(); }
        if (Date.now() - stuckSince > 90000) { writeState({ state: 'running', message: `${songName} 90 秒没动，重开页面` }); break; }
        if (a.dur > 0 && a.cur >= a.dur - 2.5) {
          await sleep(5000);
          const b = await audioProbe(page);
          if (!b || b.paused || b.cur >= b.dur - 2.5) break;   // 确实放完了
        }
        if (a.err) { writeState({ state: 'running', message: `${songName} 音频出错 err=${a.err}，重开页面` }); break; }
        await sleep(2000);
        writeState({ playlistIndex: i, playlistRound: count, songName, progressSec: Math.round(a.cur), progressDur: Math.round(a.dur), lastProgressAt: Math.floor(Date.now() / 1000) });
      }
    }
    // 跑完一整张歌单：count + 1
    const next = (readState()?.count ?? count) + 1;
    lastCountAt = Date.now();
    const done = next >= TARGET;
    writeState({
      state: done ? 'done' : 'running', count: next,
      playlistRound: next, playlistIndex: songs.length,
      message: done ? `已达成 ${TARGET} 遍（每遍 ${songs.length} 首）` : `第 ${next}/${TARGET} 遍播完，间隔 ${GAP}s`,
    }, true);
    say(`完成第 ${next} 遍（${songs.length} 首）`);
    if (done) break;
    await sleep(GAP * 1000);
  }
  clearInterval(idleStop);
  await ctx.close().catch(() => {});
  writeState({ state: 'done', message: `已达成 ${TARGET} 遍（每遍 ${songs.length} 首），引擎退出` }, true);
  process.exit(0);
}

fs.mkdirSync(path.dirname(STATE), { recursive: true });
if (MODE === 'auth') await authMode(); else await runMode();
