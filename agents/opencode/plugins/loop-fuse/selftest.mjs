// 离线自测 loop-fuse：熔断（execute.before）＋ 会话级内容去重（execute.after）。
// 把插件源码复制到带 @opencode/plugin 桩的目录里，用假 ctx 拿到两个钩子，伪造时钟灌调用。
// 覆盖：同参数短窗口重复、同文件短窗口反复改、同文件反复读同一内容（内容变了不拦）、
// 慢速探查不拦、单工具短窗口刷屏且无写入、间隔超 IDLE_GAP_MS 重置、
// 被拦只失败本次调用且不打断整轮、熔断标记与 15 秒节流、同内容第二次读被换占位。
import { cpSync, existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs"
import { pathToFileURL } from "node:url"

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
process.env.LOOP_FUSE_STATE = `${ROOT}/state`

// 伪造时钟：插件用 Date.now() 判窗口与轮次
let now = 1_800_000_000_000
const realNow = Date.now
Date.now = () => now

const mod = await import(pathToFileURL(`${ROOT}/plugin.ts`).href)
const plugin = mod.default

const hooks = {}
const interrupts = []
const ctx = {
  tool: { hook: async (n, fn) => { hooks[n] = fn } },
  session: { interrupt: async () => { interrupts.push(now) } },
}
await plugin.setup(ctx)
if (!hooks["execute.before"] || !hooks["execute.after"]) throw new Error("钩子没注册上")
const handler = hooks["execute.before"]
const after = hooks["execute.after"]

const out = []
const bad = []
const check = (name, got, want) => {
  const ok = got === want
  out.push(`${ok ? "OK  " : "FAIL"} ${name}: ${got}（期望 ${want}）`)
  if (!ok) bad.push(name)
}

/** 调一次工具；step 是距上一次调用的毫秒数（默认 1 秒） */
const call = async (sid, tool, input, step = 1000) => {
  now += step
  try {
    await handler({ sessionID: sid, tool, input })
    return "pass"
  } catch {
    return "block"
  }
}

/** 模拟一次读操作：before 放行后把内容哈希记进插件（after 钩子） */
const read = async (sid, path, content, step = 1000) => {
  now += step
  let verdict = "pass"
  try {
    await handler({ sessionID: sid, tool: "read", input: { filePath: path } })
  } catch {
    verdict = "block"
  }
  if (verdict === "pass") {
    await after({
      sessionID: sid, tool: "read", status: "completed", input: { filePath: path },
      result: { output: content, content: [{ type: "text", text: content }] },
    })
  }
  return verdict
}

// 1. 同一调用：短窗口内前 3 次放行，第 4 次拦
const r1 = []
for (let i = 0; i < 5; i++) r1.push(await call("ses_same", "shell", { command: "echo X" }))
check("同一调用前 3 次", r1.slice(0, 3).join(","), "pass,pass,pass")
check("同一调用第 4 次起", r1.slice(3).join(","), "block,block")

// 2. 隔 3 分钟算新一轮，同样调用重新放行
check("隔 3 分钟算新一轮", await call("ses_same", "shell", { command: "echo X" }, 3 * 60 * 1000 + 5000), "pass")

// 3. 换参数不判重复；慢速探查（每条隔 20 秒、共 20 条）不拦
const slow = []
for (let i = 0; i < 20; i++) slow.push(await call("ses_slow", "shell", { command: `echo n-${i}` }, 20_000))
check("慢速 20 条探查全放行", slow.every((v) => v === "pass"), true)

// 4. 单工具短窗口刷屏且无写入：先被"只查不写"的预算拦住（30 次），工具刷屏阈值是更宽的兜底
const burst = []
for (let i = 0; i < 45; i++) burst.push(await call("ses_burst", "shell", { command: `echo b-${i}` }, 1000))
check("刷屏前 30 条放行", burst.slice(0, 30).every((v) => v === "pass"), true)
check("无写入刷屏第 31 条拦", burst[30], "block")
check("刷屏第 41 条再拦", burst[40], "block")

// 4b. 同样的密集调用，但中间一直在写文件：有进展就不算空转
const busy = []
for (let i = 0; i < 45; i++) {
  busy.push(await call("ses_busy", "shell", { command: `echo c-${i}` }, 1000))
  now += 500
  busy.push(await call("ses_busy", "edit", { filePath: `/tmp/a-${i}.txt`, content: `${i}` }, 100))
}
check("有写入的密集调用不拦", busy.every((v) => v === "pass"), true)

// 5. 同一文件短窗口内反复改：10 分钟窗口内前 20 次放行，第 21 次拦
const writes = []
for (let i = 0; i < 22; i++) {
  writes.push(await call("ses_write", "edit", { filePath: "/tmp/w.txt", content: `v${i}`, oldString: `spot-${i}` }, 5000))
}
check("同文件前 20 次改", writes.slice(0, 20).every((v) => v === "pass"), true)
check("同文件第 21 次起拦", writes.slice(20).join(","), "block,block")

// 5a. 同一文件改十几处不同位置（结构性改造）：不该当成打转，全部放行
const structural = []
for (let i = 0; i < 16; i++) {
  structural.push(await call("ses_structural", "edit",
    { filePath: "/tmp/s.txt", content: `v${i}`, oldString: `place-${i}` }, 2000))
}
check("同文件改 16 处不同位置全放行", structural.every((v) => v === "pass"), true)

// 5b. 同一处改动（同文件同 oldString）来回改：第 3 次起拦
const sameSpot = []
for (let i = 0; i < 4; i++) {
  sameSpot.push(await call("ses_same_spot", "edit",
    { filePath: "/tmp/spot.txt", content: `v${i}`, oldString: "同一段原文" }, 5000))
}
check("同一处前 2 次改", sameSpot.slice(0, 2).join(","), "pass,pass")
check("同一处第 3 次起拦", sameSpot.slice(2).join(","), "block,block")

// 5c. 同一文件慢慢改（每次隔 4 分钟，各自算新一轮）不拦
const slowWrite = []
for (let i = 0; i < 4; i++) {
  slowWrite.push(await call("ses_write_slow", "edit",
    { filePath: "/tmp/slow.txt", content: `v${i}`, oldString: `p-${i}` }, 4 * 60 * 1000))
}
check("慢速改同一文件不拦", slowWrite.every((v) => v === "pass"), true)

// 6. 同一文件短窗口反复读、内容一直没变：第 5 次拦
const reads = []
for (let i = 0; i < 6; i++) reads.push(await read("ses_read", "/tmp/r.txt", "同样的正文", 5000))
check("同内容反复读前 4 次", reads.slice(0, 4).join(","), "pass,pass,pass,pass")
check("同内容第 5 次读拦", reads[4], "block")

// 6b. 同一文件反复读但内容每次都在变（真在推进）：不拦
const changing = []
for (let i = 0; i < 6; i++) changing.push(await read("ses_read_change", "/tmp/c.txt", `第 ${i} 版正文`, 5000))
check("内容在变的重读不拦", changing.every((v) => v === "pass"), true)

// 6c. 同一文件慢速重读（每次隔 100 秒，超出 90 秒窗口）：不拦
const slowRead = []
for (let i = 0; i < 4; i++) slowRead.push(await read("ses_read_slow", "/tmp/rs.txt", "同一份正文", 100_000))
check("慢速重读不拦", slowRead.every((v) => v === "pass"), true)

// 7. 被拦只失败本次调用：不再打断整轮、不再按总次数熔断，连拦多次也不碰 session.interrupt
const before = interrupts.length
let blocks = 0
for (let i = 0; i < 8; i++) {
  if ((await call("ses_int", "shell", { command: "echo INT" })) === "block") blocks++
}
check("本轮被拦 5 次后仍继续", blocks, 5)
check("熔断不再打断整轮", interrupts.length - before, 0)

// 7b. 熔断时落标记（守护靠它在正文补「已熔断」+ 原因）
const markerPath = `${ROOT}/state/ses_int.json`
check("熔断留下标记", existsSync(markerPath), true)
const marker = existsSync(markerPath) ? JSON.parse(readFileSync(markerPath, "utf8")) : {}
check("标记里带原因", typeof marker.reason === "string" && marker.reason.length > 0, true)
check("标记里带时刻", typeof marker.at === "number" && marker.at > 0, true)

// 7c. 同一轮连环拦截不刷屏：15 秒内的第二拨拦截不重写标记
const markerAt = marker.at
now += 1000
for (let i = 0; i < 4; i++) await call("ses_int", "shell", { command: "echo INT" })
const again = JSON.parse(readFileSync(markerPath, "utf8"))
check("15 秒内不重写标记", again.at, markerAt)

// 8. 内容去重：同一份大输出第二次出现换占位说明
const big = "开发规范正文".repeat(500) // 3000 字符，超过 1500 字节门槛
const ev = (text, tool = "read", input = { filePath: "/Users/mac/AI/assets/Document/开发规范.md" }) => ({
  sessionID: "ses_dedup", tool, status: "completed", input,
  result: { output: text, content: [{ type: "text", text }] },
})
const e1 = ev(big)
await after(e1)
check("首次大输出原样保留", e1.result.content[0].text === big, true)

const e2 = ev(big)
await after(e2)
check("同内容第二次换占位", e2.result.content[0].text.startsWith("[已省略重复内容]"), true)
check("占位里带省略字节数", e2.result.content[0].text.includes("B"), true)
check("output 也一起换掉", String(e2.result.output).startsWith("[已省略重复内容]"), true)

// 9. 短输出不去重（小结果重复注入不值当拦）
const small = ev("短结果", "shell", { command: "echo s" })
await after(small)
const small2 = ev("短结果", "shell", { command: "echo s" })
await after(small2)
check("短输出不拦", small2.result.content[0].text, "短结果")

// 10. 不同内容照常放行（分页读、带 offset 读不被误杀）
const other = ev(big.slice(0, 2000), "read", { filePath: "/Users/mac/AI/assets/Document/开发规范.md", offset: 100 })
await after(other)
check("不同内容放行", other.result.content[0].text === big.slice(0, 2000), true)

// 11. 出错的结果不参与去重（不缓存错误文案）
const errEv = { sessionID: "ses_dedup", tool: "shell", status: "error", input: { command: "boom" } }
let errThrew = false
try { await after(errEv) } catch { errThrew = true }
check("错误结果不处理", errThrew, false)

// 12. 禁扫区：不该扫的东西在入口就拦，且只拦那一次
const deny = (tool, input) => call("ses_deny", tool, input, 60000)
check("读运行时二进制拦", await deny("read", { filePath: "/Users/mac/AI/assets/runtime/ffmpeg/9.1-arm64/bin/ffmpeg" }), "block")
check("读版本真相源放行", await deny("read", { filePath: "/Users/mac/AI/assets/runtime/runtime.json" }), "pass")
check("grep 容扫 Core/state 拦", await deny("grep", { pattern: "x", path: "/Users/mac/AI/Core/state" }), "block")
check("grep 正常目录放行", await deny("grep", { pattern: "x", path: "/Users/mac/AI/Core/guard" }), "pass")
check("cat 整份日志拦", await deny("shell", { command: "cat /Users/mac/AI/Core/state/guard.log" }), "block")
check("tail 日志放行", await deny("shell", { command: "tail -n 100 /Users/mac/AI/Core/state/guard.log" }), "pass")
check("扫其他会话库拦", await deny("shell", { command: "sqlite3 ~/.local/share/opencode/opencode.db .tables" }), "block")
check("读 APK 拦", await deny("read", { filePath: "/Users/mac/AI/Core/dl/service-manager-latest.apk" }), "block")
check("读源码放行", await deny("read", { filePath: "/Users/mac/AI/Core/guard/env_control.py" }), "pass")
check("禁扫不花预算", await deny("read", { filePath: "/Users/mac/AI/Project/fangcun/desktop/node_modules/react/index.js" }), "block")
check("写入类命令放行", await deny("shell", { command: "cp /tmp/a.zip /Users/mac/AI/Core/state/env-cache/a.zip" }), "pass")
check("sqlite 查状态库拦", await deny("shell", { command: "sqlite3 /Users/mac/AI/Core/state/x.db 'select 1'" }), "block")
check("状态库小 json 放行", await deny("read", { filePath: "/Users/mac/AI/Core/state/env-records.json" }), "pass")
check("写临时脚本放行", await deny("write", { filePath: "/Users/mac/AI/.tmp/probe.py", content: "print(1)" }), "pass")
check("读自己落的临时脚本放行", await deny("read", { filePath: "/Users/mac/AI/.tmp/probe.py" }), "pass")
check("glob 扫 .tmp 拦", await deny("glob", { pattern: "**/*.py", path: "/Users/mac/AI/.tmp" }), "block")

// 12b. 一轮里只查不写：超过 30 次工具调用且零写入就拦；每拦一次放宽 10 次再接续拦
const dry = []
for (let i = 0; i < 45; i++) dry.push(await call("ses_dry", "shell", { command: `echo d-${i}` }, 1000))
check("只查不写前 30 次放行", dry.slice(0, 30).every((v) => v === "pass"), true)
check("第 31 次拦", dry[30], "block")
check("放宽后第 41 次再拦", dry[40], "block")

// 12c. 同样密集但中间落了笔：不再算"只查不写"
const dryWrite = []
for (let i = 0; i < 40; i++) {
  dryWrite.push(await call("ses_dry_write", "shell", { command: `echo e-${i}` }, 1000))
  if (i === 15) await call("ses_dry_write", "write", { filePath: "/tmp/mark.txt", content: "x" }, 100)
}
check("中途落笔后不再拦", dryWrite.every((v) => v === "pass"), true)

Date.now = realNow
console.log(out.join("\n"))
console.log(`\ninterrupt 触发 ${interrupts.length} 次（应为 0），拦截合计 ${out.filter((l) => l.includes("block")).length} 处`)
console.log(bad.length ? `FAILED: ${bad.join(", ")}` : "SELFTEST PASS")
rmSync(ROOT, { recursive: true, force: true })
process.exit(bad.length ? 1 : 0)
