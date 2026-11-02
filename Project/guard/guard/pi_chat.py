"""Pi 聊天桥：把本机 `pi --mode rpc`（JSONL 命令/响应/事件协议）封装成管理面可调用能力。

三块职责（沿用原 goose_chat 的接口层事件名，App 只换路径）：
- 会话历史：Pi 的会话是 JSONL 文件（<agent目录>/sessions/--<cwd>--/<时间>_<uuid>.jsonl），
  列表/读取/删除都是纯文件操作，删除即删文件（幂等：文件不在也算成功）；
- 实时对话：经独立的 pi-bridge 服务（guard/pibridge.py，常驻持有 `pi --mode rpc`）
  转发命令与订阅事件；守护重启不再连带杀 pi（2026-10-29 解耦）；
- prompt()：以生成器逐条产出 (event, data)：session → delta/thought/tool/ping… → done|error。

Pi RPC 是"单活动会话"模型：切会话（switch_session/new_session）+ 发 prompt 必须整体串行，
用 _prompt_lock 保证同一时刻只有一轮对话在跑（手机单用户场景够用）。
"""
import fnmatch
import json
import pathlib
import queue
import re
import threading
import time
import urllib.request
import uuid

from . import config, log
from .pibridge import launch_env  # repair.py 沿用同一份 pi 环境构造，不再两处维护

PROMPT_TIMEOUT = 600      # prompt 命令受理响应超时（ack 秒回，这里只是兜底）
CMD_TIMEOUT = 30          # 普通命令（切会话、set_model）的响应超时
IDLE_PING = 5             # 等待期间每 5 秒产出一条 ping，供 SSE 心跳穿透空闲
TURN_MAX_LIFE = 4 * 3600  # 一轮最长寿命兜底：轮次收尾的唯一权威信号是 agent_settled，
                          # pi 跑长任务静默十几分钟合法，绝不能按 600s 掐（2026-10-29 修复：
                          # 旧值把长轮次误杀成 error，后续输出对用户永久不可见）
TITLE_MAX = 40            # 会话标题取首条用户消息的截断长度


class PiChatError(Exception):
    """桥层错误：命令失败、进程退出、会话文件不可读等，统一由上层转成 error 事件/502。"""


def _sessions_root():
    return pathlib.Path(config.PI_AGENT_DIR) / 'sessions'


def _iter_session_files():
    root = _sessions_root()
    if not root.exists():
        return []
    return sorted(root.glob('**/*.jsonl'))


def _find_session_file(sid):
    """按会话 id 找 JSONL 文件：先按文件名后缀（<时间>_<id>.jsonl）快配，再回头读头行。"""
    sid = (sid or '').strip()
    if not sid:
        return None
    files = _iter_session_files()
    for p in files:
        if p.stem.endswith('_' + sid):
            return p
    for p in files:
        try:
            with p.open(encoding='utf-8') as fh:
                head = json.loads(fh.readline() or '{}')
            if head.get('type') == 'session' and head.get('id') == sid:
                return p
        except (OSError, ValueError):
            continue
    return None


def _text_of(content):
    """AgentMessage.content 尽力提取纯文本：字符串直取；块数组取 text 块拼接。"""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [b.get('text', '') for b in content
                 if isinstance(b, dict) and b.get('type') == 'text' and b.get('text')]
        if parts:
            return ''.join(parts)
    return ''


def _read_entries(path):
    """读会话 JSONL 的全部条目（跳过坏行）；首条为 session header。"""
    entries = []
    with path.open(encoding='utf-8') as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                entries.append(json.loads(line))
            except ValueError:
                continue
    return entries


def list_sessions(limit=50):
    """会话列表：按文件修改时间倒序，[{id, name, updatedAt, messageCount}]。

    标题优先取 session_info 条目里的显式命名，其次首条用户消息；都没有就留空。
    """
    files = sorted(_iter_session_files(), key=lambda p: p.stat().st_mtime, reverse=True)
    out = []
    for p in files[:max(1, int(limit))]:
        try:
            entries = _read_entries(p)
        except OSError:
            continue
        header = entries[0] if entries and entries[0].get('type') == 'session' else {}
        sid = header.get('id') or p.stem.split('_')[-1]
        name = ''
        first_text = ''
        count = 0
        for e in entries[1:]:
            if e.get('type') == 'session_info' and (e.get('name') or ''):
                name = e['name']
            m = e.get('message') if e.get('type') == 'message' else None
            if isinstance(m, dict) and m.get('role') in ('user', 'assistant'):
                count += 1
                if not first_text and m.get('role') == 'user':
                    first_text = _text_of(m.get('content')).strip()
        if not name and first_text:
            name = first_text[:TITLE_MAX]
        out.append({'id': sid, 'name': name, 'updatedAt':
                    time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(p.stat().st_mtime)),
                    'messageCount': count})
    return out


