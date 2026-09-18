"""Tunnel Relay：frpc 公网隧道（10585）与 dsh-bridge（3082）之间的压缩+缓存中继。

为什么存在：公网客户端经 frpc 直拨 3082 时，静态资源（首屏 JS/CSS 约 1.2MB）没有压缩也没有
缓存头；中继在 127.0.0.1:3083 重做这件事，认证仍由 3082 桥代理负责（它读本地凭证注入
dsh-auth cookie），本服务不做任何鉴权、只听 127.0.0.1：
  - 对可压缩类型（JS/CSS/HTML/JSON/SVG/文本）按客户端 Accept-Encoding 回 gzip（阈值 1KB）；
  - 对带内容指纹的不可变资源（/assets/*、/langs/*、/plugins/…rev=）回 Cache-Control: immutable；
  - 3xx 重定向原样透传（不自动跟随），保住桥代理的登录跳转流程；
  - WebSocket 升级请求按原始字节双向透传（不解析、不缓冲）。

frpc 的 W1SggfLy3eqc 代理拨 127.0.0.1:3083，壳 app 走公网时首屏从 ~1.2MB 裸传降到 ~350KB。
"""
import gzip
import pathlib
import socket
import socketserver
import sys
import threading

try:
    from . import config
except ImportError:  # 直接由守护进程以脚本路径启动
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
    from unified_daemon import config
import urllib.error
import urllib.request
from http.client import responses as REASONS

LISTEN = ('127.0.0.1', config.HARNESS_RELAY_PORT)
UPSTREAM = ('127.0.0.1', config.HARNESS_LAN_PORT)  # dsh-bridge：壳 app 的认证靠它注入 cookie，中继绝不绕过

# 公网隧道背后的中继必须有界（2026-09-14 审计）：读写字节数、socket 时间、并发线程数。
MAX_REQ_BODY = 16 * 1024 * 1024    # 请求体缓冲上限，防公网客户端把中继内存吃光
MAX_RESP_BODY = 64 * 1024 * 1024  # 响应体上限，超限按上游故障处理
CLIENT_TIMEOUT = 30                # 非 WebSocket 阶段的读写超时（秒）
_SLOTS = threading.BoundedSemaphore(64)  # 并发中继线程上限，超了直接 503

COMPRESSIBLE = ('text/', 'application/javascript', 'application/json',
                'application/x-javascript', 'image/svg+xml', 'application/xml')

# 不变资源：路径带内容指纹或 URL 带 rev 参数；命中即 immutable，浏览器一年内不再回源。
_IMMUTABLE_PREFIXES = ('/assets/', '/langs/')
_HOP_BY_HOP = {'host', 'content-length', 'connection', 'accept-encoding', 'keep-alive',
               'transfer-encoding', 'upgrade', 'proxy-connection', 'te', 'trailers'}


def _is_immutable(path, query):
    if any(path.startswith(p) for p in _IMMUTABLE_PREFIXES):
        return True
    return path.startswith('/plugins/') and 'rev=' in query


