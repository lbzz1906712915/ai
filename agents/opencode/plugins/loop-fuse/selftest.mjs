// 离线自测 loop-fuse：熔断（execute.before）＋ 会话级内容去重（execute.after）。
// 把插件源码复制到带 @opencode/plugin 桩的目录里，用假 ctx 拿到两个钩子，伪造时钟灌调用。
// 覆盖：同参数短窗口重复、同文件短窗口反复改、同文件反复读同一内容（内容变了不拦）、
// 慢速探查不拦、单工具短窗口刷屏且无写入、间隔超 IDLE_GAP_MS 重置、
// 被拦只失败本次调用且不打断整轮、熔断标记与 15 秒节流、同内容第二次读被换占位。
import { cpSync, existsSync, mkdirSync, readFileSync, rmSync, utimesSync, writeFileSync } from "node:fs"
import { pathToFileURL } from "node:url"

const ROOT = "/Users/mac/AI/.tmp/fuse-selftest"
const SRC = "/Users/mac/AI/agents/opencode/plugins/loop-fuse/index.ts"
const GATES_SRC = "/Users/mac/AI/agents/opencode/gates.json"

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

// 阈值从规则文件现读：调 gates.json 不必回头改自测（原来写死 20/14/60 等数字，
// 2026-11-21 放宽阈值后 10 条断言集体误报）。
const FUSE = JSON.parse(readFileSync(GATES_SRC, "utf8")).fuse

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

// 1. 同一调用：短窗口内前 sameInput.n 次放行，再多一次就拦
const SAME_INPUT_LIMIT = FUSE.sameInput.n
const r1 = []
for (let i = 0; i < SAME_INPUT_LIMIT + 2; i++) r1.push(await call("ses_same", "shell", { command: "echo X" }))
check(`同一调用前 ${SAME_INPUT_LIMIT} 次`,
  r1.slice(0, SAME_INPUT_LIMIT).join(","), Array(SAME_INPUT_LIMIT).fill("pass").join(","))
check(`同一调用第 ${SAME_INPUT_LIMIT + 1} 次起`,
  r1.slice(SAME_INPUT_LIMIT).join(","), Array(2).fill("block").join(","))

// 2. 隔 3 分钟算新一轮，同样调用重新放行
check("隔 3 分钟算新一轮", await call("ses_same", "shell", { command: "echo X" }, 3 * 60 * 1000 + 5000), "pass")

// 3. 换参数不判重复；慢速探查（每条隔 20 秒、共 20 条）不拦
const slow = []
for (let i = 0; i < 20; i++) slow.push(await call("ses_slow", "shell", { command: `echo n-${i}` }, 20_000))
check("慢速 20 条探查全放行", slow.every((v) => v === "pass"), true)

// 4. 密集调用但每条都不同、没有任何写入：2026-11-21 起不再按次数拦（toolBurst 已删）。
//    判定"打转"改成看客观特征（重复调用/同处反复改/临时脚本churn/stall），这里全是新信息，全放行。
const burst = []
for (let i = 0; i < 46; i++) burst.push(await call("ses_burst", "shell", { command: `echo b-${i}` }, 1000))
check("无写入的密集新调用全放行", burst.every((v) => v === "pass"), true)

// 4b. 同样的密集调用，但中间一直在写文件：有进展就不算空转
const busy = []
for (let i = 0; i < 45; i++) {
  busy.push(await call("ses_busy", "shell", { command: `echo c-${i}` }, 1000))
  now += 500
  busy.push(await call("ses_busy", "edit", { filePath: `/tmp/a-${i}.txt`, content: `${i}` }, 100))
}
check("有写入的密集调用不拦", busy.every((v) => v === "pass"), true)

// 5. 同一文件短窗口内反复改：窗口内前 fileWrite.n 次放行，再多一次就拦
const WRITE_N = FUSE.fileWrite.n
const writes = []
for (let i = 0; i < WRITE_N + 2; i++) {
  writes.push(await call("ses_write", "edit", { filePath: "/tmp/w.txt", content: `v${i}`, oldString: `spot-${i}` }, 5000))
}
check("同文件前 N 次改放行", writes.slice(0, WRITE_N).every((v) => v === "pass"), true)
check("同文件第 N+1 次起拦", writes.slice(WRITE_N).join(","), "block,block")

