"""OpenCode 会话自动提炼（每天 03:00）。

分工与已退役的 pi_distill 一致：守护只做机械动作，判断题交给模型——
开一个专用 OpenCode 会话、把待提炼会话的正文随提示词交给它、等它收尾、
核对台账，然后把"已经提炼完的会话"删掉。判断"哪些内容值得长期记忆"的规则
固定在技能正文（opencode-session-distill），提示词里给一份等价兜底，
免得专用会话拿不到技能时整轮空转。

一轮的完整动作：
1. 列会话（guard/opencode_sessions：v1+v2 双布局），排除正在运行的；
2. 与台账对齐：已有台账条目的会话上一班就提炼完了，不再重复提炼——
   但按本轮约定要删（历史上提炼过没删掉的，在这里一起收尾）；
3. 没有台账条目的会话：清单（不含正文）交给专用会话，正文由模型自己用
   `GET /v1/opencode/session/digest`（本机回环，sessionId 必填）按 sessionId 逐条读
   （2026-11-08 用户定案：不内嵌正文，上一班 8 条会话全文塞一条提示词把上下文撑爆、一条台账没落），
   模型逐条判断、写记忆（guard(op="memory.write") 自带查重 → 写文件 → verify → README 登记）、
   逐条落台账（`POST /v1/archive/ledger`，无产出会话也要条目）；
   删除不做——删除由守护核对台账后统一执行，避免模型越权删错；
4. 等专用会话收尾（serve 事件 session.idle / session.error，超时主动打断）；
5. 对照台账：本轮有台账条目的会话 = 提炼成功 → 删；没有 = 失败/未核对 →
   保留原文，等下一班（宁少勿删）；
6. 删掉专用会话本身（一次性工作台，不留）。

删除分两条路（guard/opencode_sessions.delete_session）：
v2 会话走 serve 的 DELETE /api/session/:id；v1 会话 serve 看不见，直写 SQLite。
"""
import queue
import time

from . import archive, bridge, config, memory, opencode_sessions as osessions

# 一次收尾允许的最长等待：一轮可能要提炼好几条会话、还要写记忆和台账，
# 给 40 分钟；超时视为本轮失败（保留原文等下一班），并主动打断那轮。
TURN_TIMEOUT = 2400
_WAIT_INTERVAL = 2.0          # 等待事件之间的轮询间隔

_PROMPT_HEAD = (
    '治理性任务：把下面 {count} 条 OpenCode 历史会话提炼成长期记忆。'
    '先调 skill 工具加载技能 opencode-session-distill 并严格照它执行；'
    '加载不到该技能时，按本条消息里给的流程做（两者等价）。\n\n'
    '本条消息只做提炼与落账，**不要自己删除任何会话**：删除由守护在台账核对后统一执行。\n\n'
    '正文不在本条消息里：逐条取 `curl "{base}/v1/opencode/session/digest?sessionId=<id>&maxMessages=500"`'
    ' 自己读；注意 `/v1/archive/digest` 读的是另一套归档存储，对 OpenCode 会话一律 NOT_FOUND，不要用它；'
    '读不到正文的会话不落台账、不判 0，在收尾汇报里点名，等守护下一班重试。\n\n'
)

_SKILL_FALLBACK = """提炼口径（技能正文读不到时照这个执行，与技能等价）：
- 边界：准入五类——用户的选择偏好、行为习惯、自己归纳的知识、拍板红线与禁令、
  用户提出或拍板过的方案取舍（自己设计的底座/中间层/过渡方案、选过又弃用的方案、
  弃用理由、现在实际走哪条链路）。第五条只收用户的决定，AI 自己试出来又自己换掉的不写；
  弃掉的方案也要记，正文注明「已弃用 + 现在的链路」，别只记现行方案。
  禁入九类，命中任一不写、判不准按禁入算：开发经验与踩坑；代码/文档/接口能查到的事实；
  过程与状态；环境快照（端口/IP/令牌/密钥）；一次性结论（单次实验、当天行情）；AI 自己的推断与建议；
  评价与情绪；命令脚本等可再生成内容；框架语言等公共常识。
- 每条会话先假定"没有长期价值"，主动找反证；一条复用场景都举不出就记 0 条。
- 事实限量：每条会话 0-3 条原子事实，默认 0 条，宁少勿凑，禁止为凑数改写。
- 写记忆用 guard(op="memory.write")（查重与校验都内置：与现有记忆实质重复会直接报错并点出那几篇，
  自己这篇不算），要另换口径就 grep ~/AI/knowledge/ 找同类读一遍（检索接口已不进 MCP）；
  对命中判：无关／重复／细化／冲突。重复就 upsert 原文件，不新建近重复。
- 冲突不问用户：用户更晚的明确表态 > 有实测证据 > 条件更具体 > 新的；
  胜者 upsert 原文件并在 Why 写「改判：原 X 被 Y 取代（依据）」，旧结论不另存；
  判不出胜负（同源同精度或都只是推断）就两边标 status: disputed、related 互指、描述写明争议点。
- 落笔的事实单独成文件放 ~/AI/knowledge/，frontmatter 齐备
  （name/description/type/scope/created/updated），正文含 **Why:** 与 **How to apply:**；
  写完在记忆根 README.md 登记一行。
- 台账每条会话都要落一条（有产出和判 0 都要）：`POST /v1/archive/ledger`（body {sessionId}），
  sessionId 逐字用清单里的 ledgerKey；只记「处理过」，不写产出了哪些文件。
- 删除不属于本轮：verify 全过也不删会话，台账落完就收班。
- 禁止把密码、令牌、Cookie、私钥写进记忆。

待处理会话清单（{count} 条，每行一个台账键；正文用
`GET /v1/opencode/session/digest?sessionId=…` 按台账键去掉 opencode- 前缀还原的会话 id 自行去读）如下。
"""

