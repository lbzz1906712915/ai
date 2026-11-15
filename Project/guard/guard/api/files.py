"""文件与静态资源域：文档板块、文件浏览与读写、安装包分发、H5 插件壳。"""

import urllib.parse
import pathlib
import mimetypes

from .. import (archive, documents, files, h5_assets)


class FilesApi:
    """本域路由 mixin：只放本域方法，组合由 control.Handler 完成。"""

    def _get_files(self, parsed):
        """本域 GET 路由；返回 True 表示已处理（含错误响应）。"""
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
        if parsed.path == '/api/v1/documents':
            # 「文档」页的文件板块清单（AI 资产目录 Document/*.md；接口板块不在这里）
            self.send_json(documents.sections())
            return True
        elif parsed.path.startswith('/api/v1/documents/'):
            doc_id = urllib.parse.unquote(parsed.path[len('/api/v1/documents/'):])
            try:
                self.send_json(documents.read(doc_id))
            except ValueError as exc:
                reason = str(exc)
                code = 404 if reason == 'not-found' else 400
                self.send_json({'ok': False, 'error': reason,
                                'message': {'bad-id': '板块 id 不合法',
                                            'not-found': '没有这个文档板块',
                                            'too-large': '文档超过 512 KB'}.get(reason, reason)}, code)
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
        elif parsed.path in ('/api/v1/files', '/api/v1/files/content',
                             '/api/v1/files/zip-list', '/api/v1/files/zip-entry'):
            params = urllib.parse.parse_qs(parsed.query)
            device = self.headers.get('X-Android-ID', '') or params.get('android_id', [''])[0]
            if not files.allowed_device(device):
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
                    limit=files.int_param(params, 'limit', files.MAX_TEXT_BYTES, 1, files.MAX_TEXT_BYTES))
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
            # （回环免校验，隧道/局域网来源需 X-Android-ID 白名单）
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
