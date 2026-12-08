import { Plugin } from "@opencode/plugin"
import { appendFileSync, mkdirSync, readdirSync, readFileSync, statSync, unlinkSync, writeFileSync } from "node:fs"
import { dirname } from "node:path"
import { createHash } from "node:crypto"

// 执行熔断：只拦"客观重复"，不按调用次数拦，也不替模型判断"看够了没有"。
// 保留四类判据：
//   同一个调用原样重发、同一处改动反复改、同一文件反复写、只改临时脚本而源文件零改动。
// 2026-11-22 用户定：删掉按次数提醒（remindAfter）、按目标计次（sameFocus）、
// 连续空转计数（stall）、内容去重（同一份内容第二次读就换成占位说明）——
// 那些是在替 AI 判断"该不该再看一遍"，而 AI 自己知道要看什么。
//
// 2026-11-22 又加两条（用户拍板 A+B，针对"一个症状查了 200 轮还不收"）：
//   A 只读长跑提醒：连续 N 次调用没有写入、也没有问用户，就在下一次模型请求里塞一句
//     「你在区分哪两个假设、哪个实验能切开」。只加一行提示，不拦、不结束轮次。
//   B 同一目标反复探：同一文件或同一台设备在窗口内被点名超过 N 次，拦这一次并清零。
//     拦的是"同一份材料换着关键词再翻一遍"，不是"查得太多"——换目标照常放行。
// 与已删的那批的区别：A 不判定"看够了没有"，只要求报判据；B 的判据是同一目标被重复点名，
// 客观可数，且拦一次就清零，不会把任务卡死。
// 判定基于滑动时间窗＋内容指纹，不设任务总量上限：任务再长，只要一直在推进就不拦。
// 轮次判定不依赖外部钩子：同一会话两次工具调用间隔超过 IDLE_GAP_MS 即视为新一轮。
// 拦下的只是"这一次调用"：错误文案里写明原因，模型据此换方向继续干，不打断整轮。
// 阈值从 agents/opencode/gates.json 读，读不到用下面的内置默认表。
// 日志落 ~/AI/.tmp/loop-fuse.log。
const LOG = process.env.LOOP_FUSE_LOG ?? "/Users/mac/AI/.tmp/loop-fuse.log"
// 同一份规则文件的路径。自测用 LOOP_FUSE_GATES 指到临时文件。
const GATES_FILE = process.env.LOOP_FUSE_GATES ?? "/Users/mac/AI/agents/opencode/gates.json"
// 熔断提示（2026-11-20）：serve 里本插件发不出聊天事件，就在桥能读到的位置落一份
// {at, reason}；桥在下一批事件前消费它，正文里落一条「已熔断」+ 原因。
// 路径与 guard config.STATE_DIR 对齐；自测用 LOOP_FUSE_STATE 改落点。
const MARKER_DIR = process.env.LOOP_FUSE_STATE ?? "/Users/mac/AI/Core/state/loop-fuse"

// ---------------------------------------------------------------- 规则文件
// 内置默认 = 规则文件缺失时的兜底，内容与 gates.json 的初版一致。
// 改规则优先改 gates.json；这里只在"文件不存在/解析失败"时生效。
const DEFAULT_GATES = {
  scan: {
    // 扩展名：二进制、归档、数据库、日志、压缩后的第三方产物，整份读进来只有乱码。
    // 少了 o/onnx/wasm/mp4 这些的后果是"strings 一遍二进制"：实测单条 100s。
    denyExt: "\\.(apk|aab|zip|jar|aar|dylib|so|a|o|obj|rlib|rmeta|class|dex|pyc|task|onnx|wasm|tflite|pt|pth|bin|mmdb|dat|sqlite3|sqlite|db|db-wal|db-shm|whl|tar|gz|tgz|xz|7z|iso|dmg|ipa|mp4|mp3|wav|m4a|log|min\\.js)$",
    // 目录：判据是性质，不是体积。禁的是第三方依赖源码、运行时安装包、编译产物与缓存、运行状态；
    // 自己的源码、配置、模型信息、技能、记忆都照常扫。只拦递归"扫"，点名读单个文件放行。
    denyDirs: [
      ["node_modules/", "第三方依赖源码，会随上游更新；要它怎么用去看 package.json 的版本和官方文档"],
      ["bower_components/", "第三方依赖源码"],
      [".venv*/", "Python 虚拟环境里的第三方包源码"],
      ["site-packages/", "Python 第三方包源码"],
      [".cargo/", "Rust 依赖源码缓存"],
      [".rustup/", "Rust 工具链安装包"],
      [".npm/", "npm 缓存"],
      [".pnpm-store/", "pnpm 全局缓存"],
      [".yarn/", "Yarn 缓存"],
      [".m2/", "Maven 依赖缓存"],
      [".gradle/", "Gradle 缓存，含下载的 AAR 与编译中间件"],
      [".cxx/", "NDK 中间产物"],
      ["assets/runtime/", "运行时安装包，版本登记在 assets/runtime/runtime.json"],
      ["Core/dl/", "APK 安装包，版本登记在 Core/dl/versions.json"],
      ["Core/h5/_ort/", "onnxruntime 二进制"],
      ["Core/h5/_mp/", "小程序运行时的第三方产物"],
      ["build/", "编译产物，重跑构建就有"],
      ["dist/", "构建输出"],
      ["out/", "构建输出"],
      ["target/", "编译产物"],
      ["DerivedData/", "Xcode 编译产物"],
      [".cache/", "通用缓存"],
      ["Caches/", "macOS ~/Library/Caches"],
      ["__pycache__/", "字节码缓存"],
      [".pytest_cache/", "测试缓存"],
      [".dbg/", "调试产物"],
      ["Core/state/", "运行状态：日志/缓存/锁/密钥"],
      // 不按目录名一刀切：runtime/ 下混着真源码（practice-back 的 pycore 有 10+ 个 .py）。
      // 判据换成实际内容——只禁其中的运行数据子目录（2026-12-05：35 次 runtime 拒绝里 17 次打的是源码）。
      ["runtime/logs/", "服务运行日志，看末尾用 tail -n 100"],
      ["runtime/data/", "服务运行时数据（sqlite、上传件）"],
      ["runtime/uploads/", "上传件，二进制"],
      ["runtime/cache/", "运行时缓存"],
      ["output/", "逐日重渲染的成品"],
      [".tmp/", "临时产物区"],
      [".git/", "仓库历史，用 git 命令查"],
    ],
    probeDepth: 5,
  },
  fuse: {
    // 硬拦只认客观重复：同一调用原样重发、同一处反复改、同一文件反复写、
    // 只改临时脚本而产品源码零改动。任何一条触发时只拦这一次，拦完把该条计数清零
    //（2026-11-23 用户定）：模型已经拿到熔断原因，继续干时不该被同一条记录反复锁住。
    sameInput: { n: 4, windowMs: 120000 },
    sameEdit: { n: 3, windowMs: 180000 },
    fileWrite: { n: 24, windowMs: 600000 },
    scratchChurn: { n: 12, windowMs: 600000 },
    // A 只读长跑：连续这么多次调用没有写入、也没有问用户，就注入一句提醒（不拦）
    // 2026-12-05 25→50：实测 10 天注入 188 次，等于给每个长活插话
    readOnlyNudge: { n: 50 },
    // B 同一目标反复探：同一份材料（只算源码/配置/文档）在窗口内被点名超过 n 次，拦这一次并清零
    // 2026-12-05 6→15：旧口径把解释器/工具二进制与本机回环端口都算目标，占全部熔断 67%
    // skipBytes：超过单次读取上限的文件必须分几次读，读全它本身就会撞上限，所以不计次。
    // 值与 opencode.json 的 tool_output.max_bytes 保持一致。
    targetProbe: { n: 15, windowMs: 600000, skipBytes: 51200 },
    idleGapMs: 180000,
  },
  shell: {
    requireApi: [
      {
        re: "(^|[\\s;&|(])(\\./)?gradlew?\\s",
        unless: "-Pdebuggable=true",
        why: "构建装机走 POST /v1/android/build；确实要调试包时按工程细则临时传 -Pdebuggable=true",
      },
      {
        re: "(^|[\\s;&|(])git\\s+(add|commit|push|tag)\\b",
        why: "提交推送走 POST /v1/git/sync，不手敲 git add/commit/push/tag",
      },
    ],
  },
}

