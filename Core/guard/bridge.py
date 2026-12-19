"""Bridge 聊天接口层（OpenCode 实现）：把常驻桥服务（guard/opencode_bridge.py，
透明代理 `opencode serve` 的 REST/SSE）封装成管理面可调用能力。

三块职责（沿用换代前的接口层事件名，App 只换实现不动契约）：
- 会话历史：Bridge 的会话由 serve 侧管理（GET /session、GET /session/:id/message、
  DELETE /session/:id），列表/读取/删除都是 HTTP 调用（删除幂等：会话不在也算成功）；
- 实时对话：经桥订阅 serve 的 /event 事件流（SSE），发 prompt 用 prompt_async
  （204 受理、结果全走事件流）；守护重启不连带杀 serve（2026-10-29 解耦教训沿用）；
- prompt()：以生成器逐条产出 (event, data)：session → delta/thought/tool/ping… → done|error。

轮次本体就在 serve 进程里跑（prompt_async 异步受理），守护只做"事件尾随 + 状态记账"：
事件流按 sessionID 过滤后直接推给跟随本连接的终端，不进缓冲、没有断线续传——
连接断了轮次照常在 serve 里跑完并落进会话历史，重开历史即可看到结果
（2026-11-06 用户定：轮次缓冲/断线续传/保险丝/自动续跑/幂等/排队整套旧机制退役）。
同会话同一时刻只跑一轮：已在跑时直接拒绝，不再排队。
"""
import json
import os
import queue
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import config, log
from .opencode_bridge import launch_env  # repair.py 沿用同一份引擎环境构造，不再两处维护

CMD_TIMEOUT = 30          # 普通 HTTP 请求（会话列表、历史读取、prompt_async）的响应超时
ABORT_CMD_TIMEOUT = 3     # 打断命令（abort）的响应超时：serve 正忙时可能不回包，
                          # 等满普通超时会把接口拖过 App 的 15 秒 HTTP 读超时
IDLE_PING = 5             # 事件流空闲期每 5 秒产出一条 ping，供 SSE 心跳穿透
SSE_READ_TIMEOUT = 60     # /event 读超时：桥侧有数据间隔时靠它兜底触发静默重连
TITLE_MAX = 40            # 兜底标题：serve 还没生成标题时取首条用户消息的截断长度

# 模型别名（2026-11-05 实测）：opencode 内置 deepseek 供应商的模型清单会覆盖自定义配置里的
# 同名条目，实测其清单只有 deepseek-flash / deepseek-v4-pro，没有 deepseek-v4-flash。
# 模型库选的 deepseek-official/deepseek-v4-flash 经 provider 别名翻成 deepseek/deepseek-v4-flash
# 后 serve 侧查无此模型，这里映射到实际可用的 deepseek/deepseek-flash（同一模型、命名不同）。
_MODEL_ALIAS = {'deepseek/deepseek-v4-flash': 'deepseek/deepseek-flash'}


class BridgeChatError(Exception):
    """桥层错误：HTTP 请求失败、桥服务未就绪、会话不存在等，统一由上层转成 error 事件/502。"""


# ---- 用户当前聊天模型选择（2026-11-03 用户定：定时任务跟着 App 选的模型走）----
# App 模型页换模型时推一次，聊天请求带 provider/model 时也顺手记一次；
# 提炼等无人值守任务优先用它，没有记录时不传 model 字段、让 serve 用配置默认兜底。
MODEL_SELECTION_PATH = config.STATE_DIR / 'bridge_model_selection.json'


def set_model_selection(provider, model, variant=None, preserve=True):
    """记录用户当前选择（含思考强度 variant）；provider/model 都非空才记。

    variant 是 OpenCode 的模型档位（如 low/medium/high，见 GET /api/v1/models
    每个模型的 variants）。preserve=True 且没带 variant 时保留上一次的档位
    （聊天请求只带 provider/model 时不至于把强度悄悄抹回默认）；显式选了「默认」
    则传 preserve=False，把档位清掉。换模型时没带 variant 也不保留，避免把 A 模型
    的强度带到 B 模型。
    """
    p, m = (provider or '').strip(), (model or '').strip()
    if not p or not m:
        return
    v = (variant or '').strip() or None
    if v is None and preserve:
        prev = get_model_selection()
        if prev and prev[0] == p and prev[1] == m and len(prev) > 2:
            v = prev[2]
    payload = {'provider': p, 'model': m}
    if v:
        payload['variant'] = v
    try:
        MODEL_SELECTION_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = MODEL_SELECTION_PATH.with_name(MODEL_SELECTION_PATH.name + '.tmp')
        tmp.write_text(json.dumps(payload), encoding='utf-8')
        tmp.replace(MODEL_SELECTION_PATH)
    except OSError:
        pass


def get_model_selection():
    """(provider, model, variant)；variant 可能为 None，没有记录返回 None。"""
    try:
        o = json.loads(MODEL_SELECTION_PATH.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    p, m = o.get('provider'), o.get('model')
    if not p or not m:
        return None
    return (p, m, (o.get('variant') or None))


def _fmt_time(ms):
    """serve 侧时间戳是毫秒，转成端上沿用的本地时间字符串；拿不到回空串。"""
    try:
        v = float(ms)
    except (TypeError, ValueError):
        return ''
    return time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(v / 1000)) if v > 0 else ''


def _is_abort_error(raw):
    """轮次被打断（abort）的原始报错特征。引擎 v2 给 type='aborted' /
    message='Step interrupted'（name 字段是旧契约，v2 没有）。历史回放据此把
    中断降级成"已打断"标记，不甩英文原文（2026-11-07 用户报"以思考结尾没有总结"）。"""
    s = (raw or '').lower()
    return 'aborted' in s or 'step interrupted' in s or 'messageaborted' in s


