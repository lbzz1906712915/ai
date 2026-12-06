"""聊天桥域：会话列表/详情、原生事件流、聊天域事件与快照。"""

import json
import threading
import time
import urllib.parse

from .. import bridge, snapshot
from ..http_base import request_origin


# ---- bridge/prompt 的 requestId 幂等闸 ----
# 2026-11-06 实证（api-logs/8888.log + serve 双会话 ses_e507d58…）：App 端测量到首次
# 失败后，同一 requestId 4edab41d-… 在 56ms 内两 POST，守护两次都当新消息处理，
# 同一句话开出两个会话。App 已带幂等键，守护此前没用它——这里按 requestId 去重：
# 同键重发不再碰 serve，直接回放第一次的响应；首次失败则把坑位退掉让重试真发。
_PROMPT_IDEM: dict = {}          # requestId → _PromptIdemEntry
_PROMPT_IDEM_LOCK = threading.Lock()
_PROMPT_IDEM_TTL = 600.0         # 秒：同 requestId 10 分钟内重发都算重复
_PROMPT_IDEM_WAIT = 30.0         # 秒：并发同键最多等首次落账这么久，超时放行（尾部竞态兜底）


class _PromptIdemEntry:
    __slots__ = ('t', 'done', 'payload', 'failed')

    def __init__(self):
        self.t = time.monotonic()
        self.done = threading.Event()
        self.payload = None
        self.failed = False


def _prompt_idem_enter(key):
    """幂等闸登记。返回 (回放payload | None, entry)：
    (payload, entry) → 命中重复，调用方直接 send_json 回放，不碰 serve；
    (None, entry) → 放行真发，完成时必须 _prompt_idem_settle（成功）或 _prompt_idem_fail（失败）。
    首次还在跑时同键再来：等落账（≤ _PROMPT_IDEM_WAIT）后回放；超时放行按兜底处理。
    首次失败后同键再来：坑位已退，重新登记真发（失败允许重试）。"""
    while True:
        now = time.monotonic()
        with _PROMPT_IDEM_LOCK:
            for k in [k for k, e in _PROMPT_IDEM.items() if now - e.t > _PROMPT_IDEM_TTL]:
                del _PROMPT_IDEM[k]
            e = _PROMPT_IDEM.get(key)
            if e is None:
                e = _PromptIdemEntry()
                _PROMPT_IDEM[key] = e
                return None, e
        if e.done.wait(_PROMPT_IDEM_WAIT):
            if e.failed:
                continue      # 坑位已退，登记自己的重发
            return e.payload, e
        return None, e        # 超时兜底：放行（极端竞态，罕见）


def _prompt_idem_settle(key, entry, payload):
    with _PROMPT_IDEM_LOCK:
        entry.payload = payload
    entry.done.set()


def _prompt_idem_fail(key, entry):
    """首次真发失败：退掉坑位，让同 requestId 的重试真正重发。"""
    entry.failed = True
    with _PROMPT_IDEM_LOCK:
        if _PROMPT_IDEM.get(key) is entry:
            del _PROMPT_IDEM[key]
    entry.done.set()