/**
 * 规则文件与内置默认按节深合并。
 * 浅合并的坑：gates.json 里 fuse.targetProbe 只写 {"n":20} 时，windowMs/skipBytes 会整个丢掉，
 * recent() 拿到 undefined → cut 变 NaN → 数组永不裁剪，计数变成全时段（2026-12-07 查出）。
 */
function mergeSection(base: any, over: any): any {
  if (!over || typeof over !== "object" || Array.isArray(over)) return over ?? base
  const out: any = { ...base }
  for (const k of Object.keys(over)) {
    const b = base?.[k]
    const o = over[k]
    const bothPlain = b && typeof b === "object" && !Array.isArray(b) && o && typeof o === "object" && !Array.isArray(o)
    out[k] = bothPlain ? mergeSection(b, o) : o
  }
  return out
}

function loadGates(): any {
  try {
    const raw = readFileSync(GATES_FILE, "utf8")
    const parsed = JSON.parse(raw)
    if (!parsed || typeof parsed !== "object") throw new Error("不是对象")
    // 分节深合并：某节缺失或只写了一半时用默认补齐，不要求文件写全
    const merged: any = {}
    for (const key of Object.keys(DEFAULT_GATES)) {
      merged[key] = mergeSection((DEFAULT_GATES as any)[key], parsed[key])
    }
    return merged
  } catch (err) {
    // 只在第一次读失败时提醒：规则文件缺失不等于拦截失效，但要让人知道在跑默认值
    if (!(globalThis as any).__loopFuseGatesWarn) {
      ;(globalThis as any).__loopFuseGatesWarn = true
      try {
        appendFileSync(
          LOG,
          JSON.stringify({
            at: new Date().toISOString(),
            kind: "gates.fallback",
            data: { file: GATES_FILE, error: String(err) },
          }) + "\n",
        )
      } catch {}
    }
    return DEFAULT_GATES
  }
}

// 热加载：进程常驻，改 gates.json 后不该为了生效而重启 serve（重启会打断进行中的轮次）。
// 判据只用 mtime（每轮工具调用查一次 stat，纳秒级成本），变了才重读。
// 重读失败时**保留上一份可用规则**，不回落默认：否则改错一个逗号就把拦截悄悄换回出厂值。
const gatesMtime = (): number => {
  try {
    return statSync(GATES_FILE).mtimeMs || 0
  } catch {
    return 0
  }
}

let GATES_MTIME = gatesMtime()

/** 把规则文件的内容灌进各执行点用到的变量；热加载与首启走同一条路 */
function applyGates(g: any): void {
  // 整表深合并而不是逐键取值：规则文件少写一个键时用内置默认补上。
  // 逐键取值的后果是判据读到 undefined → 每次工具调用都在入口抛类型错，
  // 把读/写/执行全锁死（2026-11-21 实测把自己锁住一次，只能让用户手工修）。
  TH = mergeSection((DEFAULT_GATES as any).fuse, g.fuse ?? {})
  IDLE_GAP_MS = TH.idleGapMs ?? (DEFAULT_GATES as any).fuse.idleGapMs
  DENY_EXT = new RegExp(g.scan?.denyExt ?? DEFAULT_GATES.scan.denyExt, "i")
  DENY_DIRS = g.scan?.denyDirs ?? DEFAULT_GATES.scan.denyDirs
  PROBE_DEPTH = g.scan?.probeDepth ?? DEFAULT_GATES.scan.probeDepth
  SCAN_ROOT = g.scan?.root ?? "/Users/mac/AI/"
  // 坏正则不能把插件带崩：单条编译失败就跳过这一条，其余照常生效
  REQUIRE_API = []
  for (const item of g.shell?.requireApi ?? DEFAULT_GATES.shell.requireApi) {
    try {
      REQUIRE_API.push({ re: new RegExp(item.re), unless: item.unless, why: item.why })
    } catch (err) {
      log("shell.rule.invalid", { re: item.re, error: String(err) })
    }
  }
}

/** 每次工具调用前调一次：文件改过就重读，没改就直接返回 */
function refreshGates(): void {
  const m = gatesMtime()
  if (!m || m === GATES_MTIME) return
  const next = loadGates()
  // loadGates 读坏了会回 DEFAULT_GATES；热加载时那种"静默降级"比不生效更危险，宁可保留旧值
  if (next === DEFAULT_GATES) {
    log("gates.reload.failed", { file: GATES_FILE })
    return
  }
  GATES_MTIME = m
  applyGates(next)
  log("gates.reloaded", { file: GATES_FILE })
}

// 由 applyGates() 灌值；声明成 let 是为了热加载能原地更新
let TH: any = {}

// 同一会话两次工具调用间隔超过这个时长即视为新一轮（用户重新发话了）。
// 不依赖 session 钩子或事件流：实测两者在这个版本上都不总会触发，靠不住。
let IDLE_GAP_MS = 0

type Turn = {
  /** 本轮真正执行了的工具调用次数（被扩展名闸拒掉的不算：没执行、没推进） */
  tools: number
  /** 本轮被扩展名闸拦下的次数（只做日志） */
  denied: number
  blocks: number
  lastAt: number
  /** 上一次给守护落熔断标记的时刻：同一轮里短时间连环拦截不刷屏，最多每 15 秒一条 */
  lastMarkAt: number
  /** 调用指纹 → 最近调用时刻（判"同参数重复"） */
  inputAt: Record<string, number[]>
  /** 文件路径 → 最近 edit/write 时刻 */
  writeAt: Record<string, number[]>
  /** 同一处改动（文件 + oldString 哈希）→ 最近 edit 时刻 */
  editAt: Record<string, number[]>
  /** 临时脚本路径 → 最近改写时刻（与 Session 的拆开：这一轮用得上就直接记） */
  scratchAt: Record<string, number[]>
  /** 连续"只读"调用数：没有写入、也没有问用户（A 用它判长跑，写入或提问就清零） */
  drift: number
  /** 上一次提醒时的 drift 值：只在又涨了一整档（n）时再提醒一次，不刷屏 */
  lastNudgeDrift: number
  /** 同一目标（文件路径 / 设备串）→ 最近被点名的时刻（B 用） */
  targetAt: Record<string, number[]>
}

/** 临时脚本（AI/.tmp 下）：自己落的一次性验证脚本，不算"改了产品代码" */
function isScratch(path: string): boolean {
  return /\/\.tmp\//.test(path) || /^~\/AI\/\.tmp\//.test(path) || path === "/Users/mac/AI/.tmp"
}

const turns = new Map<string, Turn>()

// 会话级（不随轮次重置）：只留"只在 .tmp 里打转"需要的两份记录。
type Session = {
  /** 真实源码（非临时脚本）写入的时刻，用来判"只在 .tmp 里来回改" */
  realWriteAt: number[]
  /** 临时脚本路径 → 最近改写时刻 */
  scratchAt: Record<string, number[]>
  /** 已把完整拒绝理由给过的（工具 + 原因）指纹：同一会话同一原因只说一次 */
  denySeen: Set<string>
  /** 最近一次被用到时刻：状态淘汰用 */
  lastAt: number
}
const sessions = new Map<string, Session>()

// 长驻 serve 下三个 Map 会按会话数线性增长（实测无淘汰）。超过这个时长的会话直接丢弃。
const STATE_TTL = 30 * 60_000
const DENY_SEEN_MAX = 200
let lastSweepAt = 0

/** 每分钟最多扫一遍：清掉久未活动的会话状态 */
function sweep(now: number): void {
  if (now - lastSweepAt < 60_000) return
  lastSweepAt = now
  for (const [sid, t] of turns) if (now - t.lastAt > STATE_TTL) turns.delete(sid)
  for (const [sid, s] of sessions) if (now - s.lastAt > STATE_TTL) sessions.delete(sid)
  for (const sid of nudges.keys()) if (!turns.has(sid)) nudges.delete(sid)
}

function sessionOf(sessionID: string): Session {
  const now = Date.now()
  sweep(now)
  let s = sessions.get(sessionID)
  if (!s) {
    s = { realWriteAt: [], scratchAt: {}, denySeen: new Set(), lastAt: now }
    sessions.set(sessionID, s)
  }
  s.lastAt = now
  // 拒绝指纹无界增长：超上限就整体清空（下一条拒绝重新给完整理由，代价只是多几十字符）
  if (s.denySeen.size > DENY_SEEN_MAX) s.denySeen.clear()
  return s
}

