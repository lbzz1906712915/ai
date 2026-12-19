"""HTTP 基座：管理面与工具面共用的请求/响应原语。

这里只放**与业务无关**的东西：发 JSON/文件/字节、读 JSON 请求体、跨站与设备闸门、
接口记录（api-logs）落盘。具体路由一律在 control.py 与 api/ 各域模块里，
组合方式见 control.Handler。

单独成文件的理由：tools.GatewayHandler 同时继承工具面与管理面，两边都要用到
send_json / request_origin 这类原语；放在任何一个业务模块里都会造成反向依赖。
"""
import http.server
import json
import pathlib
import re
import urllib.parse

from . import api_usage, config, files, util


# ---- 设备身份读取（请求头 X-Device-ID；Android ID 只是历史叫法，已废弃） ----
# 名字叫 Android 只是历史：标识里还有 Windows 子机和桌面端。客户端全部换头后删掉旧名。
DEVICE_HEADERS = ('X-Device-ID',)


def read_device(headers, params=None):
    """取设备标识：优先请求头 X-Device-ID，媒体请求这类带不了头的走 device_id 参数。"""
    for name in DEVICE_HEADERS:
        value = (headers.get(name, '') if headers is not None else '') or ''
        if value:
            return value
    return (params or {}).get('device_id', [''])[0]


# ---- 浏览器跨站防线（管理面与工具面共用，2026-09-14 审计） ----
# 回环免鉴权是有意设计（原生 App/curl 都没有 Origin 头），但通配 CORS 会让用户浏览器里
# 打开的任意网页跨站读写 8888。凡带 Origin 的请求，必须属于本机自有来源：
# 回环、局域网地址、frp 隧道公网地址。
_OWN_ORIGIN_RE = None
_OWN_ORIGIN_HOST = None


def _own_origin_re():
    """跨站白名单正则：隧道公网地址会随节点自动变化，按需重建（只在 host 变时编译一次）。"""
    global _OWN_ORIGIN_RE, _OWN_ORIGIN_HOST
    host = config.frp_server_host()
    if _OWN_ORIGIN_RE is None or _OWN_ORIGIN_HOST != host:
        _OWN_ORIGIN_RE = re.compile(
            r'^https?://(?:127\.0\.0\.1|localhost|\[::1\]|192\.168\.[0-9]{1,3}\.[0-9]{1,3}|'
            + re.escape(host) + r')(?::[0-9]{1,5})?$')
        _OWN_ORIGIN_HOST = host
    return _OWN_ORIGIN_RE


def request_origin(headers):
    """None=非浏览器请求（无 Origin，放行）；''=外部站点（拒绝）；其余=自有来源（回显放行）。"""
    origin = (headers.get('Origin') or '').strip()
    if not origin:
        return None
    return origin if _own_origin_re().match(origin) else ''


