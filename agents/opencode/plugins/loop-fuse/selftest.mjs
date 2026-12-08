// 离线自测 loop-fuse：扩展名闸 + 四类客观重复判据。
// 把插件源码复制到带 @opencode/plugin 桩的目录里，用假 ctx 拿钩子，伪造时钟灌调用。
// 覆盖：同一调用短窗口重复、同文件反复写、同一处反复改、只改临时脚本、
// 扩展名闸（二进制/归档/数据库/日志）、目录全放开、慢速推进不拦、
// 规则文件缺失回落内置默认、热加载与坏文件保旧值。
// 2026-11-22 用户定：内容去重、同目标计次、按次数提醒、连续空转计数都已删除，
// 这里只测还保留的判据（删掉的判据不该再有用例，否则测试会把机制悄悄带回来）。
// 2026-11-22 再加两条（用户拍板 A+B）：A 只读长跑提醒（注入一句，不拦）、
// B 同一目标反复探（同一文件/同一设备被点名超限就拦一次并清零）。
import { cpSync, existsSync, mkdirSync, readdirSync, readFileSync, rmSync, statSync, utimesSync, writeFileSync } from "node:fs"
import { pathToFileURL } from "node:url"

const ROOT = "/Users/mac/AI/.tmp/fuse-selftest"
// 写类用例的落点：不能放在 .tmp 里（isScratch 会把它们当临时脚本，scratchChurn 先触发）
const FIX = "/Users/mac/AI/Core/state/fuse-selftest"
const SRC = "/Users/mac/AI/agents/opencode/plugins/loop-fuse/index.ts"
const GATES_SRC = "/Users/mac/AI/agents/opencode/gates.json"

rmSync(ROOT, { recursive: true, force: true })
rmSync(FIX, { recursive: true, force: true })
mkdirSync(FIX, { recursive: true })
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
// 记忆命中旁路落点（模块顶层读环境变量，必须在 import 之前设好）
process.env.LOOP_FUSE_MEMORY_USAGE = `${ROOT}/memory-usage.jsonl`
// 核心记忆注入块的落点：自测自己造一份，不读线上那份
const CORE_BRIEF = `${ROOT}/memory-core.md`
writeFileSync(CORE_BRIEF, "# 核心记忆（每会话固定注入，layer=core）\n测试注入块\n")
process.env.LOOP_FUSE_CORE_BRIEF = CORE_BRIEF
// 目录闸的「宽根」用例默认按 .ignore 兜不住来测（空清单），放行用例在 8e 里单独切到完整清单
const EMPTY_IGNORE = `${ROOT}/empty.ignore`
writeFileSync(EMPTY_IGNORE, "# 空清单：模拟 .ignore 没跟着 gates.json 同步\n")
process.env.LOOP_FUSE_IGNORE = EMPTY_IGNORE

// 伪造时钟：插件用 Date.now() 判窗口与轮次
let now = 1_800_000_000_000
const realNow = Date.now
Date.now = () => now

const mod = await import(pathToFileURL(`${ROOT}/plugin.ts`).href)
const hooks = {}
const interrupts = []
const ctx = {
  tool: { hook: async (n, fn) => { hooks[n] = fn } },
  session: { interrupt: async () => { interrupts.push(now) }, hook: async (n, fn) => { hooks["session:" + n] = fn } },
}
await mod.default.setup(ctx)
if (!hooks["execute.before"]) throw new Error("execute.before 没注册上")
const handler = hooks["execute.before"]
// A 的投递口：模型请求前注入 system 里那句话（读一次就消费掉）
const contextHook = hooks["session:context"]
if (!contextHook) throw new Error("session context 钩子没注册上")
const nudgesOf = (sid) => {
  const system = []
  contextHook({ sessionID: sid, system })
  return system.map((p) => p.text)
}
// 核心记忆每个会话只注入一次：先把这个会话的首次注入消耗掉，后面几条断言只看提醒
const warm = (sid) => contextHook({ sessionID: sid, system: [] })
// 投递失败（system 不是数组）时不能把提醒吞掉，得留着下次再投
const badDelivery = (sid) => contextHook({ sessionID: sid, system: undefined })

const out = []
const bad = []
const check = (name, got, want) => {
  const ok = got === want
  out.push(`${ok ? "OK  " : "FAIL"} ${name}: ${got}（期望 ${want}）`)
  if (!ok) bad.push(name)
}

// 核心记忆注入：每个会话第一次请求带上一次，之后不再重复
{
  const first = []
  contextHook({ sessionID: "ses_core", system: first })
  check("核心记忆首次注入", first.length, 1)
  check("注入的是守护写的注入块", first[0]?.text.includes("核心记忆") === true, true)
  const second = []
  contextHook({ sessionID: "ses_core", system: second })
  check("核心记忆只注入一次", second.length, 0)
}
// 后面几条提醒断言只看提醒条数：先把各会话的首次注入消耗掉
for (const sid of ["ses_drift", "ses_drift_bad", "ses_drift_ask"]) warm(sid)

// 阈值从规则文件现读：调 gates.json 不必回头改自测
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

