"""Bridge 聊天桥（OpenCode 实现）：常驻 HTTP 服务，内部拉起并监督 `opencode serve`，
把它的 REST/SSE 接口透明代理给本机与局域网客户端。

与守护解耦（沿用 2026-10-29 pi-bridge 的教训）：桥是独立常驻进程
（start_new_session 拉起、守护停机不杀），守护经监督机制监测与拉起；
守护重启绝不连带杀掉 serve、打断进行中的轮次。

Bridge 命名是 CLI 无关的：这层协议代理当前由 OpenCode 实现（opencode serve），
以后换别的 CLI 只改本文件，端上契约与守护接口层（guard/bridge.py）不动。

接口（监听 BRIDGE_HOST:BRIDGE_PORT，默认 0.0.0.0:8897）：
- GET  /health -> {ok, alive:<serve 可达>, pid:<桥进程>, servePid, busy, activeSessions:[sessionID]}
  busy/activeSessions 由桥对 serve /event 的旁路跟踪得出：守护侧"工作中"标记与忙判定靠它。
- POST /internal/serve/restart -> 主动换新 serve（停 → 等 config.SERVE_RESTART_WAIT_SEC → 起），
  仅本机回环可调；守护的「每日进程换新」定时任务经此触发（serve 换新后同一班任务
  再换 bridge/practice/guard 的进程）。
- 其余任意方法/路径 -> 原样透明代理到 127.0.0.1:BRIDGE_SERVE_PORT（含 SSE 流式转发）。
  serve 鉴权（v2.2.6 起）：/api/* 要求 HTTP Basic，密码由 launch_env 注入固定值
  OPENCODE_SERVER_PASSWORD（不设则每次启动随机生成、桥无从拿到，会 401 → 监督
  误判僵死反复重拉 serve，2026-11-07 实测）；桥入站的平铺路径统一映射到 /api/*。
  只绑回环，外部访问一律经本桥，白名单是底线。

设备白名单（与管理面同一把锁 files.allowed_device）：回环来源免检；
局域网/公网来源必须带清单内 X-Android-ID（或 android_id 参数），否则一律 401。
桥能把请求直接转成对 AI 引擎的驱动（等于在本机执行命令），挂到公网后没有第二道防线。

serve 监督：懒启动 + 退出重拉 + 僵死重拉（代理请求连续失败即 ensure）；
/event 跟踪线程断线静默重连，serve 换新后自动接上。
"""
import base64
import http.client
import json
import os
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import config
from . import files
from . import platform as host


class BridgeError(Exception):
    """桥层错误：serve 启动失败、进程退出等。"""


# busy 标记的新鲜度窗口：标记只认最近 10 分钟内的活动证据。
# 断连间隙丢掉 session.idle 时，"busy"不会永久卡住——没有新事件 10 分钟后自动失效，
# 会话回到可发问状态（宁可偶发两头并发写同一会话，也不把会话永久锁死）。
EVENT_FRESH_TTL = 10 * 60

# serve 的 Basic 密码（v2.2.6 起）：固定值经 OPENCODE_SERVER_PASSWORD 传给 serve，
# 桥、serve 两边共用这一份；改这里就等于同时改 serve。用户名按 open code 约定是
# opencode（文档 /docs/server/ 的 Basic 口径，实测通过）。
SERVE_PASSWORD = 'g7Kq2vR9xNm4Tb8LsPd5WfHy1JceMu06Zi3XaOkE'
_AUTH = {'Authorization': 'Basic ' + base64.b64encode(
    f'opencode:{SERVE_PASSWORD}'.encode()).decode()}


def _serve_path(path):
    """v2.2.6 起 API 全部挂在 /api/* 下，老平铺路径回的是网页 SPA 的 HTML；
    桥的入站契约保持平铺不动，这里统一映射。已带 /api 前缀的原样透传。"""
    if path.startswith('/api/'):
        if path.startswith('/api/session/') and '/message' in path:
            path = _messages_fresh(path)
        return path
    path = '/api' + path
    return _messages_fresh(path) if (path.startswith('/api/session/')
                                     and path.split('?')[0].endswith('/message')) else path


_FORM_FIELDS = {}                 # formID -> {'keys': [key…], 'fields': [{type, custom}…], 'sid': …}
_FORM_FIELDS_LOCK = threading.Lock()


def _field_type(f):
    """v2 的 form 字段类型：question 表单里多选是 `type: "multiselect"`，单选是
    `type: "string"` 带 options。没有 `multiple` 这个键，别按旧形状猜。"""
    return (f.get('type') or '').strip() if isinstance(f, dict) else ''


def _is_multi(f):
    """这道题是否可多选：v2 的 multiselect，或（兼容旧形状）显式 multiple=true。"""
    if not isinstance(f, dict):
        return False
    return _field_type(f) == 'multiselect' or bool(f.get('multiple'))


def _field_meta(f):
    """回传播报只需要"答什么形状"：多选交字符串数组，其余交单值字符串。"""
    if not isinstance(f, dict):
        return {'multi': False, 'custom': False}
    return {'multi': _is_multi(f), 'custom': bool(f.get('custom'))}


def _form_answer_payload(keys, metas, answers):
    """旧契约按题序的 answers → v2 的 {fieldKey: 值}。

    v2 校验器（lu）：type="multiselect" 必须交字符串数组，哪怕只选一项；
    单选（type="string"）必须交字符串。压成单值/包成数组都会被
    "Expected string array / Expected string for form field" 拒收。
    """
    payload = {}
    for i, vals in enumerate((answers or [])[:len(keys)]):
        k = keys[i]
        if not k:
            continue
        meta = metas[i] if i < len(metas) and isinstance(metas[i], dict) else {}
        vals = vals if isinstance(vals, list) else [vals]
        vals = [v if isinstance(v, str) else str(v)
                for v in vals if v is not None and str(v).strip()]
        payload[k] = vals if meta.get('multi') else (vals[0] if vals else '')
    return payload
