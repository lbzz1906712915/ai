"""语音输入域：手机录音（16k 单声道 PCM）推上来，本机模型转写。

识别全在电脑上跑（2026-12-02 用户定）：手机只负责录音与上传，识别模型、标点、
断句都跟着守护走，换模型不用再动手机。实现见 `guard/services/dictation.py`。

引擎两档（2026-12-04 用户定）：Fun-ASR-Nano（默认）与 GLM-ASR-Nano，设置页可切；
选择存在电脑上（`state/asr-engine.json`），切换后旧子进程收掉、按新模型重起。

热词表也存在电脑上（`state/hotwords.json`）：手机设置页只是编辑器，识别时守护
自己读，不在每句请求里带一份。
"""

import urllib.parse

from .. import files, log
from ..services import dictation


class AsrApi:
    """本域路由 mixin：只放本域方法，组合由 control.Handler 完成。"""

    def _get_asr(self, parsed):
        """GET /api/v1/asr/hotwords、GET /api/v1/asr/engines：设置页打开时各读一次。"""
        path = parsed.path.rstrip('/')
        if path == '/api/v1/asr/hotwords':
            self.send_json({'ok': True, 'hotwords': dictation.load_hotwords(),
                            'max': dictation.MAX_HOTWORDS,
                            'maxChars': dictation.MAX_HOTWORD_CHARS})
            return True
        if path == '/api/v1/asr/engines':
            self.send_json({'ok': True, 'engines': dictation.engines()})
            return True
        return False

    def _post_asr(self, body):
        """JSON 面的语音接口；原始 PCM 的 `/api/v1/asr/dictate` 在 control 里单独分流。"""
        path = urllib.parse.urlparse(self.path).path.rstrip('/')
        if path == '/api/v1/asr/warm':
            # 预热只负责把模型拉起来，具体到没到由 status 如实回报
            dictation.warm()
            self.send_json({'ok': True, **dictation.status()})
            return True
        if path == '/api/v1/asr/engine':
            if not isinstance(body, dict) or not isinstance(body.get('engine'), str):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '正文要 {"engine": "funasr" | "glm"}'}, 400)
                return True
            try:
                name = dictation.save_engine(body['engine'])
            except dictation.DictationError as exc:
                self.send_json({'ok': False, 'error': 'bad-request', 'message': exc.message}, 400)
                return True
            log.get_logger().info('语音引擎切换为 %s', name)
            self.send_json({'ok': True, 'engines': dictation.engines()})
            return True
        if path == '/api/v1/asr/hotwords':
            # 整表替换：手机端就是这份列表的唯一编辑入口，逐条增删反而要多做冲突处理
            if not isinstance(body, dict) or not isinstance(body.get('hotwords'), list):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '正文要 {"hotwords": ["…", "…"]}'}, 400)
                return True
            words = dictation.save_hotwords(body['hotwords'])
            log.get_logger().info('语音热词更新 %d 条：%s', len(words), '、'.join(words))
            self.send_json({'ok': True, 'hotwords': words, 'max': dictation.MAX_HOTWORDS,
                            'maxChars': dictation.MAX_HOTWORD_CHARS})
            return True
        return False

    def _handle_dictate(self):
        """POST /api/v1/asr/dictate：正文是裸 PCM，不是 JSON，所以不走 read_json_body。"""
        device = self.headers.get('X-Android-ID', '')
        if not files.allowed_device(device):
            self.send_json({'ok': False, 'error': 'device-not-allowed',
                            'message': '这台设备不在允许清单内，语音转写已拒绝。本机标识 %s'
                                       % (device or '未发送')}, 401)
            return
        try:
            length = int(self.headers.get('Content-Length', '0') or 0)
        except ValueError:
            self.send_json({'ok': False, 'error': 'bad-request',
                            'message': 'Content-Length 非法'}, 400)
            return
        if length <= 0:
            self.send_json({'ok': False, 'error': 'bad-request',
                            'message': '请求体不能为空（要传 16k 单声道 PCM）'}, 400)
            return
        if length > dictation.MAX_PCM_BYTES:
            # 超长不把正文留在连接里：关连接，避免残留字节被下一个请求当请求行
            self.send_json({'ok': False, 'error': 'too-large',
                            'message': '一段最长 %d 秒' % dictation.MAX_SECONDS}, 413)
            self.close_connection = True
            return
        pcm = self.rfile.read(length)
        self._req_in = {'bytes': length}
        try:
            text = dictation.transcribe(pcm)
        except dictation.DictationError as exc:
            # 预热/超时是可重试的，客户端提示「再按一次」；其它算请求错误
            code = 503 if exc.kind in ('warming', 'timeout') else 400
            self.send_json({'ok': False, 'error': exc.kind, 'message': exc.message,
                            'retryable': exc.kind == 'warming'}, code)
            return
        # 只回识别结果：云端的事后纠错已删（2026-12-02 用户定），
        # 纠错改成识别前喂热词，不再事后跑模型。
        self.send_json({'ok': True, 'text': text})