class BridgeApi:
    """本域路由 mixin：只放本域方法，组合由 control.Handler 完成。"""

    def _get_bridge(self, parsed):
        """本域 GET 路由；返回 True 表示已处理（含错误响应）。"""
        if parsed.path == '/api/v1/bridge/sessions':
            # Bridge 会话列表（守护 App 聊天页历史区）：经聊天桥只读会话，绝不写
            self._bridge_sessions(urllib.parse.parse_qs(parsed.query))
            return True
        elif parsed.path == '/api/v1/bridge/session':
            self._bridge_session(urllib.parse.parse_qs(parsed.query))
            return True
        elif parsed.path == '/api/v1/bridge/models':
            self._bridge_models()
            return True
        elif parsed.path == '/api/v1/bridge/model':
            from .. import bridge, tools as toolplane
            rid = self._bridge_rid()
            self.send_json(toolplane.envelope('GET /api/v1/bridge/model', rid,
                                              {'selection': bridge.get_model_selection()}))
            return True
        elif parsed.path == '/api/v1/bridge/events':
            # OpenCode 原生事件流（serve /event 原样转发）：端上状态与实时输出的唯一来源
            self._stream_bridge_events()
            return True
        elif parsed.path == '/api/v1/bridge/inbox':
            # 排队收件箱（2026-11-30）：任务在跑时又发的一条消息排在这里，
            # 当前轮次跑完 serve 按序投递；端上据此在输入框上方列出「待发」并允许撤销。
            self._bridge_inbox(urllib.parse.parse_qs(parsed.query))
            return True
        elif parsed.path == '/api/v1/chat/events':
            # 聊天域事件流：守护侧把 serve 事件归类成端无关契约（带 seq，可续传）
            self._stream_chat_events(urllib.parse.parse_qs(parsed.query))
            return True
        elif parsed.path == '/api/v1/chat/snapshot':
            self._chat_snapshot()
            return True

        return False

    def _post_bridge(self, body):
        """本域 POST 路由；返回 True 表示已处理（含错误响应）。"""
        finger_path = self.path.rstrip('/')
        if finger_path == '/api/v1/bridge/session/delete':
            # 删除会话：管理面只做参数校验与错误映射，真删在 bridge（经桥 DELETE /session/:id）。
            if not isinstance(body, dict) or not isinstance(body.get('id'), str) \
                    or not body['id'].strip():
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体要是一段 JSON：{"id": "会话 id"}'}, 400)
                return True
            from .. import bridge, tools as toolplane
            rid = self._bridge_rid()
            try:
                payload = bridge.delete_session(body['id'].strip())
            except Exception as exc:
                self.send_json(toolplane.fail(
                    'POST /api/v1/bridge/session/delete', rid,
                    toolplane.ToolError('BRIDGE_DELETE_FAILED', str(exc) or exc.__class__.__name__,
                                        502)), 502)
                return True
            self.send_json(toolplane.envelope('POST /api/v1/bridge/session/delete', rid, payload))
            return True
        if finger_path == '/api/v1/bridge/session/lock':
            # 锁定会话：锁住的会话深夜记忆提炼后仍保留原文。只管持久标记，不动会话本身。
            if not isinstance(body, dict) or not isinstance(body.get('id'), str) \
                    or not body['id'].strip() or not isinstance(body.get('locked'), bool):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体要是一段 JSON：{"id": "会话 id", "locked": true}'}, 400)
                return True
            from .. import bridge, tools as toolplane
            rid = self._bridge_rid()
            try:
                payload = bridge.lock_session(body['id'].strip(), body['locked'])
            except Exception as exc:
                self.send_json(toolplane.fail(
                    'POST /api/v1/bridge/session/lock', rid,
                    toolplane.ToolError('BRIDGE_LOCK_FAILED', str(exc) or exc.__class__.__name__,
                                        502)), 502)
                return True
            self.send_json(toolplane.envelope('POST /api/v1/bridge/session/lock', rid, payload))
            return True
        if finger_path == '/api/v1/bridge/session/fork':
            # 会话分叉：管理面只做参数校验与错误映射，真分身在 bridge（serve 原生 /session/:id/fork）。
            if not isinstance(body, dict) or not isinstance(body.get('id'), str) \
                    or not body['id'].strip():
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体要是一段 JSON：{"id": "会话 id"}'}, 400)
                return True
            from .. import bridge, tools as toolplane
            rid = self._bridge_rid()
            try:
                payload = bridge.fork_session(body['id'].strip())
            except Exception as exc:
                self.send_json(toolplane.fail(
                    'POST /api/v1/bridge/session/fork', rid,
                    toolplane.ToolError('BRIDGE_FORK_FAILED', str(exc) or exc.__class__.__name__,
                                        502)), 502)
                return True
            self.send_json(toolplane.envelope('POST /api/v1/bridge/session/fork', rid, payload))
            return True
        if finger_path == '/api/v1/bridge/compact':
            # 主动压缩上下文：管理面只做参数校验与错误映射，真压缩在 bridge（serve 原生 /session/:id/compact）。
            if not isinstance(body, dict) or not isinstance(body.get('id'), str) \
                    or not body['id'].strip():
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体要是一段 JSON：{"id": "会话 id"}'}, 400)
                return True
            from .. import bridge, tools as toolplane
            rid = self._bridge_rid()
            try:
                payload = bridge.compact_session(body['id'].strip())
            except Exception as exc:
                self.send_json(toolplane.fail(
                    'POST /api/v1/bridge/compact', rid,
                    toolplane.ToolError('BRIDGE_COMPACT_FAILED', str(exc) or exc.__class__.__name__,
                                        502)), 502)
                return True
            self.send_json(toolplane.envelope('POST /api/v1/bridge/compact', rid, payload))
            return True
        if finger_path == '/api/v1/bridge/model':
            # 记录用户当前聊天模型选择：App 模型页换模型时推一次；
            # 提炼等定时任务按它执行（GET /api/v1/bridge/model 可读回）。
            # variant（可选）是思考强度档位（low/medium/high…），跟模型一起记。
            # 三种写法要分清：字段不出现=沿用已存档位；给了档位名=换成它；
            # 给了空串=用户点的是「默认」，把档位清掉（不能当成"没意见"）。
            has_variant = isinstance(body, dict) and 'variant' in body
            variant = body.get('variant') if isinstance(body, dict) else None
            if variant is not None and not isinstance(variant, str):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': 'variant 必须是字符串（见 GET /api/v1/models 每个模型的 variants，空串=默认档）'}, 400)
                return True
            if not isinstance(body, dict) or not isinstance(body.get('provider'), str) \
                    or not isinstance(body.get('model'), str) \
                    or not body['provider'].strip() or not body['model'].strip():
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体要是一段 JSON：{"provider": "供应商 id", "model": "模型 id", '
                                           '"variant": "可选思考强度"}（provider/model 非空，见 GET /api/v1/models）'}, 400)
                return True
            from .. import bridge, tools as toolplane
            rid = self._bridge_rid()
            bridge.set_model_selection(body['provider'].strip(), body['model'].strip(),
                                       (variant or '').strip() or None,
                                       preserve=not has_variant)
            out = {'provider': body['provider'].strip(), 'model': body['model'].strip()}
            if (variant or '').strip():
                out['variant'] = variant.strip()
            self.send_json(toolplane.envelope('POST /api/v1/bridge/model', rid, out))
            return True
        if finger_path == '/api/v1/bridge/revert':
            # 撤回一条消息及之后的整段对话：真撤回在 bridge（serve 两段式 stage+commit）。
            if not isinstance(body, dict) or not isinstance(body.get('sessionId'), str) \
                    or not body['sessionId'].strip() \
                    or not isinstance(body.get('messageId'), str) or not body['messageId'].strip():
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体要是一段 JSON：{"sessionId": "会话 id", '
                                           '"messageId": "从这条起撤回"}'}, 400)
                return True
            from .. import bridge, tools as toolplane
            rid = self._bridge_rid()
            try:
                payload = bridge.revert_session(body['sessionId'].strip(), body['messageId'].strip())
            except bridge.BridgeChatError as exc:
                # 三种失败分开说：还在跑（409，等收尾再来）、会话/消息没了（404，撤回点已不存在）、
                # 其余按桥故障报。别把 serve 的 JSON 原文甩给用户。
                status = getattr(exc, 'status', None)
                busy = status == 409
                gone = status == 404
                if busy:
                    code, message, http = 'BRIDGE_SESSION_BUSY', '这一轮还在跑，等它收尾再撤回', 409
                elif gone:
                    code, message, http = 'BRIDGE_REVERT_GONE', '这条消息已经不在会话里了，刷新看看', 404
                else:
                    code, message, http = 'BRIDGE_REVERT_FAILED', (str(exc) or exc.__class__.__name__)[:300], 502
                self.send_json(toolplane.fail(
                    'POST /api/v1/bridge/revert', rid,
                    toolplane.ToolError(code, message, http)), http)
                return True
            except Exception as exc:
                self.send_json(toolplane.fail(
                    'POST /api/v1/bridge/revert', rid,
                    toolplane.ToolError('BRIDGE_REVERT_FAILED',
                                        str(exc) or exc.__class__.__name__, 502)), 502)
                return True
            self.send_json(toolplane.envelope('POST /api/v1/bridge/revert', rid, payload))
            return True
        if finger_path == '/api/v1/bridge/abort':
            # 打断进行中的轮次：参数校验在管理面，真打断在 bridge（经桥向 opencode serve 发 abort）。
            # 幂等：没有进行中的轮次也回 200（aborted=false）。
            if not isinstance(body, dict):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体要是一段 JSON，可选 sessionId'}, 400)
                return True
            session_id = body.get('sessionId') or ''
            if not isinstance(session_id, str):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': 'sessionId 必须是字符串'}, 400)
                return True
            from .. import bridge, tools as toolplane
            rid = self._bridge_rid()
            try:
                payload = bridge.abort_session(session_id=session_id.strip())
            except Exception as exc:
                self.send_json(toolplane.fail(
                    'POST /api/v1/bridge/abort', rid,
                    toolplane.ToolError('BRIDGE_ABORT_FAILED', str(exc) or exc.__class__.__name__,
                                        502)), 502)
                return True
            self.send_json(toolplane.envelope('POST /api/v1/bridge/abort', rid, payload))
            return True
        if finger_path == '/api/v1/bridge/question/reply':
            # 回答模型的提问请求：透传 serve POST /question/{requestID}/reply。
            # answers 校验：与题一一对应的数组，每项是"已选项 label + 自定义补充文本"的字符串数组。
            if not isinstance(body, dict) or not isinstance(body.get('requestID'), str) \
                    or not body['requestID'].strip():
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体要是一段 JSON：{"requestID": "que…", '
                                           '"answers": [["已选项 label", "自定义补充文本"...], ...]}'
                                           '（外层每项对应一道题，按 questions 顺序）'}, 400)
                return True
            answers = body.get('answers')
            if not isinstance(answers, list) \
                    or not all(isinstance(a, list) and all(isinstance(x, str) for x in a)
                               for a in answers):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': 'answers 必须是与提问一一对应的数组，每项是已选项 label 的'
                                           '字符串数组（自定义输入的补充文本按条追加）'}, 400)
                return True
            from .. import bridge, tools as toolplane
            rid = self._bridge_rid()
            try:
                payload = bridge.question_reply(body['requestID'].strip(), answers)
            except Exception as exc:
                self.send_json(toolplane.fail(
                    'POST /api/v1/bridge/question/reply', rid,
                    toolplane.ToolError('BRIDGE_QUESTION_FAILED', str(exc) or exc.__class__.__name__,
                                        502)), 502)
                return True
            self.send_json(toolplane.envelope('POST /api/v1/bridge/question/reply', rid, payload))
            return True
        if finger_path == '/api/v1/bridge/question/reject':
            # 拒绝（跳过）模型的提问请求：透传 serve POST /question/{requestID}/reject。
            if not isinstance(body, dict) or not isinstance(body.get('requestID'), str) \
                    or not body['requestID'].strip():
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体要是一段 JSON：{"requestID": "que…"}'}, 400)
                return True
            from .. import bridge, tools as toolplane
            rid = self._bridge_rid()
            try:
                payload = bridge.question_reject(body['requestID'].strip())
            except Exception as exc:
                self.send_json(toolplane.fail(
                    'POST /api/v1/bridge/question/reject', rid,
                    toolplane.ToolError('BRIDGE_QUESTION_FAILED', str(exc) or exc.__class__.__name__,
                                        502)), 502)
                return True
            self.send_json(toolplane.envelope('POST /api/v1/bridge/question/reject', rid, payload))
            return True
        if finger_path == '/api/v1/bridge/permission/reply':
            # 应答权限确认框：透传 serve POST /session/{sid}/permission/{perID}/reply
            # （v2.2.6 契约：单数 permission、请求体 decision，serve 回 204 空体）。
            # serve 等人工放行时（permission.asked），App 由permission.asked封装事件视图代答，
            # response=once允许一次 / always允许并记住 / reject拒绝。
            if not isinstance(body, dict) or not isinstance(body.get('sessionId'), str) \
                    or not body['sessionId'].strip() \
                    or not isinstance(body.get('permissionID'), str) \
                    or not body['permissionID'].strip():
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体要是一段 JSON：{"sessionId": "ses…", '
                                           '"permissionID": "per…", "response": "once|always|reject"}'}, 400)
                return True
            from .. import bridge, tools as toolplane
            rid = self._bridge_rid()
            try:
                payload = bridge.permission_reply(body['sessionId'].strip(),
                                                  body['permissionID'].strip(),
                                                  body.get('response') or 'once')
            except Exception as exc:
                self.send_json(toolplane.fail(
                    'POST /api/v1/bridge/permission/reply', rid,
                    toolplane.ToolError('BRIDGE_PERMISSION_FAILED', str(exc) or exc.__class__.__name__,
                                        502)), 502)
                return True
            self.send_json(toolplane.envelope('POST /api/v1/bridge/permission/reply', rid, payload))
            return True
        if finger_path == '/api/v1/bridge/inbox/remove':
            # 撤销一条还没投递的排队消息：只动收件箱，已在跑/已投递的撤不回来。
            if not isinstance(body, dict) or not isinstance(body.get('sessionId'), str) \
                    or not body['sessionId'].strip() \
                    or not isinstance(body.get('id'), str) or not body['id'].strip():
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体要是一段 JSON：{"sessionId": "ses…", "id": "msg…"}'
                                           '（id 见 GET /api/v1/bridge/inbox）'}, 400)
                return True
            from .. import bridge, tools as toolplane
            rid = self._bridge_rid()
            try:
                payload = bridge.session_inbox_remove(body['sessionId'].strip(), body['id'].strip())
            except Exception as exc:
                self.send_json(toolplane.fail(
                    'POST /api/v1/bridge/inbox/remove', rid,
                    toolplane.ToolError('BRIDGE_INBOX_FAILED', str(exc) or exc.__class__.__name__,
                                        502)), 502)
                return True
            self.send_json(toolplane.envelope('POST /api/v1/bridge/inbox/remove', rid, payload))
            return True
        if finger_path == '/api/v1/bridge/prompt':
            # Bridge 发消息：守护只转发 serve 的 prompt_async，立刻回 sessionId。
            # 输出与状态全部走 GET /api/v1/bridge/events（端上自己解析，没有二次流）。
            attach_files = body.get('files')
            if attach_files is not None and not (isinstance(attach_files, list) and all(isinstance(f, dict) for f in attach_files)):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': 'files 必须是 [{"uri": "file://…", "name": 可选}] 的数组（uri 是上传接口回包里的电脑侧绝对路径）'}, 400)
                return True
            # 正文允许为空：带上附件时只发图/文件不打字也放行（2026-11-10 聊天加号上传）
            text = body.get('text') if isinstance(body, dict) else None
            has_files = isinstance(attach_files, list) and len(attach_files) > 0
            if not isinstance(text, str) or (not text.strip() and not has_files):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体要是一段 JSON：{"text": "用户消息", "sessionId": 可选, '
                                           '"files": [{"uri": "file://…"}] 可选}，text 与 files 至少有一样'}, 400)
                return True
            sid = body.get('sessionId')
            if sid is not None and not isinstance(sid, str):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': 'sessionId 必须是字符串（省略=新会话）'}, 400)
                return True
            provider = body.get('provider')
            if provider is not None and not isinstance(provider, str):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': 'provider 必须是字符串（见 GET /api/v1/bridge/models，省略=沿用当前模型）'}, 400)
                return True
            model = body.get('model')
            if model is not None and not isinstance(model, str):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': 'model 必须是字符串（与 provider 成对，省略=沿用当前模型）'}, 400)
                return True
            variant = body.get('variant')
            if variant is not None and not isinstance(variant, str):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': 'variant 必须是字符串（思考强度档位，空串=默认档，省略=沿用已存档位）'}, 400)
                return True
            agent = body.get('agent')
            if agent is not None and agent not in ('build', 'plan'):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': 'agent 只认 build（直接执行）或 plan（只读规划），省略=沿用会话当前 agent'}, 400)
                return True
            # 投递时机（2026-11-30）：省略=steer（本轮下一次模型调用前插进去，旧行为）；
            # queue=排在当前轮次之后。端上「任务在跑又发了一条」走 queue，先进收件箱。
            delivery = body.get('delivery')
            if delivery is not None and delivery not in ('steer', 'queue'):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': 'delivery 只认 steer（本轮中途插入）或 queue（排到本轮之后），省略=steer'}, 400)
                return True
            # 聊天带模型就顺手记为"用户当前选择"：提炼等定时任务跟着它走
            from .. import bridge, tools as toolplane
            rid = self._bridge_rid()
            # 幂等闸：App 测到失败重发时会带同一个 requestId（2026-11-06 实证 56ms 双发
            # 开出两个会话）。同键重复请求在此回放第一次的响应，不再碰 serve。
            ide_key = body.get('requestId')
            ide_entry = None
            if isinstance(ide_key, str) and ide_key.strip():
                ide_key = ide_key.strip()
                replay, ide_entry = _prompt_idem_enter(ide_key)
                if replay is not None:
                    self.send_json(toolplane.envelope('POST /api/v1/bridge/prompt', rid, replay))
                    return True
            # 只有新会话才把这次的模型记为"用户当前选择"（新会话的默认）。
            # 已有会话的模型是会话自己的（2026-12-02 用户定）：带着它发消息不能
            # 悄悄改掉全局默认，否则换会话发一条就把新对话的默认模型带跑了。
            if not sid:
                bridge.set_model_selection(provider, model, variant,
                                           preserve='variant' not in body)
            try:
                payload = bridge.send_prompt(sid or '', body['text'], provider=provider,
                                             model=model, files=attach_files, agent=agent,
                                             variant=variant, delivery=delivery)
            except bridge.BridgeChatError as exc:
                if ide_entry is not None:
                    _prompt_idem_fail(ide_key, ide_entry)
                busy = '还在跑' in str(exc)
                self.send_json(toolplane.fail(
                    'POST /api/v1/bridge/prompt', rid,
                    toolplane.ToolError('BRIDGE_SESSION_BUSY' if busy else 'BRIDGE_PROMPT_FAILED',
                                        str(exc), 409 if busy else 502)),
                    409 if busy else 502)
                return True
            except Exception as exc:
                if ide_entry is not None:
                    _prompt_idem_fail(ide_key, ide_entry)
                self.send_json(toolplane.fail(
                    'POST /api/v1/bridge/prompt', rid,
                    toolplane.ToolError('BRIDGE_PROMPT_FAILED',
                                        str(exc) or exc.__class__.__name__, 502)), 502)
                return True
            if ide_entry is not None:
                _prompt_idem_settle(ide_key, ide_entry, payload)
            self.send_json(toolplane.envelope('POST /api/v1/bridge/prompt', rid, payload))
            return True
        return False

    def _bridge_rid(self):
        """聊天接口的请求号：带 X-Request-Id 就沿用，非法也照常出流（管理面不靠它拒人）。"""
        from .. import tools as toolplane
        try:
            return toolplane.request_id(self.headers)
        except toolplane.ToolError:
            return toolplane.new_request_id()


    def _bridge_sessions(self, params):
        """Bridge 最近会话列表（经聊天桥读会话）：Envelope 回包；桥不可达或读取失败 502 BRIDGE_SESSIONS_FAILED。"""
        from .. import bridge, tools as toolplane
        rid = self._bridge_rid()
        try:
            limit = max(1, min(200, int(params.get('limit', ['50'])[0])))
        except (TypeError, ValueError):
            limit = 50
        try:
            sessions = bridge.list_sessions(limit=limit)
        except Exception as exc:
            self.send_json(toolplane.fail(
                'GET /api/v1/bridge/sessions', rid,
                toolplane.ToolError('BRIDGE_SESSIONS_FAILED', str(exc) or exc.__class__.__name__, 502)), 502)
            return
        # 只管会话的名字、时间与会话级 agent：working/state 不在这里（那是事件流的职责，
        # App 从 GET /api/v1/bridge/events 实时拿，避免二手快照的滞后与谎言）。
        # 上下文水位：tokens 由桥折算，窗口先取 serve 实时目录（limit.context）、
        # 再用守护模型库兜底——都没有则不带 contextPct，端上画不了水位就保持原样；
        # compactThreshold：App 端「压缩上下文」入口阈值，10%（2026-11-11 用户定）；
        # OpenCode 自动压缩仍在窗口 85% 触发，与此无关。
        windows = {}
        try:
            windows.update(bridge.model_windows())
        except Exception:  # noqa: BLE001 — serve 目录拿不到就走模型库兜底
            pass
        try:
            from .. import model_store
            for m in model_store.list_models():
                windows.setdefault((m.get('provider'), m.get('id')), m.get('contextWindow'))
        except Exception:  # noqa: BLE001 — 模型库读不到只是水位缺省，列表照回
            pass
        for s in sessions:
            ctx = s.get('context') or {}
            window = windows.get((ctx.get('providerId'), ctx.get('modelId')))
            if s.get('compacted'):
                # 压缩完成到下一轮 assistant 消息之间：serve 里没有任何消息带压缩后的真实用量，
                # 照旧读只会显示压缩前的旧百分比（用户 2026-11-11 报"压完还占四十几"）。
                # 这段空窗按 0 显示（水位空、压缩入口收起），下一轮一到就回真实值。
                s['contextPct'] = 0
                continue
            if window and ctx.get('tokens'):
                s['contextPct'] = min(100, round(ctx['tokens'] * 100 / window))
        # 锁住的会话：端上在行首挂锁标，深夜提炼也不删它们（与回包一起给，端上不用另取一次）
        locks = set()
        try:
            from .. import opencode_sessions as osessions
            locks = osessions.locked_sessions()
        except Exception:  # noqa: BLE001 — 锁文件读不到只是没有锁标，列表照回
            pass
        for s in sessions:
            if s.get('id') in locks:
                s['locked'] = True
        self.send_json(toolplane.envelope('GET /api/v1/bridge/sessions', rid,
                                          {'sessions': sessions, 'compactThreshold': 10,
                                           'lockedSessions': sorted(locks)}))


    def _bridge_inbox(self, params):
        """排队收件箱：id 必填；缺 id 400、桥读取失败 502 BRIDGE_INBOX_FAILED。"""
        from .. import bridge, tools as toolplane
        rid = self._bridge_rid()
        sid = (params.get('id', [''])[0] or '').strip()
        if not sid:
            self.send_json(toolplane.fail(
                'GET /api/v1/bridge/inbox', rid,
                toolplane.ToolError('INVALID_REQUEST',
                                    '缺少 id（会话 id 见 GET /api/v1/bridge/sessions）', 400)), 400)
            return
        try:
            payload = bridge.session_inbox(sid)
        except Exception as exc:
            self.send_json(toolplane.fail(
                'GET /api/v1/bridge/inbox', rid,
                toolplane.ToolError('BRIDGE_INBOX_FAILED', str(exc) or exc.__class__.__name__,
                                    502)), 502)
            return
        self.send_json(toolplane.envelope('GET /api/v1/bridge/inbox', rid, payload))

    def _bridge_session(self, params):
        """Bridge 单会话历史：id 必填；缺 id 400、会话不存在 404 NOT_FOUND、桥读取失败 502。"""
        from .. import bridge, tools as toolplane
        rid = self._bridge_rid()
        sid = (params.get('id', [''])[0] or '').strip()
        if not sid:
            self.send_json(toolplane.fail(
                'GET /api/v1/bridge/session', rid,
                toolplane.ToolError('INVALID_REQUEST', '缺少 id（会话 id 见 GET /api/v1/bridge/sessions）',
                                    400)), 400)
            return
        try:
            limit = max(1, min(500, int(params.get('limit', ['200'])[0])))
        except (TypeError, ValueError):
            limit = 200
        # rounds=N：只回最近 N 轮（按用户提问切轮），配合 totalMessages 告知还差多少
        try:
            rounds = int(params.get('rounds', [''])[0])
            if rounds < 1:
                rounds = 0
        except (TypeError, ValueError):
            rounds = 0
        # roundPage=k（k>=1）：再往前翻的轮页——page1=倒数第 rounds+1..2*rounds 轮，
        # 端上「加载更早」按钮按页翻更早历史用（2026-11-08）
        try:
            round_page = max(0, int(params.get('roundPage', ['0'])[0]))
        except (TypeError, ValueError):
            round_page = 0
        try:
            data = bridge.get_session(sid, limit=limit, rounds=rounds or None, round_page=round_page,
                                      keep_running=params.get('keepRunning', [''])[0] in ('1', 'true'),
                                      all_messages=params.get('all', [''])[0] in ('1', 'true'))
        except Exception as exc:
            self.send_json(toolplane.fail(
                'GET /api/v1/bridge/session', rid,
                toolplane.ToolError('BRIDGE_SESSION_FAILED', str(exc) or exc.__class__.__name__, 502)), 502)
            return
        if data is None:
            self.send_json(toolplane.fail(
                'GET /api/v1/bridge/session', rid,
                toolplane.ToolError('NOT_FOUND', f'会话不存在: {sid}', 404)), 404)
            return
        self.send_json(toolplane.envelope('GET /api/v1/bridge/session', rid, data))


    def _bridge_models(self):
        """Bridge 可用模型清单：经桥问 opencode serve 的已配置供应商；失败 502 BRIDGE_MODELS_FAILED。"""
        from .. import bridge, tools as toolplane
        rid = self._bridge_rid()
        try:
            out = bridge.models()
        except Exception as exc:
            self.send_json(toolplane.fail(
                'GET /api/v1/bridge/models', rid,
                toolplane.ToolError('BRIDGE_MODELS_FAILED', str(exc) or exc.__class__.__name__, 502)), 502)
            return
        self.send_json(toolplane.envelope('GET /api/v1/bridge/models', rid, {'models': out}))


    def _stream_bridge_sse(self, events):
        """Bridge 事件流统一 SSE 出口：`: ok` 起手，ping 写注释行，其余逐条 event/data。

        事件源由调用方给（生成器）：events 逐项 (event, data)，ping 项写注释行心跳。
        """
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
        self.send_header('Cache-Control', 'no-cache')
        _cors = request_origin(self.headers)
        if _cors:
            self.send_header('Access-Control-Allow-Origin', _cors)
            self.send_header('Vary', 'Origin')
        self.send_header('Connection', 'close')
        self.end_headers()
        self.close_connection = True
        try:
            # 立刻回一字节：桥启动、切会话可能要几秒，别让手机连接干等被网络层掐掉
            self.wfile.write(b': ok\n\n')
            self.wfile.flush()
        except OSError:
            return

        def emit(event, payload):
            self.wfile.write(f'event: {event}\n'.encode('utf-8') + b'data: '
                             + json.dumps(payload, ensure_ascii=False).encode('utf-8') + b'\n\n')
            self.wfile.flush()

        try:
            # 客户端僵死时写超时抛错，线程得以退出，不随连接泄漏（与日志流同一纪律）。
            self.connection.settimeout(120)
            for event, data in events:
                if event == 'ping':
                    self.wfile.write(b': ping\n\n')
                    self.wfile.flush()
                else:
                    emit(event, data)
        except (OSError, ValueError):
            pass  # 客户端断开/写超时：正常结束流（轮次本体不受影响）
        except Exception as exc:
            # 桥失败等异常必须转成 error 事件回给端上；让它穿透到外层会拿 500 往
            # 已发送头的 SSE 连接里写，连接被直接掐断，手机只能看到"连接中断"没有原因。
            # 文案统一走 bridge.friendly_error：端上只显示人话，原始报文留在 detail 里排查。
            try:
                from .. import bridge
                emit('error', {'message': bridge.friendly_error(str(exc) or exc.__class__.__name__),
                               'detail': str(exc)})
            except (OSError, ImportError):
                pass


    def _stream_bridge_events(self):
        """GET /api/v1/bridge/events 全量事件流：serve /event 原样转发（text/event-stream）。

        端上实时-状态同步的数据源：busy/idle/deleted 翻状态、message/question 系列
        做展示。守护零加工（单一真相源就是 serve），断开后轮次照跑、重连不在契约内
        （端上重开一条即可）。
        """
        import queue
        from .. import bridge
        q = bridge.watch_events()

        def events():
            try:
                while True:
                    try:
                        item = q.get(timeout=5)
                    except queue.Empty:
                        yield ('ping', {})
                        continue
                    if item is None:
                        yield ('error', {'message': bridge.friendly_error('bridge 进程已退出')})
                        return
                    yield ('raw', item)
            finally:
                bridge.unwatch_events(q)
        self._stream_bridge_sse(events())


    def _stream_chat_events(self, params):
        """GET /api/v1/chat/events：聊天域事件流（契约见 guard/chat_contract.py）。

        `?since=<seq>` 从环形缓冲续传，比缓冲最旧一条还旧就回一条 resync 让端上重建，
        不去猜断线间隙里发生了什么。事件名固定 chat，data 是域事件 JSON。
        """
        import queue
        from .. import chat_contract
        since = None
        raw_since = (params.get('since') or [None])[0]
        if raw_since not in (None, ''):
            try:
                since = int(raw_since)
            except (TypeError, ValueError):
                since = None
        h = chat_contract.hub()
        sub, replay, resync = h.subscribe(since)

        def events():
            try:
                if resync:
                    yield ('chat', {'contractVersion': chat_contract.CONTRACT_VERSION,
                                   'type': 'resync', 'reason': resync})
                for ev in replay:
                    yield ('chat', ev)
                while True:
                    try:
                        item = sub.get(timeout=15)
                    except queue.Empty:
                        yield ('ping', {})
                        continue
                    yield ('chat', item)
            finally:
                h.unsubscribe(sub)
        self._stream_bridge_sse(events())


    def _chat_snapshot(self):
        """GET /api/v1/chat/snapshot：此刻每个会话的真状态 + 序号（端上重建本地状态的唯一依据）。"""
        from .. import chat_contract, tools as toolplane
        rid = self._bridge_rid()
        self.send_json(toolplane.envelope('GET /api/v1/chat/snapshot', rid,
                                          chat_contract.hub().snapshot()))
