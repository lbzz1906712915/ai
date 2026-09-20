#!/usr/bin/env node
'use strict'

// 独立更新器：由 launchd（com.dsh.harness-updater）常驻，不依赖 Harness、网关或模型进程。
//
// 为什么必须用 pnpm 而不是 npm（2026-09-19 实测教训）：
//   1. 安装树是 pnpm isolated linker 建的（node_modules/.pnpm + 软链）。npm install 会把这棵
//      软链树整棵重算，本机 8G 内存下直接 V8 堆溢出：FATAL ERROR: JavaScript heap out of memory。
//   2. @deepseek-ai/dsh 的兄弟包之间用 ^0.1.x 互相依赖，任一次重新解析都会把不同兄弟包
//      拉到不同版本（曾出现 CLI=alpha.5 而 session-controller=0.1.2-rc.1，启动即
//      ERR_PACKAGE_PATH_NOT_EXPORTED）。所以安装前先写 pnpm-workspace.yaml 的 overrides，
//      把 @deepseek-ai/dsh-* 整套钉到同一版本。
//   3. pnpm 11 默认不跑依赖的安装脚本，原生模块（node-pty / koffi / subprocess-local）会被跳过，
//      且退出码非 0。这里把被跳过的包名回写进 allowBuilds 后重试一次。
//   4. 装完必须真正确认 Harness 起来了才算成功：插件不兼容时进程能起、端口能听，但页面 404、
//      stderr 里全是插件加载崩溃。因此校验看的是「进程存活 + 首页非 404 + 启动后 stderr 无新增 Error」，
//      任一条不满足就自动回滚到更新前的版本与配置。

const fs = require('fs')
const path = require('path')
const { spawn, execFileSync } = require('child_process')

const ROOT = process.env.DSH_INSTALL_DIR || '/Users/mac/Library/Application Support/DeepSeekHarness/dsh'
const STATE_DIR = process.env.DSH_UPDATER_STATE_DIR || '/Users/mac/.dsh/dsh-updater'
const REQUEST = path.join(STATE_DIR, 'request.json')
const STATUS = path.join(STATE_DIR, 'status.json')
const LOCK = path.join(STATE_DIR, 'update.lock')
const PACKAGE = '@deepseek-ai/dsh'
const NODE = process.env.DSH_NODE || '/opt/homebrew/bin/node'
const PNPM = process.env.DSH_PNPM || '/opt/homebrew/bin/pnpm'
const HARNESS_LABEL = process.env.DSH_HARNESS_LABEL || 'com.dsh.harness'
const HARNESS_PLIST = process.env.DSH_HARNESS_PLIST ||
  path.join(process.env.HOME || '/Users/mac', 'Library/LaunchAgents', `${HARNESS_LABEL}.plist`)
const WEB_PORT = Number(process.env.DSH_WEB_PORT || 3080)
const HARNESS_ERR_LOG = process.env.DSH_HARNESS_ERR_LOG || '/Users/mac/.dsh/harness.err.log'
const PKG_FILE = path.join(ROOT, 'package.json')
const WS_FILE = path.join(ROOT, 'pnpm-workspace.yaml')
const LOCK_FILE = path.join(ROOT, 'pnpm-lock.yaml')
const SNAP_FILES = [PKG_FILE, WS_FILE, LOCK_FILE]
const SNAPSHOT_ROOT = path.join(STATE_DIR, 'snapshots')
const INSTALL_TIMEOUT = Number(process.env.DSH_INSTALL_TIMEOUT_MS || 420000)
const POLL_MS = 500

fs.mkdirSync(STATE_DIR, { recursive: true })

function atomicWrite(file, value) {
  const tmp = `${file}.tmp-${process.pid}`
  fs.writeFileSync(tmp, JSON.stringify(value, null, 2), { mode: 0o600 })
  fs.renameSync(tmp, file)
}
function now() { return new Date().toISOString() }
function readJson(file) { try { return JSON.parse(fs.readFileSync(file, 'utf8')) } catch { return null } }
function sleep(ms) { return new Promise(r => setTimeout(r, ms)) }
function log(...parts) { console.log(new Date().toISOString(), ...parts) }

