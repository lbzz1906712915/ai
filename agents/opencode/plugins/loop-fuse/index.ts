import { Plugin } from "@opencode/plugin"
import { appendFileSync } from "node:fs"
import { createHash } from "node:crypto"

// 执行熔断：重复调用、同一文件反复改写/读取超过阈值就硬拦；反复被拦就打断整轮。
// 判定只看客观信号（工具名 + 入参全文指纹、文件路径计数），不枚举具体坏行为。
// 轮次判定不依赖外部钩子：同一会话两次工具调用间隔超过 IDLE_GAP_MS 即视为新一轮。
// 调阈值只改 TH；日志落 ~/AI/.tmp/loop-fuse.log。
// 可用环境变量改日志落点（离线自测用），默认仍是 ~/AI/.tmp/loop-fuse.log
const LOG = process.env.LOOP_FUSE_LOG ?? "/Users/mac/AI/.tmp/loop-fuse.log"

const TH = {
  // 完全相同的调用（工具名 + 入参全文哈希）一轮内允许次数
  sameInput: 3,
  // 同一文件一轮内被 edit/write 次数上限
  sameFileWrite: 6,
  // 同一文件一轮内被 read 次数上限
  sameFileRead: 4,
  // 同一工具（不论入参）一轮内调用次数上限，防换参数空转
  sameTool: 40,
  // 一轮内工具调用总数上限
  turnTools: 120,
  // 一轮内被拦几次后直接打断整轮
  blocksBeforeInterrupt: 5,
}

type Hit = { n: number; epoch: number }

// 同一会话两次工具调用间隔超过这个时长即视为新一轮（用户重新发话了）。
// 不依赖 session 钩子或事件流：实测两者在这个版本上都不总会触发，靠不住。
const IDLE_GAP_MS = 3 * 60 * 1000

type Turn = {
  tools: number
  blocks: number
  /** 每发生一次写操作 +1；两次相同调用之间有过写入，就不算原地打转 */
  epoch: number
  lastAt: number
  byTool: Record<string, number>
  byInput: Record<string, Hit>
  byFileWrite: Record<string, number>
  byFileRead: Record<string, Hit>
}

const turns = new Map<string, Turn>()

function log(kind: string, data: unknown) {
  try {
    appendFileSync(LOG, JSON.stringify({ at: new Date().toISOString(), kind, data }) + "\n")
  } catch {}
}

function newTurn(): Turn {
  return {
    tools: 0,
    blocks: 0,
    epoch: 0,
    lastAt: Date.now(),
    byTool: {},
    byInput: {},
    byFileWrite: {},
    byFileRead: {},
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

/** 记一次命中；中间有过写入就把计数重开，避免「跑测试→改→再跑」被误判为循环 */
function bump(map: Record<string, Hit>, key: string, epoch: number): number {
  const prev = map[key]
  if (!prev || prev.epoch !== epoch) {
    map[key] = { n: 1, epoch }
    return 1
  }
  prev.n += 1
  return prev.n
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
      const t = turnOf(sessionID)
      t.tools += 1

      let reason: string | null = null
      let hint = STOP_HINT

      if (t.tools > TH.turnTools) {
        reason = `本轮工具调用已达 ${t.tools} 次`
      } else {
        const nTool = (t.byTool[tool] = (t.byTool[tool] ?? 0) + 1)
        const file = targetPath(input)
        const writable = !!file && ["edit", "write", "patch", "multiedit"].includes(tool)
        const fp = fingerprint(tool, input)

        const nInput = fp ? bump(t.byInput, fp, t.epoch) : 0
        const nWrite = writable ? (t.byFileWrite[file!] = (t.byFileWrite[file!] ?? 0) + 1) : 0
        const nRead = file && tool === "read" ? bump(t.byFileRead, file, t.epoch) : 0

        if (nTool > TH.sameTool) {
          reason = `本轮 ${tool} 已调用 ${nTool} 次`
        } else if (nInput > TH.sameInput) {
          reason = `同一调用已重复 ${nInput} 次：${tool} ${JSON.stringify(input).slice(0, 160)}`
          hint = "结果已在上下文里，不要重发同一请求；换参数、换方向，或直接用现有结果作答。"
        } else if (nWrite > TH.sameFileWrite) {
          reason = `同一文件本轮已改 ${nWrite} 次：${file}`
          hint = "这个文件先别动了，用正文说明改到哪、还差什么、卡在哪，等用户裁决。"
        } else if (nRead > TH.sameFileRead) {
          reason = `同一文件本轮已读 ${nRead} 次：${file}`
          hint = "内容已在上下文里，不要重复读；用现有信息动手或说明卡点。"
        }

        // 写操作推进 epoch：之后相同的读/调用重新计数
        if (writable) t.epoch += 1
      }

      if (!reason) return

      t.blocks += 1
      log("trip", { sessionID, tool, reason, blocks: t.blocks, tools: t.tools })

      // 反复被拦仍不收手：直接打断整轮，不给继续空转的机会
      if (t.blocks >= TH.blocksBeforeInterrupt) {
        log("interrupt", { sessionID, blocks: t.blocks })
        await ctx.session.interrupt({ sessionID }).catch((err: unknown) => log("interrupt.fail", String(err)))
        // 打断后清零：用户重新发话时得能正常干活，不能一上手又撞同一堵墙
        turns.delete(sessionID)
        log("turn.reset", { sessionID, why: "interrupt" })
      }

      throw new Error(`[执行熔断] ${reason}。${hint}`)
    })
  },
})
