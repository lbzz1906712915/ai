"""聊天域事件契约：把 serve 的原始事件翻译成"端无关"的域事件。

为什么要有这一层：现在每个端（Android、以后的 Web/TUI）都得自己解析 serve 的
`message.part.updated` / `session.status` / `form.created` 形状，引擎一改名就全线返工，
而且"一轮对话"这个概念在每个端各算一遍必然算不一致。这里把归类和轮次放在守护侧做一次，
端上只消费 `type + 少量字段`，跨端复用的是契约而不是某段 UI 代码。

契约（contractVersion=1）：
    每条事件 = {contractVersion, seq, at, sessionId, turnId, type, ...载荷}

    type=status    status(busy|idle|retry|error)、error?、reason?(snapshot|interrupted)
    type=tool      toolId、name(展示名)、raw(引擎原名)、state(running|done|error)、detail(一句话目标)
    type=message   partId、part(text|reasoning)、delta、state(start|delta)
    type=question  requestId、questions[]、state(asked|answered|rejected)、reason?
    type=permission requestId、title?、state(asked|answered)
    type=session   action(deleted)
    type=fuse      执行熔断：reason（只提示，轮次继续）
    type=resync    客户端序号太旧/队列溢出，去 GET /api/v1/chat/snapshot 重建本地状态

seq 在守护进程内全局单调递增，断线重连用 ?since=<最后一条 seq> 续传；缓冲区只保留最近
[Hub.BUFFER_SIZE] 条，更旧的请求回一条 resync，不去猜。

这一层是**纯增量**：`GET /api/v1/bridge/events` 原样转发照旧可用，App 切过来之前两条路并行。
"""
from __future__ import annotations

import collections
import datetime
import json
import queue
import threading
import time

from . import config

CONTRACT_VERSION = 1

_TYPES = ('status', 'tool', 'message', 'question', 'permission', 'session', 'fuse', 'resync')

# 执行熔断标记：loop-fuse 插件拦下一次调用时写 <STATE_DIR>/loop-fuse/<sessionID>.json。
# 守护在这里消费它，往当轮正文补一条 type=fuse（只提示，不结束轮次），
# 让用户看得见"自动刹了哪一次、为什么"，模型那边看到的则是工具失败原因、接着干。
# 标记读一次即删，超时不认——用户按停止不会有标记，永远只走 idle。
FUSE_DIR = config.STATE_DIR / 'loop-fuse'
FUSE_TTL = 60.0


def _chime(ev):
    """提醒音旁路（turn_chime）。懒导入：这条路径与本模块契约无关，失败也不该影响事件流。"""
    try:
        from . import turn_chime
        turn_chime.chime(ev)
    except Exception:  # noqa: BLE001 — 提醒失败不上抛，事件流优先
        pass


def _take_fuse_reason(sid):
    """消费熔断标记：返回原因，没有/过期/读不动都回空串。"""
    if not sid:
        return ''
    p = FUSE_DIR / f'{sid}.json'
    try:
        data = json.loads(p.read_text('utf-8'))
        p.unlink(missing_ok=True)
    except (OSError, ValueError):
        return ''
    try:
        at = float(data.get('at') or 0) / 1000.0
    except (TypeError, ValueError):
        return ''
    if time.time() - at > FUSE_TTL:
        return ''
    return str(data.get('reason') or '').strip()


def _now():
    return (datetime.datetime.now(datetime.timezone.utc)
            .isoformat(timespec='seconds').replace('+00:00', 'Z'))


def _tool_labels(name):
    """工具名 → (展示名, 引擎原名)。展示名的口径与现有 App 一致，直接复用 bridge 的表。"""
    from . import bridge
    return bridge._tool_title(name), (name or '')


def _tool_detail(args, name):
    from . import bridge
    return bridge._tool_detail(args, name)


