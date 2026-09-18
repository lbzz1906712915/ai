"""归档链路（/v1/archive）：把 archive-learner 的机械步骤做成确定性接口。

职责边界（AI 只做判断，机械动作全在这里）：
- sessions()：归档清单 + 已提炼标记（台账合并），一次拿全；
- digest()：会话正文确定性解析（zstd → 过滤注入段 → 分角色消息），消灭手写解析脚本的
  "字段路径错/0 字符"类错误；
- ledger：提炼台账（sessionId → 产出的记忆文件），跨轮去重的唯一事实源；
- purge()：批量删除编排（查驻留 → 官方 RPC cancel → dsh-better delete → 复核清单），
  409 session-live 语义在这里消化。

鉴权：Harness 本地 RPC 需要 browser-session 签名 cookie（dsh web 401 保护）。这里不依赖
浏览器 cookie 文件：从 ~/.dsh/.credentials.yaml 的 client-connection/browser-session.secret
自签短时令牌（HMAC-SHA256，key 为 base64url 解码后的 32 字节原始密钥，签名对象是
"v1.<b64url(payload)>" 的 payload 段本体）。dsh-better 路由不走这层鉴权。
"""
import base64
import hashlib
import hmac
import json
import logging
import os
import pathlib
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request

from . import config

MAX_BATCH = 50
LEDGER_VERSION = 1
# session-live 补删 worker：驻留会话 cancel 后 dsh-better 仍拒删（409 session-live）时，
# 起后台线程重启 Harness（launchd kickstart）→ 端口恢复后自动重试 delete。
RESTART_DELETE_DELAY_S = 20          # 等本次 HTTP 响应（含给用户的回复）送达后再动手
RESTART_HEALTH_TIMEOUT_S = 180       # 端口恢复等待上限
RESTART_HEALTH_INTERVAL_S = 5
HARNESS_LAUNCHD_SERVICE = os.environ.get('DSH_HARNESS_LAUNCHD_SERVICE', 'com.dsh.harness')
# 注入段前缀：定时精炼/压缩摘要/记忆召回不是对话正文，digest 一律剔除
SKIP_PREFIXES = (
    'Current runtime context',
    'This is an automatically generated checkpoint',
    '[长期记忆召回',
    '<compacted-summary',
    '<system-reminder',
)
MESSAGE_TYPES = {'user/message', 'assistant/message'}
_PER_MESSAGE_CAP = 12000
_TOTAL_CAP = 160000
_TOKEN_TTL_MS = 600_000
_TOKEN_REFRESH_MARGIN_MS = 120_000

_TOKEN_CACHE = {'authority': None, 'cookie': None, 'expires_at': 0, 'secret_key': None}
# 缓存的查-签-存整段过锁（2026-09-14 审计）：并发请求曾双双临期重签、互踩 authority；
# 函数体是纯计算+一次文件读，持锁代价可忽略。
_TOKEN_LOCK = threading.Lock()


class HarnessUnavailable(OSError):
    """Harness 本体不可达 / RPC 鉴权被拒 / 响应不符合契约。"""


class DigestUnavailable(OSError):
    """会话正文无法解析（正文文件缺失以外的失败，如 zstd 工具不存在）。"""


# ---- 鉴权：自签短时令牌 ----

def _b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip('=')


def _browser_secret_key(credentials_file=None) -> bytes:
    """读取 browser-session.secret 并解码为 HMAC 原始密钥（32 字节）。"""
    path = credentials_file or config.HARNESS_CREDENTIALS_FILE
    try:
        text = pathlib.Path(path).read_text(encoding='utf-8')
    except OSError as exc:
        raise HarnessUnavailable(f'凭据文件不可读: {exc}') from None
    m = re.search(r'client-connection/browser-session:.*?secret:\s*"?([A-Za-z0-9_-]{40,})"?',
                  text, re.S)
    if not m:
        raise HarnessUnavailable(f'凭据文件缺少 browser-session 记录: {path}')
    raw = base64.urlsafe_b64decode(m.group(1) + '=' * (-len(m.group(1)) % 4))
    if len(raw) != 32:
        raise HarnessUnavailable('browser-session secret 解码后不是 32 字节')
    return raw