// 0. execute.after 只剩「记忆命中旁路」：只记录，不拦、不抛、不改输出
const memoryUseHook = hooks["execute.after"]
check("execute.after 已注册（记忆命中旁路）", typeof memoryUseHook === "function", true)
const MEM_USAGE = `${ROOT}/memory-usage.jsonl`
let usageThrew = false
try {
  await memoryUseHook({ tool: "read", input: { filePath: "/Users/mac/AI/knowledge/user-working-preferences.md" } })
  await memoryUseHook({ tool: "grep", input: { path: "/Users/mac/AI/knowledge" },
                    output: "/Users/mac/AI/knowledge/memory-recall-discipline.md:12: 命中" })
  await memoryUseHook({ tool: "read", input: { filePath: "/Users/mac/AI/Core/guard/memory.py" } })
} catch {
  usageThrew = true
}
check("记忆命中旁路不拦不抛", usageThrew, false)
const usageLines = existsSync(MEM_USAGE) ? readFileSync(MEM_USAGE, "utf8").trim().split("\n") : []
check("记下读过的记忆篇", usageLines.some((l) => l.includes("user-working-preferences.md")), true)
check("记下 grep 命中的记忆篇", usageLines.some((l) => l.includes("memory-recall-discipline.md")), true)
check("非记忆文件不记", usageLines.some((l) => l.includes("guard/memory.py")), false)

// 1. 同一调用：短窗口内前 sameInput.n 次放行，再多一次就拦
const SAME_INPUT_LIMIT = FUSE.sameInput.n
const r1 = []
for (let i = 0; i < SAME_INPUT_LIMIT + 2; i++) r1.push(await call("ses_same", "shell", { command: "echo X" }))
check(`同一调用前 ${SAME_INPUT_LIMIT} 次`,
  r1.slice(0, SAME_INPUT_LIMIT).join(","), Array(SAME_INPUT_LIMIT).fill("pass").join(","))
check(`同一调用第 ${SAME_INPUT_LIMIT + 1} 次拦、拦完清零`,
  r1.slice(SAME_INPUT_LIMIT).join(","), "block,pass")

// 2. 隔一轮（超过 idleGapMs）算新一轮，同样调用重新放行
const IDLE = JSON.parse(readFileSync(GATES_SRC, "utf8")).fuse.idleGapMs
check("隔一轮同样调用重新放行",
  await call("ses_same", "shell", { command: "echo X" }, IDLE + 5000), "pass")

// 3. 换参数不判重复；慢速探查（每条隔 20 秒、共 20 条）不拦
const slow = []
for (let i = 0; i < 20; i++) slow.push(await call("ses_slow", "shell", { command: `echo n-${i}` }, 20_000))
check("慢速 20 条探查全放行", slow.every((v) => v === "pass"), true)

// 4. 密集调用但每条都不同、没有任何写入：不按次数拦（remindAfter / stall 已删）
const burst = []
for (let i = 0; i < 80; i++) burst.push(await call("ses_burst", "shell", { command: `echo b-${i}` }, 1000))
check("无写入的 80 次新调用全放行", burst.every((v) => v === "pass"), true)

// 4b. 定位阶段扫几十个互不相同的真实文件：一条不拦（B 只认"同一目标"被重复点名）
const realFiles = readdirSync("/Users/mac/AI/Core/guard")
  .filter((f) => f.endsWith(".py"))
  .map((f) => `/Users/mac/AI/Core/guard/${f}`)
const explore = []
for (const filePath of realFiles) {
  explore.push(await call("ses_explore", "read", { filePath }, 4000))
}
check(`新目标连着扫 ${realFiles.length} 个不拦`, explore.every((v) => v === "pass"), true)

// 4c. 同一份材料换着关键词反复查：按"同一目标"拦，每超限一次拦一次、拦完清零
// 用小文件：超过 probe.skipBytes 的大文件不计次（见 4f），那是另一条判据
const PROBE_FILE = "/Users/mac/AI/Core/guard/runtime.py"
const PROBE_N = FUSE.targetProbe.n
const sameFile = []
for (let i = 0; i < 3 * (PROBE_N + 1); i++) {
  sameFile.push(await call("ses_same_file", "shell",
    { command: `grep -n "line ${i}" ${PROBE_FILE}` }, 3000))
}
check(`同目标连查 ${3 * (PROBE_N + 1)} 次：每 ${PROBE_N + 1} 次拦一次`,
  sameFile.filter((v) => v === "block").length, 3)
check("拦的是每档最后一次", sameFile[PROBE_N], "block")
check("拦完清零，紧接着同目标放行", sameFile[PROBE_N + 1], "pass")

// 4c-2. 一直在改同一个页面（改 → 读 → 改 → 读）：写一次就把该文件的计数清零，一直不拦
const editLoop = []
for (let i = 0; i < 12; i++) {
  editLoop.push(await call("ses_edit_loop", "edit",
    { filePath: PROBE_FILE, oldString: `x${i}`, newString: `y${i}` }, 2000))
  // 读带不同 offset：避开"同一调用原样重发"那条判据，单测 B 的清零
  editLoop.push(await call("ses_edit_loop", "read",
    { filePath: PROBE_FILE, offset: i + 1 }, 2000))
}
check("改→读循环 12 轮不拦", editLoop.every((v) => v === "pass"), true)
// 写完就不读了，又回到只读翻材料：照样按上限拦
const readOnlyAfterEdit = []
for (let i = 0; i < PROBE_N + 1; i++) {
  readOnlyAfterEdit.push(await call("ses_edit_loop", "read",
    { filePath: PROBE_FILE, offset: 100 + i }, 2000))
}
check("停写后纯读照拦", readOnlyAfterEdit.filter((v) => v === "block").length, 1)

