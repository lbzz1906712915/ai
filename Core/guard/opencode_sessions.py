"""OpenCode 会话正文解析与删除（双布局）。

OpenCode 换过会话存储布局，同一个 SQLite 库里并存两套表：

- v1（opencode ≤1.19.x）：`session` / `message` / `part`。
  正文在 `message.data.role` + `part.data`（part.type=='text' 才是正文，
  reasoning/tool/patch 等一律不要）。
- v2（opencode ≥2.2.x）：`session_v2` / `session_message` / `session_part`。
  正文在 `session_message.data`：user 消息是 `data.text`，assistant 消息是
  `data.content[]` 里 type=='text' 的项；`data` 里还有 finish/tokens/cost 等
  元数据，不要混进正文。`session_message.type` 除 user/assistant 外还有
  model-switched/idle/compaction 等系统记录，一律跳过。

本模块只做机械动作：列会话、读干净正文、删会话。
"哪些内容值得长期记忆"是判断题，交给模型（见 guard/opencode_distill.py 与技能正文）。

删除走两条路：
- v2：serve 的 `DELETE /api/session/:id`（经桥，桥已处理 serve 的 Basic 鉴权）；
- v1：serve 看不见、CLI 也删不到，直接写 SQLite。
  SQLite 的 `ON DELETE CASCADE` 默认不生效（foreign_keys pragma 关闭），
  所以这里显式按依赖顺序删各表，不依赖级联。
"""
import json
import os
import pathlib
import re
import sqlite3
import threading
import time
import urllib.parse

from . import archive, config

DB_FILE = config.OPENCODE_DB_FILE

# 每条消息正文上限与总上限（与 archive.digest 同量级，防止单会话把上下文撑爆）
_PER_MESSAGE_CAP = 12000
_TOTAL_CAP = 160000

_V1_TABLES = ('part', 'message', 'session')
_V2_TABLES = ('session_part', 'session_message', 'session_v2')
# 无外键约束但按 session_id 挂着的表，一并清掉，别留孤儿行
_SID_TABLES = ('todo', 'session_inbox', 'session_share')


class SessionUnavailable(OSError):
    """会话正文读不出来（库不存在/被锁/会话不存在）。"""


def _connect():
    """打开会话库（只做 SELECT 的读路径也用普通连接，WAL 读更稳）。"""
    path = pathlib.Path(DB_FILE)
    if not path.is_file():
        raise SessionUnavailable(f'OpenCode 会话库不存在: {path}')
    conn = sqlite3.connect(str(path), timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def _table_exists(conn, name):
    row = conn.execute("select 1 from sqlite_master where type='table' and name=?", (name,)).fetchone()
    return row is not None


def _norm_key(text):
    return archive._norm_key(text)


def _session_ids(conn):
    """库里全部会话 id（v1 + v2 并集）。"""
    ids = []
    for table in ('session', 'session_v2'):
        if not _table_exists(conn, table):
            continue
        for row in conn.execute(f'select id from {table}'):
            sid = (row['id'] or '').strip()
            if sid:
                ids.append(sid)
    return ids


def layout_of(conn, session_id):
    """'v1' / 'v2' / None（不存在）。"""
    for table, tag in (('session', 'v1'), ('session_v2', 'v2')):
        if not _table_exists(conn, table):
            continue
        row = conn.execute(f'select 1 from {table} where id=?', (session_id,)).fetchone()
        if row is not None:
            return tag
    return None


def list_sessions():
    """全部会话清单（v1 + v2）：[{id,title,layout,version,messageCount,createdAt,updatedAt}]。

    时间给毫秒时间戳与 ISO 串各一份：AI 读 ISO，程序读毫秒。
    """
    out = []
    conn = _connect()
    try:
        for table, tag in (('session', 'v1'), ('session_v2', 'v2')):
            if not _table_exists(conn, table):
                continue
            msg_table = 'message' if tag == 'v1' else 'session_message'
            has_msg = _table_exists(conn, msg_table)
            for row in conn.execute(f'select * from {table}'):
                sid = (row['id'] or '').strip()
                if not sid:
                    continue
                count = 0
                if has_msg:
                    if tag == 'v1':
                        count = conn.execute(
                            'select count(*) from message where session_id=?', (sid,)).fetchone()[0]
                    else:
                        count = conn.execute(
                            "select count(*) from session_message where session_id=? and type in ('user','assistant')",
                            (sid,)).fetchone()[0]
                keys = row.keys()
                created = row['time_created'] if 'time_created' in keys else None
                updated = row['time_updated'] if 'time_updated' in keys else None
                out.append({
                    'id': sid,
                    'title': (row['title'] or '') if 'title' in keys else '',
                    'layout': tag,
                    'version': (row['version'] or '') if 'version' in keys else '',
                    'directory': (row['directory'] or '') if 'directory' in keys else '',
                    'messageCount': count,
                    'createdAt': _iso(created),
                    'updatedAt': _iso(updated),
                    'timeCreated': created,
                    'timeUpdated': updated,
                })
    finally:
        conn.close()
    out.sort(key=lambda s: (s.get('timeUpdated') or 0), reverse=True)
    return out


def last_compaction_times():
    """各会话最后一次「压缩完成」的毫秒时间戳：{session_id: ms}。

    存在的理由：压缩不改任何一条消息的 tokens，serve 的 /session/:id/message 里也看不到压缩记录，
    所以压缩完成到下一轮 assistant 消息之间，只看消息用量会一直显示压缩前的旧水位
    （2026-11-11 用户报"压缩完还占四十几、是不是没压成功"）。水位侧拿这张表判断"压缩比用量新"。

    v2 才把压缩写进 session_message.type='compaction'，只认 status=='completed'；
    v1（opencode ≤1.19）没有这张表，返回空表即可。
    """
    out = {}
    try:
        conn = _connect()
    except SessionUnavailable:
        return out
    try:
        if not _table_exists(conn, 'session_message'):
            return out
        rows = conn.execute(
            "select session_id, time_created, data from session_message where type='compaction'")
        for sid, ts, data in rows:
            try:
                rec = json.loads(data or '{}')
            except (TypeError, ValueError):
                rec = {}
            if not isinstance(rec, dict) or rec.get('status') != 'completed':
                continue
            if not isinstance(ts, (int, float)) or not sid:
                continue
            if ts > out.get(sid, 0):
                out[sid] = int(ts)
    finally:
        conn.close()
    return out


def _iso(ms):
    if not ms:
        return ''
    try:
        return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(int(ms) / 1000))
    except (TypeError, ValueError, OSError):
        return ''


