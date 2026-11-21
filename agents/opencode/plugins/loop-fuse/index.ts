import { Plugin } from "@opencode/plugin"
import { appendFileSync, mkdirSync, writeFileSync } from "node:fs"
import { createHash } from "node:crypto"

// 执行熔断：按"重复循环的客观特征"拦——短时间内重复同一调用、重复读写同一文件、
// 同一工具短窗口内刷屏且没有任何写入进展、同一份材料反复看却零写入。
// 判定基于滑动时间窗＋内容指纹，不设任务总量上限：任务再长，只要一直在推进就不拦。
// 轮次判定不依赖外部钩子：同一会话两次工具调用间隔超过 IDLE_GAP_MS 即视为新一轮。
// 注意：按轮计数的判据会随轮次清零，所以"跨轮同方向打转"由 stuckOn 走会话级计数兜住。
// 拦下的只是"这一次调用"：错误文案里写明原因，模型据此换方向继续干，不打断整轮。
// 调阈值只改 TH；日志落 ~/AI/.tmp/loop-fuse.log。
const LOG = process.env.LOOP_FUSE_LOG ?? "/Users/mac/AI/.tmp/loop-fuse.log"
// 熔断提示（2026-11-20）：serve 里本插件发不出聊天事件，就在桥能读到的位置落一份
// {at, reason}；桥在下一批事件前消费它，正文里落一条「已熔断」+ 原因。
// 路径与 guard config.STATE_DIR 对齐；自测用 LOOP_FUSE_STATE 改落点。
const MARKER_DIR = process.env.LOOP_FUSE_STATE ?? "/Users/mac/AI/Core/state/loop-fuse"

const TH = {
  // 完全相同的调用（工具名 + 入参全文哈希）：窗口内超过这个次数才算循环
  sameInput: { n: 3, windowMs: 2 * 60 * 1000 },
  // 同一文件被 edit/write：窗口内超过这个次数才算反复改。
  // 2026-11-21 放宽：同一份文件做结构性改造（删实现、改调用点、改文档、改路由）十几处很正常，
  // 按次数拦会把正经推进当打转；改成 10 分钟 20 次，只拦真正的高频刷。
  fileWrite: { n: 20, windowMs: 10 * 60 * 1000 },
  // 原地打转的真正特征：同一处改动（同文件 + 同 oldString）被改来改去。
  // 与文件改了多少次无关，只认"同一段文字反复动"。
  sameEdit: { n: 2, windowMs: 3 * 60 * 1000 },
  // 同一文件被 read：窗口内超过这个次数、且最近两次读到的内容一模一样才算白读
  fileRead: { n: 4, windowMs: 90 * 1000 },
  // 同一工具（不论入参）窗口内刷屏，且这段时间一次写入都没有＝换参数空转
  toolBurst: { n: 45, windowMs: 2 * 60 * 1000 },
  // 盯着一份东西反复看、却一个字节都没写：2026-11-21 实战教训——
  // 排查二进制字符串时连续十几个工具往返都在翻同一个导出文件，每次片段都不同，
  // 于是内容去重、blindRead、sameInput 全不触发；而 toolBurst 按"轮"计数，
  // 间隔一超 IDLE_GAP_MS 就清零，跨轮同方向的打转永远累不到阈值。
  // 所以这条按会话级窗口累加（不受轮次重置影响），只看"同一目标被看几次"＋"期间零写入"。
  // n=12 给正经分页读留余量（一份大文件分十几段读完不拦）；窗口取 60 分钟，
  // 因为判定要"看得够多"，若窗口太短，慢速打转（每几分钟一轮）永远凑不满次数。
  // 注意：必须有 dry 同时成立才拦——真在推进时每次写入都把 dry 清零，读改写循环不会误伤。
  // 只认"同一目标"：读一堆不同文件做调研不触发，只有反复翻同一份材料才算。
  stuckOn: { n: 12, windowMs: 60 * 60 * 1000 },
}

// 会话级内容去重：同一份内容（按输出全文哈希）在一个会话里只注入一次。
// 第二次读到完全相同的输出就换成占位说明，避免大文件（开发规范、记忆正文）被反复塞进上下文。
// 只看内容不看工具：read、cat/sed、文档接口同一条判据；文件改过哈希就变，正常重读不受影响。
// 判据是"内容已经出现过"而不是"这个文件读过"，所以分页读、带 offset 读的新内容照样放行。
const DEDUP_MIN_BYTES = 1500
const DEDUP_MAX_KEYS = 400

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
const IDLE_GAP_MS = 3 * 60 * 1000

type Turn = {
  tools: number
  blocks: number
  lastAt: number
  /** 上一次给守护落熔断标记的时刻：同一轮里短时间连环拦截不刷屏，最多每 15 秒一条 */
  lastMarkAt: number
  /** 工具名 → 最近调用时刻（判"单工具短窗口刷屏"） */
  calledAt: Record<string, number[]>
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
}
const sessions = new Map<string, Session>()