def get_session(session_id, limit=200, rounds=None):
    """单会话历史：{session, messages:[{role,text,createdAt}], totalMessages}（正序，最近 limit 条）；
    rounds=N 时只回最近 N 轮（按用户提问切轮），配合 totalMessages 让端上知道还差多少。
    role 含 user/assistant/thought/tool——思考过程与工具动态按可折叠记录回放，
    行格式与流式展示一致（⚙ 执行命令：… · 完成/出错）；会话不存在返回 None。"""
    p = _find_session_file(session_id)
    if p is None:
        return None
    entries = _read_entries(p)
    header = entries[0] if entries and entries[0].get('type') == 'session' else {}
    # 先扫一遍 toolResult：工具调用是否出错按 toolCallId 回填
    tool_error = {}
    for e in entries:
        m = e.get('message') if e.get('type') == 'message' else None
        if isinstance(m, dict) and m.get('role') == 'toolResult':
            tool_error[m.get('toolCallId') or ''] = bool(m.get('isError'))
    messages = []
    for e in entries[1:]:
        m = e.get('message') if e.get('type') == 'message' else None
        if not isinstance(m, dict):
            continue
        role = m.get('role')
        if role not in ('user', 'assistant'):
            continue
        ts = m.get('timestamp')
        created = (time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(ts / 1000))
                   if isinstance(ts, (int, float)) and ts > 0 else str(e.get('timestamp') or ''))
        blocks = m.get('content') if isinstance(m.get('content'), list) else []
        if role == 'assistant':
            thinking = [b.get('thinking', '') for b in blocks
                        if isinstance(b, dict) and b.get('type') == 'thinking' and b.get('thinking')]
            if thinking:
                # 思考原文单条可达几万字（2026-10-30 用户报"历史一多 App 卡死"：一个编码任务
                # 回放 130 万字符，端上主线程渲染直接冻住）。抽屉只当摘要看，截前 200 字足够。
                txt = '\n\n'.join(thinking)
                if len(txt) > 200:
                    txt = txt[:200].rstrip() + '…'
                messages.append({'role': 'thought', 'text': txt, 'createdAt': created})
            calls = [b for b in blocks if isinstance(b, dict) and b.get('type') == 'toolCall']
            if calls:
                lines = []
                for b in calls:
                    title = _tool_title(b.get('name'))
                    detail = _tool_detail(b.get('arguments'), b.get('name'))
                    mark = '出错' if tool_error.get(b.get('id') or '') else '完成'
                    lines.append('⚙ ' + title + (f'：{detail}' if detail else '') + f' · {mark}')
                messages.append({'role': 'tool', 'text': '\n'.join(lines), 'createdAt': created})
        text = _text_of(m.get('content')).strip()  # 首尾空行去掉，回放不再出现顶部几排空白
        if text:
            messages.append({'role': role, 'text': text, 'createdAt': created})
    msgs = messages[-max(1, int(limit)):]
    msgs.extend(_queued_messages(session_id))  # 排队未发送的消息不在历史文件里：补上防端上重建丢失
    total = len(messages)
    if rounds:
        # 只回最近 N 轮（2026-10-30 用户定："不需要把所有聊天记录全拉出来，只取最近三轮"）：
        # 轮＝一次用户提问及其后的话，按 user 消息切；回包带 totalMessages，端上据此说清还差多少
        try:
            n_rounds = max(1, int(rounds))
        except (TypeError, ValueError):
            n_rounds = 3
        user_idx = [i for i, m in enumerate(msgs) if m.get('role') == 'user']
        if len(user_idx) > n_rounds:
            msgs = msgs[user_idx[-n_rounds]:]
    lst = list_sessions(limit=1000)
    session = next((s for s in lst if s['id'] == header.get('id')),
                   {'id': header.get('id') or '', 'name': '', 'updatedAt': '', 'messageCount': len(messages)})
    return {'session': session, 'messages': msgs, 'totalMessages': total}


def _queued_messages(session_id):
    """该会话仍在排队（还没拿到 _prompt_lock、未发给 pi）的轮次，补成用户消息。

    排队轮次的原文还没写进 pi 的会话文件，端上按历史重建会丢用户刚发的内容
    （2026-10-30 用户报"给第二个任务发了内容不显示"）；这里如实补一条，
    queued=true 标记未开跑。判据：未完轮 + 事件流里除 queued 外没有任何实质事件
    （'session' 一到就说明已开跑，原文随即落进会话文件，不再需要补）。"""
    sid = (session_id or '').strip()
    if not sid:
        return []
    out = []
    with _turns_lock:
        for t in _turns.values():
            if (not t.finished and t.session_id == sid and t.text
                    and all(ev == 'queued' for _, ev, _d in t.events)):
                out.append({'role': 'user', 'text': t.text, 'createdAt': '', 'queued': True})
    return out


def delete_session(session_id):
    """删除会话：删对应 JSONL 文件。幂等——文件不存在（重复删、别处已删）返回 deleted=false。

    若删的正是桥进程当前会话，先 new_session，避免桥还握着已删文件。
    """
    sid = (session_id or '').strip()
    if not sid:
        raise PiChatError('缺少会话 id')
    p = _find_session_file(sid)
    if p is None:
        return {'id': sid, 'deleted': False}
    bridge = _bridge
    if bridge.alive() and bridge.current_session_file() == str(p):
        try:
            bridge.send_command({'type': 'new_session'}, CMD_TIMEOUT)
        except PiChatError:
            pass  # 切不走不拦删除：进程随后会被丢弃该会话的引用
    try:
        p.unlink()
    except OSError as exc:
        raise PiChatError(f'删除会话文件失败: {exc}')
    return {'id': sid, 'deleted': True}