def harness_cookie(authority=None, credentials_file=None):
    """返回 (Cookie 头值, expiresAt 毫秒)；带缓存，临期自动重签。"""
    authority = authority or f'127.0.0.1:{config.HARNESS_LOCAL_PORT}'
    now = int(time.time() * 1000)
    with _TOKEN_LOCK:
        cached = _TOKEN_CACHE
        if (cached['authority'] == authority and cached['cookie']
                and cached['expires_at'] - _TOKEN_REFRESH_MARGIN_MS > now):
            return cached['cookie'], cached['expires_at']
        key = cached['secret_key'] or _browser_secret_key(credentials_file)
        payload = json.dumps({'version': 1, 'authority': authority,
                              'issuedAt': now, 'expiresAt': now + _TOKEN_TTL_MS},
                             separators=(',', ':'))
        body = _b64u(payload.encode())
        token = f'v1.{body}.{_b64u(hmac.new(key, body.encode(), hashlib.sha256).digest())}'
        name = 'dsh-auth-' + _b64u(hashlib.sha256(authority.encode()).digest())
        cookie = f'{name}={token}'
        _TOKEN_CACHE.update({'authority': authority, 'cookie': cookie,
                             'expires_at': now + _TOKEN_TTL_MS, 'secret_key': key})
        return cookie, now + _TOKEN_TTL_MS


# ---- Harness 本地调用 ----

def _request(url, body=None, cookie=None, timeout=20):
    data = json.dumps(body).encode() if body is not None else None
    headers = {'Accept': 'application/json'}
    if data is not None:
        headers['Content-Type'] = 'application/json'
    if cookie:
        headers['Cookie'] = cookie
    req = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            raise HarnessUnavailable('Harness RPC 鉴权被拒（自签令牌无效，凭据可能已轮换）') from None
        # 业务错误（如 dsh-better 删除时的 409 session-live）在响应体里带 JSON 语义，
        # 交给调用方消化，不当成"服务不可达"。
        if exc.code in (400, 404, 409):
            try:
                return json.loads(exc.read().decode('utf-8'))
            except (ValueError, OSError):
                pass
        raise HarnessUnavailable(f'Harness HTTP {exc.code}: {url}') from None
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        raise HarnessUnavailable(f'Harness 不可达: {exc}') from None


def _rpc(method, args):
    """调 Harness typert RPC：POST /api/<namespace>/<method>，payload.args 按参数名封装。"""
    payload = {'type': 'client-request',
               'rpcId': f'gh-{int(time.time() * 1000):x}-{_b64u(__import__("os").urandom(4))}',
               'method': method, 'payload': {'args': args}}
    cookie, _ = harness_cookie()
    answer = _request(f'http://127.0.0.1:{config.HARNESS_LOCAL_PORT}/api/{method}',
                      payload, cookie=cookie)
    result = answer.get('result') if isinstance(answer, dict) else None
    if not isinstance(result, dict):
        raise HarnessUnavailable(f'RPC {method} 响应缺少 result')
    if not result.get('ok'):
        err = result.get('error') or {}
        raise ValueError(f'RPC {method} 失败: {err.get("code")}: {err.get("message")}')
    return result.get('value')


def _dsh_better(path, body=None):
    """调 dsh-better 插件路由（无鉴权层）；失败同样归为 Harness 不可达。"""
    url = f'http://127.0.0.1:{config.HARNESS_LOCAL_PORT}/api/dsh-better/{path}'
    answer = _request(url, body)
    if not isinstance(answer, dict):
        raise HarnessUnavailable(f'dsh-better/{path} 响应不是 JSON 对象')
    return answer


def _archived_items():
    answer = _dsh_better('archived')
    items = answer.get('items') if isinstance(answer, dict) else None
    if not isinstance(items, list):
        raise HarnessUnavailable('dsh-better/archived 响应缺少 items')
    return [it for it in items if isinstance(it, dict) and it.get('id')]


def _live_session_ids():
    value = _rpc('session/list', {'_request': {}})
    items = value.get('items', []) if isinstance(value, dict) else []
    return {it.get('sessionId') for it in items if isinstance(it, dict)}


# ---- 会话正文（digest） ----