// 4d. B 同一台设备换着关键词反复探（ip:port 就是"同一台机器"）：超限也拦一次
const dev = []
for (let i = 0; i < PROBE_N + 1; i++) {
  dev.push(await call("ses_dev", "shell",
    { command: `adb -s 192.168.1.64:39133 shell getprop ro.key${i}` }, 1000))
}
check(`同一设备前 ${PROBE_N} 次放行`, dev.slice(0, PROBE_N).every((v) => v === "pass"), true)
check("同一设备第 N+1 次拦", dev[PROBE_N], "block")

// 4d-2. 解释器/工具二进制不算"材料"：跑十个不同脚本全放行
const runtimeProbe = []
for (let i = 0; i < PROBE_N + 5; i++) {
  runtimeProbe.push(await call("ses_runtime_probe", "shell",
    { command: `/Users/mac/AI/assets/runtime/python/cpython-3.14.10/bin/python3.14 /Users/mac/AI/.tmp/p${i}.py` }, 1000))
}
check(`解释器路径连着点名 ${PROBE_N + 5} 次不拦`, runtimeProbe.every((v) => v === "pass"), true)

// 本机回环端口不算"另一台设备"：网关 127.0.0.1:8888 会被反复点名
const loopProbe = []
for (let i = 0; i < PROBE_N + 5; i++) {
  loopProbe.push(await call("ses_loop_probe", "shell",
    { command: `curl -s "http://127.0.0.1:8888/v1/health?n=${i}"` }, 1000))
}
check(`本机回环端口连着点名 ${PROBE_N + 5} 次不拦`, loopProbe.every((v) => v === "pass"), true)

// 4f. 超过单次读取上限的文件：读全它必须分几次点名，这种重复是上限造成的，不计次
const SKIP_BYTES = FUSE.targetProbe.skipBytes
const bigFile = realFiles.find((f) => statSync(f).size > SKIP_BYTES)
if (bigFile) {
  const bigProbe = []
  for (let i = 0; i < PROBE_N + 5; i++) {
    bigProbe.push(await call("ses_big_probe", "read", { filePath: bigFile, offset: i + 1 }, 3000))
  }
  check(`超 ${SKIP_BYTES} 字节的文件连读 ${PROBE_N + 5} 次不拦`, bigProbe.every((v) => v === "pass"), true)
} else {
  check("找得到超过 skipBytes 的文件（这条必须有样本）", false, true)
}

// 4e. A 只读长跑：N 次只读后注入一句提醒（不拦），写入或问用户都清零
const NUDGE_N = FUSE.readOnlyNudge.n
const drift = []
for (let i = 0; i < NUDGE_N - 1; i++) {
  drift.push(await call("ses_drift", "shell", { command: `echo d-${i}` }, 1000))
}
check("只读未到 N 次不提醒", nudgesOf("ses_drift").length, 0)
drift.push(await call("ses_drift", "shell", { command: "echo d-last" }, 1000))
check(`只读满 ${NUDGE_N} 次一条不拦`, drift.every((v) => v === "pass"), true)
check("只读满 N 次注入一句提醒", nudgesOf("ses_drift").length, 1)
check("提醒只投一次（不重复刷）", nudgesOf("ses_drift").length, 0)
// 投不进去就不算消费：再攒满一档时还能投出去
for (let i = 0; i < NUDGE_N; i++) await call("ses_drift_bad", "shell", { command: `echo b-${i}` }, 1000)
badDelivery("ses_drift_bad")
check("system 不是数组时没被吞掉", nudgesOf("ses_drift_bad").length, 1)
for (let i = 0; i < NUDGE_N - 1; i++) await call("ses_drift", "shell", { command: `echo e-${i}` }, 1000)
check("没涨满一档不再提醒", nudgesOf("ses_drift").length, 0)
await call("ses_drift", "write", { filePath: `${FIX}/drift.txt`, content: "x" }, 1000)
for (let i = 0; i < NUDGE_N - 1; i++) await call("ses_drift", "shell", { command: `echo f-${i}` }, 1000)
check("写入后连击清零，不再提醒", nudgesOf("ses_drift").length, 0)

// 问用户也算交代：中途问过一次，后面的连读不提醒
for (let i = 0; i < NUDGE_N - 1; i++) {
  await call("ses_drift_ask", "shell", { command: `echo g-${i}` }, 1000)
}
await call("ses_drift_ask", "question", { questions: [] }, 1000)
for (let i = 0; i < NUDGE_N - 1; i++) {
  await call("ses_drift_ask", "shell", { command: `echo h-${i}` }, 1000)
}
check("问过用户也算交代：不提醒", nudgesOf("ses_drift_ask").length, 0)

// 5. 同一文件短窗口内反复写：窗口内前 fileWrite.n 次放行，再多一次就拦
const WRITE_N = FUSE.fileWrite.n
const writes = []
for (let i = 0; i < WRITE_N + 2; i++) {
  writes.push(await call("ses_write", "edit",
    { filePath: `${FIX}/w.txt`, content: `v${i}`, oldString: `spot-${i}` }, 5000))
}
check(`同文件前 ${WRITE_N} 次写放行`, writes.slice(0, WRITE_N).every((v) => v === "pass"), true)
// 熔断只拦这一次，拦完当场清零：模型已经拿到原因，下一条不该被同一条记录继续锁着
check(`同文件第 ${WRITE_N + 1} 次拦、拦完清零`, writes.slice(WRITE_N).join(","), "block,pass")

// 5a. 同一文件慢慢改（每次隔 4 分钟，超出写入窗口）：不拦
const slowWrite = []
for (let i = 0; i < 4; i++) {
  slowWrite.push(await call("ses_write_slow", "edit",
    { filePath: `${FIX}/slow.txt`, content: `v${i}`, oldString: `p-${i}` }, 4 * 60 * 1000))
}
check("慢速改同一文件不拦", slowWrite.every((v) => v === "pass"), true)