// ---- 版本与注册表 ----
function registry() {
  try {
    const rc = fs.readFileSync(path.join(ROOT, '.npmrc'), 'utf8')
    const m = /^registry\s*=\s*(\S+)/m.exec(rc)
    if (m) return m[1].replace(/\/$/, '')
  } catch {}
  return 'https://registry.npmjs.org/'
}
async function resolveVersion(spec) {
  const url = `${registry()}/${PACKAGE.replace('/', '%2F')}`
  const res = await fetch(url, { signal: AbortSignal.timeout(25000), headers: { accept: 'application/json' } })
  if (!res.ok) throw Object.assign(new Error(`注册表返回 ${res.status}`), { code: 'REGISTRY_UNREACHABLE' })
  const doc = await res.json()
  const target = (!spec || spec === 'latest') ? (doc['dist-tags'] || {}).latest : spec
  if (!target || !(doc.versions || {})[target]) {
    throw Object.assign(new Error(`版本不存在：${spec}`), { code: 'VERSION_NOT_FOUND' })
  }
  return target
}
function installedVersion() {
  // 不能用 require：Node 会缓存同一份 package.json，装完再读还是旧版本号
  try {
    return JSON.parse(fs.readFileSync(path.join(ROOT, 'node_modules', '@deepseek-ai', 'dsh', 'package.json'), 'utf8')).version || null
  } catch { return null }
}

// ---- 钉版本：package.json + pnpm-workspace.yaml overrides ----
function writePins(target) {
  const pkg = readJson(PKG_FILE) || { name: 'dsh', private: true, dependencies: {} }
  if (pkg.pnpm) delete pkg.pnpm // pnpm 11 不再读 package.json 的 pnpm 字段，留着只会告警
  pkg.dependencies = pkg.dependencies || {}
  // 直依赖里的每个 @deepseek-ai/* 都要钉到同一目标版本：overrides 只管传递依赖，
  // 直依赖写死的旧 spec 会被 pnpm 当真（2026-09-19 实测：preset 插件用的
  // @deepseek-ai/dsh-tools 留在 package.json 里，pnpm 给它装了 0.0.1-rc.1）。
  for (const name of Object.keys(pkg.dependencies)) {
    if (name === PACKAGE || name.startsWith('@deepseek-ai/')) pkg.dependencies[name] = target
  }
  fs.writeFileSync(PKG_FILE, JSON.stringify(pkg, null, 2) + '\n')
  // 覆盖式写 overrides，整棵 @deepseek-ai/dsh-* 锁到同一版本；
  // minimumReleaseAgeExclude 整块按目标版本重写，否则 pnpm 的「新版本冷却」会把
  // 清单里没有的包退回旧版本（同样实测踩过）。
  let ws = ''
  try { ws = fs.readFileSync(WS_FILE, 'utf8') } catch {}
  ws = rewriteOverrides(ws, target)
  ws = rewriteReleaseAge(ws, target, Object.keys(pkg.dependencies))
  fs.writeFileSync(WS_FILE, ws)
}

function rewriteOverrides(ws, target) {
  const overrideKey = `'@deepseek-ai/dsh-*': ${target}`
  const block = /^overrides:[ \t]*\r?\n(?:[ \t]+.*\r?\n)*/m
  if (block.test(ws)) return ws.replace(block, `overrides:\n  ${overrideKey}\n`)
  return `overrides:\n  ${overrideKey}\n\n` + ws
}

// 把 minimumReleaseAgeExclude 里所有 @deepseek-ai/* 条目改写成目标版本，
// 并补上直依赖里出现的 @deepseek-ai/* 包名。
function rewriteReleaseAge(ws, target, directDeps) {
  const block = /^minimumReleaseAgeExclude:[ \t]*\r?\n((?:[ \t]*-.*\r?\n)*)/m
  const kept = []
  const names = new Set()
  const matched = ws.match(block)
  if (matched) {
    for (const line of matched[1].split('\n')) {
      const raw = line.replace(/^\s*-\s*/, '').trim().replace(/^'(.*)'$/, '$1').replace(/^"(.*)"$/, '$1')
      if (!raw) continue
      const at = raw.lastIndexOf('@')
      if (at <= 0) { kept.push('  - ' + raw); continue }
      const name = raw.slice(0, at)
      if (name.startsWith('@deepseek-ai/')) names.add(name)
      else kept.push('  - ' + raw)
    }
  }
  for (const n of directDeps || []) if (n.startsWith('@deepseek-ai/')) names.add(n)
  if (!names.size && !kept.length) return ws
  const lines = [...names].sort().map(n => `  - '${n}@${target}'`)
    .concat(kept)
  const out = `minimumReleaseAgeExclude:\n${lines.join('\n')}\n`
  return block.test(ws) ? ws.replace(block, out) : ws + '\n' + out
}