def _session_file(session_id):
    root = config.SESSIONS_ROOT
    if not root.is_dir():
        raise FileNotFoundError(f'会话目录不存在: {root}')
    for workspace in sorted(root.iterdir()):
        if not workspace.is_dir():
            continue
        direct = workspace / session_id
        if not direct.is_dir():
            continue
        packed = direct / 'session.jsonl.zstd'
        if packed.is_file():
            return packed, workspace.name
        plain = direct / 'session.jsonl'
        if plain.is_file():
            return plain, workspace.name
    raise FileNotFoundError(f'会话正文不存在: {session_id}')


def _norm_key(text):
    return re.sub(r'[\s\u200b\u200c\u200d\ufeff]+', '', text)


def _extract_texts(obj):
    """从一行会话记录里取出正文文本（只认 user/message 与 assistant/message）。

    agent/inbox/spliced 携带注入收件箱的用户原文，与 user/message 重复出现：
    取其文本参与去重（不直接输出），保证 spliced 在前的会话不会把原文误当重复丢掉。
    """
    kind = obj.get('type')
    if kind == 'user/message':
        data = obj.get('data') or {}
        blocks = data.get('content') if isinstance(data, dict) else None
        return 'user', [b.get('text', '') for b in (blocks or [])
                        if isinstance(b, dict) and b.get('type') == 'text']
    if kind == 'assistant/message':
        data = obj.get('data') or {}
        message = data.get('message') if isinstance(data, dict) else None
        blocks = message.get('content') if isinstance(message, dict) else None
        return 'assistant', [b.get('text', '') for b in (blocks or [])
                             if isinstance(b, dict) and b.get('type') == 'text']
    if kind == 'agent/inbox/spliced':
        texts = []
        for item in (obj.get('data') or {}).get('inserted') or []:
            for b in (item.get('content') if isinstance(item, dict) else None) or []:
                if isinstance(b, dict) and b.get('type') == 'text':
                    texts.append(b.get('text', ''))
        return 'shadow', texts
    return None, []


def digest(session_id, max_messages=200, max_chars=None):
    """解析一个会话的干净正文：分角色消息 + 过滤注入段，容量有上限并标记截断。"""
    session_id = str(session_id or '').strip()
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{7,120}', session_id):
        raise ValueError('sessionId 格式非法')
    max_messages = max(1, min(int(max_messages), 500))
    max_chars = max(2000, min(int(max_chars or _TOTAL_CAP), _TOTAL_CAP))
    path, workspace = _session_file(session_id)
    try:
        if path.suffix == '.zstd':
            proc = subprocess.run([config.ZSTD_BIN, '-dc', str(path)],
                                  capture_output=True, timeout=60)
            if proc.returncode != 0:
                raise DigestUnavailable(f'zstd 解压失败: {proc.stderr.decode("utf-8", "replace")[:200]}')
            raw = proc.stdout.decode('utf-8', 'replace')
        else:
            raw = path.read_text(encoding='utf-8', errors='replace')
    except (OSError, subprocess.SubprocessError) as exc:
        raise DigestUnavailable(f'正文读取失败: {exc}') from None

    messages, seen_keys, shadow_keys = [], set(), set()
    skipped_injected = skipped_dup = total_chars = 0
    truncated = False
    for line in raw.splitlines():
        if len(messages) >= max_messages or total_chars >= max_chars:
            truncated = True
            break
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue
        role, texts = _extract_texts(obj)
        if role is None:
            continue
        if role == 'shadow':
            # spliced 只是收件箱副本：不产出、不参与正文去重，最后按"是否已在正文"单独计数
            for text in texts:
                if text and text.strip() and not text.startswith(SKIP_PREFIXES):
                    shadow_keys.add(_norm_key(text)[:400])
            continue
        for text in texts:
            if not text or not text.strip():
                continue
            if text.startswith(SKIP_PREFIXES):
                skipped_injected += 1
                continue
            key = _norm_key(text)[:400]
            if key in seen_keys:
                skipped_dup += 1
                continue
            seen_keys.add(key)
            shown = text[:_PER_MESSAGE_CAP]
            take = min(len(shown), max_chars - total_chars)
            messages.append({'role': role, 'chars': len(shown),
                             'truncated': len(shown) < len(text), 'text': shown[:take]})
            total_chars += take
            if len(messages) >= max_messages or total_chars >= max_chars:
                truncated = True
                break
    roles = {}
    for m in messages:
        roles[m['role']] = roles.get(m['role'], 0) + 1
    return {'sessionId': session_id, 'workspace': workspace,
            'messageCount': len(messages), 'roleCounts': roles,
            'totalChars': total_chars, 'skippedInjected': skipped_injected,
            'skippedDuplicate': skipped_dup,
            'splicedCopies': sum(1 for k in shadow_keys if k in seen_keys),
            'truncated': truncated,
            'messages': messages}