// 5a. 同一文件改十几处不同位置（结构性改造）：不该当成打转，全部放行
const structural = []
for (let i = 0; i < 16; i++) {
  structural.push(await call("ses_structural", "edit",
    { filePath: "/tmp/s.txt", content: `v${i}`, oldString: `place-${i}` }, 2000))
}
check("同文件改 16 处不同位置全放行", structural.every((v) => v === "pass"), true)

// 5b. 同一处改动（同文件同 oldString）来回改：超过 sameEdit.n 次就拦
const SAME_EDIT_N = FUSE.sameEdit.n
const sameSpot = []
for (let i = 0; i < SAME_EDIT_N + 2; i++) {
  sameSpot.push(await call("ses_same_spot", "edit",
    { filePath: "/tmp/spot.txt", content: `v${i}`, oldString: "同一段原文" }, 5000))
}
check("同一处前 N 次改放行", sameSpot.slice(0, SAME_EDIT_N).every((v) => v === "pass"), true)
check("同一处第 N+1 次起拦", sameSpot.slice(SAME_EDIT_N).every((v) => v === "block"), true)

// 5c. 同一文件慢慢改（每次隔 4 分钟，各自算新一轮）不拦
const slowWrite = []
for (let i = 0; i < 4; i++) {
  slowWrite.push(await call("ses_write_slow", "edit",
    { filePath: "/tmp/slow.txt", content: `v${i}`, oldString: `p-${i}` }, 4 * 60 * 1000))
}
check("慢速改同一文件不拦", slowWrite.every((v) => v === "pass"), true)

// 6. 同一文件短窗口反复读、内容一直没变：超过 contentRead.n 次就拦
const READ_N = FUSE.contentRead.n
const reads = []
for (let i = 0; i < READ_N + 2; i++) reads.push(await read("ses_read", "/tmp/r.txt", "同样的正文", 5000))
check("同内容反复读前 N 次放行", reads.slice(0, READ_N).every((v) => v === "pass"), true)
check("同内容第 N+1 次读拦", reads[READ_N], "block")

// 6b. 同一文件反复读但内容每次都在变（真在推进）：不拦
const changing = []
for (let i = 0; i < 6; i++) changing.push(await read("ses_read_change", "/tmp/c.txt", `第 ${i} 版正文`, 5000))
check("内容在变的重读不拦", changing.every((v) => v === "pass"), true)

// 6c. 同一文件慢速重读（每次隔 100 秒，超出 90 秒窗口）：不拦
const slowRead = []
for (let i = 0; i < 4; i++) slowRead.push(await read("ses_read_slow", "/tmp/rs.txt", "同一份正文", 100_000))
check("慢速重读不拦", slowRead.every((v) => v === "pass"), true)

// 7. 被拦只失败本次调用：不再打断整轮、不再按总次数熔断，连拦多次也不碰 session.interrupt
const SAME_INPUT_N = FUSE.sameInput.n
const totalCalls = SAME_INPUT_N + 4
const before = interrupts.length
let blocks = 0
for (let i = 0; i < totalCalls; i++) {
  if ((await call("ses_int", "shell", { command: "echo INT" })) === "block") blocks++
}
check("重复到第 N+1 次起只拦后续调用且仍继续", blocks, 4)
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
// .tmp 是自己刚落脚本的落点：执行自己的临时脚本不该算扫禁扫区（否则"先落盘再跑"自相矛盾）
check("执行自己落的临时脚本放行",
  await deny("shell", { command: "python3 /Users/mac/AI/.tmp/probe.py" }), "pass")
check("ls 看 .tmp 仍放行（只看不灌）",
  await deny("shell", { command: "ls -R /Users/mac/AI/.tmp" }), "pass")