def models():
    """Pi 已配置的可用模型清单：[{provider, id, name}]（App 模型切换的数据源）。

    pi 的 get_available_models 无视 settings.json 的 enabledModels（内置 meta 的
    muse 模型在本机网络不可达），这里按同一份设置过滤，App 只列真能用的。
    """
    bridge = _bridge
    bridge.ensure()
    data = bridge.send_command({'type': 'get_available_models'}, CMD_TIMEOUT)
    patterns = None
    try:
        settings = json.loads((pathlib.Path(config.PI_AGENT_DIR) / 'settings.json')
                              .read_text(encoding='utf-8'))
        pats = settings.get('enabledModels')
        if isinstance(pats, list) and pats:
            patterns = [str(p) for p in pats]
    except (OSError, ValueError):
        pass
    out = []
    for m in (data or {}).get('models') or []:
        if not (isinstance(m, dict) and m.get('id')):
            continue
        ref = f"{m.get('provider') or ''}/{m['id']}"
        if patterns and not any(fnmatch.fnmatch(ref, p) or ref == p for p in patterns):
            continue
        out.append({'provider': m.get('provider') or '', 'id': m['id'],
                    'name': m.get('name') or m['id']})
    return out


# ---- 远程桥客户端 ----
# pi 进程由独立的 pi-bridge 服务常驻持有（guard/pibridge.py）：守护重启不再连带
# 杀 pi（2026-10-29「打开TRAE」会话中断事故后解耦）。守护经本机 HTTP 转发命令、
# 经 SSE 订阅事件；接口与原子进程版 _Bridge 一致，上层（prompt/abort/delete/models）零改动。

class _RemoteBridge:
    def __init__(self):
        self._prompt_lock = threading.Lock()  # 一轮对话整体串行（Pi 是单活动会话模型）
        self._meta_lock = threading.Lock()    # 保护 _subs/_reader
        self._subs = set()                    # 事件分发：set(Queue)
        self._reader = None                   # SSE 读取线程（单条连接，断了自动重连）
        self._base = f'http://{config.PI_BRIDGE_HOST}:{config.PI_BRIDGE_PORT}'

    # -- 生命周期 --

    def _request(self, path, payload=None, timeout=5):
        data = json.dumps(payload, ensure_ascii=False).encode('utf-8') if payload is not None else None
        req = urllib.request.Request(self._base + path, data=data,
                                     headers={'Content-Type': 'application/json'} if data else {})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode('utf-8') or '{}')

    def alive(self):
        try:
            return bool(self._request('/health', timeout=2).get('alive'))
        except Exception:
            return False

    def ensure(self):
        """确保桥服务可达并接上事件流；不可达就经托管机制拉起（幂等），等它就绪。

        pi 本体由桥懒启动：首个 /cmd 到达桥侧才真正拉起，守护这里只保证桥活着。
        """
        try:
            self._request('/health', timeout=2)
        except Exception:
            from . import proc
            proc.spawn('pi-bridge')
            deadline = time.time() + 15
            while time.time() < deadline:
                try:
                    self._request('/health', timeout=2)
                    break
                except Exception:
                    time.sleep(0.5)
            else:
                raise PiChatError('pi 桥服务未能就绪，请重试')
        self._start_reader()

    # -- 收发 --

    def send_command(self, obj, timeout):
        """经桥转发一条 RPC 命令并等响应；桥侧按 id 路由，这里只等 HTTP 回包。"""
        try:
            resp = self._request('/cmd', {'cmd': obj, 'timeout': timeout}, timeout=timeout + 10)
        except Exception as exc:
            raise PiChatError(f'pi 桥请求失败: {exc}')
        if not resp.get('ok'):
            raise PiChatError(resp.get('error') or 'pi 桥调用失败')
        return resp.get('data') or {}

    def current_session_file(self):
        try:
            return (self.send_command({'type': 'get_state'}, CMD_TIMEOUT) or {}).get('sessionFile') or ''
        except PiChatError:
            return ''

    # -- 事件订阅：单条 SSE 连接读 /events，分发到本地订阅队列 --

    def _start_reader(self):
        with self._meta_lock:
            if self._reader is not None and self._reader.is_alive():
                return
            self._reader = threading.Thread(target=self._sse_loop, daemon=True,
                                            name='pi-bridge-events')
            self._reader.start()

    def _broadcast(self, item):
        with self._meta_lock:
            qs = list(self._subs)
        for q in qs:
            q.put(item)

    def _sse_loop(self):
        fails = 0
        while True:
            try:
                # 桥每 15 秒发一行心跳注释；读超时 60 秒（旧 30 秒余量太薄，桥线程
                # 稍作停顿就掐线，2026-10-30 断联根因修复之一）
                with urllib.request.urlopen(self._base + '/events', timeout=60) as r:
                    fails = 0
                    for raw in r:
                        line = raw.decode('utf-8', 'replace').strip()
                        if not line.startswith('data:'):
                            continue  # SSE 注释心跳
                        try:
                            self._broadcast(json.loads(line[5:].strip()))
                        except ValueError:
                            pass
            except Exception as exc:
                # 瞬断先静默重连：旧版一断就广播 None 哨兵，把还在正常跑的轮次误判成
                # "pi 已退出"当场杀掉——聊天"断联"的守护侧根因（2026-10-30 修复）。
                # 只有桥本体确认不可达，才广播 None 让消费者如实收尾。
                fails += 1
                if not self.alive():
                    self._broadcast(None)
                    log.get_logger().warning(f'pi 桥事件流断开且桥不可达（{exc}），判 pi 已退出')
                else:
                    log.get_logger().warning(f'pi 桥事件流瞬断（{exc}）第 {fails} 次，静默重连')
            time.sleep(3 if fails < 5 else 10)

    def subscribe(self):
        q = queue.Queue()
        with self._meta_lock:
            self._subs.add(q)
        self._start_reader()
        return q

    def unsubscribe(self, q):
        with self._meta_lock:
            self._subs.discard(q)


