// 离线自测 loop-fuse 熔断逻辑：把插件源码复制到带 @opencode/plugin 桩的目录里，
// 用假 ctx 拿到 execute.before 钩子，伪造 Date.now 灌入工具调用，机械核对每次是否被拦。
// 覆盖：同一调用第 4 次拦、间隔超 IDLE_GAP_MS 重置、累计被拦 5 次触发 interrupt、写入推进 epoch。
import { cpSync, mkdirSync, rmSync, writeFileSync } from "node:fs"
import { pathToFileURL } from "node:url"
import { createRequire } from "node:module"

const ROOT = "/Users/mac/AI/.tmp/fuse-selftest"
const SRC = "/Users/mac/AI/agents/opencode/plugins/loop-fuse/index.ts"

rmSync(ROOT, { recursive: true, force: true })
mkdirSync(`${ROOT}/node_modules/@opencode/plugin`, { recursive: true })
writeFileSync(
  `${ROOT}/node_modules/@opencode/plugin/package.json`,
  JSON.stringify({ name: "@opencode/plugin", type: "module", main: "index.js" }),
)
writeFileSync(`${ROOT}/node_modules/@opencode/plugin/index.js`, "export const Plugin = { define: (x) => x }\n")
cpSync(SRC, `${ROOT}/plugin.ts`)

const logPath = `${ROOT}/selftest.log`
process.env.LOOP_FUSE_LOG = logPath

// 伪造时钟：插件用 Date.now() 判轮
let now = 1_800_000_000_000
const realNow = Date.now
Date.now = () => now

const mod = await import(pathToFileURL(`${ROOT}/plugin.ts`).href)
const plugin = mod.default

let handler
const interrupts = []
const ctx = {
  tool: { hook: async (_n, fn) => { handler = fn } },
  session: { interrupt: async () => { interrupts.push(now) } },
}
await plugin.setup(ctx)
if (!handler) throw new Error("钩子没注册上")

const call = async (tool, input) => {
  now += 1000
  try {
    await handler({ sessionID: "ses_unit", tool, input })
    return "pass"
  } catch (err) {
    return "block"
  }
}

const out = []
const bad = []
const check = (name, got, want) => {
  const ok = got === want
  out.push(`${ok ? "OK  " : "FAIL"} ${name}: ${got}（期望 ${want}）`)
  if (!ok) bad.push(name)
}

// 1. 同一调用：前 3 次放行，第 4 次拦
const r1 = []
for (let i = 0; i < 5; i++) r1.push(await call("shell", { command: "echo X" }))
check("同一调用前 3 次", r1.slice(0, 3).join(","), "pass,pass,pass")
check("同一调用第 4 次起", r1.slice(3).join(","), "block,block")

// 2. 间隔超过 3 分钟 -> 新一轮，同样调用重新放行
now += 3 * 60 * 1000 + 5000
check("隔 3 分钟算新一轮", await call("shell", { command: "echo X" }), "pass")

// 3. 换参数不算重复
for (let i = 0; i < 6; i++) check(`不同入参 ${i}`, await call("shell", { command: `echo n-${i}` }), "pass")

// 4. 累计被拦 5 次触发 interrupt（前 3 次放行，第 4 次起才拦，所以打满需 8 次调用）
now += 3 * 60 * 1000 + 5000
const before = interrupts.length
let blocks = 0
for (let i = 0; i < 8; i++) {
  if ((await call("shell", { command: "echo INT" })) === "block") blocks++
}
check("本轮被拦 5 次", blocks, 5)
check("被拦 5 次触发 interrupt", interrupts.length - before, 1)

// 5. 写入推进 epoch：改文件后再发同样的读，不应立刻判重复
now += 3 * 60 * 1000 + 5000
const p = "/tmp/fuse-selftest/t.txt"
await call("read", { path: p })
await call("write", { path: p, content: "v1" })
const afterWrite = []
for (let i = 0; i < 3; i++) afterWrite.push(await call("read", { path: p }))
check("写入后重复读重新计数", afterWrite[0], "pass")

Date.now = realNow
console.log(out.join("\n"))
console.log(`\ninterrupt 触发 ${interrupts.length} 次，拦截合计 ${out.filter((l) => l.includes("block")).length} 处`)
console.log(bad.length ? `FAILED: ${bad.join(", ")}` : "SELFTEST PASS")
rmSync(ROOT, { recursive: true, force: true })
process.exit(bad.length ? 1 : 0)