class ChatState:
    """原始事件 → 域事件。只存"判断下一条事件需要的东西"，不存业务快照。

    每个会话记住：忙闲、第几轮、进行中的工具、待答提问。轮次口径——
    一个 busy 开始到下一个 idle 结束算一轮，turnId 形如 `ses_xxx#3`；
    先收到工具/正文事件（订阅晚于轮次开始）就把当前轮次从 1 起算。
    """

    def __init__(self):
        self._sessions = {}
        # 会话 → 是不是 subagent 子会话。子会话只是父任务里的一步，它的收尾不是
        # "这一轮任务结束"，提醒音据此静音；来源依次是 session.created(parentID)、
        # 状态快照带的 subs、以及真到判定那一刻问一次 serve（见 _resolve_sub）。
        self._sub_of = {}

    # -- 会话状态小工具 --

    def _sess(self, sid):
        st = self._sessions.get(sid)
        if st is None:
            st = {'status': None, 'turn': 0, 'tools': {}, 'pending': {}, 'updated': time.time()}
            self._sessions[sid] = st
        return st

    def _turn_id(self, sid, st):
        return f'{sid}#{st["turn"] or 1}'

    def _open_turn(self, sid, st):
        if st['turn'] == 0:
            st['turn'] = 1
        return self._turn_id(sid, st)

    # -- 主入口 --

    def normalize(self, raw):
        """返回 0..n 条域事件（不含 seq/at，由 Hub 统一编号）。

        raw 可以是 {type, properties}，也可以是桥合成的 {type, data}；
        桥已经做过 v2→v1 语义翻译，这里只做"域归类"，不再碰引擎版本差异。
        """
        out = self._normalize(raw)
        # 熔断标记：插件拦下一次调用后落的 {at, reason}。消费在聊天域这一层，
        # 只挂一条 type=fuse，不碰 status——端上插一行「已熔断」，轮次照常继续。
        if not out or not isinstance(raw, dict):
            return out
        t = raw.get('type') or ''
        if t in ('message.part.delta', 'session.deleted'):
            return out           # 高频增量不查标记；已删会话不复活
        props = raw.get('properties')
        if not isinstance(props, dict):
            props = raw.get('data') if isinstance(raw.get('data'), dict) else {}
        sid = props.get('sessionID') or ''
        if not sid or t == 'bridge.status.snapshot':
            return out
        why = _take_fuse_reason(sid)
        if not why:
            return out
        out.insert(0, self._ev(sid, self._sess(sid), 'fuse', reason=why))
        return out

    def _normalize(self, raw):
        if not isinstance(raw, dict):
            return []
        t = raw.get('type') or ''
        props = raw.get('properties')
        if not isinstance(props, dict):
            props = raw.get('data') if isinstance(raw.get('data'), dict) else {}
        sid = props.get('sessionID') or ''

        if t == 'bridge.status.snapshot':
            return self._snapshot_events(props)
        if not sid:
            return []
        st = self._sess(sid)
        st['updated'] = time.time()

        if t == 'session.created':
            # subagent 子会话（引擎事件带 parentID，实测 2026-11-30）：记一笔，
            # 后续该会话的事件都盖 sub 标。不产生展示事件——会话列表另有来源。
            self._sub_of[sid] = bool(props.get('parentID'))
            return []

        if t == 'session.status':
            kind = ((props.get('status') or {}).get('type') or '').strip()
            if kind == 'busy':
                if st['status'] == 'busy':
                    return []           # 同一轮次的重复 busy（双路事件/重连）不新开轮次
                st['status'] = 'busy'
                st['turn'] += 1
                return [self._ev(sid, st, 'status', status='busy')]
            if kind in ('retry', 'retrying'):
                st['status'] = 'busy'
                return [self._ev(sid, st, 'status', status='retry')]
            if kind in ('idle', 'error'):
                st['status'] = 'idle'
                return [self._ev(sid, st, 'status', status='idle',
                                 **({'reason': props.get('reason')}
                                    if props.get('reason') else {}))]
            return []
        if t == 'session.idle':
            st['status'] = 'idle'
            return [self._ev(sid, st, 'status', status='idle',
                             **({'reason': props.get('reason')}
                                if props.get('reason') else {}))]
        if t == 'session.error':
            err = props.get('error')
            return [self._ev(sid, st, 'status', status='error',
                             error=_err_text(err))]
        if t == 'session.deleted':
            self._sessions.pop(sid, None)
            return [{'sessionId': sid, 'turnId': None, 'type': 'session', 'action': 'deleted'}]

        if t == 'message.part.updated':
            return self._part(sid, st, props.get('part') or {})
        if t == 'message.part.delta':
            part_id = props.get('partID') or props.get('partId') or ''
            delta = props.get('delta')
            if not isinstance(delta, str) or not delta:
                return []
            kind = 'reasoning' if str(part_id).endswith(':reasoning') else 'text'
            return [self._ev(sid, st, 'message', partId=part_id, part=kind,
                             delta=delta, state='delta')]

        if t in ('question.asked', 'question.replied', 'question.rejected'):
            return self._question(sid, st, t, props)
        if t in ('permission.asked', 'permission.replied'):
            rid = props.get('id') or props.get('permissionID') or props.get('requestID') or ''
            state = 'asked' if t.endswith('asked') else 'answered'
            title = props.get('title') or props.get('permission') or ''
            return [self._ev(sid, st, 'permission', requestId=rid, state=state,
                             title=title if isinstance(title, str) else '')]
        # message.updated 之类不产生展示事件：正文与工具过程由 part 系列承载，
        # 轮次终态由 status=idle 承载，端上不需要第二条真相。
        return []

    # -- 各类载荷 --

    def _part(self, sid, st, part):
        if not isinstance(part, dict):
            return []
        pid = part.get('id') or ''
        kind = part.get('type') or ''
        if kind == 'tool':
            name = part.get('tool') or part.get('name') or ''
            state = part.get('state') if isinstance(part.get('state'), dict) else {}
            status = (state.get('status') or '').lower()
            mapped = {'pending': 'running', 'running': 'running',
                      'completed': 'done', 'success': 'done', 'error': 'error'}.get(status, 'running')
            detail = _tool_detail(state.get('input'), name)
            shown, raw_name = _tool_labels(name)
            if mapped == 'running':
                st['tools'][pid] = {'toolId': pid, 'name': shown, 'raw': raw_name,
                                    'detail': detail, 'state': 'running'}
            else:
                st['tools'].pop(pid, None)
            return [self._ev(sid, st, 'tool', toolId=pid, name=shown, raw=raw_name,
                             state=mapped, detail=detail)]
        if kind in ('text', 'reasoning'):
            return [self._ev(sid, st, 'message', partId=pid, part=kind,
                             delta='', state='start')]
        return []

    def _question(self, sid, st, t, props):
        rid = props.get('id') or props.get('requestID') or ''
        if t == 'question.asked':
            questions = props.get('questions') if isinstance(props.get('questions'), list) else []
            st['pending'][rid] = {'requestId': rid, 'sessionId': sid, 'questions': questions}
            return [self._ev(sid, st, 'question', requestId=rid,
                             questions=questions, state='asked')]
        st['pending'].pop(rid, None)
        state = 'answered' if t == 'question.replied' else 'rejected'
        out = [self._ev(sid, st, 'question', requestId=rid, state=state)]
        if t == 'question.replied' and isinstance(props.get('answers'), list):
            out[0]['answers'] = props.get('answers')
        return out

    # -- 合成快照：静默丢事件时的自愈 --

    def _snapshot_events(self, props):
        """bridge.status.snapshot 是唯一的"真值校准"入口：按它纠正忙闲与待答提问。

        只在校准出**变化**时发事件，周期快照不会把流刷满。
        """
        out = []
        subs = props.get('subs')
        if isinstance(subs, list):
            for sid in subs:
                if isinstance(sid, str) and sid:
                    self._sub_of[sid] = True
        active = props.get('active')
        if isinstance(active, list):
            active = {x for x in active if isinstance(x, str)}
            for sid, st in list(self._sessions.items()):
                if st['status'] == 'busy' and sid not in active:
                    st['status'] = 'idle'
                    out.append(self._ev(sid, st, 'status', status='idle', reason='snapshot'))
            for sid in active:
                st = self._sess(sid)
                if st['status'] != 'busy':
                    st['status'] = 'busy'
                    st['turn'] += 1
                    out.append(self._ev(sid, st, 'status', status='busy', reason='snapshot'))
        pending = props.get('pending')
        if isinstance(pending, list):
            seen = set()
            for item in pending:
                if not isinstance(item, dict):
                    continue
                sid = item.get('sessionID') or ''
                rid = item.get('requestID') or item.get('id') or ''
                if not sid or not rid:
                    continue
                seen.add(rid)
                st = self._sess(sid)
                if rid in st['pending']:
                    continue
                qs = item.get('questions') if isinstance(item.get('questions'), list) else []
                st['pending'][rid] = {'requestId': rid, 'sessionId': sid, 'questions': qs}
                out.append(self._ev(sid, st, 'question', requestId=rid,
                                    questions=qs, state='asked', reason='snapshot'))
            for sid, st in list(self._sessions.items()):
                for rid in list(st['pending']):
                    if rid in seen:
                        continue
                    st['pending'].pop(rid, None)
                    out.append(self._ev(sid, st, 'question', requestId=rid,
                                        state='answered', reason='snapshot'))
        return out

    # -- 组装 --

    def _ev(self, sid, st, kind, **payload):
        if kind in ('tool', 'message'):
            turn = self._open_turn(sid, st)
        elif st['turn']:
            turn = self._turn_id(sid, st)
        else:
            turn = self._open_turn(sid, st)
        ev = {'sessionId': sid, 'turnId': turn, 'type': kind}
        if self._sub_of.get(sid):
            # subagent 子会话：端上可据此挂标，提醒音据此静音（子任务收尾不是整轮结束）
            ev['sub'] = True
        ev.update(payload)
        return ev

    def snapshot(self):
        sessions = []
        pending = []
        for sid, st in self._sessions.items():
            pending.extend(dict(v) for v in st['pending'].values())
            sessions.append({
                'sessionId': sid,
                'turnId': self._turn_id(sid, st) if st['turn'] else None,
                'status': st['status'] or 'idle',
                'tools': list(st['tools'].values()),
                'pendingCount': len(st['pending']),
                'updatedAt': _now(),
            })
        return {'contractVersion': CONTRACT_VERSION, 'sessions': sessions,
                'pending': pending, 'at': _now()}