const WRITE_TOOLS = new Set(["edit", "write", "patch", "multiedit"])

// 问用户的工具：出现一次就算"有交代"，A 的只读连击清零（没有它，长跑计数会把"问过用户"也算成漂移）
const ASK_TOOLS = new Set(["question", "ask"])

/** A 的提醒文案：不判定"看够了没有"，只要求报判据 */
function nudgeText(n: number): string {
  return (
    `[只读长跑] 已连续 ${n} 次工具调用没有落盘、也没有问用户。` +
    `继续之前先在回复里答两句：现在在区分哪两个假设？哪个实验能一次切开？` +
    `同一份材料不要换关键词再翻一遍，一次把要的取全；答不出就停下来问用户。`
  )
}

/** 待注入的提醒：sessionID → 当时的只读连击数。由 session 的 context 钩子塞进下一次模型请求后消费掉 */
const nudges = new Map<string, number>()

// B 的目标：文件路径与设备串。只认真实存在的文件（正则里的字符、URL 自然落空），
// 设备串（ip:port）就是"同一台机器"，换成别的目标照常放行。
const DEVICE_RE = /\b\d{1,3}(?:\.\d{1,3}){3}:\d{1,5}\b/g
const PATH_RE = /(?:^|[\s"'=(<>|;,])((?:~|\/)[\w.@+\-/]*)/g

// 只有源码/配置/文档算"同一份材料"。
// 解释器与工具（python3.14、adb、node、uv）每次都被当成"同一个目标"，跑十个不同脚本就撞上限，
// 实测这类误判占全部熔断的一半以上（2026-12-05 统计）。没有源码后缀的一律不计。
const SOURCE_EXT = /\.(py|pyi|ts|tsx|js|jsx|mjs|cjs|kt|kts|java|swift|m|mm|h|c|cc|cpp|rs|go|rb|php|lua|sh|bash|zsh|html|htm|css|scss|less|vue|svelte|json|json5|toml|yaml|yml|ini|cfg|conf|md|mdx|txt|xml|gradle|properties)$/i

/** 本机回环不是"另一台设备"：网关 127.0.0.1:8888 会被反复点名，计进目标只会误伤 */
function isLoopback(ip: string): boolean {
  return ip.startsWith("127.") || ip === "0.0.0.0" || ip === "::1" || ip === "[::1]"
}

/** 这一次调用点名了哪些"同一份材料"；写操作不参与（写有自己的判据） */
function targetsOf(input: any): string[] {
  const out = new Set<string>()
  // 超过单次读取上限的文件，读全它必须分几次点名同一个文件。这种"重复"是读取上限造成的，
  // 不是换着关键词乱翻（10 天日志：253 次 probe 熔断里 131 次的目标就是这种大文件）。
  const skipBytes = TH.targetProbe?.skipBytes ?? 51200
  const add = (p: string): void => {
    const abs = absOf(p)
    if (!abs) return
    if (!SOURCE_EXT.test(abs)) return
    if (underDenyDirs(abs)) return
    let st
    try {
      st = statSync(abs)
    } catch {
      return
    }
    if (!st.isFile()) return
    if (st.size > skipBytes) return
    out.add("file:" + abs)
  }
  const explicit = targetPath(input)
  if (explicit) add(explicit)
  const body = typeof input?.command === "string" ? input.command : ""
  if (body) {
    for (const m of body.matchAll(PATH_RE)) add(m[1])
    for (const m of body.matchAll(DEVICE_RE)) {
      if (isLoopback(m[0].split(":")[0])) continue
      out.add("dev:" + m[0])
    }
  }
  return [...out]
}

// ---------------------------------------------------------------- 扩展名闸 + 目录闸
// 扩展名（2026-11-22）：二进制/归档/数据库/日志整份读只有乱码，一律拒。
// 这些文件里的信息都有对应接口：日志用 tail -n 100，版本读 assets/runtime/runtime.json，
// 会话正文走 opencode.session.digest，行情走 market.query。
let DENY_EXT = new RegExp(DEFAULT_GATES.scan.denyExt, "i")

// 目录闸：判据是目录的性质，不是体积。
// 禁扫的是"没价值"的四类：第三方依赖源码（随上游版本变，要信息看文档）、
// 运行时安装包（二进制）、编译产物与缓存（重跑就有）、运行状态（日志/库/上传件）。
// 自己的源码、配置、模型信息、技能、记忆都照常扫。
// 只拦"递归扫"——glob、grep、以及命令里对整目录做 find/ls -R/rg 这类；点名读其中某个文件放行，
// 因为"具体哪个文件"是已知的，不会灌上下文。清单在 gates.json 的 scan.denyDirs，.ignore 是它的镜像。
let DENY_DIRS: Array<[string, string]> = []
// 往下探几层找禁扫目录：Project/fangcun/desktop/src-tauri/target 在第 5 层
let PROBE_DEPTH = 5
let SCAN_ROOT = "/Users/mac/AI/"

// 命令入口闸（2026-12-03）：接口已经能完整替代的动作，不许再在 shell 里手敲。
// 只放"平台封装能完整替代"的两类（构建装机、提交推送）；真机调试这类没有接口替代的不拦。
// 规则在 gates.json 的 shell.requireApi：re 命中即拒，unless 是允许的临时例外。
let REQUIRE_API: Array<{ re: RegExp; unless?: string; why: string }> = []

/** 各种写法归一成绝对路径；认不出（含变量）就返回 null */
function absOf(path: string, cwd = SCAN_ROOT): string | null {
  if (!path) return null
  let p = path.trim().replace(/^["']|["']$/g, "")
  if (/\$|\*|\?|\[/.test(p)) return null
  if (p === "~") p = "/Users/mac"
  else if (p.startsWith("~/")) p = "/Users/mac/" + p.slice(2)
  if (!p.startsWith("/")) p = cwd.replace(/\/+$/, "") + "/" + p
  p = p.replace(/\/{2,}/g, "/").replace(/(^|\/)\.\//g, "$1").replace(/\/\.$/, "")
  return p.replace(/\/+$/, "") || "/"
}

/** path 落在 dir 之内或就是 dir */
function inside(path: string, dir: string): boolean {
  const d = dir.replace(/\/+$/, "")
  return path === d || path.startsWith(d + "/")
}

/**
 * 不按禁扫目录拦的目录：.tmp 是自己落一次性脚本的地方，规则本来就要求「脚本先落 .tmp 再跑」，
 * 在它里面递归扫是正常动作（实测 28 次误拦）。整仓盲扫仍由其余禁扫目录兜住。
 */
const EXEMPT_DIRS = new Set([".tmp"])

/**
 * .ignore 是不是把禁扫目录全兜住了（2026-12-07）。
 *
 * 为什么需要：opencode 的 grep/glob 底层是 ripgrep，默认认 .ignore；shell 里的 rg/fd 也一样。
 * 实测（对照试验：同一棵树下 node_modules 里的文件搜不到、源码里的搜得到）它们确实跳过禁扫目录，
 * 而非禁扫树只有约 2000 个文件、0.87GB——从仓库根搜是秒回，不是当初「6 次跑满 120s」那种情况。
 * 所以只要 .ignore 完整覆盖 denyDirs，grep/glob/rg/fd 从宽根搜就是安全的，不该再拦。
 * 覆盖不全（有人改了 gates.json 忘了同步 .ignore）时退回原来的拦法，兜底不丢。
 *
 * 自测用 LOOP_FUSE_IGNORE 指到临时文件。
 */
function ignoreFile(): string {
  return process.env.LOOP_FUSE_IGNORE ?? SCAN_ROOT.replace(/\/+$/, "") + "/.ignore"
}

const IGNORE_TTL = 30_000
let ignoreCache: { path: string; at: number; covers: boolean } | null = null

function ignoreCoversDenyDirs(): boolean {
  const path = ignoreFile()
  const now = Date.now()
  if (ignoreCache && ignoreCache.path === path && now - ignoreCache.at < IGNORE_TTL) return ignoreCache.covers
  let covers = false
  try {
    const lines = new Set(
      readFileSync(path, "utf8")
        .split("\n")
        .map((l) => l.trim())
        .filter((l) => l && !l.startsWith("#")),
    )
    covers = DENY_DIRS.every(([dir]) => lines.has(dir.replace(/^\/+/, "")))
  } catch {
    covers = false
  }
  ignoreCache = { path, at: now, covers }
  return covers
}

/** 这些命令自己认 .ignore：宽根对它们不是问题 */
const IGNORE_AWARE = /^(rg|fd)$/

/** path 落在豁免目录里（含它自己）：这类目录既不判禁扫，也不往下探 */
function underExempt(path: string): boolean {
  const seg = path + "/"
  for (const d of EXEMPT_DIRS) if (seg.includes("/" + d + "/")) return true
  return false
}

/** 命中禁扫目录则返回原因。按段匹配，所以 `.gradle/` 也能拦住仓库外的 ~/.gradle */
function underDenyDirs(path: string, cwd = SCAN_ROOT): string | null {
  const abs = absOf(path, cwd)
  if (!abs) return null
  const seg = abs + "/"
  for (const [dir, why] of DENY_DIRS) {
    const d = dir.replace(/^\/|\/+$/g, "")
    if (EXEMPT_DIRS.has(d)) continue
    // 允许清单里写通配（`.venv*`）：venv 目录常带版本号，一个个列会漏
    if (d.includes("*")) {
      const re = new RegExp("/" + d.split("/").map((x) => x.replace(/[.+^${}()|[\]\\]/g, "\\$&").replace(/\*/g, "[^/]*")).join("/") + "/")
      if (re.test(seg)) return why
    } else if (seg.includes("/" + d + "/")) return why
  }
  return null
}

/** 小而常见的缓存目录不单独拦：它们就在源码目录里躺着，拦了会让正常位置也搜不了 */
const LIGHT = new Set(["__pycache__", ".pytest_cache", ".dbg", ".idea", ".vscode"])

/**
 * 从 root 往下扫，会钻进哪些禁扫目录：返回真正命中的相对路径（如 `desktop/src-tauri/target`）。
 * 判据是目录性质（DENY_DIRS），不是体积——所以 Project/ 里的 App 源码照常能扫，
 * 只有它下面的 target / build / node_modules 这类才会被点名。
 * 探测到命中即停，不会深入 target 里面，所以再大的树也只是一次浅层 readdir。
 *
 * 带短 TTL 缓存：根给到 ~/Library、/Users/mac、Project 时是整片扇出，
 * 每次工具调用重走一遍（实测一条拒绝文案因此长达 6 万字符）不值得。
 * 代价是新出现的构建目录最多 30 秒后才被认出来。
 */
const DENY_UNDER_TTL = 30_000
const DENY_UNDER_MAX = 200
const denyUnderCache = new Map<string, { at: number; hits: string[] }>()

function denyUnder(root: string, cwd = SCAN_ROOT): string[] {
  const abs = absOf(root, cwd)
  if (!abs) return []
  if (underExempt(abs)) return []
  const now = Date.now()
  const cached = denyUnderCache.get(abs)
  if (cached && now - cached.at < DENY_UNDER_TTL) return cached.hits
  const hits = new Set<string>()
  const walk = (dir: string, depth: number): void => {
    if (depth > PROBE_DEPTH) return
    let children: string[] = []
    try {
      children = readdirSync(dir, { withFileTypes: true }).filter((e) => e.isDirectory()).map((e) => e.name)
    } catch {
      return
    }
    for (const name of children) {
      // 小缓存目录就在源码旁边躺着，扫一下也只看名字，不值得拦
      if (LIGHT.has(name)) continue
      const child = dir + "/" + name
      // 豁免目录（.tmp）既不记命中也不往下走：里面是自己落的脚本，不是禁扫那四类
      if (underExempt(child)) continue
      // 命中禁扫目录：记下真实路径，不再往里走
      if (underDenyDirs(child, dir)) {
        hits.add(child.slice(abs.length + 1))
        continue
      }
      walk(child, depth + 1)
    }
  }
  walk(abs, 1)
  const out = [...hits]
  denyUnderCache.set(abs, { at: now, hits: out })
  // Map 按插入序：超上限就淘汰最老的一批，避免长驻 serve 下无限增长
  while (denyUnderCache.size > DENY_UNDER_MAX) {
    const oldest = denyUnderCache.keys().next().value
    if (oldest === undefined) break
    denyUnderCache.delete(oldest)
  }
  return out
}

/** 根是不是宽到一次扫会钻进禁扫目录：宽就返回提示，是具体子目录则返回 null */
function scanRootBlock(root: string, cwd = SCAN_ROOT): string | null {
  return tooWide(root, cwd, "glob")
}

/** 放过某个直接子目录的写法：find 和 grep 的选项不同，给错了等于没给 */
function excludeHint(verb: string, name: string): string {
  return /^find$/.test(verb) ? `-not -path "*/${name}/*"` : `--exclude-dir=${name}`
}

/** 拒绝文案里最多列几条命中路径：整片扇出时（~/Library、Project）逐条列出来单条能到 6 万字符 */
const MAX_LISTED = 5

/**
 * root 是不是宽到一次扫会整棵走一遍。
 * verb 只影响提示里给的排除写法（find 不吃 --exclude-dir）。
 * need 由调用方传入时直接复用，避免同一棵根在一次调用里被走两遍。
 */
function tooWide(
  root: string,
  cwd: string,
  verb: string,
  excluded?: Set<string>,
  need: string[] = denyUnder(root, cwd),
): string | null {
  const abs = absOf(root, cwd) ?? root
  if (!need.length) return null
  // 命中路径的任意一段被排掉，就算这棵已经排干净了
  const left = need.filter((p) => !(excluded && p.split("/").some((seg) => isExcluded(seg, excluded))))
  if (!left.length) return null
  if (abs === SCAN_ROOT.replace(/\/+$/, "")) {
    return `没有给具体子目录，等于全仓盲扫（会扫进 .git、assets/runtime、**/target、**/build）。先定位到具体子目录再搜`
  }
  const shown = left.slice(0, MAX_LISTED)
  const more = left.length - shown.length
  const names = [...new Set(shown.map((p) => p.split("/").pop() ?? p))]
  return `${root} 往下会扫进 ${shown.join(" / ")}${more > 0 ? ` 等另外 ${more} 处` : ""}，` +
    `都是禁扫的第三方源码/构建产物/运行时/运行状态。` +
    `要么往下定位到具体子目录，要么加 ${names.map((n) => excludeHint(verb, n)).join(" ")} 排掉`
}

/** 按 && || ; | 切开命令，但不切引号里的（grep -E "a|b" 是一个 pattern，不是管道） */
function splitCmds(cmd: string): Array<{ seg: string; sep: string }> {
  const out: Array<{ seg: string; sep: string }> = []
  let buf = ""
  let quote = ""
  let sep = ""
  for (let i = 0; i < cmd.length; i++) {
    const c = cmd[i]
    if (quote) {
      buf += c
      if (c === quote && cmd[i - 1] !== "\\") quote = ""
      continue
    }
    if (c === '"' || c === "'") {
      quote = c
      buf += c
      continue
    }
    const two = cmd.slice(i, i + 2)
    if (two === "&&" || two === "||") {
      out.push({ seg: buf, sep })
      buf = ""
      sep = two
      i++
      continue
    }
    if (c === ";" || c === "|") {
      out.push({ seg: buf, sep })
      buf = ""
      sep = c
      continue
    }
    buf += c
  }
  out.push({ seg: buf, sep })
  return out
}

/** 命令里显式排掉的目录名（--exclude-dir=X / -not -path "*X*" / -prune） */
function excludedNames(cmd: string): Set<string> {
  const out = new Set<string>()
  for (const m of cmd.matchAll(/--exclude-dir[= ]\s*["']?([^"'\s]+)/g)) out.add(m[1].replace(/\/+$/, ""))
  // find 的写法：-not -path "*/.venv*" / -not -path "*/node_modules/*"
  for (const m of cmd.matchAll(/-not\s+-path\s+["']?([^"'\s]+)["']?/g)) {
    const seg = m[1].split("/").filter((x) => x && x !== "*" && x !== "**")
    for (const s of seg) out.add(s)
  }
  return out
}

/** 这个目录名是不是已经被命令里的排除条件排掉了（支持 .venv* 这种通配） */
function isExcluded(name: string, excluded: Set<string>): boolean {
  if (excluded.has(name)) return true
  for (const e of excluded) {
    if (!e.includes("*")) continue
    const re = new RegExp("^" + e.replace(/[.+^${}()|[\]\\]/g, "\\$&").replace(/\*/g, ".*") + "$")
    if (re.test(name)) return true
  }
  return false
}

/** 单横线但吃值的 find 选项（-path 这种末位不是 efmABC，按名字判） */
const VALUE_SHORT = new Set([
  "-path", "-ipath", "-wholename", "-iwholename", "-lname", "-ilname",
  "-maxdepth", "-mindepth", "-mtime", "-mmin", "-atime", "-amin", "-ctime", "-cmin",
  "-size", "-perm", "-regex", "-iregex", "-user", "-group", "-newer", "-inum",
  "-printf", "-fls", "-fprint", "-fprintf", "-samefile", "-used", "-links",
])

/** 这个选项是否要吃下一个 token 当值。短选项按末位字母判，`-rn` 这种簇不需要值 */
function needsValue(tok: string): boolean {
  if (!tok.startsWith("-")) return false
  if (tok.includes("=")) return false
  if (tok.startsWith("--")) {
    return /^--(exclude|exclude-dir|include|glob|iglob|type|name|path|-path|maxdepth|mindepth|regexp|file|after|before|size|mtime|perm)$/.test(tok)
  }
  if (VALUE_SHORT.has(tok)) return true
  return /[efmABC]$/.test(tok) // grep -e/-f/-m/-A/-B/-C
}

/** 这个 token 指向的是已存在的普通文件：grep 它不算递归扫目录 */function isNamedFile(tok: string, cwd: string): boolean {
  const abs = absOf(tok, cwd)
  if (!abs) return false
  try {
    return statSync(abs).isFile()
  } catch {
    return false
  }
}

/** 相对式 token 是否真是 cwd 下的目录（`grep foo answer_result` 里的 answer_result 未必是目录） */
function isDirAt(tok: string, cwd: string): boolean {
  const abs = absOf(tok, cwd)
  if (!abs) return false
  try {
    return statSync(abs).isDirectory()
  } catch {
    return false
  }
}

// 首启灌值。放这里（而不是 loadGates 里），是因为上面那些变量此时才都声明完。
applyGates(loadGates())

/** 行数/字节上限：与 opencode.json 的 tool_output 上限对齐 */
const WHOLE_LINES_CAP = 2000
const WHOLE_BYTES_CAP = 51200

/**
 * 整份灌文件的读法：cat/less/more、head/tail 不给上限、sed 全量打印、python 里 open()。
 * 判据只有一条——目标是二进制/归档/数据库/日志（DENY_EXT）。给了上限且不超限的照常放行，
 * 所以 `tail -n 100 x.log` 一直是合法写法。
 */
function wholeFileRead(cmd: string): string | null {
  for (const piece of splitCmds(cmd)) {
    const toks = piece.seg.trim().split(/\s+/).map((s) => s.replace(/^['"]|['"]$/g, ""))
    const vi = toks.findIndex((t) => /^(cat|head|tail|less|more|awk|sed)$/.test(t))
    if (vi < 0) continue
    const verb = toks[vi]
    const rest = toks.slice(vi + 1)
    let file = ""
    let lines: number | null = null
    let bytes: number | null = null
    let sedAll = false
    for (let i = 0; i < rest.length; i++) {
      const t = rest[i]
      if (t.startsWith("-")) {
        const inline = t.match(/^-([nc])(\d+)$/)
        if (inline) {
          if (inline[1] === "n") lines = Number(inline[2])
          else bytes = Number(inline[2])
          continue
        }
        if ((t === "-n" || t === "-c") && rest[i + 1] && /^\d+$/.test(rest[i + 1])) {
          if (t === "-n") lines = Number(rest[i + 1])
          else bytes = Number(rest[i + 1])
          i += 1
        }
        continue
      }
      if (verb === "sed" && (/(^|,)\$p$/.test(t) || t === "p")) {
        sedAll = true
        continue
      }
      if (!file && DENY_EXT.test(t.replace(/^~/, "/Users/mac"))) file = t
    }
    if (!file) continue
    if (verb === "cat" || verb === "less" || verb === "more") {
      return `${verb} ${file} 会把整份日志/二进制灌进上下文，改用 tail -n 100`
    }
    if (verb === "sed") {
      if (sedAll) return `sed 全量打印 ${file} 等于整份灌进上下文，改用 tail -n 100`
      continue
    }
    const limit = bytes ?? lines
    const cap = bytes !== null ? WHOLE_BYTES_CAP : WHOLE_LINES_CAP
    if (limit === null || limit > cap) {
      return `${verb} ${file} 不给上限（或超过 ${cap} ${bytes !== null ? "字节" : "行"}）会把整份日志/二进制灌进上下文，改用 tail -n 100`
    }
  }
  if (/\bpython[\d.]*\b/.test(cmd) && /\bopen\s*\(/.test(cmd)) {
    const f = cmd.match(/open\s*\(\s*["']([^"']+)["']/)?.[1] ?? ""
    if (f && DENY_EXT.test(f.replace(/^~/, "/Users/mac"))) {
      return `python 里 open ${f} 读整份日志/二进制，改用 tail -n 100`
    }
  }
  return null
}

function denyReason(tool: string, input: any): string | null {
  // 写入类工具永远放行：写是推进，产物落哪儿由用户决定
  if (WRITE_TOOLS.has(tool)) return null
  const target = targetPath(input)
  if (target && DENY_EXT.test(target.replace(/^~/, "/Users/mac"))) {
    return `${target} 是二进制/归档/数据库/日志，整份读进来只有乱码`
  }
  // 目录闸只拦"扫"：glob/grep 的 path 是搜索根。
  // read 点名某个文件放行——文件名是已知的，不会因为目录属性改变结果。
  if (tool === "glob" || tool === "grep") {
    const scope = typeof input?.path === "string" ? input.path : ""
    if (!scope) {
      // 不给根 = 从 cwd（仓库根）搜。认 .ignore 的工具这样做又快又安全，放行
      if (ignoreCoversDenyDirs()) return null
      return `没有给搜索根目录，等于全仓盲扫（会扫进 node_modules、assets/runtime、.git）。先想清楚在哪个子目录，再带 path 搜`
    }
    if (DENY_EXT.test(scope)) {
      return `${scope} 按后缀就是二进制/归档/数据库/日志，搜进来只有乱码`
    }
    // 点名的是 .tmp 里自己刚落的那个文件：放行（规则要求脚本先落 .tmp 再跑）
    if (!isNamedFile(scope, SCAN_ROOT)) {
      const dir = underDenyDirs(scope)
      if (dir) return `${scope} 在禁扫目录（${dir}），别扫这里；要什么文件直接点名读`
      // 宽根对认 .ignore 的工具不是问题（见 ignoreCoversDenyDirs），只拦 .ignore 兜不住的情况
      if (!ignoreCoversDenyDirs()) {
        const heavy = scanRootBlock(scope)
        if (heavy) return heavy
      }
    }
  }
  // shell：命令里把禁扫目录当搜索根（rg/grep -r/find/tree/fd/ls -R）就拦；
  // tail/head/stat/ls/du 这类只看大小与末尾的用法不拦，点名读其中某个已知文件也不算扫。
  const cmd = typeof input?.command === "string" ? input.command : ""
  if (cmd) {
    // 接口能完整替代的动作不在 shell 里手敲（构建装机、提交推送）
    for (const rule of REQUIRE_API) {
      if (rule.unless && cmd.includes(rule.unless)) continue
      if (rule.re.test(cmd)) return rule.why
    }
    // 整份灌文件的读法：cat/less/more、head/tail 不给上限、sed 全量打印、python 里 open()。
    // 只按"目标是二进制/归档/数据库/日志"判；给了行数或字节上限且不超限的照常放行。
    const whole = wholeFileRead(cmd)
    if (whole) return whole
    // 把二进制当文本挖：strings/xxd/hexdump/objdump 打运行时或模型文件，实测单条 100s
    const dump = cmd.match(/\b(strings|xxd|hexdump|objdump|otool|nm|binwalk)\b\s+(?:"([^"]+)"|'([^']+)'|([^\s|;&<>]+))/)
    if (dump) {
      const f = dump[2] ?? dump[3] ?? dump[4] ?? ""
      if (f && (DENY_EXT.test(f) || underDenyDirs(f))) {
        return `${dump[1]} ${f} 是在二进制里挖字符串，既慢又只有乱码；要它的行为就去读源码或文档`
      }
    }
    // 递归扫：先取命令的工作目录，再逐条看搜索根
    let cwd = SCAN_ROOT
    for (const m of cmd.matchAll(/(?:^|[;&|]\s*|\s)cd\s+("[^"]+"|'[^']+'|[^\s;&|]+)/g)) {
      const next = absOf(m[1], cwd)
      if (next) cwd = next
    }
    const excluded = excludedNames(cmd)
    // 按命令分隔切开，逐段判：一段里可以既 cd 又 grep。
    // 分隔符要一起取出来：`… | grep -E x` 是读标准输入，不是扫目录。
    const pieces = splitCmds(cmd)
    for (let pi = 0; pi < pieces.length; pi++) {
      const seg = pieces[pi].seg.trim()
      const fedByPipe = pieces[pi].sep === "|"
      const scanAt = seg.search(/(^|\s)(rg|ag|ack|grep|find|tree|fd)\s|(^|\s)ls\s+-\w*R/)
      if (scanAt < 0) continue
      const sub = seg.slice(scanAt).trim()
      const verb = sub.match(/^(\S+)/)?.[1] ?? ""
      const toks = sub.split(/\s+/).slice(1).map((s) => s.replace(/^['"]|['"]$/g, ""))
      // 该命令自己的 cd 已经算进 cwd 了；这里只看搜索根
      const roots: string[] = []
      let namedFiles = 0
      // grep/rg/ag/ack/fd 的第一个非选项是匹配式，不是根。在这里点名跳过，
      // 不能事后再 roots.shift()：前面的 token 已被过滤掉，shift 会把真根吃掉。
      let patternSeen = false
      const grepLike = /^(grep|rg|ag|ack|fd)$/.test(verb)
      // 只看命令自身的参数：管道后半段的 `2>/dev/null`、`:`、正则里的 `Series\b` 都不是根。
      // 之前把它们当路径，297 条拦截里 172 条是这么来的（2026-12-05 统计）。
      for (let i = 0; i < toks.length; i++) {
        const tok = toks[i]
        if (!tok || tok.startsWith("-")) continue
        // 重定向（2>/dev/null、>out、&>x）与 shell 标点都不是路径。
        // 注意别把 `.` 排除掉：`grep -rn x .` 就是要认出来的宽根
        if (/^(?:\d*[<>]|&>|&>>)/.test(tok) || /^[:;|&()]+$/.test(tok)) continue
        // 上一个 token 是"要吃值"的选项：这是它的值（-name / -path / -e），不是搜索根
        if (needsValue(toks[i - 1] ?? "")) {
          // grep -e <pattern> / --regexp=<pattern>：匹配式已经给过了
          if (/^--regexp/.test(toks[i - 1]) || toks[i - 1] === "-e") patternSeen = true
          continue
        }
        if (grepLike && !patternSeen) {
          patternSeen = true
          continue
        }
        if (/[*?[{]/.test(tok)) continue // 通配式，不是根
        // 带正则元字符（\b \| ^ $ ( )）的是匹配式，不是路径
        if (/[\\|^$()]/.test(tok)) continue
        // 点名的已存在文件：grep 它不算递归扫目录（禁扫目录里的已知文件也一样）
        if (isNamedFile(tok, cwd)) {
          namedFiles++
          continue
        }
        // 不带路径分隔符、也不以 / ~ . 开头的词：只有当它确实是 cwd 下存在的目录时才算搜索根，
        // 否则是匹配式/普通参数。之前 `grep -n foo answer_result` 会把参数当路径，
        // 再拼到运行时目录下，于是判成"递归扫禁扫目录"（2026-12-05 统计 172 条）。
        if (!/[/~]/.test(tok) && !/^\./.test(tok)) {
          if (!isDirAt(tok, cwd)) continue
        }
        roots.push(tok)
      }
      // 没有搜索根：要么是管道读标准输入，要么点名的是具体文件——都不是递归扫。
      // grep 不带 -r 且已经给过匹配式，就是读标准输入，不是扫目录。
      const recursiveFlag = toks.some((t) => /^-[a-zA-Z]*[rR]/.test(t) || t === "--recursive" || t === "--dereference-recursive")
      if (!roots.length && /^(grep|rg|ag|ack)$/.test(verb)) {
        if (namedFiles > 0 || fedByPipe) continue
        if (patternSeen && !recursiveFlag) continue
      }
      const realRoots = roots.length ? roots : ["."]
      for (const r of realRoots) {
        const why = underDenyDirs(r, cwd)
        if (why) return `命令要递归扫禁扫目录 ${r}（${why}）；要已知文件直接点名读，别扫整棵`
      }
      // 一次命令多个根时取最宽的那个判「太宽」：有具体子目录在，就说明它知道该搜哪儿。
      // 找到第一个就停：旧写法对所有根都算一遍再 find，同一棵大树被走两遍。
      // rg/fd 自己认 .ignore：宽根对它们不是问题，跳过这层判（根落在禁扫目录里仍按上面拦）。
      if (IGNORE_AWARE.test(verb) && ignoreCoversDenyDirs()) continue
      let wide: { r: string; need: string[] } | null = null
      for (const r of realRoots) {
        const need = denyUnder(r, cwd)
        if (need.length) {
          wide = { r, need }
          break
        }
      }
      if (wide) {
        const block = tooWide(wide.r, cwd, verb, excluded, wide.need)
        if (block) return block
      }
    }
  }
  return null
}

function log(kind: string, data: unknown) {
  try {
    appendFileSync(LOG, JSON.stringify({ at: new Date().toISOString(), kind, data }) + "\n")
  } catch {}
}

/** 熔断时落标记：{at, reason}。守护读一次即删，过期（1 分钟）不认，只在当轮正文里补一行提示。 */
function markFuse(sessionID: string, reason: string) {
  try {
    mkdirSync(MARKER_DIR, { recursive: true })
    writeFileSync(
      `${MARKER_DIR}/${sessionID}.json`,
      JSON.stringify({ at: Date.now(), reason }),
    )
    // 守护只消费它当前轮询到的会话，其余标记会一直躺着（实测留了 11-22、11-27 的旧文件）。
    // 顺手清掉超过 10 分钟的：写都写了，多一次 readdir 不值什么。
    const cutoff = Date.now() - 10 * 60_000
    for (const name of readdirSync(MARKER_DIR)) {
      if (!name.endsWith(".json") || name === `${sessionID}.json`) continue
      const f = `${MARKER_DIR}/${name}`
      try {
        if (statSync(f).mtimeMs < cutoff) unlinkSync(f)
      } catch {}
    }
  } catch (err) {
    log("marker.fail", { sessionID, error: String(err) })
  }
}

function newTurn(): Turn {
  return {
    tools: 0,
    denied: 0,
    blocks: 0,
    lastAt: Date.now(),
    lastMarkAt: 0,
    inputAt: {},
    writeAt: {},
    editAt: {},
    scratchAt: {},
    drift: 0,
    lastNudgeDrift: -1_000_000,
    targetAt: {},
  }
}

/** 取该会话当前轮次；距上次工具调用超过 IDLE_GAP_MS 就自动开新一轮 */
function turnOf(sessionID: string): Turn {
  const now = Date.now()
  const prev = turns.get(sessionID)
  if (!prev) {
    const t = newTurn()
    turns.set(sessionID, t)
    return t
  }
  if (now - prev.lastAt > IDLE_GAP_MS) {
    const t = newTurn()
    turns.set(sessionID, t)
    log("turn.reset", { sessionID, why: "gap", gapMs: now - prev.lastAt })
    return t
  }
  prev.lastAt = now
  return prev
}

/** 只留窗口内的时刻，顺带压掉老记录（计数器不会无限长） */
function recent(arr: number[], windowMs: number, now: number): number[] {
  const cut = now - windowMs
  let i = 0
  while (i < arr.length && arr[i] < cut) i += 1
  if (i) arr.splice(0, i)
  return arr
}

function targetPath(input: any): string | undefined {
  if (!input || typeof input !== "object") return undefined
  const p = input.filePath ?? input.path ?? input.file ?? input.filepath
  return typeof p === "string" ? p : undefined
}

function fingerprint(tool: string, input: any): string {
  // 全文哈希：同模板批量任务（只差序号/时间）不会碰撞，避免误熔断
  const body = JSON.stringify(input ?? {})
  if (!body || body === "{}") return ""
  return tool + ":" + createHash("sha1").update(body).digest("hex").slice(0, 16)
}

const STOP_HINT = "停止调工具，改用正文向用户交代：已做了什么、结论是什么、卡在哪一步、下一步需要什么。"

// ---- 核心记忆注入（2026-12-08）----
// 守护把 layer=core 的记忆写成一份注入块（路由句 + 主张标题，不含正文）。
// 每个会话第一次请求时带上一次，之后不再重复：漏读硬口径的事故靠这个堵，
// 而不是指望模型每次都记得去检索。读不到就静默跳过，不影响会话。
const CORE_BRIEF_FILE = process.env.LOOP_FUSE_CORE_BRIEF ?? "/Users/mac/AI/Core/state/memory-core.md"
const coreInjected = new Set<string>()

function coreBriefText(): string {
  try {
    return readFileSync(CORE_BRIEF_FILE, "utf8").trim()
  } catch {
    return ""
  }
}

// ---- 启动自检（2026-12-08）----
// 钩子注册失败、注入块读不到，以前都只记一行日志：保护全丢了也看不出来。
// 这里把问题攒成清单，每个会话第一次请求时在正文里说一句——静默降级比故障更难查。
const selfProblems: string[] = []
const selfReported = new Set<string>()
const noContextWarned = new Set<string>()
let contextHookMissing = false

function addProblem(line: string): void {
  if (selfProblems.includes(line)) return
  selfProblems.push(line)
  log("selfcheck.problem", { problem: line })
}

function selfReport(sessionID: string, system: any): void {
  if (!selfProblems.length || selfReported.has(sessionID) || !Array.isArray(system)) return
  selfReported.add(sessionID)
  system.push({
    type: "text",
    text: "loop-fuse 自检发现问题（保护不全，请把这一段告诉用户）：\n" +
      selfProblems.map((p) => "- " + p).join("\n"),
  })
  log("selfcheck.reported", { sessionID, problems: selfProblems.length })
}

// ---- 记忆真实命中旁路（2026-12-08）----
// 守护按「最近还有没有人真用到」点名退役候选，而 AI 主力是 grep/read 直读 knowledge/，
// 不走守护的检索接口。这里把命中的篇名记成 jsonl 流水，守护 audit 时读走并折叠。
// 只记录：不拦、不抛、不进上下文；认不出就什么都不做。
const MEMORY_ROOT = "/Users/mac/AI/knowledge/"
const MEMORY_USAGE = (process.env.LOOP_FUSE_MEMORY_USAGE ?? "/Users/mac/AI/Core/state/memory-usage.jsonl")
const MEMORY_HIT = /knowledge\/([A-Za-z0-9][\w.-]*\.md)/g

function noteMemoryUse(tool: string, input: any, output: any): void {
  const names = new Set<string>()
  const p = targetPath(input)
  if (p && p.includes("/knowledge/") && p.endsWith(".md")) {
    const abs = absOf(p)
    if (abs && abs.startsWith(MEMORY_ROOT)) names.add(abs.slice(MEMORY_ROOT.length))
  }
  // grep/rg 的命中文件只在输出里：把输出里出现的 knowledge 路径全捡出来
  const text = typeof output === "string" ? output : output ? JSON.stringify(output) : ""
  if (text && text.includes("/knowledge/")) {
    for (const m of text.matchAll(MEMORY_HIT)) names.add(m[1])
  }
  if (!names.size) return
  const at = new Date().toISOString().slice(0, 10)
  const lines = [...names].map((file) => JSON.stringify({ file, at, tool })).join("\n") + "\n"
  try {
    mkdirSync(dirname(MEMORY_USAGE), { recursive: true })
    appendFileSync(MEMORY_USAGE, lines)
  } catch (err) {
    log("memory.use.write.fail", { error: String(err) })
  }
}

export default Plugin.define({
  id: "loop-fuse",
  async setup(ctx) {
    // 工具钩子是唯一的执行点：注册失败（SDK 改名等）时保护会全丢，
    // 所以单独兜住并记一条日志，别让插件整体加载失败后静默裸奔。
    try {
      await ctx.tool.hook("execute.before", async (event) => {
      const e = event as any
      const sessionID = String(e.sessionID ?? "")
      const tool = String(e.tool ?? "")
      const input = e.input
      const now = Date.now()
      // 正文注入通道没挂上时没法在正文里说：这一条通道本身坏了，只能在这里拦一次把它抖出来
      if (contextHookMissing && !noContextWarned.has(sessionID)) {
        noContextWarned.add(sessionID)
        throw new Error(
          "[loop-fuse 自检] 正文注入通道没挂上（session.context）：核心记忆与只读提醒投不进去，" +
            "入口闸与熔断仍在。请按文件名读 knowledge/ 里的硬口径，并把这一句告诉用户。",
        )
      }
      // 规则文件改过就重读（只 stat，不比内容），改完不必重启 serve
      refreshGates()
      const t = turnOf(sessionID)

      let reason: string | null = null
      let hint = STOP_HINT

      // 入口闸：扩展名（二进制/归档/日志）与禁扫目录，先在入口挡住，别让整棵灌进上下文
      const denied = denyReason(tool, input)
      if (denied) {
        // 被拒的调用不算"本轮调了工具"：它没执行、没进上下文、没推进任务。
        t.denied += 1
        log("deny", { sessionID, tool, target: String(targetPath(input) ?? ""), reason: denied })
        // 同一会话同一条拒绝只说一次完整版（10 天日志：39 万字符拒绝文案要随每次请求重发，
        // 其中 45% 是每条都附的固定尾注；同一会话同一原因重复最多 328 次，说第二遍也是白说）
        const key = tool + "|" + denied
        const seen = sessionOf(sessionID).denySeen
        if (seen.has(key)) {
          throw new Error(`[入口闸] 同一个拦法又来了：${denied.slice(0, 60)}。理由见上一条，别再重试同一处。`)
        }
        seen.add(key)
        throw new Error(`[入口闸] ${denied}。要点：点名读文件，搜索先定位子目录，日志用 tail -n 100。`)
      }
      t.tools += 1

      // A/B 的共同底座：有写入或问过用户＝有交代，连击清零；否则累加
      if (WRITE_TOOLS.has(tool) || ASK_TOOLS.has(tool)) t.drift = 0
      else t.drift += 1

      // B：这次调用点名了哪些同一目标、各被点名几次。
      // 兜底用内置默认表：旧代码写死 {n:6}，规则文件缺这一节时会退回已废弃的严格阈值
      const thTarget = TH.targetProbe ?? (DEFAULT_GATES as any).fuse.targetProbe
      let probeKey: string | null = null
      let nProbe = 0
      // 写过的文件再读是核对改得对不对，不算「换关键词反复翻」：写一次就把该目标的计数清零，
      // 所以「改 → 读 → 改 → 读」的编辑循环不会攒到上限；只有一直只读、不落盘才会被拦。
      if (WRITE_TOOLS.has(tool)) {
        const written = targetPath(input)
        const abs = written ? absOf(written) : null
        if (abs) {
          const key = "file:" + abs
          if (t.targetAt[key]?.length) {
            t.targetAt[key] = []
          }
        }
      } else {
        for (const key of targetsOf(input)) {
          const arr = (t.targetAt[key] ??= [])
          recent(arr, thTarget.windowMs, now).push(now)
          if (arr.length > nProbe) {
            nProbe = arr.length
            probeKey = key
          }
        }
      }

      const fp = fingerprint(tool, input)
      const inputTimes = fp ? (t.inputAt[fp] ??= []) : null
      const nInput = inputTimes ? (recent(inputTimes, TH.sameInput.windowMs, now).push(now), inputTimes.length) : 0

      const file = targetPath(input)
      const writable = !!file && WRITE_TOOLS.has(tool)

      // 写：同一文件短窗口内反复改
      let nWrite = 0
      let nSameEdit = 0
      let editKey: string | null = null
      if (writable) {
        const arr = (t.writeAt[file!] ??= [])
        recent(arr, TH.fileWrite.windowMs, now).push(now)
        nWrite = arr.length
        // 同一处改动反复动：edit 的 oldString 就是"改哪一段"的指纹
        const oldText = typeof input?.oldString === "string" ? input.oldString : ""
        if (tool === "edit" && oldText) {
          const ek = file! + ":" + createHash("sha1").update(oldText).digest("hex").slice(0, 16)
          editKey = ek
          const earr = (t.editAt[ek] ??= [])
          recent(earr, TH.sameEdit.windowMs, now).push(now)
          nSameEdit = earr.length
        }
      }

      // 只在临时脚本里打转：同一份 .tmp 脚本反复改，期间产品源码一个字没动
      const s = sessionOf(sessionID)
      let nScratch = 0
      if (writable && isScratch(file!)) {
        const arr = (s.scratchAt[file!] ??= [])
        recent(arr, TH.scratchChurn.windowMs, now).push(now)
        nScratch = arr.length
      }
      if (writable && !isScratch(file!)) s.realWriteAt.push(now)
      const realWroteRecently = recent(s.realWriteAt, TH.scratchChurn.windowMs, now).length > 0

      // 这一轮被哪条规则拦下：拦完把那条计数清零（模型已经拿到原因，不该被同一条记录反复锁住）
      let tripped: "sameEdit" | "scratch" | "fileWrite" | "sameInput" | "probe" | null = null

      if (nSameEdit > TH.sameEdit.n) {
        // 最优先：同一段文字在几分钟里反复改来改去，是最典型的原地打转
        tripped = "sameEdit"
        reason = `同一处改动（同文件同 oldString）${TH.sameEdit.windowMs / 60000} 分钟内已改 ${nSameEdit} 次：${file}`
        hint = "这段别再来回改了，用正文说明想改成什么、为什么改不动，等用户裁决。"
      } else if (nScratch > TH.scratchChurn.n && !realWroteRecently) {
        // 最容易漏掉的循环形态：一直改一次性脚本反复重跑，产品源码一个字没动
        tripped = "scratch"
        reason = `临时脚本 ${TH.scratchChurn.windowMs / 60000} 分钟内已改 ${nScratch} 次，源文件零改动：${file}`
        hint = "别只在临时脚本里打转了：确定结论就直接改产品文件，或把结论交给用户裁决。"
      } else if (nWrite > TH.fileWrite.n) {
        tripped = "fileWrite"
        reason = `同一文件 ${TH.fileWrite.windowMs / 60000} 分钟内已改 ${nWrite} 次：${file}`
        hint = "这个文件先别动了，用正文说明改到哪、还差什么、卡在哪，等用户裁决。"
      } else if (nInput > TH.sameInput.n) {
        tripped = "sameInput"
        reason = `同一调用 ${TH.sameInput.windowMs / 1000} 秒内已重复 ${nInput} 次：${tool} ${JSON.stringify(input).slice(0, 120)}`
        hint = "结果已在上下文里，不要重发同一请求；换参数、换方向，或直接用现有结果作答。"
      } else if (nProbe > thTarget.n) {
        // B：同一份材料换着关键词再翻一遍
        tripped = "probe"
        reason = `同一目标 ${thTarget.windowMs / 60000} 分钟内已探测 ${nProbe} 次：${probeKey}`
        hint = "这份材料别再换关键词翻了：把要的片段一次取全（先落个脚本再跑一段），或换成能一次切开假设的实验。"
      }

      // 拦一次就清零：熔断信息这一下已经交给模型，继续干时不该被同一条记录在窗口里一直锁着
      //（用户 2026-11-23 定：触发熔断即续跑计数归零）
      if (tripped === "sameEdit" && editKey) t.editAt[editKey] = []
      if (tripped === "scratch" && file) s.scratchAt[file] = []
      if (tripped === "fileWrite" && file) t.writeAt[file] = []
      if (tripped === "sameInput" && fp) t.inputAt[fp] = []
      if (tripped === "probe" && probeKey) t.targetAt[probeKey] = []

      // A：只读长跑不拦，只攒一句提示，由 session 的 context 钩子在下一次模型请求里注入。
      // 每次涨满一整档才提醒一次（25、50、75…），不会每调一次工具就刷一行。
      const nudgeAt = TH.readOnlyNudge?.n ?? 25
      if (t.drift >= nudgeAt && t.drift - t.lastNudgeDrift >= nudgeAt) {
        t.lastNudgeDrift = t.drift
        nudges.set(sessionID, t.drift)
        log("nudge", { sessionID, drift: t.drift, tools: t.tools, blocks: t.blocks })
      }

      if (!reason) return

      t.blocks += 1
      log("trip", { sessionID, tool, reason, blocks: t.blocks, tools: t.tools, denied: t.denied })

      // 只拦这一次调用：错误文案带原因交给模型，它在同一轮里换方向接着干。
      // 另落一份标记给守护，让正文里补一行「已熔断」——拦了哪一次、为什么，用户看得见。
      if (now - t.lastMarkAt >= 15_000) {
        markFuse(sessionID, reason)
        t.lastMarkAt = now
      }

      throw new Error(`[执行熔断] ${reason}。${hint}`)
      })
    } catch (err) {
      log("tool.hook.fail", { error: String(err) })
      addProblem(`扫描闸与熔断没挂上（tool.execute.before）：${String(err).slice(0, 120)}；本次会话没有入口闸与熔断保护`)
    }

    // A 的投递口：模型每次请求前，把攒下的那句提醒塞进 system，用一次就丢。
    // 提醒只是提醒，注册失败不该影响熔断本身，所以单独兜住并记日志。
    try {
      await ctx.session.hook("context", (event: any) => {
        const sid = String(event?.sessionID ?? "")
        const sys = event?.system
        // 核心记忆：每个会话只注入一次。system 不是数组就下次再试（投递口没开）
        if (!coreInjected.has(sid) && Array.isArray(sys)) {
          coreInjected.add(sid)
          const text = coreBriefText()
          if (text) {
            sys.push({ type: "text", text })
            log("core.delivered", { sessionID: sid, chars: text.length, systemParts: sys.length })
          } else {
            addProblem(`核心记忆注入块读不到（${CORE_BRIEF_FILE}）：硬口径没注入，按文件名去 knowledge/ 读`)
          }
        }
        // 自检结果先于提醒投递：保护不全这件事比「你在区分哪两个假设」更该先说
        selfReport(sid, sys)
        const n = nudges.get(sid)
        if (!n) return
        nudges.delete(sid)
        // 只要 system 不是数组就当作投递失败，并留着这条提醒下次再投（否则会静默丢一句话）
        if (!Array.isArray(sys)) {
          nudges.set(sid, n)
          log("nudge.skipped", { sessionID: sid, drift: n, systemType: typeof sys })
          return
        }
        sys.push({ type: "text", text: nudgeText(n) })
        log("nudge.delivered", { sessionID: sid, drift: n, systemParts: sys.length })
      })
    } catch (err) {
      log("nudge.hook.fail", { error: String(err) })
      contextHookMissing = true
      addProblem(`正文注入通道没挂上（session.context）：${String(err).slice(0, 120)}；核心记忆与只读提醒投不进去`)
    }

    // 记忆真实命中旁路（2026-12-08）：只记录，不拦、不抛、不进上下文。
    // 为什么需要：AI 主力检索是 grep/read 直读 knowledge/，不走守护接口；
    // 守护要按「这篇最近还有没有人真用到」点名退役候选，只记接口的话这份数据几乎全空。
    // 落 jsonl 流水，守护 audit 时读走并折叠。
    try {
      await ctx.tool.hook("execute.after", async (event: any) => {
        try {
          noteMemoryUse(String(event?.tool ?? ""), event?.input, event?.output)
        } catch (err) {
          log("memory.use.fail", { error: String(err) })
        }
      })
    } catch (err) {
      log("memory.use.hook.fail", { error: String(err) })
      addProblem(`记忆命中记录没挂上（tool.execute.after）：${String(err).slice(0, 120)}；退役判据会缺这份命中数据`)
    }
  },
})
