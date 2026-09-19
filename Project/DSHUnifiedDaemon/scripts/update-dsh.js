#!/usr/bin/env node
'use strict'

// 工具面入口（POST /v1/dsh）：把更新请求交给常驻的独立更新器执行，自己只负责投递与等结果。
// 为什么绕一手 launchd：Harness 本体被更新时要重启，若更新逻辑跑在 Harness/网关的子进程里，
// 重启会把执行者一起带走；放在 com.dsh.harness-updater 里则与本体互不影响。
// 真正的安装策略（pnpm、锁版本、启动校验、失败回滚）全在 scripts/dsh-updater.js。

const fs = require('fs')
const path = require('path')
const { spawn, execFileSync } = require('child_process')

const ROOT = process.env.DSH_INSTALL_DIR || '/Users/mac/Library/Application Support/DeepSeekHarness/dsh'
const PACKAGE = '@deepseek-ai/dsh'
const NODE = process.env.DSH_NODE || '/opt/homebrew/bin/node'
const PNPM = process.env.DSH_PNPM || '/opt/homebrew/bin/pnpm'
const START_SCRIPT = path.join(ROOT, 'deepseek-daemon.sh')
const UPDATER_STATE_DIR = process.env.DSH_UPDATER_STATE_DIR || '/Users/mac/.dsh/dsh-updater'
const UPDATER_REQUEST = path.join(UPDATER_STATE_DIR, 'request.json')
const UPDATER_STATUS = path.join(UPDATER_STATE_DIR, 'status.json')
const WEB_PORT = Number(process.env.DSH_WEB_PORT || 3080)
const LAUNCHD_LABEL = process.env.DSH_HARNESS_LABEL || 'com.dsh.harness'
const PID_FILE = process.env.DSH_WEB_PID_FILE || path.join(ROOT, '.runtime', 'dsh-web.pid')
const LOG_FILE = process.env.DSH_WEB_LOG_FILE || path.join(ROOT, '.runtime', 'dsh-web.log')
const WAIT_MS = Number(process.env.DSH_UPDATE_WAIT_MS || 840000) // 守护侧 HTTP 超时 900s，留余量

function ensureRuntimeDir() { fs.mkdirSync(path.dirname(PID_FILE), { recursive: true }) }
function packageVersion() {
  // 不用 require：同一进程内多次查询要拿到安装后的真实版本
  try { return JSON.parse(fs.readFileSync(path.join(ROOT, 'node_modules', '@deepseek-ai', 'dsh', 'package.json'), 'utf8')).version || null } catch { return null }
}
function pinnedVersion() {
  try { return (JSON.parse(fs.readFileSync(path.join(ROOT, 'package.json'), 'utf8')).dependencies || {})[PACKAGE] || null } catch { return null }
}
function registry() {
  try {
    const m = /^registry\s*=\s*(\S+)/m.exec(fs.readFileSync(path.join(ROOT, '.npmrc'), 'utf8'))
    if (m) return m[1].replace(/\/$/, '')
  } catch {}
  return 'https://registry.npmjs.org/'
}
async function remoteLatest() {
  try {
    const res = await fetch(`${registry()}/${PACKAGE.replace('/', '%2F')}`,
      { signal: AbortSignal.timeout(8000), headers: { accept: 'application/json' } })
    if (!res.ok) return null
    const doc = await res.json()
    return (doc['dist-tags'] || {}).latest || null
  } catch { return null }
}
function run(command, args, timeoutMs = 600000) {
  return new Promise((resolve, reject) => {
    const child = spawn(command, args, { cwd: ROOT, env: { ...process.env, PATH: `/opt/homebrew/bin:${process.env.PATH || ''}` } })
    let stdout = '', stderr = '', timedOut = false
    const timer = setTimeout(() => { timedOut = true; child.kill('SIGTERM') }, timeoutMs)
    child.stdout.on('data', c => { stdout += c })
    child.stderr.on('data', c => { stderr += c })
    child.once('error', reject)
    child.once('exit', (code, signal) => { clearTimeout(timer); resolve({ ok: code === 0 && !timedOut, code, signal, stdout, stderr, timedOut }) })
  })
}
function readPid() { try { const pid = Number(fs.readFileSync(PID_FILE, 'utf8').trim()); return Number.isInteger(pid) && pid > 0 ? pid : null } catch { return null } }
function isAlive(pid) { if (!pid) return false; try { process.kill(pid, 0); return true } catch { return false } }
// Harness 由 LaunchAgent com.dsh.harness（launchd KeepAlive）保活；pid 文件只是缓存，
// 真实状态以 3080 监听进程为准（lsof 查端口），避免 pid 文件过期导致误报 stopped。
function portPid() {
  try {
    const out = execFileSync('/usr/sbin/lsof', ['-nP', '-t', '-iTCP:' + WEB_PORT, '-sTCP:LISTEN'], { encoding: 'utf8', timeout: 5000 })
    return Number(out.split(/\r?\n/).find(x => x.trim())) || null
  } catch { return null }
}
function launchctl(args, timeoutMs = 10000) {
  try { execFileSync('/bin/launchctl', args, { timeout: timeoutMs, stdio: ['ignore', 'pipe', 'pipe'] }); return true } catch { return false }
}
async function stop() {
  const pid = readPid()
  if (!pid || !isAlive(pid)) { try { fs.unlinkSync(PID_FILE) } catch {}; return { stopped: false, pid: null } }
  try { process.kill(pid, 'SIGTERM') } catch {}
  const deadline = Date.now() + 8000
  while (Date.now() < deadline && isAlive(pid)) await new Promise(r => setTimeout(r, 200))
  if (isAlive(pid)) { try { process.kill(pid, 'SIGKILL') } catch {} }
  try { fs.unlinkSync(PID_FILE) } catch {}
  return { stopped: true, pid }
}
function start() {
  ensureRuntimeDir()
  const log = fs.openSync(LOG_FILE, 'a')
  const child = spawn('/bin/sh', [START_SCRIPT], { cwd: ROOT, env: { ...process.env, PATH: `/opt/homebrew/bin:${process.env.PATH || ''}` }, detached: true, stdio: ['ignore', log, log] })
  child.unref()
  fs.writeFileSync(PID_FILE, String(child.pid), { mode: 0o600 })
  return { started: true, pid: child.pid }
}
function updaterRunning() { return launchctl(['print', `gui/${process.getuid()}/com.dsh.harness-updater`]) }