_bridge = _RemoteBridge()


# pi 内置工具 → 中文动作名（App 工具行动词）；未知工具原样显示。
_TOOL_ZH = {'bash': '执行命令', 'powershell': '执行命令', 'read': '读取文件',
             'write': '写入文件', 'edit': '修改文件', 'grep': '搜索内容',
             'find': '查找文件', 'ls': '列目录', 'codemode': '调用守护工具'}

# 守护中枢（mcp-hub）暴露的工具：名字前缀 mcp__guard_hub__，展示用中文
_GUARD_TOOL_ZH = {'guard_memory_search': '检索记忆', 'guard_memory_dupcheck': '记忆查重',
                  'guard_memory_verify': '核对记忆原文', 'guard_market_query': '查行情',
                  'guard_bili_extract': '提取视频文案', 'guard_archive_digest': '归档摘要',
                  'guard_archive_ledger_get': '读提炼台账', 'guard_archive_ledger_set': '写提炼台账',
                  'guard_android_build_install': '构建装机', 'guard_android_busy_list': '查设备占用',
                  'guard_android_reconnect': '重连设备', 'guard_android_busy_set': '标记设备占用',
                  'guard_git_sync': '同步资产仓库', 'guard_secret_list': '列密钥名',
                  'guard_secret_get': '取密钥', 'guard_secret_set': '写密钥'}


def _tool_title(name):
    """工具名 → 展示标题：守护中枢工具译中文并带上接口原名（看得出调的是哪个接口），
    内置工具查表，未知保留原名。"""
    name = name or '工具'
    if name.startswith('mcp__guard_hub__'):
        short = name[len('mcp__guard_hub__'):]
        zh = _GUARD_TOOL_ZH.get(short)
        return f'{zh}（{short}）' if zh else short
    return _TOOL_ZH.get(name, name)


# codemode 代码里真正调用的接口：tools.mcp__guard_hub__guard_xxx(...)
_CALL_RE = re.compile(r'tools\.([A-Za-z0-9_]+)')


def _tool_detail(args, name=''):
    """从工具参数里取一句人能看懂的目标：接口名 / 命令内容 / 文件路径 / 搜索词。

    codemode 例外：参数只有一段 JS 代码，真正调用的接口藏在 `tools.xxx(...)` 里，
    直接提取接口名（剥掉 mcp__guard_hub__ 前缀）——「接口」那一档必须能看出调的是哪个。
    """
    if not isinstance(args, dict):
        return ''
    if name == 'codemode':
        code = args.get('code')
        if isinstance(code, str) and code.strip():
            names = []
            for m in _CALL_RE.finditer(code):
                n = m.group(1)
                if n.startswith('mcp__guard_hub__'):
                    n = n[len('mcp__guard_hub__'):]
                if n not in names:
                    names.append(n)
            if names:
                return '、'.join(names[:3]) + ('…' if len(names) > 3 else '')
        return ''
    for key in ('command', 'path', 'pattern', 'q', 'project', 'file'):
        val = args.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip().replace('\n', ' ')[:100]
    nested = args.get('search')
    if isinstance(nested, dict):
        return _tool_detail(nested)
    return ''


def _map_event(msg):
    """pi 事件 → 对外事件；不认识的（turn/queue/compaction 等）忽略。"""
    t = msg.get('type')
    if t == 'message_update':
        ae = msg.get('assistantMessageEvent') or {}
        kind = ae.get('type')
        if kind == 'text_delta' and ae.get('delta'):
            return [('delta', {'text': ae['delta']})]
        if kind == 'thinking_delta' and ae.get('delta'):
            return [('thought', {'text': ae['delta']})]
        if kind == 'error':
            err = ae.get('error') or {}
            return [('error', {'message': err.get('message') or '模型调用失败'})]
        return []
    if t == 'tool_execution_start':
        name = msg.get('toolName') or '工具'
        return [('tool', {'title': _tool_title(name), 'name': name,
                          'detail': _tool_detail(msg.get('args'), name), 'status': 'started'})]
    if t == 'tool_execution_end':
        name = msg.get('toolName') or '工具'
        return [('tool', {'title': _tool_title(name), 'name': name,
                          'detail': '', 'status': 'error' if msg.get('isError') else 'completed'})]
    return []