check("读自己落的临时脚本放行", await deny("read", { filePath: "/Users/mac/AI/.tmp/probe.py" }), "pass")
check("glob 扫 .tmp 拦", await deny("glob", { pattern: "**/*.py", path: "/Users/mac/AI/.tmp" }), "block")

// 12a2. 编译产物与虚拟环境（2026-11-21 补的目录段）
check("读 gallery/build 拦", await deny("read", { filePath: "/Users/mac/AI/Project/fangcun/android/gallery/build/outputs/apk/debug/app.apk" }), "block")
check("grep 扫 music/app/build 拦", await deny("grep", { pattern: "x", path: "/Users/mac/AI/Project/music/app/build" }), "block")
check("读 .venv 拦", await deny("read", { filePath: "/Users/mac/AI/Core/.venv/lib/python3.12/site-packages/x.py" }), "block")
check("读 __pycache__ 拦", await deny("read", { filePath: "/Users/mac/AI/Core/guard/__pycache__/config.cpython-312.pyc" }), "block")
check("读 Core/h5/_ort 拦", await deny("read", { filePath: "/Users/mac/AI/Core/h5/_ort/ort.wasm" }), "block")
check("同名的 buildx 目录不误伤", await deny("read", { filePath: "/Users/mac/AI/Core/buildx/note.md" }), "pass")

// 12a3. 直连数据库：sqlite3 与内联 connect 一律拒，python3 本身放行
check("sqlite3 直连拦", await deny("shell", { command: "sqlite3 /Users/mac/AI/Core/data/etf.db 'select 1'" }), "block")
check("内联 sqlite3.connect 拦", await deny("shell", { command: "python3 -c \"import sqlite3; sqlite3.connect('a.db')\"" }), "block")
check("python3 跑脚本放行", await deny("shell", { command: "python3 /Users/mac/AI/output/audit.py" }), "pass")
check("tail 日志仍放行", await deny("shell", { command: "tail -n 50 /Users/mac/AI/Core/state/loop-fuse.log" }), "pass")

// 12b. 一轮里只查不写：只是"隔很久提醒一次"（remindAfter.n / step），不再连环拦。
//      步长 3 秒：让这些调用摊到各窗口之外，单独验这一条。
const REMIND_N = FUSE.remindAfter.n
const REMIND_STEP = FUSE.remindAfter.step
const drySpan = REMIND_N + REMIND_STEP + 10
const dry = []
for (let i = 0; i < drySpan; i++) dry.push(await call("ses_dry", "shell", { command: `echo d-${i}` }, 3000))
check(`只查不写前 ${REMIND_N} 次放行`, dry.slice(0, REMIND_N).every((v) => v === "pass"), true)
check(`第 ${REMIND_N + 1} 次提醒一次`, dry[REMIND_N], "block")
check(`提醒后 ${REMIND_N + 2}-${REMIND_N + REMIND_STEP} 次全部放行（不再连环拦）`,
  dry.slice(REMIND_N + 1, REMIND_N + REMIND_STEP).every((v) => v === "pass"), true)
check(`再往后第 ${REMIND_N + REMIND_STEP + 2} 次再提醒`, dry[REMIND_N + REMIND_STEP + 1], "block")
// 12b2. 被禁扫区拒掉的调用不算"本轮调了工具"：没执行、没进上下文、没推进任务，
//      计进去等于同一件事被罚两遍（2026-11-21 真实会话里 31 次有 4 次是被拒的）。
const mixed = []
for (let i = 0; i < 28; i++) mixed.push(await call("ses_denied", "shell", { command: `echo m-${i}` }, 1000))
for (let i = 0; i < 8; i++) mixed.push(await call("ses_denied", "read", { filePath: "/Users/mac/AI/Core/vog/a.json" }, 1000))
check("被拒 8 次不影响预算", mixed.slice(28).every((v) => v === "block"), true)
check("28 次真调用 + 8 次被拒后仍放行（真调用没到 31）",
  await call("ses_denied", "shell", { command: "echo m-last" }, 1000), "pass")

