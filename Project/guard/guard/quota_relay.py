"""额度页 b.ai 的定向转发口：只把 api.b.ai:443 的 CONNECT 隧道转给本机代理。

为什么要有它：api.b.ai 手机直连不到（DNS 被投毒，实测三档解析地址全部 TLS 握手失败），必须借这台
Mac 上的 Clash；而 Clash Verge 的局域网共享会被它自己写回 false（实测 17:36 开、19:46 复原）。
开关一关，手机额度页那一行就掉「未代理」。守护是常驻的，所以由守护在自己的局域网端口上只做这一条
窄隧道——"能不能借到代理"不再赌第三方 GUI 的开关。

纪律：这是传输层，不是额度抓取。余额仍由 App 自己打 api.b.ai/v1/balance，守护不解析、不缓存、
不留第二份口径（见 memory/dsh-daemon-merge-plan.md「额度页改 App 直连、零轮询」）。

门禁只有目标白名单：只放行配置里那家的 443，其余一律 403；再加同时在途隧道数与单条隧道字节数上限。
局域网设备借它只能"以本机为出口去连 api.b.ai"——TLS 端到端，看不到内容，也带不走本机任何凭据。
不加口令门禁是实测定的：JDK 的 HttpURLConnection 建隧道时只发 CONNECT/Host/Proxy-Connection，
自定义请求头根本不会出现在 CONNECT 上（2026-09-19 实测：带 X-Dsh-Relay 一样被自己判 403），
押在头部口令上手机端可能永远连不通。要口令就得走 Authenticator 那套全局状态，为一个窄隧道不值。
"""
import select
import socket
import socketserver
import threading
import time

from . import config, log

# 一次 CONNECT 请求头的大小上限：正常请求几百字节，超了就是乱流，直接断
HEAD_MAX = 8192
# 隧道空闲多久没字节就回收：一次额度读取只有几 KB，用不了这么久
IDLE_S = 120
# 上游（本机代理）拨号超时：Clash 没开时要快速回 502，不能让手机干等
UPSTREAM_CONNECT_S = 10
_PUMP_CHUNK = 16384
# 在途隧道配额：额度页一屏只要一条，多出来的一定是局域网里别人蹭的
_slots = threading.Semaphore(config.QUOTA_RELAY_MAX_TUNNELS)


def bai_host():
    """白名单目标就是配置里那家的主机名——改 BAI_API_BASE 等于同时改白名单。"""
    return config.BAI_API_BASE.split('://')[-1].split('/')[0].split(':')[0].strip().lower()


def target_of(request_line):
    """'CONNECT api.b.ai:443 HTTP/1.1' → ('api.b.ai', 443)；不是 CONNECT 或形状不对给 None。"""
    parts = request_line.split()
    if len(parts) != 3 or parts[0].upper() != 'CONNECT' or not parts[2].upper().startswith('HTTP/'):
        return None
    host, _, port = parts[1].rpartition(':')
    host = host.strip().strip('[]').lower()
    if not host or not port.isdigit():
        return None
    return host, int(port)


def allowed(target):
    """只允许目标那家的 443；明文 80 和其它主机一律拒。"""
    return bool(target) and target[0] == bai_host() and target[1] == 443


def _read_head(sock):
    """读到 \r\n\r\n 为止，原样返回（含结尾空行）；超限或断流给 None。"""
    buf = b''
    while b'\r\n\r\n' not in buf:
        if len(buf) > HEAD_MAX:
            return None
        try:
            chunk = sock.recv(4096)
        except OSError:
            return None
        if not chunk:
            return None
        buf += chunk
    return buf[:buf.index(b'\r\n\r\n') + 4]


def _reply(sock, status):
    try:
        sock.sendall(('HTTP/1.1 %s\r\nConnection: close\r\n\r\n' % status).encode('latin-1'))
    except OSError:
        pass