def prompt(session_id, text, provider=None, model=None):
    """一次对话：逐条产出 (event, data)。事件名沿用原 goose_chat 契约，另加 thought。

    provider/model 用模型库（models.db）里的值（与额度页同一份清单）；守护按
    config.PI_PROVIDER_ALIAS 翻译成 Pi 侧的 provider 名再 set_model。不给就沿用 Pi 当前选择。
    """
    bridge = _bridge
    sid = (session_id or '').strip()
    pi_provider = config.PI_PROVIDER_ALIAS.get((provider or '').strip(), (provider or '').strip())
    q = None
    try:
        # Pi 是单活动会话模型：锁被占说明前面还有任务在跑，这条排队。
        # 先吐 queued 事件让端上如实显示"已排队"，再阻塞等轮到自己
        #（轮次线程与连接无关，断线不丢，排到了自动继续）。
        if not bridge._prompt_lock.acquire(blocking=False):
            yield ('queued', {})
            bridge._prompt_lock.acquire()
        try:
            bridge.ensure()
            if not sid:
                bridge.send_command({'type': 'new_session'}, CMD_TIMEOUT)
                state = bridge.send_command({'type': 'get_state'}, CMD_TIMEOUT)
                sid = state.get('sessionId') or ''
                if not sid:
                    raise PiChatError('new_session 未返回 sessionId')
                yield ('session', {'sessionId': sid})
            else:
                path = _find_session_file(sid)
                if path is None:
                    raise PiChatError(f'会话不存在: {sid}')
                bridge.send_command({'type': 'switch_session', 'sessionPath': str(path)}, CMD_TIMEOUT)
                yield ('session', {'sessionId': sid})

            if provider and model:
                bridge.send_command({'type': 'set_model', 'provider': pi_provider, 'modelId': model},
                                    CMD_TIMEOUT)

            # 先订阅再发 prompt：快完成的轮次不能丢事件
            q = bridge.subscribe()
            holder = {}
            finished = threading.Event()

            def _send():
                try:
                    holder['data'] = bridge.send_command({'type': 'prompt', 'message': text},
                                                          PROMPT_TIMEOUT)
                except Exception as exc:  # noqa: BLE001 — 线程边界，异常经 holder 回传
                    holder['error'] = exc
                finally:
                    finished.set()

            threading.Thread(target=_send, daemon=True, name='pi-rpc-prompt').start()
            ack = None
            deadline = time.monotonic() + TURN_MAX_LIFE
            settled = False
            aborted = False
            while True:
                if time.monotonic() > deadline:
                    raise PiChatError(f'等待 pi 回答超时（{TURN_MAX_LIFE}s）')
                # prompt 响应秒回 disposition:started——它只代表"已受理"，绝不代表回答完成。
                # 轮次结束的唯一权威信号是 agent_settled；受理失败则立刻报错，不再空等。
                if finished.is_set() and holder.get('error') is not None:
                    raise holder['error']
                try:
                    item = q.get(timeout=IDLE_PING)
                except queue.Empty:
                    yield ('ping', {})
                    continue
                if item is None:
                    raise holder.get('error') or PiChatError('pi 进程已退出，请重试')
                if item.get('type') == 'response' and item.get('command') == 'abort':
                    continue
                for ev in _map_event(item):
                    if ev[0] == 'error':
                        raise PiChatError(ev[1].get('message') or '模型调用失败')
                    yield ev
                if item.get('type') == 'agent_settled':
                    settled = True
                    aborted = bool(item.get('aborted'))
                    finished.wait(timeout=IDLE_PING)  # 等受理响应落账，取 disposition/错误
                    ack = holder
                    break
            if ack and ack.get('error'):
                raise ack['error']
            disposition = ((ack or {}).get('data') or {}).get('disposition') or ''
            stop = disposition or ('aborted' if aborted else ('settled' if settled else 'unknown'))
            yield ('done', {'stopReason': stop, 'sessionId': sid})
        finally:
            bridge._prompt_lock.release()
    except Exception as exc:  # noqa: BLE001 — 生成器出口统一转 error 事件，SSE 不断流
        yield ('error', {'message': str(exc) or exc.__class__.__name__})
    finally:
        if q is not None:
            _bridge.unsubscribe(q)


# ---- 轮次缓冲：把一轮对话与 TCP 连接解耦 ----
# 手机网络瞬断只掐断 SSE 长连接，轮次本体在守护侧后台线程继续跑、事件全部落缓冲；
# 连接恢复后按 seq 续传（tail_turn），不丢事件、不重复。

TURN_RETENTION = 3600      # 终态轮次至少保留 1 小时续传窗口（2026-10-29 放宽：
                           # 手机锁屏/断网十几分钟后回来看结果的场景很常见），过期随新轮次启动顺带清理


class _Turn:
    """单轮事件缓冲：events 是 [(seq, event, data)]（seq 从 1 递增），cond 供 tail 等新事件。"""

    def __init__(self, session_id=''):
        self.cond = threading.Condition()
        self.events = []
        self.session_id = session_id  # 新会话时先空，等 'session' 事件回填真实 id
        self.finished = False       # 终态事件（done/error）已入缓冲
        self.finished_at = 0.0      # 进入终态的 monotonic 时刻，供过期清理
        self.turn_id = ''           # start_turn 注册时回填；找回路径也用它
        self.log_path = None        # 事件逐条落盘的文件（守护重启后靠它恢复缓冲）
        self.text = ''              # 本轮用户消息原文：排队未发送时供 get_session 补进历史


_turns = {}
_turns_lock = threading.Lock()
_request_index = {}  # request_id -> (turn_id, monotonic)：断连重试幂等，防同一条消息执行两遍


