#!/usr/bin/env node
'use strict'

// 独立更新器：由 launchd 启动，不依赖 Harness、网关或模型进程。
const fs = require('fs')
const path = require('path')
const { spawn, execFileSync } = require('child_process')

const ROOT = process.env.DSH_INSTALL_DIR || '/Users/mac/Documents/dsh'
const STATE_DIR = process.env.DSH_UPDATER_STATE_DIR || '/Users/mac/.dsh/dsh-updater'
const REQUEST = path.join(STATE_DIR, 'request.json')
const STATUS = path.join(STATE_DIR, 'status.json')
const LOCK = path.join(STATE_DIR, 'update.lock')
const PACKAGE = '@deepseek-ai/dsh'
const NPM = process.env.DSH_NPM || '/opt/homebrew/bin/npm'
const HARNESS_LABEL = process.env.DSH_HARNESS_LABEL || 'com.dsh.harness'
const WEB_PORT = Number(process.env.DSH_WEB_PORT || 3080)
const POLL_MS = 500

fs.mkdirSync(STATE_DIR, { recursive: true })
function atomicWrite(file, value) {
  const tmp = `${file}.tmp-${process.pid}`
  fs.writeFileSync(tmp, JSON.stringify(value, null, 2), { mode: 0o600 })
  fs.renameSync(tmp, file)
}
function now() { return new Date().toISOString() }
function readJson(file) { try { return JSON.parse(fs.readFileSync(file, 'utf8')) } catch { return null } }
function version() {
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
function launchctl(args) {
  try { execFileSync('/bin/launchctl', args, { stdio: ['ignore', 'pipe', 'pipe'], timeout: 10000 }); return true } catch { return false }
}
function portPid() {
  try { return Number(execFileSync('/usr/sbin/lsof', ['-nP', '-t', `-iTCP:${WEB_PORT}`, '-sTCP:LISTEN'], { encoding: 'utf8' }).trim().split(/\s+/)[0]) || null } catch { return null }
}
async function waitHarness(timeoutMs = 30000) {
  const until = Date.now() + timeoutMs
  while (Date.now() < until) { const pid = portPid(); if (pid) return pid; await new Promise(r => setTimeout(r, POLL_MS)) }
  return null
}
async function update(request) {
  const before = version()
  atomicWrite(STATUS, { ok: true, state: 'installing', requestedAt: request.requestedAt, before, startedAt: now() })
  const result = await run(NPM, ['install', `${PACKAGE}@latest`, '--save-exact', '--no-audit', '--no-fund'])
  if (!result.ok) throw Object.assign(new Error(result.timedOut ? 'DSH 安装超时' : 'DSH 安装失败'), { code: result.timedOut ? 'INSTALL_TIMEOUT' : 'INSTALL_FAILED', details: { exitCode: result.code, stderr: result.stderr.slice(-3000) } })
  const after = version()
  atomicWrite(STATUS, { ok: true, state: 'restarting', requestedAt: request.requestedAt, before, after, changed: before !== after, installExitCode: result.code, updatedAt: now() })
  const kicked = launchctl(['kickstart', '-k', `gui/${process.getuid()}/${HARNESS_LABEL}`])
  const pid = kicked ? await waitHarness() : null
  if (!kicked || !pid) throw Object.assign(new Error('Harness 重启后未恢复'), { code: 'HARNESS_NOT_READY', details: { kicked, pid } })
  return { ok: true, state: 'completed', package: PACKAGE, before, after, changed: before !== after, restarted: true, pid, completedAt: now() }
}
async function main() {
  // 常驻但不依赖 Harness：没有请求时只等待文件，收到请求后独立完成安装和重启。
  let active = false
  while (true) {
    const request = readJson(REQUEST)
    if (!active && request && request.action === 'update') {
      active = true
      fs.writeFileSync(LOCK, String(process.pid), { mode: 0o600 })
      try {
        const result = await update(request)
        atomicWrite(STATUS, result)
      } catch (error) {
        atomicWrite(STATUS, { ok: false, state: 'failed', requestedAt: request.requestedAt, code: error.code || 'UPDATER_FAILED', message: error.message, details: error.details, failedAt: now() })
      } finally {
        try { fs.unlinkSync(LOCK) } catch {}
        try { fs.unlinkSync(REQUEST) } catch {}
        active = false
      }
    }
    await new Promise(resolve => setTimeout(resolve, POLL_MS))
  }
}
main()
