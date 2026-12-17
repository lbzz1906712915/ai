"""音频与浏览器域：早听停止、行情价格、书签/存储/登录态、联网搜索。"""

import urllib.parse

from .. import (browser, config, morning_audio, stock_quote, websearch)


class MediaApi:
    """本域路由 mixin：只放本域方法，组合由 control.Handler 完成。"""

    def _get_media(self, parsed):
        """本域 GET 路由；返回 True 表示已处理（含错误响应）。"""
        if parsed.path == '/api/v1/browser/bookmarks':
            from .. import browser
            self.send_json(browser.bookmarks())
            return True
        if parsed.path == '/api/v1/browser/downloads':
            from .. import browser
            self.send_json(browser.downloads())
            return True
        if parsed.path == '/api/v1/vault/items':
            if self._vault_denied():
                return
            from .. import tools as _tools
            self.send_json(_tools.vault_items())
            return True
        if parsed.path == '/api/v1/stocks/quotes':
            # A 股实时报价：按调用方给的代码批量取现价 + 当日涨跌，不维护自选清单。
            # 走腾讯批量接口一条请求拿全部（实测 0.15 秒），带 5 秒缓存防连点打爆上游；
            # ?refresh=1 跳过缓存实拿最新价。
            q = urllib.parse.parse_qs(parsed.query)
            force = (q.get('refresh', [''])[0] or '').strip() in ('1', 'true', 'yes')
            raw = (q.get('symbols', [''])[0] or '').strip() or (q.get('symbol', [''])[0] or '').strip()
            try:
                self.send_json(stock_quote.quotes(raw, force=force))
            except ValueError as exc:
                self.send_json({'ok': False, 'error': 'invalid_symbol', 'message': str(exc)}, code=400)
            return True
        if parsed.path == '/api/v1/websearch/status':
            # 联网搜索上游自述（版本/能力/生效引擎与模式）：用来区分"站点没结果"
            # 和"服务没起"，别让端上把上游没起来渲染成"搜索失败"。
            from .. import websearch
            try:
                self.send_json({'ok': True, 'data': websearch.status()})
            except websearch.WebSearchError as exc:
                self.send_json({'ok': False, 'error': f'search_{exc.code}',
                                'message': exc.message,
                                'port': config.WEBSEARCH_PORT},
                               503 if exc.code in ('upstream_unreachable', 'upstream_not_ready',
                                                   'start_failed') else 502)
            return True

        return False

    def _post_media(self, body):
        """本域 POST 路由；返回 True 表示已处理（含错误响应）。"""
        # 内置浏览器：书签写操作与「服务端代下」。
        _browser_path = urllib.parse.urlparse(self.path).path.rstrip('/')
        if _browser_path == '/api/v1/browser/bookmarks/save':
            from .. import browser
            try:
                self.send_json(browser.bookmark_save(body))
            except browser.BrowserError as exc:
                self.send_json({'ok': False, 'error': exc.code, 'message': exc.message,
                                **exc.extra}, exc.status)
            return True
        if _browser_path == '/api/v1/browser/bookmarks/delete':
            from .. import browser
            try:
                self.send_json(browser.bookmark_delete(body))
            except browser.BrowserError as exc:
                self.send_json({'ok': False, 'error': exc.code, 'message': exc.message,
                                **exc.extra}, exc.status)
            return True
        if _browser_path == '/api/v1/browser/download':
            from .. import browser
            try:
                self.send_json(browser.download(body))
            except browser.BrowserError as exc:
                self.send_json({'ok': False, 'error': exc.code, 'message': exc.message,
                                **exc.extra}, exc.status)
            return True
        if _browser_path == '/api/v1/browser/downloads/delete':
            from .. import browser
            try:
                self.send_json(browser.download_delete(body))
            except browser.BrowserError as exc:
                self.send_json({'ok': False, 'error': exc.code, 'message': exc.message,
                                **exc.extra}, exc.status)
            return True
        # 密钥面：先过隧道闸门（明文链路不收密钥），再按令牌分权。
        if _browser_path.startswith('/api/v1/vault/'):
            if self._vault_denied():
                return True
            from .. import tools as _tools
            device = self.headers.get('X-Android-ID', '')
            payload = body if isinstance(body, dict) else {}
            payload.setdefault('device', device)
            try:
                if _browser_path == '/api/v1/vault/token':
                    self.send_json(_tools.vault_token(device))
                elif _browser_path == '/api/v1/vault/item':
                    self.send_json(_tools.vault_item_get(payload))
                elif _browser_path == '/api/v1/vault/item/save':
                    self.send_json(_tools.vault_item_save(payload))
                elif _browser_path == '/api/v1/vault/item/delete':
                    self.send_json(_tools.vault_item_delete(payload))
                elif _browser_path == '/api/v1/vault/import':
                    self.send_json(_tools.vault_import(payload))
                else:
                    self.send_json({'ok': False, 'error': 'not-found',
                                    'message': '没有这个密钥接口'}, 404)
            except _tools.ToolError as exc:
                self.send_json({'ok': False, 'error': exc.code, 'message': exc.message,
                                'retryable': exc.retryable}, exc.status)
            return True
        # 指尖跟踪：平板把帧推上来（公网走隧道进管理面），同一次响应里带回标记。
        # 这样平板不必反向拉流，也就不需要 adb 链路，人在外面也能用。
        finger_path = self.path.rstrip('/')
        if finger_path == '/api/v1/voice/stop':
            self._handle_voice_stop()
            return True
        return False

    def _handle_voice_stop(self):
        """停止播放：杀掉本机 afplay；幂等，没在播也回 ok。"""
        from .. import morning_audio
        self.send_json(morning_audio.stop_playback())

