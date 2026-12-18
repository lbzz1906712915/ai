"""归档链路（/v1/archive）：会话正文确定性解析与提炼台账，全部本地读。

职责边界（AI 只做判断，机械动作全在这里）：
- digest()：会话正文确定性解析（zstd → 过滤注入段 → 分角色消息），消灭手写解析脚本的
  "字段路径错/0 字符"类错误；
- ledger：提炼台账（sessionId → 处理时间），只用于「提炼过但没删掉」的会话留到下一班补删。

正文来源：`~/.guard/sessions/<workspace>/<sessionId>/session(.vN)?.jsonl(.zstd)`。
归档清单与批量删除曾走已卸载 macOS Harness 应用的本地 RPC（browser-session 自签令牌），
随该应用一起下线；本模块不再依赖任何外部服务。
"""
import json
import os
import pathlib
import re
import subprocess
import threading
import time

from . import config

LEDGER_VERSION = 1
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


class DigestUnavailable(OSError):
    """会话正文无法解析（正文文件缺失以外的失败，如 zstd 工具不存在）。"""


# ---- 会话正文（digest） ----

def _session_file(session_id):
    """定位会话正文：session(.vN)?.jsonl(.zstd)，版本号大的优先。

    正文文件名带存储单元版本（当前 session.v4.jsonl.zstd）；只认无版本号文件会把
    带版本的会话误判成 headerFound:false，digest 直接报"会话正文不存在"。
    这里按版本号取最新，回退无版本号与明文。
    """
    root = config.SESSIONS_ROOT
    if not root.is_dir():
        raise FileNotFoundError(f'会话目录不存在: {root}')
    for workspace in sorted(root.iterdir()):
        if not workspace.is_dir():
            continue
        direct = workspace / session_id
        if not direct.is_dir():
            continue
        best = None  # (版本号, 路径)：0 = 无版本号
        for cand in direct.iterdir():
            match = re.fullmatch(r'session(?:\.v(\d+))?\.jsonl\.zstd', cand.name)
            if match and cand.is_file():
                version = int(match.group(1) or 0)
                if best is None or version > best[0]:
                    best = (version, cand)
        if best is not None:
            return best[1], workspace.name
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


def canonical_ledger_key(value):
    """台账键唯一形态：opencode- + 会话 id（ses_ 前缀换成 ses-）。

    调用方传原始 id、opencode-ses_xxx、opencode-ses-xxx 都收敛到同一个键。不收敛的后果：
    同一会话两条记录，淘汰时按标准键判活，别名条目被当成会话已删的墓碑清掉。
    """
    k = str(value or '').strip()
    if not k:
        return ''
    if k.startswith('opencode-'):
        tail = k[len('opencode-'):]
    elif k.startswith('ses_') or k.startswith('ses-'):
        tail = k
    else:
        return k
    if tail.startswith('ses_'):
        tail = 'ses-' + tail[len('ses_'):]
    return 'opencode-' + tail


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


def _entry_at(entry):
    """条目只有一个事实：这个会话处理过、什么时候处理的。

    旧版还存 memoryFiles/note，用户改记忆后立刻失准；读时一律收敛成时间。
    """
    return {'at': str((entry or {}).get('at') or '')}


def ledger_get():
    data = _ledger_read()
    entries = {}
    for sid, e in data['entries'].items():
        if not isinstance(e, dict):
            continue
        key = canonical_ledger_key(sid)
        at = str(e.get('at') or '')
        if key not in entries or at > str(entries[key].get('at') or ''):
            entries[key] = _entry_at(e)
    return {'ledgerFile': str(config.ARCHIVE_LEDGER_FILE), 'count': len(entries),
            'entries': entries}


def ledger_add(session_id):
    """只落「这个会话处理过」：不记产出了哪些文件，也不写判定依据。

    产出以记忆文件自身的 updated 为准；台账记映射，用户一改记忆就失准。
    """
    session_id = str(session_id or '').strip()
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{7,120}', session_id):
        raise ValueError('sessionId 格式非法')
    session_id = canonical_ledger_key(session_id)
    with _LEDGER_LOCK:
        data = _ledger_read()
        data['version'] = LEDGER_VERSION
        data['entries'][session_id] = {
            'at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}
        _ledger_write(data)
    return {'sessionId': session_id, 'entry': data['entries'][session_id],
            'count': len(data['entries'])}


def ledger_remove(session_id):
    key = canonical_ledger_key(session_id)
    with _LEDGER_LOCK:
        data = _ledger_read()
        removed = data['entries'].pop(key, None)
        for alias in [k for k in data['entries'] if canonical_ledger_key(k) == key]:
            data['entries'].pop(alias, None)
        if removed is None:
            raise FileNotFoundError(f'台账中没有该会话: {session_id}')
        _ledger_write(data)
    return {'sessionId': key, 'removed': _entry_at(removed),
            'count': len(data['entries'])}


def ledger_prune(live_keys=None, max_age_days=None):
    """淘汰「已经没用」的条目：会话删掉后条目就只是墓碑，没人再查、只让文件越长越大。

    两种判据：
    - live_keys 给了（会话库现有的台账键）：以会话还在不在为准——还在就一直留着（删除失败
      的会话要靠它跨班不被重复提炼），不在了立刻删，这是绝大多数；
    - 时间兜底（只在没给 live_keys 时用）：早于保留期的条目一律删，清掉旧流水线
      （trae/session-）留下的、无法反查的键。
    一条都删不掉时不落盘；文件本身在 .tmp/ 下，每日清理还会再兜一遍。
    """
    days = max(1, int(max_age_days if max_age_days is not None
                       else getattr(config, 'TMP_MAX_AGE_DAYS', 1)))
    cutoff = time.strftime('%Y-%m-%d', time.localtime(time.time() - (days - 1) * 86400))
    live = None if live_keys is None else {canonical_ledger_key(k) for k in live_keys if k}
    with _LEDGER_LOCK:
        data = _ledger_read()
        stale = []
        for sid, entry in data['entries'].items():
            if live is not None:
                gone = canonical_ledger_key(sid) not in live
            else:
                gone = not isinstance(entry, dict) or str(entry.get('at') or '')[:10] < cutoff
            if gone:
                stale.append(sid)
        if not stale:
            return {'pruned': 0, 'count': len(data['entries'])}
        for sid in stale:
            data['entries'].pop(sid, None)
        _ledger_write(data)
    return {'pruned': len(stale), 'count': len(data['entries'])}