// 12c. 同样密集但中间落了笔：不再算"只查不写"
const dryWrite = []
for (let i = 0; i < 40; i++) {
  dryWrite.push(await call("ses_dry_write", "shell", { command: `echo e-${i}` }, 1000))
  if (i === 15) await call("ses_dry_write", "write", { filePath: "/tmp/mark.txt", content: "x" }, 100)
}
check("中途落笔后不再拦", dryWrite.every((v) => v === "pass"), true)

// 12d. 最容易漏掉的循环形态：一直改同一个临时脚本反复重跑，产品源码一个字没动
const CHURN_N = FUSE.scratchChurn.n
const churn = []
for (let i = 0; i < CHURN_N + 4; i++) {
  churn.push(await call("ses_churn", "write", { filePath: "/Users/mac/AI/.tmp/probe.py", content: `v${i}` }, 40_000))
}
check(`临时脚本前 ${CHURN_N} 次改放行`, churn.slice(0, CHURN_N).every((v) => v === "pass"), true)
check(`同一临时脚本第 ${CHURN_N + 1} 次改起拦`, churn.slice(CHURN_N).every((v) => v === "block"), true)

// 12e. 一直看同一份材料拿不到新信息：超过 sameFocus.n 次才拦
//      换不同命令但落在同一份材料上，避免同时撞上"同一调用重复"
const FOCUS_N = FUSE.sameFocus.n
const loopRead = []
for (let i = 0; i < FOCUS_N + 6; i++) {
  loopRead.push(await call("ses_loop_read", "shell", { command: `grep -n "line ${i}" /Users/mac/AI/Core/guard/tools.py` }, 5000))
}
check(`同一目标看 ${FOCUS_N} 次内放行`, loopRead.slice(0, FOCUS_N).every((v) => v === "pass"), true)
check(`同一目标第 ${FOCUS_N + 1} 次起拦`, loopRead[FOCUS_N], "block")

// 12f. 定位阶段扫几十个互不相同的新文件：全程零写入也一条不拦
const explore = []
for (let i = 0; i < 60; i++) {
  explore.push(await call("ses_explore", "read", { filePath: `/Users/mac/AI/Core/guard/mod${i}.py` }, 4000))
}
check("新目标连着扫不拦", explore.every((v) => v === "pass"), true)

// 12g. 改临时脚本期间真源码也动过：不算只在脚本里打转
const churnReal = []
for (let i = 0; i < 12; i++) {
  churnReal.push(await call("ses_churn_real", "write", { filePath: "/Users/mac/AI/.tmp/probe2.py", content: `v${i}` }, 40_000))
  if (i === 4) await call("ses_churn_real", "edit", { filePath: "/Users/mac/AI/Core/guard/source.py", oldString: `x${i}`, newString: "y" }, 1000)
}
check("真源码有改动时脚本改写不拦", churnReal.every((v) => v === "pass"), true)

// 13. 规则文件缺失：回落到内置默认，拦截不失效，并留一条 gates.fallback 日志
//    （2026-11-21 起阈值与禁扫清单来自 gates.json，缺文件时行为必须与原来一致）
process.env.LOOP_FUSE_GATES = `${ROOT}/no-such-gates.json`
cpSync(SRC, `${ROOT}/plugin2.ts`)
const mod2 = await import(pathToFileURL(`${ROOT}/plugin2.ts`).href)
const hooks2 = {}
await mod2.default.setup({ tool: { hook: async (n, fn) => { hooks2[n] = fn } }, session: { interrupt: async () => {} } })
const before2 = hooks2["execute.before"]
const try2 = async (tool, input) => {
  now += 60_000
  try { await before2({ sessionID: "ses_fallback", tool, input }); return "pass" } catch { return "block" }
}
check("缺规则文件仍拦运行时二进制", await try2("read", { filePath: "/Users/mac/AI/assets/runtime/ffmpeg/bin/ffmpeg" }), "block")
check("缺规则文件仍拦会话库", await try2("shell", { command: "sqlite3 ~/.local/share/opencode/opencode.db .tables" }), "block")
check("缺规则文件仍放行源码", await try2("read", { filePath: "/Users/mac/AI/Core/guard/config.py" }), "pass")
const fallbackLogged = readFileSync(logPath, "utf8").includes("gates.fallback")
check("缺规则文件留回落日志", fallbackLogged, true)
delete process.env.LOOP_FUSE_GATES