# ---- 提炼台账 ----

# 台账是整档读-改-写：并发 add/remove 不排队就会互相覆盖丢条目（2026-09-14 审计）。
_LEDGER_LOCK = threading.Lock()


def _ledger_read():
    path = config.ARCHIVE_LEDGER_FILE
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {'version': LEDGER_VERSION, 'entries': {}}
    except (OSError, ValueError) as exc:
        raise OSError(f'提炼台账损坏: {exc}') from None
    if not isinstance(data, dict) or not isinstance(data.get('entries'), dict):
        return {'version': LEDGER_VERSION, 'entries': {}}
    return data


def _ledger_write(data):
    path = config.ARCHIVE_LEDGER_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f'.json.tmp-{os.getpid()}-{int(time.time() * 1000)}')
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
        tmp.replace(path)
    except OSError as exc:
        raise OSError(f'提炼台账写入失败: {exc}') from None


def ledger_get():
    data = _ledger_read()
    entries = {sid: e for sid, e in data['entries'].items() if isinstance(e, dict)}
    return {'ledgerFile': str(config.ARCHIVE_LEDGER_FILE), 'count': len(entries),
            'entries': entries}


def ledger_add(session_id, memory_files, note=''):
    session_id = str(session_id or '').strip()
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{7,120}', session_id):
        raise ValueError('sessionId 格式非法')
    if not isinstance(memory_files, list) or not (1 <= len(memory_files) <= 20):
        raise ValueError('memoryFiles 必须是 1..20 个记忆文件名的数组')
    files = []
    for f in memory_files:
        f = str(f).strip()
        if not f.endswith('.md') or '/' in f or f.startswith('.'):
            raise ValueError(f'memoryFiles 条目必须是同目录 .md 文件名: {f}')
        files.append(f)
    with _LEDGER_LOCK:
        data = _ledger_read()
        data['version'] = LEDGER_VERSION
        data['entries'][session_id] = {
            'memoryFiles': files, 'note': str(note or '')[:200],
            'at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}
        _ledger_write(data)
    return {'sessionId': session_id, 'entry': data['entries'][session_id],
            'count': len(data['entries'])}


def ledger_remove(session_id):
    with _LEDGER_LOCK:
        data = _ledger_read()
        removed = data['entries'].pop(str(session_id or '').strip(), None)
        if removed is None:
            raise FileNotFoundError(f'台账中没有该会话: {session_id}')
        _ledger_write(data)
    return {'sessionId': session_id, 'removed': removed, 'count': len(data['entries'])}


# ---- 清单 / 批量删除 ----

def sessions():
    """归档清单 + 台账标记（是否已提炼、产出了哪些记忆文件）。"""
    items = []
    entries = _ledger_read()['entries']
    for it in _archived_items():
        sid = str(it['id'])
        entry = entries.get(sid)
        items.append({'id': sid,
                      'headerFound': bool(it.get('headerFound')),
                      'artifact': it.get('artifact'),
                      'extracted': entry is not None,
                      'memoryFiles': (entry or {}).get('memoryFiles', []),
                      'extractedAt': (entry or {}).get('at')})
    return {'count': len(items), 'items': items,
            'ledgerFile': str(config.ARCHIVE_LEDGER_FILE)}


def purge(session_ids):
    """批量删除归档会话：先删；删不掉（驻留/运行中）再 cancel+重试；仍不行排重启补删。

    dsh-better 语义：归档会话若未挂在进程内存（session/list 有名字 ≠ 挂载），
    delete 直接成功；只有"挂载且 agent running"或"挂载且 dispose 失败"才 409。
    所以 delete 放最前，cancel 只作为 delete 被拒后的解卡手段，cancel 接口本身
    对未挂载会话会报错，不能当作删除前置条件。
    """
    if not isinstance(session_ids, list) or not (1 <= len(session_ids) <= MAX_BATCH):
        raise ValueError(f'sessionIds 必须是 1..{MAX_BATCH} 个会话 ID 的数组')
    ids = []
    for sid in session_ids:
        sid = str(sid or '').strip()
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{7,120}', sid):
            raise ValueError(f'sessionId 格式非法: {sid!r}')
        ids.append(sid)
    archived_ids = {str(it['id']) for it in _archived_items()}
    results = []
    stale = []
    for sid in ids:
        if sid not in archived_ids:
            results.append({'sessionId': sid, 'deleted': False, 'error': 'not-archived'})
            continue
        answer = _dsh_better('delete', {'sessionId': sid})
        cancelled = None
        if not answer.get('ok'):
            # 解卡：正式 cancel（会中断该会话正在跑的轮次）后再试一次删除
            try:
                value = _rpc('session/cancel', {'request': {'sessionId': sid}})
                cancelled = bool(value.get('accepted')) if isinstance(value, dict) else None
            except ValueError:
                cancelled = False
            if cancelled:
                answer = _dsh_better('delete', {'sessionId': sid})
        if answer.get('ok'):
            results.append({'sessionId': sid, 'deleted': True,
                            'removedArtifact': answer.get('removedArtifact') is True,
                            'cancelled': cancelled})
        elif str(answer.get('error') or 'unknown') == 'session-live':
            stale.append(sid)
            results.append({'sessionId': sid, 'deleted': False, 'cancelled': cancelled,
                            'error': 'session-live', 'willRetryAfterRestart': True,
                            'hint': '会话驻留且删除被拒，已排定后台任务：稍后重启'
                                    ' Harness 并自动补删，无需再调一次'})
        else:
            results.append({'sessionId': sid, 'deleted': False, 'cancelled': cancelled,
                            'error': str(answer.get('error') or 'unknown')})
    scheduled = _spawn_restart_delete_worker(stale)
    remaining = [str(it['id']) for it in _archived_items()]
    payload = {'results': results,
               'deletedCount': sum(1 for r in results if r.get('deleted')),
               'remaining': remaining, 'remainingCount': len(remaining)}
    if scheduled:
        payload['warnings'] = [{'code': 'SESSION_LIVE_RESTART_SCHEDULED',
                                'message': f'{len(stale)} 个驻留会话删除被拒，已排定'
                                           f' {RESTART_DELETE_DELAY_S} 秒后重启 Harness'
                                           '（本次请求完成后）并自动补删，本轮对话会被中断'}]
    return payload


def _harness_alive():
    """Harness 可服务判定：/ 有任意 HTTP 响应即可（401=token 门，也代表已起来）。"""
    try:
        urllib.request.urlopen(
            f'http://127.0.0.1:{config.HARNESS_LOCAL_PORT}/', timeout=3).read(64)
        return True
    except urllib.error.HTTPError:
        return True  # 401 token 门 / 3xx 重定向都算活
    except Exception:
        return False


def _restart_harness_and_wait():
    """kickstart 重启 Harness（launchd 保活拉回），轮询恢复；成功 True，失败记日志。"""
    log = logging.getLogger('unified-daemon')
    log.info('archive-purge: kickstart 重启 Harness 补删驻留会话')
    subprocess.run(['/bin/launchctl', 'kickstart', '-k',
                    f'gui/{os.getuid()}/{HARNESS_LAUNCHD_SERVICE}'],
                   capture_output=True, timeout=30)
    deadline = time.time() + RESTART_HEALTH_TIMEOUT_S
    while time.time() < deadline:
        if _harness_alive():
            log.info('archive-purge: Harness 已恢复，开始补删')
            return True
        time.sleep(RESTART_HEALTH_INTERVAL_S)
    log.error('archive-purge: 重启后 %ds 内 Harness 未恢复，放弃补删，下次 purge 再试',
              RESTART_HEALTH_TIMEOUT_S)
    return False


def _spawn_restart_delete_worker(session_ids):
    """有删不掉的驻留会话才排 worker：延迟到本次响应送达后执行，重启后逐个补删。"""
    stale = [str(s) for s in dict.fromkeys(session_ids) if s]
    if not stale:
        return False

    def worker():
        time.sleep(RESTART_DELETE_DELAY_S)
        if not _restart_harness_and_wait():
            return
        for sid in stale:
            try:
                _dsh_better('delete', {'sessionId': sid})
            except HarnessUnavailable:
                return  # Harness 又挂了：留待下次 purge

    threading.Thread(target=worker, name='archive-purge-restart', daemon=True).start()
    return True
