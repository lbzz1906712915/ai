"""轮次提醒音：聊天的一轮任务结束后，本机扬声器响一声。

为什么放守护侧（2026-11-28 用户定）：
Android 上除厂商推送渠道外，任何端上保活（前台服务/长连接）都会被系统收紧探底，
手机那条路不可靠。但守护本身跑在 Mac 上、不会被回收，聊天事件又全部经过
chat_contract.Hub，所以"任务完成"这一刻守护必然在线——声音从这里发最稳。

触发口径（用户定）：**只要一轮任务结束就响，不去猜人在不在看 App**。
守护无法知道手机屏幕有没有亮着，任何"没人看才响"的推测都会误判，
所以干脆每轮都响；宁可多一声，不漏一声。
（2026-11-30 补充：只响**用户自己发起的会话**的收尾；subagent 子会话、
执行熔断刹停的轮次不算"任务结束"，一律静音——见下文。）

三类声音按事件分开，听音就知道要不要起身：
- done      正常收尾        Glass
- error     本轮出错        Basso
- attention 在等你回答      Ping

## 一轮只响一声（2026-11-28 用户报"任务没完成却连响好几声"）

实测 opencode 引擎的事件流（用本模块同一套翻译 + 判定回放过）：
一轮任务里自动重试 3 次再成功，会连续产生
`execution.failed → session.idle → retry → busy` 三轮，最后才 `succeeded`。
每轮失败都同时翻出 `status=error` 与 `status=idle` 两条收尾，按事件逐条响的话
整轮共响 **7 声**（Basso/Glass 交替）——这就是用户听到的"假完成提示音"。

所以判定单位必须是**整轮**，而且要有"确认期"：
1. 收到收尾先不响，放进待定队列，等 [_GRACE_SEC] 秒；
2. 这段窗口内该会话又变忙/进入重试，就撤销——那一轮没结束；
3. 窗口走完仍然安静，才算真收尾，整轮只响一声；
4. 同一轮次后续任何收尾一律静默（一轮里成功/失败/重试收尾都属于同一个 turnId）。

延迟 3 秒换来的是"任务真结束才响"，用户听到时任务确实已停。

不响的情况：
- `reason=snapshot` 的 idle/question 是忙闲校准与待答清单补发，不是新事件；
- `reason=interrupted` 的 idle 是用户自己按了停止，那一轮没完成（引擎实测：
  打断只发 `session.step.failed{error.type=aborted}` + 原生 idle，不发 execution.interrupted，
  标记由桥在翻译时打上）；
- subagent **子会话**的收尾（2026-11-30 用户报"任务结束前就提醒"）：派出去的
  子任务跑完只是父任务中间的一步，实测子会话 idle 会比父会话真收尾早十几秒，
  每个子会话各响一声就是"任务没结束先响了"；
- 被**执行熔断**刹停的轮次（2026-11-30 用户原话"熔断续跑不提醒"）：熔断只是拦下
  一次工具调用、模型拿到原因接着干，响一声完成音会让人以为任务停了；真出错（status=error）
  仍照响——那是异常，得第一时间知道；
- 同一轮次已经响过；
- question/permission 的 answered/rejected（用户自己动的手）。
"""
from __future__ import annotations

import threading
import time

from . import config, log, platform

# 三种事件的固定音色。系统自带音在 /System/Library/Sounds/，不额外引资产：
# 换成自定义音只要在这儿改路径，别的模块不用动。
_SOUNDS = {
    'done': '/System/Library/Sounds/Glass.aiff',
    'error': '/System/Library/Sounds/Basso.aiff',
    'attention': '/System/Library/Sounds/Ping.aiff',
}

# 收尾确认期：窗口内又变忙＝不是真收尾，撤掉这一声。
# 引擎自动重试的间隔是秒级，3 秒能把"失败待重试"和"真结束"分干净。
_GRACE_SEC = 3.0

# 同一会话同一类"等你回答"的粗去抖（提问可能连续来两条）。
_DEBOUNCE_SEC = 3.0

# 轮次记账保留时长：一轮响过之后再过这么久就清掉，避免长跑进程里字典无限长。
# 取 30 分钟——同会话连着发好几轮是常态，太短会把下一轮误当同一轮。
_QUIET_RESET_SEC = 1800.0

_DEBOUNCE_FILE = config.STATE_DIR / 'turn-chime-last.json'

_lock = threading.Lock()
_pending = {}       # {(sessionId, turnId): {'kind': ..., 'at': ...}} 收尾确认队列
_rung = {}          # {(sessionId, turnId): 时间戳}  已经响过的轮次
_fused = {}         # {(sessionId, turnId): 时间戳}  这一轮被熔断刹停过（收尾不响）
_last = {}          # {(sessionId, kind): 时间戳}     提问类粗去抖
_status = {}        # {sessionId: 'busy'|'idle'}  该会话最新的忙闲（确认期结束时再核一次）
_loaded = False
_thread = None


