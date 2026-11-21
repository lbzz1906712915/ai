import { Plugin } from "@opencode/plugin"
import { appendFileSync, mkdirSync, readFileSync, statSync, writeFileSync } from "node:fs"
import { createHash } from "node:crypto"

// 执行熔断：只拦"重复循环的客观特征"，不按调用次数拦——
//   同一个调用原样重发、同一处改动反复改、同一文件反复写、同一内容没变还反复读、
//   同一目标看了十几遍仍没任何写入、连续多次既没碰新目标也没写入（stall）、
//   只改临时脚本反复重跑而源文件零改动（scratchChurn）。
// 判定基于滑动时间窗＋内容指纹，不设任务总量上限：任务再长，只要一直在拿到新信息就不拦。
// 2026-11-21 改判据：原来看"本轮调了多少次、有没有写过文件"，长任务里定位阶段必然误伤
// （真实会话 21 次拦截里 20 次是这一条连环触发，30 次就拦，随后每 10 次再拦一次）。
// 现在删掉 toolBurst / stuckOn / exploreOnly 三条"按次数拦"的判据；
// "还没落笔"降为隔 remindAfter.step 次提醒一次，硬拦只认上面那些客观特征。
// 轮次判定不依赖外部钩子：同一会话两次工具调用间隔超过 IDLE_GAP_MS 即视为新一轮。
// 拦下的只是"这一次调用"：错误文案里写明原因，模型据此换方向继续干，不打断整轮。
// 阈值与禁扫清单不写在这里：2026-11-21 起统一从 agents/opencode/gates.json 读，
// 与守护侧 mcp_hub.py 共用同一份规则（那边管 MCP 工具，这边管内置工具）。
// 读不到该文件就用下面的内置默认表，拦截不会因为缺文件而失效。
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
    root: "/Users/mac/AI/",
    denyDirs: [
      ["assets/runtime/", "3.8G 运行时二进制，版本看 assets/runtime/runtime.json"],
      ["Core/state/", "734M 运行状态：日志/缓存/锁/密钥"],
      ["Core/state/env-cache/", "安装包缓存"],
      ["Core/state/api-logs/", "逐接口调用日志"],
      ["Core/state/profiles/", "浏览器 profile"],
      ["Core/state/storages/", "抓取原始数据"],
      ["Core/dl/", "APK 安装包"],
      ["node_modules/", "依赖"],
      ["src-tauri/target/", "5.8G 编译产物"],
      ["practice-back/runtime/", "服务运行日志"],
      ["/.gradle/", "Gradle 缓存"],
      ["/dist/", "构建输出"],
      ["/build/", "编译产物"],
      ["/.venv/", "Python 虚拟环境"],
      ["/.venv314s/", "Python 虚拟环境"],
      ["/__pycache__/", "字节码缓存"],
      ["/.pytest_cache/", "测试缓存"],
      ["/.dbg/", "调试产物"],
      ["Core/h5/_ort/", "onnxruntime 二进制"],
      ["Core/vog/", "OCR 训练/样例数据"],
      ["/.tmp/", "临时产物区"],
    ],
    denyAbs: ["/Users/mac/.local/share/opencode/"],
    allowFiles: ["assets/runtime/runtime.json", "Core/state/env-records.json"],
    denyExt: "\\.(apk|aab|zip|jar|aar|dylib|so|a|task|mmdb|dat|sqlite3|sqlite|db|db-wal|db-shm|log)$",
    safeVerbs: ["tail", "head", "wc", "du", "ls", "stat", "file", "find", "shasum", "sha256sum", "md5", "md5sum"],
    writeVerbs: ["cp", "mv", "rm", "mkdir", "rmdir", "chmod", "chown", "touch", "tee", "ln", "install", "rsync", "git", "launchctl", "adb"],
    sqliteDeny: { enabled: true },
  },
  fuse: {
    // 硬拦只认重复与空转：同一个调用原样重发、同一处反复改、同一文件反复写、
    // 同一份内容没变还反复读、同一目标反复看仍零写入、只改临时脚本源文件零改动、
    // 以及连续多次既没碰新目标也没写入。remindAfter 只做"提醒落笔"，不封顶。
    sameInput: { n: 3, windowMs: 120000 },
    sameEdit: { n: 2, windowMs: 180000 },
    fileWrite: { n: 20, windowMs: 600000 },
    contentRead: { n: 4, windowMs: 300000 },
    sameFocus: { n: 14, windowMs: 3600000 },
    scratchChurn: { n: 8, windowMs: 600000 },
    stall: { n: 25, windowMs: 3600000 },
    remindAfter: { n: 60, step: 60 },
    idleGapMs: 180000,
  },
  dedup: { contentMinBytes: 1500, contentMaxKeys: 400 },
}