// 5b. 同一处改动（同文件同 oldString）来回改：超过 sameEdit.n 次就拦
const SAME_EDIT_N = FUSE.sameEdit.n
const sameSpot = []
for (let i = 0; i < SAME_EDIT_N + 2; i++) {
  sameSpot.push(await call("ses_same_spot", "edit",
    { filePath: `${FIX}/spot.txt`, content: `v${i}`, oldString: "同一段原文" }, 5000))
}
check("同一处前 N 次改放行", sameSpot.slice(0, SAME_EDIT_N).every((v) => v === "pass"), true)
check("同一处第 N+1 次拦、拦完清零", sameSpot.slice(SAME_EDIT_N).join(","), "block,pass")

// 6. 最容易漏掉的循环形态：一直改同一个临时脚本反复重跑，产品源码一个字没动
const CHURN_N = FUSE.scratchChurn.n
const churn = []
for (let i = 0; i < CHURN_N + 4; i++) {
  churn.push(await call("ses_churn", "write", { filePath: "/Users/mac/AI/.tmp/probe.py", content: `v${i}` }, 40_000))
}
check(`临时脚本前 ${CHURN_N} 次改放行`, churn.slice(0, CHURN_N).every((v) => v === "pass"), true)
check(`同一临时脚本第 ${CHURN_N + 1} 次拦、拦完清零`,
  churn.slice(CHURN_N).join(","), "block,pass,pass,pass")

// 6b. 改临时脚本期间真源码也动过：不算只在脚本里打转
const churnReal = []
for (let i = 0; i < CHURN_N + 4; i++) {
  churnReal.push(await call("ses_churn_real", "write", { filePath: "/Users/mac/AI/.tmp/probe2.py", content: `v${i}` }, 40_000))
  if (i === 4) await call("ses_churn_real", "edit", { filePath: "/Users/mac/AI/Core/guard/source.py", oldString: "x", newString: "y" }, 1000)
}
check("真源码有改动时脚本改写不拦", churnReal.every((v) => v === "pass"), true)

// 7. 被拦只失败本次调用：不打断整轮、不碰 session.interrupt、仍能继续干活
const before = interrupts.length
let blocks = 0
for (let i = 0; i < SAME_INPUT_LIMIT + 4; i++) {
  if ((await call("ses_int", "shell", { command: "echo INT" })) === "block") blocks++
}
check("重复只拦一次且仍继续", blocks, 1)
check("不打断整轮", interrupts.length - before, 0)

// 7b. 熔断时落标记（守护靠它在正文补「已熔断」+ 原因），15 秒内不重写
const markerPath = `${ROOT}/state/ses_int.json`
check("熔断留下标记", existsSync(markerPath), true)
const marker = existsSync(markerPath) ? JSON.parse(readFileSync(markerPath, "utf8")) : {}
check("标记里带原因", typeof marker.reason === "string" && marker.reason.length > 0, true)
check("标记里带时刻", typeof marker.at === "number" && marker.at > 0, true)
const markerAt = marker.at
now += 1000
for (let i = 0; i < 4; i++) await call("ses_int", "shell", { command: "echo INT" })
check("15 秒内不重写标记", JSON.parse(readFileSync(markerPath, "utf8")).at, markerAt)

// 8. 入口闸：二进制/归档/数据库/日志 + 禁扫目录
const deny = (tool, input) => call("ses_deny", tool, input, 60000)
check("读 .dylib 拦", await deny("read", { filePath: "/Users/mac/AI/Core/vendor/libfoo.dylib" }), "block")
// 只按扩展名拦：无后缀的可执行文件不在拦截面内（用户口径：不搞内容白名单）
check("无后缀二进制放行", await deny("read", { filePath: "/Users/mac/AI/assets/runtime/ffmpeg/9.1-arm64/bin/ffmpeg" }), "pass")
check("读 APK 拦", await deny("read", { filePath: "/Users/mac/AI/Core/dl/service-manager-latest.apk" }), "block")
check("读 .log 拦", await deny("read", { filePath: "/Users/mac/AI/Core/state/guard.log" }), "block")
check("读 .db 拦", await deny("read", { filePath: "/Users/mac/AI/Core/state/guard.db" }), "block")
check("cat 整份日志拦", await deny("shell", { command: "cat /Users/mac/AI/Core/state/guard.log" }), "block")
check("glob 按后缀扫拦", await deny("glob", { pattern: "**/*", path: "/Users/mac/AI/Core/dl/x.zip" }), "block")
check("tail 日志放行", await deny("shell", { command: "tail -n 100 /Users/mac/AI/Core/state/guard.log" }), "pass")
check("读版本真相源放行", await deny("read", { filePath: "/Users/mac/AI/assets/runtime/runtime.json" }), "pass")
check("读源码放行", await deny("read", { filePath: "/Users/mac/AI/Core/guard/env_control.py" }), "pass")
check("读状态目录里的已知 json 放行", await deny("read", { filePath: "/Users/mac/AI/Core/state/env-records.json" }), "pass")
check("grep 正常目录放行", await deny("grep", { pattern: "x", path: "/Users/mac/AI/Core/guard" }), "pass")
check("写入类工具永远放行", await deny("write", { filePath: "/Users/mac/AI/.tmp/probe.py", content: "print(1)" }), "pass")
check("cp 归档文件放行", await deny("shell", { command: "cp ${FIX}/a.zip /Users/mac/AI/Core/state/a.zip" }), "pass")