def _load_debounce():
    """跨守护重启也去抖：重启瞬间 replay 补发的旧事件不该再响一次。"""
    global _loaded
    if _loaded:
        return
    _loaded = True
    try:
        import json
        data = json.loads(_DEBOUNCE_FILE.read_text('utf-8'))
        if isinstance(data, dict):
            now = time.time()
            for k, v in data.items():
                try:
                    ts = float(v)
                except (TypeError, ValueError):
                    continue
                # 只认窗口内的记录，隔天重启不该被旧时间戳牵着走
                if now - ts <= _GRACE_SEC * 2:
                    sid, _, kind = k.partition('\u0000')
                    _last[(sid, kind)] = ts
    except (OSError, ValueError):
        pass


def _save_debounce():
    try:
        import json
        _DEBOUNCE_FILE.parent.mkdir(parents=True, exist_ok=True)
        payload = {f'{sid}\u0000{kind}': ts for (sid, kind), ts in _last.items()}
        tmp = _DEBOUNCE_FILE.with_name(f'{_DEBOUNCE_FILE.name}.tmp')
        tmp.write_text(json.dumps(payload), encoding='utf-8')
        tmp.replace(_DEBOUNCE_FILE)
    except OSError:
        pass


def _classify(ev):
    """域事件 → 提醒类型；不需要响的回 None。

    口径与 chat_contract 的契约对齐：只认 type=status 的 idle/error 与
    question/permission 的 asked，其余（tool/message/fuse/resync/session）一律不响。
    subagent 子会话（契约带 sub=true）整体静音：子任务收尾只是父任务中间的一步。
    """
    if ev.get('sub'):
        return None
    kind = ev.get('type')
    if kind == 'status':
        status = ev.get('status')
        # 快照校准补出来的终态不是真收尾（见模块注释）；用户按停止（interrupted）
        # 也不是任务完成——两种情况都不响。
        if ev.get('reason') in ('snapshot', 'interrupted'):
            return None
        if status == 'idle':
            return 'done'
        if status == 'error':
            return 'error'
        return None
    if kind in ('question', 'permission'):
        # 只有"被问到"要响；answered/rejected 是用户自己动的手，不该再提醒。
        # 快照补发的 asked（reason=snapshot）是 App 回前台的补卡，不是新提问。
        if ev.get('state') == 'asked' and ev.get('reason') != 'snapshot':
            return 'attention'
        return None
    return None


def _mark_fused(session_id, turn_id):
    """这一轮被执行熔断刹停过：整轮收尾时静音（用户 2026-11-30 定「熔断续跑不提醒」）。

    熔断只是拦下一次工具调用、模型拿到原因在同一轮里接着干；用户看到的却是
    「已熔断，本轮没跑完」，这时再响一声完成音，等于把"停下来等裁决"报成"任务完成"。
    """
    now = time.time()
    with _lock:
        _fused[(session_id or '', turn_id or '')] = now
        for k in [k for k, ts in _fused.items() if now - ts > _QUIET_RESET_SEC]:
            _fused.pop(k, None)


def _is_fused(session_id, turn_id):
    with _lock:
        ts = _fused.get((session_id or '', turn_id or ''))
        return ts is not None and time.time() - ts <= _QUIET_RESET_SEC


def _play(kind):
    path = _SOUNDS.get(kind)
    if not path:
        return False
    platform.play_audio(path)
    return True


def _play_immediate(session_id, kind):
    """提问类立即响：同一会话同一类 3 秒内只响一次（提问可能连来两条）。"""
    now = time.time()
    key = (session_id or '', kind)
    with _lock:
        _load_debounce()
        last = _last.get(key)
        if last is not None and now - last < _DEBOUNCE_SEC:
            return False
        _last[key] = now
        for k in [k for k, ts in _last.items() if now - ts > _DEBOUNCE_SEC * 4]:
            _last.pop(k, None)
        _save_debounce()
        played = _play(kind)
    return played


def _mark_rung(session_id, turn_id):
    """整轮只响一声：占住这个轮次并清过期项。"""
    now = time.time()
    with _lock:
        key = (session_id or '', turn_id or '')
        prev = _rung.get(key)
        if prev is not None and now - prev < _QUIET_RESET_SEC:
            return False
        _rung[key] = now
        for k in [k for k, ts in _rung.items() if now - ts > _QUIET_RESET_SEC]:
            _rung.pop(k, None)
    return True


