"""音频与浏览器域：语音合成、逐句音频、行情价格、书签/存储/登录态、联网搜索。"""

import urllib.parse

from .. import (browser, config, morning_audio, script_audio, stock_quote, voice_tts, websearch)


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
        if _browser_path == '/api/v1/browser/storage':
            if self._vault_denied():
                return True
            from .. import browser
            try:
                self.send_json(browser.storage_save(body))
            except browser.BrowserError as exc:
                self.send_json({'ok': False, 'error': exc.code, 'message': exc.message,
                                **exc.extra}, exc.status)
            return True
        if _browser_path == '/api/v1/browser/cookies':
            # 登录态是凭证：与密钥面同一道隧道闸门
            if self._vault_denied():
                return True
            from .. import browser
            try:
                self.send_json(browser.cookies_save(body))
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
        if finger_path in ('/api/v1/websearch/search', '/api/v1/websearch/fetch'):
            # 联网搜索：端上"搜一下/取正文"转给本机回环上游。日志由 websearch 模块
            # 按服务端口落盘（点服务卡看的就是这条流），这里不再重复记一条管理面行。
            from .. import websearch
            if not isinstance(body, dict):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体要是一段 JSON：{"q": "搜索词"} 或 {"url": "https://…"}'}, 400)
                return True
            try:
                if finger_path == '/api/v1/websearch/search':
                    engines = body.get('engines') or []
                    if isinstance(engines, str):
                        engines = engines.split(',')
                    data = websearch.search(body.get('q') or body.get('query') or '',
                                            limit=body.get('limit'), engines=engines)
                else:
                    data = websearch.fetch(body.get('url') or '',
                                           max_chars=body.get('maxChars'),
                                           render_mode=body.get('renderMode'))
            except websearch.WebSearchError as exc:
                if exc.code in ('bad_request', 'engine_not_allowed', 'validation_failed'):
                    code = 400
                elif exc.code in ('upstream_unreachable', 'upstream_not_ready', 'start_failed'):
                    code = 503
                else:
                    code = 502
                self.send_json({'ok': False, 'error': f'search_{exc.code}', 'message': exc.message}, code)
                return True
            self.send_json({'ok': True, 'data': data})
            return True
        if finger_path == '/api/v1/voice/generate':
            self._handle_voice_generate(body)
            return True
        if finger_path == '/api/v1/voice/stop':
            self._handle_voice_stop()
            return True
        if finger_path in ('/api/v1/script-audio/text', '/api/v1/script-audio/sentence',
                           '/api/v1/script-audio/generate-all', '/api/v1/script-audio/stop',
                           '/api/v1/script-audio/insert', '/api/v1/script-audio/delete',
                           '/api/v1/script-audio/tone', '/api/v1/script-audio/export'):
            self._handle_script_audio(finger_path.rsplit('/', 1)[1], body)
            return True
        return False

    def _handle_voice_generate(self, body):
        """音色试听：管理面只做参数校验与错误映射，合成在 voice_tts（本机 CLI，全局一把锁）。
        同步等跑完：短句 10-30 秒，客户端读超时要给足（清单里已注明 120 秒）。"""
        from .. import voice_tts
        try:
            params = voice_tts.validate(body if body is not None else {})
        except ValueError as exc:
            self.send_json({'ok': False, 'error': 'bad-request', 'message': str(exc)}, 400)
            return
        result = voice_tts.generate(params)
        if result.get('ok'):
            self.send_json(result)
        elif result.get('error') == 'busy':
            self.send_json(result, 409)
        else:
            self.send_json(result, 502)


    def _handle_voice_stop(self):
        """停止播放：局域网让音箱退出投播（Stop + 顶掉当前项）并杀本机 afplay；幂等，没在播也回 ok。"""
        from .. import morning_audio
        self.send_json(morning_audio.stop_playback())


    def _handle_script_audio(self, action, body):
        """TTS 逐句音频的写入口：text 换文案 / sentence 单句合成 / generate-all 批量补齐 / stop 停批量。

        错误映射固定三档：参数不合法 400、合成撞锁 409、合成失败 502；成功一律回最新整包 payload。
        """
        from .. import script_audio
        try:
            if action == 'text':
                if not isinstance(body, dict) or not isinstance(body.get('text'), str) \
                        or not body['text'].strip():
                    raise ValueError('请求体要是一段 JSON：{"text": "整篇朗读文案", "title": 可选}')
                result = script_audio.set_text(body['text'], title=body.get('title'))
            elif action == 'sentence':
                if not isinstance(body, dict):
                    raise ValueError('请求体要是一段 JSON：{"id": 句子id, 可选 text/voice/instruct/speed}')
                sid, overrides = script_audio.validate_overrides(body)
                result = script_audio.synth_sentence(sid, overrides)
            elif action == 'insert':
                if not isinstance(body, dict) or not isinstance(body.get('text'), str) \
                        or not body['text'].strip():
                    raise ValueError('请求体要是一段 JSON：{"afterId": 句子id（0=插到最前）, "text": "要插入的文案"}')
                result = script_audio.insert_sentence(body.get('afterId', 0), body['text'])
            elif action == 'delete':
                if not isinstance(body, dict):
                    raise ValueError('请求体要是一段 JSON：{"id": 要删除的句子id}')
                result = script_audio.delete_sentence(body.get('id'))
            elif action == 'export':
                result = script_audio.export_audio()
            elif action == 'tone':
                if not isinstance(body, dict) or not isinstance(body.get('tone'), str):
                    raise ValueError('请求体要是一段 JSON：{"tone": "总体基调文本（对每一句生效）", "regenerate": 可选 true=立刻全部重合成}')
                result = script_audio.set_tone(body['tone'], regenerate=bool(body.get('regenerate')),
                                               voice=body.get('voice'))
            elif action == 'generate-all':
                result = {'ok': True, 'job': script_audio.start_generate_all(
                    force=bool(body.get('all')) if isinstance(body, dict) else False)}
            else:  # stop
                result = {'ok': True, 'job': script_audio.stop_generate_all()}
        except script_audio.BusyError as exc:
            self.send_json({'ok': False, 'error': 'busy', 'message': str(exc)}, 409)
            return
        except ValueError as exc:
            self.send_json({'ok': False, 'error': 'bad-request', 'message': str(exc)}, 400)
            return
        except Exception as exc:  # noqa: BLE001 — 合成失败原样回给调用方
            self.send_json({'ok': False, 'error': 'tts-failed', 'message': str(exc)[:200]}, 502)
            return
        self.send_json(result)