def get_turn(turn_id):
    """按 id 查轮次对象（不存在/已清理返回 None），供路由层存在性校验回 404。"""
    with _turns_lock:
        return _turns.get((turn_id or '').strip())


def working_sessions():
    """守护侧"工作中"真相源：{session_id: turn_id}，只含未进终态的轮次。

    新会话还没拿到 sessionId（'session' 事件未到）的轮次暂不出现在结果里。
    """
    _recover_running_turns()
    with _turns_lock:
        return {t.session_id: tid for tid, t in _turns.items()
                if not t.finished and t.session_id}


# ---- 守护重启找回：桥和 pi 不受守护重启影响，进行中的轮次必须认领回来 ----
# 台账里 state=running 的会话，问桥 /health：pi 还活着且一轮在跑 → 用落盘事件
# 重建缓冲、注册回 _turns、后台续收事件；桥空闲说明这轮在守护停机期间已收尾，
# 如实落 done；桥不可达/pi 已死则留给 session_states 的降级路径（aborted）。

TURN_EVENTS_DIR = config.PI_TURNS_PATH.parent / 'pi-turn-events'

_recover_lock = threading.Lock()
_recovered = False


def _turn_event_path(turn_id):
    return TURN_EVENTS_DIR / f'{turn_id}.jsonl'


def _bridge_health(timeout=2):
    try:
        return _bridge._request('/health', timeout=timeout)
    except Exception:
        return None


def _ingest_recovered(turn, item):
    """把一条桥消息喂给找回的轮次；返回 True 表示已到终态。"""
    tid = turn.turn_id
    if item is None:
        _append_event(turn, 'error', {'message': 'pi 进程已退出（守护重启恢复中）'})
        _save_turn_state(turn.session_id, tid, 'error')
        return True
    for ev in _map_event(item):
        if ev[0] == 'error':
            _append_event(turn, 'error', ev[1])
            _save_turn_state(turn.session_id, tid, 'error')
            return True
        _append_event(turn, ev[0], ev[1])
    if item.get('type') == 'agent_settled':
        aborted = bool(item.get('aborted'))
        _append_event(turn, 'done', {'stopReason': 'aborted' if aborted else 'settled',
                                     'sessionId': turn.session_id})
        _save_turn_state(turn.session_id, tid, 'aborted' if aborted else 'done')
        return True
    return False


def _listen_recovered(turn):
    """找回轮次的后台续收：先订阅再复查忙标记，间隙里收尾的按 done 补终态。"""
    tid = turn.turn_id
    q = _bridge.subscribe()
    try:
        h = _bridge_health()
        if not (h and h.get('alive') and h.get('busy')):
            # 订阅前这轮已经收尾：把已到达的消息取干，仍无终态就补 done
            while True:
                try:
                    item = q.get_nowait()
                except queue.Empty:
                    break
                if _ingest_recovered(turn, item):
                    return
            if not turn.finished:
                _append_event(turn, 'done', {'stopReason': 'settled', 'sessionId': turn.session_id})
                _save_turn_state(turn.session_id, tid, 'done')
            return
        deadline = time.monotonic() + TURN_MAX_LIFE
        while time.monotonic() < deadline:
            try:
                item = q.get(timeout=IDLE_PING)
            except queue.Empty:
                continue
            if _ingest_recovered(turn, item):
                return
        _append_event(turn, 'error', {'message': '守护重启恢复后等待 pi 事件超时'})
        _save_turn_state(turn.session_id, tid, 'error')
    finally:
        _bridge.unsubscribe(q)


def _turn_log_tail(turn_id):
    """读一轮事件日志：末序号 + 是否已有终态事件（done/error）。"""
    last = 0
    terminal = False
    try:
        with open(_turn_event_path(turn_id), 'r', encoding='utf-8') as f:
            for line in f:
                try:
                    seq, event, _data = json.loads(line)
                except ValueError:
                    continue
                last = max(last, int(seq))
                if event in ('done', 'error'):
                    terminal = True
    except OSError:
        pass
    return last, terminal


def _mark_orphan_interrupted(turn_id, message):
    """被重启掐断、日志里又没有终态的轮次，补一条 error 事件。

    根因（2026-10-29）：旧逻辑只要「桥在线但空闲」就当这轮已经跑完记 done，
    实际是桥/守护重启把 pi 里的这一轮杀了——App 看到 ✓ 却半截答复，像异常终止。
    这里按事件日志判断：没有 done/error 就是被掐断，明确落一条中断错误让 App 显示。
    """
    seq, terminal = _turn_log_tail(turn_id)
    if terminal:
        return False
    path = _turn_event_path(turn_id)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, 'a', encoding='utf-8') as f:
            f.write(json.dumps([seq + 1, 'error', {'message': message, 'seq': seq + 1}],
                               ensure_ascii=False) + '\n')
    except OSError:
        return False
    return True