_TOOL_NAMES = {}                  # toolCallID -> 工具名（v2 的 called 事件不带名字，started 才带）
_TOOL_NAMES_LOCK = threading.Lock()

# 「用户按了停止」标记：sessionID -> 打标时刻。
# 实测（2026-11-28）：打断时引擎发的是 session.step.failed{error.type:"aborted"}
# 紧跟原生的 session.status idle + session.idle，**不发** session.execution.interrupted。
# 所以要在收到 step.failed 时打标，让随后的收尾事件带上 reason=interrupted——
# 否则提醒音会把"用户主动停掉的一轮"播成"任务完成"。
# 标记只活到该会话下一次开始干活为止（新轮次/重试），窗口只是兜底清账。
_ABORT_MARKS = {}
_ABORT_LOCK = threading.Lock()
ABORT_FRESH_SEC = 120.0


def _is_abort_error(err):
    """这个报错是不是"被打断"（用户按停止 / 引擎 abort）。

    引擎 v2 给 {type: 'aborted' / 'messageAborted', message: 'Step interrupted'}；
    不同版本措辞不一，按关键词认，别锁单一形状。
    """
    if isinstance(err, dict):
        parts = [err.get('type'), err.get('name'), err.get('message')]
    else:
        parts = [err]
    s = ' '.join(str(p) for p in parts if p).lower()
    return 'aborted' in s or 'interrupt' in s


def _mark_abort(sid):
    if not sid:
        return
    now = time.time()
    with _ABORT_LOCK:
        _ABORT_MARKS[sid] = now
        for k in [k for k, at in _ABORT_MARKS.items() if now - at > ABORT_FRESH_SEC]:
            _ABORT_MARKS.pop(k, None)


def _clear_abort(sid):
    """该会话重新开始干活了：上一轮的打断标记作废（否则会把新一轮收尾也标成打断）。"""
    with _ABORT_LOCK:
        _ABORT_MARKS.pop(sid or '', None)


def _abort_pending(sid):
    """该会话上一轮是被打断的：不消费标记——打断会连着来 status idle 和 session.idle 两条，
    两条都得标，否则后一条会被提醒音当成真收尾。清账交给下一次 busy。"""
    with _ABORT_LOCK:
        at = _ABORT_MARKS.get(sid or '')
    return at is not None and time.time() - at <= ABORT_FRESH_SEC


def _messages_v1(items):
    """会话历史 v2→v1 重排（2026-11-07 升级适配）：v2 事件式 [{type:'user'|'assistant',
    text|content:[…]…}] → 旧版 [{info:{role,…}, parts:[…]}]。其余类型（idle 等）
    不是对话内容，丢弃。"""
    out = []
    for m in items:
        if not isinstance(m, dict):
            continue
        t = m.get('type')
        if t not in ('user', 'assistant'):
            continue
        parts = []
        if t == 'user':
            parts.append({'type': 'text', 'text': m.get('text') or ''})
            for f in (m.get('files') or []):
                if isinstance(f, dict):
                    name = (f.get('name') or '').strip()
                    # 附件回放：一张图/一个文件的文件名当正文一并回填（不外泄 base64 data），
                    # 端上有气泡看得见附件用过，别只回一条干巴巴的提问（2026-11-10 加号上传）。
                    # 每个标记前带换行：bridge 侧 parts 是 ''.join 拼接，不另起行就黏在正文尾巴上
                    # 2026-11-18 用户报"图片左侧显示文"：类型与电脑侧路径一并回填——
                    # 图片写 `[图片 名字](绝对路径)`，文件写 `[附件 名字](绝对路径)`，
                    # 端上据此出「图」标并按路径点开阅读页预览；没有 source 的老记录退回老标记。
                    mime = (f.get('mime') or '').strip().lower()
                    src = f.get('source')
                    uri = (src.get('uri') or '') if isinstance(src, dict) else ''
                    path = urllib.parse.unquote(uri[len('file://'):]) \
                        if uri.startswith('file://') else ''
                    label = name or (mime or '文件')
                    if path:
                        kind = '图片' if mime.startswith('image/') else '附件'
                        parts.append({'type': 'text',
                                      'text': '\n' + f'[{kind} {label}]({path})'})
                    else:
                        parts.append({'type': 'text', 'text': '\n' + f'[附件 {label}]'})
        else:
            for c in (m.get('content') or []):
                if not isinstance(c, dict):
                    continue
                if c.get('type') == 'tool':
                    parts.append({'id': c.get('id'), 'type': 'tool',
                                  'tool': c.get('tool') or c.get('name'),
                                  'state': c.get('state') or {}})
                elif c.get('type') in ('text', 'reasoning'):
                    parts.append({'type': c.get('type'), 'text': c.get('text') or ''})
        out.append({'info': {'id': m.get('id'), 'role': t,
                             'time': m.get('time') or {},
                             'finish': m.get('finish'),
                             'error': m.get('error'),
                             # 用量与模型随行（2026-11-11）：会话水位折算靠它——
                             # assistant 每条带 tokens{input,output,reasoning,cache} 与 model
                             'tokens': m.get('tokens') or {},
                             'model': m.get('model') or {}},
                    'parts': parts})
    out.reverse()   # v2.2.6 的 /message 回新→旧（2026-11-07 实测默认仅回最新 50 条），
    return out      # 旧契约是旧→新全量，不翻正历史的展示、轮次切分与尾判定全反着来