function sessionOf(sessionID: string): Session {
  let s = sessions.get(sessionID)
  if (!s) {
    s = { dry: 0, focusAt: {}, progress: {} }
    sessions.set(sessionID, s)
  }
  return s
}

const WRITE_TOOLS = new Set(["edit", "write", "patch", "multiedit"])

/**
 * 这次调用"在看什么"。只认得出具体目标（文件路径／命令里的文件名）才算；
 * 认不出来就返回 undefined、不参与 stuckOn 判定——避免把一堆无关的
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
    blocks: 0,
    lastAt: Date.now(),
    lastMarkAt: 0,
    calledAt: {},
    inputAt: {},
    writeAt: {},
    wroteAt: [],
    editAt: {},
    readAt: {},
    readHash: {},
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
      const t = turnOf(sessionID)
      t.tools += 1

      let reason: string | null = null
      let hint = STOP_HINT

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
        recent(arr, TH.fileRead.windowMs, now).push(now)
        nRead = arr.length
        const hs = t.readHash[file] ?? []
        readSame = hs.length >= 2 && hs[hs.length - 1] === hs[hs.length - 2]
      }

      // 刷屏：同一工具窗口内高频，且这段时间没有任何写入进展
      const called = (t.calledAt[tool] ??= [])
      recent(called, TH.toolBurst.windowMs, now).push(now)
      const wroteRecently = recent(t.wroteAt, TH.toolBurst.windowMs, now).length > 0

      // 会话级：连续多少次调用没产生写入 + 同一关注点被反复看（不受轮次重置影响）
      const s = sessionOf(sessionID)
      if (WRITE_TOOLS.has(tool)) {
        s.dry = 0
      } else {
        s.dry += 1
      }
      const focus = focusKey(tool, input)
      let nFocus = 0
      if (focus) {
        // 分页读在推进：offset 比之前读到的更深，就是在读新内容，不算"反复看同一份材料"
        const offset = typeof input?.offset === "number" ? input.offset : undefined
        const advanced = tool === "read" && offset !== undefined && offset > (s.progress[focus] ?? -1)
        if (advanced) {
          s.progress[focus] = offset
          s.focusAt[focus] = []
        } else {
          const farr = (s.focusAt[focus] ??= [])
          recent(farr, TH.stuckOn.windowMs, now).push(now)
          nFocus = farr.length
        }
      }

      // 读同一文件但内容每次都变了（日志、生成物、刚被改过）不算白读：
      // 只有最近两次读到的内容一模一样，才把"同一调用重复"当循环。
      const isRead = tool === "read" && !!file
      const blindRead = isRead && readSame

      if (nSameEdit > TH.sameEdit.n) {
        // 最优先：同一段文字在几分钟里反复改来改去，是最典型的原地打转
        reason = `同一处改动（同文件同 oldString）${TH.sameEdit.windowMs / 60000} 分钟内已改 ${nSameEdit} 次：${file}`
        hint = "这段别再来回改了，用正文说明想改成什么、为什么改不动，等用户裁决。"
      } else if (nWrite > TH.fileWrite.n) {
        reason = `同一文件 ${TH.fileWrite.windowMs / 60000} 分钟内已改 ${nWrite} 次：${file}`
        hint = "这个文件先别动了，用正文说明改到哪、还差什么、卡在哪，等用户裁决。"
      } else if (nRead > TH.fileRead.n && blindRead) {
        reason = `同一文件 ${TH.fileRead.windowMs / 1000} 秒内已读 ${nRead} 次，内容一直没变：${file}`
        hint = "内容已在上下文里，不要重复读；用现有信息动手或说明卡点。"
      } else if (nInput > TH.sameInput.n && !isRead) {
        reason = `同一调用 ${TH.sameInput.windowMs / 1000} 秒内已重复 ${nInput} 次：${tool} ${JSON.stringify(input).slice(0, 120)}`
        hint = "结果已在上下文里，不要重发同一请求；换参数、换方向，或直接用现有结果作答。"
      } else if (nFocus > TH.stuckOn.n && s.dry >= TH.stuckOn.n) {
        // 跨轮也累计：同一份东西看了 8 次以上、期间一个字节没写，就是原地打转
        reason = `同一目标 ${TH.stuckOn.windowMs / 60000} 分钟内已看 ${nFocus} 次，期间连续 ${s.dry} 次调用没有任何写入：${focus}`
        hint = "别再翻同一份材料了：把已确认的结论用正文写出来，告诉用户还缺什么，等指示。"
      } else if (called.length >= TH.toolBurst.n && !wroteRecently) {
        reason = `${tool} 在 ${TH.toolBurst.windowMs / 1000} 秒内已调用 ${called.length} 次，且没有任何写入`
        hint = "这像是在原地打转：先停下，把已确认的结论用正文交代清楚，再问下一步做什么。"
      }

      if (!reason) return

      t.blocks += 1
      log("trip", { sessionID, tool, reason, blocks: t.blocks, tools: t.tools })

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
