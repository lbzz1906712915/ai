"""音频与浏览器域：语音合成、逐句音频、行情价格、书签/存储/登录态、联网搜索。"""

import urllib.parse

from .. import (browser, config, script_audio, stock_quote, voice_tts, websearch)


class MediaApi:
    """本域路由 mixin：只放本域方法，组合由 control.Handler 完成。"""

    def _get_media(self, parsed):
        """本域 GET 路由；返回 True 表示已处理（含错误响应）。"""
        if parsed.path == '/api/v1/browser/bookmarks':
            from .. import browser
            self.send_json(browser.bookmarks())
            return True
        if parsed.path == '/api/v1/browser/storage':
            if self._vault_denied():
                return
            from .. import browser
            origin = urllib.parse.parse_qs(parsed.query).get('origin', [''])[0]
            try:
                self.send_json(browser.storage_get(origin))
            except browser.BrowserError as exc:
                self.send_json({'ok': False, 'error': exc.code, 'message': exc.message}, exc.status)
            return True
        if parsed.path == '/api/v1/browser/cookies':
            if self._vault_denied():
                return
            from .. import browser
            host = urllib.parse.parse_qs(parsed.query).get('host', [''])[0]
            try:
                self.send_json(browser.cookies_get(host))
            except browser.BrowserError as exc:
                self.send_json({'ok': False, 'error': exc.code, 'message': exc.message}, exc.status)
            return True
        if parsed.path == '/api/v1/vault/items':
            if self._vault_denied():
                return
            from .. import tools as _tools
            self.send_json(_tools.vault_items())
            return True
        if parsed.path == '/api/v1/stocks/quotes':
            # AI/脚本取价的数据源：清单里 group=stocks 的个股，现价 + 当日涨跌（App 已无股票入口）。
            # 走腾讯批量接口一条请求拿全部（实测 0.15 秒），带 5 秒缓存防连点打爆上游；
            # ?refresh=1 跳过缓存实拿最新价。
            q = urllib.parse.parse_qs(parsed.query)
            force = (q.get('refresh', [''])[0] or '').strip() in ('1', 'true', 'yes')
            self.send_json(stock_quote.quotes(force=force))
            return True
        if parsed.path == '/api/v1/voice/audio':
            # 音色试听回播：按 generate 回包的文件名流式回传 wav（与 /api/v1/apk 同一 send_file 模式）
            from .. import voice_tts
            params = urllib.parse.parse_qs(parsed.query)
            name = params.get('name', [''])[0]
            path = voice_tts.audio_path(name)
            if path is None:
                self.send_json({'ok': False, 'error': 'not-found',
                                'message': '音频不存在或文件名不合法，先调 POST /api/v1/voice/generate 合成'}, 404)
            else:
                self.send_file(str(path), content_type='audio/wav', attachment_name=name)
            return True
        elif parsed.path == '/api/v1/script-audio':
            # TTS 逐句音频：整份状态（句子、时间轴、整轨、批量任务进度），只读本地文件
            from .. import script_audio
            self.send_json(script_audio.payload())
            return True
        elif parsed.path == '/api/v1/script-audio/file':
            # 按文件名回传本目录音频（sNNN.wav / combined.wav / combined.mp3），同一 send_file 模式
            from .. import script_audio
            params = urllib.parse.parse_qs(parsed.query)
            name = params.get('name', [''])[0]
            path = script_audio.audio_file(name)
            if path is None:
                self.send_json({'ok': False, 'error': 'not-found',
                                'message': '音频不存在或文件名不合法，url 见 GET /api/v1/script-audio 回包'}, 404)
            else:
                self.send_file(str(path),
                               content_type='audio/mpeg' if name.endswith('.mp3') else 'audio/wav',
                               attachment_name=name)
            return True
        elif parsed.path == '/api/v1/websearch/status':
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
