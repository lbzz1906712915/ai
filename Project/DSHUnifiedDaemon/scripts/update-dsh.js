#!/usr/bin/env node
'use strict'

const fs = require('fs')
const path = require('path')
const { spawn, execFileSync } = require('child_process')

// Harness 安装目录：由调用方（守护）传 DSH_INSTALL_DIR，未传时回落本机默认值
const ROOT = process.env.DSH_INSTALL_DIR || '/Users/mac/Documents/dsh'
const PACKAGE = '@deepseek-ai/dsh'
const NODE = process.env.DSH_NODE || '/opt/homebrew/bin/node'
const NPM = process.env.DSH_NPM || '/opt/homebrew/bin/npm'
const START_SCRIPT = path.join(ROOT, 'deepseek-daemon.sh')
const WEB_PORT = Number(process.env.DSH_WEB_PORT || 3080)
const LAUNCHD_LABEL = process.env.DSH_HARNESS_LABEL || 'com.dsh.harness'
const PID_FILE = process.env.DSH_WEB_PID_FILE || path.join(ROOT, '.runtime', 'dsh-web.pid')
const LOG_FILE = process.env.DSH_WEB_LOG_FILE || path.join(ROOT, '.runtime', 'dsh-web.log')

function ensureRuntimeDir() { fs.mkdirSync(path.dirname(PID_FILE), { recursive: true }) }
function packageVersion() {
  try { return require(path.join(ROOT, 'node_modules', '@deepseek-ai', 'dsh', 'package.json')).version } catch { return null }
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
    return Number(out.split(/\r?\n/).find(x => x.trim()) ) || null
  } catch { return null }
}
function launchctl(args, timeoutMs = 10000) {
  try { execFileSync('/bin/launchctl', args, { timeout: timeoutMs, stdio: ['ignore', 'pipe', 'pipe'] }); return true } catch { return false }
}
function launchdLoaded() { return launchctl(['print', `gui/${process.getuid()}/${LAUNCHD_LABEL}`]) }
async function waitPort(ms = 30000) {
  const deadline = Date.now() + ms
  while (Date.now() < deadline) { const pid = portPid(); if (pid) return pid; await new Promise(r => setTimeout(r, 500)) }
  return null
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
async function update({ restart = true } = {}) {
  const before = packageVersion()
  const result = await run(NPM, ['install', `${PACKAGE}@latest`, '--save-exact', '--no-audit', '--no-fund'], 600000)
  if (!result.ok) {
    const error = new Error(result.timedOut ? 'DSH 安装超时' : 'DSH 安装失败')
    error.code = result.timedOut ? 'INSTALL_TIMEOUT' : 'INSTALL_FAILED'; error.status = result.timedOut ? 504 : 500; error.retryable = result.timedOut; error.details = { exitCode: result.code, stderr: result.stderr.slice(-3000), stdout: result.stdout.slice(-1000) }; throw error
  }
  const after = packageVersion()
  let stopped = null, started = null, viaLaunchd = false
  if (restart && launchdLoaded()) {
    // launchd 托管模式：kickstart -k 只重启 Harness 本体，由 launchd 自动拉起新代码，
    // 不再手动 stop/start（那会与 launchd KeepAlive 互相干扰）。
    viaLaunchd = launchctl(['kickstart', '-k', `gui/${process.getuid()}/${LAUNCHD_LABEL}`])
    if (viaLaunchd) {
      const pid = await waitPort()
      if (pid) { ensureRuntimeDir(); fs.writeFileSync(PID_FILE, String(pid), { mode: 0o600 }) }
      started = { started: true, pid, managedBy: 'launchd' }
    }
  }
  if (restart && !viaLaunchd) { stopped = await stop(); started = start() }
  return { package: PACKAGE, before, after, changed: before !== after, restarted: Boolean(restart), managedBy: viaLaunchd ? 'launchd' : 'manual', stopped, started, install: { exitCode: result.code, stdout: result.stdout.slice(-3000), stderr: result.stderr.slice(-3000) } }
}
function status() {
  const version = packageVersion()
  let pid = readPid()
  let running = isAlive(pid)
  let managedBy = running ? 'pid-file' : null
  if (!running) {
    pid = portPid()
    if (pid) { running = true; managedBy = 'launchd' }
  }
  return { package: PACKAGE, version, running, pid: running ? pid : null, managedBy, startScript: START_SCRIPT }
}
module.exports = { update, status, start, stop, packageVersion }

// ---- CLI（供统一守护程序的工具面以子进程方式调用；require 用法不受影响） ----
const cliArgs = process.argv.slice(2)
if (cliArgs.includes('--status') || cliArgs.includes('--update')) {
  ;(async () => {
    try {
      if (cliArgs.includes('--status')) {
        console.log(JSON.stringify(status()))
      } else {
        console.log(JSON.stringify(await update({ restart: !cliArgs.includes('--no-restart') })))
      }
    } catch (error) {
      console.log(JSON.stringify({ code: error.code || 'INTERNAL_ERROR', message: error.message,
        status: error.status || 500, retryable: error.retryable === true, details: error.details }))
      process.exitCode = 1
    }
  })()
}
