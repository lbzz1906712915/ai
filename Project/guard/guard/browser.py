"""内置浏览器的服务端支撑：书签库 + 「服务端代下」。

两端口径（2026-11-13 与用户定稿）：
- 书签：手机浏览器首页的唯一数据源，落 `state/browser-bookmarks.json`（0600，原子写）。
  多设备共用同一份，所以不做设备维度分区；条目只存 url/title/order，不存任何登录信息。
- 代下：手机点下载时守护替它把文件抓下来落 `~/AI/.tmp/`。临时目录有每日清扫
  （`cleanup_tmp_once`，TMP_MAX_AGE_DAYS=1 隔夜即清），正合用户"下载的东西用完就没用"
  的用法，端上不必再记着清理。

安全：代下接口天然是 SSRF 面——网页可以诱导守护去请求 `127.0.0.1:8888` 管理面。
因此只放行 http/https 的 80/443、域名解析后逐个地址校验必须是公网地址、重定向逐跳复检、
限 128 MB / 60 s。少了任何一条，恶意页面就能借守护的手读本机接口。
"""

import ipaddress
import json
import os
import pathlib
import re
import secrets
import socket
import time
import urllib.parse
import urllib.request

from . import config, log, util

BOOKMARK_FILE = config.STATE_DIR / 'browser-bookmarks.json'
COOKIE_FILE = config.STATE_DIR / 'browser-cookies.json'
COOKIE_MAX_BYTES = 64 * 1024      # 单个站点 cookie 头上限
COOKIE_HOSTS_MAX = 2000
STORAGE_FILE = config.STATE_DIR / 'browser-storage.json'
STORAGE_MAX_BYTES = 512 * 1024     # 单个源（scheme://host）的 localStorage 上限
STORAGE_ORIGINS_MAX = 2000
BOOKMARK_MAX = 2000
URL_MAX = 4000
TITLE_MAX = 200

DOWNLOAD_MAX_BYTES = 128 * 1024 * 1024
DOWNLOAD_TIMEOUT = 60
DOWNLOAD_REDIRECTS = 3
DOWNLOAD_PORTS = (80, 443)

_BAD_NAME_RE = re.compile(r'[\x00-\x1f/\\:*?"<>|]+')


def _now():
    """本地时间 ISO 串（与 state 下其它档一致，不带时区后缀）。"""
    return time.strftime('%Y-%m-%dT%H:%M:%S')


class BrowserError(Exception):
    """带 HTTP 语义的错误：调用方按 code 决定状态码。"""

    def __init__(self, code, message, status=400, extra=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.extra = extra or {}


# ---- 书签 ----

def _empty_doc():
    return {'version': 1, 'items': [], 'updatedAt': _now()}


def _read_doc():
    data = util.read_json_file(BOOKMARK_FILE)
    if not isinstance(data, dict):
        return _empty_doc()
    items = data.get('items')
    if not isinstance(items, list):
        items = []
    data['items'] = [i for i in items if isinstance(i, dict) and i.get('url')]
    return data


def _write_doc(doc):
    """原子写入：tmp -> 0600 -> os.replace（与密钥库同一纪律，半截文件等于丢书签）。"""
    BOOKMARK_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = pathlib.Path(f'{BOOKMARK_FILE}.tmp-{os.getpid()}-{int(time.time() * 1000)}')
    try:
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding='utf-8')
        os.chmod(tmp, 0o600)
        os.replace(tmp, BOOKMARK_FILE)
    except OSError as exc:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise BrowserError('bookmark-write-failed', f'书签写入失败: {exc}', 500)


def _clean_url(url):
    if not isinstance(url, str) or not url.strip():
        raise BrowserError('bad-request', 'url 必填')
    url = url.strip()
    if len(url) > URL_MAX:
        raise BrowserError('bad-request', f'url 超过 {URL_MAX} 字符')
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname:
        raise BrowserError('bad-request', '只收 http/https 地址')
    return url


def bookmarks():
    """书签清单（首页直接渲染；顺序即列表顺序）。"""
    doc = _read_doc()
    items = sorted(doc['items'], key=lambda i: (i.get('order') or 0, i.get('createdAt') or ''))
    return {'ok': True, 'updatedAt': doc.get('updatedAt'), 'items': items}