// 8a. 目录闸：依赖/构建产物/运行时/运行状态只拦"扫"，点名读单文件放行
check("glob 扫 node_modules 拦", await deny("glob", { pattern: "**/*.js", path: "/Users/mac/AI/agents/opencode/node_modules" }), "block")
check("grep 扫 node_modules 拦", await deny("grep", { pattern: "createHash", path: "/Users/mac/AI/agents/opencode/node_modules" }), "block")
check("glob 扫 assets/runtime 拦", await deny("glob", { pattern: "**/*", path: "/Users/mac/AI/assets/runtime" }), "block")
check("grep 扫 Core/state 拦", await deny("grep", { pattern: "x", path: "/Users/mac/AI/Core/state" }), "block")
check("grep 扫 build 拦", await deny("grep", { pattern: "x", path: "/Users/mac/AI/Project/music/app/build" }), "block")
check("glob 从仓库根扫依赖拦", await deny("glob", { pattern: "**/node_modules/**/*.json" }), "block")
check("shell 递归扫 node_modules 拦", await deny("shell", { command: "grep -rn x /Users/mac/AI/agents/opencode/node_modules" }), "block")
check("shell find 扫 assets/runtime 拦", await deny("shell", { command: "find /Users/mac/AI/assets/runtime -name '*.so'" }), "block")
// runtime/ 不按名一刀切：里面的真源码照常能扫，运行数据子目录照拦
const PRA = "/Users/mac/AI/Project/practice/practice-back/runtime"
check("扫 runtime 下的源码子目录放行", await deny("grep", { pattern: "def ", path: `${PRA}/pycore` }), "pass")
check("点名读 runtime 下的源码放行", await deny("read", { filePath: `${PRA}/pycore/util.py` }), "pass")
check("扫 runtime/logs 拦", await deny("grep", { pattern: "error", path: `${PRA}/logs` }), "block")
check("扫 runtime/data 拦", await deny("grep", { pattern: "x", path: `${PRA}/data` }), "block")
check("扫整个 runtime 仍拦（往下有 logs/data/uploads）", await deny("grep", { pattern: "x", path: PRA }), "block")
check("点名读 node_modules 里已知文件放行", await deny("read", { filePath: "/Users/mac/AI/agents/opencode/node_modules/uuid/package.json" }), "pass")
check("shell 点名 grep 已知文件放行", await deny("shell", { command: "grep -n createHash /Users/mac/AI/agents/opencode/node_modules/uuid/package.json" }), "pass")
check("ls 禁扫目录放行（只看名字不灌正文）", await deny("shell", { command: "ls /Users/mac/AI/agents/opencode/node_modules" }), "pass")
check("非禁扫目录的递归扫放行", await deny("shell", { command: "grep -rn createHash /Users/mac/AI/agents/opencode/plugins" }), "pass")
check("find 具体目录 + 排除条件放行", await deny("shell", { command: 'find /Users/mac/AI/Core/guard -name "*.py" -not -path "*/node_modules/*"' }), "pass")
check("find 排除条件写对了也拦太宽的 Core", await deny("shell", { command: 'find /Users/mac/AI/Core -name "*.py" -not -path "*/node_modules/*"' }), "block")
// Core 下新增了 manju-runner/node_modules，排除清单要跟着加：排除条件写全了就放行
check("find 排掉全部禁扫子目录后放行", await deny("shell", { command: 'find /Users/mac/AI/Core -name "*.py" -not -path "*/.venv*" -not -path "*/dl/*" -not -path "*/h5/*" -not -path "*/vog/*" -not -path "*/state/*" -not -path "*/websearch/*" -not -path "*/node_modules/*"' }), "pass")
// 判据是目录性质：自己的源码/配置/技能/记忆照常能扫，只有真含依赖与产物的才拦
check("扫自己的 App 源码放行", await deny("grep", { pattern: "onCreate", path: "/Users/mac/AI/Project/music/app/src" }), "pass")
check("扫技能目录放行", await deny("grep", { pattern: "step", path: "/Users/mac/AI/assets/skill" }), "pass")
check("扫记忆目录放行", await deny("grep", { pattern: "gates", path: "/Users/mac/AI/knowledge" }), "pass")
check("扫 agents 上层拦（下面有 node_modules，要么往下定位要么排掉）", await deny("shell", { command: "cd /Users/mac/AI && grep -rn 闸 agents/" }), "block")
check("扫 App 上层拦（下面有 build/target，要么往下定位要么排掉）", await deny("shell", { command: "cd /Users/mac/AI && grep -rn 闸 Project/" }), "block")
check("find -path -prune 排掉依赖后放行", await deny("shell", { command: "find /Users/mac/AI/agents/opencode/plugins -path */node_modules -prune -o -name *.ts -print" }), "pass")
check("grep 祖先目录（Core）拦", await deny("shell", { command: "cd /Users/mac/AI && grep -rn dupcheck Core/" }), "block")
check("grep 仓库根（.）拦", await deny("shell", { command: "cd /Users/mac/AI && grep -rn 规则 . 2>/dev/null" }), "block")
check("管道 grep 读标准输入放行", await deny("shell", { command: "tail -n 100 /Users/mac/AI/Core/state/guard.log 2>/dev/null | grep -E 'error|warn'" }), "pass")
check("strings 二进制拦", await deny("shell", { command: "strings /Users/mac/AI/assets/runtime/opencode/bin/opencode" }), "block")
check("grep 不给根目录拦（全仓盲扫）", await deny("grep", { pattern: "createHash" }), "block")
check("glob 不给根目录拦（全仓盲扫）", await deny("glob", { pattern: "**/*.py" }), "block")
check("glob 根目录给 ~/AI 拦", await deny("glob", { pattern: "**/*.py", path: "/Users/mac/AI" }), "block")
check("glob 给具体子目录放行", await deny("glob", { pattern: "**/*.py", path: "/Users/mac/AI/Core/guard" }), "pass")

