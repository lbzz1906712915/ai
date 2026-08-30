#!/usr/bin/env node
'use strict'

const fs = require('fs')
const path = require('path')
const { spawn } = require('child_process')

const ROOT = '/Users/mac/Documents/dsh'
const PACKAGE = '@deepseek-ai/dsh'
const NODE = process.env.DSH_NODE || '/opt/homebrew/bin/node'
const NPM = process.env.DSH_NPM || '/opt/homebrew/bin/npm'
const START_SCRIPT = path.join(ROOT, 'deepseek-daemon.sh')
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
  let stopped = null, started = null
  if (restart) { stopped = await stop(); started = start() }
  return { package: PACKAGE, before, after, changed: before !== after, restarted: Boolean(restart), stopped, started, install: { exitCode: result.code, stdout: result.stdout.slice(-3000), stderr: result.stderr.slice(-3000) } }
}
function status() { const version = packageVersion(); const pid = readPid(); return { package: PACKAGE, version, running: isAlive(pid), pid: isAlive(pid) ? pid : null, startScript: START_SCRIPT } }
module.exports = { update, status, start, stop, packageVersion }