def _extract_v1(conn, session_id):
    """v1 正文：message.data.role + part.type=='text'。"""
    out = []
    rows = conn.execute(
        'select id, data from message where session_id=? order by time_created, id', (session_id,)).fetchall()
    for m in rows:
        try:
            data = json.loads(m['data'] or '{}')
        except ValueError:
            continue
        role = data.get('role')
        if role not in ('user', 'assistant'):
            continue
        for p in conn.execute('select data from part where message_id=? order by time_created, id',
                              (m['id'],)).fetchall():
            try:
                pd = json.loads(p['data'] or '{}')
            except ValueError:
                continue
            if pd.get('type') != 'text':
                continue
            text = pd.get('text') or ''
            if text.strip():
                out.append((role, text))
    return out


def _parts_by_message(conn, session_id):
    """库内分段 {message_id: [part data, …]}（按 ordinal 正序）。

    新版引擎把正文/思考/工具写进 session_part，session_message.data.content 留空；
    只读 content 的库内还原会把助手整条读空（2026-12-18 用户报「会话只渲染出我的话」）。
    """
    out = {}
    try:
        rows = conn.execute(
            'select message_id, data from session_part where session_id=? '
            'order by message_id, ordinal', (session_id,)).fetchall()
    except sqlite3.Error:
        return out
    for r in rows:
        try:
            d = json.loads(r['data'] or '{}')
        except ValueError:
            continue
        if isinstance(d, dict):
            out.setdefault(r['message_id'], []).append(d)
    return out


def _extract_v2(conn, session_id):
    """v2 正文：session_message（type in user/assistant）的 data.text / data.content[].text。"""
    out = []
    rows = conn.execute(
        "select id, type, data from session_message where session_id=? and type in ('user','assistant') "
        'order by seq, time_created', (session_id,)).fetchall()
    segs = _parts_by_message(conn, session_id)
    for r in rows:
        try:
            data = json.loads(r['data'] or '{}')
        except ValueError:
            continue
        if r['type'] == 'user':
            texts = [data.get('text') or '']
        else:
            content = data.get('content') or segs.get(r['id']) or []
            texts = []
            for item in content:
                if isinstance(item, dict) and item.get('type') == 'text':
                    texts.append(item.get('text') or '')
        for text in texts:
            if text.strip():
                out.append((r['type'], text))
    return out


