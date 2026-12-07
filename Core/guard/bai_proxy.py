"""Pi 侧 b.ai 转发口（127.0.0.1:8898）：把普通 HTTP 请求原样转成到 api.b.ai 的 HTTPS 请求。

为什么需要它：api.b.ai 的 DNS 被污染（系统解析得到 Twitter 段地址，TLS 握手必失败），
真正的出口是这台 Mac 上的 Clash。守护已全局直连（no_proxy='*'，见 guard.py），
但 Pi 是 Node 客户端——它不读 macOS 系统代理，只有显式的 HTTP_PROXY/HTTPS_PROXY 才走代理，
而那是全局开关（Clash 一挂，全部模型调用跟着挂）。所以给 b.ai 单开一条回环窄口：
Pi 的 models.json 里 bai provider 的 baseUrl 指到这里，只有 b.ai 的流量走它。

与 quota_relay 的分工：quota_relay 是给手机的 CONNECT 隧道（手机直连不到 b.ai）；
这里是给本机 Pi 用的明文 HTTP 入口（Pi 不能当 HTTP 代理客户端用）。

流式不能被攒成整包：Pi 用 SSE 流式收模型增量，代理要是先把整段读完再吐，
聊天页就会变成"等半天一次性刷出来"。所以响应按块原样回传。
"""
import http.client
import http.server
import socket
import ssl
import threading

from . import config, log, upstream

_UPSTREAM_HOST = 'api.b.ai'
_UPSTREAM_PORT = 443
_CHUNK = 16384
# 单次请求的上限：Pi 的推理请求带工具上下文，几 MB 很正常；1G 是防呆不是限制
_MAX_BODY = 1024 * 1024 * 1024
# 回环到上游的连接超时：Clash 没起来时要快速失败，别让聊天页干等
_CONNECT_TIMEOUT = 15
_STREAM_TIMEOUT = 600


def _upstream_conn():
    """到 api.b.ai 的 TLS 连接，经本机代理实时出口（config.proxy_egress_port）。

    http.client 的隧道用法：连到代理 → CONNECT 目标 → 再包 TLS（SNI 用目标域名）。
    端口不写死：代理软件更新后换端口是真实发生过的（2026-11-03），写死就会整条挂掉。
    """
    conn = http.client.HTTPSConnection(
        '127.0.0.1', config.proxy_egress_port(),
        context=ssl.create_default_context(), timeout=_CONNECT_TIMEOUT)
    conn.set_tunnel(_UPSTREAM_HOST, _UPSTREAM_PORT)
    conn.connect()
    conn.sock.settimeout(_STREAM_TIMEOUT)
    return conn


def _connect():
    """池在建连接时调它：走模块属性，测试打桩 _upstream_conn 仍然生效。"""
    return _upstream_conn()


_POOL = upstream.ConnPool(_connect)


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    server_version = 'GuardBaiProxy/1.0'

    def log_message(self, fmt, *args):  # noqa: A003 — 静默：访问日志由守护自己的日志接管
        pass

    # 只代理这几个方法：Pi 的模型调用只有这几种
    def do_POST(self):  # noqa: N802 — BaseHTTPRequestHandler 的约定
        self._forward('POST')

    def do_GET(self):  # noqa: N802
        self._forward('GET')

    def _forward(self, method):
        length = int(self.headers.get('Content-Length') or 0)
        if length > _MAX_BODY:
            self.send_error(413, '请求体过大')
            return
        body = self.rfile.read(length) if length else None
        headers = {}
        for k, v in self.headers.items():
            if k.lower() in ('host', 'connection', 'content-length', 'accept-encoding'):
                continue
            headers[k] = v
        headers['Host'] = _UPSTREAM_HOST
        headers['Accept-Encoding'] = 'identity'
        try:
            conn, resp = upstream.request(_POOL, method, self.path, body, headers)
        except (OSError, http.client.HTTPException) as exc:
            self.send_error(502, f'到 {_UPSTREAM_HOST} 的出口不可用：{exc}')
            return
        done = False
        try:
            self.send_response(resp.status)
            chunked = (resp.getheader('Transfer-Encoding') or '').lower() == 'chunked'
            for k, v in resp.getheaders():
                if k.lower() in ('transfer-encoding', 'connection', 'content-encoding'):
                    continue
                if chunked and k.lower() == 'content-length':
                    continue  # 只有 chunked 才重新定界；非 chunked 必须保留上游长度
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
            log.get_logger().warning('b.ai 转发失败 %s %s：%s', method, self.path[:80], exc)
        finally:
            # 读完整条响应才归还池子；中途断了的连接不能再用
            if done:
                _POOL.release(conn, resp)
            else:
                _POOL.drop(conn)


class _Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request, client_address):  # noqa: N802 — 客户端断流不该刷栈
        pass


_SERVER = None


def start():
    """在守护进程内起回环转发口。绑不上端口只记日志不炸：b.ai 不可用时其它模型照常。"""
    global _SERVER
    if _SERVER is not None:
        return _SERVER
    try:
        srv = _Server(('127.0.0.1', config.BAI_PROXY_PORT), _Handler)
    except OSError as exc:
        log.get_logger().warning('b.ai 转发口起不来（端口 %s）：%s', config.BAI_PROXY_PORT, exc)
        return None
    _SERVER = srv
    threading.Thread(target=srv.serve_forever, kwargs={'poll_interval': 0.5}, daemon=True).start()
    log.get_logger().info('b.ai 转发口已监听 127.0.0.1:%s（出口经本机代理实时端口）',
                          config.BAI_PROXY_PORT)
    return srv


def stop():
    global _SERVER
    srv, _SERVER = None, None
    _POOL.clear()
    if srv is not None:
        try:
            srv.shutdown()
            srv.server_close()
        except OSError:
            pass