_FREE_PROMPT = (
    '\n\n最后用一句话汇报：提炼了哪些、记 0 条的是哪些、verify 是否全过、台账是否落齐。'
    '不需要等任何指令，一次收尾即可。'
)


def _busy_sessions():
    """serve 侧正在跑的会话 id 集合（拉不到就当没有忙的，别让护栏拦整体流程）。"""
    try:
        h = bridge._bridge.health(timeout=2) or {}
        return set(h.get('activeSessions') or [])
    except Exception:  # noqa: BLE001
        return set()


def _ledger_map():
    """台账条目按会话 id 收敛：{会话id: 条目}。只认 opencode- 前缀（别的流水线不掺和）。"""
    entries = (archive.ledger_get() or {}).get('entries') or {}
    out = {}
    for key, entry in entries.items():
        sid = osessions.session_from_ledger_key(key)
        if sid:
            out.setdefault(sid, entry)
    return out


def _distilled_from_ledger(ledger, sid):
    """单会话台账命中判定：opencode-ses-xxx / opencode-ses_xxx / 原始 sid 都认。"""
    for key in (osessions.ledger_key(sid), 'opencode-' + sid, sid):
        if key in ledger:
            return ledger[key]
    return None


def _esc(text):
    return (text or '').replace('"', "'").replace('>', '&gt;').replace('<', '&lt;')


def _session_line(item):
    return f'- {item["ledgerKey"]}'


def _build_prompt(pending):
    """专用会话的提示词：只给会话清单，正文由模型调 /v1/opencode/session/digest 按 sessionId 自查。"""
    lines = [_session_line(item) for item in pending]
    head = (_PROMPT_HEAD.replace('{count}', str(len(pending)))
            .replace('{base}', f'http://{config.LOOPBACK}:{config.TOOL_PORT}'))
    body = _SKILL_FALLBACK.replace('{count}', str(len(pending)))
    return head + body + '\n' + '\n'.join(lines) + _FREE_PROMPT, len(pending)


def _open_dedicated_session(prompt):
    """开专用会话并投提示词，返回 sessionId。"""
    res = bridge.send_prompt('', prompt)
    sid = (res or {}).get('sessionId') or ''
    if not sid:
        raise RuntimeError('专用会话创建失败（send_prompt 未回 sessionId）')
    return sid


def _turn_finished(sid):
    """serve 侧闲忙兜底判定：会话已带 outcome，或忙时间不晚于闲时间，就算收尾。"""
    try:
        raw = bridge._bridge.get(f'/session/{sid}', timeout=3)
        info = raw.get('data') if isinstance(raw, dict) and isinstance(raw.get('data'), dict) else raw
        if not isinstance(info, dict):
            return False
        busy = (info.get('time') or {}).get('busy')
        idle = (info.get('time') or {}).get('idle')
        return bool(info.get('outcome')) or bool(idle and (not busy or busy <= idle))
    except Exception:  # noqa: BLE001
        return False


def _wait_turn(sid):
    """等专用会话收尾：serve 事件流里该会话出现 idle/error 即收班。返回 (ok, detail)。"""
    q = bridge.watch_events()
    try:
        deadline = time.monotonic() + TURN_TIMEOUT
        while time.monotonic() < deadline:
            try:
                ev = q.get(timeout=_WAIT_INTERVAL)
            except queue.Empty:
                # 事件流静默 ≠ 还在跑：serve 状态兜底看一眼（超时上限照旧）
                if _turn_finished(sid):
                    return True, 'serve 状态确认收尾'
                continue
            if ev is None:
                return False, '事件流断开（桥退出）'
            if not isinstance(ev, dict):
                continue
            props = ev.get('properties') or {}
            if (props.get('sessionID') or '') != sid:
                continue
            t = ev.get('type') or ''
            if t == 'session.idle':
                return True, 'session.idle'
            if t == 'session.error':
                return False, 'session.error'
        return False, '等待超时'
    finally:
        bridge.unwatch_events(q)