def _messages_fresh(path):
    """/session/{id}/message 的取数口径：v2.2.6 默认只回最新 50 条且拒绝 limit>200，
    守护契约（正序全量、尾部判定取最后一条）按上限 200 取即可覆盖最近 200 条，
    再由 _messages_v1 翻回正序。带 limit 参数的请求不改（调用方自己定了口径）。"""
    base, _, query = path.partition('?')
    seg = [p for p in base.split('/') if p]
    if seg[:1] == ['api']:     # v2.2.6 起路径带 /api 前缀，段位整体后移一格（2026-11-08 实测
        seg = seg[1:]          # 没这两行 seg[0] 是 'api'，limit 永注入不上，历史只剩最新 50 条）
    if len(seg) == 3 and seg[0] == 'session' and seg[2] == 'message' \
            and 'limit' not in urllib.parse.parse_qs(query or ''):
        return base + ('?' + query + '&' if query else '?') + 'limit=200'
    return path


def _sse_rekey_line(line):
    """SSE 单行翻译：v2.2.6 事件契约 → 旧版契约（守护各消费者与端上一行不改）。

    两层活：a) 载荷键 properties→data 改回 {"id","type","properties"}；
    b) 语义翻译——会话忙闲/文本/工具/提问(form) 的事件名与形状同步回旧版
    （2026-11-07 升级事故适配，实测逐类采样后定的映射）。一行可译出多条
    （终态 = error/idle 两条）。非 JSON 行（心跳注释）原样返回；与旧版一致
    的形状（session.deleted、permission.* 等）原样透传。
    """
    s = line.strip()
    if not s.startswith(b'data:'):
        return [line]
    try:
        ev = json.loads(s[5:].strip().decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return [line]
    if not isinstance(ev, dict) or 'type' not in ev:
        return [line]
    if 'properties' in ev:
        props = ev.get('properties') or {}
    elif 'data' in ev:
        props = ev.get('data') or {}
    else:
        props = {}
    if not isinstance(props, dict):
        props = {}
    t = ev.get('type') or ''
    sid = props.get('sessionID') or ''
    out = []                               # 译出的 (type, properties) 列表

    def status(st, reason=None):
        body = {'sessionID': sid, 'status': {'type': st}}
        if reason:
            body['reason'] = reason
        out.append(('session.status', body))

    if t in ('session.execution.started', 'session.step.started'):
        _clear_abort(sid)
        status('busy')
    elif t == 'session.execution.succeeded':
        status('idle')
        out.append(('session.idle', {'sessionID': sid}))
    elif t == 'session.execution.interrupted':
        _mark_abort(sid)
        status('idle', 'interrupted')
        out.append(('session.idle', {'sessionID': sid, 'reason': 'interrupted'}))
    elif t == 'session.step.failed':
        # 用户按停止时引擎只发这一条（error.type=aborted），紧接着才是原生 idle。
        # 打标后由下面的原生收尾带上 reason，本条事件本身原样透传（端上靠它收掉"进行中"）。
        if _is_abort_error(props.get('error')):
            _mark_abort(sid)
        return [line]
    elif t == 'session.execution.failed':
        err = props.get('error')
        if err:
            out.append(('session.error', {'sessionID': sid, 'error': err}))
        status('idle')
        out.append(('session.idle', {'sessionID': sid}))
    elif t == 'session.retry.scheduled':
        status('retry')
    elif t in ('session.text.started', 'session.reasoning.started'):
        # v2 文本事件挂在整条 assistant 消息上（无 partID）；伪 partID 后缀保持
        # started/delta 配对（APP 的 partTypes 注册 + 早到 delta 冲洗依赖它）
        msg_id = (props.get('assistantMessageID') or '').strip()
        kind = 'text' if t.endswith('text.started') else 'reasoning'
        if msg_id:
            out.append(('message.part.updated',
                        {'sessionID': sid,
                         'part': {'id': f'{msg_id}:{kind}', 'type': kind}}))
    elif t in ('session.text.delta', 'session.reasoning.delta'):
        msg_id = (props.get('assistantMessageID') or '').strip()
        kind = 'text' if t.endswith('text.delta') else 'reasoning'
        delta = props.get('delta')
        if msg_id and delta:
            out.append(('message.part.delta',
                        {'sessionID': sid, 'field': '',
                         'partID': f'{msg_id}:{kind}', 'delta': delta}))
    elif t == 'session.tool.input.started':
        tool_id = props.get('id')
        name = (props.get('name') or '').strip()
        if tool_id and name:
            with _TOOL_NAMES_LOCK:
                _TOOL_NAMES[tool_id] = name
            out.append(('message.part.updated',
                        {'sessionID': sid,
                         'part': {'id': tool_id, 'type': 'tool', 'tool': name,
                                  'state': {'status': 'running'}}}))
    elif t == 'session.tool.called':
        tool_id = props.get('id')
        state = {'status': 'running', 'input': props.get('input') or {}}
        if tool_id:
            with _TOOL_NAMES_LOCK:
                name = _TOOL_NAMES.get(tool_id) or ''
            out.append(('message.part.updated',
                        {'sessionID': sid,
                         'part': {'id': tool_id, 'type': 'tool', 'tool': name,
                                  'state': state}}))
    elif t in ('session.tool.success', 'session.tool.failed'):
        tool_id = props.get('id')
        st = 'completed' if t.endswith('success') else 'error'
        if tool_id:
            with _TOOL_NAMES_LOCK:
                name = _TOOL_NAMES.get(tool_id) or ''
            out.append(('message.part.updated',
                        {'sessionID': sid,
                         'part': {'id': tool_id, 'type': 'tool', 'tool': name,
                                  'state': {'status': st}}}))
    elif t == 'form.created':
        form = props.get('form') or {}
        # v2 的 form 事件载荷只有 form 一层，sessionID 在 form 里
        fsid = (form.get('sessionID') or '').strip()
        if (form.get('metadata') or {}).get('kind') == 'question':
            fields = form.get('fields') or []
            with _FORM_FIELDS_LOCK:
                _FORM_FIELDS[form.get('id') or ''] = {
                    'keys': [f.get('key') for f in fields],
                    # 回包字段类型也记下来：多选在 v2 是 type="multiselect"，
                    # 没有 multiple 这个键（2026-11-22 用户报"多选点了就跳下一题"）
                    'fields': [_field_meta(f) for f in fields], 'sid': fsid}
            qs = []
            for f in fields:
                # title 是那行小标题（header），description 才是完整问题正文：
                # 只回 title 等于把问题正文丢掉，端上卡片就只剩一个标题
                # （2026-11-16 用户报"回答问题只显示了一个标题"）
                qs.append({'header': (f.get('title') or '').strip(),
                           'question': (f.get('description') or f.get('title') or '').strip(),
                           'key': f.get('key'),
                           'multiple': _is_multi(f),
                           'custom': bool(f.get('custom')),
                           'options': [o.get('label') if isinstance(o, dict) else o
                                       for o in (f.get('options') or [])]})
            out.append(('question.asked',
                        {'sessionID': fsid, 'id': form.get('id'), 'questions': qs}))
    elif t == 'form.replied':
        with _FORM_FIELDS_LOCK:
            entry = _FORM_FIELDS.pop(props.get('id') or '', None)
        if entry:
            # form.replied 的 answer 是 {fieldKey: [值…]}；旧契约是按题序的数组。
            keys = entry.get('keys') or []
            answer = props.get('answer') if isinstance(props.get('answer'), dict) else {}
            answers = []
            for k in (keys or []):
                vals = answer.get(k)
                if isinstance(vals, str):
                    vals = [vals]
                elif not isinstance(vals, list):
                    vals = [vals] if vals is not None else []
                answers.append([v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
                                for v in vals if not (isinstance(v, str) and not v.strip())])
            out.append(('question.replied',
                        {'sessionID': sid, 'requestID': props.get('id'),
                         'answers': answers}))
    elif t == 'form.cancelled':
        with _FORM_FIELDS_LOCK:
            _FORM_FIELDS.pop(props.get('id') or '', None)
        out.append(('question.rejected',
                    {'sessionID': sid, 'requestID': props.get('id')}))
    elif t in ('session.status', 'session.idle'):
        # 原生收尾：用户刚按过停止就给这条带上 reason=interrupted，
        # 端上语义不变（还是 idle），只是提醒音据此静默；其余情况原样透传。
        idle = (t == 'session.idle'
                or (props.get('status') or {}).get('type') == 'idle')
        if idle and sid and _abort_pending(sid):
            return [b'data: ' + json.dumps(
                {'type': t, 'properties': {**props, 'reason': 'interrupted'}},
                ensure_ascii=False).encode('utf-8')]
        return [line]
    else:
        if 'data' in ev and 'properties' not in ev:
            rebuilt = {}
            for k in ('id', 'type'):
                if k in ev:
                    rebuilt[k] = ev[k]
            rebuilt['properties'] = props
            return [b'data: ' + json.dumps(rebuilt, ensure_ascii=False).encode('utf-8')]
        return [line]
    return [b'data: ' + json.dumps({'type': tt, 'properties': pp},
                                   ensure_ascii=False).encode('utf-8') for tt, pp in out]


def launch_env():
    """拉起 opencode 子进程的环境：launchd 的 PATH 只有系统四目录，
    给它补上 homebrew 的 node（2.3.2 起 opencode 本体是原生二进制不再需要 node，
    这里只给插件/脚本兜底，老版本仍是 node 包）。

    供应商密钥从配置库（vault）取，直接注入子进程环境：opencode.json 用
    {env:NAME} 引用，密钥不写在 agent 目录里，配置库是唯一真相源
    （launchd 那份 com.bridge.env 只覆盖老的两家）。
    """
    env = os.environ.copy()
    # 插件/脚本的 node 一律用 assets 版目录；不再挂 Homebrew 前缀做兜底。
    node_dir = os.path.dirname(config.NODE_BIN)
    if os.path.exists(os.path.join(node_dir, 'node')) and node_dir not in env.get('PATH', '').split(os.pathsep):
        env['PATH'] = node_dir + os.pathsep + env.get('PATH', '')
    # serve 的 Basic 密码固定住：v2.2.6 起不设这个变量 serve 会随机生成并只打进
    # 日志，桥拿不到就 401，监督线程会误判"僵死"每 15 秒重拉一次 serve
    env['OPENCODE_SERVER_PASSWORD'] = SERVE_PASSWORD
    for env_name, key in config.provider_api_keys_by_env().items():
        if key and not env.get(env_name):
            env[env_name] = key
    return env


def _port_pids(port):
    """监听该端口的进程 pid 清单（平台适配层不可用时返回空，按原样重拉）。"""
    try:
        return host.pid_listening(port)
    except (OSError, subprocess.SubprocessError):
        return []


def _serve_get(path, timeout=5):
    """对 serve 发一个小的 GET 并解析 JSON（健康探测与就绪等待用）。"""
    conn = http.client.HTTPConnection('127.0.0.1', config.BRIDGE_SERVE_PORT, timeout=timeout)
    try:
        conn.request('GET', _serve_path(path), headers=_AUTH)
        resp = conn.getresponse()
        body = resp.read()
        return resp.status, json.loads(body.decode('utf-8') or 'null') if body else None
    finally:
        conn.close()


class _Existing:
    """对"桥重启前就活着的 serve"提供 Popen 兼容的最小句柄（认领、不拥有其生死）。"""

    def __init__(self, pid):
        self.pid = int(pid)

    def poll(self):
        return None if host.alive(self.pid) else 1

    def wait(self, timeout=None):
        """Popen 兼容：等进程真的消失。认领的实例没句柄，只能轮询。

        没有这个方法时，_stop_locked 里 `old.wait(timeout=5)` 抛 AttributeError，
        被 except 兜住后直接走 SIGKILL——认领来的 serve 永远没有优雅退出的机会。"""
        deadline = time.time() + (timeout or 0)
        while self.poll() is None:
            if timeout and time.time() >= deadline:
                raise subprocess.TimeoutExpired(str(self.pid), timeout)
            time.sleep(0.1)
        return 0


class Supervisor:
    """持有 opencode serve 子进程：懒启动 + 死了重拉 + 桥重启时认领既有实例；
    旁路跟踪各会话 busy/idle（/health 的 busy/activeSessions 数据源）。"""

    def __init__(self):
        self._start_lock = threading.Lock()
        self._proc = None
        self._sessions = {}          # sessionID -> {'status': busy|idle, 'at': 最近一次事件时刻}
        self._sessions_lock = threading.Lock()
        self._tracker_started = False

    def proc_alive(self):
        p = self._proc
        return p is not None and p.poll() is None

    def http_ok(self, timeout=2):
        """serve 端口真的能应答才算可用：进程在但端口没起来不算。"""
        try:
            status, _ = _serve_get('/session', timeout=timeout)
            return status == 200
        except Exception:  # noqa: BLE001 — 探测失败一律按不可用
            return False

    def ensure(self):
        """保证返回时 serve 可用；顺带启动事件跟踪线程。

        跟踪线程的启动必须在"serve 本来就活"这条最常见路径上也执行：
        以前它只在 serve 被重拉后才走到，桥重启认领既有 serve 后跟踪永远不跑，
        /health busy 恒 false、快照恒"没人忙"、悬空尾巴兜底还会误杀活轮次
        （2026-11-06 用户报"任务异常中断后 App 还在呼吸"的根因）。"""
        started = False
        with self._start_lock:
            if self.http_ok():
                if not self.proc_alive():
                    # 桥重启而 serve 还活着（serve 是 start_new_session、桥死它不死）：
                    # 认领既有实例继续用——进行中的轮次绝不能被"换新"掐掉。
                    pids = _port_pids(config.BRIDGE_SERVE_PORT)
                    if pids:
                        self._proc = _Existing(pids[0])
                        _log(f'认领既有 serve pid={pids[0]}')
                started = True
            else:
                self._restart_locked()
                started = True
        if started:
            self._start_tracker()

    def restart(self, wait_sec=None):
        """主动换新：停旧进程 → 等 wait_sec（默认 config.SERVE_RESTART_WAIT_SEC）→ 拉起。

        与 ensure() 的分工：ensure 只在不可用时补拉，这里不论死活都换新。用于每天凌晨
        的排班重启——长跑 serve 的内存只涨不落，凌晨换一次比白天手动重启安全。
        停与起共用 _start_lock：窗口期内进来的代理请求会阻塞到重启结束，
        随后 ensure() 看到端口已通就直接用，不会插队再拉第二个 serve。"""
        wait = config.SERVE_RESTART_WAIT_SEC if wait_sec is None else max(0.0, float(wait_sec))
        busy = self.active_sessions()
        if busy:
            _log(f'重启 serve 时仍有会话在跑：{",".join(busy)}（这些轮次会被中断）')
        with self._start_lock:
            try:
                self._restart_locked(wait_sec=wait)
            except BridgeError as exc:
                _log(f'serve 重启失败：{exc}')
                return {'ok': False, 'error': str(exc), 'waitSec': wait}
        self._start_tracker()
        _log(f'serve 已换新 pid={self._proc.pid if self.proc_alive() else None}')
        return {'ok': True, 'waitSec': wait,
                'servePid': self._proc.pid if self.proc_alive() else None}

    def _restart_locked(self, wait_sec=0):
        self._stop_locked()
        if wait_sec:
            _log(f'serve 已停止，{wait_sec:g} 秒后重新拉起')
            time.sleep(wait_sec)
        self._start_locked()

    def _stop_locked(self):
        old = self._proc
        self._proc = None
        if old is not None and old.poll() is None:
            try:
                host.terminate(old.pid)
                old.wait(timeout=5)
            except Exception:  # noqa: BLE001
                try:
                    host.terminate(old.pid, force=True)
                except Exception:  # noqa: BLE001
                    pass
        # 端口被"不是本桥亲生的"残留 serve 占着（桥崩溃重启的常见现场）：
        # 先摘掉占位进程，否则新 serve 绑不上端口、桥永远"未就绪"。
        for pid in _port_pids(config.BRIDGE_SERVE_PORT):
            if pid != os.getpid():
                _log(f'清掉占用 {config.BRIDGE_SERVE_PORT} 端口的残留 serve pid={pid}')
                try:
                    host.terminate(pid)
                    time.sleep(1)
                    host.terminate(pid, force=True)
                except OSError:
                    pass

    def _start_locked(self):
        cmd = [config.BRIDGE_BIN, 'serve', '--hostname', '127.0.0.1',
               '--port', str(config.BRIDGE_SERVE_PORT)]
        try:
            err_fh = open(config.LOGS / 'opencode-serve.log', 'ab')
        except OSError:
            err_fh = subprocess.DEVNULL
        try:
            self._proc = subprocess.Popen(
                cmd, cwd=str(config.BRIDGE_AGENT_DIR), env=launch_env(),
                stdin=subprocess.DEVNULL, stdout=err_fh, stderr=subprocess.STDOUT,
                start_new_session=True)
        except OSError as exc:
            raise BridgeError(f'opencode serve 启动失败: {exc}')
        finally:
            if err_fh is not subprocess.DEVNULL:
                try:
                    err_fh.close()
                except OSError:
                    pass
        # 等就绪：serve 起来到能应答有短暂窗口，轮询探活而不是睡固定时长
        deadline = time.time() + 15
        while time.time() < deadline:
            if self.proc_alive() and self.http_ok():
                _log(f'opencode serve 已就绪 pid={self._proc.pid}')
                return
            time.sleep(0.3)
        raise BridgeError('opencode serve 启动后未能就绪（15s）')

    # ---- /event 旁路跟踪：/health 的 busy/activeSessions 数据源 ----

    def _start_tracker(self):
        with self._start_lock:
            if self._tracker_started:
                return
            self._tracker_started = True
        threading.Thread(target=self._track_loop, daemon=True,
                         name='bridge-event-tracker').start()

    def _track_loop(self):
        while True:
            try:
                self._track_once()
            except Exception as exc:  # noqa: BLE001 — 跟踪断了就重连，绝不退出线程
                _log(f'serve 事件跟踪断开（{exc}），3 秒后重连')
            time.sleep(3)

    def _track_once(self):
        conn = http.client.HTTPConnection('127.0.0.1', config.BRIDGE_SERVE_PORT, timeout=90)
        try:
            conn.request('GET', _serve_path('/event'), headers=_AUTH)
            resp = conn.getresponse()
            if resp.status != 200:
                raise BridgeError(f'/event 回 {resp.status}')
            buf = b''
            while True:
                # 同 _relay：read(amt) 攒包会拖慢/卡死跟踪线程的 deltas，
                # 统一 read1 即收即处理
                chunk = resp.read1(4096)
                if not chunk:
                    raise BridgeError('/event 连接被服务端关闭')
                buf += chunk
                while b'\n\n' in buf:
                    block, buf = buf.split(b'\n\n', 1)
                    for line in block.split(b'\n'):
                        if line.startswith(b'data:'):
                            self._track_event(line[5:].strip())
        finally:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass

    def _track_event(self, raw):
        try:
            msg = json.loads(raw)
        except ValueError:
            return
        if not isinstance(msg, dict):
            return
        t = msg.get('type') or ''
        # v2.2.6 把载荷键 properties→data、忙闲事件改名 execution/step；两边都认
        props = msg.get('properties') or msg.get('data') or {}
        if not isinstance(props, dict):
            props = {}
        if t in ('session.execution.started', 'session.step.started'):
            t = 'session.status'
            props = {'sessionID': props.get('sessionID'), 'status': {'type': 'busy'}}
        elif t in ('session.execution.succeeded', 'session.execution.failed',
                   'session.execution.interrupted'):
            t = 'session.idle'
            props = {'sessionID': props.get('sessionID')}
        sid = props.get('sessionID') or ''
        if not sid:
            return
        now = time.monotonic()
        if t == 'session.status':
            status = (props.get('status') or {}).get('type') or ''
            if status in ('busy', 'idle'):
                with self._sessions_lock:
                    self._sessions[sid] = {'status': status, 'at': now}
        elif t == 'session.idle':
            with self._sessions_lock:
                self._sessions[sid] = {'status': 'idle', 'at': now}
        elif t == 'session.deleted':
            with self._sessions_lock:
                self._sessions.pop(sid, None)
        else:
            # 其余带会话的事件（message.*/question.* 等）都说明该会话还在活动：
            # 刷新最近活动时刻即可，不改状态——活动中的事件流是"busy 还新鲜"的证据。
            with self._sessions_lock:
                st = self._sessions.get(sid)
                if st is not None:
                    st['at'] = now

    def active_sessions(self):
        with self._sessions_lock:
            return [sid for sid, st in self._sessions.items()
                    if st['status'] == 'busy'
                    and time.monotonic() - st['at'] < EVENT_FRESH_TTL]

    def health(self):
        alive = self.http_ok()
        active = self.active_sessions() if alive else []
        return {'ok': True, 'alive': alive, 'pid': os.getpid(),
                'servePid': self._proc.pid if self.proc_alive() else None,
                'busy': bool(active), 'activeSessions': active}


_SUPERVISOR = Supervisor()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # 关掉默认 stderr 访问日志
        pass

    def _json(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _device_denied(self):
        """设备白名单校验：本机回环免校验；局域网/公网来源必须带清单内 X-Android-ID。
        与管理面同一把锁（files.allowed_device）：桥一旦挂到局域网或隧道，
        请求就能直接驱动 AI 引擎，没有这把锁等于把机器敞开。"""
        peer = self.client_address[0] if self.client_address else ''
        if peer.startswith('127.') or peer in ('::1', '[::1]'):
            return False
        query = ''
        if '?' in self.path:
            query = urllib.parse.parse_qs(self.path.split('?', 1)[1]).get('android_id', [''])[0]
        device = self.headers.get('X-Android-ID', '') or query
        if files.allowed_device(device):
            return False
        self._json(401, {'ok': False, 'error': 'device-not-allowed',
                         'message': '这台设备不在允许清单内，请求已拒绝。本机标识 %s' % (device or '未发送')})
        return True

    def do_GET(self):
        if self._device_denied():
            return
        if self.path.split('?', 1)[0] == '/health':
            self._json(200, _SUPERVISOR.health())
            return
        if self.path.split('?', 1)[0].startswith('/question/'):
            self._question_legacy()
            return
        self._proxy('GET')

    def do_POST(self):
        # 内部运维入口走自己的回环校验，不做设备白名单：手机在清单里也不能远程换引擎。
        if self.path.split('?', 1)[0] == '/internal/serve/restart':
            self._restart_serve()
            return
        if self._device_denied():
            return
        if self.path.split('?', 1)[0].startswith('/question/'):
            self._question_legacy()
            return
        self._proxy('POST')

    def _restart_serve(self):
        """把 serve 停掉、等 config.SERVE_RESTART_WAIT_SEC 秒再拉起（仅本机回环）。

        调用方是守护的「每日进程换新」定时任务与本机运维脚本；这是管理动作，
        不对外，所以不认设备白名单，只认 127.0.0.1。"""
        peer = self.client_address[0] if self.client_address else ''
        if not (peer.startswith('127.') or peer in ('::1', '[::1]')):
            self._json(403, {'ok': False, 'error': 'loopback-only', 'result': '只允许本机调用'})
            return
        result = _SUPERVISOR.restart()
        self._json(200 if result.get('ok') else 502, result)

    def _question_legacy(self):
        """v1 契约保留（2026-11-07 升级事故适配）：守护/端上仍打 POST /question/{rid}/reply|reject
        （无会话 id、按题序数组），这里查 form 注册表翻译成 v2 的
        POST /session/{sid}/form/{rid}/reply（{fieldKey: [值…]}）与 DELETE /session/{sid}/form/{rid}。
        表单没登记过（form 未在桥直连通道注册）回 502 让上游如实报错。"""
        base, _, suffix = self.path.partition('?')
        parts = [p for p in urllib.parse.urlparse(base).path.split('/') if p]
        # /question/{rid}/reply|reject
        rid = parts[1] if len(parts) > 1 else ''
        verb = parts[2] if len(parts) > 2 else ''
        length = int(self.headers.get('Content-Length') or 0)
        raw = self.rfile.read(length) if length else b''
        try:
            body = json.loads(raw.decode('utf-8')) if raw else {}
        except ValueError:
            body = {}
        with _FORM_FIELDS_LOCK:
            entry = dict(_FORM_FIELDS.get(rid) or {})
        sid, keys = entry.get('sid') or '', entry.get('keys') or []
        metas = entry.get('fields') or []
        if not sid:
            self._json(502, {'ok': False,
                             'error': f'question 请求 {rid} 不在桥的表单登记里（可能已过期，重试本轮）'})
            return
        conn = None
        try:
            _SUPERVISOR.ensure()
            conn = http.client.HTTPConnection('127.0.0.1', config.BRIDGE_SERVE_PORT, timeout=30)
            if verb == 'reply':
                payload = _form_answer_payload(keys, metas, body.get('answers'))
                conn.request('POST', f'/api/session/{urllib.parse.quote(sid, safe="")}'
                                     f'/form/{urllib.parse.quote(rid, safe="")}/reply',
                             body=json.dumps({'answer': payload}, ensure_ascii=False).encode('utf-8'),
                             headers={'Authorization': _AUTH['Authorization'],
                                      'Content-Type': 'application/json'})
                resp = conn.getresponse()
                data = resp.read()
                if 200 <= resp.status < 300:
                    self._json(200, {'requestID': rid, 'replied': True})
                else:
                    self._json(502, {'ok': False,
                                     'error': f'serve form reply {resp.status}: {data[:200]!r}'})
            else:  # reject：v2 是 DELETE /session/{sid}/form/{rid}
                conn.request('DELETE', f'/api/session/{urllib.parse.quote(sid, safe="")}'
                                       f'/form/{urllib.parse.quote(rid, safe="")}',
                             headers={'Authorization': _AUTH['Authorization']})
                resp = conn.getresponse()
                resp.read()
                if 200 <= resp.status < 300:
                    self._json(200, {'requestID': rid, 'rejected': True})
                else:
                    self._json(502, {'ok': False,
                                     'error': f'serve form delete {resp.status}'})
        except (OSError, http.client.HTTPException) as exc:
            self._json(502, {'ok': False, 'error': f'桥到 opencode serve 失败: {exc}'})
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:  # noqa: BLE001
                    pass

    def do_DELETE(self):
        if self._device_denied():
            return
        self._proxy('DELETE')

    def do_PUT(self):
        if self._device_denied():
            return
        self._proxy('PUT')

    def _proxy(self, method):
        """透明代理到 serve：普通请求整包转发，SSE（/event）分块即收即发。
        serve 不可达时 ensure 重拉一次再重试；仍失败回 502。"""
        path = self.path or '/'
        length = int(self.headers.get('Content-Length') or 0)
        body = self.rfile.read(length) if length else None
        headers = {'Authorization': _AUTH['Authorization']}
        for name in ('Content-Type', 'x-opencode-directory'):
            # x-opencode-directory 必须透传：serve 的 /session 按项目隔离，
            # 守护靠这个头把"查哪个项目的会话"带到上游（bridge.py 多项目合并）。
            if self.headers.get(name):
                headers[name] = self.headers[name]
        sse = path.split('?', 1)[0] in ('/event',)
        conn = None
        for attempt in (1, 2):
            # 上游段：连 serve、发请求。这里的失败才是"serve 挂了要重拉"。
            try:
                _SUPERVISOR.ensure()
                conn = http.client.HTTPConnection('127.0.0.1', config.BRIDGE_SERVE_PORT,
                                                  timeout=None if sse else 120)
                conn.request(method, _serve_path(path), body=body, headers=headers)
            except (OSError, http.client.HTTPException) as exc:
                if conn is not None:
                    try:
                        conn.close()
                    except Exception:  # noqa: BLE001
                        pass
                    conn = None
                if attempt == 2:
                    self._json(502, {'ok': False, 'error': f'桥到 opencode serve 失败: {exc}'})
                    return
                _log(f'代理 {method} {path} 上游失败（{exc}），重拉 serve 后重试')
                continue
            # 回写段：往客户端转发。BrokenPipe/ConnectionReset 是客户端走了
            # （SSE 尾随者断开很常见），静默收尾即可——绝不能当成 serve 故障去重拉。
            try:
                try:
                    self._relay(conn, sse)
                finally:
                    conn.close()
                return
            except (BrokenPipeError, ConnectionResetError):
                return
            except (OSError, http.client.HTTPException) as exc:
                if attempt == 2:
                    try:
                        self._json(502, {'ok': False, 'error': f'桥到 opencode serve 失败: {exc}'})
                    except OSError:
                        pass
                    return
                _log(f'代理 {method} {path} 转发中断（{exc}），重拉 serve 后重试')

    def _relay(self, conn, sse):
        resp = conn.getresponse()
        payload = resp.read() if not sse else None
        # 信封适配（先拆，后面的净化/翻译都在裸值上做）：v2.2.6 起大多数 REST 回包
        # 从裸值变成 {"data": …} 信封。只碰"有 data 键且 error 为空"的 JSON dict
        # （附带 cursor 之类分页元数据一起剪掉），其余原样转发。
        if not sse and resp.status == 200 and payload:
            try:
                doc = json.loads(payload.decode('utf-8'))
            except ValueError:
                doc = None
            if isinstance(doc, dict) and 'data' in doc and not doc.get('error'):
                payload = json.dumps(doc['data'], ensure_ascii=False).encode('utf-8')
        # 脱敏：serve 的 /provider 与 /config/providers 把各家 apiKey 原文带回来。
        # 桥对局域网设备透明代理，不能把密钥随响应漏出去——options 里的
        # apiKey/key 一律剥掉；/config/providers 客户端没人用，直接封死。
        if not sse and resp.status == 200:
            path = self.path.split('?', 1)[0]
            if path == '/config/providers':
                self._json(404, {'ok': False, 'error': '该端点不对桥外开放'})
                return
            if path == '/provider':
                try:
                    data = json.loads(payload.decode('utf-8'))
                    for p in data.get('all') or []:
                        opts = p.get('options')
                        if isinstance(opts, dict):
                            opts.pop('apiKey', None)
                            opts.pop('key', None)
                        p.pop('key', None)
                    payload = json.dumps(data, ensure_ascii=False).encode('utf-8')
                except (ValueError, AttributeError):
                    pass
            # 会话历史形状翻译（v2→v1，见 _messages_v1）：守护 get_session 不改
            if path.endswith('/message') and path.startswith('/session/'):
                try:
                    doc = json.loads(payload.decode('utf-8'))
                except ValueError:
                    doc = None
                if isinstance(doc, list):
                    payload = json.dumps(_messages_v1(doc),
                                         ensure_ascii=False).encode('utf-8')
        if sse:
            self.send_response(resp.status)
            self.send_header('Content-Type',
                             resp.getheader('Content-Type') or 'text/event-stream; charset=utf-8')
            self.send_header('Cache-Control', 'no-cache')
            self.end_headers()
            # 按缓冲行改写（JSON 跨 chunk 是常态，按包硬改会截断）
            buf = b''
            while True:
                chunk = resp.read1(4096)
                if not chunk:
                    break
                buf += chunk
                if b'\n' not in buf:
                    continue
                parts = buf.split(b'\n')
                buf = parts.pop()          # 尾段是半条 JSON，等下一包补齐再改写
                rewritten = []
                for l in parts:
                    rewritten.extend(_sse_rekey_line(l))
                if rewritten:
                    self.wfile.write(b''.join(l + b'\n' for l in rewritten))
                self.wfile.flush()
            return
        self.send_response(resp.status)
        self.send_header('Content-Type',
                         resp.getheader('Content-Type') or 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def _log(msg):
    """桥自己的日志走 stdout/stderr——由守护统一重定向到 unified-bridge.log。"""
    print(f'[{time.strftime("%Y-%m-%d %H:%M:%S")}] {msg}', flush=True)


def restart_serve(timeout=60):
    """守护侧入口：请持有 serve 的桥进程换新一次，返回 {ok, result, servePid, waitSec}。

    走本机回环 HTTP，不自建第二套进程控制——serve 的生死只在桥这一处管
    （守护直接杀端口会碰上"残留在跑但没人监督"的老问题）。"""
    url = f'http://127.0.0.1:{config.BRIDGE_PORT}/internal/serve/restart'
    req = urllib.request.Request(url, data=b'', method='POST')
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode('utf-8', 'replace')
    except Exception as exc:  # noqa: BLE001 — 桥不在/超时都是任务失败，不去猜细节
        return {'ok': False, 'result': f'桥请求失败: {exc}'}
    try:
        data = json.loads(raw)
    except ValueError:
        return {'ok': False, 'result': f'桥回包非 JSON: {raw[:120]}'}
    if not isinstance(data, dict):
        return {'ok': False, 'result': '桥回包格式异常'}
    data['ok'] = bool(data.get('ok'))
    if data['ok']:
        data['result'] = f"serve 已换新 pid={data.get('servePid')}"
    else:
        data['result'] = str(data.get('error') or data.get('result') or '重启失败')
    return data


def serve():
    server = ThreadingHTTPServer((config.BRIDGE_HOST, config.BRIDGE_PORT), Handler)
    server.daemon_threads = True
    _log(f'Bridge 桥已监听 {config.BRIDGE_HOST}:{config.BRIDGE_PORT} pid={os.getpid()} (v2.2.6-adapt)')
    _SUPERVISOR.ensure()  # 启动即拉起 serve：桥活着 = 引擎可用，不留懒启动的空窗
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    serve()