def friendly_error(raw):
    """把模型/供应商的原始报错翻成普通用户看得懂的大白话。

    上游原文长这样（供应商额度用尽）：
        403: {"code":"model_forbidden","message":"您当前请求模型所对应套餐的周额度已经用尽…"}
    直接端上展示等于把 JSON 甩给用户。这里统一出口：能识别的错误码给一句人话，
    认不出的原样透传（本身已是中文短句的，如"等待 bridge 回答超时"）。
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
    # 本地 AI 引擎（Bridge 桥）不响应，跟模型服务慢是两回事，别混成一句话：
    # 前者要用户找这台电脑，后者要用户等服务商。
    if ('bridge 响应超时' in s or '等待 bridge' in s or 'bridge 进程' in s
            or 'bridge 桥' in s or 'bridge 未就绪' in s):
        return '这台电脑上的 AI 引擎没响应，暂时没法开始回答。请稍后再试，或检查守护服务是否还在运行。'
    if 'model_forbidden' in low or '额度' in msg or 'quota' in low or 'insufficient_quota' in low:
        return '这个模型的套餐额度已经用完了，暂时没法回答。可以到「模型」页换一个模型，或等额度刷新后再试。'
    if 'rate_limit' in low or 'too many request' in low:
        return '请求太频繁了，等一会儿再试。'
    if 'unauthorized' in low or 'invalid_api_key' in low or 'authentication' in low:
        return '模型服务的密钥无效或已过期，需要在「模型」页重新选一个可用模型。'
    if _is_abort_error(s):
        return '这一轮被中断了，没有跑完。可以重发一次，或点「停止」后重新提问。'
    if 'connection' in low and 'error' in low:
        return '连不上模型服务，多半是这台电脑的网络或服务商那边出问题了，稍后重试；反复出现就换一个模型试试。'
    if 'timeout' in low or '超时' in s:
        return '模型服务响应超时了，可以再试一次。'
    # 供应商网关把请求转发给真正的模型厂时失败（透传原文是英文 "Upstream request failed: …"），
    # 是服务商侧的临时故障，不是这台电脑的问题（2026-11-10 用户报）。
    # 地区被拒（unsupported_country_region_territory）是服务商中转出口被对方 403，
    # 原样重试多半没用，如实提示换模型。
    if 'unsupported_country_region_territory' in low:
        return '模型服务商的中转出口被对方按地区拒收了（重试多半没用），换一个模型更实际。'
    if 'upstream' in low:
        return '模型服务商那边临时出错了，稍后再试一次；反复出现就换个模型。'
    if msg:
        return msg
    return s


# ---- 会话历史（HTTP 到桥，桥透明代理 serve） ----

def skills():
    """serve 的技能目录（GET /skill）：内置与资产技能一起回，调用方按 path 区分。

    serve 只认它自己扫到的那些，所以这比在守护里另扫一遍目录更准：配置里
    `skills` 数组加的目录、以及 `opencode/autoinvoke: false` 的隐藏口径都在它那边生效。
    """
    data = _bridge.get('/skill')
    return data if isinstance(data, list) else []


def _project_dirs():
    """serve 侧登记过的工作目录（GET /project 的 worktree，去重保序）。"""
    try:
        projects = _bridge.get('/project') or []
    except BridgeChatError:
        return []
    dirs = []
    for p in projects:
        if not isinstance(p, dict):
            continue
        d = (p.get('worktree') or '').strip()
        if d and d not in dirs:
            dirs.append(d)
    return dirs


def _session_infos():
    """GET /session 全量会话信息（[{id,title,time:{created,updated},…}]）。

    OpenCode 的会话按项目隔离：serve 的 GET /session 默认只回它 cwd 所在项目，
    在别的目录开的会话（用户在 /Users/mac 直接跑 opencode）永远进不了 App 列表
    （2026-11-05 用户报"OpenCode 里有的，APP 里没看到"）。这里按 /project 列出的
    每个 worktree 用 x-opencode-directory 各查一遍再按 id 合并去重；拿不到项目
    清单就退回默认项目，行为与旧版一致。"""
    dirs = _project_dirs()
    if not dirs:
        return _bridge.get('/session') or []
    out, seen = [], set()
    for d in dirs:
        try:
            infos = _bridge.get('/session', directory=d) or []
        except BridgeChatError:
            continue
        for s in infos:
            sid = s.get('id') or ''
            if not sid or sid in seen:
                continue
            seen.add(sid)
            out.append(s)
    return out


def _context_usage(items):
    """从 serve 消息列表折算当前上下文占用（最后一条带用量的 assistant 消息）。

    口径：contextTokens = input + cache.read + cache.write——下一次请求真正进模型
    的部分（output/reasoning 尚在窗外，下一轮才并入）。没有带用量的 assistant
    消息（空会话/全部打断未产出）返回 None。

    压缩不改任何消息的 tokens，所以压缩完成后到下一轮 assistant 消息之间，这里返回的
    仍是压缩前的旧数字；list_sessions 会拿 at 跟「最后一次压缩完成」比新旧，把这段
    空窗标成 compacted（端上水位归零），下一轮一到自然回真实值。
    """
    best = None
    for m in items:
        info = m.get('info') if isinstance(m, dict) else None
        if not isinstance(info, dict) or info.get('role') != 'assistant':
            continue
        tk = info.get('tokens')
        if not isinstance(tk, dict) or not tk:
            continue
        cache = tk.get('cache') if isinstance(tk.get('cache'), dict) else {}
        total = (tk.get('input') or 0) + (cache.get('read') or 0) + (cache.get('write') or 0)
        if total > 0:
            model = info.get('model') if isinstance(info.get('model'), dict) else {}
            # 这条消息的完成时刻（毫秒）：水位侧用它跟「最后一次压缩」比新旧——
            # 压缩不改消息 tokens，旧数字会在压缩后继续挂着（见 _context_usage 上方说明）
            t = info.get('time') if isinstance(info.get('time'), dict) else {}
            at = t.get('completed') or t.get('created') or 0
            best = {'tokens': total,
                    'modelId': model.get('id') or '', 'providerId': model.get('providerID') or '',
                    'at': int(at) if isinstance(at, (int, float)) else 0}
    return best


def _first_user_text(items):
    """消息列表里首条用户正文（serve 消息行 → 文本），没有就空串。

    serve 的标题代理要等首轮跑完才写标题；建会话后到那一刻之间（以及标题生成失败
    的会话）列表还得有名字，这里按首条用户消息兜底，与旧的「建题=首句前 40 字」
    口径一致。子会话的首条用户消息是派发任务，也照此显示。
    """
    for m in items or []:
        info = m.get('info') if isinstance(m, dict) else None
        if not isinstance(info, dict) or info.get('role') != 'user':
            continue
        parts = m.get('parts') or []
        text = ''.join(p.get('text', '') for p in parts
                       if isinstance(p, dict) and p.get('type') == 'text' and p.get('text'))
        text = ' '.join(text.split())
        if text:
            return text[:TITLE_MAX]
    return ''


def model_windows():
    """各模型的上下文窗口：{('providerID','modelID'): tokens}。

    真相源是 serve 的 /model 行（limit.context，上游实时目录随模型自动更新）；
    拿不到的模型不进表，端上水位就不画百分比。
    """
    out = {}
    try:
        rows = _bridge.get('/model', timeout=15) or []
        rows = rows.get('data') if isinstance(rows, dict) else rows
        for m in (rows if isinstance(rows, list) else []):
            if not isinstance(m, dict):
                continue
            lim = m.get('limit') or {}
            ctx = lim.get('context')
            if ctx:
                out[(m.get('providerID') or '', m.get('modelID') or '')] = int(ctx)
    except Exception:  # noqa: BLE001 — 窗口拿不到只影响水位百分比，列表照回
        pass
    return out


def list_sessions(limit=50):
    """会话列表：按更新时间倒序，[{id, name, agent, updatedAt, messageCount, context, contextPct, sub?}]。

    标题由 serve 的标题代理在首轮结束后自动生成（建会话不带 title 才会生成）；
    生成前那几秒、以及生成失败的会话用首条用户消息兜底。opencode 的会话信息
    不带消息数，messageCount 逐会话拉历史统计——只统计返回的 limit 条（App 上限
    200），本机回环 HTTP 每条毫秒级，与 Pi 时代全量扫 JSONL 文件的成本同量级。
    agent 是会话级模式（build/plan）：端上切换会话时按它刷按钮，缺省才沿用全局
    选择（2026-11-18 用户报"模式按钮不跟会话刷新"）。
    subagent 子会话（serve 会话行带 parentID，2026-11-11 用户定）：回包带 sub=true，
    并在排序上垫底——正常会话在前（各自按更新时间倒序），子会话整体排在最后，
    避免派发子任务的探索会话把用户自己的会话挤出首屏。
    """
    infos = _session_infos()
    # 非 sub 会话（0）排前、sub（1）垫底；同组内按更新时间倒序（负值升序＝倒序）
    infos.sort(key=lambda s: (1 if s.get('parentID') else 0,
                              -((s.get('time') or {}).get('updated') or 0)))
    # 各行「最后一次压缩完成」时刻：压缩不改消息 tokens，没有这张表水位会挂着压缩前的旧值
    try:
        from .opencode_sessions import last_compaction_times
        compactions = last_compaction_times()
    except Exception:  # noqa: BLE001 — 读不到只影响压缩后那一小段的水位，列表照回
        compactions = {}
    out = []
    # 条数按库算（serve 的 /message 上限 200 条，长会话的条数会被截断成 200 以下）
    try:
        from .opencode_sessions import message_counts
        counts = message_counts()
    except Exception:  # noqa: BLE001 — 读不到库只退回 serve 计数
        counts = {}
    for s in infos[:max(1, int(limit))]:
        sid = s.get('id') or ''
        try:
            msgs = _bridge.get(f'/session/{urllib.parse.quote(sid, safe="")}/message') or []
            count = sum(1 for m in msgs
                        if (m.get('info') or {}).get('role') in ('user', 'assistant'))
        except BridgeChatError:
            msgs, count = [], 0
        if sid in counts:
            count = counts[sid]
        ctx = _context_usage(msgs)
        row = {'id': sid, 'name': s.get('title') or _first_user_text(msgs),
               # 会话级 agent：serve 每条会话都带，缺省按 OpenCode 默认 build 兜底
               'agent': s.get('agent') or 'build',
               # 会话自己的模型（引擎实况，2026-12-02 用户定：每个会话各用各的模型，
               # 切会话要跟着换；端上拿它回填顶栏，不再一律显示全局选择）
               'model': _session_model(s),
               'updatedAt': _fmt_time((s.get('time') or {}).get('updated')),
               'messageCount': count, 'context': ctx}
        # 压缩完成比最后一条带用量的 assistant 消息新：这段空窗没有真实用量可比，
        # 标成 compacted 让端上把水位归零（不然压缩后还顶着压缩前的四十几）
        if ctx and compactions.get(sid, 0) > (ctx.get('at') or 0):
            row['compacted'] = True
        elif not ctx and compactions.get(sid, 0) > 0:
            row['compacted'] = True
        if s.get('parentID'):
            row['sub'] = True   # 子会话标志（字段缺省＝普通会话），端上挂 SUB 标
        out.append(row)
    return out


def _text_part_count(rows):
    return sum(1 for m in rows for p in (m.get('parts') or [])
               if isinstance(p, dict) and p.get('type') == 'text' and (p.get('text') or '').strip())


def _history_raw(sid):
    """会话消息行 [{info,parts}] 正序全量。

    serve 的 /session/{id}/message 把 limit 卡死在 200（>200 直接 400，也没
    before/offset 翻页），历史一长就只回最后 200 行系统记录、对话只剩尾巴
    （2026-12-03 用户报聊天页「记录缺失，只剩一个工具面板」）。v2 库里有全量：
    尾部与 serve 完全同序同 id 时用库内还原替换，否则退回 serve（防库里残留
    serve 已不看的历史，如 revert）。库内还原的正文数不得少于 serve——少了说明
    库内形状没认全，宁可用 serve 的尾巴，也别把会话读成「只剩用户的话」。"""
    raw = _bridge.get(f'/session/{urllib.parse.quote(sid, safe="")}/message') or []
    try:
        from .opencode_sessions import messages_v1
        full = messages_v1(sid)
    except Exception:  # noqa: BLE001 — 读库失败只退化为 serve 的 200 条
        full = None
    if full and len(full) > len(raw):
        ids = [(m.get('info') or {}).get('id') for m in raw]
        if ids and [m['info']['id'] for m in full[-len(ids):]] == ids \
                and _text_part_count(full) >= _text_part_count(raw):
            return full
    return raw


def get_session(session_id, limit=200, rounds=None, round_page=0, keep_running=False,
                all_messages=False):
    """单会话历史：{session, messages:[{role,text,createdAt}], totalMessages, pendingQuestions?}（正序，最近 limit 条）；
    rounds=N 时只回最近 N 轮（按用户提问切轮），配合 totalMessages 让端上知道还差多少。
    all_messages=True 时回整段对话：不分轮、不吃 limit（2026-11-20 用户定"聊天页不再限制三轮，
    全部展示"；端上只带 all=1，olderMessages/hasMore 恒为 0/false，「加载更早」自然收掉）。
    pendingQuestions=该会话此刻挂着的待答提问[{sessionID,requestID,questions:[{header,question,options,multiple}]}]（header 是小标题、question 是问题正文，两行都要给端上；空数组＝确认没有；
    serve 拉不到时整个字段缺省＝未知）——提问不在消息历史里，端上打开会话靠这份才不用等快照 ticker。
    round_page=k（k>=1，配 rounds=N 用）：回往前第 k 页的 N 轮切片（page 0=最近 N 轮），
    端上「加载更早」翻更早历史用；切片同时带 olderMessages（切片之前还剩多少条）与
    hasMore（更早还有没有完整的轮），守护理好端上就不用自己算。
    role 含 user/assistant/thought/tool——思考过程与工具动态按可折叠记录回放，
    行格式与流式展示一致（⚙ 执行命令：… · 完成/出错）；会话不存在返回 None。
    keep_running=True：仅在"这轮真没跑完"时删未完成正文（正文靠事件流续写），
    保留这轮的 thought/tool 过程记录当历史种子——端上只在确信会话在跑时才送这个
    旗标，守护再以引擎完成标记（finish/error/time.completed）兜底，刚跑完的总结
    不会被误当"未完成正文"裁掉（2026-11-08 修复：旗标写死常带＋不看完成标记，
    平板跑完一轮手机端回放看不到总结）。
    （2026-11-06 用户报"有时点进进行中的会话只剩思考中…"）"""
    sid = (session_id or '').strip()
    if not sid:
        return None
    info = next((s for s in _session_infos() if (s.get('id') or '') == sid), None)
    if info is None:
        return None
    raw = _history_raw(sid)
    messages = []
    pending_error = None   # 待回填的失败记录（位置要对：出错就在那一条之后）
    for m in raw:
        mi = m.get('info') or {}
        role = mi.get('role')
        if role not in ('user', 'assistant'):
            continue
        created = _fmt_time((mi.get('time') or {}).get('created'))
        parts = [p for p in (m.get('parts') or []) if isinstance(p, dict)]
        if role == 'assistant' and mi.get('error'):
            # 失败的这一轮：正文是空的，只有 error 对象。以前这里直接跳过，
            # 端上历史里就没有任何"这轮失败了"的记录，重连/回填时错误提示整条消失
            # （2026-11-03 用户报"守护APP报错却不显示错误信息"）。
            # 引擎对同一轮可能重试多次（连着好几条同样的 error），
            # 只保留最后一条，界面上就是一行错误说明，不刷屏。
            # 被打断的轮次例外：不用气泡解释"中断了什么"（2026-11-11 用户定），
            # 回放成与"已结束"同款形态的"—— 已打断 ——"标记行（端上 note 渲染红字）
            etxt = _error_text(mi['error'])
            if _is_abort_error(etxt):
                pending_error = {'role': 'note', 'text': '—— 已打断 ——',
                                 'createdAt': created}
            else:
                pending_error = {'role': 'error', 'text': friendly_error(etxt),
                                 'createdAt': created}
            continue
        if pending_error:
            # 错误行属于它所在的那一轮：新用户提问开始前落地；同轮后来又成功回答了，
            # 就把这条错误撤掉（重试成功不该留一条报错吓人），与实时流的判据一致。
            if role == 'user':
                messages.append(pending_error)
            pending_error = None
        if role == 'assistant':
            thinking = [p.get('text', '') for p in parts
                        if p.get('type') == 'reasoning' and p.get('text')]
            if thinking:
                # 思考原文单条可达几万字（2026-10-30 用户报"历史一多 App 卡死"：一个编码任务
                # 回放 130 万字符，端上主线程渲染直接冻住）。抽屉只当摘要看，截前 200 字足够。
                txt = '\n\n'.join(thinking)
                if len(txt) > 200:
                    txt = txt[:200].rstrip() + '…'
                messages.append({'role': 'thought', 'text': txt, 'createdAt': created,
                                 'id': mi.get('id')})
            calls = [p for p in parts if p.get('type') == 'tool']
            if calls:
                lines = []
                for p in calls:
                    st = p.get('state') or {}
                    title = _tool_title(p.get('tool'))
                    detail = _tool_detail(st.get('input'), p.get('tool'))
                    mark = '出错' if st.get('status') == 'error' else '完成'
                    lines.append('⚙ ' + title + (f'：{detail}' if detail else '') + f' · {mark}')
                messages.append({'role': 'tool', 'text': '\n'.join(lines), 'createdAt': created,
                                 'id': mi.get('id')})
        text = ''.join(p.get('text', '') for p in parts
                       if p.get('type') == 'text' and p.get('text')).strip()  # 首尾空行去掉，回放不再出现顶部几排空白
        if text:
            # id 是撤回的目标（serve revert 按 messageID 定位），端上历史行要带着它
            messages.append({'role': role, 'text': text, 'createdAt': created,
                             'id': mi.get('id')})
    if pending_error:   # 失败发生在本轮最后：补上，别丢
        messages.append(pending_error)
    if keep_running:
        # 在跑的轮：本轮的 thought/tool/error 过程记录保留，未完成的 assistant 正文删掉
        #（正文靠事件流续写）；本轮失败整条退出时末尾是 error/user，过程同样该留下。
        # "没跑完"以引擎侧事实为准：尾部 assistant 带 finish / time.completed / error
        # 即已完成，一律不删。App 固定带 keepRunning=1（端上只靠 liveWorking 自己判
        # runNow），2026-11-08 用户报"平板跑完一轮正常结束，手机端打开看不到最后的
        # 总结"：旧逻辑不管轮次真跑没跑完，只要尾部是 assistant 正文就删——刚完成的
        # 总结在另一端回放时被当成"未完成正文"吞掉。判据取引擎而非请求旗标。
        tail_done = True
        for m in reversed(raw):
            if ((m.get('info') or {}).get('role') or '') == 'assistant':
                info = m.get('info') or {}
                tail_done = info.get('finish') is not None \
                    or bool(info.get('error')) \
                    or bool((info.get('time') or {}).get('completed'))
                break
        if not tail_done:
            cut = len(messages)
            while cut > 0:
                role_last = messages[cut - 1].get('role')
                if role_last in ('thought', 'tool', 'error'):
                    cut -= 1
                elif role_last == 'assistant':
                    del messages[cut - 1]   # 只删最后一条 assistant（本轮未完成的正文）
                    break
                else:
                    break
    msgs = messages if all_messages else messages[-max(1, int(limit)):]
    total = len(messages)
    user_idx = [i for i, m in enumerate(msgs) if m.get('role') == 'user']
    has_more = False
    older = 0
    if rounds and not all_messages:
        # 只回最近 N 轮（2026-10-30 用户定："不需要把所有聊天记录全拉出来，只取最近三轮"）：
        # 轮＝一次用户提问及其后的话，按 user 消息切；回包带 totalMessages，端上据此说清还差多少。
        # round_page=k（k>=1，2026-11-08「加载更早」配套）：回往前第 k 页 N 轮切片——
        # 排掉最近 k*N 轮后取前面的 N 轮；切片前残留条数 olderMessages、更早有没有完整轮 hasMore 一并回。
        try:
            n_rounds = max(1, int(rounds))
        except (TypeError, ValueError):
            n_rounds = 3
        if round_page > 0:
            # 页码超出剩余轮数回空页，不把最近的消息误当更早的历史；
            # 切片直接从 msgs 上取，不先把 msgs 置空再切（2026-11-08 实测踩过：置空后切片恒空）
            if len(user_idx) > n_rounds * round_page:
                hi = len(user_idx) - n_rounds * round_page
                lo = max(0, hi - n_rounds)
                if lo < hi:
                    first = user_idx[lo]
                    msgs = msgs[first:user_idx[hi]]
                    older = first
                    has_more = lo > 0
                else:
                    msgs = []
            else:
                msgs = []
        elif len(user_idx) > n_rounds:
            msgs = msgs[user_idx[-n_rounds]:]
            older = user_idx[-n_rounds]
            has_more = older > 0
    session = {'id': sid, 'name': info.get('title') or _first_user_text(raw),
               'model': _session_model(info),
               'updatedAt': _fmt_time((info.get('time') or {}).get('updated')),
               'messageCount': sum(1 for m in raw
                                   if (m.get('info') or {}).get('role') in ('user', 'assistant')),
               'context': _context_usage(raw)}
    out = {'session': session, 'messages': msgs, 'totalMessages': total}
    # 该会话此刻挂着的待答提问（2026-11-08 用户报"点进等回答的会话，弹窗过了很久才出"）：
    # 提问是一次性事件、不在消息历史里，端上只能等下一份快照（最长一个 ticker 周期）才补卡。
    # 打开会话本来就要读历史，顺手把 pending 一起给，卡片落地与历史同一拍。
    # 拉到才带（空数组＝确认没有），serve 拉不到不带＝未知，端上保持旧状态。
    try:
        pend = _pending_questions()
    except Exception:  # noqa: BLE001 — 历史读取不该被提问清单拉失败拖垮
        pend = None
    if pend is not None:
        out['pendingQuestions'] = [x for x in pend if x.get('sessionID') == sid]
    if rounds and not all_messages:
        # 翻页配套的剩余量说明：与切片一起回（olderMessages=切片之前还剩的条数）
        session['rounds'] = rounds
        out['olderMessages'] = older
        out['hasMore'] = has_more
    return out


def delete_session(session_id):
    """删除会话：DELETE /session/:id。幂等——会话不在（重复删、别处已删）返回 deleted=false。

    OpenCode 是多会话并存模型，没有"桥当前会话"的顾虑，删除无需先切换。
    用户手删时顺手把锁定标记摘掉：锁只管"深夜提炼别删"，不是禁止本人删。
    """
    sid = (session_id or '').strip()
    if not sid:
        raise BridgeChatError('缺少会话 id')
    if not any((s.get('id') or '') == sid for s in _session_infos()):
        return {'id': sid, 'deleted': False}
    _bridge.delete(f'/session/{urllib.parse.quote(sid, safe="")}')
    try:
        from .opencode_sessions import set_session_lock
        set_session_lock(sid, False)
    except Exception:  # noqa: BLE001 — 锁文件没清掉不影响这次删除
        pass
    return {'id': sid, 'deleted': True}


def lock_session(session_id, locked):
    """锁上/解锁一个会话：锁住的会话深夜记忆提炼后仍保留原文（2026-11-30 用户定）。

    锁是用户的长期选择，存在 STATE_DIR（config.OPENCODE_LOCK_FILE），与提炼台账无关；
    会话本身不受影响，端上只是按回包的 locked 集合在行首挂锁标。
    """
    from . import opencode_sessions as osessions
    try:
        return osessions.set_session_lock(session_id, locked)
    except ValueError as exc:
        raise BridgeChatError(str(exc)) from None


def fork_session(session_id):
    """复制会话为"分支"：POST /session/:id/fork，serve 原生分身（2026-11-10 用户定）。

    新会话携带与原会话到此刻为止的同一段上下文（引擎按当前消息边界整段复制），
    之后两边各自对话互不影响；标题自动是「原标题 (fork #N)」。回包带新会话 id，
    端上据此刷新会话清单并切到分身。
    """
    sid = (session_id or '').strip()
    if not sid:
        raise BridgeChatError('缺少会话 id')
    _bridge.ensure()
    if not any((s.get('id') or '') == sid for s in _session_infos()):
        raise BridgeChatError(f"会话不存在: {sid}")
    resp = _bridge._request(f'/session/{urllib.parse.quote(sid, safe="")}/fork',
                            payload={}, timeout=CMD_TIMEOUT) or {}
    new_sid = ''
    title = ''
    if isinstance(resp, dict):
        data = resp.get('data') if isinstance(resp.get('data'), dict) else resp
        new_sid = (data.get('id') or '').strip()
        title = (data.get('title') or '').strip()
    if not new_sid:
        raise BridgeChatError('serve 未返回分身会话 id')
    return {'sessionID': new_sid, 'title': title}


def compact_session(session_id):
    """主动压缩上下文：POST /session/:id/compact（OpenCode 原生端点，摘要由会话模型自写）。

    回包只代表"已受理"（serve 侧在下一个安全点执行），压缩完成以
    session.compaction 事件为准——App 消息流据此插提示行。
    """
    sid = (session_id or '').strip()
    if not sid:
        raise BridgeChatError('缺少 sessionId')
    _bridge._request(f'/session/{urllib.parse.quote(sid, safe="")}/compact',
                     payload={}, timeout=ABORT_CMD_TIMEOUT)
    return {'sessionID': sid, 'requested': True}


def question_reply(request_id, answers):
    """回答模型的提问请求：POST /question/{requestID}/reply（serve 三件套之一）。

    answers 与问题一一对应：每题是一个"已选项 label + 自定义补充文本"的字符串数组
    （单选一题 ["选项A"]，多选 ["A","B"]，带自定义输入再追加补充文本条目）。
    回包 serve 侧是布尔 true；问题不存在/已回答抛桥层错误转 502。
    """
    rid = (request_id or '').strip()
    if not rid:
        raise BridgeChatError('缺少 requestID')
    resp = _bridge._request(f'/question/{urllib.parse.quote(rid, safe="")}/reply',
                            payload={'answers': answers}, timeout=ABORT_CMD_TIMEOUT)
    if isinstance(resp, dict):
        resp = resp.get('replied')
    return {'requestID': rid, 'replied': resp is True}


def question_reject(request_id):
    """拒绝（跳过）模型的提问请求：POST /question/{requestID}/reject。幂等地由 serve 定性。"""
    rid = (request_id or '').strip()
    if not rid:
        raise BridgeChatError('缺少 requestID')
    resp = _bridge._request(f'/question/{urllib.parse.quote(rid, safe="")}/reject',
                            timeout=ABORT_CMD_TIMEOUT)
    if isinstance(resp, dict):
        resp = resp.get('rejected')
    return {'requestID': rid, 'rejected': resp is True}


def permission_reply(session_id, permission_id, response='once'):
    """应答权限确认框（permission.asked 事件）：POST /session/{sid}/permission/{perID}/reply。

    补 APP 端"看不见 serve 的权限弹框、任务无限转圈"的应答通道（2026-11-07 用户报）。
    v2.2.6 契约：单数 permission、请求体 {"decision": "once"|"always"|"reject"}。
    回包 serve 侧 204 空体；终态以 permission.replied 事件为准。
    """
    sid = (session_id or '').strip()
    pid = (permission_id or '').strip()
    if not sid or not pid:
        raise BridgeChatError('缺少 sessionId 或 permissionID')
    choice = (response or '').strip().lower() or 'once'
    if choice not in ('once', 'always', 'reject'):
        raise BridgeChatError('response 只能是 once / always / reject')
    _bridge._request(
        f'/session/{urllib.parse.quote(sid, safe="")}/permission/'
        f'{urllib.parse.quote(pid, safe="")}/reply',
        payload={'decision': choice}, timeout=ABORT_CMD_TIMEOUT)
    return {'sessionID': sid, 'permissionID': pid, 'replied': True}


def _provider_snapshot():
    """供应商+模型统一形状：{all: [...], connected: [pid]}（原 GET /provider 旧形状）。

    v2.2.6 起 /provider 只回集成目录（没有模型清单），模型改从合并配置拿：
    GET /config?directory=… 的 document 层里 providers[{models,name,settings}]，
    逐层合并（后层覆盖同 id）。v2.2.6 实测 /config 层里集成供应商不再带模型清单、
    也不再回显 apiKey（Go 供应商 models 空、settings 无键，老口径会把集成型全部
    判成未连接——Go 分组与余额因此消失）；真相源换成两张实时表：GET /model 回
    全部模型（providerID/modelID/name，settings.disabled=true 过滤），GET /provider
    回集成目录（activation=enabled、部分带 settings.apiKey）。connected 按旧语义
    回拼：目录里 activation=enabled 即已连接；编外但有模型行的也算可用。
    App 模型切换候选集保持升级前一致（2026-11-05 用户定案：引擎已有的模型同步到 App）。
    """
    rows_payload = _bridge.get('/model', timeout=15) or []
    rows = rows_payload.get('data') if isinstance(rows_payload, dict) else rows_payload
    if not isinstance(rows, list):
        rows = []
    integ_payload = _bridge.get('/provider', timeout=15) or []
    integ_rows = integ_payload.get('data') if isinstance(integ_payload, dict) else integ_payload
    names = {}
    for p in (integ_rows if isinstance(integ_rows, list) else []):
        if isinstance(p, dict) and p.get('id'):
            names[p['id']] = p.get('name') or p['id']

    merged, connected = {}, []
    for m in rows:
        pid = m.get('providerID') if isinstance(m, dict) else None
        mid = m.get('modelID') or m.get('id')
        if not pid or not mid:
            continue
        settings = m.get('settings') or {}
        if isinstance(settings, dict) and settings.get('disabled'):
            continue
        row = merged.get(pid)
        if row is None:
            row = merged[pid] = {'id': pid, 'name': names.get(pid) or pid, 'models': {}}
        # 思考强度档位（OpenCode 的 model variant）：App 顶栏那颗「思考」选择器
        # 直接照这份清单摆，不在端上猜哪些模型支持哪几档。
        variants = [str(v.get('id')) for v in (m.get('variants') or [])
                    if isinstance(v, dict) and v.get('id')]
        row['models'][mid] = {'name': m.get('name') or mid, 'variants': variants}

    for pid, row in merged.items():
        if row['models']:
            connected.append(pid)
    return {'all': list(merged.values()), 'connected': connected}


def models():
    """Bridge 已配置的可用模型清单：[{provider, id, name}]（App 模型切换的数据源）。

    取已连接供应商的模型，**包含 opencode 内置免费目录**（provider id 'opencode'）：
    2026-11-05 用户定案，OpenCode 已有的模型要同步到守护 App，可在 App 里切换。
    """
    bridge = _bridge
    bridge.ensure()
    data = _provider_snapshot()
    connected = set(data.get('connected') or [])
    out = []
    for p in data.get('all') or []:
        pid = p.get('id') or ''
        if not pid or (connected and pid not in connected):
            continue
        for mid, m in (p.get('models') or {}).items():
            if not mid:
                continue
            row = {'provider': pid, 'id': mid, 'name': (m or {}).get('name') or mid}
            variants = (m or {}).get('variants') or []
            if variants:
                row['variants'] = variants
            out.append(row)
    return out


def provider_catalog():
    """全部供应商与模型（含未连接的），附 connected 名单：模型页分组清单用。

    与 models() 的差别只有一条：这里不筛 connected——未连接的 OpenCode Go 也要把
    分组摆出来（卡片上标注未连接），用户配好密钥后立刻能用，不用等清单刷新。
    """
    data = _provider_snapshot()
    connected = [pid for pid in (data.get('connected') or []) if pid]
    providers = []
    for p in data.get('all') or []:
        pid = p.get('id') or ''
        if not pid:
            continue
        rows = [{'id': mid, 'name': (m or {}).get('name') or mid,
                 **({'variants': m['variants']} if (m or {}).get('variants') else {})}
                for mid, m in (p.get('models') or {}).items() if mid]
        if not rows:
            continue
        providers.append({'id': pid, 'name': p.get('name') or pid,
                          'models': rows, 'connected': pid in connected})
    return {'connected': connected, 'providers': providers}


# ---- 桥 HTTP 客户端 ----
# serve 进程由独立的 Bridge 桥服务常驻持有并监督（guard/opencode_bridge.py）：
# 守护重启不连带杀引擎（2026-10-29「打开TRAE」会话中断事故后解耦）。守护经本机
# 回环 HTTP 调 REST、经桥透明代理的 /event 订阅 SSE 事件。
# 桥地址固定回环：config.BRIDGE_HOST 是桥自己的监听侧（可挂局域网），
# 守护作为客户端走 127.0.0.1 最短路径，不绕网络栈。

class _BridgeClient:
    def __init__(self):
        self._meta_lock = threading.Lock()    # 保护 _subs/_reader
        self._subs = set()                    # 事件分发：set(Queue)
        self._reader = None                   # SSE 读取线程（单条连接，断了自动重连）
        self._snapshot_ticker = None          # 周期快照自愈线程（见 _start_snapshot_ticker）
        self._base = f'http://127.0.0.1:{config.BRIDGE_PORT}'

    # -- 生命周期 --

    def _request(self, path, payload=None, timeout=CMD_TIMEOUT, method=None, directory=None):
        data = json.dumps(payload, ensure_ascii=False).encode('utf-8') if payload is not None else None
        headers = {'Content-Type': 'application/json'} if data else {}
        if directory:
            # serve 的会话按项目隔离：用这个头切到目标项目，否则只看到 serve cwd 的项目
            headers['x-opencode-directory'] = directory
        req = urllib.request.Request(self._base + path, data=data,
                                     method=method or ('POST' if data is not None else 'GET'),
                                     headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read().decode('utf-8', 'replace')
        except urllib.error.HTTPError as exc:
            # 状态码带在身上：409 这类"不是坏了、是时机不对"的拒绝，上层要能分开说人话
            try:
                detail = exc.read().decode('utf-8', 'replace')[:200]
            except Exception:  # noqa: BLE001
                detail = ''
            err = BridgeChatError(f'bridge 桥请求失败: {exc}' + (f'：{detail}' if detail else ''))
            err.status = exc.code
            raise err from None
        except Exception as exc:  # noqa: BLE001 — HTTPError/URLError 统一转桥层错误
            raise BridgeChatError(f'bridge 桥请求失败: {exc}')
        if not raw:
            return None
        try:
            return json.loads(raw)
        except ValueError:
            raise BridgeChatError(f'bridge 桥返回非 JSON: {raw[:200]}')

    def get(self, path, timeout=CMD_TIMEOUT, directory=None):
        return self._request(path, timeout=timeout, directory=directory)

    def delete(self, path, timeout=CMD_TIMEOUT):
        return self._request(path, timeout=timeout, method='DELETE')

    def health(self, timeout=2):
        try:
            return self._request('/health', timeout=timeout)
        except BridgeChatError:
            return None

    def alive(self):
        h = self.health()
        return bool(h and h.get('alive'))

    def ensure(self):
        """确保桥服务可达并接上事件流；不可达就经托管机制拉起（幂等），等它就绪。

        serve 本体由桥监督拉起（懒启动 + 死了重拉），守护这里只保证桥活着。
        """
        try:
            self._request('/health', timeout=2)
        except BridgeChatError:
            from . import proc
            proc.spawn('bridge')
            deadline = time.time() + 15
            while time.time() < deadline:
                try:
                    self._request('/health', timeout=2)
                    break
                except BridgeChatError:
                    time.sleep(0.5)
            else:
                raise BridgeChatError('bridge 桥服务未能就绪，请重试')
        self._start_reader()

    # -- 打断：直接转发 serve 的会话级 abort（service 契约见 abort_session） --

    def abort(self, session_id):
        """POST /session/:id/interrupt（v2.2.6 起改名 abort→interrupt）。尽力而为：
        serve 正忙时可能不回包，按 ABORT_CMD_TIMEOUT 短暂等待，拿不到也不拦打断流程。"""
        try:
            self._request(f'/session/{urllib.parse.quote(session_id, safe="")}/interrupt',
                          payload={}, timeout=ABORT_CMD_TIMEOUT, method='POST')
        except BridgeChatError:
            pass

    # -- 事件订阅：单条 SSE 连接读 /event，分发到本地订阅队列 --

    def _start_reader(self):
        self._start_snapshot_ticker()
        with self._meta_lock:
            if self._reader is not None and self._reader.is_alive():
                return
            self._reader = threading.Thread(target=self._sse_loop, daemon=True,
                                            name='bridge-events')
            self._reader.start()

    # 快照自愈全天候化（2026-11-06 用户报"任务异常中断后 App 还在呼吸"）：
    # 原设计只在 reader（重）连时广播一次快照，而事件流平时不断——终态一旦在任何一跳
    # 静默丢失，App 就再也等不到校准信号。这里改为周期广播：只要端上有订阅者，
    # 每 SNAPSHOT_TICK 秒补一次真实忙闲，错过的终态最长一个周期内被校正。
    SNAPSHOT_TICK = 15.0

    def _start_snapshot_ticker(self):
        with self._meta_lock:
            if self._snapshot_ticker is not None and self._snapshot_ticker.is_alive():
                return
            self._snapshot_ticker = threading.Thread(target=self._snapshot_ticker_loop,
                                                     daemon=True, name='bridge-snapshot-tick')
            self._snapshot_ticker.start()

    def _snapshot_ticker_loop(self):
        while True:
            time.sleep(self.SNAPSHOT_TICK)
            try:
                has_subs = self._subs
                is_alive = self.alive()
            except Exception:  # noqa: BLE001 — 探测失败不算桥死了，直接跳过本轮
                continue
            if not has_subs or not is_alive:
                continue
            try:
                self._snapshot()
            except Exception:  # noqa: BLE001 — 自愈周期不可被打断，失败下一轮再来
                pass

    def _broadcast(self, item):
        with self._meta_lock:
            qs = list(self._subs)
        for q in qs:
            q.put(item)

    def _snapshot(self):
        """把此刻各会话真忙闲合成一条 bridge.status.snapshot 事件广播给全部订阅者。"""
        self._broadcast(_make_snapshot())

    def _sse_loop(self):
        fails = 0
        while True:
            try:
                # serve 事件稀疏时靠读超时兜底触发重连；读超时 60 秒（旧 30 秒余量太薄，
                # 桥线程稍作停顿就掐线，2026-10-30 断联根因修复之一）
                req = urllib.request.Request(self._base + '/event')
                with urllib.request.urlopen(req, timeout=SSE_READ_TIMEOUT) as r:
                    fails = 0
                    # 连上（或重连上）先广播一次忙闲快照：断连间隙里错过的 session.idle — finishStream 类
                    # "一行终态"事件没有重放，只有快照能把真实状态一字不漏地补上（2026-11-06 卡死根因）
                    self._snapshot()
                    for raw in r:
                        line = raw.decode('utf-8', 'replace').strip()
                        if not line.startswith('data:'):
                            continue  # SSE 注释心跳与块间空行
                        try:
                            item = json.loads(line[5:].strip())
                        except ValueError:
                            continue
                        # 会话 created 顺手记父子关系（subagent 子会话判定用），再原样分发
                        if isinstance(item, dict) and item.get('type') == 'session.created':
                            props = item.get('properties') or item.get('data') or {}
                            if isinstance(props, dict):
                                _note_session_created(props)
                        self._broadcast(item)
            except Exception as exc:
                # 瞬断先静默重连：旧版一断就广播 None 哨兵，把还在正常跑的轮次误判成
                # "引擎已退出"当场杀掉——聊天"断联"的守护侧根因（2026-10-30 修复）。
                # 只有桥本体确认不可达，才广播 None 让消费者如实收尾。
                fails += 1
                if not self.alive():
                    self._broadcast(None)
                    log.get_logger().warning(f'bridge 桥事件流断开且桥不可达（{exc}），判引擎已退出')
                else:
                    log.get_logger().warning(f'bridge 桥事件流瞬断（{exc}）第 {fails} 次，静默重连')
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


_bridge = _BridgeClient()

# 引擎工具 → 中文动作名（App 工具行动词）；未知工具原样显示。
# 表里同时保留 Pi 时代与 OpenCode 的工具名（bash/read/write/edit/grep 两边同名）。
_TOOL_ZH = {'bash': '执行命令', 'shell': '执行命令', 'execute': '调用守护工具',
            'powershell': '执行命令', 'read': '读取文件',
            'write': '写入文件', 'edit': '修改文件', 'grep': '搜索内容',
            'find': '查找文件', 'glob': '查找文件', 'ls': '列目录', 'list': '列目录',
            'webfetch': '抓取网页', 'websearch': '网页搜索', 'task': '派发子任务',
            'subagent': '派发子任务', 'todowrite': '更新任务清单',
            'skill': '加载技能', 'codemode': '调用守护工具'}

# 守护中枢（mcp-hub）暴露的工具：展示用中文（前缀随引擎的 MCP 命名规则而变，
# 按"已知接口名后缀"兜底匹配，见 _tool_title）。常驻 MCP 只有写记忆一条，
# 其余都是普通 HTTP；表里保留 guard_search 是因为历史会话记录里还有它。
_GUARD_TOOL_ZH = {'guard': '调用守护能力',
                  'guard_search': '检索内容',
                  'guard_memory_write': '写记忆'}
_GUARD_TOOL_PREFIXES = ('mcp__guard_hub__', 'guard-hub_', 'guard_hub_')


def _tool_title(name):
    """工具名 → 展示标题：守护中枢工具译中文并带上接口原名（看得出调的是哪个接口），
    内置工具查表，未知保留原名。"""
    name = name or '工具'
    for pre in _GUARD_TOOL_PREFIXES:
        if name.startswith(pre):
            short = name[len(pre):]
            zh = _GUARD_TOOL_ZH.get(short)
            return f'{zh}（{short}）' if zh else short
    for key, zh in _GUARD_TOOL_ZH.items():
        if name.endswith(key):
            return f'{zh}（{key}）'
    return _TOOL_ZH.get(name, name)


# codemode 代码里真正调用的接口，三种写法都收（2026-11-08 用户要"看得出调的哪个工具"）：
# tools.mcp__guard_hub__guard_xxx(...)（点取式）、tools["guard-hub"].guard_xxx(...)（括号取式）、
# tools.opencode.models(...)（命名空间两级取式）；都不在就退一步看 fetch(...) 直连的接口路径
_CALL_RE = re.compile(r'tools\.([A-Za-z0-9_]+)(?:\s*\.\s*([A-Za-z0-9_]+))?')
_CALL_BRACKET_RE = re.compile(r'tools\[[\'"][^\'"]+[\'"]\]\.([A-Za-z0-9_]+)')
_CALL_FETCH_RE = re.compile(r'fetch\([\'"](https?://[^\'"]+)[\'"]')
# 网关调用的能力名：tools["guard-hub"].guard({op:"search"}) 里的 op
_CALL_OP_RE = re.compile(r'\bop\s*:\s*[\'"]([A-Za-z0-9_.\-]+)[\'"]')


def _fetch_label(url):
    """fetch 直连 URL → 一句短标签：掐掉协议与主机名，/api/v1/ 后面的接口路径保留。"""
    u = url[:120]
    m = re.search(r'://[^/\s]+/(.+)$', u)
    tail = m.group(1) if m else u.split('//', 1)[-1]
    tail = tail.split('?')[0].rstrip('/')
    if tail.startswith('api/v1/'):
        tail = tail[len('api/v1/'):]
    return tail[:80]


def _tool_detail(args, name=''):
    """从工具参数里取一句人能看懂的目标：接口名 / 命令内容 / 文件路径 / 搜索词。

    codemode 例外：参数只有一段 JS 代码，真正调用的接口藏在 `tools.xxx(...)` 或
    `tools["ns"].xxx(...)` 里，提取接口名——点取式匹配不到括号取式（2026-11-08 实测
    `tools["guard-hub"].guard_search` 一条接口名都提不到，抽屉只剩"调用守护工具 · 完成"），
    两个正则都过一遍；已知守护接口翻中文，看一行就知道调了谁。
    OpenCode 的文件类工具参数键是 filePath（Pi 是 path），两边都收；
    grep 类搜索词（pattern/query）排在目录（path）前面——"搜索内容"显示的应该是搜什么。
    """
    if not isinstance(args, dict):
        return ''
    op = args.get('op')
    if isinstance(op, str) and op.strip():
        # 单一网关（2026-11-21）：工具名恒为 guard，真正调了哪项能力只在 op 里。
        # 展示成年中文 + 首个目标参数，抽屉里仍能一眼看出「检索内容：按钮」。
        op = op.strip()
        key = 'guard_' + re.sub(r'[^A-Za-z0-9]+', '_', op).strip('_')
        label = _GUARD_TOOL_ZH.get(key, op)
        nested = args.get('args')
        inner = _tool_detail(nested) if isinstance(nested, dict) else ''
        return label + (f'：{inner}' if inner else '')
    if name in ('execute', 'codemode'):
        code = args.get('code')
        if isinstance(code, str) and code.strip():
            names = []

            def _push(raw):
                n = raw
                for pre in _GUARD_TOOL_PREFIXES:
                    if n.startswith(pre):
                        n = n[len(pre):]
                if n and n not in names:
                    names.append(n)

            for m in _CALL_BRACKET_RE.finditer(code):
                _push(m.group(1))
            for m in _CALL_RE.finditer(code):
                ns, member = m.group(1), m.group(2)
                _push(f'{ns}.{member}' if member else ns)
            if names:
                # 单一网关：网关调用的能力名在实参 op 里，补上「查行情」这类中文
                ops = [m.group(1) for m in _CALL_OP_RE.finditer(code)]
                shown = [_GUARD_TOOL_ZH.get(n, n) for n in names[:3]]
                if ops:
                    shown += [_GUARD_TOOL_ZH.get(
                        'guard_' + re.sub(r'[^A-Za-z0-9]+', '_', o).strip('_'), o)
                        for o in ops[:2]]
                return '、'.join(shown) + ('…' if len(names) + len(ops) > 3 else '')
            for m in _CALL_FETCH_RE.finditer(code):
                return _fetch_label(m.group(1))
        return ''
    for key in ('command', 'filePath', 'pattern', 'q', 'query', 'url', 'path',
                'symbol', 'code', 'symbols', 'file', 'project', 'kind',
                'description', 'agent', 'name', 'id', 'title'):
        val = args.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip().replace('\n', ' ')[:100]
    nested = args.get('search')
    if isinstance(nested, dict):
        return _tool_detail(nested)
    return ''


def _error_text(err):
    """引擎错误对象 → 原始文案。形状未实测（2026-11-05），防御式拼 name/data.message/message，
    全取不到就序列化兜底；友好化交给 friendly_error。"""
    if isinstance(err, str):
        return err
    if not isinstance(err, dict):
        return str(err)
    bits = []
    if err.get('name'):
        bits.append(str(err['name']))
    data = err.get('data')
    if isinstance(data, dict):
        for k in ('message', 'error'):
            if data.get(k):
                bits.append(str(data[k]))
                break
    elif isinstance(data, str) and data:
        bits.append(data)
    if err.get('message'):
        bits.append(str(err['message']))
    return ': '.join(bits) or json.dumps(err, ensure_ascii=False)[:300]

def _apply_model_alias(provider_id, model_id):
    """构造 prompt 的 model 字段前应用 _MODEL_ALIAS（原因见常量定义处注释）。"""
    ref = f'{provider_id}/{model_id}'
    if ref in _MODEL_ALIAS:
        p, m = _MODEL_ALIAS[ref].split('/', 1)
        return p, m
    return provider_id, model_id


def _session_model(s):
    """会话自己的模型 → 端上口径 {'provider', 'model', 'variant'?}；没有则 None。

    2026-12-02 用户定：每个会话各用各的模型，切会话要跟着换。引擎 `/session`
    每条都带 model{providerID,id,variant}，这里原样回`providerID`（cmd/opencode-go…），
    由端上按 /api/v1/models 的 bridgeProvider 映射回分组 id——守护不猜分组，
    免得两套映射表的真相源分叉。
    variant 为 'default' 等于没选档位，不回字段。
    """
    m = (s or {}).get('model') or {}
    pid = str(m.get('providerID') or '').strip()
    mid = str(m.get('id') or m.get('modelID') or '').strip()
    if not pid or not mid:
        return None
    for ref, alias in _MODEL_ALIAS.items():
        ap, am = alias.split('/', 1)
        if ap == pid and am == mid:
            mid = ref.split('/', 1)[1]
            break
    out = {'provider': pid, 'model': mid}
    v = str(m.get('variant') or '').strip()
    if v and v != 'default':
        out['variant'] = v
    return out


def _resolve_model(provider, model, variant=None):
    """(provider, model)（模型库/桥两侧 id 都可能）→ prompt 的 model 字段 dict；不给就 None。

    variant 是思考强度档位（OpenCode model variant，如 low/medium/high）；
    空串/没给则不写这个字段，让引擎按自己的默认档起跑。
    """
    p = config.bridge_provider_for(provider)
    m = (model or '').strip()
    if not p or not m:
        return None
    p, m = _apply_model_alias(p, m)
    out = {'providerID': p, 'modelID': m}
    v = (variant or '').strip()
    if v:
        out['variant'] = v
    return out


# ---- 发送与事件源（OpenCode 原生机制，守护不做二次流、不记账）----
# 发消息 = 建会话/校验 + prompt_async 异步受理，立刻回 sessionId；输出全部走 serve /event
# 事件流，control 的 GET /api/v1/bridge/events 原样转发给端上（单一真相源，零二次加工）。


def _tail_dangling(sid):
    """会话尾是否挂着悬空 assistant 占位（finish=None 且 tokens 全 0、无 completed）。

    serve 在一步完成时会预创建下一步占位；若轮次到此结束（或轮次异常中断），
    占位就留在尾部且永不落 finished 标记，serve 由此把会话当仍在跑，后续
    prompt_async 受理后静默不执行——消息入库、无 assistant 输出、无任何报错。
    2026-11-06 实证：brave-nebula 靠这种尾巴连吞两条消息（见长期记忆
    serve-dangling-turn-swallows-prompt）。"""

    def _zero(tok):
        return not tok or all(not (tok.get(k) or 0) for k in ('input', 'output', 'reasoning'))

    try:
        msgs = _bridge._request(f'/session/{urllib.parse.quote(sid, safe="")}/message',
                                timeout=CMD_TIMEOUT) or []
    except BridgeChatError:
        return False  # 历史拿不到就不臆断，正常发送
    if not msgs:
        return False
    info = (msgs[-1].get('info') or {})
    if info.get('role') != 'assistant':
        return False
    return info.get('finish') is None and _zero(info.get('tokens') or {}) \
        and not ((info.get('time') or {}).get('completed'))


def _validate_attach_files(files):
    """聊天附件校验：file:// URI 且这台 Mac 上真实可读的文件；返回 serve files 参数形状。

    App 在手机上选完文件向上传到 ~/AI/.tmp（POST /api/v1/files/upload），发送时只带
    上传回包里的绝对路径。serve 会按文件字节判型（改文件名骗不了它），不支持的二进制会
    被替换成一撮说明文字，模型不收——所以在门口先把明面上能拦的拦掉：URI 只有 file://、
    文件必须存在且非空、单批最多 8 个，单个超 20 MiB 直接拒绝（serve 也拒，先说人话）。
    """

    def _fail(msg):
        raise BridgeChatError(msg)

    out = []
    if files is None:
        return out
    if not isinstance(files, list):
        _fail("files 必须是数组")
    MAX_FILES = 8
    MAX_BYTES = 20 * 1024 * 1024
    if len(files) > MAX_FILES:
        _fail(f"一次最多带 {MAX_FILES} 个附件")
    for f in files:
        if not isinstance(f, dict):
            _fail("files 每项都要是对象：{uri, name 可选}")
        uri = (f.get("uri") or "").strip()
        parsed = urllib.parse.urlparse(uri)
        if parsed.scheme != "file" or not parsed.path:
            _fail(f"附件地址要么是 file:// 开头的绝对路径：{uri or '(空)'}")
        raw = urllib.parse.unquote(parsed.path)
        try:
            st = os.stat(raw)
        except OSError:
            _fail(f"附件在这台 Mac 上不存在：{uri}")
        if not os.path.isfile(raw):
            _fail(f"附件只能是文件，不能是目录：{uri}")
        if st.st_size <= 0:
            _fail(f"附件是空文件：{uri}")
        if st.st_size > MAX_BYTES:
            _fail(f"附件超过 20 MiB 上限：{f.get('name') or uri}")
        item = {"uri": uri}
        name = (f.get("name") or "").strip()
        desc = (f.get("description") or "").strip()
        if name:
            item["name"] = name
        if desc:
            item["description"] = desc
        out.append(item)
    return out


def send_prompt(session_id, text, provider=None, model=None, files=None, agent=None, variant=None,
                delivery=None):
    """发一条消息：建会话（或校验已有会话）→ 会话级模型/agent 端点先落地 → prompt_async 受理，
    立刻返回 sessionId。

    轮次本体在 serve 进程里跑：delta/thought/tool/question 等输出全部由 serve /event
    事件流承载；同会话允许连发（OpenCode 自己按会话串行排队）。模型必须在 prompt 受理前
    设好（prompt 一受理就用会话当时的模型起跑），发送前做尾部悬空自愈：
    会话不在桥忙闲跟踪里但尾巴挂着悬空占位时，先 abort 清掉再发，避免新消息被静默吞掉。
    variant 是思考强度档位（OpenCode model variant），随模型一起在受理前落到会话上；
    没带但用户已存的档位属于同一个模型时沿用，避免每一发都掉回引擎默认。
    files 是聊天附件（ [{"uri": "file://…", "name": …}]，见 _validate_attach_files）：
    serve 收理后按文件字节读入并转给模型，图片要走支持视觉的模型才看得见内容。
    delivery 是投递时机（serve 的 Session.Inbox.Delivery，2026-11-30）：省略=steer
    （本轮下一次模型调用前插进去）；"queue"=排在当前轮次之后、轮次跑完再一条条投递。
    端上「任务在跑时再发一条」走 queue，不进会话正文、先进收件箱（见 session_inbox）。
    """
    attachment = _validate_attach_files(files)
    bridge = _bridge
    sid = (session_id or "").strip()
    # variant=None 表示"没意见"（沿用已存档位）；空串是显式的"默认档"，
    # 不能回落到存档，否则用户点「默认」会被上一档悄悄顶回来。
    explicit_variant = variant is not None
    v = (variant or '').strip() or None
    if v is None and not explicit_variant:
        cur = get_model_selection()
        if cur and cur[0] == (provider or '').strip() and cur[1] == (model or '').strip() \
                and len(cur) > 2:
            v = cur[2]
    sel = _resolve_model(provider, model, v)
    if sel is None and not sid:
        # 新会话没指定模型才落到"用户当前选择"；已有会话的模型是会话自己的
        # （2026-12-02 用户定：各会话各用各的），不带模型就沿用，不去覆盖。
        cur = get_model_selection()
        if cur:
            sel = _resolve_model(cur[0], cur[1], cur[2] if len(cur) > 2 else None)
    bridge.ensure()
    if sid:
        # 同会话允许连发：OpenCode 自己按会话串行排队，不需要守护在门口拦一道
        #（拦过的代价是各种标记失真造成的假锁，2026-11-06 用户定：限制通通删掉）
        if not any((s.get("id") or "") == sid for s in _session_infos()):
            raise BridgeChatError(f"会话不存在: {sid}")
        # 尾部悬空自愈：serve 会把这种会话当仍在跑、新 prompt 静默不执行，先清掉尾巴再发。
        # 桥忙闲跟踪里有该会话说明是真在跑的步链轮次（占位是轮转中的正常瞬态），不动它。
        if _tail_dangling(sid):
            h = bridge.health(timeout=2) or {}
            active = set(h.get('activeSessions') or [])
            if sid not in active:
                bridge.abort(sid)
    else:
        # 标题交给 serve 的标题代理：建会话时不带 title（一旦带了标题，serve 就不生成），
        # 首轮跑完后它按对话内容出一句短标题（2026-11-25 实测 2–6 秒落地）。
        # 生成前的空窗、以及生成失败的会话，由 list_sessions / get_session
        # 用首条用户消息兜底，端上不会看到空名或会话 id。
        info = bridge._request("/session", payload={}, timeout=CMD_TIMEOUT) or {}
        sid = info.get("id") or ""
        if not sid:
            raise BridgeChatError("POST /session 未返回会话 id")
    if sel:
        # v2.2.6 起模型选择独立成会话级端点（POST /session/:id/model，字段 id）。
        # 必须在 prompt 受理之前设好：prompt_async 一回收即用会话当时的模型起跑，
        # 先发后设只会让第二轮才换上模型（2026-11-09 用户实测翻车：第一发还走旧模型）。
        # 设模型失败显式报错，绝不降级成"悄悄用旧模型跑"。
        model_ref = {'providerID': sel['providerID'], 'id': sel['modelID']}
        if sel.get('variant'):
            # 思考强度（low/medium/high…）随模型一起在受理前落到会话上
            model_ref['variant'] = sel['variant']
        bridge._request(f"/session/{urllib.parse.quote(sid, safe='')}/model",
                        payload={'model': model_ref}, timeout=CMD_TIMEOUT)
    if agent:
        # agent（build|plan）也是会话级状态：POST /session/:id/agent，字段 agent；
        # 同样必须在 prompt 受理之前切好，否则本轮还按旧 agent 起跑（与模型同一时序教训）。
        bridge._request(f"/session/{urllib.parse.quote(sid, safe='')}/agent",
                        payload={'agent': agent}, timeout=CMD_TIMEOUT)
    payload = {"text": text}
    if attachment:
        payload["files"] = attachment
    if delivery:
        # 显式带上：不给时 serve 默认 steer，与旧行为一致
        payload["delivery"] = delivery
    admitted = bridge._request(f"/session/{urllib.parse.quote(sid, safe='')}/prompt",
                               payload=payload, timeout=CMD_TIMEOUT) or {}
    # 引擎受理时就给了这条用户消息的 id（steer/queue 都有，投递后历史里 id 不变）：
    # 端上长按撤回按它定位，不带回去这一轮就只能等历史回填才有 id。
    return {"sessionId": sid, "messageId": admitted.get("id") or ""}


def abort_session(session_id=None):
    """打断某会话当前在跑的轮次（尽力而为）：给 serve 发 POST /session/:id/interrupt。

    没有在跑的轮次时 serve 也不受影响（幂等）；结果随事件流与会话历史如实呈现。
    """
    sid = (session_id or "").strip()
    if not sid:
        raise BridgeChatError("缺少会话 id")
    bridge0 = _bridge
    _bridge.abort(sid)
    return {"aborted": True, "sessionId": sid}


def revert_session(session_id, message_id):
    """把一条消息及其之后的整段对话撤回（serve v2 两段式 revert）。

    撤回不是"删消息"：serve 先 stage（记下撤回点、算出要清掉的行），再 commit 落库。
    两段中间没有别的写操作，所以这里连着发，成功即整段消失——该消息及之后的正文、
    工具过程、用量记录一起从引擎上下文与库里清掉，下一轮 prompt 从干净上下文起跑。
    （2026-12-06 实测：commit 后 session_message 里没有残留、新 prompt 不带旧内容。）

    只在会话空闲时可用：还在跑时 serve 回 409（SessionBusyError），撤回目标和正在
    生成的上下文打架，得等这一轮收尾。这类失败原样带状态码上抛，由管理面分开报。
    """
    sid = (session_id or '').strip()
    mid = (message_id or '').strip()
    if not sid:
        raise BridgeChatError("缺少会话 id")
    if not mid:
        raise BridgeChatError("缺少消息 id")
    base = f'/session/{urllib.parse.quote(sid, safe="")}'
    _bridge._request(f'{base}/revert/stage',
                     payload={'messageID': mid, 'files': False}, timeout=CMD_TIMEOUT)
    _bridge._request(f'{base}/revert/commit', payload={}, timeout=CMD_TIMEOUT)
    return {"reverted": True, "sessionId": sid, "messageId": mid}


def session_inbox(session_id):
    """会话收件箱：排队等当前轮次跑完的消息（serve GET /session/:id/inbox）。

    只有 delivery=queue 发进去的消息会停留在这里；轮次结束时 serve 按序一条条投递，
    投出去即从箱里消失（端上靠事件流把正文补进正文区）。
    注意这张表不只装排队消息：本轮 steer 的内联插话、以及 synthetic（shell 结果回灌
    这类）也会在里面停一会儿，所以端上必须按 type/delivery 过滤（2026-12-03 实测
    一条 synthetic 被当成排队消息挂在输入框上方）。
    回 [{id, sessionID, time:{created}, type, payload:{text,files?}, delivery}]，
    没排队的会话回空数组（不是 null）。
    """
    sid = (session_id or "").strip()
    if not sid:
        raise BridgeChatError("缺少会话 id")
    rows = _bridge.get(f'/session/{urllib.parse.quote(sid, safe="")}/inbox') or []
    return {"sessionId": sid, "items": rows if isinstance(rows, list) else []}


def session_inbox_remove(session_id, item_id):
    """撤销一条排队消息（serve DELETE /session/:id/inbox/:itemId，成功回 204 空体）。

    只动收件箱：已经在跑或已投递的消息撤不回来（那是打断的活）。
    """
    sid = (session_id or "").strip()
    iid = (item_id or "").strip()
    if not sid or not iid:
        raise BridgeChatError("缺少会话 id 或消息 id")
    _bridge.delete(f'/session/{urllib.parse.quote(sid, safe="")}/inbox/'
                   f'{urllib.parse.quote(iid, safe="")}')
    return {"removed": True, "sessionId": sid, "id": iid}


def _pending_questions():
    """serve 上此刻挂着的待答提问（GET /form，kind=question）：question.asked 是一次性
    事件、无重放，端上错过（会话不在前台、SSE 断开重连、APP 重启）后提问永远不可见，
    会话就永远等答案挂在半空。快照里带上 pending 清单，让端上订阅/回前台时自愈补卡。
    serve 不可达或值为空时如实说明（None=未知，不给假答案）。"""
    forms = None
    try:
        forms = _bridge.get('/form', timeout=2)
    except Exception:  # noqa: BLE001
        forms = None
    if not isinstance(forms, list):
        return None
    out = []
    for f in forms:
        if not isinstance(f, dict) or (f.get('metadata') or {}).get('kind') != 'question':
            continue
        fields = f.get('fields') or []
        out.append({
            'sessionID': (f.get('sessionID') or '').strip(),
            'requestID': (f.get('id') or '').strip(),
            'questions': [{
                # 与事件流同口径：title=小标题，description=问题正文，两个都要给端上，
                # 只取 title 会让待答卡片只显示标题（2026-11-16 用户报）
                'header': (fi.get('title') or '').strip(),
                'question': (fi.get('description') or fi.get('title') or '').strip(),
                'key': fi.get('key'),
                # v2 的多选是 type="multiselect"，没有 multiple 键（2026-11-22 修）
                'multiple': (fi.get('type') or '') == 'multiselect' or bool(fi.get('multiple')),
                'custom': bool(fi.get('custom')),
                'options': [o.get('label') if isinstance(o, dict) else o
                            for o in (fi.get('options') or [])],
            } for fi in fields if isinstance(fi, dict)],
        })
    return out


# subagent 子会话：{sessionID: 是/否}。只用事件流里的 session.created（带 parentID）记，
# 不额外发 HTTP——快照 ticker 15 秒一次，不能顺带查会话列表。作用：守护重启后聊天域
# 仍能认出"这条收尾是子任务的一步"，提醒音才不会在父任务还没跑完时先响一声。
_SUBS = {}
_SUBS_LOCK = threading.Lock()
_SUBS_PRIMED = False


def _note_session_created(props):
    sid = (props.get('sessionID') or '').strip()
    if not sid:
        return
    with _SUBS_LOCK:
        _SUBS[sid] = bool(props.get('parentID'))


def _prime_subs_once():
    """后台补齐一次父子关系（首次用到时触发，只跑一次）。

    引擎不重放 session.created，守护/桥重启后"重启前就开着的子会话"只有会话列表
    这一个是非源（serve 的会话行带 parentID，与 session.created 同一字段）。
    放后台线程跑：会话列表要按项目逐个查，不能卡住事件读取线程。
    """
    global _SUBS_PRIMED
    with _SUBS_LOCK:
        if _SUBS_PRIMED:
            return
        _SUBS_PRIMED = True

    def work():
        global _SUBS_PRIMED
        try:
            infos = _session_infos()
        except Exception:  # noqa: BLE001 — serve 不可达：保持空表，等下次重启再补
            with _SUBS_LOCK:
                _SUBS_PRIMED = False
            return
        with _SUBS_LOCK:
            for s in infos or []:
                sid = (s.get('id') or '').strip()
                if sid:
                    _SUBS.setdefault(sid, bool(s.get('parentID')))

    threading.Thread(target=work, daemon=True, name='bridge-subs-prime').start()


def _sub_sessions():
    _prime_subs_once()
    with _SUBS_LOCK:
        return [sid for sid, is_sub in _SUBS.items() if is_sub]


def _make_snapshot():
    """合成 bridge.status.snapshot：此刻各会话真忙闲（桥旁路跟踪，带 TTL）
    ＋各会话待答提问清单 pending（错过 question.asked 后的自愈数据源，serve 拉不到时省略）
    ＋subs 子会话清单（守护重启后靠它补齐父子关系，提醒音据此静音）。"""
    active = []
    h = _bridge.health(timeout=2)
    for sid in (h or {}).get('activeSessions') or []:
        active.append(sid)
    props = {'active': active, 'subs': _sub_sessions()}
    try:
        pending = _pending_questions()
    except Exception:  # noqa: BLE001 — serve 不可达不炸订阅，快照少带 pending（watch_events 无兜底）
        pending = None
    # 空清单也要带（pending=[]＝"此刻确认没有待答提问"），端上据此才能清掉"等待"标记；
    # 只有拉不到（None）才整个字段缺省＝未知，端上保持旧状态不动
    if pending is not None:
        props['pending'] = pending
    return {'type': 'bridge.status.snapshot', 'properties': props}


def watch_events():
    """订阅 serve 的原始事件流（全部会话，不筛不过滤）：端上实时状态的数据源。

    返回一个队列，第一项是忙闲快照（新订阅者立刻知道真忙闲，终态错过自愈），
    之后每项是 opencode serve 事件原样 dict（type/properties）；消费完
    用 unwatch_events 归还。桥进程退出时队列会收到 None 哨兵，消费方如实转 error。
    """
    q = _bridge.subscribe()
    q.put(_make_snapshot())
    return q


def unwatch_events(q):
    _bridge.unsubscribe(q)