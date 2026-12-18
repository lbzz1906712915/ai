"""文件与静态资源域：文件浏览与读写、安装包分发、H5 插件壳、临时分享链接。"""

import json
import mimetypes
import pathlib
import urllib.parse

from .. import (archive, config, files, h5_assets, http_base, imaging, memory,
                search_all, share, snapshot)


class _LimitedBody:
    """只允许读 Content-Length 字节的请求体视图：不会把长连接里后续请求的字节读进来。

    files.store_upload 用 shutil.copyfileobj 一路读到 EOF——裸的 rfile 在 keep-alive
    连接上永远等不到 EOF，会把挂在同一连接上的下一个请求当正文吞掉，这里在边界上锁死。
    """

    def __init__(self, raw, remaining):
        self._raw = raw
        self._left = remaining

    def read(self, size=-1):
        if self._left <= 0:
            return b''
        want = self._left if size is None or size < 0 else min(size, self._left)
        chunk = self._raw.read(want)
        self._left -= len(chunk)
        return chunk


class FilesApi:
    """本域路由 mixin：只放本域方法，组合由 control.Handler 完成。"""

    def _get_files(self, parsed):
        """本域 GET 路由；返回 True 表示已处理（含错误响应）。"""
        if parsed.path == '/api/v1/share':
            if self._device_denied(urllib.parse.parse_qs(parsed.query)):
                return True
            self.send_json(share.listing())
            return True
        if parsed.path == '/api/v1/h5/pull':
            plugin = urllib.parse.parse_qs(parsed.query).get('plugin', [''])[0]
            data, count = h5_assets.bundle(plugin)
            if data is None:
                self.send_json({'ok': False, 'error': 'plugin-not-found', 'plugin': plugin,
                                'message': '没有这个扩展工具，或它的资源目录不在位'}, 404)
                return
            # 包体是内存里现打的 zip，服务器侧不落中间文件
            self.send_bytes(data, 'application/zip', attachment_name=f'{plugin}.zip',
                            extra_headers={'X-Bundle-Files': str(count)})
            return True
        elif parsed.path == '/api/v1/search/all':
            # AI资产 App 首页的统一检索：和工具面 /v1/search/all 同一实现，只是走设备白名单
            params = urllib.parse.parse_qs(parsed.query)
            q = (params.get('q', [''])[0] or '').strip()
            if not q:
                self.send_json({'ok': False, 'error': 'bad-q', 'message': '搜索词不能为空'}, 400)
                return True
            try:
                per_source = int((params.get('perSource', ['3'])[0] or '3').strip())
            except ValueError:
                per_source = 3
            try:
                sources = search_all.parse_sources(params.get('source'))
            except ValueError as exc:
                self.send_json({'ok': False, 'error': 'bad-source', 'message': str(exc)}, 400)
                return True
            try:
                payload = search_all.search(q, per_source, sources, params.get('tags'), detail=True)
            except ValueError as exc:
                self.send_json({'ok': False, 'error': 'bad-tags', 'message': str(exc)}, 400)
                return True
            self.send_json(payload)
            return True
        elif parsed.path == '/api/v1/memory':
            # App「记忆」板块的只读浏览：与工具面 /v1/memory 同一实现，只是走设备白名单。
            # 只读——写入、查重、校验仍只在工具面（AI 侧）开放，App 不提供编辑入口。
            try:
                operation, payload, warnings = memory.dispatch(urllib.parse.parse_qs(parsed.query))
            except ValueError as exc:
                self.send_json({'ok': False, 'error': 'bad-request', 'message': str(exc)}, 400)
                return True
            body = {'ok': True, 'operation': operation, **payload}
            if warnings:
                body['warnings'] = warnings
            self.send_json(body)
            return True
        elif parsed.path == '/api/v1/files/raw':
            # 原样字节流（分享/下载用）：鉴权已在 _handle_get 顶部 _device_denied 统一做完
            params = urllib.parse.parse_qs(parsed.query)
            target = files.resolve(params.get('path', [''])[0])
            if not target.is_file():
                self.send_json({'ok': False, 'error': 'not-a-file',
                                'message': '这个位置不是可读的文件', 'path': str(target)}, 404)
                return
            ctype = mimetypes.guess_type(target.name)[0] or 'application/octet-stream'
            self.send_file(str(target), content_type=ctype, attachment_name=target.name)
            return True
        elif parsed.path == '/api/v1/files/preview':
            # SVG 的位图预览：App 看图只有一条路（PNG 预览组件），矢量图先由守护侧
            # 无头浏览器截成 PNG 再下发，缩小居中/捏合/拖动全都跟位图一致。
            params = urllib.parse.parse_qs(parsed.query)
            target = files.resolve(params.get('path', [''])[0])
            width = files.int_param(params, 'width', 2048, imaging.MIN_WIDTH, imaging.MAX_WIDTH)
            refresh = (params.get('refresh', ['0'])[0] or '').lower() in ('1', 'true', 'yes')
            try:
                data = imaging.png_for(target, width, refresh=refresh)
            except imaging.PreviewError as exc:
                self.send_json({'ok': False, 'error': exc.code, 'message': exc.message,
                                'path': str(target)}, exc.status)
                return True
            self.send_bytes(data, 'image/png')
            return True
        elif parsed.path == '/api/v1/scan/status':
            # 扫描能力自述：端上据此决定「交给扫描王自身代码」还是「本机回退」。
            # 回 available=false 时不要静默降级——那会让端上以为增强成功其实是原图。
            # path=camscanner 时不需要手机上装扫描王：APK 与 so 推到 /data/local/tmp 就能跑。
            try:
                from ..ports import scan as _scan
                engine = _scan.engine_status()
                self.send_json({'ok': True,
                                'available': bool(engine.get('available')) or _scan.RUNNER.is_file(),
                                'modes': list(_scan.MODES),
                                'modeLabels': dict(_scan.MODE_LABELS),
                                'defaultMode': _scan.DEFAULT_MODE,
                                'aliases': dict(_scan.ALIASES),
                                'outputDir': str(config.SCAN_OUTPUT_DIR),
                                'runner': str(_scan.RUNNER),
                                'engine': engine,
                                'path': 'camscanner' if engine.get('available') else 'local'})
            except Exception as exc:  # pragma: no cover - 端口缺失时如实报不可用
                self.send_json({'ok': True, 'available': False, 'reason': str(exc)})
            return True
        elif parsed.path in ('/api/v1/files', '/api/v1/files/content',
                             '/api/v1/files/zip-list', '/api/v1/files/zip-entry'):
            params = urllib.parse.parse_qs(parsed.query)
            device = http_base.read_device(self.headers, params)
            if not files.device_ok(self._peer(), device):
                self.send_json({'ok': False, 'error': 'device-not-allowed',
                                'message': '这台设备不在允许清单内，文件浏览已拒绝。本机标识 %s' % (device or '未发送')}, 401)
                return
            if parsed.path == '/api/v1/files':
                payload = files.list_dir(
                    params.get('path', [''])[0],
                    show_hidden=params.get('hidden', ['0'])[0] in ('1', 'true', 'yes'),
                    limit=files.int_param(params, 'limit', files.MAX_ENTRIES, 1, files.MAX_ENTRIES))
            elif parsed.path == '/api/v1/files/content':
                payload = files.read_file(
                    params.get('path', [''])[0],
                    limit=files.int_param(params, 'limit', files.MAX_TEXT_BYTES, 1, files.MAX_TEXT_BYTES),
                    # 多工作表的 xlsx 用 sheet 切：不传就读第一张
                    sheet=params.get('sheet', [''])[0] or None)
            elif parsed.path == '/api/v1/files/zip-list':
                payload = files.zip_list(params.get('path', [''])[0])
            else:
                payload = files.zip_read_entry(
                    params.get('path', [''])[0], params.get('entry', [''])[0],
                    limit=files.int_param(params, 'limit', files.MAX_TEXT_BYTES, 1, files.MAX_TEXT_BYTES))
            self.send_json(payload, 200 if payload.get('ok') else files.status_for(payload.get('error')))
            return True
        elif parsed.path in ('/api/v1/apks', '/api/v1/apk'):
            # 安装包分发：所有 PROJECTS 里登记的 Android 项目，经 _device_denied 统一校验。
            # （回环免校验，隧道/局域网来源需 X-Device-ID 白名单）
            from .. import tools as _tools
            params = urllib.parse.parse_qs(parsed.query)
            if parsed.path == '/api/v1/apks':
                items = []
                for key, proj in _tools.PROJECTS.items():
                    apk_rel = proj.get('apk')
                    if not apk_rel:
                        continue
                    p = pathlib.Path(proj['root'], apk_rel)
                    try:
                        st = p.stat()
                    except OSError:
                        continue
                    items.append({
                        'key': key, 'name': proj.get('name', key),
                        'packageName': proj.get('packageName'),
                        'path': apk_rel, 'size': st.st_size,
                        'mtime': int(st.st_mtime),
                    })
                self.send_json({'ok': True, 'items': items})
            else:
                project = params.get('project', [''])[0]
                if not project or project not in _tools.PROJECTS:
                    self.send_json({'ok': False, 'error': 'unknown-project',
                                    'message': 'project 必须是已登记的 Android 项目名。可选：'
                                    + ', '.join(k for k, v in _tools.PROJECTS.items() if v.get('apk'))}, 400)
                    return
                proj = _tools.PROJECTS[project]
                apk_path = pathlib.Path(proj['root'], proj['apk'])
                attachment = (f"{proj.get('packageName', 'app')}-debug.apk")
                self.send_file(str(apk_path),
                               content_type='application/vnd.android.package-archive',
                               attachment_name=attachment)
            return True

        return False

    def _post_files(self, body):
        """本域 POST 路由；返回 True 表示已处理（含错误响应）。"""
        if self.path.rstrip('/') == '/api/v1/share/create':
            params = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            device = http_base.read_device(self.headers, params)
            if not files.device_ok(self._peer(), device):
                self.send_json({'ok': False, 'error': 'device-not-allowed',
                                'message': '这台设备不在允许清单内，创建分享链接已拒绝'}, 401)
                return True
            body = self.read_json_body()
            if body is None:
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体要是一段 JSON，带上 path（要分享的文件或目录）'}, 400)
                return True
            try:
                payload = share.create(body.get('path', ''), body.get('ttlHours'),
                                       body.get('label', ''), body.get('maxDownloads', 0))
            except ValueError as exc:
                self.send_json({'ok': False, 'error': 'bad-request', 'message': str(exc)}, 400)
                return True
            self.send_json({'ok': True, 'share': payload})
            return True
        if self.path.rstrip('/') == '/api/v1/share/revoke':
            if self._device_denied(urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)):
                return True
            body = self.read_json_body()
            if body is None:
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体要是一段 JSON：{"token": "…"} 或 {"expiredOnly": true}'}, 400)
                return True
            try:
                payload = share.revoke(body.get('token'), bool(body.get('expiredOnly')))
            except ValueError as exc:
                self.send_json({'ok': False, 'error': 'not-found', 'message': str(exc)}, 404)
                return True
            self.send_json(payload)
            return True
        if self.path.rstrip('/') == '/api/v1/scan/pdf':
            # 多张成品图 → 一个多页 PDF。入参给图（.tmp 里刚处理完的成品或任意本机图），
            # 出参给 PDF 的绝对路径，端上再去 /api/v1/files/raw 取。
            device = http_base.read_device(self.headers)
            if not files.device_ok(self._peer(), device):
                self.send_json({'ok': False, 'error': 'device-not-allowed',
                                'message': '这台设备不在允许清单内，PDF 导出已拒绝。本机标识 %s'
                                           % (device or '未发送')}, 401)
                return True
            body = self.read_json_body()
            if body is None:
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体要是一段 JSON，带上 images（图片路径数组）'}, 400)
                return True
            images = body.get('images')
            if not isinstance(images, list) or not images:
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': 'images 要给出至少一张图的路径'}, 400)
                return True
            from ..ports import scan as _scan
            try:
                info = _scan.to_pdf([str(x) for x in images],
                                    name=body.get('name', ''),
                                    keep_images=bool(body.get('keepImages', True)))
            except _scan.ScanError as exc:
                self.send_json({'ok': False, 'error': f'scan_{exc.kind}',
                                'message': exc.detail,
                                'retryable': exc.kind == 'timeout'},
                               504 if exc.kind == 'timeout' else 500)
                return True
            info['ok'] = True
            self._req_in = {'images': len(images), 'bytes': info.get('bytes')}
            self.send_json(info)
            return True
        if self.path.rstrip('/') == '/api/v1/scan/enhance':
            device = http_base.read_device(self.headers)
            if not files.device_ok(self._peer(), device):
                self.send_json({'ok': False, 'error': 'device-not-allowed',
                                'message': '这台设备不在允许清单内，扫描处理已拒绝。本机标识 %s'
                                           % (device or '未发送')}, 401)
                return True
            body = self.read_json_body()
            if body is None:
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体要是一段 JSON，带上 path（.tmp 里的图）'}, 400)
                return True
            from ..ports import scan as _scan
            try:
                info = _scan.process_upload(
                    body.get('path', ''),
                    mode=body.get('mode', _scan.DEFAULT_MODE),
                    auto_crop=bool(body.get('autoCrop', True)),
                    grow=body.get('grow', 0),
                    keep_source=bool(body.get('keepSource', False)))
            except _scan.ScanError as exc:
                self.send_json({'ok': False, 'error': f'scan_{exc.kind}',
                                'message': exc.detail,
                                'retryable': exc.kind == 'timeout'},
                               504 if exc.kind == 'timeout' else 500)
                return True
            if body.get('move'):
                final = _scan.move(info['output'])
                info['output'] = str(final)
            info['ok'] = True
            self._req_in = {'path': info.get('source'), 'mode': info['mode'],
                            'bytes': info.get('bytes')}
            self.send_json(info)
            return True
        if self.path in ('/api/v1/files/rename', '/api/v1/files/delete', '/api/v1/files/write',
                         '/api/v1/files/compress'):
            device = http_base.read_device(self.headers)
            if not files.device_ok(self._peer(), device):
                self.send_json({'ok': False, 'error': 'device-not-allowed',
                                'message': '这台设备不在允许清单内，文件操作已拒绝。本机标识 %s' % (device or '未发送')}, 401)
                return True
            body = self.read_json_body()
            if body is None:
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体要是一段 JSON，且带上 path'}, 400)
                return True
            if self.path.endswith('/rename'):
                payload = files.rename_entry(body.get('path', ''), body.get('name', ''))
            elif self.path.endswith('/write'):
                # content 必须显式给且是字符串：旧写法 get('content','') 让漏传字段
                # 变成"把整个文件清成空"（2026-09-14 审计，静默数据丢失路径）。
                if not isinstance(body.get('content'), str):
                    self.send_json({'ok': False, 'error': 'bad-request',
                                    'message': '请求体要带 content 字段（整篇新正文，UTF-8 文本）'}, 400)
                    return True
                payload = files.write_file(body.get('path', ''), body['content'])
            elif self.path.endswith('/compress'):
                payload = files.compress_entry(body.get('path', ''))
            else:
                payload = files.delete_entry(body.get('path', ''))
            self.send_json(payload, 200 if payload.get('ok') else files.status_for(payload.get('error')))
            return True
        return False

    def _send_h5(self, path):
        """H5 扩展插件静态托管：/h5/<插件>/<文件> → config.H5_ROOT 下对应文件。

        页面壳本身不含任何数据（数据全部由页面 JS 现调 /api/v1/* 接口，那边照旧走
        设备白名单），所以这里不校验设备；跨站已由 do_GET 顶部的来源闸门挡住
        （只有回环/局域网/隧道来源的页面能发请求）。目录穿越一律拒绝。
        """
        self._send_static(path, '/h5/', config.H5_ROOT, attachment=False)


    def _send_dl(self, path):
        """安装包静态托管：/dl/<文件名> → config.DL_ROOT 下对应文件。

        同样免设备鉴权（目录里只有构建产物，没有业务数据）；目录穿越一律拒绝。
        按附件下发，手机浏览器点链接就进下载而不是在页面里打开。
        """
        if path == '/dl/versions.json':
            # 清单里现读一次当前隧道入口：不连守护的 App（聆）在家取到清单时顺手记下，
            # 之后换节点在外也能更新。只加一个字段，不另开公开发现接口。
            self._send_versions_with_tunnel(path)
            return
        self._send_static(path, '/dl/', config.DL_ROOT, attachment=True)

    def _send_versions_with_tunnel(self, path):
        target = (pathlib.Path(config.DL_ROOT) / 'versions.json')
        if not target.is_file():
            self.send_json({'ok': False, 'error': 'not-found'}, 404)
            return
        try:
            payload = json.loads(target.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            self.send_json({'ok': False, 'error': 'manifest-unreadable'}, 500)
            return
        # 地址表随清单下发（2026-12-15 定）：不连守护的 App 也能拿到局域网 + 隧道两条路由，
        # 换路由器或换 frp 节点后自动跟上，App 里不再写死任何 IP。
        # tunnel 单值继续保留：老版本 App 只认它。
        tunnel_url = (f'http://{config.frp_server_host()}:'
                      f'{config.daemon_remote_port() or snapshot.DAEMON_FRP_REMOTE_PORT}/')
        payload['tunnel'] = tunnel_url.rstrip('/')
        routes = []
        lan_ip = snapshot.lan_address()
        if lan_ip:
            routes.append({'name': 'lan',
                           'baseUrl': f'http://{lan_ip}:{config.CONTROL_PORT}/',
                           'transport': 'lan', 'priority': 10})
        routes.append({'name': 'frp', 'baseUrl': tunnel_url,
                       'transport': 'frp', 'priority': 20})
        payload['routes'] = routes
        self.send_json(payload)


    def _send_static(self, path, prefix, root, attachment=False):
        """静态目录托管：<prefix><相对路径> → root 下对应文件；两个公开目录共用这一份实现。"""
        rel = urllib.parse.unquote(path[len(prefix):]).strip('/')
        root = pathlib.Path(root).resolve()
        target = (root / rel).resolve() if rel else root
        if root not in target.parents and target != root:
            self.send_json({'ok': False, 'error': 'not-found'}, 404)
            return
        if target.is_dir():
            target = target / 'index.html'
        if not target.is_file():
            self.send_json({'ok': False, 'error': 'not-found'}, 404)
            return
        base_ctype = mimetypes.guess_type(target.name)[0] or 'application/octet-stream'
        ctype = base_ctype
        if ctype.startswith('text/') or ctype.endswith('/javascript') or ctype.endswith('/json'):
            ctype += '; charset=utf-8'
        # 只有二进制产物按附件下发；versions.json 这类文本保持可直接打开（App 也是直接取正文）。
        as_attachment = (attachment and not base_ctype.startswith('text/')
                         and not base_ctype.endswith('/json') and not base_ctype.endswith('/javascript'))
        self.send_file(str(target), content_type=ctype,
                       attachment_name=target.name if as_attachment else None)


    def _send_share(self, path, query):
        """临时分享链接的对外页面：/s/<token>[/<子路径>]?d=1。

        token 就是全部凭证（不过白名单）；文件直接按附件下发，目录给一张清单页。
        ?d=1 强制按附件下载：浏览器里点一条链接多数只想把它存下来，不想在页面里渲染。
        """
        rest = path[len('/s/'):] if path not in ('/s', '/s/') else ''
        sub = ''
        token = rest
        if rest and '/' in rest:
            token, sub = rest.split('/', 1)
        token = urllib.parse.unquote(token).strip('/')
        entry = share.resolve(token)
        if entry is None:
            self._send_share_notice('链接已失效',
                                    '这条分享链接已经过期、被撤销，或取用次数已用完。请向发链接的人重新要一条。',
                                    404)
            return
        target = share.locate(entry, urllib.parse.unquote(sub))
        if target is None or not target.exists():
            self._send_share_notice('找不到这个位置', '分享的目录里没有这一项，可能已被移动或删除。', 404)
            return
        force = (query.get('d', ['0'])[0] or '').lower() in ('1', 'true', 'yes')
        if target.is_dir():
            try:
                listing = files.list_dir(str(target), show_hidden=False, limit=2000)
            except OSError as exc:
                self._send_share_notice('读不了这个目录', f'目录读取失败：{exc}', 500)
                return
            if not listing.get('ok'):
                self._send_share_notice('读不了这个目录',
                                        listing.get('message') or '目录读取失败', 500)
                return
            html = share.dir_page(entry, urllib.parse.unquote(sub), listing['entries'])
            share.record_hit(token)
            self.send_html(html)
            return
        name = target.name
        if target == pathlib.Path(entry['path']):
            name = entry.get('name') or name
        ctype = mimetypes.guess_type(name)[0] or 'application/octet-stream'
        if ctype.startswith('text/'):
            ctype += '; charset=utf-8'
        before = target.stat().st_size
        # 先记账再发：浏览器中途断开也要算这次取用（否则「限下载次数」形同虚设）。
        # 字节数按 Range 请求要发的长度算，不能按整份大小算（分片下载不该记成整份流量）。
        want = before
        rng = self.parse_range(before)
        if isinstance(rng, tuple):
            want = rng[1] - rng[0] + 1
        share.record_hit(token, want)
        self.send_file(str(target), content_type=ctype, attachment_name=name,
                       force_download=force or ctype.startswith('application/vnd.android'))

    def _send_share_notice(self, title, message, code):
        self._resp = {'status': code, 'share': title}
        body = share.notice(title, message).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def send_html(self, html, code=200):
        body = html.encode('utf-8')
        self._resp = {'status': code, 'html': len(body)}
        self.send_response(code)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def _handle_files_upload(self):
        """POST /api/v1/files/upload：手机分享来的文件按原始字节流落 ~/AI/.tmp/。

        正文不是 JSON，不进 read_json_body；按 Content-Length 流式落盘（128 MB
        以内），避免把大文件整块读进内存。鉴权与其余管理面 POST 一致走 _device_denied。
        """
        params = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        device = http_base.read_device(self.headers)
        if not files.device_ok(self._peer(), device):
            self.send_json({'ok': False, 'error': 'device-not-allowed',
                            'message': '这台设备不在允许清单内，文件上传已拒绝。本机标识 %s' % (device or '未发送')}, 401)
            return
        name = urllib.parse.unquote(params.get('name', [''])[0])
        try:
            length = int(self.headers.get('Content-Length', '0') or 0)
        except ValueError:
            self.send_json({'ok': False, 'error': 'bad-request', 'message': 'Content-Length 非法'}, 400)
            return
        if length <= 0:
            self.send_json({'ok': False, 'error': 'bad-request', 'message': '请求体不能为空（要传原始文件字节）'}, 400)
            return
        if length > files.MAX_UPLOAD_BYTES:
            # 超限不把正文留在连接里：关掉这条连接，防止残留字节被下一个请求当请求行解析。
            self.send_json({'ok': False, 'error': 'too-large',
                            'message': '文件超过 %d MB 上限，不接收' % (files.MAX_UPLOAD_BYTES // (1024 * 1024))}, 413)
            self.close_connection = True
            return
        payload = files.store_upload(name, _LimitedBody(self.rfile, length))
        self._req_in = {'name': name, 'bytes': length}
        self.send_json(payload, 200 if payload.get('ok') else files.status_for(payload.get('error')))
