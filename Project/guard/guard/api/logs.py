"""日志域：接口日志分页、单条详情、SSE 实时流。"""

import json
import pathlib
import re
import time
import urllib.parse

from .. import config, tunnel, util
from ..http_base import request_origin


# 健康检查轮询是高频噪音：日志页读取时统一过滤（原始日志文件不动）。
HEALTH_LINE_RE = re.compile(r'\bGET\s+\S*health', re.IGNORECASE)

# SSE 日志流节奏：新行检测间隔与心跳周期。心跳让客户端及时感知断流并穿透空闲超时。
LOG_STREAM_TICK = 0.8
LOG_STREAM_HEARTBEAT = 15


def _log_source_path(port):
    """流式 tail 的日志文件路径；与 /api/v1/logs 同一数据源。"""
    if port == config.TUNNEL_LOG_PORT:
        # frpc 运行日志必须落在 TCC 同意墙之外（见 tunnel.py 说明），在 /private/tmp。
        return pathlib.Path('/private/tmp/unified-tunnel.log')
    return config.API_LOGS / f'{port}.log'


# 日志页只读尾部窗口：8888.log 曾长到 300MB，整份 read_text 要 2 秒且吃满内存，
# App 端等不到回包就当成「没日志」。4MB ≈ 一千多条接口记录，翻页够用。
LOG_TAIL_BYTES = 4 * 1024 * 1024


def log_port_ok(port):
    """日志接口认的端口：服务清单内的端口 + 守护自己的控制端口。

    守护行（8888）不在 FIXED_SERVICES 里——它只是控制面端口，所以旧白名单
    一律拒绝，日志页永远空白（2026-11-13 用户报「点开守护没日志」）。
    """
    if not port:
        return False
    try:
        value = int(port)
    except (TypeError, ValueError):
        return False
    if value == config.CONTROL_PORT:
        return True
    return value in {meta['port'] for meta in config.FIXED_SERVICES.values()}


def _log_entries(port):
    """日志行 + 每行的字节偏移；隧道读 frpc 自己的文件，其余读接口日志尾部窗口。"""
    if port == config.TUNNEL_LOG_PORT:
        return [(None, line) for line in tunnel.tunnel_runtime_lines()]
    return util.read_log_entries(_log_source_path(port), LOG_TAIL_BYTES)


def chunk_entries(raw, base):
    """把一段以换行结尾的字节切成 [(字节偏移, 行文本)]（实时流增量用）。"""
    entries = []
    pos = base
    for line in raw.split(b'\n')[:-1]:
        entries.append((pos, line.decode('utf-8', 'replace')))
        pos += len(line) + 1
    return entries


def service_log_pairs(entries):
    """把日志条目解析成 (展示行, 详情摘要) 列表；与 /api/v1/logs 同源同过滤。

    entries 是 [(字节偏移, 行)] 或裸行字符串。摘要只带方法/路径/状态/时间 + 定位串 n
    （文件字节偏移；行号会随追加漂移，偏移不会）；完整请求输入/输出不进列表报文，
    点开某一行时由 /api/v1/logs/detail?port&n 单独取。
    """
    pairs = []
    for index, item in enumerate(entries):
        if isinstance(item, tuple):
            locate, ln = item
        else:
            locate, ln = index, item
        rec = util.parse_api_record(ln)
        if rec:
            dis = rec.get('d') or f"{rec.get('t', '')} :{rec.get('port')} {rec.get('m')} {rec.get('p')}"
            if HEALTH_LINE_RE.search(dis):
                continue
            pairs.append((dis, {'m': rec.get('m'), 'path': rec.get('p'),
                               'status': rec.get('status'), 't': rec.get('t'), 'n': locate,
                               'via': rec.get('via')}))
        else:
            if HEALTH_LINE_RE.search(ln):
                continue
            pairs.append((ln, None))
    return pairs


