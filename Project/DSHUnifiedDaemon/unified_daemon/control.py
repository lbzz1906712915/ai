"""HTTP 控制面：路由、单服务启停与 /help 接口说明。

这是守护程序对外的**唯一沟通入口**：所有外部操作（查询/启停/日志/签到）都走这里，
包内实现不向外部暴露任何直接调用。
接口清单以 GET /help 为准（与 Practice 的 /help 同风格），路由见 control_help()。
"""
import http.server
import json
import pathlib
import re
import time
import urllib.parse

from . import config, files, frp88, health, proc, runtime, snapshot, tunnel, util

# 健康检查轮询是高频噪音：日志页读取时统一过滤（原始日志文件不动）。
HEALTH_LINE_RE = re.compile(r'\bGET\s+\S*health', re.IGNORECASE)

# SSE 日志流节奏：新行检测间隔与心跳周期。心跳让客户端及时感知断流并穿透空闲超时。
LOG_STREAM_TICK = 0.8
LOG_STREAM_HEARTBEAT = 15


def _log_source_path(port):
    """流式 tail 的日志文件路径；与 /api/v1/logs 同一数据源。"""
    if port == config.HARNESS_TUNNEL_PORT:
        # frpc 运行日志必须落在 TCC 同意墙之外（见 tunnel.py 说明），在 /private/tmp。
        return pathlib.Path('/private/tmp/unified-tunnel.log')
    if port == config.GOOSE_PORT:
        return config.LOGS / 'unified-goose.log'
    return config.API_LOGS / f'{port}.log'


def service_log_pairs(lines):
    """把日志行解析成 (展示行, 详情摘要) 列表；与 /api/v1/logs 同源同过滤。

    摘要只带方法/路径/状态/时间 + 原始行号 n；完整请求输入/输出不进列表报文，
    点开某一行时由 /api/v1/logs/detail?port&n 单独取（日志只追加，行号稳定）。
    """
    pairs = []
    for n, ln in enumerate(lines):
        rec = util.parse_api_record(ln)
        if rec:
            dis = rec.get('d') or f"{rec.get('t', '')} :{rec.get('port')} {rec.get('m')} {rec.get('p')}"
            if HEALTH_LINE_RE.search(dis):
                continue
            pairs.append((dis, {'m': rec.get('m'), 'path': rec.get('p'),
                               'status': rec.get('status'), 't': rec.get('t'), 'n': n,
                               'via': rec.get('via')}))
        else:
            if HEALTH_LINE_RE.search(ln):
                continue
            pairs.append((ln, None))
    return pairs