async function update({ restart = true, version = 'latest', dryRun = false, force = false } = {}) {
  if (!updaterRunning()) {
    const err = new Error('独立更新器 com.dsh.harness-updater 未运行，无法更新'); err.code = 'UPDATER_NOT_RUNNING'
    err.status = 503; err.retryable = true; throw err
  }
  const requestedAt = new Date().toISOString()
  fs.mkdirSync(UPDATER_STATE_DIR, { recursive: true })
  const request = { action: 'update', requestedAt, version: version || 'latest', restart: restart !== false }
  if (dryRun) request.dryRun = true
  if (force) request.force = true
  fs.writeFileSync(UPDATER_REQUEST, JSON.stringify(request), { mode: 0o600 })
  const deadline = Date.now() + WAIT_MS
  while (Date.now() < deadline) {
    const result = (() => { try { return JSON.parse(fs.readFileSync(UPDATER_STATUS, 'utf8')) } catch { return null } })()
    if (result && result.requestedAt === requestedAt && (result.state === 'completed' || result.state === 'failed')) {
      if (result.state === 'failed') {
        const error = new Error(result.message || 'DSH 更新失败')
        error.code = result.code || 'INSTALL_FAILED'; error.status = 500; error.retryable = true
        error.details = result.details
        throw error
      }
      return result
    }
    await new Promise(resolve => setTimeout(resolve, 1000))
  }
  const error = new Error('独立更新器响应超时'); error.code = 'UPDATER_TIMEOUT'; error.status = 504; error.retryable = true
  throw error
}

async function status() {
  const version = packageVersion()
  const pin = pinnedVersion()
  let pid = readPid()
  let running = isAlive(pid)
  let managedBy = running ? 'pid-file' : null
  if (!running) {
    pid = portPid()
    if (pid) { running = true; managedBy = 'launchd' }
  }
  const latest = await remoteLatest()
  return {
    package: PACKAGE, version, pinned: pin, latest,
    upToDate: !!latest && version === latest,
    updateAvailable: !!latest && !!version && version !== latest,
    installDir: ROOT, packageManager: 'pnpm', running, pid: running ? pid : null, managedBy,
    updaterRunning: updaterRunning(), startScript: START_SCRIPT,
  }
}

module.exports = { update, status, start, stop, packageVersion }

// ---- CLI（供统一守护程序的工具面以子进程方式调用；require 用法不受影响） ----
const cliArgs = process.argv.slice(2)
if (cliArgs.includes('--status') || cliArgs.includes('--update')) {
  ;(async () => {
    const toArg = cliArgs.find(a => a.startsWith('--to='))
    try {
      if (cliArgs.includes('--status')) {
        console.log(JSON.stringify(await status()))
      } else {
        console.log(JSON.stringify(await update({
          restart: !cliArgs.includes('--no-restart'),
          version: toArg ? toArg.slice('--to='.length) : 'latest',
          dryRun: cliArgs.includes('--dry-run'),
          force: cliArgs.includes('--force'),
        })))
      }
    } catch (error) {
      console.log(JSON.stringify({ code: error.code || 'INTERNAL_ERROR', message: error.message,
        status: error.status || 500, retryable: error.retryable === true, details: error.details }))
      process.exitCode = 1
    }
  })()
}