def bookmark_save(body):
    """新增或修改一条书签：body {url, title?, id?}；id 缺省即新增。"""
    if not isinstance(body, dict):
        raise BrowserError('bad-request', '请求体要是一段 JSON')
    url = _clean_url(body.get('url'))
    title = (body.get('title') or '').strip()[:TITLE_MAX]
    if not title:
        title = urllib.parse.urlparse(url).hostname or url
    doc = _read_doc()
    bid = body.get('id')
    now = _now()
    if bid:
        for item in doc['items']:
            if item.get('id') == bid:
                item.update({'url': url, 'title': title, 'updatedAt': now})
                doc['updatedAt'] = now
                _write_doc(doc)
                return {'ok': True, 'item': item}
        raise BrowserError('bookmark-not-found', '没有这条书签，可能已被别的设备删掉', 404)
    if len(doc['items']) >= BOOKMARK_MAX:
        raise BrowserError('bookmark-limit', f'书签最多 {BOOKMARK_MAX} 条，先删几条再加')
    item = {'id': secrets.token_hex(6), 'url': url, 'title': title,
            'order': (doc['items'][-1].get('order') or 0) + 10 if doc['items'] else 10,
            'createdAt': now, 'updatedAt': now}
    doc['items'].append(item)
    doc['updatedAt'] = now
    _write_doc(doc)
    return {'ok': True, 'item': item}


def bookmark_delete(body):
    """按 id 删一条书签。"""
    if not isinstance(body, dict):
        raise BrowserError('bad-request', '请求体要是一段 JSON')
    bid = body.get('id')
    if not bid:
        raise BrowserError('bad-request', 'id 必填')
    doc = _read_doc()
    before = len(doc['items'])
    doc['items'] = [i for i in doc['items'] if i.get('id') != bid]
    if len(doc['items']) == before:
        raise BrowserError('bookmark-not-found', '没有这条书签，可能已被别的设备删掉', 404)
    doc['updatedAt'] = _now()
    _write_doc(doc)
    return {'ok': True, 'removed': True}


# ---- 代下 ----

def _check_host(host):
    """域名解析后每个地址都必须是公网地址：拒回环/私网/链路本地/保留段/组播。"""
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        raise BrowserError('download-bad-host', f'解析不了域名 {host}', 400)
    if not infos:
        raise BrowserError('download-bad-host', f'解析不了域名 {host}', 400)
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            continue
        if not ip.is_global or ip.is_multicast:
            raise BrowserError('download-blocked-host',
                               f'地址 {ip} 不是公网地址，已拒绝（防止借守护访问本机/内网）', 403)


def _check_url(url):
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ('http', 'https'):
        raise BrowserError('download-bad-url', '只支持 http/https 下载', 400)
    if not parsed.hostname:
        raise BrowserError('download-bad-url', 'URL 缺少主机名', 400)
    port = parsed.port or (443 if parsed.scheme == 'https' else 80)
    if port not in DOWNLOAD_PORTS:
        raise BrowserError('download-bad-port', '只允许 80/443 端口', 400)
    _check_host(parsed.hostname)
    return parsed


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _filename_for(url, headers):
    """优先 Content-Disposition 里的文件名，退回 URL 末段，最后兜底 download-<时间戳>。"""
    name = ''
    disp = headers.get('Content-Disposition') or ''
    m = re.search(r"filename\*\s*=\s*([^;]+)", disp, re.I)
    if m:
        raw = m.group(1).strip().strip('"')
        try:
            charset, _, value = raw.partition("''")
            name = urllib.parse.unquote(value) if _ else raw
        except Exception:
            name = raw
    if not name:
        m = re.search(r'filename\s*=\s*"?([^";]+)"?', disp, re.I)
        if m:
            name = m.group(1)
    if not name:
        name = pathlib.PurePosixPath(urllib.parse.urlparse(url).path).name
    name = _BAD_NAME_RE.sub('_', urllib.parse.unquote(name)).strip(' .')
    if not name or name in ('.', '..'):
        name = 'download-' + time.strftime('%Y%m%d-%H%M%S')
    # 没后缀时按 Content-Type 补一个：文件页按后缀分预览方式，裸名字一律当二进制
    if '.' not in name:
        mime = (headers.get('Content-Type') or '').split(';')[0].strip().lower()
        name += MIME_EXT.get(mime, '')
    return name[:120]


MIME_EXT = {
    'text/html': '.html', 'text/plain': '.txt', 'text/css': '.css',
    'application/pdf': '.pdf', 'application/zip': '.zip', 'application/json': '.json',
    'application/octet-stream': '.bin', 'image/jpeg': '.jpg', 'image/png': '.png',
    'image/gif': '.gif', 'image/webp': '.webp', 'image/svg+xml': '.svg',
    'video/mp4': '.mp4', 'audio/mpeg': '.mp3', 'application/vnd.android.package-archive': '.apk',
}


def _unique_path(name):
    target = config.TMP_DIR / name
    if not target.exists():
        return target
    stem, suffix = target.stem, target.suffix
    stamp = time.strftime('%Y%m%d-%H%M%S')
    for i in range(0, 100):
        extra = stamp if i == 0 else f'{stamp}-{i}'
        cand = config.TMP_DIR / f'{stem}-{extra}{suffix}'
        if not cand.exists():
            return cand
    return config.TMP_DIR / f'{stem}-{stamp}-{int(time.time() * 1000)}{suffix}'


