"""内置浏览器的服务端支撑：书签库 + 「服务端代下」。

两端口径（2026-11-13 与用户定稿）：
- 书签：手机浏览器首页的唯一数据源，落 `state/browser-bookmarks.json`（0600，原子写）。
  多设备共用同一份，所以不做设备维度分区；条目只存 url/title/order，不存任何登录信息。
- 代下：手机点下载时守护替它把文件抓下来落 `~/AI/.tmp/`。临时目录有每日清扫
  （`cleanup_tmp_once`，TMP_MAX_AGE_DAYS=1 隔夜即清），正合用户"下载的东西用完就没用"
  的用法，端上不必再记着清理。每次下载另落一条台账（state/browser-downloads.json），
  供 App「下载管理」页列记录、删文件——台账与目录各有一份，文件被清扫后条目标 missing。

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
DOWNLOAD_FILE = config.STATE_DIR / 'browser-downloads.json'
BOOKMARK_MAX = 2000
DOWNLOAD_LOG_MAX = 500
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


# ---- 下载台账 ----

def _read_downloads():
    data = util.read_json_file(DOWNLOAD_FILE)
    if not isinstance(data, dict) or not isinstance(data.get('items'), list):
        return {'version': 1, 'items': [], 'updatedAt': _now()}
    return data


def _record_download(url, target, written):
    """落一条台账：文件名、落盘路径、体积、来源 URL 与时刻；超过上限丢最旧的。"""
    doc = _read_downloads()
    item = {'id': secrets.token_hex(6), 'url': url, 'name': target.name,
            'path': str(target), 'bytes': written, 'createdAt': _now()}
    doc['items'] = ([item] + doc['items'])[:DOWNLOAD_LOG_MAX]
    doc['updatedAt'] = item['createdAt']
    util.write_json_file(DOWNLOAD_FILE, doc)


def downloads():
    """下载台账：新的在前；文件已被每日清扫或手动删掉的条目带 missing=true。"""
    doc = _read_downloads()
    items = []
    for raw in doc['items']:
        if not isinstance(raw, dict) or not raw.get('path'):
            continue
        item = dict(raw)
        item['missing'] = not pathlib.Path(item['path']).is_file()
        items.append(item)
    return {'ok': True, 'updatedAt': doc.get('updatedAt'), 'expiresDays': config.TMP_MAX_AGE_DAYS,
            'items': items}


def download_delete(body):
    """删一条下载：文件移到废纸篓，台账条目同步拿掉；文件早已不在也照删条目。"""
    if not isinstance(body, dict):
        raise BrowserError('bad-request', '请求体要是一段 JSON')
    did = body.get('id')
    if not did:
        raise BrowserError('bad-request', 'id 必填')
    doc = _read_downloads()
    hit = next((i for i in doc['items'] if isinstance(i, dict) and i.get('id') == did), None)
    if hit is None:
        raise BrowserError('download-not-found', '没有这条下载记录，可能已被别的设备删掉', 404)
    doc['items'] = [i for i in doc['items'] if not (isinstance(i, dict) and i.get('id') == did)]
    doc['updatedAt'] = _now()
    util.write_json_file(DOWNLOAD_FILE, doc)
    target = pathlib.Path(hit.get('path') or '')
    result = {'ok': True, 'removed': True}
    if target.is_file() and config.TMP_DIR in target.parents:
        from . import files as _files
        result['file'] = _files.delete_entry(str(target))
    return result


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
    _record_download(url, target, written)
    return {'ok': True, 'name': target.name, 'path': str(target), 'bytes': written,
            'expiresDays': config.TMP_MAX_AGE_DAYS}