def _schedule(session_id, turn_id, kind):
    """收尾进确认队列：同一轮次后到的收尾合并，**error 优先于 done**。

    引擎一次失败会连发 `session.error` 与 `session.idle` 两条，后者也归一成 done；
    同一窗口内若已记过 error，就保 error——那一轮确实是以失败收尾的，
    不能被随后的 idle 悄悄改写成"完成"（这正是"假完成音"的来源之一）。
    """
    key = (session_id or '', turn_id or '')
    now = time.time()
    with _lock:
        prev = _rung.get(key)
        if prev is not None and now - prev < _QUIET_RESET_SEC:
            return False          # 这一轮已经响过，后续收尾静默
        fs = _fused.get(key)
        if fs is not None and now - fs <= _QUIET_RESET_SEC and kind != 'error':
            # 这一轮被熔断刹停过：完成音静音（用户 2026-11-30「熔断续跑不提醒」）。
            # 但真出错仍要响——那是异常，用户第一时间得知道这一轮没跑成。
            return False
        old = _pending.get(key)
        if old is not None and old.get('kind') == 'error' and kind != 'error':
            _pending[key] = {'kind': 'error', 'at': now}   # 保 error，只刷新窗口
        else:
            _pending[key] = {'kind': kind, 'at': now}
    _ensure_watcher()
    return False


def _cancel(session_id, turn_id=None):
    """该会话又忙起来了（新轮次/重试中）：撤掉它所有待定的收尾。"""
    sid = session_id or ''
    with _lock:
        if turn_id is None:
            for k in [k for k in _pending if k[0] == sid]:
                _pending.pop(k, None)
        else:
            _pending.pop((sid, turn_id or ''), None)


def _watch_loop():
    """确认队列巡查：窗口走完、会话确实还闲着，才真响（一轮一次）。"""
    while True:
        time.sleep(0.3)
        try:
            now = time.time()
            due = []
            with _lock:
                for key, item in list(_pending.items()):
                    if now - item['at'] >= _GRACE_SEC:
                        due.append((key, item['kind']))
                        _pending.pop(key, None)
            for (sid, turn_id), kind in due:
                # 二次核验：窗口内该会话又忙起来了就必须放弃这一声。
                # busy 事件理论上已经 _cancel 过，这里兜住"确认期最后一刻又开跑"
                # 与事件乱序（idle 先到、busy 后到）两种竞态。
                with _lock:
                    if _status.get(sid) == 'busy':
                        continue
                if _is_fused(sid, turn_id) and kind != 'error':
                    continue      # 确认期内被熔断刹停：完成音不响（真出错照响）
                if not _mark_rung(sid, turn_id):
                    continue
                _play(kind)
        except Exception as exc:  # noqa: BLE001 — 巡查线程不能死
            try:
                log.get_logger().warning(f'轮次提醒音调度异常：{exc}')
            except Exception:  # noqa: BLE001
                pass


def _ensure_watcher():
    global _thread
    if _thread is not None and _thread.is_alive():
        return
    with _lock:
        if _thread is not None and _thread.is_alive():
            return
        _thread = threading.Thread(target=_watch_loop, daemon=True,
                                   name='turn-chime')
        _thread.start()


def chime(ev):
    """检查一条域事件，该响就响。由 Hub 在事件落 buffer 之后调用。

    永不抛：提醒是本业之外的旁路，声音放不出来（没权限、afplay 缺失）
    绝不能让聊天事件流跟着断——出错只记一行日志。
    """
    try:
        sid = ev.get('sessionId') or ''
        turn_id = ev.get('turnId') or ''
        typ = ev.get('type')
        if typ == 'fuse':
            # 熔断刹停过这一轮：收尾静音（见 _mark_fused）。不响也不算"收尾"。
            _mark_fused(sid, turn_id)
            return False
        if typ == 'status':
            status = ev.get('status')
            with _lock:
                if status in ('busy', 'retry'):
                    _status[sid] = 'busy'
                elif status in ('idle', 'error'):
                    _status[sid] = 'idle'
            if status in ('busy', 'retry'):
                # 又忙起来了（新一轮，或失败后自动重试）：这一轮没结束，撤掉待定收尾
                _cancel(sid)
                return False
        kind = _classify(ev)
        if kind is None:
            return False
        if kind == 'attention':
            return _play_immediate(sid, kind)
        return _schedule(sid, turn_id, kind)
    except Exception as exc:  # noqa: BLE001 — 旁路失败不上抛（见 docstring）
        try:
            log.get_logger().warning(f'轮次提醒音播放失败：{exc}')
        except Exception:  # noqa: BLE001
            pass
        return False