class BaseHandler(http.server.BaseHTTPRequestHandler):
    """管理面与工具面共用的 HTTP 底座；业务路由留在各自的 Handler 子类。"""

    def log_message(self, *_):
        return

    def handle_one_request(self):
        # HTTP/1.1 长连接会在同一个 handler 实例上连续处理多个请求：
        # 每个请求开头清掉上一请求的请求体缓存，否则第二个 POST 会读到第一个 POST 的 body
        # （2026-10-28 实测：删除会话的 {"id":...} 串进了同连接后续的 /bridge/prompt，回 400）。
        self.__dict__.pop('_body_cache', None)
        super().handle_one_request()

    def record_api_call(self):
        # 8888 是控制面，不属于任何业务服务；控制面请求不写入服务日志。
        return

    def record_service_control(self, service_id, operation):
        # 已由 _flush_api_call 写结构化记录（见 send_json）；保留该方法仅为向后兼容。
        return

    def _net_via(self):
        """请求来源通道：回环=本机，frpc 转发地址=隧道，其余=局域网。写进接口记录（via 字段）。"""
        return util.peer_via(self.client_address[0] if self.client_address else '')

    def _src_label(self):
        """调用来源设备：设备标识命中 DEVICE_TOKENS 就标营销型号（日志一眼看出哪台设备在调），
        带了令牌但不在册标「未登记设备」，没带令牌返回空（本机回环等）。"""
        token = read_device(self.headers)
        if not token:
            return ''
        for key, tok in config.DEVICE_TOKENS.items():
            if tok == token:
                return config.DEVICE_MODELS.get(key, key)
        return '未登记设备'

    def _flush_api_call(self):
        """send_json 后调用：若该请求命中某服务（_target_port），写一条输入/输出记录。"""
        api_usage.record(getattr(self, 'command', 'GET'), self.path,
                         self._src_label() or ('本机' if self._net_via() == 'local' else self._net_via()))
        port = getattr(self, '_target_port', None)
        resp = getattr(self, '_resp', {}) or {}
        req_in = getattr(self, '_req_in', {}) or {}
        if not port:
            # 管理面请求不落服务日志（既有纪律）；但非本机来源（守护 App 走局域网/隧道）
            # 记一条审计行——否则 App 实际携带的 X-Device-ID 无从核对（/status 回显的
            # androidId 就在这里看）。本机回环噪音（健康轮询等）仍不记。
            if self._net_via() != 'local':
                try:
                    util.write_api_record(config.CONTROL_PORT, getattr(self, 'command', 'GET'),
                                          self.path, req_in, resp.get('status'), resp.get('out'),
                                          via=self._net_via(), src=self._src_label())
                except Exception:
                    pass
            return
        util.write_api_record(port, getattr(self, 'command', 'GET'), self.path,
                              req_in, resp.get('status'), resp.get('out'), via=self._net_via(),
                              src=self._src_label())
        self._target_port = None

    def send_json(self, data, code=200):
        raw = json.dumps(data, ensure_ascii=False).encode()
        self._resp = {'status': code, 'out': data}
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(raw)))
        _cors = request_origin(self.headers)
        if _cors:
            self.send_header('Access-Control-Allow-Origin', _cors)
            self.send_header('Vary', 'Origin')
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(raw)
        try:
            self._flush_api_call()
        except Exception:
            pass

    def send_file(self, path, content_type='application/octet-stream', attachment_name=None,
                  code=200, allow_range=True, force_download=False):
        """流式发送本机文件（APK、安装包等）。走设备白名单（由调用方 _device_denied 前置）。

        force_download=True：即使内容是可预览类型（文本/图片/PDF）也按附件下发。
        浏览器里点一条链接，多数情况只想把它存到本地，不想在页面里渲染（用户 2026-11-29 定）。
        """
        p = pathlib.Path(path)
        if not p.is_file():
            self.send_json({'ok': False, 'error': 'not-found',
                            'message': f'文件不存在: {path}'}, 404)
            return
        try:
            size = p.stat().st_size
        except OSError as exc:
            self.send_json({'ok': False, 'error': 'stat-failed', 'message': str(exc)}, 500)
            return
        attachment_name = attachment_name or (p.name if force_download else None)
        # Range 断点续传：浏览器/下载器真正要的是 206 + Content-Range 分片，
        # 以前只发了 Accept-Ranges 声明却没处理请求头，续传一律从头再来（2026-11-29 补）。
        first, last = 0, size - 1
        if allow_range and size:
            rng = self.parse_range(size)
            if rng == 'unsatisfiable':
                self.send_response(416)
                self.send_header('Content-Range', f'bytes */{size}')
                self.send_header('Content-Length', '0')
                self.end_headers()
                return
            if rng:
                first, last = rng
                code = 206
        length = (last - first + 1) if size else 0
        self._resp = {'status': code, 'file': str(p), 'bytes': length}
        self.send_response(code)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(length))
        if code == 206:
            self.send_header('Content-Range', f'bytes {first}-{last}/{size}')
        if attachment_name:
            # 头必须 latin-1 可编码：中文名直接塞进去会在 send_header 抛 UnicodeEncodeError、
            # 响应体整个发不出来（2026-10-29 files/raw 中文 mp3 实测 0 字节）。
            # 按 RFC 5987：filename 给 ASCII 兜底，filename* 给百分号编码的 UTF-8 原名。
            fb = ''.join(ch for ch in attachment_name if 32 <= ord(ch) < 127)
            fb = fb.replace('"', '').replace('\\', '').strip() or 'download'
            self.send_header('Content-Disposition',
                             "attachment; filename=\"%s\"; filename*=UTF-8''%s"
                             % (fb, urllib.parse.quote(attachment_name)))
        if allow_range:
            self.send_header('Accept-Ranges', 'bytes')
        self.send_header('Cache-Control', 'no-cache')
        # 二进制回包不与后续请求共用这条长连接：端上只要有一处没把正文读完就换连接，
        # 残留字节会被下一个请求当成响应读走（2026-12-18 会话记录读出 JPEG 头的根因）。
        self.send_header('Connection', 'close')
        self.close_connection = True
        _cors = request_origin(self.headers)
        if _cors:
            self.send_header('Access-Control-Allow-Origin', _cors)
            self.send_header('Vary', 'Origin')
        self.end_headers()
        sent = 0
        try:
            with p.open('rb') as fh:
                if first:
                    fh.seek(first)
                left = length
                while left > 0:
                    chunk = fh.read(min(64 * 1024, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
                    sent += len(chunk)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            self.close_connection = True
        try:
            self._flush_api_call()
        except Exception:
            pass
        # 真实发出的字节数：分享链接按它记账（Range 分片只算一片，不能按整份算）。
        return sent

    def parse_range(self, size):
        """解析 Range 头：返回 (first, last) / None（忽略范围，整份发） / 'unsatisfiable'。"""
        raw = (self.headers.get('Range') or '').strip()
        if not raw.lower().startswith('bytes=') or not size:
            return None
        spec = raw[6:].strip()
        if ',' in spec:      # 多段范围不实现（播放器与浏览器下载器都只发单段）
            return None
        try:
            start_s, _, end_s = spec.partition('-')
            if not start_s:                     # bytes=-N：最后 N 字节
                n = int(end_s)
                if n <= 0:
                    return 'unsatisfiable'
                return max(0, size - n), size - 1
            start = int(start_s)
            end = int(end_s) if end_s.strip() else size - 1
        except ValueError:
            return None
        if start >= size or start < 0:
            return 'unsatisfiable'
        return start, min(end, size - 1)

    def send_bytes(self, data, content_type='application/octet-stream', attachment_name=None,
                   code=200, extra_headers=None):
        """发送内存里的字节（现打的 zip 等），不经过临时文件。

        与 send_file 同一套头：CORS 回显、no-store（每次现打包，缓存没有意义）、
        文件名按 RFC 5987 编码——中文名直接塞进 header 会在 send_header 抛
        UnicodeEncodeError，整个响应发不出去。"""
        self._resp = {'status': code, 'bytes': len(data)}
        self.send_response(code)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(data)))
        if attachment_name:
            fb = ''.join(ch for ch in attachment_name if 32 <= ord(ch) < 127)
            fb = fb.replace('"', '').replace('\\', '').strip() or 'download'
            self.send_header('Content-Disposition',
                             "attachment; filename=\"%s\"; filename*=UTF-8''%s"
                             % (fb, urllib.parse.quote(attachment_name)))
        for k, v in (extra_headers or {}).items():
            self.send_header(k, str(v))
        _cors = request_origin(self.headers)
        if _cors:
            self.send_header('Access-Control-Allow-Origin', _cors)
            self.send_header('Vary', 'Origin')
        self.send_header('Cache-Control', 'no-store')
        # 与 send_file 同一口径：二进制回包不与后续请求共用长连接（见 send_file 的说明）。
        self.send_header('Connection', 'close')
        self.close_connection = True
        self.end_headers()
        self.wfile.write(data)

    def _cross_origin_denied(self):
        # 语义：None=非浏览器（放行）；''=外部站点（拒绝）；其余=自有来源（放行）。
        # 写成 != '' 会把无 Origin 的原生 App/curl 全灭、反放外部站（2026-09-14 实测回归）。
        if request_origin(self.headers) == '':
            self.send_json({'ok': False, 'error': 'cross-origin-forbidden',
                            'message': '浏览器跨站请求被拒绝：只允许本机自有页面来源'}, 403)
            return True
        return False

    def _vault_denied(self):
        """密钥面专用闸门：只允许回环与局域网，隧道来源一律 403。

        隧道那一路是 http 明文（frpc 的 use_encryption 只保护 Mac↔VPS 隧道，
        手机→VPS:16178 是裸 TCP），密钥不走明文链路；要远程取用先在 VPS 上做 TLS 终结。
        """
        peer = self.client_address[0] if self.client_address else ''
        if util.peer_via(peer) != 'tunnel':
            return False
        self.send_json({'ok': False, 'error': 'tunnel-forbidden',
                        'message': '密钥接口只允许局域网内使用，隧道来源已拒绝'}, 403)
        return True

    def _device_denied(self, params=None):
        """管理面统一设备白名单校验：本机回环与局域网来源免校验；只有隧道（公网）来源需清单内标识。
        公网流量由 frpc 拨本机局域网 IP 转入（见 frpc-mac.toml），来源按通道判成 tunnel。"""
        if files.peer_trusted(self._peer()):
            return False
        device = read_device(self.headers, params)
        if files.allowed_device(device):
            return False
        self.send_json({'ok': False, 'error': 'device-not-allowed',
                        'message': '这台设备不在允许清单内，请求已拒绝。本机标识 %s' % (device or '未发送')}, 401)
        return True

    def _peer(self):
        return self.client_address[0] if self.client_address else ''

    def read_json_body(self, max_bytes=64 * 1024):
        """取 POST 的 JSON 请求体；空、超限或格式错都回 None。读一次并缓存。

        文件保存（/api/v1/files/write）要整篇正文塞进 JSON，上限单独放宽到
        读文件接口同样的 400000 字节（正文 + JSON 转义余量）。
        """
        if hasattr(self, '_body_cache'):
            return self._body_cache
        try:
            length = int(self.headers.get('Content-Length', '0') or 0)
        except ValueError:
            self._body_cache = None
            return None
        if length <= 0:
            self._body_cache = None
            return None
        if length > max_bytes:
            # 超限也不能把正文留在连接里：残留字节会被下一个请求当请求行解析（长连接串包）。
            self._body_cache = None
            try:
                self.rfile.read(length)
            except OSError:
                self.close_connection = True
            return None
        try:
            data = json.loads(self.rfile.read(length).decode('utf-8'))
        except (OSError, UnicodeDecodeError, ValueError):
            self._body_cache = None
            return None
        self._body_cache = data if isinstance(data, dict) else None
        return self._body_cache