def _err_text(err):
    from . import bridge
    return bridge._error_text(err)[:300]


class _Sub:
    """一个订阅者：自己的队列 + 溢出标记。

    端上手机锁屏/切后台时读得慢是常态，队列满了不静默丢事件——
    打溢出标记并推到 head 一条 resync，客户端据此重建，不拿半截状态猜。
    """

    MAX = 2000

    def __init__(self):
        self.q = queue.Queue(maxsize=self.MAX)
        self.dropped = False

    def put(self, item):
        try:
            self.q.put_nowait(item)
            return
        except queue.Full:
            pass
        self.dropped = True
        try:
            while True:
                self.q.get_nowait()
        except queue.Empty:
            pass

    def get(self, timeout):
        if self.dropped:
            self.dropped = False
            return {'type': 'resync', 'reason': 'overflow',
                    'contractVersion': CONTRACT_VERSION}
        return self.q.get(timeout=timeout)


class Hub:
    """单条上游订阅 + 环形缓冲 + 多订阅者分发（懒启动，没有端连就不占连接）。"""

    BUFFER_SIZE = 500

    def __init__(self):
        self._lock = threading.Lock()
        self._buffer = collections.deque(maxlen=self.BUFFER_SIZE)
        self._subs = set()
        self._state = ChatState()
        self._seq = 0
        self._thread = None
        # 常驻标记：轮次提醒音要在"手机没开 App、没有任何端订阅"时也能响，
        # 所以守护启动时把它置上，Hub 不再因为没人订阅就退出（见 always_on）。
        self._keep_alive = False

    # -- 生命周期 --

    def always_on(self):
        """常驻模式：没有订阅者也不退出，守护启动时调一次。

        懒启动原本是为了"没端连就不占连接"，但提醒音是守护自己的消费者，
        永不退出才能保证每一轮收尾都被听到（2026-11-28 用户定：只要任务完成就响，
        不猜人在不在看 App）。幂等，重复调用只是再起一次线程。
        """
        self._keep_alive = True
        self.start()

    def start(self):
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self._loop, daemon=True,
                                            name='chat-contract')
            self._thread.start()

    def _loop(self):
        """单条上游订阅：桥掉线就退避重连，没有端订阅满 60 秒就退出（懒启动的另一半）。

        端上可能整晚挂着一条 SSE：桥重启期间不能把流断掉，所以这里自己重连，
        每次重连先补一条 resync 让端上重建状态。
        """
        from . import bridge
        idle_ticks = 0
        while True:
            q = None
            while q is None:
                try:
                    q = bridge.watch_events()
                except Exception:  # noqa: BLE001 — 桥没起来就退避重试，不让 hub 线程死掉
                    time.sleep(3)
            try:
                while True:
                    try:
                        item = q.get(timeout=15)
                    except queue.Empty:
                        idle_ticks += 1
                        # 常驻模式下不因"没人订阅"退出（见 always_on）
                        if idle_ticks >= 4 and not self._keep_alive and not self._has_subs():
                            return
                        continue
                    idle_ticks = 0
                    if item is None:
                        break
                    self._publish_raw(item)
            finally:
                try:
                    bridge.unwatch_events(q)
                except Exception:  # noqa: BLE001
                    pass
            self._publish({'type': 'resync', 'reason': 'bridge-down',
                           'contractVersion': CONTRACT_VERSION})
            if not self._keep_alive and not self._has_subs():
                with self._lock:
                    self._thread = None
            time.sleep(2)

    # -- 翻译与分发 --

    def _publish_raw(self, raw):
        try:
            with self._lock:
                events = self._state.normalize(raw)
                stamped = []
                for ev in events:
                    self._seq += 1
                    ev = dict(ev)
                    ev['contractVersion'] = CONTRACT_VERSION
                    ev['seq'] = self._seq
                    ev['at'] = _now()
                    self._buffer.append(ev)
                    stamped.append(ev)
                subs = list(self._subs)
        except Exception:  # noqa: BLE001 — 单条脏事件不能打断整条流
            return
        for sub in subs:
            for ev in stamped:
                sub.put(ev)
        # 提醒音在这一层发：域事件已经归一好，判断口径与端上共用同一份契约，
        # 不另写一套"什么算完成"的规则（见 turn_chime 模块注释）。
        for ev in stamped:
            _chime(ev)

    def _publish(self, ev):
        with self._lock:
            self._seq += 1
            ev = dict(ev)
            ev.setdefault('contractVersion', CONTRACT_VERSION)
            ev['seq'] = self._seq
            ev.setdefault('at', _now())
            self._buffer.append(ev)
            subs = list(self._subs)
        for sub in subs:
            sub.put(ev)

    def subscribe(self, since=None):
        """订阅新事件。返回 (sub, 补发列表, resync 原因或 None)。

        since 给了就按缓冲区续传；比缓冲区最旧一条还旧就别猜了，回 resync。
        resync 带原因（since-too-old / since-ahead），日志和 logcat 里能直接看出是哪一种。
        """
        self.start()
        with self._lock:
            replay = []
            resync = None
            if since is not None:
                oldest = self._buffer[0]['seq'] if self._buffer else self._seq + 1
                # since 比缓冲最旧还旧＝补不齐，回 resync（原有口径）。
                # since 比 _seq 还新＝端的上一手是**重启前**的进程序号（守护重启后 seq 从 1 重来），
                # 这种订阅永远等不到 seq>since 的事件：连接照样握手成功、心跳照样跳，却一条业务
                # 事件都不发，端上忙着看还停在忙、呼吸灯一直闪（2026-11-18 用户报）。
                # 序号只可能向前走，认得比当前还新的序号只能是跨了进程，必须回 resync 让它重建。
                if since > self._seq:
                    resync = 'since-ahead'
                elif since + 1 < oldest:
                    resync = 'since-too-old'
                else:
                    replay = [e for e in self._buffer if e['seq'] > since]
            sub = _Sub()
            self._subs.add(sub)
            return sub, replay, resync

    def _has_subs(self):
        with self._lock:
            return bool(self._subs)

    def unsubscribe(self, sub):
        with self._lock:
            self._subs.discard(sub)

    def snapshot(self):
        """深拷贝式快照：把此刻每个会话的真状态 + 序号一次给全。"""
        self.start()
        with self._lock:
            snap = self._state.snapshot()
            snap['seq'] = self._seq
        return snap

    @property
    def seq(self):
        return self._seq


_HUB = None
_HUB_LOCK = threading.Lock()


def hub():
    global _HUB
    if _HUB is None:
        with _HUB_LOCK:
            if _HUB is None:
                _HUB = Hub()
    return _HUB
