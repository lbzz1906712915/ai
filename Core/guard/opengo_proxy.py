"""OpenCode Go 补头转发口（127.0.0.1:8899）：本地补 x-opencode-session 等请求头再转发到 opencode.ai。

为什么需要它：OpenCode Go 的推理网关强制要求 x-opencode-session（缺了回 400
MissingSessionID，2026-11-06 实测），而 TRAE 的自定义模型不支持自定义请求头
（官方已确认，TRAE 论坛 2026-09 帖与多起同报），直连永远过不去。社区通行解法
就是本地反代补头，这里与 bai_proxy.py 同款骨架内嵌在守护进程里。

会话头取值：TRAE 没有会话级 id 可透传，固定一个稳定值（官方要求是"每个会话
稳定"而非"每个会话唯一"，固定值满足校验；代价只是失去 per-session 路由优化）。

密钥：始终用配置库（vault）里 opencode-go 条目的真 key 覆盖 Authorization——
TRAE 里让用户随便填占位即可，代理落地的 key 永远是 vault 的最新值，单一真相源。

出口：直连 TLS 到 opencode.ai（家宽出口已实测 200）。欧美系模型（gpt-6-luna、
Claude、Gemini、Grok）在上游模型商侧有地区限制，与本转发口无关——那是
unsupported_country_region_territory 403，要走代理出口才解，转发口不做这事。

流式不能攒整包：TRAE 用 SSE 流收增量，按块即收即回（同 bai_proxy 的教训）。
"""
import http.client
import http.server
import json
import os
import ssl
import threading
import urllib.parse

from . import config, log

_UPSTREAM_HOST = 'opencode.ai'
_UPSTREAM_PORT = 443
_MAX_BODY = 1024 * 1024 * 1024
_CONNECT_TIMEOUT = 15
_STREAM_TIMEOUT = 600
_CHUNK = 16384
# 会话头：TRAE 无会话概念，进程级固定值（官方要求稳定，不要求唯一）
_SESSION_ID = 'trae-opengo-local'
_USER_AGENT = 'trae-opengo-proxy/1.0'
# 只对 chat/completions 补头转发：OpenAI 兼容格式即可覆盖 Go 全部文本模型（网关侧自动转译原生 API）


def _api_key():
    """vault 里 opencode-go 的 key；没配置回空（转发会在鉴权处如实失败）。"""
    for p in config._provider_entries(config.vault_data()):  # noqa: SLF001
        if isinstance(p, dict) and p.get('apiKey') and p.get('apiKeyEnv') == 'OPENCODE_API_KEY':
            return p['apiKey']
    return ''


def _upstream_conn():
    """到 opencode.ai 的 TLS 直连（不走代理：Go 网关家有宽出口已实测可达）。"""
    conn = http.client.HTTPSConnection(_UPSTREAM_HOST, _UPSTREAM_PORT,
                                       context=ssl.create_default_context(),
                                       timeout=_CONNECT_TIMEOUT)
    conn.connect()
    conn.sock.settimeout(_STREAM_TIMEOUT)
    return conn


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    server_version = 'GuardOpengoProxy/1.0'

    def log_message(self, fmt, *args):  # noqa: A003 — 静默：访问日志由守护自己的日志接管
        pass

    def do_POST(self):  # noqa: N802
        self._forward('POST')

    def do_GET(self):  # noqa: N802
        self._forward('GET')

    def _forward(self, method):
        length = int(self.headers.get('Content-Length') or 0)
        if length > _MAX_BODY:
            self.send_error(413, '请求体过大')
            return
        body = self.rfile.read(length) if length else None
        # 路径归一：TRAE 可能填 http://127.0.0.1:8899/v1（拼出 /v1/chat/completions）
        # 或开完整 URL 填 /v1/chat/completions，也可能只到 /chat/completions ——
        # 统一带上 /v1 转给上游；user 想用哪个写法都能命中。
        path = urllib.parse.urlsplit(self.path).path
        if not path.startswith('/v1/'):
            path = '/v1' + (path if path.startswith('/') else '/' + path)
        api_key = _api_key()
        if not api_key:
            self._json(503, {'error': {'message': '配置库里没有 opencode-go 的密钥（OPENCODE_API_KEY）'}})
            return
        headers = {
            'Host': _UPSTREAM_HOST,
            'Accept-Encoding': 'identity',
            'x-opencode-session': _SESSION_ID,
            'User-Agent': _USER_AGENT,
            'Authorization': f'Bearer {api_key}',
        }
        if body:
            headers['Content-Type'] = 'application/json'
            headers['Content-Length'] = str(len(body))
        try:
            conn = _upstream_conn()
        except OSError as exc:
            self._json(502, {'error': {'message': f'到 {_UPSTREAM_HOST} 的出口不可用：{exc}'}})
            return
        try:
            conn.request(method, path, body=body, headers=headers)
            resp = conn.getresponse()
            self.send_response(resp.status)
            chunked = (resp.getheader('Transfer-Encoding') or '').lower() == 'chunked'
            for k, v in resp.getheaders():
                if k.lower() in ('transfer-encoding', 'connection', 'content-encoding'):
                    continue
                if chunked and k.lower() == 'content-length':
                    continue   # 只有 chunked 才重新定界；非 chunked 必须保留上游长度
                self.send_header(k, v)
            if chunked:
                self.send_header('Transfer-Encoding', 'chunked')
            self.end_headers()
            while True:
                chunk = resp.read(_CHUNK)
                if not chunk:
                    break
                if chunked:
                    self.wfile.write(b'%x\r\n' % len(chunk) + chunk + b'\r\n')
                else:
                    self.wfile.write(chunk)
                self.wfile.flush()
            if chunked:
                self.wfile.write(b'0\r\n\r\n')
                self.wfile.flush()
        except (OSError, http.client.HTTPException) as exc:
            log.get_logger().warning('opengo 转发失败 %s %s：%s', method, path[:80], exc)
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def _json(self, code, obj):
        raw = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class _Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request, client_address):  # noqa: N802 — 客户端断流不该刷栈
        pass


_SERVER = None


def start():
    """在守护进程内起回环转发口。绑不上端口只记日志不炸：Go 不可用时其它模型照常。"""
    global _SERVER
    if _SERVER is not None:
        return _SERVER
    try:
        srv = _Server(('127.0.0.1', config.OPENGO_PROXY_PORT), _Handler)
    except OSError as exc:
        log.get_logger().warning('opengo 转发口起不来（端口 %s）：%s', config.OPENGO_PROXY_PORT, exc)
        return None
    _SERVER = srv
    threading.Thread(target=srv.serve_forever, kwargs={'poll_interval': 0.5}, daemon=True).start()
    log.get_logger().info('opengo 补头转发口已监听 127.0.0.1:%s（会话头 %s）',
                          config.OPENGO_PROXY_PORT, _SESSION_ID)
    return srv


def stop():
    global _SERVER
    srv, _SERVER = _SERVER, None
    if srv is not None:
        try:
            srv.shutdown()
            srv.server_close()
        except OSError:
            pass