// 8e. .ignore 兜住全部禁扫目录时，认 .ignore 的工具（grep/glob/rg/fd）从宽根搜是安全的
// （2026-12-07 实测：opencode 的 grep/glob 底层 ripgrep 认 .ignore，非禁扫树约 2000 文件/0.87GB，秒回）
const DENY_DIRS = JSON.parse(readFileSync(GATES_SRC, "utf8")).scan.denyDirs.map(([d]) => d)
const FULL_IGNORE = `${ROOT}/full.ignore`
writeFileSync(FULL_IGNORE, DENY_DIRS.join("\n") + "\n")
process.env.LOOP_FUSE_IGNORE = FULL_IGNORE
check("完整 .ignore：grep 不给根放行", await deny("grep", { pattern: "createHash" }), "pass")
check("完整 .ignore：glob 不给根放行", await deny("glob", { pattern: "**/*.py" }), "pass")
check("完整 .ignore：glob 仓库根放行", await deny("glob", { pattern: "**/*.py", path: "/Users/mac/AI" }), "pass")
check("完整 .ignore：shell rg 从仓库根放行", await deny("shell", { command: "cd /Users/mac/AI && rg 规则 ." }), "pass")
check("完整 .ignore：shell fd 从仓库根放行", await deny("shell", { command: "fd -e py . /Users/mac/AI" }), "pass")
check("完整 .ignore：普通 grep -r 仍拦（它不认 .ignore）", await deny("shell", { command: "cd /Users/mac/AI && grep -rn 规则 ." }), "block")
check("完整 .ignore：find 仍拦（它不认 .ignore）", await deny("shell", { command: "find /Users/mac/AI -name '*.py'" }), "block")
check("完整 .ignore：根落在禁扫目录里仍拦", await deny("grep", { pattern: "x", path: "/Users/mac/AI/agents/opencode/node_modules" }), "block")
check("完整 .ignore：rg 根落在禁扫目录里仍拦", await deny("shell", { command: "rg x /Users/mac/AI/agents/opencode/node_modules" }), "block")
// .ignore 少同步一条（改了 gates.json 忘了改 .ignore）就退回拦法，兜底不丢
const HALF_IGNORE = `${ROOT}/half.ignore`
writeFileSync(HALF_IGNORE, DENY_DIRS.slice(1).join("\n") + "\n")
process.env.LOOP_FUSE_IGNORE = HALF_IGNORE
check("漏同步一条：grep 不给根恢复拦", await deny("grep", { pattern: "createHash" }), "block")
check("漏同步一条：shell rg 宽根恢复拦", await deny("shell", { command: "cd /Users/mac/AI && rg 规则 ." }), "block")
process.env.LOOP_FUSE_IGNORE = EMPTY_IGNORE

// 8c. 命令入口闸：接口能完整替代的动作不许手敲（构建装机、提交推送）
check("手敲 gradlew 拦", await deny("shell", { command: "cd /Users/mac/AI/Project/fangcun/android && ./gradlew assembleDebug" }), "block")
check("手敲 gradle 拦", await deny("shell", { command: "gradle :app:build" }), "block")
check("调试包例外放行（-Pdebuggable=true）", await deny("shell", { command: "./gradlew :app:assembleDebug -Pdebuggable=true" }), "pass")
check("git push 拦", await deny("shell", { command: "git push origin main" }), "block")
check("git add 拦", await deny("shell", { command: "git add -A" }), "block")
check("git status 放行（只读查询）", await deny("shell", { command: "git status --short" }), "pass")
check("git log 放行", await deny("shell", { command: "git log --oneline -5" }), "pass")
check("子串不误伤（git additivity 这类词）", await deny("shell", { command: "echo git addition" }), "pass")
check("只读 gradle 任务列表放行（不是构建装机）", await deny("shell", { command: "grep -n gradle /Users/mac/AI/Project/fangcun/android/README.md" }), "pass")

// 8d. 拒绝文案瘦身：同一会话同一原因只说一次完整版，第二次起只回一行
const msgOf = async (sid, tool, input) => {
  now += 60_000
  try { await handler({ sessionID: sid, tool, input }); return "pass" } catch (err) { return String(err.message ?? err) }
}
const denyInput = { filePath: "/Users/mac/AI/Core/vog/x.apk" }
const fullDeny = await msgOf("ses_deny_msg", "read", denyInput)
const repeatDeny = await msgOf("ses_deny_msg", "read", denyInput)
check("首次拒绝给完整理由", fullDeny.includes("整份读进来只有乱码") && fullDeny.length > 40, true)
check("同一会话同一原因第二次只回一行", repeatDeny.length < fullDeny.length && repeatDeny.includes("同一个拦法又来了"), true)
check("另一个会话仍给完整理由",
  (await msgOf("ses_deny_msg2", "read", denyInput)).includes("整份读进来只有乱码"), true)