def message_v1(m):
    """单条 v2 事件（session_message.data 的字段 + id/type）→ serve 旧契约行 {info, parts}。

    桥的 /session/{id}/message 回包（opencode_bridge._messages_v1）与这里的库内还原
    共用同一套形状，别再各写一份。附件回填口径见下方注释（2026-11-10/11-18 用户报）。
    """
    t = m.get('type')
    parts = []
    if t == 'user':
        parts.append({'type': 'text', 'text': m.get('text') or ''})
        for f in (m.get('files') or []):
            if not isinstance(f, dict):
                continue
            name = (f.get('name') or '').strip()
            # 附件回放：文件名当正文回填（不外泄 base64 data），端上气泡里看得见附件用过。
            mime = (f.get('mime') or '').strip().lower()
            src = f.get('source')
            uri = (src.get('uri') or '') if isinstance(src, dict) else ''
            path = urllib.parse.unquote(uri[len('file://'):]) \
                if uri.startswith('file://') else ''
            label = name or (mime or '文件')
            if path:
                kind = '图片' if mime.startswith('image/') else '附件'
                parts.append({'type': 'text', 'text': '\n' + f'[{kind} {label}]({path})'})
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
    return {'info': {'id': m.get('id'), 'role': t,
                     'time': m.get('time') or {},
                     'finish': m.get('finish'),
                     'error': m.get('error'),
                     # 用量与模型随行（2026-11-11）：会话水位折算靠它
                     'tokens': m.get('tokens') or {},
                     'model': m.get('model') or {}},
            'parts': parts}


def messages_v1(session_id):
    """全会话消息（不受 200 条上限），形状与 serve /session/{id}/message 一致。

    serve 那个接口把 limit 卡死在 200（>200 直接 400，也没有 before/offset 翻页），
    历史一长就只回最后 200 行系统记录、对话只剩尾巴——2026-12-03 用户报聊天页
    「记录缺失、只剩一个工具面板」就是这个上限造成的。v2 布局的库里有全量，
    直接按 seq 还原；v1 布局/读不到库返回 None，调用方退回 serve。
    """
    session_id = str(session_id or '').strip()
    if not session_id:
        return None
    try:
        conn = _connect()
        try:
            if layout_of(conn, session_id) != 'v2':
                return None
            rows = conn.execute(
                "select id, type, data from session_message where session_id=? "
                "and type in ('user','assistant') order by seq", (session_id,)).fetchall()
            segs = _parts_by_message(conn, session_id)
        finally:
            conn.close()
    except (SessionUnavailable, sqlite3.Error):
        return None
    out = []
    for r in rows:
        try:
            data = json.loads(r['data'] or '{}')
        except ValueError:
            continue
        if not isinstance(data, dict):
            continue
        data['id'] = r['id']
        data['type'] = r['type']
        # content 空但库里有分段：按分段还原，否则助手整条读空（见 _parts_by_message）
        if not data.get('content') and segs.get(r['id']):
            data['content'] = segs[r['id']]
        out.append(message_v1(data))
    return out


def message_counts():
    """各会话 user/assistant 条数：{sid: n}。serve 的统计会被 200 条上限截断，
    这里直接数库，列表页的条数才准。读不到库返回 {}。"""
    out = {}
    try:
        conn = _connect()
        try:
            if not _table_exists(conn, 'session_message'):
                return {}
            for r in conn.execute(
                    "select session_id sid, count(*) c from session_message "
                    "where type in ('user','assistant') group by session_id"):
                out[r['sid']] = r['c']
        finally:
            conn.close()
    except (SessionUnavailable, sqlite3.Error):
        return {}
    return out


def digest(session_id, max_messages=200, max_chars=None):
    """会话干净正文：{sessionId, layout, title, messages:[{role,text}], ...}。

    剔除注入段（运行时上下文/压缩摘要/记忆召回/system-reminder）与重复消息，
    复用 archive.SKIP_PREFIXES 与 archive._norm_key（口径与归档链路一致）。
    """
    session_id = str(session_id or '').strip()
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{7,120}', session_id):
        raise ValueError('sessionId 格式非法')
    max_messages = max(1, min(int(max_messages), 500))
    max_chars = max(2000, min(int(max_chars or _TOTAL_CAP), _TOTAL_CAP))

    conn = _connect()
    try:
        tag = layout_of(conn, session_id)
        if tag is None:
            raise FileNotFoundError(f'会话不存在: {session_id}')
        title = ''
        table = 'session' if tag == 'v1' else 'session_v2'
        row = conn.execute(f'select title from {table} where id=?', (session_id,)).fetchone()
        if row is not None:
            title = row['title'] or ''
        raw = _extract_v1(conn, session_id) if tag == 'v1' else _extract_v2(conn, session_id)
    finally:
        conn.close()

    messages, seen = [], set()
    skipped_injected = skipped_dup = total_chars = 0
    truncated = False
    for role, text in raw:
        if len(messages) >= max_messages or total_chars >= max_chars:
            truncated = True
            break
        if not text or not text.strip():
            continue
        if text.startswith(archive.SKIP_PREFIXES):
            skipped_injected += 1
            continue
        key = _norm_key(text)[:400]
        if key in seen:
            skipped_dup += 1
            continue
        seen.add(key)
        shown = text[:_PER_MESSAGE_CAP]
        take = min(len(shown), max_chars - total_chars)
        messages.append({'role': role, 'chars': take,
                         'truncated': len(shown) < len(text), 'text': shown[:take]})
        total_chars += take

    return {'sessionId': session_id, 'layout': tag, 'title': title,
            'messages': messages, 'totalMessages': len(messages),
            'totalChars': total_chars, 'skippedInjected': skipped_injected,
            'skippedDuplicate': skipped_dup, 'truncated': truncated}