// ---- pnpm 跳过的原生构建：回写 allowBuilds 后重试 ----
const PLACEHOLDER = 'set this to true or false'
function ignoredBuilds(output) {
  const m = /Ignored build scripts:([^\n]*)/.exec(output || '')
  if (!m) return []
  return m[1].split(/,\s+/).map(x => x.trim()).filter(Boolean).map(entry => {
    const at = entry.lastIndexOf('@') // '@scope/name@1.2.3' / 'name@1.2.3' → 取包名
    return at > 0 ? entry.slice(0, at) : entry
  }).filter(Boolean)
}
function quoteKey(name) {
  return /[^a-zA-Z0-9._-]/.test(name) ? `'${name}'` : name
}
function allowBuildsAdd(names) {
  if (!names.length) return false
  let ws = ''
  try { ws = fs.readFileSync(WS_FILE, 'utf8') } catch {}
  const map = new Map()
  const block = /^allowBuilds:[ \t]*\r?\n((?:[ \t]+\S.*\r?\n)*)/m
  const found = block.exec(ws)
  if (found) {
    for (const line of found[1].split(/\r?\n/)) {
      const kv = /^[ \t]+([^:]+):[ \t]*(.*)$/.exec(line)
      if (!kv) continue
      const key = kv[1].trim().replace(/^['"]|['"]$/g, '')
      const val = kv[2].trim()
      map.set(key, val === PLACEHOLDER ? 'true' : val) // pnpm 非交互时留下的占位符视为未决，直接放行
    }
    ws = ws.replace(block, '')
  }
  for (const n of names) map.set(n, 'true')
  const text = '\nallowBuilds:\n' + [...map].map(([k, v]) => `  ${quoteKey(k)}: ${v}\n`).join('')
  fs.writeFileSync(WS_FILE, (ws ? ws.replace(/\s*$/, '\n') : '') + text)
  return true
}

// ---- 子进程 ----
function run(command, args, timeoutMs = 60000, opts = {}) {
  return new Promise((resolve, reject) => {
    const child = spawn(command, args, {
      cwd: opts.cwd || ROOT,
      env: { ...process.env, PATH: `/opt/homebrew/bin:${process.env.PATH || ''}`,
        NODE_OPTIONS: process.env.NODE_OPTIONS || '--max-old-space-size=4096' },
    })
    let stdout = '', stderr = '', timedOut = false
    const timer = setTimeout(() => { timedOut = true; try { child.kill('SIGTERM') } catch {} }, timeoutMs)
    child.stdout.on('data', c => { stdout += c })
    child.stderr.on('data', c => { stderr += c })
    child.once('error', reject)
    child.once('exit', (code, signal) => {
      clearTimeout(timer)
      resolve({ ok: code === 0 && !timedOut, code, signal, stdout, stderr, timedOut })
    })
  })
}
function launchctl(args, timeoutMs = 10000) {
  try { execFileSync('/bin/launchctl', args, { timeout: timeoutMs, stdio: ['ignore', 'pipe', 'pipe'] }); return true } catch { return false }
}
function jobLoaded() { return launchctl(['print', `gui/${process.getuid()}/${HARNESS_LABEL}`]) }
function portPid() {
  try {
    return Number(execFileSync('/usr/sbin/lsof', ['-nP', '-t', `-iTCP:${WEB_PORT}`, '-sTCP:LISTEN'],
      { encoding: 'utf8' }).trim().split(/\s+/)[0]) || null
  } catch { return null }
}
function httpCode(ms = 8000) {
  try {
    const out = execFileSync('/usr/bin/curl', ['-s', '-m', String(Math.ceil(ms / 1000)), '-o', '/dev/null',
      '-w', '%{http_code}', `http://127.0.0.1:${WEB_PORT}/`], { encoding: 'utf8', timeout: ms + 2000 })
    return Number(out.trim()) || 0
  } catch { return 0 }
}
async function waitPort(timeoutMs = 40000) {
  const until = Date.now() + timeoutMs
  while (Date.now() < until) { const pid = portPid(); if (pid) return pid; await sleep(POLL_MS) }
  return null
}

// ---- 启动校验：进程活着 + 首页不再 404 + 启动后 stderr 无新增 Error ----
function errSize() { try { return fs.statSync(HARNESS_ERR_LOG).size } catch { return 0 } }
function errTailSince(offset, max = 2500) {
  try {
    const size = fs.statSync(HARNESS_ERR_LOG).size
    if (size <= offset) return ''
    const fd = fs.openSync(HARNESS_ERR_LOG, 'r')
    try {
      const len = Math.min(size - offset, max)
      const buf = Buffer.alloc(len)
      fs.readSync(fd, buf, 0, len, size - len)
      return buf.toString('utf8')
    } finally { fs.closeSync(fd) }
  } catch { return '' }
}
async function verifyHarness(errOffset) {
  const pid = await waitPort()
  if (!pid) return { ok: false, reason: '端口未监听', pid: null }
  await sleep(8000) // 越过 launchd ThrottleInterval，捕捉插件崩溃后的重启循环
  if (portPid() !== pid) return { ok: false, reason: '进程重启（疑似崩溃循环）', pid, now: portPid() }
  const code = httpCode()
  if (!code || code === 404) return { ok: false, reason: `首页返回 ${code || '无响应'}`, pid, code }
  const fresh = errTailSince(errOffset)
  if (/Error:|failed to (import|apply) loader entry|Cannot find|out of memory/i.test(fresh)) {
    return { ok: false, reason: '启动日志出现新错误', pid, code, stderr: fresh.slice(-2000) }
  }
  return { ok: true, pid, code }
}

// ---- 用户本地前端补丁（patches/apply-*.js）：pnpm 重装会覆盖已装文件，必须重打 ----
function applyLocalPatches() {
  const dir = path.join(ROOT, 'patches')
  let files = []
  try { files = fs.readdirSync(dir).filter(f => /^apply-.*\.js$/.test(f)) } catch { return [] }
  const results = []
  for (const f of files) {
    const r = await_runSync([NODE, path.join(dir, f)], 60000)
    results.push({ file: f, ok: r.ok, note: (r.stdout || r.stderr || '').split(/\r?\n/).filter(Boolean).slice(-1)[0] || '' })
  }
  return results
}
function await_runSync(argv, timeout) {
  try {
    const stdout = execFileSync(argv[0], argv.slice(1), { cwd: ROOT, timeout, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] })
    return { ok: true, stdout, stderr: '' }
  } catch (e) { return { ok: false, stdout: String(e.stdout || ''), stderr: String(e.stderr || e.message) } }
}

// ---- 快照与回滚 ----
function snapshot(tag) {
  const dir = path.join(SNAPSHOT_ROOT, tag)
  fs.mkdirSync(dir, { recursive: true })
  for (const f of SNAP_FILES) { try { fs.copyFileSync(f, path.join(dir, path.basename(f))) } catch {} }
  return dir
}
function restore(dir) {
  for (const f of SNAP_FILES) {
    const src = path.join(dir, path.basename(f))
    if (fs.existsSync(src)) fs.copyFileSync(src, f)
  }
}
function pruneSnapshots(keep = 5) {
  try {
    const all = fs.readdirSync(SNAPSHOT_ROOT).sort()
    for (const d of all.slice(0, Math.max(0, all.length - keep))) {
      fs.rmSync(path.join(SNAPSHOT_ROOT, d), { recursive: true, force: true })
    }
  } catch {}
}

// ---- 安装主流程 ----
// 装指定版本：先删 pnpm-lock.yaml。
// 原因：兄弟包之间声明的是 ^0.1.x，pnpm 只要锁文件里的旧版本仍落在范围内就不再重算，
// 于是 overrides 不生效，出现"CLI 换版、231 个 @deepseek-ai/dsh-* 兄弟包没跟"的混装树
// （2026-09-19 用 0.1.5-rc.1 实测）。删锁强制整棵重算，才拿得到一致版本集。
async function pnpmInstall({ dropLock = false } = {}) {
  if (dropLock) { try { fs.unlinkSync(LOCK_FILE) } catch {} }
  let r = await run(PNPM, ['install', '--no-frozen-lockfile'], INSTALL_TIMEOUT)
  const skipped = ignoredBuilds(`${r.stdout}\n${r.stderr}`)
  if (!r.ok && skipped.length) {
    allowBuildsAdd(skipped)
    log(`allowBuilds 追加：${skipped.join(', ')}，重试安装`)
    r = await run(PNPM, ['install', '--no-frozen-lockfile'], INSTALL_TIMEOUT)
  }
  return { result: r, buildsApproved: skipped }
}
// 混装检测：@deepseek-ai/dsh-* 里有没有不是目标版本的目录（只报告，不判失败）
function dshTreeMismatch(target) {
  const dir = path.join(ROOT, 'node_modules', '.pnpm')
  let entries = []
  try { entries = fs.readdirSync(dir) } catch { return [] }
  const bad = new Map()
  for (const e of entries) {
    const m = /^@deepseek-ai\+(dsh[a-z0-9-]*)@([^_]+)/.exec(e)
    if (m && m[2] !== target) bad.set(`${m[1]}@${m[2]}`, true)
  }
  return [...bad.keys()]
}

function ensureJobLoaded() {
  if (jobLoaded()) return true
  return launchctl(['bootstrap', `gui/${process.getuid()}`, HARNESS_PLIST])
}
function restartJob() { return launchctl(['kickstart', '-k', `gui/${process.getuid()}/${HARNESS_LABEL}`]) }

// 回滚：把 package.json / pnpm-workspace.yaml / pnpm-lock.yaml 换回快照，重装并把服务拉起来
async function rollbackTo(snap, before, request, cause) {
  atomicWrite(STATUS, { ok: true, state: 'rolling-back', requestedAt: request.requestedAt,
    backTo: before, reason: cause, updatedAt: now() })
  restore(snap)
  if (!before) return { attempted: false, reason: '更新前没有可用版本，不回滚' }
  log(`回滚到 ${before}（原因：${cause}）`)
  const rb = await pnpmInstall()
  applyLocalPatches()
  const offset = errSize()
  ensureJobLoaded()
  restartJob()
  const back = await verifyHarness(offset)
  return { attempted: true, to: installedVersion(), installOk: rb.result.ok, running: back.ok,
    pid: back.pid, reason: back.reason || null }
}

async function update(request) {
  const before = installedVersion()
  const target = await resolveVersion(request.version)
  if (request.dryRun) {
    return { ok: true, state: 'completed', dryRun: true, package: PACKAGE, before, target,
      upToDate: before === target, completedAt: now() }
  }
  if (before === target && !request.force) {
    return { ok: true, state: 'completed', package: PACKAGE, before, after: target, changed: false,
      skipped: '已是该版本', pid: portPid(), completedAt: now() }
  }
  const snap = snapshot(new Date().toISOString().replace(/[:.]/g, '-'))
  writePins(target)
  // 装包期间把自启任务摘掉：否则 launchd 会拿着改到一半的 node_modules 反复拉活、刷日志
  if (jobLoaded()) launchctl(['bootout', `gui/${process.getuid()}/${HARNESS_LABEL}`])
  // npm 遗留的 package-lock.json 会把人带回 npm 路线，删掉
  try { fs.rmSync(path.join(ROOT, 'package-lock.json')) } catch {}

  atomicWrite(STATUS, { ok: true, state: 'installing', requestedAt: request.requestedAt,
    before, target, startedAt: now() })
  try {
    const { result, buildsApproved } = await pnpmInstall({ dropLock: true })
    const after = installedVersion()
    if (!result.ok || after !== target) {
      const rb = await rollbackTo(snap, before, request, '安装未达目标版本')
      throw Object.assign(
        new Error(result.timedOut ? 'DSH 安装超时' : `DSH 安装失败（目标 ${target}，实际 ${after || '未知'}）`),
        { code: result.timedOut ? 'INSTALL_TIMEOUT' : 'INSTALL_FAILED',
          details: { exitCode: result.code, target, rollback: rb,
            stderr: String(result.stderr || '').slice(-1500), stdout: String(result.stdout || '').slice(-1500) } })
    }
    // 兄弟包不齐 = pnpm 的「新版本冷却」把排除清单里没点名的包退回旧版本（实测：
    // preset 插件依赖的 @deepseek-ai/dsh-tools 被装成 0.0.1-rc.1）。把实际装出来的
    // 旧版本包名按目标版本补进排除清单，趁 Harness 还没起来再装一次。
    const stale = dshTreeMismatch(target)
    let treeRepair = null
    if (stale.length) {
      const names = stale.map(s => '@deepseek-ai/' + s.split('@')[0])
      fs.writeFileSync(WS_FILE, rewriteReleaseAge(fs.readFileSync(WS_FILE, 'utf8'), target, names))
      log(`release-age 排除清单补 ${names.length} 个包名后重装：${names.slice(0, 3).join(', ')}${names.length > 3 ? ' 等' : ''}`)
      const again = await pnpmInstall({})
      if (!again.result.ok) {
        const rb = await rollbackTo(snap, before, request, '补齐同版本后重装失败')
        throw Object.assign(new Error(`补齐 dsh-* 同版本后安装失败（目标 ${target}）`),
          { code: 'INSTALL_FAILED', details: { target, rollback: rb, stderr: String(again.result.stderr || '').slice(-1500) } })
      }
      treeRepair = { pinnedNames: names.length, stillMismatched: dshTreeMismatch(target).length }
    }
    const patched = applyLocalPatches()
    if (request.restart === false) {
      pruneSnapshots()
      return { ok: true, state: 'completed', package: PACKAGE, before, after, changed: true,
        restarted: false, note: '按请求未重启，新版尚未生效', buildsApproved, localPatches: patched, completedAt: now() }
    }
    atomicWrite(STATUS, { ok: true, state: 'restarting', requestedAt: request.requestedAt, before, after,
      changed: true, startedAt: now(), updatedAt: now() })
    const errOffset = errSize()
    ensureJobLoaded()
    restartJob()
    const check = await verifyHarness(errOffset)
    if (!check.ok) {
      const rb = await rollbackTo(snap, before, request, check.reason)
      throw Object.assign(new Error(`新版 ${target} 启动失败：${check.reason}`), {
        code: 'HARNESS_NOT_READY',
        details: { target, rollback: rb, harnessStderr: check.stderr || null } })
    }
    pruneSnapshots()
    const mismatch = dshTreeMismatch(after)
    if (mismatch.length) log(`注意：${mismatch.length} 个 dsh-* 目录版本不等于 ${after}（示例：${mismatch.slice(0, 3).join(', ')}）`)
    return { ok: true, state: 'completed', package: PACKAGE, before, after, changed: true,
      restarted: true, pid: check.pid, httpCode: check.code, buildsApproved, localPatches: patched,
      treeWarning: mismatch.length ? { notMatching: after, count: mismatch.length, sample: mismatch.slice(0, 5) } : null,
      completedAt: now() }
  } finally {
    ensureJobLoaded() // 任何失败路径都不把自启任务留在"已摘掉"状态
  }
}

async function main() {
  let active = false
  while (true) {
    const request = readJson(REQUEST)
    const lockPid = Number(readJson(LOCK) || 0)
    const lockAlive = lockPid && (() => { try { process.kill(lockPid, 0); return true } catch { return false } })()
    if (!active && request && request.action === 'update' && !lockAlive) {
      active = true
      fs.writeFileSync(LOCK, JSON.stringify(process.pid), { mode: 0o600 })
      try {
        const result = await update(request)
        atomicWrite(STATUS, { ...result, requestedAt: request.requestedAt }) // 客户端按 requestedAt 认领结果
        log(`更新完成：${result.before || '?'} → ${result.after || result.target || '?'}`)
      } catch (error) {
        atomicWrite(STATUS, { ok: false, state: 'failed', requestedAt: request.requestedAt,
          code: error.code || 'UPDATER_FAILED', message: error.message, details: error.details, failedAt: now() })
        log(`更新失败：${error.code || 'UPDATER_FAILED'} ${error.message}`)
      } finally {
        try { fs.unlinkSync(LOCK) } catch {}
        try { fs.unlinkSync(REQUEST) } catch {}
        active = false
      }
    }
    await sleep(POLL_MS)
  }
}

main()
