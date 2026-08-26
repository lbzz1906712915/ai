#!/usr/bin/env node
'use strict'

const http = require('http')
const fs = require('fs')
const path = require('path')
const { spawn } = require('child_process')

const HOST = process.env.DSH_TOOL_SERVICE_HOST || '127.0.0.1'
const PORT = Number(process.env.DSH_TOOL_SERVICE_PORT || 18883)
const PRESETS_ROOT = path.join(process.env.HOME || '/Users/mac', '.dsh', '.agent-presets')
const PROJECTS = {
  harness: {
    name: 'Harness Android 壳', root: '/Users/mac/Documents/Harness', apk: 'app/build/outputs/apk/debug/app-debug.apk',
    build: ['/opt/homebrew/opt/gradle-8.13/bin/gradle', ':app:testDebugUnitTest', ':app:assembleDebug', '--console=plain'], packageName: 'com.lbzz.harness',
  },
  practice: {
    name: 'Practice 壳', root: '/Users/mac/Documents/practice', script: 'shell/tools/build-macos-install.sh', apk: 'shell/PracticeShell.apk', packageName: 'com.practice.exam',
  },
  'service-manager': {
    name: 'DSH 服务管理器', root: '/Users/mac/Documents/DSHServiceManager', script: 'build-install-debug.sh', apk: 'app/build/outputs/apk/debug/app-debug.apk', packageName: 'com.lbzz.servicemanager',
  },
}
function json(res, code, value) { res.writeHead(code, { 'Content-Type': 'application/json; charset=utf-8', 'Access-Control-Allow-Origin': '*', 'Access-Control-Allow-Headers': 'Content-Type', 'Access-Control-Allow-Methods': 'GET,POST,OPTIONS' }); res.end(JSON.stringify(value)) }
function readBody(req) { return new Promise((resolve, reject) => { let data = ''; req.on('data', c => { data += c; if (data.length > 1024 * 1024) reject(new Error('请求体过大')) }); req.on('end', () => { try { resolve(data ? JSON.parse(data) : {}) } catch { reject(new Error('JSON 格式错误')) } }); req.on('error', reject) }) }
function safePart(value, label) { if (typeof value !== 'string' || !/^[a-z0-9][a-z0-9-]*$/.test(value)) throw new Error(`${label}格式无效`); return value }
function run(command, args, cwd, env = {}) { return new Promise((resolve, reject) => { const child = spawn(command, args, { cwd, env: { ...process.env, JAVA_HOME: process.env.JAVA_HOME || '/opt/homebrew/opt/temurin-17.jdk/Contents/Home', ANDROID_HOME: process.env.ANDROID_HOME || '/opt/homebrew/share/android-commandlinetools', PATH: `${process.env.PATH || ''}:/opt/homebrew/bin`, ...env } }); let stdout = '', stderr = ''; child.stdout.on('data', c => stdout += c); child.stderr.on('data', c => stderr += c); child.once('error', reject); child.once('exit', (code, signal) => resolve({ ok: code === 0, exitCode: code, signal, stdout, stderr })) }) }
async function buildProject(args) {
  const id = safePart(args.project || 'service-manager', 'project'); const project = PROJECTS[id]; if (!project) throw new Error(`不支持的项目: ${id}`)
  let result
  if (project.build) {
    result = await run(project.build[0], project.build.slice(1), project.root)
    if (result.ok && args.install !== false) {
      const installArgs = args.deviceSerial ? ['-s', String(args.deviceSerial), 'install', '-r', path.join(project.root, project.apk)] : ['install', '-r', path.join(project.root, project.apk)]
      const install = await run('/opt/homebrew/bin/adb', installArgs, project.root)
      result = { ...result, stdout: result.stdout + install.stdout, stderr: result.stderr + install.stderr, ok: install.ok, installExitCode: install.exitCode }
    }
  } else {
    const scriptArgs = id === 'practice' ? (args.install === false ? [] : []) : (args.install === false ? ['--no-install'] : ['--install'])
    if (id === 'practice') { if (args.install === false) process.env.PRACTICE_INSTALL_TARGET = 'none' } else if (args.deviceSerial) scriptArgs.push(String(args.deviceSerial))
    result = await run('/bin/zsh', [path.join(project.root, project.script), ...scriptArgs], project.root)
  }
  return { ...result, project: id, projectName: project.name, apk: path.join(project.root, project.apk), installed: id === 'practice' ? result.ok : (args.install !== false && result.ok) }
}
function persistPlugin(args) {
  const preset = safePart(args.preset || 'ai-agent', 'preset'); const toolId = safePart(args.toolId, 'toolId'); const fileName = safePart(args.fileName || toolId, 'fileName') + '.mjs'
  if (typeof args.source !== 'string' || !args.source.trim()) throw new Error('source 必须是非空 JavaScript 模块')
  const dir = path.join(PRESETS_ROOT, preset); const file = path.join(dir, fileName); const composition = path.join(dir, 'agent.cordis.yml')
  if (!fs.existsSync(composition)) throw new Error(`预设不存在: ${preset}`); if (fs.existsSync(file) && args.overwrite !== true) throw new Error(`插件文件已存在，需 overwrite=true: ${file}`)
  const tmp = file + `.tmp-${process.pid}`; fs.writeFileSync(tmp, args.source, { mode: 0o600 }); fs.renameSync(tmp, file); let text = fs.readFileSync(composition, 'utf8'); const marker = `name: ./${fileName}`
  if (!text.includes(marker)) { text += `\n# Managed tool: ${toolId}\n- id: ${toolId}\n  name: ./${fileName}\n`; fs.writeFileSync(composition, text, { mode: 0o600 }) }
  return { ok: true, preset, toolId, file, composition }
}
const server = http.createServer(async (req, res) => {
  if (req.method === 'OPTIONS') return json(res, 204, {})
  try {
    const url = new URL(req.url, `http://${req.headers.host || 'localhost'}`)
    if (req.method === 'GET' && url.pathname === '/health') return json(res, 200, { ok: true, service: 'dsh-tool-service', port: PORT, projects: Object.keys(PROJECTS) })
    if (req.method === 'GET' && url.pathname === '/v1/projects') return json(res, 200, { projects: Object.entries(PROJECTS).map(([id, p]) => ({ id, name: p.name, packageName: p.packageName, apk: path.join(p.root, p.apk) })) })
    if (req.method === 'POST' && (url.pathname === '/v1/build' || url.pathname === '/v1/android/build')) return json(res, 200, await buildProject(await readBody(req)))
    if (req.method === 'POST' && url.pathname === '/v1/plugins/persist') return json(res, 200, persistPlugin(await readBody(req)))
    return json(res, 404, { error: '找不到接口' })
  } catch (error) { return json(res, 400, { ok: false, error: error.message }) }
})
server.listen(PORT, HOST, () => console.log(`DSH 通用工具服务已启动: http://${HOST}:${PORT}`))
process.on('SIGTERM', () => server.close(() => process.exit(0)))