def _pump(a, b, cap):
    """双向搬运，直到任一侧关闭、空闲超时或搬到上限字节。TLS 在两端自己解，这里只见密文。"""
    moved = 0
    for s in (a, b):
        s.settimeout(IDLE_S)
    while True:
        try:
            ready, _, _ = select.select([a, b], [], [], IDLE_S)
        except (OSError, ValueError):
            return
        if not ready:
            return
        for src in ready:
            dst = b if src is a else a
            try:
                data = src.recv(_PUMP_CHUNK)
            except OSError:
                return
            if not data:
                return
            moved += len(data)
            if moved > cap:
                return
            try:
                dst.sendall(data)
            except OSError:
                return


def _handle(client, peer, logger):
    """一条连接：解析 CONNECT → 白名单 → 递给定向上游 → 通了就开始搬运，结束记一条审计。"""
    head = _read_head(client)
    if not head:
        return
    lines = head.decode('latin-1', 'replace').split('\r\n')
    target = target_of(lines[0])
    if not allowed(target):
        # 端口对局域网开着，被别的机器拿去当通用代理是绝对不能发生的事
        logger.warning('额度转发拒绝 CONNECT %s（来自 %s，白名单只有 %s:443）',
                       lines[0][:80], peer, bai_host())
        _reply(client, '403 Forbidden')
        return
    if not _slots.acquire(blocking=False):
        _reply(client, '503 Service Unavailable')
        return
    start = time.monotonic()
    try:
        try:
            up = socket.create_connection(('127.0.0.1', config.QUOTA_PROXY_PORT),
                                          timeout=UPSTREAM_CONNECT_S)
        except OSError as exc:
            # Clash 没起来或换了端口：如实回 502，手机那一行就是「未代理」，不假装读到了 0
            logger.info('额度转发上游不可用 127.0.0.1:%s（%s）', config.QUOTA_PROXY_PORT, exc)
            _reply(client, '502 Bad Gateway')
            return
        try:
            up.sendall(head)
            reply = _read_head(up)
            first = reply.decode('latin-1', 'replace').split('\r\n', 1)[0] if reply else ''
            if not first.startswith('HTTP/1.') or ' 200' not in first:
                logger.info('额度转发上游拒绝：%s', first[:80] or '无响应')
                _reply(client, '502 Bad Gateway')
                return
            client.sendall(b'HTTP/1.1 200 Connection established\r\n\r\n')
            _pump(client, up, config.QUOTA_RELAY_MAX_BYTES)
        finally:
            try:
                up.close()
            except OSError:
                pass
    finally:
        _slots.release()
        logger.info('额度转发隧道结束：%s → %s:%s，用时 %.1fs', peer, target[0], target[1],
                    time.monotonic() - start)


class _Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request, client_address):  # noqa: N802 - 手机网络抖动不该刷守护日志
        pass


class _Handler(socketserver.BaseRequestHandler):
    def handle(self):
        _handle(self.request, self.client_address[0], log.get_logger())


_SERVER = None


def start():
    """在主进程内起转发口。绑不上端口（被占）只记日志不炸：退回 Clash 局域网那条路仍能工作。"""
    global _SERVER
    if _SERVER is not None:
        return _SERVER
    try:
        srv = _Server(('0.0.0.0', config.QUOTA_RELAY_PORT), _Handler)
    except OSError as exc:
        log.get_logger().warning('额度转发口起不来（端口 %s）：%s', config.QUOTA_RELAY_PORT, exc)
        return None
    _SERVER = srv
    threading.Thread(target=srv.serve_forever, kwargs={'poll_interval': 0.5}, daemon=True).start()
    log.get_logger().info('额度转发口已监听 0.0.0.0:%s，仅放行 %s:443',
                          config.QUOTA_RELAY_PORT, bai_host())
    return srv


def stop():
    global _SERVER
    srv, _SERVER = _SERVER, None
    if srv is not None:
        srv.shutdown()
        srv.server_close()
