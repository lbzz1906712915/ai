"""图表域路由 mixin：图表库清单、内联预览、深链跳转。"""

import urllib.parse

from .. import diagrams


class DiagramsApi:
    """本域 GET 路由；返回 True 表示已处理（含错误响应）。

    鉴权与其余管理面一致：_handle_get 顶部的 _device_denied 已统一做过。
    """

    def _get_diagrams(self, parsed):
        if parsed.path == '/api/v1/diagram/list':
            self.send_json({'ok': True, 'root': str(diagrams.root()),
                            'items': diagrams.items()})
            return True

        if parsed.path == '/api/v1/diagram/view':
            params = urllib.parse.parse_qs(parsed.query)
            target = diagrams.file_for(params.get('id', [''])[0])
            if not target:
                self.send_json({'ok': False, 'error': 'not-found',
                                'message': '没有这张图'}, 404)
                return
            # 内联打开：图片按真实类型返回（SVG 为主），浏览器原生看图
            self.send_file(str(target), content_type=diagrams.content_type(target))
            return True

        if parsed.path == '/api/v1/diagram/open':
            params = urllib.parse.parse_qs(parsed.query)
            device = (self.headers.get('X-Android-ID', '')
                      or params.get('android_id', [''])[0])
            # 有 id 就直接落那张图；没 id 或不合法＝打开图库列表
            target = diagrams.open_location(params.get('id', [''])[0], device)
            if not target:
                if not diagrams.plugin_page().is_file():
                    self.send_bytes(diagrams.missing_page().encode('utf-8'),
                                    'text/html; charset=utf-8')
                    return
                target = diagrams.list_location(device)
            self.send_response(302)
            self.send_header('Location', target)
            self.send_header('Content-Length', '0')
            self.end_headers()
            return True

        return False
