"""TokenHub 转发口（127.0.0.1:8896）：把 opencode 的 tokenhub provider 转到证书正常的边缘。

为什么需要它：api.tokenhub.market 的权威 DNS 只回 159.75.184.200 一个 A 记录，
而它的 TLS 证书 2026-12-07 02:26 UTC 过期后一直没换（直连 CERT_HAS_EXPIRED）。
同域名另一台边缘 82.157.103.235 证书有效、接口与 MiniMax-M4 都实测 200，
但证书只签 api.tokenhub.market，baseURL 直接填 IP 会 ERR_TLS_CERT_ALTNAME_INVALID。
所以在本机开一条窄口：SNI 仍用原域名（证书校验照常，不降级），TCP 连到候选边缘。

只经手 tokenhub：opencode.json 里只有 tokenhub provider 的 baseURL 指到这里，
其余 provider 的地址一个字都不改；口子只绑 127.0.0.1。

候选边缘按健康检查轮换：握手 + 证书校验通过的第一台被记住；失效了自动换下一台，
全都不通时回落到系统 DNS（上游续证后即便候选表过期也能自己好）。

流式不能攒整包：opencode 用 SSE 收增量，按块即收即回（同 bai_proxy 的教训）。
"""
import http.client
import http.server
import json
import os
import socket
import ssl
import threading
import time

from . import config, log, upstream

_UPSTREAM_HOST = 'api.tokenhub.market'
_UPSTREAM_PORT = 443
_CHUNK = 16384
_MAX_BODY = 1024 * 1024 * 1024
_CONNECT_TIMEOUT = 15
_STREAM_TIMEOUT = 600

# 候选边缘：2026-12-07 实测 82.157.103.235 证书有效（notAfter 2027-02-05）。
# 默认解析那台（159.75.184.200）证书过期，不列入；末尾留 None 表示"回落到系统 DNS"，
# 上游换好证书后即使候选表全废，也能靠它继续工作。
_CANDIDATES = ('82.157.103.235', None)
_PIN_TTL = 300  # 记住的健康边缘多久后重新体检

_pin = [None, 0.0]  # [ip, 上次体检时间]
_pin_lock = threading.Lock()


def _tls_context():
    return ssl.create_default_context()


def _probe(ip):
    """对候选边缘做一次握手+证书校验（SNI 用原域名）。通过返回 True。"""
    ctx = _tls_context()
    try:
        with socket.create_connection((ip, _UPSTREAM_PORT), timeout=_CONNECT_TIMEOUT) as raw:
            with ctx.wrap_socket(raw, server_hostname=_UPSTREAM_HOST):
                return True
    except (OSError, ssl.SSLError):
        return False


def _pick_ip():
    """当前该连的边缘 IP（None = 走系统 DNS）。记住结果，_PIN_TTL 后重体检。"""
    with _pin_lock:
        ip, checked = _pin
        if ip is not None and time.time() - checked < _PIN_TTL:
            return ip
        for cand in _CANDIDATES:
            if cand is None or _probe(cand):
                _pin[0], _pin[1] = cand, time.time()
                if cand != ip:
                    log.get_logger().info('tokenhub 转发口出口 → %s', cand or f'{_UPSTREAM_HOST}（系统 DNS）')
                return cand
        # 候选全挂：回落系统 DNS，让上游自己的修复生效
        _pin[0], _pin[1] = None, time.time()
        return None


def _upstream_conn():
    """到 api.tokenhub.market 的 TLS 连接；SNI 与证书校验都用原域名。"""
    ip = _pick_ip()
    if ip is None:
        conn = http.client.HTTPSConnection(_UPSTREAM_HOST, _UPSTREAM_PORT,
                                           context=_tls_context(), timeout=_CONNECT_TIMEOUT)
        conn.connect()
        conn.sock.settimeout(_STREAM_TIMEOUT)
        return conn
    # 直连指定 IP，但 TLS 层仍按域名握手（server_hostname），证书只认签名与域名，不降级
    try:
        raw = socket.create_connection((ip, _UPSTREAM_PORT), timeout=_CONNECT_TIMEOUT)
    except OSError:
        # 钉住的那台连不上了：清掉记忆，下一次连接重新体检候选表
        with _pin_lock:
            _pin[0], _pin[1] = None, 0.0
        raise
    sock = _tls_context().wrap_socket(raw, server_hostname=_UPSTREAM_HOST)
    sock.settimeout(_STREAM_TIMEOUT)
    conn = http.client.HTTPSConnection(_UPSTREAM_HOST, _UPSTREAM_PORT,
                                       context=_tls_context(), timeout=_CONNECT_TIMEOUT)
    conn.sock = sock
    return conn


def _connect():
    """池在建连接时调它：走模块属性，测试打桩 _upstream_conn 仍然生效。"""
    return _upstream_conn()


_POOL = upstream.ConnPool(_connect)


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    server_version = 'GuardTokenHubProxy/1.0'

    def log_message(self, fmt, *args):  # noqa: A003 — 访问日志由守护自己的日志接管
        pass

    def do_POST(self):  # noqa: N802
        self._forward('POST')

    def do_GET(self):  # noqa: N802
        self._forward('GET')

    def _forward(self, method):
        length = int(self.headers.get('Content-Length') or 0)
        if length > _MAX_BODY:
            # 不读大包体：直接回 413 并断开（读完反而替调用方扛了内存）
            self.close_connection = True
            self._json(413, {'error': {'message': '请求体过大'}})
            return
        body = self.rfile.read(length) if length else None
        headers = {}
        for k, v in self.headers.items():
            if k.lower() in ('host', 'connection', 'content-length', 'accept-encoding'):
                continue
            headers[k] = v
        headers['Host'] = _UPSTREAM_HOST
        headers['Accept-Encoding'] = 'identity'   # 不接压缩：原样回传，不替上游解压
        try:
            conn, resp = upstream.request(_POOL, method, self.path, body, headers)
        except (OSError, http.client.HTTPException) as exc:
            self._json(502, {'error': {'message': f'到 {_UPSTREAM_HOST} 的出口不可用：{exc}'}})
            return
        done = False
        try:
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
            done = True
        except (OSError, http.client.HTTPException) as exc:
            log.get_logger().warning('tokenhub 转发失败 %s %s：%s', method, self.path[:80], exc)
        finally:
            # 读完整条响应才归还池子；中途断了的连接不能再用
            if done:
                _POOL.release(conn, resp)
            else:
                _POOL.drop(conn)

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
    """在守护进程内起回环转发口。绑不上端口只记日志不炸：tokenhub 不通时其它模型照常。"""
    global _SERVER
    if _SERVER is not None:
        return _SERVER
    try:
        srv = _Server(('127.0.0.1', config.TOKENHUB_PROXY_PORT), _Handler)
    except OSError as exc:
        log.get_logger().warning('tokenhub 转发口起不来（端口 %s）：%s',
                                 config.TOKENHUB_PROXY_PORT, exc)
        return None
    _SERVER = srv
    threading.Thread(target=srv.serve_forever, kwargs={'poll_interval': 0.5}, daemon=True).start()
    log.get_logger().info('tokenhub 转发口已监听 127.0.0.1:%s（候选边缘 %s）',
                          config.TOKENHUB_PROXY_PORT, ', '.join(c or 'DNS' for c in _CANDIDATES))
    return srv


def stop():
    global _SERVER
    srv, _SERVER = _SERVER, None
    _POOL.clear()
    if srv is not None:
        try:
            srv.shutdown()
            srv.server_close()
        except OSError:
            pass