def _delete_done(sids):
    """删会话：逐条删除（正在忙的跳过），返回 (deleted, skipped, locked)。

    锁住的会话是用户的长期选择：夜里照旧提炼归档，但原文不删（2026-11-30 用户定），
    单独回一份，不算「没删掉」的失败。
    """
    deleted, skipped, kept = [], [], []
    try:
        locked = osessions.locked_sessions()
    except Exception:  # noqa: BLE001 — 锁文件读不到就当没锁，不挡本班
        locked = set()
    for sid in sids:
        try:
            if sid in locked:
                kept.append(sid)
                continue
            if sid in _busy_sessions():
                skipped.append({'id': sid, 'reason': '正在运行'})
                continue
            res = osessions.delete_session(sid)
            if res.get('deleted') or res.get('method') == 'none':
                deleted.append(sid)
            else:
                skipped.append({'id': sid, 'reason': '删除失败'})
        except Exception as exc:  # noqa: BLE001
            skipped.append({'id': sid, 'reason': str(exc)[:120]})
    return deleted, skipped, kept


def run_once(logger):
    """深夜任务本体：提炼 → 台账核对 → 删。"""
    sessions = osessions.list_sessions()
    # 台账只活到下一班：已删会话的条目是墓碑，留着只会让文件越长越大。
    # 判据优先看会话库还在不在（会话删掉就淘汰），再按日期兜底。
    try:
        live_keys = [osessions.ledger_key(s['id']) for s in sessions]
        pruned = archive.ledger_prune(live_keys=live_keys)
        if pruned.get('pruned'):
            logger.info(f'opencode_distill 台账淘汰 {pruned["pruned"]} 条无效条目'
                        f'（剩 {pruned["count"]}）')
    except Exception as exc:  # noqa: BLE001 — 淘汰失败不影响本班结论
        logger.warning(f'opencode_distill 台账淘汰失败: {exc}')
    ledger = _ledger_map()
    todo = [dict(s, ledgerKey=osessions.ledger_key(s['id']))
            for s in sessions if _distilled_from_ledger(ledger, s['id']) is None]
    busy = _busy_sessions()
    todo = [s for s in todo if s['id'] not in busy]
    already = [s['id'] for s in sessions
               if _distilled_from_ledger(ledger, s['id']) is not None]

    ok = True
    parts = []
    skipped0 = []
    # 上一班提炼过还没删的，本轮一并收尾（锁住的那几条不删，也不算遗留失败）
    if already:
        deleted0, skipped0, kept0 = _delete_done(already)
        parts.append(f'上一班遗留的 {len(deleted0)} 条会话已删除')
        if kept0:
            parts.append(f'{len(kept0)} 条已锁定保留')
        if skipped0:
            ok = False
            parts.append(f'{len(skipped0)} 条遗留会话没删掉')

    if not todo:
        parts.append('落档 0 条记忆')
        # 锁住的遗留会话会让 already 永远非空，判据不能只看它：只认「真没删掉」
        return {'ok': ok and not skipped0, 'result': '；'.join(parts)}

    # 提炼：专用会话 + 会话清单（正文由专用会话自己按 HTTP 接口读）
    prompt, count = _build_prompt(todo)
    sid = _open_dedicated_session(prompt)
    logger.info(f'opencode_distill 开专用会话 {sid}：提炼 {count} 条')
    turn_ok, turn_detail = _wait_turn(sid)
    logger.info(f'opencode_distill 专用会话收尾: ok={turn_ok} detail={turn_detail}')

    # 核对台账：本轮落账的删，没落账的留
    ledger2 = _ledger_map()
    distilled = [s['id'] for s in todo if _distilled_from_ledger(ledger2, s['id']) is not None]
    # 卡片只报一个数：本班实际落档的记忆条数（同一记忆文件被多个会话更新只算一条）
    memory_files = memory.updated_on()
    deleted, skipped, kept_locked = _delete_done(distilled)
    pending_keep = [s['id'] for s in todo if s['id'] not in distilled]

    # 收尾就删专用会话；收班不稳时先打断再删（打断幂等，删不掉也只影响下一班）
    proc_deleted = 0
    try:
        if not turn_ok:
            bridge.abort_session(sid)
        if osessions.delete_session(sid).get('deleted'):
            proc_deleted = 1
    except Exception as exc:  # noqa: BLE001
        logger.warning(f'opencode_distill 专用会话处理失败: {exc}')

    # 台账只活到下一班：已删会话的条目是墓碑，留着只会让文件越长越大
    # （淘汰统一在本班开头做，这里不再重复一遍）
    # 卡片上只写落档了几条记忆；删除条数进日志，不占卡片位置
    logger.info(f'opencode_distill 本班删除 {len(deleted)} 条、专用会话 {proc_deleted} 条')
    parts.append(f'落档 {len(memory_files)} 条记忆')
    # 锁住的会话是本班有意保留的，不是失败：单独报一句，也不挡 ok
    if kept_locked:
        parts.append(f'{len(kept_locked)} 条已锁定保留')
    if skipped:
        parts.append(f'{len(skipped)} 条会话没删掉')
    if skipped or pending_keep or not turn_ok:
        ok = False
    if not turn_ok:
        parts.append(f'收尾异常({turn_detail})，{len(pending_keep)} 条原文保留')
    elif pending_keep:
        parts.append(f'{len(pending_keep)} 条还没提炼完，原文留到下一班')
    return {'ok': ok, 'result': '；'.join(parts)}
