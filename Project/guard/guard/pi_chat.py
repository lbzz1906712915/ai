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
import hashlib
import json
import pathlib
import queue
import re
import subprocess
import threading
import time
import urllib.request
import collections
import uuid

from . import config, log
from .pibridge import launch_env  # repair.py 沿用同一份 pi 环境构造，不再两处维护

PROMPT_TIMEOUT = 600      # prompt 命令受理响应超时（ack 秒回，这里只是兜底）
CMD_TIMEOUT = 30          # 普通命令（切会话、set_model）的响应超时
ABORT_CMD_TIMEOUT = 3     # 打断命令（abort_bash/abort）的响应超时：pi 正忙时不回 ack，
                          # 等满普通超时会把接口拖过 App 的 15 秒 HTTP 读超时（见 abort_turn）
IDLE_PING = 5             # 等待期间每 5 秒产出一条 ping，供 SSE 心跳穿透空闲
TURN_MAX_LIFE = 4 * 3600  # 一轮最长寿命兜底：轮次收尾的唯一权威信号是 agent_settled，
                          # pi 跑长任务静默十几分钟合法，绝不能按 600s 掐（2026-10-29 修复：
                          # 旧值把长轮次误杀成 error，后续输出对用户永久不可见）
TITLE_MAX = 40            # 会话标题取首条用户消息的截断长度

# ---- 输出触顶续跑（2026-11-05）----
# 单次回答的 max_tokens 由 Pi 模型库的 maxTokens 决定（tokenhub 那条曾缺配、落到默认
# 16K，reasoning 一长就把正文挤光）；即便配足，超长任务仍可能一次写不完。
# 轮次以 stopReason='length' 自然收尾时，不把"半截活"当完成：直接再发一条续跑指令，
# 在同一轮次里接着干，事件续进同一缓冲，App 看到的是连贯输出。
CONTINUE_MAX = 3          # 单轮因输出触顶自动续跑上限（防止靠续命无限循环）
CONTINUE_PROMPT = ('【自动续跑】上一条回答因输出长度上限被截断，正文没写完。'
                   '直接接着完成剩余工作，不要重复已完成的内容；'
                   '若任务实际已完成，给用户一句简短总结收尾。')

# ---- 轮次保险丝（2026-11-02，三层通用防护，替代逐例加禁令）----
# 层1 预算熔断：不枚举坏行为，超限即先提醒后打断（23:45 那次 185 事件不自收敛循环的直接答案）。
# 层2 循环检测：同一 (工具+参数指纹) 在滑动窗口内重复出现 = 原地打转，与任务内容无关的通用信号。
# 层3 自指延迟：pi 扩展拦下"重启守护自己"的命令并写 pending 文件，轮次收尾后守护再应用——
#    环永远闭不上，因为重启被移出了循环体（systemd NeedRestart 模式）。
TOOL_WARN, TOOL_HARD = 100, 200          # 单轮工具调用数：提醒 / 硬熔断
EVENT_HARD = 3000                        # 单轮事件数硬熔断
WALL_WARN, WALL_HARD = 90 * 60, 150 * 60  # 挂钟：提醒 / 硬熔断（秒）
LOOP_WINDOW, LOOP_WARN, LOOP_HARD = 12, 4, 6  # 指纹滑动窗口 / 第几次重复提醒 / 打断
                                              # （同一工具+同参数：正常重试/校验会重复两三次，6 次即原地打转）
RESUME_MAX = 2                        # 保险丝打断后同一任务链自动续跑上限（防真跑飞靠续命无限循环）
# 与 pi 扩展 self-guard.ts 的 pendingPath() 必须一致：统一放 ~/AI/.tmp（用户临时文件规约）
PENDING_RESTART_PATH = pathlib.Path.home() / 'AI' / '.tmp' / 'pi-pending-restart.jsonl'


class PiChatError(Exception):
    """桥层错误：命令失败、进程退出、会话文件不可读等，统一由上层转成 error 事件/502。"""