// 14. 热加载：改规则文件后不必换新进程，下一次工具调用就要按新规则判。
//     判据用 mtime（变了才重读），并且读坏文件时必须保留上一份可用规则、不静默回落默认。
const LIVE = `${ROOT}/gates-live.json`
const liveSpec = JSON.parse(readFileSync(GATES_SRC, "utf8"))
writeFileSync(LIVE, JSON.stringify(liveSpec, null, 2))
process.env.LOOP_FUSE_GATES = LIVE
cpSync(SRC, `${ROOT}/plugin3.ts`)
const mod3 = await import(pathToFileURL(`${ROOT}/plugin3.ts`).href)
const hooks3 = {}
await mod3.default.setup({ tool: { hook: async (n, fn) => { hooks3[n] = fn } }, session: { interrupt: async () => {} } })
const before3 = hooks3["execute.before"]
const stamp = (offset) => { const t = new Date(now + offset); utimesSync(LIVE, t, t) }
const try3 = async (sid, tool, input, step = 1000) => {
  now += step
  try { await before3({ sessionID: sid, tool, input }); return "pass" } catch { return "block" }
}

check("热载前按旧规则放行探针目录", await try3("ses_hot", "read", { filePath: "/Users/mac/AI/Core/vog/x.json" }), "block")

// 在文件里摘掉 Core/vog/ 这一条，再把 mtime 往前推，模拟"刚改完保存"
const slim = JSON.parse(readFileSync(LIVE, "utf8"))
slim.scan.denyDirs = slim.scan.denyDirs.filter(([d]) => d !== "Core/vog/")
writeFileSync(LIVE, JSON.stringify(slim, null, 2))
stamp(5000)
check("改文件后同一进程立即按新规则放行", await try3("ses_hot", "read", { filePath: "/Users/mac/AI/Core/vog/y.json" }), "pass")
check("其余红线仍然生效（sqlite 直连）", await try3("ses_hot", "shell", { command: "sqlite3 /Users/mac/AI/Core/data/etf.db 'select 1'" }), "block")
check("其余红线仍然生效（运行时二进制）", await try3("ses_hot", "read", { filePath: "/Users/mac/AI/assets/runtime/ffmpeg/bin/ffmpeg" }), "block")

// 改坏了（非法 JSON）：必须保留上一份可用规则，不能悄悄换回内置默认
writeFileSync(LIVE, '{"scan": {')
stamp(10000)
check("坏 JSON 时保留上一份规则（探针仍放行）", await try3("ses_hot", "read", { filePath: "/Users/mac/AI/Core/vog/z.json" }), "pass")
check("坏 JSON 时运行时二进制仍拦（没回落默认表）", await try3("ses_hot", "read", { filePath: "/Users/mac/AI/assets/runtime/ffmpeg/bin/ffmpeg" }), "block")
const hotLog = readFileSync(logPath, "utf8")
check("热载留 gates.reloaded 日志", hotLog.includes("gates.reloaded"), true)
check("坏文件留 gates.reload.failed 日志", hotLog.includes("gates.reload.failed"), true)
delete process.env.LOOP_FUSE_GATES

Date.now = realNow
console.log(out.join("\n"))
console.log(`\ninterrupt 触发 ${interrupts.length} 次（应为 0），拦截合计 ${out.filter((l) => l.includes("block")).length} 处`)
console.log(bad.length ? `FAILED: ${bad.join(", ")}` : "SELFTEST PASS")
rmSync(ROOT, { recursive: true, force: true })
process.exit(bad.length ? 1 : 0)