def download(body):
    """守护替手机把一个 URL 抓到 `~/AI/.tmp/`；返回落盘路径与大小。"""
    if not isinstance(body, dict):
        raise BrowserError('bad-request', '请求体要是一段 JSON：{"url": "https://…"}')
    url = body.get('url')
    if not isinstance(url, str) or not url.strip():
        raise BrowserError('bad-request', 'url 必填')
    url = url.strip()
    if len(url) > URL_MAX:
        raise BrowserError('bad-request', f'url 超过 {URL_MAX} 字符')

    opener = urllib.request.build_opener(_NoRedirect)
    deadline = time.monotonic() + DOWNLOAD_TIMEOUT
    current = url
    response = None
    for hop in range(DOWNLOAD_REDIRECTS + 1):
        _check_url(current)
        req = urllib.request.Request(current, headers={
            'User-Agent': 'Mozilla/5.0 (Linux; Android 14) GuardBrowser/1.0',
            'Accept': '*/*',
        })
        try:
            response = opener.open(req, timeout=min(20, max(5, deadline - time.monotonic())))
        except urllib.error.HTTPError as exc:
            if exc.code in (301, 302, 303, 307, 308):
                location = exc.headers.get('Location')
                if not location:
                    raise BrowserError('download-redirect', '重定向缺少 Location', 502)
                current = urllib.parse.urljoin(current, location)
                continue
            raise BrowserError('download-http-error', f'上游返回 HTTP {exc.code}', 502)
        except urllib.error.URLError as exc:
            raise BrowserError('download-unreachable', f'下载失败: {exc.reason}', 502)
        break
    else:
        raise BrowserError('download-redirect', '重定向次数过多', 502)

    try:
        length = response.headers.get('Content-Length')
        if length and length.isdigit() and int(length) > DOWNLOAD_MAX_BYTES:
            raise BrowserError('download-too-large', '文件超过 128 MB 上限', 413)
        name = _filename_for(current, response.headers)
        config.TMP_DIR.mkdir(parents=True, exist_ok=True)
        target = _unique_path(name)
        written = 0
        with target.open('wb') as fh:
            while True:
                if time.monotonic() > deadline:
                    raise BrowserError('download-timeout', '下载超过 60 秒，已中断', 504)
                chunk = response.read(256 * 1024)
                if not chunk:
                    break
                written += len(chunk)
                if written > DOWNLOAD_MAX_BYTES:
                    raise BrowserError('download-too-large', '文件超过 128 MB 上限', 413)
                fh.write(chunk)
    except BrowserError:
        try:
            target.unlink()
        except (OSError, UnboundLocalError):
            pass
        raise
    except Exception as exc:  # noqa: BLE001 — 网络中断原样回报
        try:
            target.unlink()
        except (OSError, UnboundLocalError):
            pass
        raise BrowserError('download-failed', f'下载中断: {exc}', 502)
    finally:
        try:
            response.close()
        except Exception:
            pass

    log.get_logger().info(f'浏览器下载：{url} → {target}（{written} 字节）')
    return {'ok': True, 'name': target.name, 'path': str(target), 'bytes': written,
            'expiresDays': config.TMP_MAX_AGE_DAYS}


# ---- 登录态（cookie）跨设备同步 ----
# 浏览器缓存的二进制档没法跨设备搬，能同步的是登录态：CookieManager 里某个域名的 cookie 头。
# 口径（2026-11-13 用户定）：一台设备登录完，另一台打开同一站点自动补上，不用重复登录。
# 只存 host → {cookie, updatedAt}，整体 0600；按最后写入时间覆盖（登录态没有合并的意义）。
# 与密钥面同闸门：只允许回环与局域网，隧道是明文链路，cookie 等于凭证，不走。

def _read_cookie_doc():
    data = util.read_json_file(COOKIE_FILE)
    if not isinstance(data, dict):
        return {'version': 1, 'hosts': {}}
    if not isinstance(data.get('hosts'), dict):
        data['hosts'] = {}
    return data


def _write_cookie_doc(doc):
    COOKIE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = pathlib.Path(f'{COOKIE_FILE}.tmp-{os.getpid()}-{int(time.time() * 1000)}')
    try:
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding='utf-8')
        os.chmod(tmp, 0o600)
        os.replace(tmp, COOKIE_FILE)
    except OSError as exc:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise BrowserError('cookie-write-failed', f'登录态写入失败: {exc}', 500)


def _clean_host(host):
    h = (host or '').strip().lower().removeprefix('www.')
    if not h or len(h) > 200 or any(c in h for c in ' /\\\n\r'):
        raise BrowserError('bad-request', 'host 非法')
    return h