# ---- 用户当前聊天模型选择（2026-11-03 用户定：定时任务跟着 App 选的模型走）----
# App 模型页换模型时推一次，聊天请求带 provider/model 时也顺手记一次；
# 提炼等无人值守任务优先用它，不再继承 Pi 全局默认（默认那个可能额度已耗尽）。
MODEL_SELECTION_PATH = config.STATE_DIR / 'pi_model_selection.json'


def set_model_selection(provider, model):
    """记录用户当前选择；两者都非空才记，写失败不打扰聊天主流程。"""
    p, m = (provider or '').strip(), (model or '').strip()
    if not p or not m:
        return
    try:
        MODEL_SELECTION_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = MODEL_SELECTION_PATH.with_name(MODEL_SELECTION_PATH.name + '.tmp')
        tmp.write_text(json.dumps({'provider': p, 'model': m}), encoding='utf-8')
        tmp.replace(MODEL_SELECTION_PATH)
    except OSError:
        pass


def get_model_selection():
    """(provider, model)；没有记录返回 None。"""
    try:
        o = json.loads(MODEL_SELECTION_PATH.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    p, m = o.get('provider'), o.get('model')
    return (p, m) if p and m else None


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


def friendly_error(raw):
    """把模型/供应商的原始报错翻成普通用户看得懂的大白话。

    上游原文长这样（tokenhub 额度用尽）：
        403: {"code":"model_forbidden","message":"您当前请求模型所对应套餐的周额度已经用尽…"}
    直接端上展示等于把 JSON 甩给用户。这里统一出口：能识别的错误码给一句人话，
    认不出的原样透传（本身已是中文短句的，如"等待 pi 回答超时"）。
    """
    s = (raw or '').strip()
    if not s:
        return '出了点问题，请稍后重试。'
    code = ''
    msg = ''
    body = s
    if ':' in s and s.split(':', 1)[0].strip().isdigit():
        body = s.split(':', 1)[1].strip()
    if body.startswith('{'):
        try:
            obj = json.loads(body)
            if isinstance(obj, dict):
                code = str(obj.get('code') or obj.get('type') or '')
                msg = str(obj.get('message') or '')
        except ValueError:
            pass
    low = (code + ' ' + s).lower()
    # 本地 AI 引擎（pi 桥）不响应，跟模型服务慢是两回事，别混成一句话：
    # 前者要用户找这台电脑，后者要用户等服务商。
    if 'pi 响应超时' in s or 'pi 进程' in s or 'pi 桥' in s or 'pi rpc' in low:
        return '这台电脑上的 AI 引擎没响应，暂时没法开始回答。请稍后再试，或检查守护服务是否还在运行。'
    if 'model_forbidden' in low or '额度' in msg or 'quota' in low or 'insufficient_quota' in low:
        return '这个模型的套餐额度已经用完了，暂时没法回答。可以到「模型」页换一个模型，或等额度刷新后再试。'
    if 'rate_limit' in low or 'too many request' in low:
        return '请求太频繁了，等一会儿再试。'
    if 'unauthorized' in low or 'invalid_api_key' in low or 'authentication' in low:
        return '模型服务的密钥无效或已过期，需要在「模型」页重新选一个可用模型。'
    if 'connection' in low and 'error' in low:
        return '连不上模型服务，多半是这台电脑的网络或服务商那边出问题了，稍后重试；反复出现就换一个模型试试。'
    if 'timeout' in low or '超时' in s:
        return '模型服务响应超时了，可以再试一次。'
    if msg:
        return msg
    return s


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
    pending_error = None   # 待回填的失败记录（位置要对：出错就在那一条之后）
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
        if role == 'assistant' and m.get('stopReason') == 'error':
            # 失败的这一轮：正文是空的，只有 errorMessage。以前这里直接跳过，
            # 端上历史里就没有任何"这轮失败了"的记录，重连/回填时错误提示整条消失
            # （2026-11-03 用户报"守护APP报错却不显示错误信息"）。
            # Pi 对同一轮会重试多次（可能连着好几条同样的 error），
            # 只保留最后一条，界面上就是一行错误说明，不刷屏。
            pending_error = {'role': 'error', 'text': friendly_error(m.get('errorMessage')),
                             'createdAt': created}
            continue
        if pending_error:
            # 错误行属于它所在的那一轮：新用户提问开始前落地；同轮后来又成功回答了，
            # 就把这条错误撤掉（重试成功不该留一条报错吓人），与实时流的判据一致。
            if role == 'user':
                messages.append(pending_error)
            pending_error = None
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
    if pending_error:   # 失败发生在本轮最后：补上，别丢
        messages.append(pending_error)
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


class _TextStream:
    """流式文本的空白过滤：丢掉纯空白内容块与首尾空白。

    根因（2026-11-04）：模型每轮工具调用前都会夹一个只含 '\\n\\n' 的 text 块，
    守护把 text_delta 原样转成 delta 事件，端上又无条件累加，于是回复气泡里
    堆出一片片空白，把插在其上方的「工作过程」抽屉顶出视野。历史回放路径用
    _text_of(...).strip() 过滤过空白，所以只有流式路径有这症状——两边口径不一致。
    这里在事件层按 assistant 消息做同样的处理：消息内空白先扣着，等下一段正文
    到了再补发（保序），消息开头的空白直接丢，消息结尾的空白永不补发。
    """

    def __init__(self):
        self._emitted = False   # 本条消息是否已经发过正文
        self._pending_ws = ''   # 扣着的空白，等下一段正文来了再补发

    def reset(self):
        """新的一条 assistant 消息开始：状态归零（空白不跨消息累积）。"""
        self._emitted = False
        self._pending_ws = ''

    def feed(self, text):
        """喂一段增量文本，返回该发出去的部分（可能为空串）。"""
        if not text:
            return ''
        if not self._emitted:
            body = text.lstrip()
            if not body:
                self._pending_ws += text
                return ''
            self._emitted = True
            self._pending_ws = ''
            text = body
        body = text.rstrip()
        if not body:
            self._pending_ws += text
            return ''
        out = self._pending_ws + body
        self._pending_ws = text[len(body):]
        return out


def _map_event(msg, stream=None):
    """pi 事件 → 对外事件；不认识的（turn/queue/compaction 等）忽略。

    stream 是本轮的 _TextStream：assistant 消息开始时重置，文本增量过空白过滤。
    """
    t = msg.get('type')
    if t == 'message_start':
        # 一条 assistant 消息开始：重置空白过滤状态，避免上一条的尾巴漏到下一条
        m = msg.get('message') or {}
        if m.get('role') == 'assistant' and stream is not None:
            stream.reset()
        return []
    if t == 'message_update':
        ae = msg.get('assistantMessageEvent') or {}
        kind = ae.get('type')
        if kind == 'text_delta' and ae.get('delta'):
            text = ae['delta']
            if stream is not None:
                text = stream.feed(text)
            if not text:
                return []
            return [('delta', {'text': text})]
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
    if t == 'compaction_end':
        return [('notice', {'text': '上下文已自动压缩（Pi 内置 compaction），对话继续'})]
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

            def _send(prompt_text):
                try:
                    holder['data'] = bridge.send_command({'type': 'prompt', 'message': prompt_text},
                                                          PROMPT_TIMEOUT)
                except Exception as exc:  # noqa: BLE001 — 线程边界，异常经 holder 回传
                    holder['error'] = exc
                finally:
                    finished.set()

            threading.Thread(target=_send, args=(text,), daemon=True, name='pi-rpc-prompt').start()
            ack = None
            deadline = time.monotonic() + TURN_MAX_LIFE
            settled = False
            aborted = False
            model_error = ''
            last_stop = ''      # 本轮最后一条 assistant 消息的 stopReason
            continuations = 0   # 输出触顶后已自动续跑的次数
            stream = _TextStream()   # 本轮文本空白过滤（按 assistant 消息重置）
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
                if item.get('type') == 'message_end':
                    # 模型 API 报错（如 403 额度用尽）Pi 只经 message_end 落地：
                    # 最后一条 assistant 消息 stopReason='error' + errorMessage，
                    # 不发 message_update/error。不接住它，轮次会带 done('settled')
                    # 静默收尾，把失败报成成功（2026-11-03 tokenhub 额度耗尽实锤）。
                    # 只记状态不立刻抛：Pi 对可重试错误会自动重试，重试成功的
                    # 正常 message_end 会把这里清掉。
                    m = item.get('message') or {}
                    if m.get('role') == 'assistant':
                        last_stop = m.get('stopReason') or ''
                        model_error = ((m.get('errorMessage') or '模型调用失败')
                                       if m.get('stopReason') == 'error' else '')
                for ev in _map_event(item, stream):
                    if ev[0] == 'error':
                        raise PiChatError(ev[1].get('message') or '模型调用失败')
                    yield ev
                if item.get('type') == 'agent_settled':
                    settled = True
                    aborted = bool(item.get('aborted'))
                    finished.wait(timeout=IDLE_PING)  # 等受理响应落账，取 disposition/错误
                    ack = holder
                    # 输出被 token 上限截断（stopReason='length'）：轮次虽自然收尾，
                    # 任务多半只做了一半（2026-11-05：16K 预算被 reasoning 吃满，
                    # 正文只剩空行，长任务在思考阶段被掐断）。直接续跑，不假装完成。
                    if last_stop == 'length' and not aborted and continuations < CONTINUE_MAX:
                        continuations += 1
                        log.get_logger().info(
                            f'输出触顶续跑：会话 {sid[:8]} 第 {continuations} 次自动继续')
                        holder = {}
                        finished.clear()
                        last_stop = ''
                        settled = False
                        stream.reset()
                        threading.Thread(target=_send, args=(CONTINUE_PROMPT,),
                                         daemon=True, name='pi-rpc-prompt').start()
                        continue
                    break
            if ack and ack.get('error'):
                raise ack['error']
            if model_error and not aborted:
                # 轮子最后一条 assistant 消息是模型错误：如实报 error，绝不发 done。
                # message 给普通用户看（已翻成大白话），detail 留原始报文给排查。
                yield ('error', {'message': friendly_error(model_error),
                                 'detail': model_error, 'sessionId': sid})
                return
            disposition = ((ack or {}).get('data') or {}).get('disposition') or ''
            stop = disposition or ('aborted' if aborted else ('settled' if settled else 'unknown'))
            if last_stop == 'length' and not aborted:
                # 续跑次数用尽仍触顶：如实标明被截断，别把半截活报成自然结束
                stop = 'length'
            yield ('done', {'stopReason': stop, 'sessionId': sid})
        finally:
            bridge._prompt_lock.release()
    except Exception as exc:  # noqa: BLE001 — 生成器出口统一转 error 事件，SSE 不断流
        yield ('error', {'message': friendly_error(str(exc) or exc.__class__.__name__),
                         'detail': str(exc)})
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
        # 保险丝状态（层1/2）：tool_count 工具调用计数；recent_tools 最近工具指纹滑窗；
        # breach 已触发硬熔断的原因；warned 已发过软提醒
        self.started_at = time.monotonic()
        self.tool_count = 0
        self.recent_tools = collections.deque(maxlen=LOOP_WINDOW)
        self.breach = ''
        self.warned = False
        self.resume_count = 0       # 保险丝打断后已自动续跑的次数（上限 RESUME_MAX）
        self.abort_requested = False  # 用户按过停止：此后 pi 被拔线重拉/桥断开导致的
                                      # "引擎没响应"是打断的预期结果，要落 done/aborted 而非 error
        self.stream = _TextStream()   # 本轮文本空白过滤状态（按 assistant 消息重置）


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
    for ev in _map_event(item, turn.stream):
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
    turn.abort_requested = True
    # 先杀挂死的 bash（Pi 的 bash 跑不退出脚本会把整轮拖住），再 abort 本轮。
    # 应答超时单独放短（ABORT_CMD_TIMEOUT）：pi 正忙时不回 abort_bash 的 ack，
    # 按普通命令等满 30 秒会把接口拖到 App 的 15 秒 HTTP 超时之后——用户必然看到
    # "打断失败"，其实守护随后照样打成（2026-11-03 实测 30.2s）。打断是尽力而为：
    # 发出去、短暂等确认、拿不到就继续往下走，最后由 3 秒兜底自己落终态。
    for cmd in ({'type': 'abort_bash'}, {'type': 'abort'}):
        try:
            _bridge.send_command(cmd, ABORT_CMD_TIMEOUT)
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


def _fuse_check(turn, turn_id, event, data):
    """轮次保险丝（层1 预算 + 层2 循环检测）：软超限注入 notice 提醒收尾，硬超限打断整轮。
    只看通用信号（工具次数/事件数/时长/动作指纹重复），不枚举具体坏行为——漏掉的
    循环类型照样被预算接住。动作全部复用既有路径：notice 事件给前端、abort_turn 打断。"""
    dup = 0
    dup_name = ''
    if event == 'tool' and (data or {}).get('status') == 'started':
        turn.tool_count += 1
        dup_name = str((data or {}).get('name') or '')[:40]
        _detail = str((data or {}).get('detail') or '')
        # 循环检测两条根因修复（2026-11-04，保险丝误熔断批量出题）：
        # 1) 指纹用 detail 全文哈希，不再截前 160 字——"同模板只差尾部参数"的
        #    连续调用（校验/重试命令常见）不该算同一动作；
        # 2) detail 为空（pi 事件流对插件工具不带参数摘要，如 acp_delegate）时
        #    指纹无区分度，批量派单必然同名碰撞——此时循环检测不适用，
        #    降级交给预算层（TOOL/EVENT/WALL）兜底，不做无信号误判。
        if _detail:
            fp = '%s|%s' % (dup_name, hashlib.sha1(_detail.encode('utf-8')).hexdigest())
            turn.recent_tools.append(fp)
            dup = turn.recent_tools.count(fp)
    elapsed = time.monotonic() - turn.started_at
    hard = ('tool_budget' if turn.tool_count >= TOOL_HARD
            else 'event_budget' if len(turn.events) >= EVENT_HARD
            else 'wall_budget' if elapsed >= WALL_HARD
            else 'loop(%s x%d)' % (dup_name, dup) if dup >= LOOP_HARD else '')
    if hard and not turn.breach:
        turn.breach = hard
        _append_event(turn, 'notice', {'text': '保险丝触发（%s：%d 次工具调用 / %d 事件 / %d 分钟），压缩上下文后自动续跑'
                                            % (hard, turn.tool_count, len(turn.events), elapsed // 60)})
        # abort_turn 内部要等 3 秒响应事件，不能在事件消费线程里同步调用；
        # 打断后自动在同一会话续开一轮（Pi 上下文超限会自动 compaction），合法长任务不被误杀
        threading.Thread(target=_abort_then_resume, args=(turn, turn_id, hard), daemon=True).start()
        return
    if not turn.warned and (turn.tool_count >= TOOL_WARN or elapsed >= WALL_WARN or dup >= LOOP_WARN):
        turn.warned = True
        _append_event(turn, 'notice', {'text': '本轮已偏长（%d 次工具调用 / %d 分钟%s）。若目标已达成请立即收尾回复；'
                                            '继续无进展重复会触发自动打断'
                                            % (turn.tool_count, elapsed // 60,
                                               '；同一动作已重复 %d 次' % dup if dup >= LOOP_WARN else '')})


def _abort_then_resume(turn, turn_id, reason):
    """保险丝硬熔断的收尾动作：打断当前轮 → 同一会话自动续开一轮继续干。
    上下文压力交给 Pi 内置 auto-compaction（默认开启，超限自动压缩保留最近 2 万 token），
    守护不自己造压缩轮子，只负责"断了要接上"。同一任务链最多自动续跑 RESUME_MAX 次，
    防止真跑飞的循环靠续跑无限续命。"""
    try:
        abort_turn(turn_id=turn_id)
    except Exception as exc:  # noqa: BLE001
        log.get_logger().warning(f'保险丝 abort 失败: {exc}')
    time.sleep(2)  # 等旧轮 _run 线程把终态事件收尾落盘，再开新轮
    sid = turn.session_id
    if not sid or turn.resume_count >= RESUME_MAX:
        if sid:
            _append_event(turn, 'notice', {'text': '已达自动续跑上限（%d 次），任务链停止；如仍需继续请手动发一条消息' % RESUME_MAX})
        return
    try:
        start_turn(sid, '【自动续跑】上一轮触发守护保险丝（%s）被打断，上下文已由 Pi 自动压缩。'
                         '若任务实际已完成，直接给用户简短总结收尾；否则继续完成剩余工作，'
                         '严禁重复已完成的步骤。' % reason,
                   provider=None, model=None, request_id='', resume_count=turn.resume_count + 1)
        log.get_logger().info(f'保险丝续跑：会话 {sid} 第 {turn.resume_count + 1} 次自动继续（原因 {reason}）')
    except Exception as exc:  # noqa: BLE001
        log.get_logger().warning(f'保险丝自动续跑失败: {exc}')


def _apply_pending_restart(turn):
    """层 3 应用端：pi 扩展（self-guard）把"重启守护自身"的命令拦在执行前并写 pending 文件；
    轮次自然收尾后在这里统一应用一次——重启被移出循环体，自指环闭不上。"""
    try:
        p = pathlib.Path(str(PENDING_RESTART_PATH))
        if not p.exists():
            return
        lines = [l for l in p.read_text(encoding='utf-8').splitlines() if l.strip()]
        if not lines:
            p.unlink(missing_ok=True)
            return
        p.unlink(missing_ok=True)
        log.get_logger().info(f'轮次 {turn.turn_id} 收尾；应用 {len(lines)} 条排队的守护延迟重启')
        subprocess.Popen(['bash', '-c',
                          'sleep 2; launchctl kickstart -k gui/$(id -u)/com.guard.daemon'],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as exc:  # noqa: BLE001
        log.get_logger().warning(f'pending restart 检查失败: {exc}')


def start_turn(session_id, text, provider=None, model=None, request_id=None, resume_count=0):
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
    turn.resume_count = resume_count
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
                if event == 'error' and turn.abort_requested:
                    # 用户按了停止：pi 卡死时打断走"拔线重拉"，轮次会以"引擎没响应"报错。
                    # 这是打断的预期结果，如实落 done/aborted，别甩一张红字报错吓人
                    #（2026-11-03 修：App 端停止后出现误导性错误卡片）。
                    event, data = 'done', {'stopReason': 'aborted',
                                           'sessionId': turn.session_id}
                if _append_event(turn, event, data):
                    stop = (data or {}).get('stopReason') or ''
                    final = 'error' if event == 'error' else ('aborted' if stop == 'aborted' else 'done')
                    _save_turn_state(turn.session_id, turn_id, final)
                    _apply_pending_restart(turn)
                    break
                _fuse_check(turn, turn_id, event, data)
        except Exception as exc:  # noqa: BLE001 — 线程边界：生成器异常统一转终态 error 事件
            if turn.abort_requested:
                _append_event(turn, 'done', {'stopReason': 'aborted',
                                             'sessionId': turn.session_id})
                _save_turn_state(turn.session_id, turn_id, 'aborted')
                return
            _append_event(turn, 'error', {'message': friendly_error(str(exc) or exc.__class__.__name__),
                                          'detail': str(exc)})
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