def _wants_gzip(accept_encoding):
    return 'gzip' in (accept_encoding or '').lower()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """3xx 一律抛 HTTPError 透传给客户端，绝不自动跟随（登录跳转要靠 Location 原样到达）。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _pump(src, dst):
    try:
        while True:
            data = src.recv(65536)
            if not data:
                break
            dst.sendall(data)
    except OSError:
        pass
    finally:
        try:
            dst.shutdown(socket.SHUT_WR)
        except OSError:
            pass


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        if not _SLOTS.acquire(blocking=False):
            try:
                self.request.sendall(b'HTTP/1.1 503 Too Busy\r\nContent-Length: 0\r\nConnection: close\r\n\r\n')
            except Exception:
                pass
            return
        try:
            self.request.settimeout(CLIENT_TIMEOUT)
            data = b''
            while b'\r\n\r\n' not in data:
                more = self.request.recv(65536)
                if not more:
                    return
                data += more
                if len(data) > 1048576:  # 头部不可能这么大，防异常客户端
                    self.request.sendall(b'HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n\r\n')
                    return
            head, _, body = data.partition(b'\r\n\r\n')
            lines = head.decode('latin-1', 'replace').split('\r\n')
            method, target, _ = (lines[0].split(' ') + ['', ''])[:3]
            headers = {}
            for line in lines[1:]:
                if ':' in line:
                    k, v = line.split(':', 1)
                    headers[k.strip().lower()] = v.strip()

            # 补齐请求体（POST/PUT 大于首包时按 Content-Length 读全，总量设上限）
            try:
                need = int(headers.get('content-length') or 0)
            except ValueError:
                need = MAX_REQ_BODY + 1  # 乱填的 Content-Length 直接按超限拒绝
            if need > MAX_REQ_BODY:
                self.request.sendall(b'HTTP/1.1 413 Payload Too Large\r\nContent-Length: 0\r\nConnection: close\r\n\r\n')
                return
            while len(body) < need:
                more = self.request.recv(65536)
                if not more:
                    break
                body += more
                if len(body) > MAX_REQ_BODY:
                    self.request.sendall(b'HTTP/1.1 413 Payload Too Large\r\nContent-Length: 0\r\nConnection: close\r\n\r\n')
                    return

            # WebSocket：整条链路按原始字节透传，交给上游完成握手与双工
            if 'websocket' in headers.get('upgrade', '').lower():
                self._tunnel_ws(data)
                return

            self._forward_http(method, target, headers, body)
        except Exception:
            try:
                self.request.sendall(b'HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n')
            except Exception:
                pass
        finally:
            _SLOTS.release()

    def _tunnel_ws(self, first_bytes):
        try:
            up = socket.create_connection(UPSTREAM, timeout=10)
            # 连接建立后取消连接超时；WebSocket 允许超过 10 秒无业务数据。
            up.settimeout(None)
            self.request.settimeout(None)
            up.sendall(first_bytes)
            t = threading.Thread(target=_pump, args=(self.request, up), daemon=True)
            t.start()
            _pump(up, self.request)  # 上行线程随连接关闭自然退出
        except Exception:
            try:
                self.request.sendall(b'HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n')
            except Exception:
                pass

    def _forward_http(self, method, target, headers, body):
        path, _, query = target.partition('?')
        req = urllib.request.Request(f'http://{UPSTREAM[0]}:{UPSTREAM[1]}{target}',
                                     data=body if body else None, method=method)
        for k, v in headers.items():
            if k not in _HOP_BY_HOP:
                req.add_header(k, v)
        # 不向上游请求 gzip：中继只在这里压缩一次，避免上游已压缩内容被再次压缩。
        try:
            with _OPENER.open(req, timeout=60) as resp:
                status, rheaders = resp.status, resp.headers
                rbody = resp.read(MAX_RESP_BODY + 1)  # 上游未请求压缩，读到明文后由中继统一决定是否压缩
            if len(rbody) > MAX_RESP_BODY:
                raise OSError('上游响应超过中继上限')
        except urllib.error.HTTPError as e:
            status, rheaders = e.code, e.headers
            rbody = e.read(MAX_RESP_BODY + 1)
            if len(rbody) > MAX_RESP_BODY:
                self.request.sendall(b'HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n')
                return
        except Exception:
            self.request.sendall(b'HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n')
            return

        ctype = (rheaders.get('Content-Type') or '').lower()
        upstream_encoding = rheaders.get('Content-Encoding')
        send_gzip = (_wants_gzip(headers.get('accept-encoding'))
                     and not upstream_encoding
                     and any(t in ctype for t in COMPRESSIBLE) and len(rbody) > 1024)
        if send_gzip:
            rbody = gzip.compress(rbody, 6)

        out = [f'HTTP/1.1 {status} {REASONS.get(status, "OK")}'.encode('latin-1', 'replace')]
        skip = _HOP_BY_HOP | {'strict-transport-security'}
        if send_gzip:
            skip.add('content-encoding')
        for k, v in rheaders.items():
            if k.lower() not in skip:
                out.append(f'{k}: {v}'.encode('latin-1', 'replace'))
        if _is_immutable(path, query):
            out.append(b'Cache-Control: public, max-age=31536000, immutable')
        out.append(f'Content-Length: {len(rbody)}'.encode())
        if send_gzip:
            out.append(b'Content-Encoding: gzip')
        out.append(b'Connection: close')
        self.request.sendall(b'\r\n'.join(out) + b'\r\n\r\n' + rbody)


class ThreadedServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True


def main():
    ThreadedServer(LISTEN, Handler).serve_forever()


if __name__ == '__main__':
    main()