// 8b. 被扩展名闸拒掉的调用不计入重复预算：连拒 8 次不影响后续真调用
const mixed = []
for (let i = 0; i < SAME_INPUT_LIMIT + 4; i++) {
  mixed.push(await call("ses_denied", "shell", { command: `echo m-${i}` }, 1000))
}
for (let i = 0; i < 8; i++) mixed.push(await call("ses_denied", "read", { filePath: "/Users/mac/AI/Core/vog/a.apk" }, 1000))
check("被拒 8 次不占预算", mixed.slice(SAME_INPUT_LIMIT + 4).every((v) => v === "block"), true)
check("真调用没到上限就放行", await call("ses_denied", "shell", { command: "echo m-last" }, 1000), "pass")

// 8e. 2026-12-07 新增：.tmp 内递归扫放行、拒绝文案截断、整份读的新写法
check("在 .tmp 里递归扫放行（脚本先落 .tmp 再跑）",
  await deny("shell", { command: "cd /Users/mac/AI/.tmp && grep -rn x ." }), "pass")
const wideMsg = await msgOf("ses_wide", "shell", { command: "cd /Users/mac/AI && grep -rn 闸 Project/" })
check("整片扇出的拒绝文案有截断（不逐条列完）", wideMsg.includes("等另外") && wideMsg.length < 1500, true)
check("tail 不给上限拦", await deny("shell", { command: "tail /Users/mac/AI/Core/state/guard.log" }), "block")
check("tail -n 5000 超上限拦", await deny("shell", { command: "tail -n 5000 /Users/mac/AI/Core/state/guard.log" }), "block")
check("head -c 100 放行", await deny("shell", { command: "head -c 100 /Users/mac/AI/Core/state/guard.log" }), "pass")
check("sed 全量打印拦", await deny("shell", { command: "sed -n '1,$p' /Users/mac/AI/Core/state/guard.log" }), "block")
check("python open 整份日志拦",
  await deny("shell", { command: "python3 -c \"print(open('/Users/mac/AI/Core/state/guard.log').read())\"" }), "block")
check("cp 归档文件仍放行", await deny("shell", { command: `cp ${FIX}/a.zip /Users/mac/AI/Core/state/a.zip` }), "pass")

// 9. 规则文件缺失：回落到内置默认，拦截不失效，并留一条 gates.fallback 日志
process.env.LOOP_FUSE_GATES = `${ROOT}/no-such-gates.json`
cpSync(SRC, `${ROOT}/plugin2.ts`)
const mod2 = await import(pathToFileURL(`${ROOT}/plugin2.ts`).href)
const hooks2 = {}
await mod2.default.setup({ tool: { hook: async (n, fn) => { hooks2[n] = fn } }, session: { interrupt: async () => {}, hook: async () => {} } })
const before2 = hooks2["execute.before"]
const try2 = async (tool, input) => {
  now += 60_000
  try { await before2({ sessionID: "ses_fallback", tool, input }); return "pass" } catch { return "block" }
}
check("缺规则文件仍拦 .so", await try2("read", { filePath: "/Users/mac/AI/Core/vendor/libfoo.so" }), "block")
check("缺规则文件仍拦 cat 日志", await try2("shell", { command: "cat /Users/mac/AI/Core/state/guard.log" }), "block")
check("缺规则文件仍放行源码", await try2("read", { filePath: "/Users/mac/AI/Core/guard/config.py" }), "pass")
const fallbackLogged = readFileSync(logPath, "utf8").includes("gates.fallback")
check("缺规则文件留回落日志", fallbackLogged, true)
delete process.env.LOOP_FUSE_GATES

// 10. 热加载：改规则文件后不必换新进程，下一次工具调用就要按新规则判；
//     读坏文件时必须保留上一份可用规则、不静默回落默认。
const LIVE = `${ROOT}/gates-live.json`
writeFileSync(LIVE, JSON.stringify(JSON.parse(readFileSync(GATES_SRC, "utf8")), null, 2))
process.env.LOOP_FUSE_GATES = LIVE
cpSync(SRC, `${ROOT}/plugin3.ts`)
const mod3 = await import(pathToFileURL(`${ROOT}/plugin3.ts`).href)
const hooks3 = {}
await mod3.default.setup({ tool: { hook: async (n, fn) => { hooks3[n] = fn } }, session: { interrupt: async () => {}, hook: async () => {} } })
const before3 = hooks3["execute.before"]
const stamp = (offset) => { const t = new Date(now + offset); utimesSync(LIVE, t, t) }
const try3 = async (sid, tool, input, step = 1000) => {
  now += step
  try { await before3({ sessionID: sid, tool, input }); return "pass" } catch { return "block" }
}

// 改前：扩展名闸按规则文件命中 .zip
check("热载前按旧规则拦 .zip", await try3("ses_hot", "read", { filePath: "/Users/mac/AI/Core/dl/a.zip" }), "block")

// 从 denyExt 里摘掉 zip 并调小 sameInput.n，把 mtime 往前推，模拟"刚改完保存"
const slim = JSON.parse(readFileSync(LIVE, "utf8"))
slim.scan.denyExt = slim.scan.denyExt.replace("zip|", "")
slim.fuse.sameInput.n = 1
writeFileSync(LIVE, JSON.stringify(slim, null, 2))
stamp(5000)
check("改文件后同一进程立即按新规则放行", await try3("ses_hot", "read", { filePath: "/Users/mac/AI/Core/dl/b.zip" }), "pass")
check("改文件后阈值立即跟随（第 2 次同调用即拦）", await try3("ses_hot2", "shell", { command: "echo H" }), "pass")
check("新阈值生效", await try3("ses_hot2", "shell", { command: "echo H" }), "block")
check("其余红线仍然生效（.log）", await try3("ses_hot", "read", { filePath: "/Users/mac/AI/Core/state/guard.log" }), "block")