def _recover_running_turns():
    """进程启动后第一次读"工作中"时执行一次找回（此后守护自己跟踪，不再需要）。"""
    global _recovered
    with _recover_lock:
        if _recovered:
            return
        _recovered = True
    with _state_lock:
        states = _read_states()
    running = [(sid, v) for sid, v in states.items()
               if isinstance(v, dict) and v.get('state') == 'running' and (v.get('turnId') or '')]
    # 清掉一天前的轮次事件文件（找回用不到的都是垃圾）
    try:
        cutoff = time.time() - 86400
        if TURN_EVENTS_DIR.is_dir():
            for f in TURN_EVENTS_DIR.glob('*.jsonl'):
                try:
                    if f.stat().st_mtime < cutoff:
                        f.unlink()
                except OSError:
                    pass
    except OSError:
        pass
    if not running:
        return
    health = _bridge_health()
    changed = False
    for sid, v in running:
        tid = v['turnId']
        with _turns_lock:
            if tid in _turns:
                continue  # 本进程正在跟踪的活轮次：找回只针对重启前遗留，绝不劫持在跑的轮
        if not (health and health.get('alive') and health.get('busy')):
            if health and health.get('alive'):
                # 桥在线但空闲：日志里有终态才算真跑完；没有终态就是被重启掐断的，
                # 补一条中断错误并记 aborted，App 才能如实显示"没跑完"
                if _mark_orphan_interrupted(tid, '本轮被守护重启打断，未完成，请重发'):
                    states[sid] = {**v, 'state': 'aborted', 'detail': '守护重启中断', 'at': time.time()}
                else:
                    states[sid] = {**v, 'state': 'done', 'detail': '守护停机期间已收尾',
                                   'at': time.time()}
                changed = True
            continue  # 桥不可达/pi 已死：维持原样，交给 session_states 的降级
        turn = _Turn(sid)
        turn.turn_id = tid
        turn.log_path = _turn_event_path(tid)
        try:
            with open(turn.log_path, 'r', encoding='utf-8') as f:
                for line in f:
                    try:
                        seq, event, data = json.loads(line)
                    except ValueError:
                        continue
                    turn.events.append((int(seq), event, data))
                    if event in ('done', 'error'):
                        turn.finished = True
        except OSError:
            pass
        if turn.finished:
            states[sid] = {**v, 'state': 'done', 'detail': '重启前已收尾', 'at': time.time()}
            changed = True
            continue
        with _turns_lock:
            _turns[tid] = turn
        threading.Thread(target=_listen_recovered, args=(turn,), daemon=True,
                         name=f'pi-turn-recover-{tid[:8]}').start()
        log.get_logger().info(f'守护重启后找回进行中的轮次 session={sid[:8]} turn={tid[:8]}')
    if changed:
        with _state_lock:
            _write_states(states)


# ---- 轮次状态落盘：App 退出、守护重启后仍能看出「这一轮跑完没有、是什么结果」 ----

TURN_STATE_PATH = config.PI_TURNS_PATH
_state_lock = threading.Lock()


