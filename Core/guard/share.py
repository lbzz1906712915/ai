"""临时分享链接：让不在设备白名单里的设备（访客手机/平板/临时电脑）经隧道取本机文件。

为什么单独一个模块：文件管理面靠 X-Android-ID 白名单鉴权，访客设备没有这个标识。
「把这个安装包/这个目录临时挂出去给人下」是高频需求（2026-11-29 用户定），
需要一条有时效、可撤销、只读、只覆盖指定路径的旁路。

口径：
- 凭 token 访问：22 位 URL 安全随机串，不可枚举，不进白名单；撤销即失效；
- 默认 24 小时过期，最长 7 天；过期条目在读取时就地清掉，不留半截记录；
- 只读：下载文件、列目录、下载目录里的文件，不改不删；
- 分享的是路径本身：目录只能在其内部向下导航，出不去（穿越一律当作不存在）；
- 文件本身不复制、不打包：链接指向原文件，过期只失效链接，不动用户的文件。

记录存 `Core/state/share-links.json`，一个 token 一条。
"""
import json
import os
import pathlib
import re
import secrets
import threading
import time

from . import config, files, util

DEFAULT_TTL_HOURS = 24
MAX_TTL_HOURS = 7 * 24
TOKEN_BYTES = 16
_LOCK = threading.Lock()


def _state_path():
    return pathlib.Path(config.STATE_DIR) / 'share-links.json'


def _now():
    return time.time()


def _iso(ts):
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(ts))