def cookies_get(host):
    """取某域名的登录态；没有回空串（端上照常直接打开页面）。"""
    h = _clean_host(host)
    doc = _read_cookie_doc()
    entry = doc['hosts'].get(h) or {}
    return {'ok': True, 'host': h, 'cookie': entry.get('cookie') or '',
            'updatedAt': entry.get('updatedAt')}


def cookies_save(body):
    """写入某域名的登录态：body {host, cookie}。空 cookie 视为清除该域名的同步记录。"""
    if not isinstance(body, dict):
        raise BrowserError('bad-request', '请求体要是一段 JSON')
    h = _clean_host(body.get('host'))
    cookie = body.get('cookie') or ''
    if not isinstance(cookie, str):
        raise BrowserError('bad-request', 'cookie 必须是字符串')
    if len(cookie.encode('utf-8')) > COOKIE_MAX_BYTES:
        raise BrowserError('cookie-too-large', '单个站点的登录态超过 64 KB', 413)
    doc = _read_cookie_doc()
    hosts = doc['hosts']
    if not cookie.strip():
        hosts.pop(h, None)
    else:
        hosts[h] = {'cookie': cookie, 'updatedAt': int(time.time())}
    if len(hosts) > COOKIE_HOSTS_MAX:
        # 超出上限按最久没更新的丢掉，别让档案无限长
        keep = sorted(hosts.items(), key=lambda kv: kv[1].get('updatedAt') or 0)[-COOKIE_HOSTS_MAX:]
        doc['hosts'] = dict(keep)
    doc['version'] = 1
    doc['updatedAt'] = _now()
    _write_cookie_doc(doc)
    return {'ok': True, 'host': h, 'saved': bool(cookie.strip()),
            'count': len(doc['hosts'])}


# ---- 站点状态（localStorage）跨设备同步 ----
# WebView 不暴露 localStorage 的读写接口，只能在页面上下文里用 JS 取与写；
# 所以这条路是「页面内 dump → 存到 Mac → 另一台打开同一源时注入」。
# 覆盖范围就是 localStorage；IndexedDB / CacheStorage / Service Worker 没有原生接口，同步不了。
# 与登录态同一道闸门：仅回环与局域网。

def _clean_origin(origin):
    o = (origin or '').strip().lower()
    if not o.startswith(('http://', 'https://')):
        raise BrowserError('bad-request', 'origin 必须是 http(s)://host 形式')
    host = o.split('://', 1)[1]
    if not host or len(o) > 300 or any(c in host for c in ' /\\\n\r'):
        raise BrowserError('bad-request', 'origin 非法')
    return o


def _read_storage_doc():
    data = util.read_json_file(STORAGE_FILE)
    if not isinstance(data, dict):
        return {'version': 1, 'origins': {}}
    if not isinstance(data.get('origins'), dict):
        data['origins'] = {}
    return data


def _write_storage_doc(doc):
    STORAGE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = pathlib.Path(f'{STORAGE_FILE}.tmp-{os.getpid()}-{int(time.time() * 1000)}')
    try:
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding='utf-8')
        os.chmod(tmp, 0o600)
        os.replace(tmp, STORAGE_FILE)
    except OSError as exc:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise BrowserError('storage-write-failed', f'站点状态写入失败: {exc}', 500)


def storage_get(origin):
    """取某源的 localStorage 快照（JSON 字符串）；没有记录回空串。"""
    o = _clean_origin(origin)
    doc = _read_storage_doc()
    entry = doc['origins'].get(o) or {}
    return {'ok': True, 'origin': o, 'data': entry.get('data') or '',
            'updatedAt': entry.get('updatedAt')}


def storage_save(body):
    """写入某源的 localStorage 快照：body {origin, data}（data 是 JSON 字符串）。空串=清除。"""
    if not isinstance(body, dict):
        raise BrowserError('bad-request', '请求体要是一段 JSON')
    o = _clean_origin(body.get('origin'))
    data = body.get('data') or ''
    if not isinstance(data, str):
        raise BrowserError('bad-request', 'data 必须是字符串')
    if len(data.encode('utf-8')) > STORAGE_MAX_BYTES:
        raise BrowserError('storage-too-large', '单个站点的 localStorage 超过 512 KB', 413)
    doc = _read_storage_doc()
    origins = doc['origins']
    if not data.strip() or data.strip() == '{}':
        origins.pop(o, None)
    else:
        origins[o] = {'data': data, 'updatedAt': int(time.time())}
    if len(origins) > STORAGE_ORIGINS_MAX:
        keep = sorted(origins.items(), key=lambda kv: kv[1].get('updatedAt') or 0)[-STORAGE_ORIGINS_MAX:]
        doc['origins'] = dict(keep)
    doc['version'] = 1
    doc['updatedAt'] = _now()
    _write_storage_doc(doc)
    return {'ok': True, 'origin': o, 'saved': bool(data.strip() and data.strip() != '{}'),
            'count': len(doc['origins'])}