def _read_states():
    try:
        with open(TURN_STATE_PATH, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_states(states):
    try:
        TURN_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = TURN_STATE_PATH.with_suffix('.tmp')
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(states, f, ensure_ascii=False)
        tmp.replace(TURN_STATE_PATH)
    except OSError:
        pass


def _save_turn_state(session_id, turn_id, state, detail=''):
    """记下这个会话最后一轮的状态：running / done / aborted / error。"""
    sid = (session_id or '').strip()
    if not sid:
        return
    with _state_lock:
        states = _read_states()
        states[sid] = {'turnId': turn_id, 'state': state, 'detail': detail, 'at': time.time()}
        if len(states) > 100:  # 只留最近 100 个会话的记录
            keep = sorted(states.items(), key=lambda kv: kv[1].get('at', 0))[-100:]
            states = dict(keep)
        _write_states(states)


def session_states():
    """会话 → 最后一轮状态。内存里的活轮次优先（进行中就是 running）。

    守护重启后内存没有活轮次：台账里残留的 'running' 只可能是被重启打断的，
    就地降级为 aborted 并回写，App 不会显示假"进行中"。
    """
    _recover_running_turns()
    live = working_sessions()
    with _state_lock:
        states = _read_states()
        stale = [sid for sid, v in states.items()
                 if isinstance(v, dict) and v.get('state') == 'running' and sid not in live]
        for sid in stale:
            states[sid] = {**states[sid], 'state': 'aborted', 'detail': '守护重启中断'}
        if stale:
            _write_states(states)
    for sid, tid in live.items():
        states[sid] = {'turnId': tid, 'state': 'running', 'detail': '', 'at': time.time()}
    return states


def abort_turn(turn_id=None, session_id=None):
    """打断进行中的轮次：先 abort_bash 杀掉挂死的命令，再 abort 掉这一轮模型运行。

    幂等：没有进行中的轮次也算成功（回 aborted=false）。打断后轮次以 done/aborted 收尾，
    「工作中」标记随之消失；App 退出重进也能从落盘状态看出这一轮是被人打断的。
    """
    tid = (turn_id or '').strip()
    turn = None
    with _turns_lock:
        if tid:
            turn = _turns.get(tid)
        else:
            for t_id, t in _turns.items():
                if not t.finished and (not session_id or t.session_id == session_id):
                    turn, tid = t, t_id
                    break
        if turn is None:
            return {'aborted': False, 'turnId': tid, 'message': '没有进行中的轮次'}
    # 先杀挂死的 bash（Pi 的 bash 跑不退出脚本会把整轮拖住），再 abort 本轮
    for cmd in ({'type': 'abort_bash'}, {'type': 'abort'}):
        try:
            _bridge.send_command(cmd, CMD_TIMEOUT)
        except PiChatError:
            pass
    # pi 若不回报 agent_settled（进程卡死），3 秒后由守护侧补一个终态，别让「工作中」永远挂着
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        with turn.cond:
            if turn.finished:
                break
            turn.cond.wait(timeout=0.2)
    if not turn.finished:
        _append_event(turn, 'done', {'stopReason': 'aborted', 'sessionId': turn.session_id})
    _save_turn_state(turn.session_id, tid, 'aborted')
    return {'aborted': True, 'turnId': tid, 'sessionId': turn.session_id}



def _append_event(turn, event, data):
    """入缓冲一条事件：seq 递增并注入 data 副本；返回是否终态事件（done/error）。

    同时逐条落盘（JSONL）：守护重启后据此重建这一轮的事件缓冲。
    """
    with turn.cond:
        seq = len(turn.events) + 1
        payload = dict(data) if isinstance(data, dict) else {'value': data}
        payload['seq'] = seq
        turn.events.append((seq, event, payload))
        terminal = event in ('done', 'error')
        if terminal:
            turn.finished = True
            turn.finished_at = time.monotonic()
        turn.cond.notify_all()
        if turn.log_path is not None:
            try:
                turn.log_path.parent.mkdir(parents=True, exist_ok=True)
                with open(turn.log_path, 'a', encoding='utf-8') as f:
                    f.write(json.dumps([seq, event, payload], ensure_ascii=False) + '\n')
            except OSError:
                pass
    return terminal


def start_turn(session_id, text, provider=None, model=None, request_id=None):
    """后台起一轮对话：daemon 线程跑 prompt() 生成器，逐条事件写入缓冲，返回 turn_id。

    线程与任何连接无关：SSE 断了轮次照跑照落盘，之后可随时用 tail_turn 按 seq 续传。
    request_id 幂等：客户端重发同一个 request_id（断在首事件之前的重试），
    若对应轮次还活着就直接返回旧 turn_id，绝不把同一条消息执行两遍。
    """
    request_id = (request_id or '').strip() or None
    with _turns_lock:
        # 每次开新轮顺带清理：完成超过保留窗口的旧轮出表（进行中的轮永不清）
        now = time.monotonic()
        for stale in [tid for tid, t in _turns.items()
                      if t.finished and now - t.finished_at > TURN_RETENTION]:
            _turns.pop(stale, None)
        for rid, (tid, _at) in list(_request_index.items()):
            if now - _at > TURN_RETENTION or tid not in _turns:
                _request_index.pop(rid, None)
        if request_id:
            hit = _request_index.get(request_id)
            if hit and hit[0] in _turns:
                return hit[0]

    turn = _Turn((session_id or '').strip())
    turn_id = uuid.uuid4().hex
    turn.turn_id = turn_id
    turn.text = text or ''
    turn.log_path = _turn_event_path(turn_id)
    with _turns_lock:
        _turns[turn_id] = turn
        if request_id:
            _request_index[request_id] = (turn_id, time.monotonic())

    def _run():
        try:
            for event, data in prompt(session_id, text, provider=provider, model=model):
                if event == 'ping':
                    continue  # 心跳是连接层的事：不入缓冲、不占序号
                if event == 'session':
                    # 新会话的真实 id 在这里落地：'工作中'标记按它匹配会话清单
                    turn.session_id = (data or {}).get('sessionId') or turn.session_id
                    _save_turn_state(turn.session_id, turn_id, 'running')
                if _append_event(turn, event, data):
                    stop = (data or {}).get('stopReason') or ''
                    final = 'error' if event == 'error' else ('aborted' if stop == 'aborted' else 'done')
                    _save_turn_state(turn.session_id, turn_id, final)
                    break
        except Exception as exc:  # noqa: BLE001 — 线程边界：生成器异常统一转终态 error 事件
            _append_event(turn, 'error', {'message': str(exc) or exc.__class__.__name__})
            _save_turn_state(turn.session_id, turn_id, 'error')

    threading.Thread(target=_run, daemon=True, name=f'pi-turn-{turn_id[:8]}').start()
    return turn_id


def tail_turn(turn_id, after_seq):
    """续传一轮：先重放缓冲里 seq>after_seq 的既有事件，再等新事件直到终态。

    轮次不存在 yield ('gone', {}) 即退；等待期间没有新事件每 IDLE_PING 秒产出一条
    ping（不落缓冲），供 SSE 心跳穿透空闲；看到 done/error 即返回。
    """
    turn = get_turn(turn_id)
    if turn is None:
        yield ('gone', {})
        return
    cursor = max(0, int(after_seq or 0))
    last_beat = time.monotonic()
    while True:
        with turn.cond:
            fresh = [e for e in turn.events if e[0] > cursor]
            if not fresh and not turn.finished:
                turn.cond.wait(timeout=1.0)  # 新事件 ≤1 秒接上
                fresh = [e for e in turn.events if e[0] > cursor]
            finished = turn.finished
        for seq, event, data in fresh:
            cursor = seq
            last_beat = time.monotonic()
            yield (event, data)
            if event in ('done', 'error'):
                return
        if finished:
            return  # 终态已被游标越过：轮次不会再有新事件
        if time.monotonic() - last_beat >= IDLE_PING:
            last_beat = time.monotonic()
            yield ('ping', {})