// 改坏了（非法 JSON）：必须保留上一份可用规则
writeFileSync(LIVE, '{"scan": {')
stamp(10000)
check("坏 JSON 时保留上一份规则（zip 仍放行）", await try3("ses_hot", "read", { filePath: "/Users/mac/AI/Core/dl/c.zip" }), "pass")
check("坏 JSON 时 .log 仍拦（没回落默认表）", await try3("ses_hot", "read", { filePath: "/Users/mac/AI/Core/state/guard.log" }), "block")
const hotLog = readFileSync(logPath, "utf8")
check("热载留 gates.reloaded 日志", hotLog.includes("gates.reloaded"), true)
check("坏文件留 gates.reload.failed 日志", hotLog.includes("gates.reload.failed"), true)
delete process.env.LOOP_FUSE_GATES

// 10b. 规则文件只写一半（fuse.sameInput 只给 n，不给 windowMs）：必须补回默认窗口。
// 浅合并会丢 windowMs → recent() 的 cut 变 NaN → 计数永不裁剪，隔了 150 秒还算同一窗口。
const HALF = `${ROOT}/gates-half.json`
const half = JSON.parse(readFileSync(GATES_SRC, "utf8"))
half.fuse.sameInput = { n: 1 }
writeFileSync(HALF, JSON.stringify(half, null, 2))
process.env.LOOP_FUSE_GATES = HALF
cpSync(SRC, `${ROOT}/plugin4.ts`)
const mod4 = await import(pathToFileURL(`${ROOT}/plugin4.ts`).href)
const hooks4 = {}
await mod4.default.setup({ tool: { hook: async (n, fn) => { hooks4[n] = fn } }, session: { interrupt: async () => {}, hook: async () => {} } })
const before4 = hooks4["execute.before"]
const try4 = async (sid, tool, input, step = 1000) => {
  now += step
  try { await before4({ sessionID: sid, tool, input }); return "pass" } catch { return "block" }
}
check("只写 n 的规则：第 2 次同调用即拦", await try4("ses_half", "shell", { command: "echo HALF" }), "pass")
check("只写 n 的规则：第 2 次拦", await try4("ses_half", "shell", { command: "echo HALF" }), "block")
// 150 秒：超出默认 sameInput 窗口（120 秒）、又没到换轮间隔（180 秒）
check("只写 n 的规则：隔 150 秒窗口已过期（深合并补回 windowMs）",
  await try4("ses_half", "shell", { command: "echo HALF" }, 150_000), "pass")
delete process.env.LOOP_FUSE_GATES

// ---- 启动自检（2026-12-08）：静默降级要在正文里说一句 ----
// ① 注入块读不到：钩子都挂上了，但正文里必须出现自检那一段，且每会话只说一次
process.env.LOOP_FUSE_CORE_BRIEF = `${ROOT}/no-such-core.md`
cpSync(SRC, `${ROOT}/plugin5.ts`)
const mod5 = await import(pathToFileURL(`${ROOT}/plugin5.ts`).href)
const hooks5 = {}
await mod5.default.setup({
  tool: { hook: async (n, fn) => { hooks5[n] = fn } },
  session: { interrupt: async () => {}, hook: async (n, fn) => { hooks5["session:" + n] = fn } },
})
const ctx5 = hooks5["session:context"]
const first5 = []
ctx5({ sessionID: "ses_self", system: first5 })
check("注入块读不到时正文里说一句",
  first5.some((p) => p.text.includes("自检发现问题") && p.text.includes("核心记忆注入块读不到")), true)
const second5 = []
ctx5({ sessionID: "ses_self", system: second5 })
check("自检结果每会话只说一次", second5.length, 0)

// ② 正文注入通道本身没挂上：没法在正文里说，就在第一次工具调用时拦一次把它抖出来
process.env.LOOP_FUSE_CORE_BRIEF = CORE_BRIEF
cpSync(SRC, `${ROOT}/plugin6.ts`)
const mod6 = await import(pathToFileURL(`${ROOT}/plugin6.ts`).href)
const hooks6 = {}
await mod6.default.setup({
  tool: { hook: async (n, fn) => { hooks6[n] = fn } },
  session: { interrupt: async () => {}, hook: async () => { throw new Error("SDK 改名") } },
})
check("context 钩子注册失败时确实没有 context 钩子", hooks6["session:context"], undefined)
const before6 = hooks6["execute.before"]
const benign = { sessionID: "ses_noctx", tool: "read", input: { filePath: SRC } }
let msg6 = ""
try { await before6(benign) } catch (e) { msg6 = String(e?.message ?? e) }
check("注入通道坏掉时拦一次把问题抖出来", msg6.includes("正文注入通道没挂上"), true)
let again6 = "pass"
try { await before6(benign) } catch (e) { again6 = String(e?.message ?? e) }
check("自检只拦一次，之后照常放行", again6, "pass")

Date.now = realNow
console.log(out.join("\n"))
console.log(`\ninterrupt 触发 ${interrupts.length} 次（应为 0）`)
console.log(bad.length ? `FAILED: ${bad.join(", ")}` : "SELFTEST PASS")
rmSync(ROOT, { recursive: true, force: true })
rmSync(FIX, { recursive: true, force: true })
process.exit(bad.length ? 1 : 0)