def control_help():
    services = []
    for sid, meta in config.FIXED_SERVICES.items():
        aliases = sorted(k for k, v in config.CONTROL_IDS.items() if v == sid)
        if not aliases and sid == 'practice-front': aliases = ['practice-front']
        services.append({'id': sid, 'name': meta['name'], 'port': meta['port'], 'control_ids': aliases})
    return {
        'ok': True,
        'service': config.GATEWAY_NAME,
        'name': 'DSH Gateway 管理面（supervisor）',
        'version': config.GATEWAY_VERSION,
        'base_url': f'http://127.0.0.1:{config.CONTROL_PORT}',
        'auth': (f'本机（回环）免校验；局域网与公网来源必须携带清单内 X-Android-ID（或 android_id 参数），'
                 f'清单 {config.DEVICE_ALLOWLIST} 与文件管理、Practice 共用；公网入口由 frpc 拨局域网 IP 转入，天然按非本机校验'),
        'faces': [
            {'id': 'management', 'port': config.CONTROL_PORT, 'bind': config.CONTROL_HOST,
             'purpose': '本面：局域网管理控制（状态/启停/日志/隧道），非回环来源需 X-Android-ID 白名单'},
            {'id': 'tools', 'port': config.CONTROL_PORT, 'bind': config.CONTROL_HOST,
             'routes': '/v1/*',
             'purpose': '工具路由与管理路由同监听，但仅本机回环来源可调（403 LOOPBACK_ONLY）；自述见 GET /help 的 tools 键'},
        ],
        'conventions': {
            '写操作': 'POST /api/v1/services/{id}/{operation} 只影响指定服务；POST /api/restart 会中断受守护托管的服务数秒后自动恢复，非必要不用',
            '重启': f'守护程序代码更新后需重启整个守护进程（launchctl kickstart -k gui/$(id -u)/com.deepseek.unified-daemon）；harness 由 LaunchAgent com.dsh.harness 独立保活，守护重启不影响它；工具面内嵌于守护进程同一监听（/v1/* 路由），随守护一起重启',
            '日志': '/api/v1/logs 的 port 为 10585 时读隧道 frpc 运行日志，其余读控制操作日志；健康检查轮询行不回显',
            '文档': '接口清单见本表 routes；AI 工具接口清单见本表 tools 键；工具面契约见 toolplane/openapi.yaml',
            '边界': f'守护程序内部实现（unified_daemon/ 包）不对外暴露，外部唯一入口为本监听面（{config.CONTROL_PORT}）；AI 工具路由（/v1/*）仅本机回环来源可调',
            '文件': f'文件浏览（列目录/读文本）必须携带 X-Android-ID 且该标识在允许清单 {config.DEVICE_ALLOWLIST} 内；改名与删除仅通过受保护的 POST 接口，删除只移入废纸篓',
        },
        'routes': [
            {'method': 'GET', 'path': '/help', 'aliases': ['/api/v1/help'], 'purpose': '接口自述：本表 + 调用约定（调用前先查这里）'},
            {'method': 'GET', 'path': '/status', 'aliases': ['/', '/api/status'], 'purpose': '全部服务状态快照：pid、端口、健康状态（注意：/health 现为工具面心跳，快照用本接口）'},
            {'method': 'GET', 'path': '/api/v1/discovery', 'aliases': ['/.well-known/dsh.json'], 'params': {'service': 'harness|practice，默认 harness'}, 'purpose': '服务发现：返回该服务的局域网/公网路由与健康状态'},
            {'method': 'GET', 'path': '/api/v1/logs', 'aliases': ['/logs'], 'params': {'port': '必填；10585 读隧道 frpc 日志，其余读控制操作日志', 'limit': '1-100，默认 20', 'before': '游标：从第 N 行往前取'}, 'purpose': '分页读取服务日志（健康检查轮询行已过滤）；返回 lines 展示行 + details 摘要（方法/路径/状态/原始行号 n，非接口行的 details 为 null；完整输入/输出不进列表报文）'},
            {'method': 'GET', 'path': '/api/v1/logs/detail', 'params': {'port': '必填，服务清单内的端口', 'n': '必填，/api/v1/logs 返回的原始行号'}, 'purpose': '按需取单条接口日志的完整请求输入/输出；只有详情面板展开时才调用'},
            {'method': 'GET', 'path': '/api/v1/logs/stream', 'params': {'port': '必填；同 /api/v1/logs 的 port', 'tail': '0-100，先补发的最新行数，默认 20'}, 'purpose': 'SSE 实时日志流（text/event-stream）：连接后先补发 tail 行，之后新行亚秒级推送（data 行 JSON：line/detail）；每 15 秒一行 : ping 心跳；健康检查轮询行已过滤'},
            {'method': 'GET', 'path': '/api/v1/tunnel/quota', 'purpose': '88FRP 隧道流量额度查询'},
            {'method': 'GET', 'path': '/api/v1/tunnel/overview', 'purpose': '88FRP 通道列表+运行状态+官方按天流量（今天/7天/30天）'},
            {'method': 'GET', 'path': '/api/v1/files', 'params': {'path': '目录绝对路径，留空=文稿；支持 ~ 开头', 'hidden': '1=连隐藏项一起列', 'limit': '1-600，默认 600'}, 'purpose': '浏览本机文件：列出一个目录（只读，需 X-Android-ID）'},
            {'method': 'GET', 'path': '/api/v1/files/content', 'params': {'path': '文件绝对路径', 'limit': '1-400000 字节，默认 400000'}, 'purpose': '读取文本或网页文件内容（kind 标 text/html）；非文本只回类型（需 X-Android-ID）'},
            {'method': 'POST', 'path': '/api/v1/files/rename', 'params': {'path': '要改名的文件/目录绝对路径', 'name': '新名字（只写名字，不带路径）'}, 'purpose': '同目录内重命名，同名即拒绝（需 X-Android-ID）'},
            {'method': 'POST', 'path': '/api/v1/files/delete', 'params': {'path': '要删除的文件/目录绝对路径'}, 'purpose': '移到 macOS 废纸篓，不做不可恢复抹除（需 X-Android-ID）'},
            {'method': 'POST', 'path': '/api/v1/files/write', 'params': {'path': '要保存的文本文件绝对路径', 'content': '整篇新正文（UTF-8 文本）'}, 'purpose': '把编辑后的正文整篇覆盖回原文件，只限已存在的文本类文件（需 X-Android-ID）'},
            {'method': 'POST', 'path': '/api/v1/services/{id}/{operation}', 'aliases': ['/api/v1/discovered/{id}/{operation}'], 'params': {'operation': 'start|stop|restart', 'id': '服务 id 或别名，见 services[].control_ids'}, 'purpose': '单服务启停控制（推荐：只影响该服务）'},
            {'method': 'POST', 'path': '/api/v1/tunnel/checkin', 'purpose': '88FRP 面板手动签到（守护每天 0 点自动执行）'},
            {'method': 'POST', 'path': '/api/restart', 'aliases': ['/restart'], 'purpose': '重启全部服务（慎用：所有服务短暂中断）'},
        ],
        'dict': {
            # 接口翻译词典：客户端（守护 APP）从这里拉取，单一真相源，改词典不需要发版 APP
            'paths': {
                '/': '首页',
                '/status': '守护状态',
                '/help': '接口自述',
                '/api/v1/tunnel/overview': '隧道总览',
                '/api/v1/tunnel/checkin': '隧道签到',
                '/api/v1/tunnel/quota': '隧道配额',
                '/api/v1/discovery': '服务发现',
            },
            'segments': {
                'memory': '记忆', 'search': '检索', 'doc': '文档',
                'android': '安卓', 'build': '构建安装',
                'services': '服务', 'start': '启动', 'stop': '停止', 'restart': '重启',
                'logs': '日志', 'detail': '详情', 'stream': '实时流',
                'files': '文件', 'content': '内容', 'rename': '重命名',
                'delete': '删除', 'write': '写入', 'snapshot': '快照',
                'health': '健康', 'sentiment': '情绪', 'decision': '决策',
                'announcement': '公告', 'catalog': '能力清单', 'capabilities': '能力清单',
                'market': '行情', 'quote': '行情', 'global': '全球指数', 'gold': '上海金',
                'sox': '费城半导体', 'stock': '个股',
                'quota': '配额', 'overview': '总览', 'checkin': '签到',
                'status': '状态', 'help': '帮助', 'discovery': '服务发现',
                'static': '静态文件', 'assets': '静态文件', 'staticfiles': '静态文件',
                'img': '静态文件', 'images': '静态文件', 'media': '静态文件',
                'dashboard': '仪表盘', 'latest': '最新', 'wrong-answers': '错题',
                'answers': '答案', 'history': '历史', 'login': '登录', 'auth': '登录',
            },
            'skip': ['public', 'vendor', 'dist', 'node_modules'],
        },
        'services': services,
    }


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_):
        return

    def record_api_call(self):
        # 8888 是控制面，不属于任何业务服务；控制面请求不写入服务日志。
        return

    def record_service_control(self, service_id, operation):
        # 已由 _flush_api_call 写结构化记录（见 send_json）；保留该方法仅为向后兼容。
        return

    def _net_via(self):
        """请求来源通道：回环=本机，frpc 转发地址=隧道，其余=局域网。写进接口记录（via 字段）。"""
        return util.peer_via(self.client_address[0] if self.client_address else '')

    def _flush_api_call(self):
        """send_json 后调用：若该请求命中某服务（_target_port），写一条输入/输出记录。"""
        port = getattr(self, '_target_port', None)
        if not port:
            return
        resp = getattr(self, '_resp', {}) or {}
        req_in = getattr(self, '_req_in', {}) or {}
        util.write_api_record(port, getattr(self, 'command', 'GET'), self.path,
                              req_in, resp.get('status'), resp.get('out'), via=self._net_via())
        self._target_port = None

    def send_json(self, data, code=200):
        raw = json.dumps(data, ensure_ascii=False).encode()
        self._resp = {'status': code, 'out': data}
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(raw)))
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(raw)
        try:
            self._flush_api_call()
        except Exception:
            pass

    def do_GET(self):
        # 管理面兜底：任何异常都要回 JSON，不能让连接凭空中断（与工具面同一纪律）
        try:
            self._handle_get()
        except Exception as exc:
            try:
                self.send_json({'ok': False, 'error': 'internal-error', 'message': str(exc)}, 500)
            except OSError:
                pass

    def _device_denied(self, params=None):
        """管理面统一设备白名单校验：本机回环免校验；局域网/公网来源需清单内标识。
        公网流量由 frpc 拨局域网 IP 转入（见 frpc-mac.toml），来源非回环，自然落入本校验。"""
        peer = self.client_address[0] if self.client_address else ''
        if peer.startswith('127.') or peer in ('::1', '[::1]'):
            return False
        device = self.headers.get('X-Android-ID', '') or (params or {}).get('android_id', [''])[0]
        if files.allowed_device(device):
            return False
        self.send_json({'ok': False, 'error': 'device-not-allowed',
                        'message': '这台设备不在允许清单内，请求已拒绝。本机标识 %s' % (device or '未发送')}, 401)
        return True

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
        if port not in {meta['port'] for meta in config.FIXED_SERVICES.values()}:
            self.send_json({'ok': False, 'error': 'bad-request',
                            'message': 'port 必须是服务清单内的端口'}, 400)
            return
        try:
            tail = max(0, min(100, int(params.get('tail', ['20'])[0])))
        except (TypeError, ValueError):
            tail = 20
        path = _log_source_path(port)
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
        self.send_header('Cache-Control', 'no-cache')
        self.send_header('Access-Control-Allow-Origin', '*')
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
                for dis, det in service_log_pairs(
                        path.read_text(encoding='utf-8', errors='replace').splitlines())[-tail:]:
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
                        offset += nl + 1
                        if port == config.HARNESS_TUNNEL_PORT:
                            raw = util.strip_ansi(chunk[:nl + 1].decode('utf-8', errors='replace'))
                            fresh = [ln.strip() for ln in raw.splitlines() if ln.strip()]
                        else:
                            fresh = chunk[:nl + 1].decode('utf-8', errors='replace').splitlines()
                        for dis, det in service_log_pairs(fresh):
                            emit({'line': dis, 'detail': det})
                time.sleep(LOG_STREAM_TICK)
        except (OSError, ValueError):
            pass  # 客户端断开/写超时：正常结束流

    def _handle_get(self):
        self.record_api_call()
        parsed = urllib.parse.urlparse(self.path)
        self._req_in = {'query': dict(urllib.parse.parse_qs(parsed.query))}
        self._target_port = None
        if self._device_denied(urllib.parse.parse_qs(parsed.query)):
            return
        if parsed.path in ('/.well-known/dsh.json', '/api/v1/discovery'):
            service = urllib.parse.parse_qs(parsed.query).get('service', ['harness'])[0].lower()
            if service not in ('harness', 'practice'):
                self.send_json({'ok': False, 'error': 'unsupported-service', 'service': service}, 400)
                return
            if service == 'practice':
                host = snapshot.lan_address()
                port = config.PRACTICE_PORT
                routes = []
                if host:
                    routes.append({'name': 'lan', 'baseUrl': f'http://{host}:{port}', 'transport': 'lan', 'priority': 10, 'healthy': False})
                # 公网入口实际由 frpc 的 13981 → 19531 提供；健康状态不能复用本机健康结果。
                tunnel_base = f'http://{config.HARNESS_TUNNEL_HOST}:{config.PRACTICE_TUNNEL_PORT}'
                routes.append({'name': 'frp', 'baseUrl': tunnel_base, 'transport': 'frp', 'priority': 20, 'healthy': False})
                # 两条路由并发探测：公网路由挂时要吃满 1.5s 超时，串行会把 /discovery 拖慢一倍。
                probed = health.probe_all([
                    ('practice', (lambda: health.healthy(f'http://127.0.0.1:{port}/api/v1/health')) if host else None),
                    ('frp', lambda: health.healthy(f'{tunnel_base}/api/v1/health')),
                ])
                for route in routes:
                    if route['name'] == 'lan':
                        route['healthy'] = probed.get('practice') is True
                    else:
                        route['healthy'] = probed.get('frp') is True
                self.send_json({'schema': 'dsh.discovery.v1', 'service': 'practice', 'routes': routes, 'port': port})
            else:
                self.send_json(snapshot.gateway_discovery())
        elif parsed.path in ('/api/v1/logs', '/logs'):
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
            if port and port.isdigit() and int(port) in {meta['port'] for meta in config.FIXED_SERVICES.values()}:
                try:
                    # 隧道（10585）读 frpc 运行日志；其余服务读控制操作日志。
                    if int(port) == config.HARNESS_TUNNEL_PORT:
                        all_lines = tunnel.tunnel_runtime_lines()
                    elif int(port) == config.GOOSE_PORT:
                        # goose：读托管进程运行日志（unified-goose.log）。
                        all_lines = (config.LOGS / 'unified-goose.log').read_text(
                            encoding='utf-8', errors='replace').splitlines()
                    else:
                        all_lines = (config.API_LOGS / f'{int(port)}.log').read_text(encoding='utf-8').splitlines()
                    pairs = service_log_pairs(all_lines)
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
            if port and port.isdigit() and n >= 0 and \
                    int(port) in {meta['port'] for meta in config.FIXED_SERVICES.values()}:
                try:
                    lines = _log_source_path(int(port)).read_text(
                        encoding='utf-8', errors='replace').splitlines()
                    if n < len(lines):
                        rec = util.parse_api_record(lines[n])
                        if rec:
                            detail = {'m': rec.get('m'), 'path': rec.get('p'),
                                      'in': rec.get('in'), 'status': rec.get('status'),
                                      'out': rec.get('out'), 't': rec.get('t'),
                                      'via': rec.get('via')}
                except OSError:
                    pass
            self.send_json({'ok': detail is not None, 'detail': detail})
        elif parsed.path == '/api/v1/logs/stream':
            self._stream_logs(urllib.parse.parse_qs(parsed.query))
        elif parsed.path in ('/api/v1/tunnel/quota',):
            self.send_json(frp88.tunnel_quota())
        elif parsed.path in ('/api/v1/tunnel/overview',):
            self.send_json(frp88.tunnel_overview())
        elif parsed.path in ('/api/v1/files', '/api/v1/files/content'):
            params = urllib.parse.parse_qs(parsed.query)
            device = self.headers.get('X-Android-ID', '') or params.get('android_id', [''])[0]
            if not files.allowed_device(device):
                self.send_json({'ok': False, 'error': 'device-not-allowed',
                                'message': '这台设备不在允许清单内，文件浏览已拒绝。本机标识 %s' % (device or '未发送')}, 401)
                return
            if parsed.path == '/api/v1/files':
                payload = files.list_dir(
                    params.get('path', [''])[0],
                    show_hidden=params.get('hidden', ['0'])[0] in ('1', 'true', 'yes'),
                    limit=files.int_param(params, 'limit', files.MAX_ENTRIES, 1, files.MAX_ENTRIES))
            else:
                payload = files.read_file(
                    params.get('path', [''])[0],
                    limit=files.int_param(params, 'limit', files.MAX_TEXT_BYTES, 1, files.MAX_TEXT_BYTES))
            self.send_json(payload, 200 if payload.get('ok') else files.status_for(payload.get('error')))
        elif parsed.path in ('/help', '/api/v1/help'):
            self.send_json(control_help())
        elif parsed.path in ('/', '/health', '/status', '/api/status'):
            self.send_json(snapshot.snapshot())
        else:
            self.send_json({'ok': False, 'error': 'not-found'}, 404)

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
        if length <= 0 or length > max_bytes:
            self._body_cache = None
            return None
        try:
            data = json.loads(self.rfile.read(length).decode('utf-8'))
        except (OSError, UnicodeDecodeError, ValueError):
            self._body_cache = None
            return None
        self._body_cache = data if isinstance(data, dict) else None
        return self._body_cache

    def do_POST(self):
        try:
            self._handle_post()
        except Exception as exc:
            try:
                self.send_json({'ok': False, 'error': 'internal-error', 'message': str(exc)}, 500)
            except OSError:
                pass

    def _handle_post(self):
        self.record_api_call()
        # 保存文件要带整篇正文，请求体上限单独放宽；其余 POST 维持原来的小上限
        body_cap = 600 * 1024 if self.path.rstrip('/') == '/api/v1/files/write' else 64 * 1024
        body = self.read_json_body(body_cap)
        self._req_in = {'body': body} if body is not None else {}
        self._target_port = None
        if self._device_denied():
            return
        if self.path.rstrip('/') in ('/api/v1/tunnel/checkin',):
            self.send_json(frp88.tunnel_checkin())
            return
        if self.path in ('/api/v1/files/rename', '/api/v1/files/delete', '/api/v1/files/write'):
            device = self.headers.get('X-Android-ID', '')
            if not files.allowed_device(device):
                self.send_json({'ok': False, 'error': 'device-not-allowed',
                                'message': '这台设备不在允许清单内，文件操作已拒绝。本机标识 %s' % (device or '未发送')}, 401)
                return
            body = self.read_json_body()
            if body is None:
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体要是一段 JSON，且带上 path'}, 400)
                return
            if self.path.endswith('/rename'):
                payload = files.rename_entry(body.get('path', ''), body.get('name', ''))
            elif self.path.endswith('/write'):
                payload = files.write_file(body.get('path', ''), body.get('content', ''))
            else:
                payload = files.delete_entry(body.get('path', ''))
            self.send_json(payload, 200 if payload.get('ok') else files.status_for(payload.get('error')))
            return
        if self.path in ('/restart', '/api/restart'):
            # harness 由 launchd 保活走 launchctl；工具面内嵌本进程无需重启；
            # 守护只重启自己拥有的子服务（practice/tunnel）。
            for n in ('tunnel-relay', 'tunnel', 'practice'):
                proc.stop_proc(n)
            time.sleep(1)
            proc.harness_control('restart')
            for n in config.MANAGED_SERVICES:
                proc.spawn(n)
            self.send_json(snapshot.snapshot())
            return
        # 所有常用服务都走同一套真实进程控制，避免把 lsof 生成的 node-3082 等
        # 运行时 ID 当成 services 配置 ID，导致管理界面点击按钮返回 404。
        prefixes = ('/api/v1/discovered/', '/api/v1/services/')
        item_id, operation = None, None
        for prefix in prefixes:
            if self.path.startswith(prefix):
                rest = self.path[len(prefix):].strip('/').split('/')
                if len(rest) == 2:
                    item_id, operation = urllib.parse.unquote(rest[0]), rest[1]
                break
        if item_id is not None and item_id in config.CONTROL_IDS:
            target = config.CONTROL_IDS[item_id]
            self._target_port = config.FIXED_SERVICES[target]['port']
            if operation not in ('start', 'stop', 'restart'):
                self.send_json({'ok': False, 'error': 'unsupported-operation', 'operation': operation}, 400)
                return
            if target in config.EXTERNAL_SERVICES:
                # 外部托管（launchd）服务：启停透传 launchctl，守护进程本身不介入。
                ok, message = proc.harness_control(operation)
                self.send_json({'ok': ok, 'id': item_id, 'target': target, 'operation': operation,
                                'managedBy': 'launchd', 'message': message, 'services': snapshot.snapshot()})
                return
            if target in config.BUILTIN_SERVICES:
                # 内置服务（工具面）：与守护同进程，无独立生命周期，做内置化应答。
                ok, message = proc.builtin_control(operation)
                self.send_json({'ok': ok, 'id': item_id, 'target': target, 'operation': operation,
                                'managedBy': 'builtin', 'message': message, 'services': snapshot.snapshot()})
                return
            if operation in ('stop', 'restart'):
                proc.stop_proc(target)
            if operation == 'restart':
                time.sleep(1)
            if operation in ('start', 'restart'):
                if operation == 'start':
                    # 幂等 start（App/前端的失败钩子打到这里）：进程活着就原样返回，绝不重复拉起。
                    with proc.START_LOCK:
                        current = runtime.PROCS.get(target)
                        if current is not None and current.poll() is None:
                            state = snapshot.snapshot()
                            self.send_json({'ok': True, 'id': item_id, 'target': target, 'operation': operation,
                                            'message': '进程存活，无需启动', 'services': state})
                            return
                        proc.spawn(target)
                else:
                    proc.spawn(target)
            state = snapshot.snapshot()
            target_state = state.get('services', {}).get(target, {})
            desired = operation == 'stop' and not target_state.get('running', False)
            if operation in ('start', 'restart'):
                desired = bool(target_state.get('running', False))
            self.send_json({'ok': desired, 'id': item_id, 'target': target, 'operation': operation,
                            'services': state})
            return
        if item_id is not None:
            self.send_json({'ok': False, 'error': 'service-not-found', 'id': item_id}, 404)
            return
        self.send_json({'ok': False, 'error': 'not-found'}, 404)