class LogsApi:
    """本域路由 mixin：只放本域方法，组合由 control.Handler 完成。"""

    def _get_logs(self, parsed):
        """本域 GET 路由；返回 True 表示已处理（含错误响应）。"""
        if parsed.path in ('/api/v1/logs', '/logs'):
            params = urllib.parse.parse_qs(parsed.query)
            port = params.get('port', [None])[0]
            try:
                limit = max(1, min(100, int(params.get('limit', ['20'])[0])))
            except (TypeError, ValueError):
                limit = 20
            lines = []
            total = 0
            before = 0
            start = 0
            # details 必须与其余字段一并预初始化：读日志文件抛 OSError 时只留 lines 为空
            # 曾是假象——details 从未赋值，末尾 send_json 引用它直接 NameError 变 500
            # （日志文件被轮转/首启未生成即可触发，2026-09-14 审计）。
            details = []
            if log_port_ok(port):
                try:
                    # 隧道（10585）读 frpc 运行日志；其余（含守护 8888）读接口日志尾部窗口。
                    pairs = service_log_pairs(_log_entries(int(port)))
                    total = len(pairs)
                    try:
                        before = int(params.get('before', [str(total)])[0])
                    except (TypeError, ValueError):
                        before = total
                    before = max(0, min(total, before))
                    start = max(0, before - limit)
                    sel = pairs[start:before]
                    lines = [p[0] for p in sel]
                    details = [p[1] for p in sel]
                except OSError:
                    pass
            else:
                before = 0
                start = 0
                details = []
            self.send_json({'ok': True, 'port': int(port) if port and port.isdigit() else None,
                            'lines': lines, 'details': details, 'total': total, 'before': before,
                            'nextBefore': start if start > 0 else None,
                            'hasEarlier': start > 0})
            return True
        elif parsed.path == '/api/v1/logs/detail':
            # 接口详情按需查询：只有点开某一行才拉这条记录的完整输入/输出。
            # n 是日志文件里的原始行号（日志只追加，行号稳定）。
            params = urllib.parse.parse_qs(parsed.query)
            port = params.get('port', [None])[0]
            try:
                n = int(params.get('n', ['-1'])[0])
            except (TypeError, ValueError):
                n = -1
            detail = None
            # n 是列表报文里的定位串：该行在日志文件中的字节偏移（旧版是行号，行号会漂移）。
            if log_port_ok(port) and n >= 0 and int(port) != config.TUNNEL_LOG_PORT:
                line = util.read_line_at(_log_source_path(int(port)), n)
                rec = util.parse_api_record(line) if line else None
                if rec:
                    detail = {'m': rec.get('m'), 'path': rec.get('p'),
                              'in': rec.get('in'), 'status': rec.get('status'),
                              'out': rec.get('out'), 't': rec.get('t'),
                              'via': rec.get('via')}
            self.send_json({'ok': detail is not None, 'detail': detail})
            return True
        elif parsed.path == '/api/v1/logs/stream':
            self._stream_logs(urllib.parse.parse_qs(parsed.query))
            return True

        return False

    def _stream_logs(self, params):
        """SSE 实时日志流：先补发 tail 行，再按字节增量 tail 文件推送新行。

        相比客户端轮询：新行亚秒级可见、不重复拉整份日志；断开由客户端重连。
        事件格式：data: {"line": 展示行, "detail": 请求输入/输出或 null}\n\n
        心跳是 SSE 注释行（: ping），客户端无需解析。
        """
        try:
            port = int(params.get('port', ['0'])[0])
        except (TypeError, ValueError):
            port = 0
        if not log_port_ok(port):
            self.send_json({'ok': False, 'error': 'bad-request',
                            'message': 'port 必须是服务清单内的端口（或守护控制端口）'}, 400)
            return
        try:
            tail = max(0, min(100, int(params.get('tail', ['20'])[0])))
        except (TypeError, ValueError):
            tail = 20
        path = _log_source_path(port)
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
        self.send_header('Cache-Control', 'no-cache')
        _cors = request_origin(self.headers)
        if _cors:
            self.send_header('Access-Control-Allow-Origin', _cors)
            self.send_header('Vary', 'Origin')
        self.send_header('Connection', 'close')
        self.end_headers()
        self.close_connection = True

        def emit(payload):
            self.wfile.write(b'data: ' + json.dumps(payload, ensure_ascii=False).encode('utf-8') + b'\n\n')
            self.wfile.flush()

        try:
            # 客户端僵死时写超时抛错，线程得以退出，不随连接泄漏。
            self.connection.settimeout(60)
            if tail:
                for dis, det in service_log_pairs(_log_entries(port))[-tail:]:
                    emit({'line': dis, 'detail': det})
            self.wfile.write(b': connected\n\n')
            self.wfile.flush()
            offset = path.stat().st_size if path.exists() else 0
            last_beat = time.monotonic()
            while True:
                now = time.monotonic()
                if now - last_beat >= LOG_STREAM_HEARTBEAT:
                    self.wfile.write(b': ping\n\n')
                    self.wfile.flush()
                    last_beat = now
                try:
                    size = path.stat().st_size
                except OSError:
                    size = offset
                if size < offset:  # 文件被截断重建：跳过旧内容，避免整段重放
                    offset = size
                if size > offset:
                    with path.open('rb') as fh:
                        fh.seek(offset)
                        chunk = fh.read(size - offset)
                    nl = chunk.rfind(b'\n')
                    if nl >= 0:  # 只消费完整行，半行留到下一轮
                        fresh = chunk[:nl + 1]
                        if port == config.TUNNEL_LOG_PORT:
                            raw = util.strip_ansi(fresh.decode('utf-8', errors='replace'))
                            entries = [ln.strip() for ln in raw.splitlines() if ln.strip()]
                        else:
                            entries = chunk_entries(fresh, offset)
                        offset += nl + 1
                        for dis, det in service_log_pairs(entries):
                            emit({'line': dis, 'detail': det})
                time.sleep(LOG_STREAM_TICK)
        except (OSError, ValueError):
            pass  # 客户端断开/写超时：正常结束流