function loadGates(): any {
  try {
    const raw = readFileSync(GATES_FILE, "utf8")
    const parsed = JSON.parse(raw)
    if (!parsed || typeof parsed !== "object") throw new Error("不是对象")
    // 分节合并：某节整体缺失时用默认，不要求文件写全
    const merged: any = {}
    for (const key of Object.keys(DEFAULT_GATES)) {
      merged[key] = { ...(DEFAULT_GATES as any)[key], ...(parsed[key] ?? {}) }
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

let GATES = loadGates()
let GATES_MTIME = gatesMtime()

/** 把规则文件的内容灌进各执行点用到的变量；热加载与首启走同一条路 */
function applyGates(g: any): void {
  GATES = g
  // 整表合并而不是逐键取值：规则文件少写一个键时用内置默认补上。
  // 逐键取值的后果是判据读到 undefined → 每次工具调用都在入口抛类型错，
  // 把读/写/执行全锁死（2026-11-21 实测把自己锁住一次，只能让用户手工修）。
  TH = { ...(DEFAULT_GATES as any).fuse, ...(g.fuse ?? {}) }
  DEDUP_MIN_BYTES = g.dedup.contentMinBytes
  DEDUP_MAX_KEYS = g.dedup.contentMaxKeys
  IDLE_GAP_MS = g.fuse.idleGapMs
  AI_ROOT = g.scan.root
  DENY_DIRS = g.scan.denyDirs
  DENY_ABS = g.scan.denyAbs
  ALLOW_FILES = new Set<string>(g.scan.allowFiles)
  DENY_EXT = new RegExp(g.scan.denyExt, "i")
  SAFE_VERB = new RegExp("(^|[\\s;&|(])(" + g.scan.safeVerbs.join("|") + ")(\\s|$)")
  WRITE_VERB = new RegExp("(^|[\\s;&|(])(" + g.scan.writeVerbs.join("|") + ")(\\s|$)")
  SQLITE_DENY = g.scan.sqliteDeny?.enabled !== false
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
  log("gates.reloaded", {
    file: GATES_FILE,
    denyDirs: next.scan.denyDirs.length,
    sqlite: next.scan.sqliteDeny?.enabled !== false,
  })
}

// 由 applyGates() 灌值；声明成 let 是为了热加载能原地更新
let TH: any = {}

// 会话级内容去重：同一份内容（按输出全文哈希）在一个会话里只注入一次。
// 第二次读到完全相同的输出就换成占位说明，避免大文件（开发规范、记忆正文）被反复塞进上下文。
// 只看内容不看工具：read、cat/sed、文档接口同一条判据；文件改过哈希就变，正常重读不受影响。
// 判据是"内容已经出现过"而不是"这个文件读过"，所以分页读、带 offset 读的新内容照样放行。
let DEDUP_MIN_BYTES = 0
let DEDUP_MAX_KEYS = 0

type Seen = { n: number; bytes: number; target: string; tool: string }
const seen = new Map<string, Map<string, Seen>>()

function seenOf(sessionID: string): Map<string, Seen> {
  let m = seen.get(sessionID)
  if (!m) {
    m = new Map()
    seen.set(sessionID, m)
  }
  return m
}

function stubOf(hash: string, s: Seen): string {
  return (
    `[已省略重复内容] 本次会话第 ${s.n} 次读到同样内容` +
    `（${s.bytes}B，sha ${hash}，来自 ${s.tool} ${s.target}），` +
    `已完整出现在上下文里，这里不再重复注入。\n` +
    `确实要看局部，用 offset/limit 或 grep 取那一段（内容不同会照常返回）。`
  )
}

// 同一会话两次工具调用间隔超过这个时长即视为新一轮（用户重新发话了）。
// 不依赖 session 钩子或事件流：实测两者在这个版本上都不总会触发，靠不住。
let IDLE_GAP_MS = 0

type Turn = {
  /** 本轮真正执行了的工具调用次数（被禁扫区拒掉的不算：没执行、没推进） */
  tools: number
  /** 本轮被禁扫区拦下的次数（只做日志，不进 tools 预算） */
  denied: number
  blocks: number
  lastAt: number
  /** 上一次给守护落熔断标记的时刻：同一轮里短时间连环拦截不刷屏，最多每 15 秒一条 */
  lastMarkAt: number
  /** 下次才允许再提醒"还没落笔"的工具调用水位；0 表示用 remindAfter.n */
  exploreLimit: number
  /** 调用指纹 → 最近调用时刻（判"同参数重复"） */
  inputAt: Record<string, number[]>
  /** 文件路径 → 最近 edit/write 时刻 */
  writeAt: Record<string, number[]>
  /** 同一处改动（文件 + oldString 哈希）→ 最近 edit 时刻 */
  editAt: Record<string, number[]>
  /** 全部写操作的时刻：有写入＝有进展，刷屏不判空转 */
  wroteAt: number[]
  /** 文件路径 → 最近 read 时刻 */
  readAt: Record<string, number[]>
  /** 文件路径 → 最近几次读到的内容哈希（判"读了也白读"） */
  readHash: Record<string, string[]>
  /** 临时脚本路径 → 最近改写时刻（与 Session 的拆开：这一轮用得上就直接记） */
  scratchAt: Record<string, number[]>
}

/** 临时脚本（AI/.tmp 下）：自己落的一次性验证脚本，不算"改了产品代码" */
function isScratch(path: string): boolean {
  return /\/\.tmp\//.test(path) || /^~\/AI\/\.tmp\//.test(path) || path === "/Users/mac/AI/.tmp"
}

const turns = new Map<string, Turn>()

// 会话级（不随轮次重置）打转计数：轮次按"两次调用间隔"切分，切分越细，
// 跨轮的同方向打转就越难被累计到阈值。这两条只按会话窗口算。
type Session = {
  /** 连续未产生任何写入的工具调用次数；任何一次 write/edit 清零 */
  dry: number
  /** 关注点（文件路径／命令里的目标）→ 最近调用时刻 */
  focusAt: Record<string, number[]>
  /** 关注点 → 已经读到的最大 offset（分页读到新内容不算反复看同一份材料） */
  progress: Record<string, number>
  /** 本会话已经碰过的关注点：碰到新的就是新信息 */
  seen: Set<string>
  /** 连续多少次调用既没碰到新关注点、也没写入、也没读到新内容 */
  stall: number
  /** 真实源码（非临时脚本）写入的时刻，用来判"只在 .tmp 里来回改" */
  realWriteAt: number[]
  /** 临时脚本路径 → 最近改写时刻 */
  scratchAt: Record<string, number[]>
}
const sessions = new Map<string, Session>()

function sessionOf(sessionID: string): Session {
  let s = sessions.get(sessionID)
  if (!s) {
    s = { dry: 0, focusAt: {}, progress: {}, seen: new Set(), stall: 0, realWriteAt: [], scratchAt: {} }
    sessions.set(sessionID, s)
  }
  return s
}

const WRITE_TOOLS = new Set(["edit", "write", "patch", "multiedit"])

// ---------------------------------------------------------------- 禁扫区
// 2026-11-21 用户反馈：小改动也跑两百多轮，大部分在盲扫不该扫的东西（运行时二进制、
// 运行状态、编译产物、其他会话的会话库）。规则写在文档库里只能靠自觉，这里做成机械拦截：
// 点名的目录不给 read/glob/grep，shell 里只许 tail/head/ls 这类不灌上下文的用法。
// 要放行就给具体文件加上 allowFiles（如版本真相源 runtime.json）。
// 2026-11-21 起清单从 gates.json 读，与守护侧 mcp_hub.py 共用一份；DEFAULT_GATES 是缺文件时的兜底。
// 这些变量由 applyGates() 灌值（首启与热加载同一条路），所以是 let 而非 const。
let AI_ROOT = ""
let DENY_DIRS: Array<[string, string]> = []
let DENY_ABS: string[] = []
let ALLOW_FILES = new Set<string>()
// 二进制/归档/数据库：read 进去只有乱码，要信息就查对应索引或接口
let DENY_EXT = /$^/
// shell 里允许碰禁扫区的用法：只看大小/时间/尾部，不往上下文灌正文；写入类命令也不灌正文
let SAFE_VERB = /$^/
let WRITE_VERB = /$^/
// 直连数据库：sqlite3 命令与内联 sqlite3.connect 一律拒，python3 本身照常
let SQLITE_DENY = true
const SQLITE_CMD = /(^|[\s;&|(])(sqlite3|\.dump|\.schema)(\s|$)|sqlite3\.connect\s*\(/

// 首启灌值。放这里（而不是 loadGates 里），是因为上面那些变量此时才都声明完。
applyGates(loadGates())

function underDeny(path: string): string | null {
  let p = path.replace(/^~/, "/Users/mac")
  if (!p.startsWith("/")) p = AI_ROOT + p.replace(/^\.\//, "")
  const rel = p.startsWith(AI_ROOT) ? p.slice(AI_ROOT.length) : ""
  // 用 "/段/段/" 形式判整段命中：避免 "build" 误伤 "buildx"、"state" 误伤 "stateful"
  const seg = "/" + rel.replace(/\/+$/, "") + "/"
  for (const [dir, why] of DENY_DIRS) {
    const d = dir.replace(/^\/|\/+$/g, "")
    if (!seg.includes("/" + d + "/")) continue
    if (ALLOW_FILES.has(rel)) return null
    if (rel.startsWith("Core/state/") && /\.json$/.test(rel)) return null
    return why
  }
  for (const abs of DENY_ABS) if (p.startsWith(abs)) return "其他会话的会话库/缓存，整表扫会灌爆上下文"
  if (DENY_EXT.test(p)) return "二进制或日志文件，用 tail / 对应索引代替"
  return null
}

function denyReason(tool: string, input: any): string | null {
  // 写入类工具永远放行：禁扫是不让"读"灌上下文，写是推进（临时脚本就落在 .tmp）
  if (WRITE_TOOLS.has(tool)) return null
  const target = targetPath(input)
  if (target) {
    const why = underDeny(target)
    // .tmp 里是自己刚落的临时脚本：点名读单个文件放行，只禁整目录扫
    if (why && !(tool === "read" && /(^|\/)\.tmp\//.test(target.replace(/^~/, "/Users/mac")))) {
      return `${target} 在禁扫区（${why}）`
    }
  }
  if (tool === "glob" || tool === "grep") {
    const scope = typeof input?.path === "string" ? input.path : ""
    if (scope) {
      const why = underDeny(scope)
      if (why) return `${scope} 在禁扫区（${why}）`
    }
  }
  const cmd = typeof input?.command === "string" ? input.command : typeof input?.code === "string" ? "" : ""
  // shell 里碰禁扫区：只拦"灌正文"的读法；.tmp 是 AGENTS.md 要求的脚本落点，
  // 执行自己落的临时脚本不算扫禁扫区（否则"先落盘再跑"的规矩自相矛盾）。
  const SHELL_EXEMPT = new Set(["/.tmp/"])
  if (cmd && !SAFE_VERB.test(cmd) && !WRITE_VERB.test(cmd)) {
    const expanded = cmd.replace(/~(?=\/)/g, "/Users/mac")
    for (const [dir, why] of DENY_DIRS) {
      if (SHELL_EXEMPT.has(dir)) continue
      const hit = dir.startsWith("/") ? expanded.includes(dir) : expanded.includes("/" + dir)
      if (hit) {
        return `命令要碰禁扫区 ${dir}（${why}），只允许 tail/head/ls/du/find 这类只看不灌的用法`
      }
    }
    for (const abs of DENY_ABS) {
      if (expanded.includes(abs)) return "命令要碰其他会话的会话库，禁止整表读取"
    }
    if (/(^|\s)cat\s/.test(cmd)) {
      const hit = cmd.match(/\b[\w./~-]+\.(log|db|sqlite3?|apk|zip)\b/)
      if (hit) return `cat ${hit[0]} 会把整份日志/二进制灌进上下文，改用 tail -n 100`
    }
  }
  // 直连数据库：与守护侧同一条规则（gates.json 的 scan.sqliteDeny）。
  // 会话库/序列库里的信息都有对应接口，直连只会反复重学表结构；python3 本身不禁。
  if (SQLITE_DENY && cmd && SQLITE_CMD.test(cmd)) {
    return "命令在直连 SQLite（sqlite3 / sqlite3.connect）。" +
      "会话正文查 guard_opencode_sessions_list / session_digest，记忆查 guard_search（source=memory），" +
      "行情与分位查对应 /v1/market 接口；确实要临时核对表结构，先问用户"
  }
  return null
}

/**
 * 这次调用"在看什么"。只认得出具体目标（文件路径／命令里的文件名）才算；
 * 认不出来就返回 undefined、不参与 sameFocus / stall 判定——避免把一堆无关的
 * execute/shell 调用都归到工具名下，误判成打转。
 * 作用是把"grep 同一个导出文件 15 次"归到同一个关注点上。
 */
function focusKey(tool: string, input: any): string | undefined {
  const p = targetPath(input)
  if (p) return p
  let cmd = typeof input?.command === "string" ? input.command
    : typeof input?.code === "string" ? input.code
    : typeof input?.pattern === "string" ? input.pattern
    : ""
  // 去掉 "cd xxx &&" 前缀：否则一堆互不相干的命令都会被归到同一个目录，
  // 反而凑出假的"同一目标反复看"。
  cmd = cmd.replace(/^\s*cd\s+[^\s&;|]+\s*(?:&&|;|\|\|)\s*/, "")
  // 先认带扩展名的文件（db/txt/json…），比裸目录更能代表"在看哪份材料"
  const file = cmd.match(/\b[\w.-]+\.(?:txt|json|jsonl|ts|tsx|js|py|md|log|db|sqlite|plist|html|css|yaml|yml|toml|sh)\b/)
  if (file) return file[0]
  const path = cmd.match(/(?:~|\/)[\w./@-]{3,}/)
  return path ? path[0] : undefined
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
    exploreLimit: 0,
    inputAt: {},
    writeAt: {},
    wroteAt: [],
    editAt: {},
    readAt: {},
    readHash: {},
    scratchAt: {},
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

export default Plugin.define({
  id: "loop-fuse",
  async setup(ctx) {
    await ctx.tool.hook("execute.before", async (event) => {
      const e = event as any
      const sessionID = String(e.sessionID ?? "")
      const tool = String(e.tool ?? "")
      const input = e.input
      const now = Date.now()
      // 规则文件改过就重读（只 stat，不比内容），改完不必重启 serve
      refreshGates()
      const t = turnOf(sessionID)

      let reason: string | null = null
      let hint = STOP_HINT

      // 禁扫区：先在入口挡住，别让大目录/二进制/其他会话的库进上下文
      const denied = denyReason(tool, input)
      if (denied) {
        // 被拒的调用不算"本轮调了工具"：它没执行、没进上下文、没推进任务。
        // 计进去会让禁扫区越碰越早触发"只查不写"，等于同一件事被罚两遍。
        t.denied += 1
        log("deny", { sessionID, tool, target: String(targetPath(input) ?? ""), reason: denied })
        throw new Error(
          `[禁扫区] ${denied}。换条路：要改的文件用 guard(op="search") 定位，` +
          `日志用 tail -n 100，版本读 assets/runtime/runtime.json；` +
          `清单与替代做法见 guard(op="search", args={source:"doc", q:"禁扫区"})。` +
          `别为绕过这条限制去找别的路径。`,
        )
      }
      t.tools += 1

      const fp = fingerprint(tool, input)
      const inputTimes = fp ? (t.inputAt[fp] ??= []) : null
      const nInput = inputTimes ? (recent(inputTimes, TH.sameInput.windowMs, now).push(now), inputTimes.length) : 0

      const file = targetPath(input)
      const writable = !!file && ["edit", "write", "patch", "multiedit"].includes(tool)

      // 写：同一文件短窗口内反复改
      let nWrite = 0
      let nSameEdit = 0
      if (writable) {
        const arr = (t.writeAt[file!] ??= [])
        recent(arr, TH.fileWrite.windowMs, now).push(now)
        nWrite = arr.length
        t.wroteAt.push(now)
        // 同一处改动反复动：edit 的 oldString 就是"改哪一段"的指纹
        const oldText = typeof input?.oldString === "string" ? input.oldString : ""
        if (tool === "edit" && oldText) {
          const ek = file! + ":" + createHash("sha1").update(oldText).digest("hex").slice(0, 16)
          const earr = (t.editAt[ek] ??= [])
          recent(earr, TH.sameEdit.windowMs, now).push(now)
          nSameEdit = earr.length
        }
      }

      // 读：同一文件短窗口内反复读，且最近两次内容一样（文件没变还一直看）
      let nRead = 0
      let readSame = false
      if (file && tool === "read") {
        const arr = (t.readAt[file] ??= [])
        recent(arr, TH.contentRead.windowMs, now).push(now)
        nRead = arr.length
        const hs = t.readHash[file] ?? []
        readSame = hs.length >= 2 && hs[hs.length - 1] === hs[hs.length - 2]
      }

      // 会话级：这一次调用到底有没有"拿到新信息"
      const s = sessionOf(sessionID)
      const isRead = tool === "read" && !!file
      const focus = focusKey(tool, input)
      let nFocus = 0
      let newInfo = false
      if (focus) {
        // 分页读在推进：offset 比之前读到的更深，就是在读新内容，不算"反复看同一份材料"
        const offset = typeof input?.offset === "number" ? input.offset : undefined
        const advanced = isRead && offset !== undefined && offset > (s.progress[focus] ?? -1)
        if (!s.seen.has(focus)) {
          s.seen.add(focus)
          newInfo = true // 新文件／新目标就是新信息，定位阶段本来就该如此
        }
        if (advanced) {
          s.progress[focus] = offset
          s.focusAt[focus] = []
          newInfo = true
        } else {
          const farr = (s.focusAt[focus] ??= [])
          recent(farr, TH.sameFocus.windowMs, now).push(now)
          nFocus = farr.length
        }
      }

      // 进展只认"真实源码写入"；只改临时脚本不算——"改一版脚本、跑一次"正是最隐蔽的打转形态
      const realWrite = writable && !isScratch(file!)
      if (realWrite) {
        s.dry = 0
        s.stall = 0
        s.realWriteAt.push(now)
      } else {
        s.dry += 1
        // 只对"认得出在看什么"的调用累计空转：一堆互不相干的命令本来就不是打转
        s.stall = newInfo || !focus ? 0 : s.stall + 1
      }
      let nScratch = 0
      if (writable && isScratch(file!)) {
        const arr = (s.scratchAt[file!] ??= [])
        recent(arr, TH.scratchChurn.windowMs, now).push(now)
        nScratch = arr.length
      }
      const realWroteRecently = recent(s.realWriteAt, TH.scratchChurn.windowMs, now).length > 0

      // 读同一文件但内容每次都变了（日志、生成物、刚被改过）不算白读：
      // 只有最近两次读到的内容一模一样，才把"同一调用重复"当循环。
      const blindRead = isRead && readSame

      if (nSameEdit > TH.sameEdit.n) {
        // 最优先：同一段文字在几分钟里反复改来改去，是最典型的原地打转
        reason = `同一处改动（同文件同 oldString）${TH.sameEdit.windowMs / 60000} 分钟内已改 ${nSameEdit} 次：${file}`
        hint = "这段别再来回改了，用正文说明想改成什么、为什么改不动，等用户裁决。"
      } else if (nScratch > TH.scratchChurn.n && !realWroteRecently) {
        // 最容易漏掉的循环形态：一直改一次性脚本反复重跑，产品源码一个字没动
        reason = `临时脚本 ${TH.scratchChurn.windowMs / 60000} 分钟内已改 ${nScratch} 次，源文件零改动：${file}`
        hint = "别只在临时脚本里打转了：确定结论就直接改产品文件，或把结论交给用户裁决。"
      } else if (nWrite > TH.fileWrite.n) {
        reason = `同一文件 ${TH.fileWrite.windowMs / 60000} 分钟内已改 ${nWrite} 次：${file}`
        hint = "这个文件先别动了，用正文说明改到哪、还差什么、卡在哪，等用户裁决。"
      } else if (nRead > TH.contentRead.n && blindRead) {
        reason = `同一文件 ${TH.contentRead.windowMs / 1000} 秒内已读 ${nRead} 次，内容一直没变：${file}`
        hint = "内容已在上下文里，不要重复读；用现有信息动手或说明卡点。"
      } else if (nInput > TH.sameInput.n && !isRead) {
        reason = `同一调用 ${TH.sameInput.windowMs / 1000} 秒内已重复 ${nInput} 次：${tool} ${JSON.stringify(input).slice(0, 120)}`
        hint = "结果已在上下文里，不要重发同一请求；换参数、换方向，或直接用现有结果作答。"
      } else if (nFocus > TH.sameFocus.n && s.dry >= TH.sameFocus.n) {
        // 跨轮也累计：同一份东西看了十几次、期间一个字节没写，才是原地打转
        reason = `同一目标 ${TH.sameFocus.windowMs / 60000} 分钟内已看 ${nFocus} 次，期间 ${s.dry} 次调用没有任何写入：${focus}`
        hint = "别再翻同一份材料了：把已确认的结论用正文写出来，告诉用户还缺什么，等指示。"
      } else if (s.stall > TH.stall.n) {
        // 兜底：连续很多次既没碰新目标、也没写入，等于一直在同一小块里转圈
        reason = `连续 ${s.stall} 次调用既没碰到新目标也没写入，一直在原地转圈`
        hint = "换方向：要么动手改，要么用正文给出结论和还差什么，等用户裁决。"
      } else if (t.tools > (t.exploreLimit || TH.remindAfter.n) && t.wroteAt.length === 0) {
        // 只查不写：只做"提醒一次"，间隔按 step 递增。
        // 原来每 10 次连环拦，长任务里必然误伤；判"真打转"交给上面几条客观特征。
        reason = `本轮已调工具 ${t.tools} 次，还没落过一次笔`
        hint = "先落一版改动或把结论写出来，再继续查；确实还动不了，就说明卡在哪。"
        t.exploreLimit = t.tools + TH.remindAfter.step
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

    // 内容级去重：同样的输出第二次出现就换占位说明，别再占上下文
    await ctx.tool.hook("execute.after", async (event) => {
      const e = event as any
      if (e.status !== "completed") return
      const res = e.result ?? {}
      const parts: any[] = Array.isArray(res.content) ? res.content : []
      const text = parts
        .filter((p) => p && p.type === "text")
        .map((p) => String(p.text ?? ""))
        .join("\n")
      const raw = text || (typeof res.output === "string" ? res.output : "")
      const sessionID = String(e.sessionID ?? "")
      const tool = String(e.tool ?? "")
      const args = e.input ?? {}
      const hash = createHash("sha1").update(raw).digest("hex").slice(0, 16)

      // 读的内容指纹：判"同一文件反复读但内容没变"用，大小不限（短文件也要认）
      const file = targetPath(args)
      if (file && tool === "read") {
        const t = turnOf(sessionID)
        const hs = (t.readHash[file] ??= [])
        hs.push(hash)
        if (hs.length > 4) hs.splice(0, hs.length - 4)
      }

      const bytes = Buffer.byteLength(raw)
      if (bytes < DEDUP_MIN_BYTES) return

      const target = String(
        args.filePath ?? args.path ?? args.file ?? args.command ?? "",
      ).slice(0, 160)
      const m = seenOf(sessionID)
      const prev = m.get(hash)
      if (prev) {
        prev.n += 1
        const stub = stubOf(hash, prev)
        if (typeof res.output === "string") res.output = stub
        if (parts.length) res.content = [{ type: "text", text: stub }]
        log("dedup", { sessionID, tool, target, bytes, hash, nth: prev.n })
        return
      }
      if (m.size >= DEDUP_MAX_KEYS) {
        const oldest = m.keys().next().value
        if (oldest) m.delete(oldest)
      }
      m.set(hash, { n: 1, bytes, target, tool })
    })
  },
})