def _load():
    try:
        doc = json.loads(_state_path().read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    items = doc.get('items') if isinstance(doc, dict) else None
    return items if isinstance(items, dict) else {}


def _save(items):
    path = _state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({'version': 1, 'updatedAt': _iso(_now()), 'items': items},
                         ensure_ascii=False, indent=2)
    tmp = path.with_name('.%s.%s.tmp' % (path.name, os.getpid()))
    tmp.write_text(payload, encoding='utf-8')
    os.replace(tmp, path)


def alive(entry, now=None):
    """这条链接现在还能用吗（过期、超下载次数都算失效）。"""
    now = _now() if now is None else now
    try:
        expires = float(entry.get('expiresAt') or 0)
    except (TypeError, ValueError):
        return False
    if not expires or expires <= now:
        return False
    try:
        limit = int(entry.get('maxDownloads') or 0)
        hits = int(entry.get('hits') or 0)
    except (TypeError, ValueError):
        return False
    if limit and hits >= limit:
        return False
    return True


def _prune(items):
    """就地把失效条目摘掉；返回是否有改动。"""
    dead = [token for token, entry in items.items() if not alive(entry)]
    for token in dead:
        items.pop(token, None)
    return bool(dead)


# ---- 公网/局域网地址：链接要能直接发给别人，所以现读隧道端口，不写死 ----

def _remote_port_for(local_port):
    """frpc 配置里 localPort=<守护端口> 那条代理的 remotePort（换节点后端口可能变）。"""
    for path in (config.FRPC_RUNTIME_CONFIG, config.FRPC_CONFIG):
        try:
            text = pathlib.Path(path).read_text(encoding='utf-8')
        except OSError:
            continue
        for block in re.split(r'(?=^\[\[proxies\]\])', text, flags=re.M):
            m_local = re.search(r'^localPort\s*=\s*(\d+)', block, re.M)
            m_remote = re.search(r'^remotePort\s*=\s*(\d+)', block, re.M)
            if m_local and m_remote and int(m_local.group(1)) == int(local_port):
                return int(m_remote.group(1))
    return None


def public_base():
    """隧道公网基址（访客设备走这条）；隧道端口读不到时回落到守护端口本身。"""
    host = config.frp_server_host()
    port = _remote_port_for(config.CONTROL_PORT) or config.CONTROL_PORT
    return f'http://{host}:{port}'


def lan_base():
    """局域网基址（同一个 WiFi 时更快，不消耗隧道流量）。"""
    ip = util.lan_self_address()
    return f'http://{ip}:{config.CONTROL_PORT}' if ip else None


# ---- 增删查 ----


def create(raw_path, ttl_hours=None, label='', max_downloads=0):
    """给一个文件或目录开一条临时链接，返回记录（含公网/局域网两个地址）。"""
    target = files.resolve(raw_path)
    if not target.exists():
        raise ValueError(f'这个位置不存在：{target}')
    try:
        ttl = int(ttl_hours) if ttl_hours not in (None, '') else DEFAULT_TTL_HOURS
    except (TypeError, ValueError):
        raise ValueError('ttlHours 要是整数小时') from None
    if ttl < 1 or ttl > MAX_TTL_HOURS:
        raise ValueError(f'ttlHours 要在 1–{MAX_TTL_HOURS} 小时之间（默认 {DEFAULT_TTL_HOURS}）')
    try:
        limit = int(max_downloads or 0)
    except (TypeError, ValueError):
        raise ValueError('maxDownloads 要是整数（0 表示不限次数）') from None
    if limit < 0:
        raise ValueError('maxDownloads 不能是负数')

    is_dir = target.is_dir()
    try:
        size = None if is_dir else target.stat().st_size
    except OSError as exc:
        raise ValueError(f'读不了这个路径：{exc}') from None

    now = _now()
    with _LOCK:
        items = _load()
        _prune(items)
        for _ in range(5):
            token = secrets.token_urlsafe(TOKEN_BYTES)
            if token not in items:
                break
        else:
            raise ValueError('生成 token 失败，请重试')
        entry = {
            'token': token,
            'kind': 'dir' if is_dir else 'file',
            'path': str(target),
            'name': target.name or str(target),
            'size': size,
            'sizeText': '' if is_dir else files.size_text(size),
            'label': (label or '').strip()[:80],
            'createdAt': now,
            'expiresAt': now + ttl * 3600,
            'ttlHours': ttl,
            'maxDownloads': limit,
            'hits': 0,
            'bytesSent': 0,
            'lastHitAt': None,
        }
        items[token] = entry
        _save(items)
    return describe(entry)


def describe(entry):
    """对外形状：记录 + 现算的地址与剩余时间（不把内部 epoch 直接丢给人用）。"""
    token = entry['token']
    pub = public_base()
    lan = lan_base()
    now = _now()
    try:
        expires = float(entry.get('expiresAt') or 0)
    except (TypeError, ValueError):
        expires = 0
    out = dict(entry)
    out.update({
        'url': f'{pub}/s/{token}',
        'lanUrl': f'{lan}/s/{token}' if lan else None,
        'expiresAtIso': _iso(expires) if expires else None,
        'createdAtIso': _iso(float(entry.get('createdAt') or now)),
        'remainingHours': round(max(0.0, expires - now) / 3600, 2) if expires else 0,
        'expired': not alive(entry, now),
    })
    out.pop('expiresAt', None)
    out.pop('createdAt', None)
    if str(entry.get('path') or '').startswith(str(config.TMP_DIR)):
        out['warning'] = ('这个文件在 ~/AI/.tmp 下，守护每天零点会清掉过期条目；'
                          '要长期分享，先把文件复制到别处再开链接')
    return out


def resolve(token):
    """按 token 取一条可用记录；顺带清掉失效的。"""
    token = (token or '').strip()
    if not token or not re.fullmatch(r'[A-Za-z0-9_-]{10,64}', token):
        return None
    with _LOCK:
        items = _load()
        entry = items.get(token)
        if entry is None:
            _prune(items)  # 顺手清垃圾，但不为一次未命中就重写文件
            return None
        if not alive(entry):
            items.pop(token, None)
            _save(items)
            return None
        return dict(entry)


def record_hit(token, nbytes=0):
    """记一次真实取用（下载完成或列目录），用于「谁在下载、还剩多少」。"""
    with _LOCK:
        items = _load()
        entry = items.get(token)
        if not entry or not alive(entry):
            return
        entry['hits'] = int(entry.get('hits') or 0) + 1
        entry['bytesSent'] = int(entry.get('bytesSent') or 0) + max(0, int(nbytes or 0))
        entry['lastHitAt'] = _now()
        _save(items)


def listing():
    """全部有效链接（新的在前），顺带清理过期条目。"""
    with _LOCK:
        items = _load()
        if _prune(items):
            _save(items)
        rows = [describe(entry) for entry in items.values()]
    rows.sort(key=lambda x: x.get('createdAtIso') or '', reverse=True)
    return {'ok': True, 'count': len(rows), 'items': rows,
            'publicBase': public_base(), 'lanBase': lan_base()}


def revoke(token=None, expired_only=False):
    """撤销一条链接；token 为空且 expired_only 时只清过期条目。"""
    with _LOCK:
        items = _load()
        removed = []
        if expired_only or not token:
            for key in [k for k, v in items.items() if not alive(v)]:
                items.pop(key, None)
                removed.append(key)
        else:
            key = str(token).strip()
            if key in items:
                items.pop(key, None)
                removed.append(key)
        if removed:
            _save(items)
    if token and not expired_only and not removed:
        raise ValueError('没有这条链接，可能已经过期或被撤销')
    return {'ok': True, 'removed': removed, 'count': len(removed)}


# ---- 目录页：给浏览器看的那一张 ----

def _rel(target, root):
    try:
        return str(target.relative_to(root)).replace(os.sep, '/')
    except ValueError:
        return ''


def locate(entry, sub=''):
    """把 /s/<token>/<sub> 落到真实路径；越界一律当不存在。"""
    root = pathlib.Path(entry['path']).resolve()
    sub = (sub or '').strip('/')
    if not sub:
        return root
    target = (root / sub).resolve()
    if target != root and root not in target.parents:
        return None
    return target


_PAGE = ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
         '<meta name="viewport" content="width=device-width,initial-scale=1">'
         '<title>__TITLE__</title><style>'
         ':root{color-scheme:light dark}'
         'body{margin:0;padding:20px 16px 48px;font:16px/1.6 -apple-system,'
         'BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;'
         'background:#fafafa;color:#1c1c1e}'
         '@media(prefers-color-scheme:dark){body{background:#111214;color:#e6e8ec}'
         'a{color:#7cb0ff!important}.card{background:#191b1f!important;border-color:#2a2d33!important}'
         '.muted{color:#8b929e!important}}'
         '.wrap{max-width:720px;margin:0 auto}'
         'h1{font-size:18px;margin:0 0 4px;word-break:break-all}'
         '.muted{color:#6b7280;font-size:13px;margin:0 0 16px}'
         '.card{background:#fff;border:1px solid #e5e7eb;border-radius:12px;padding:6px 14px;margin:0 0 12px}'
         'a.row{display:flex;justify-content:space-between;gap:12px;padding:11px 0;'
         'border-bottom:1px solid rgba(128,128,128,.18);text-decoration:none;color:#1c1c1e}'
         'a.row:last-child{border-bottom:0}'
         'a.row .name{word-break:break-all}'
         'a.row .size{color:#6b7280;font-size:13px;white-space:nowrap}'
         'a.btn{display:inline-block;margin-top:8px;padding:11px 18px;border-radius:10px;'
         'background:#2f6feb;color:#fff!important;text-decoration:none}'
         '</style></head><body><div class="wrap">__BODY__</div></body></html>')


