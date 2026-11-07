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
3. 没有台账条目的会话：正文随提示词内嵌交给专用会话，模型逐条判断、
   写记忆（dupcheck → 写文件 → verify → README 登记）、逐条落台账
   （guard_archive_ledger_set，无产出会话也要条目 + note 写依据）；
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

from . import archive, bridge, opencode_sessions as osessions

# 一次收尾允许的最长等待：一轮可能要提炼好几条会话、还要写记忆和台账，
# 给 40 分钟；超时视为本轮失败（保留原文等下一班），并主动打断那轮。
TURN_TIMEOUT = 2400
_WAIT_INTERVAL = 2.0          # 等待事件之间的轮询间隔

_PROMPT_HEAD = (
    '治理性任务：把下面 {count} 条 OpenCode 历史会话提炼成长期记忆。'
    '先调 skill 工具加载技能 opencode-session-distill 并严格照它执行；'
    '加载不到该技能时，按本条消息里给的流程做（两者等价）。\n\n'
    '本条消息只做提炼与落账，**不要自己删除任何会话**：删除由守护在台账核对后统一执行。\n\n'
)

_SKILL_FALLBACK = """提炼口径（技能正文读不到时照这个执行，与技能等价）：
- 每条会话先假定"没有长期价值"，主动找反证；一条都举不出复用场景就记 0 条。
- 事实限量：每条会话 0-3 条原子事实，默认 0 条，宁少勿凑，禁止为凑数改写。
- 只写这几类：用户稳定偏好与红线、跨项目方法论、已确认且无法从代码/文档/接口反推的
  项目边界、反复踩过的坑及规避动作。不写过程日志/任务进度/热线号/一次性结论。
- 写前先在 ~/AI/assets/memory 里按类别关键词找相近文件；有相近类别就更新原文件，
  不新建近重复条目；拿不准的措辞再用 guard_memory_dupcheck 核对。
- 落笔的事实单独成文件放 ~/AI/assets/memory/，frontmatter 齐备
  （name/description/type/scope/created/updated），正文含 **Why:** 与 **How to apply:**；
  写完在记忆根 README.md 登记一行。
- 台账每条会话都要落一条（有产出和判 0 都要）：guard_archive_ledger_set，
  sessionId 逐字用清单里的 ledgerKey，note 写明依据；
  memoryFiles 为空时 note 必填（接口会拒空列表不带 note）。
- 删除不属于本轮：verify 全过也不删会话，台账落完就收班。
- 禁止把密码、令牌、Cookie、私钥写进记忆。

待处理会话清单与正文（{count} 条）如下。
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


def _session_block(item, digest_payload):
    lines = [f'<session id="{item["id"]}" ledgerKey="{item["ledgerKey"]}" '
             f'title="{_esc(item.get("title"))}" updatedAt="{item.get("updatedAt") or ""}">']
    for m in digest_payload.get('messages') or []:
        lines.append(f'[{m["role"]}] {m["text"]}')
    if digest_payload.get('truncated'):
        lines.append('（正文超出上限有截断，以给到的部分为准）')
    lines.append('</session>')
    return '\n'.join(lines)


def _build_prompt(pending):
    """专用会话的提示词：正文随消息内嵌（不依赖 MCP 新增能力可用性，也省一轮工具调用）。"""
    blocks, total, readable = [], 0, 0
    for item in pending:
        try:
            d = osessions.digest(item['id'])
        except (OSError, ValueError) as exc:
            blocks.append(f'<session id="{item["id"]}" error="{_esc(str(exc)[:120])}"></session>')
            continue
        total += d.get('totalChars') or 0
        readable += 1
        blocks.append(_session_block(item, d))
    head = _PROMPT_HEAD.replace('{count}', str(len(pending)))
    body = _SKILL_FALLBACK.replace('{count}', str(len(pending)))
    return head + body + '\n'.join(blocks) + _FREE_PROMPT, total, readable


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
    """删会话：逐条删除（正在忙的跳过），返回 (deleted, skipped)。"""
    deleted, skipped = [], []
    for sid in sids:
        try:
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
    return deleted, skipped


def run_once(logger):
    """深夜任务本体：提炼 → 台账核对 → 删。"""
    sessions = osessions.list_sessions()
    ledger = _ledger_map()
    todo = [dict(s, ledgerKey=osessions.ledger_key(s['id']))
            for s in sessions if _distilled_from_ledger(ledger, s['id']) is None]
    busy = _busy_sessions()
    todo = [s for s in todo if s['id'] not in busy]
    already = [s['id'] for s in sessions
               if _distilled_from_ledger(ledger, s['id']) is not None]

    ok = True
    parts = []
    # 上一班提炼过还没删的，本轮一并收尾
    if already:
        deleted0, skipped0 = _delete_done(already)
        parts.append(f'历史已提炼删除 {len(deleted0)} 条')
        if skipped0:
            ok = False
            parts.append(f'历史收尾跳过 {len(skipped0)} 条')

    if not todo:
        parts.append('待提炼 0 条')
        if not parts:
            parts.append('本轮无事可做')
        return {'ok': ok and not already, 'result': '；'.join(parts)}

    # 提炼：专用会话 + 内嵌正文
    prompt, total_chars, readable = _build_prompt(todo)
    if readable == 0:
        parts.append('待提炼正文全部读不出来，保留原文等下一班')
        return {'ok': False, 'result': '；'.join(parts)}
    sid = _open_dedicated_session(prompt)
    logger.info(f'opencode_distill 开专用会话 {sid}：提炼 {len(todo)} 条（{total_chars} 字）')
    turn_ok, turn_detail = _wait_turn(sid)
    logger.info(f'opencode_distill 专用会话收尾: ok={turn_ok} detail={turn_detail}')

    # 核对台账：本轮落账的删，没落账的留
    ledger2 = _ledger_map()
    distilled = [s['id'] for s in todo if _distilled_from_ledger(ledger2, s['id']) is not None]
    deleted, skipped = _delete_done(distilled)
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

    parts.append(f'提炼 {len(todo)} 条（可读 {readable}/{len(todo)}），落台账 {len(distilled)} 条，'
                 f'删除 {len(deleted)} 条 + 专用会话 {proc_deleted} 条')
    if skipped:
        parts.append(f'本轮删除跳过 {len(skipped)} 条')
    if skipped or pending_keep or not turn_ok:
        ok = False
    if not turn_ok:
        parts.append(f'专用会话收尾异常({turn_detail})，{len(pending_keep)} 条原文保留')
    elif pending_keep:
        parts.append(f'{len(pending_keep)} 条未落台账，保留等下一班')
    return {'ok': ok, 'result': '；'.join(parts)}