def _delete_sqlite(session_id, tag):
    """直写 SQLite 删会话（v1 走这条路；v2 兜底也用它）。"""
    conn = _connect()
    try:
        tables = _V1_TABLES if tag == 'v1' else _V2_TABLES
        for name in tables:
            if not _table_exists(conn, name):
                continue
            if name == 'session' or name == 'session_v2':
                conn.execute(f'delete from {name} where id=?', (session_id,))
            else:
                conn.execute(f'delete from {name} where session_id=?', (session_id,))
        for name in _SID_TABLES:
            if _table_exists(conn, name):
                conn.execute(f'delete from {name} where session_id=?', (session_id,))
        conn.commit()
    finally:
        conn.close()


def delete_session(session_id):
    """删会话：v2 优先走 serve（DELETE /api/session/:id），失败再直写 SQLite；v1 直接写 SQLite。

    幂等：会话已经不在了返回 deleted=False，不报错。
    """
    session_id = str(session_id or '').strip()
    if not session_id:
        raise ValueError('缺少 sessionId')
    conn = _connect()
    try:
        tag = layout_of(conn, session_id)
    finally:
        conn.close()
    if tag is None:
        return {'id': session_id, 'deleted': False, 'layout': None, 'method': 'none'}

    method = 'sqlite'
    if tag == 'v2':
        try:
            from . import bridge
            res = bridge.delete_session(session_id)
            if isinstance(res, dict) and res.get('deleted'):
                method = 'serve'
        except Exception:  # noqa: BLE001 — serve 不可用就退回 SQLite 直删
            method = 'sqlite'

    if method == 'sqlite':
        _delete_sqlite(session_id, tag)

    conn = _connect()
    try:
        gone = layout_of(conn, session_id) is None
    finally:
        conn.close()
    return {'id': session_id, 'deleted': gone, 'layout': tag, 'method': method}


def ledger_key(session_id):
    """台账键：opencode-<会话id>（会话 id 里的下划线换连字符，与既有 7 条对齐）。"""
    sid = str(session_id or '').strip()
    return 'opencode-' + sid.replace('_', '-') if sid else ''


def session_from_ledger_key(key):
    """台账键 → 会话 id（还原不了返回空串）。"""
    k = str(key or '').strip()
    if not k.startswith('opencode-'):
        return ''
    tail = k[len('opencode-'):]
    if tail.startswith('ses-'):
        return 'ses_' + tail[len('ses-'):]
    return tail.replace('-', '_')


# ---- 锁定会话（用户长期选择，深夜提炼不删） ----

# 整档读-改-写：并发上锁/解锁不排队会互相覆盖丢条目（与提炼台账同一个坑）。
_LOCK_FILE_LOCK = threading.Lock()

_SESSION_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{7,120}')


def _locks_read():
    path = pathlib.Path(config.OPENCODE_LOCK_FILE)
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return []
    except (OSError, ValueError):
        return []
    items = data.get('sessions') if isinstance(data, dict) else data
    if not isinstance(items, list):
        return []
    return [str(s) for s in items if str(s or '').strip()]


def _locks_write(sessions):
    path = pathlib.Path(config.OPENCODE_LOCK_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f'.json.tmp-{os.getpid()}-{int(time.time() * 1000)}')
    tmp.write_text(json.dumps({'sessions': sorted(sessions)}, ensure_ascii=False, indent=1),
                   encoding='utf-8')
    tmp.replace(path)


def locked_sessions():
    """全部锁住的会话 id 集合：提炼删会话前按它过滤。"""
    return set(_locks_read())


def set_session_lock(session_id, locked):
    """锁上/解锁一个会话，回 {id, locked, lockedSessions}。幂等。

    这是用户的长期选择，只动这一个文件；会话本身被删掉后条目留着无害
    （重新建同名 id 的概率为零），下次解锁顺手清。
    """
    sid = str(session_id or '').strip()
    if not _SESSION_ID.fullmatch(sid):
        raise ValueError('sessionId 格式非法')
    with _LOCK_FILE_LOCK:
        current = set(_locks_read())
        if locked:
            current.add(sid)
        else:
            current.discard(sid)
        _locks_write(current)
    return {'id': sid, 'locked': bool(locked), 'lockedSessions': sorted(current)}