def page(title, body):
    """页面模板用 __TITLE__/__BODY__ 占位：CSS 里的花括号太多，用 format 会当场炸。"""
    return _PAGE.replace('__TITLE__', _esc(title)).replace('__BODY__', body)


def notice(title, text, code=''):
    body = (f'<h1>{title}</h1>'
            + (f'<p class="muted">{code}</p>' if code else '')
            + f'<div class="card"><div style="padding:10px 0">{text}</div></div>')
    return page(title, body)


def dir_page(entry, sub, items):
    """目录清单页：子目录在前，文件点击即下载；手机上一行一个，不玩表格。"""
    token = entry['token']
    base = f'/s/{token}'
    sub = (sub or '').strip('/')
    rows = []
    if sub:
        parent = sub.rsplit('/', 1)[0] if '/' in sub else ''
        rows.append(f'<a class="row" href="{base}/{parent}"><span class="name">'
                    f'⬆︎ 返回上一级</span><span class="size"></span></a>')
    for item in items:
        rel = f'{sub}/{item["name"]}' if sub else item['name']
        suffix = '/' if item['dir'] else ''
        size = '' if item['dir'] else (item.get('sizeText') or '')
        rows.append(f'<a class="row" href="{base}/{_href(rel)}">'
                    f'<span class="name">{_esc(item["name"])}{suffix}</span>'
                    f'<span class="size">{size}</span></a>')
    if not rows:
        rows.append('<div style="padding:12px 0" class="muted">这个目录是空的</div>')
    remaining = describe(entry).get('remainingHours', 0)
    head = (f'<h1>{_esc(entry.get("name") or "共享目录")}</h1>'
            f'<p class="muted">{len([i for i in items if not i["dir"]])} 个文件 · '
            f'链接剩余约 {remaining} 小时</p>')
    return page(entry.get('name') or '共享目录', head + '<div class="card">' + ''.join(rows) + '</div>')


def _esc(text):
    return (str(text).replace('&', '&amp;').replace('<', '&lt;')
            .replace('>', '&gt;').replace('"', '&quot;'))


def _href(rel):
    return urllib_quote_path(rel)


def urllib_quote_path(text):
    import urllib.parse
    return urllib.parse.quote(str(text), safe='/')
