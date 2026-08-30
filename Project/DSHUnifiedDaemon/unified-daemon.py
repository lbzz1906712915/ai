#!/usr/bin/env python3
"""Unified DSH/Practice service supervisor.

Control API: 127.0.0.1:8888
Managed services:
  practice backend: 0.0.0.0:19531
  Harness web:      127.0.0.1:3080
  Harness proxy:     0.0.0.0:18881 (started inside Harness)
  DSH 工具服务:       0.0.0.0:18883
  frpc tunnel:       forwards Practice and OpenClaw Gateway
"""
import http.server
import json
import os
import pathlib
import re
import shutil
import signal
import subprocess
import threading
import time
import urllib.request
import urllib.parse
import urllib.error
import fcntl

BASE = pathlib.Path('/Users/mac/Documents')
PRACTICE_ROOT = BASE / 'practice' / 'practice-back'
RUNTIME = PRACTICE_ROOT / 'runtime'
LOGS = RUNTIME / 'logs'
LOGS.mkdir(parents=True, exist_ok=True)
API_LOGS = pathlib.Path('/Users/mac/.dsh/api-logs')
API_LOGS.mkdir(parents=True, exist_ok=True)


def tunnel_runtime_lines():
    # 隧道（frpc）没有控制操作日志文件；它的日志就是 frpc 自己的运行日志。
    try:
        raw = (LOGS / 'unified-tunnel.log').read_text(encoding='utf-8', errors='replace')
    except OSError:
        return []
    clean = re.sub(r'\x1b\[[0-9;]*m', '', raw)
    return [line for line in clean.splitlines() if line.strip()]


# 88FRP 面板（https://88frp.com/）：签到与流量额度查询。
PANEL_BASE = 'https://api.88frp.com/api'
PANEL_ACCOUNT_FILE = pathlib.Path('/Users/mac/Documents/Secrets/secrets/88frp-account.json')
PANEL_AUTH = {'token': None}
# 面板没有"是否已签到"的查询接口（官方网页靠浏览器本地存储），把当天签到结果落盘记忆。
CHECKIN_STATE_FILE = pathlib.Path('/Users/mac/.dsh/88frp-checkin-state.json')
TMP_DIR = pathlib.Path('/Users/mac/Documents/tmp')
TMP_MAX_AGE_DAYS = 7


def panel_account():
    try:
        data = json.loads(PANEL_ACCOUNT_FILE.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None, None
    return data.get('username'), data.get('password')


def panel_login():
    username, password = panel_account()
    if not username or not password:
        return None, '88FRP 面板账号未配置'
    body = json.dumps({'username': username, 'password': password}).encode()
    req = urllib.request.Request(PANEL_BASE + '/auth/login', data=body, method='POST',
                                 headers={'Content-Type': 'application/json', 'Accept': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            payload = json.loads(resp.read().decode())
        token = (payload.get('data') or {}).get('token')
        if not token:
            return None, '面板登录响应缺少 token'
        PANEL_AUTH['token'] = token
        return token, None
    except Exception as exc:
        return None, f'面板登录失败：{exc}'


def panel_call(path, method='GET'):
    token = PANEL_AUTH.get('token') or panel_login()[0]
    if not token:
        return None, '88FRP 面板账号未配置'
    for attempt in (0, 1):
        req = urllib.request.Request(PANEL_BASE + path, method=method,
                                     headers={'Authorization': f'Bearer {token}', 'Accept': 'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return json.loads(resp.read().decode()), None
        except urllib.error.HTTPError as exc:
            if exc.code == 401 and attempt == 0:
                PANEL_AUTH['token'] = None
                token = panel_login()[0]
                if not token:
                    return None, '面板登录失败'
                continue
            # 面板对重复签到等场景会回 4xx，但响应体仍是正常 JSON（如"今日已签到"），
            # 读出来按正常响应返回，由调用方按 success/message 判断语义。
            try:
                return json.loads(exc.read().decode()), None
            except Exception:
                return None, f'面板请求失败：HTTP {exc.code}'
        except Exception as exc:
            return None, f'面板请求失败：{exc}'
    return None, '面板请求失败'


def tunnel_quota():
    if not all(panel_account()):
        return {'ok': False, 'configured': False, 'error': '88FRP 面板账号未配置'}
    sub_payload, err = panel_call('/subscriptions/mine')
    if err:
        return {'ok': False, 'configured': True, 'error': err}
    subs = (sub_payload or {}).get('data')
    if isinstance(subs, dict):
        subs = [subs]
    sub = (subs or [{}])[0]
    # 套餐是永久的：traffic_limit_gb 是套餐给的总量，无月度重置；签到送的进赠送余额。
    user_payload, _ = panel_call('/users/mine')
    right = (((user_payload or {}).get('data') or {}).get('valueAddedRight')) or {}
    last_sign_in = str(right.get('lastSignInTime') or '')
    # lastSignInTime 是北京时间的裸时间却带 Z 后缀，取日期段与本地当天比对即可。
    signed_today = last_sign_in[:10] == time.strftime('%Y-%m-%d')
    if not signed_today:
        try:
            state = json.loads(CHECKIN_STATE_FILE.read_text(encoding='utf-8'))
            signed_today = state.get('date') == time.strftime('%Y-%m-%d')
        except (OSError, ValueError):
            pass
    try:
        gift = float(right.get('giftTraffic') or 0)
    except (TypeError, ValueError):
        gift = 0.0
    return {'ok': True, 'configured': True, 'signedInToday': signed_today,
            'giftTrafficGb': gift, 'subscription': sub}


def tunnel_checkin():
    if not all(panel_account()):
        return {'ok': False, 'configured': False, 'error': '88FRP 面板账号未配置'}
    payload, err = panel_call('/domain/value-added-rights/signIn', method='POST')
    if err:
        return {'ok': False, 'configured': True, 'error': err}
    data = payload if isinstance(payload, dict) else {}
    message = str(data.get('message') or data.get('msg') or '')
    if message.lower() == 'success':
        message = '签到成功'
    signed = data.get('success') is True or '已签到' in message
    if signed:
        try:
            CHECKIN_STATE_FILE.write_text(json.dumps({'date': time.strftime('%Y-%m-%d'),
                                                      'at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}),
                                          encoding='utf-8')
        except OSError:
            pass
    return {'ok': True, 'configured': True, 'signed': signed, 'message': message or '签到完成', 'raw': data}


CONTROL_HOST = '0.0.0.0'
CONTROL_PORT = 8888
HARNESS_SCRIPT = pathlib.Path('/Users/mac/.dsh/deepseek-daemon.sh')
FRPC_CONFIG = pathlib.Path('/Users/mac/.openclaw/service-env/frpc-mac.toml')
# Harness 本体由 3080 提供，局域网客户端必须走 dsh-bridge 的 3082 代理；
# 3080 只绑定 127.0.0.1，不能直接下发给 Android 壳。
HARNESS_LAN_PORT = int(os.environ.get('HARNESS_LAN_PORT', '3082'))
HARNESS_TUNNEL_HOST = os.environ.get('HARNESS_TUNNEL_HOST', '8.137.213.214')
# Harness FRP 公网入口：服务端已分配 10585，对应本机 3082。
HARNESS_TUNNEL_PORT = int(os.environ.get('HARNESS_TUNNEL_PORT', '10585'))

TOOL_SERVICE_SCRIPT = pathlib.Path('/Users/mac/Documents/dsh/tool-service-start.sh')

COMMANDS = {
    'practice': ['/usr/bin/python3', str(PRACTICE_ROOT / 'runtime' / 'practice_backend.py')],
    'harness': ['/bin/sh', str(HARNESS_SCRIPT)],
    'practice-front': ['/bin/true'],
    'tool-service': ['/bin/sh', str(TOOL_SERVICE_SCRIPT)],
    'tunnel': ['/opt/homebrew/bin/frpc', '-c', str(FRPC_CONFIG)],
}
# 这四项是管理器的稳定服务槽位：即使进程停止或尚未监听，也必须返回。
FIXED_SERVICES = {
    # Practice 前后端目前由同一个 HTTP 进程提供，但在管理器中分别展示各自入口状态。
    'practice-front': {'name': 'Practice 前端', 'port': 19531, 'process': 'python3', 'health_path': '/'},
    'practice': {'name': 'Practice 后端', 'port': 19531, 'process': 'python3', 'health_path': '/api/v1/health'},
    'harness': {'name': 'Harness 本体', 'port': 3080, 'process': 'node', 'health_path': '/'},
    'tool-service': {'name': 'Harness 工具服务', 'port': 18883, 'process': 'node', 'health_path': '/health'},
    'tunnel': {'name': '隧道', 'port': HARNESS_TUNNEL_PORT, 'process': 'frpc', 'health_path': '/', 'health_url': f'http://{HARNESS_TUNNEL_HOST}:{HARNESS_TUNNEL_PORT}/', 'listener_only': True},
}
PROCS = {}
STOPPING = False
LOCK = threading.Lock()
INSTANCE_LOCK_PATH = pathlib.Path('/Users/mac/.dsh/unified-daemon.lock')
INSTANCE_LOCK_FILE = None
DEVICE_ALLOWLIST_PATH = pathlib.Path('/Users/mac/.dsh/practice-device-allowlist')


class ExistingProcess:
    """对启动前已经存在的同类进程提供最小的 Popen 兼容接口。"""
    def __init__(self, pid):
        self.pid = int(pid)

    def poll(self):
        try:
            os.kill(self.pid, 0)
        except ProcessLookupError:
            return 1
        except PermissionError:
            return None
        return None

    def wait(self, timeout=None):
        deadline = time.time() + (timeout or 0)
        while self.poll() is None:
            if timeout is not None and time.time() >= deadline:
                raise subprocess.TimeoutExpired('existing process', timeout)
            time.sleep(0.1)
        return 0


def existing_pid(name):
    """按该服务的权威监听端口认领已存在实例，避免状态与真实服务脱节。"""
    meta = FIXED_SERVICES.get(name)
    if not meta:
        return None
    try:
        result = subprocess.run(
            ['/usr/sbin/lsof', '-nP', '-t', f"-iTCP:{meta['port']}", '-sTCP:LISTEN'],
            capture_output=True, text=True, timeout=2, check=False,
        )
        for line in result.stdout.splitlines():
            if line.strip().isdigit():
                return int(line.strip())
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


# 健康探测短缓存：/status 被频繁查询时（App 开页、Web 刷新）每个端点在 TTL 内
# 只真实探测一次，避免把服务日志刷满 /health 行。看板对状态延迟不敏感，15s 足够。
HEALTH_TTL = 15
HEALTH_CACHE = {}


def healthy(url):
    now = time.monotonic()
    with LOCK:
        cached = HEALTH_CACHE.get(url)
        if cached and now - cached[0] < HEALTH_TTL:
            return cached[1]
    ok = False
    try:
        with urllib.request.urlopen(url, timeout=1.5) as r:
            ok = 200 <= r.status < 300
    except Exception:
        ok = False
    with LOCK:
        HEALTH_CACHE[url] = (now, ok)
    return ok


def spawn(name):
    if PROCS.get(name) and PROCS[name].poll() is None:
        return
    # LaunchAgent/手动启动切换期间，旧进程可能仍在运行但不再登记在本进程内。
    # 先认领它；只有确认不存在时才真正启动新实例。
    pid = existing_pid(name)
    if pid:
        PROCS[name] = ExistingProcess(pid)
        return
    out = open(LOGS / f'unified-{name}.log', 'ab', buffering=0)
    env = dict(os.environ)
    env['PYTHONUNBUFFERED'] = '1'
    if name == 'practice':
        # Practice 使用统一控制器登记的业务端口，状态接口对外提供真实入口。
        env['PRACTICE_BACKEND_ADDRESS'] = '0.0.0.0:19531'
        # 关闭 Android ID 校验；公网入口由 FRP 暴露时不再要求 X-Android-ID。
        env['PRACTICE_REQUIRE_DEVICE_AUTH'] = '0'
        env['PRACTICE_PUBLIC_DEVICE_IDS'] = ''
    proc = subprocess.Popen(COMMANDS[name], cwd=str(PRACTICE_ROOT if name == 'practice' else BASE / 'dsh'), env=env,
                            stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                            start_new_session=True)
    PROCS[name] = proc


def stop_proc(name):
    proc = PROCS.get(name)
    if not proc or proc.poll() is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=8)
    except Exception:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except Exception:
            pass


def discover_listeners():
    """读取真实监听端口，并将临时开发工具端口单独归类。"""
    services, temporary = {}, {}
    # 管理界面只展示常用业务入口；Practice 由统一控制器登记。
    known_names = {19531: 'Practice', 3082: 'Harness 局域网代理', 3080: 'Harness 本体', 18883: 'Harness 工具服务'}
    try:
        result = subprocess.run(
            ['/usr/sbin/lsof', '-nP', '-iTCP', '-sTCP:LISTEN'],
            capture_output=True, text=True, timeout=2, check=False,
        )
        for line in result.stdout.splitlines()[1:]:
            fields = line.split()
            if len(fields) < 10:
                continue
            command, pid = fields[0], fields[1]
            endpoint = fields[-2] if fields[-1] == '(LISTEN)' else fields[-1]
            if ':' not in endpoint:
                continue
            raw_port = endpoint.rsplit(':', 1)[-1].rstrip(')')
            if not raw_port.isdigit() or int(raw_port) == CONTROL_PORT:
                continue
            port = int(raw_port)
            key = f'{command.lower()}-{port}'
            if port in known_names:
                category, lifecycle = '项目服务', '常驻'
            elif command == 'java':
                category, lifecycle = '开发工具', '可关闭'
            elif command == 'adb':
                category, lifecycle = '开发工具', '按需常驻'
            elif command in ('rapportd', 'ControlCe'):
                category, lifecycle = '系统服务', '系统常驻'
            elif command in ('clash-ver', 'verge-mih'):
                category, lifecycle = '第三方代理', '按需常驻'
            else:
                category, lifecycle = '其他', '未知'
            item = {'id': key, 'name': known_names.get(port, f'{command} 服务'),
                    'port': port, 'pid': int(pid) if pid.isdigit() else None,
                    'process': command, 'healthy': True, 'discovered': True,
                    'category': category, 'lifecycle': lifecycle}
            (services if port in known_names else temporary)[key] = item
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    return services, temporary


def lan_address():
    try:
        result = subprocess.run(['/sbin/ifconfig'], capture_output=True, text=True, timeout=2, check=False)
        for line in result.stdout.splitlines():
            line = line.strip()
            if line.startswith('inet ') and not line.startswith('inet 127.') and '169.254.' not in line:
                return line.split()[1]
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


def gateway_discovery():
    host = lan_address()
    lan_url = f'http://{host}:{HARNESS_LAN_PORT}/' if host else None
    tunnel_url = f'http://{HARNESS_TUNNEL_HOST}:{HARNESS_TUNNEL_PORT}/' if HARNESS_TUNNEL_PORT else None
    lan_healthy = bool(lan_url and healthy(lan_url))
    tunnel_healthy = bool(tunnel_url and healthy(tunnel_url))
    return {
        'schema': 'dsh.discovery.v1',
        'instanceId': f'{os.uname().nodename}:{os.getuid()}',
        'generatedAt': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        'ttlSec': 30,
        'services': {
            'harness-gateway': {
                'state': 'running' if lan_healthy or tunnel_healthy else 'unreachable',
                'routes': ([{'name': 'lan', 'baseUrl': lan_url, 'transport': 'lan', 'priority': 10, 'healthy': lan_healthy}] if lan_url else []) + ([
                    {'name': 'frp', 'baseUrl': tunnel_url, 'transport': 'frp', 'priority': 20, 'healthy': tunnel_healthy}
                ] if tunnel_url else []),
            }
        }
    }


def snapshot():
    discovered, _temporary = discover_listeners()
    discovered_by_port = {item.get('port'): item for item in discovered.values()}
    # 固定服务槽位的状态必须以真实监听端口/健康探针为准，而不是只看本守护进程是否持有 Popen。
    services = {}
    for service_id, meta in FIXED_SERVICES.items():
        proc = PROCS.get(service_id) or (PROCS.get('practice') if service_id == 'practice-front' else None)
        port = meta['port']
        endpoint = meta.get('health_url', f"http://127.0.0.1:{port}{meta.get('health_path', '/')}")
        discovered_item = discovered_by_port.get(port)
        is_listening = discovered_item is not None
        process_running = bool(proc and proc.poll() is None)
        # FRP 的 remotePort 只存在于远端 frps，本机不会监听 10585；隧道健康以
        # frpc 进程存活为主，避免把正常运行的公网代理误判为故障。
        is_healthy = process_running if meta.get('listener_only') else healthy(endpoint)
        running = process_running or is_listening or is_healthy
        services[service_id] = {
            'id': service_id, 'name': meta['name'], 'port': port,
            'pid': proc.pid if proc and (proc.poll() is None) else (discovered_item.get('pid') if discovered_item else None), 'process': meta['process'],
            'healthy': is_healthy,
            'running': running, 'discovered': is_listening,
            'category': '项目服务', 'lifecycle': '常驻',
        }
    return {
        'ok': True,
        'control': {'host': CONTROL_HOST, 'port': CONTROL_PORT, 'pid': os.getpid()},
        'services': services,
        'temporary_services': _temporary,
    }


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_):
        return
    def record_api_call(self):
        # 8888 是控制面，不属于任何业务服务；控制面请求不写入服务日志。
        return
    def record_service_control(self, service_id, operation):
        meta = FIXED_SERVICES.get(service_id)
        if not meta:
            return
        try:
            with (API_LOGS / f"{meta['port']}.log").open('a', encoding='utf-8') as handle:
                handle.write(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} :{meta['port']} {self.command} /api/v1/services/{service_id}/{operation}\n")
        except OSError:
            pass
    def send_json(self, data, code=200):
        raw = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(raw)))
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(raw)
    def do_GET(self):
        self.record_api_call()
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path in ('/.well-known/dsh.json', '/api/v1/discovery'):
            service = urllib.parse.parse_qs(parsed.query).get('service', ['harness'])[0].lower()
            if service not in ('harness', 'practice'):
                self.send_json({'ok': False, 'error': 'unsupported-service', 'service': service}, 400)
                return
            if service == 'practice':
                host = lan_address()
                port = 19531
                healthy_practice = healthy(f'http://127.0.0.1:{port}/api/v1/health')
                routes = []
                if host:
                    routes.append({'name': 'lan', 'baseUrl': f'http://{host}:{port}', 'transport': 'lan', 'priority': 10, 'healthy': healthy_practice})
                # 公网入口实际由 frpc 的 13981 → 19531 提供；健康状态不能复用本机健康结果。
                tunnel_healthy = healthy('http://8.137.213.214:13981/api/v1/health')
                routes.append({'name': 'frp', 'baseUrl': 'http://8.137.213.214:13981', 'transport': 'frp', 'priority': 20, 'healthy': tunnel_healthy})
                self.send_json({'schema': 'dsh.discovery.v1', 'service': 'practice', 'routes': routes, 'port': port})
            else:
                self.send_json(gateway_discovery())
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
            if port and port.isdigit() and int(port) in {meta['port'] for meta in FIXED_SERVICES.values()}:
                try:
                    # 隧道（10585）读 frpc 运行日志；其余服务读控制操作日志。
                    if int(port) == HARNESS_TUNNEL_PORT:
                        all_lines = tunnel_runtime_lines()
                    else:
                        all_lines = (API_LOGS / f'{int(port)}.log').read_text(encoding='utf-8').splitlines()
                    total = len(all_lines)
                    try:
                        before = int(params.get('before', [str(total)])[0])
                    except (TypeError, ValueError):
                        before = total
                    before = max(0, min(total, before))
                    start = max(0, before - limit)
                    lines = all_lines[start:before]
                except OSError:
                    pass
            else:
                before = 0
                start = 0
            self.send_json({'ok': True, 'port': int(port) if port and port.isdigit() else None,
                            'lines': lines, 'total': total, 'before': before,
                            'nextBefore': start if start > 0 else None,
                            'hasEarlier': start > 0})
        elif parsed.path in ('/api/v1/tunnel/quota',):
            self.send_json(tunnel_quota())
        elif parsed.path in ('/', '/health', '/status', '/api/status'):
            self.send_json(snapshot())
        else:
            self.send_json({'ok': False, 'error': 'not-found'}, 404)
    def do_POST(self):
        self.record_api_call()
        if self.path.rstrip('/') in ('/api/v1/tunnel/checkin',):
            self.send_json(tunnel_checkin())
            return
        if self.path in ('/restart', '/api/restart'):
            for n in ('tunnel', 'tool-service', 'harness', 'practice'):
                stop_proc(n)
            time.sleep(1)
            for n in ('practice', 'harness', 'tool-service', 'tunnel'):
                spawn(n)
            self.send_json(snapshot())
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
        managed = {
            'practice-front': 'practice', 'practice': 'practice', 'python3-19531': 'practice',
            'harness': 'harness', 'harness-core': 'harness', 'node-3080': 'harness', 'node-3082': 'harness',
            'tool-service': 'tool-service', 'node-18883': 'tool-service',
            'tunnel': 'tunnel',
        }
        if item_id is not None and item_id in managed:
            target = managed[item_id]
            if operation not in ('start', 'stop', 'restart'):
                self.send_json({'ok': False, 'error': 'unsupported-operation', 'operation': operation}, 400)
                return
            if operation in ('stop', 'restart'):
                self.record_service_control(target, operation)
                stop_proc(target)
            if operation == 'restart':
                time.sleep(1)
            if operation in ('start', 'restart'):
                spawn(target)
            self.send_json({'ok': True, 'id': item_id, 'target': target, 'operation': operation, 'services': snapshot()})
            return
        if item_id is not None:
            self.send_json({'ok': False, 'error': 'service-not-found', 'id': item_id}, 404)
            return
        self.send_json({'ok': False, 'error': 'not-found'}, 404)


def monitor():
    while not STOPPING:
        with LOCK:
            for n in ('practice', 'harness', 'tool-service', 'tunnel'):
                if not PROCS.get(n) or PROCS[n].poll() is not None:
                    spawn(n)
        time.sleep(3)


def checkin_loop():
    # 88FRP 每日自动签到：每天本地 0 点后触发；守护程序中途重启时若当天还没签，
    # 启动即补签（面板对重复签到返回"今日已签到"，不会重复领奖）。失败 10 分钟后重试。
    while not STOPPING:
        try:
            today = time.strftime('%Y-%m-%d')
            state_date = ''
            try:
                state_date = json.loads(CHECKIN_STATE_FILE.read_text(encoding='utf-8')).get('date', '')
            except (OSError, ValueError):
                pass
            if state_date == today:
                now = time.localtime()
                day_left = 86400 - (now.tm_hour * 3600 + now.tm_min * 60 + now.tm_sec)
                time.sleep(day_left + 60)
                continue
            result = tunnel_checkin()
            print(f"88FRP 自动签到：{result.get('message') or result.get('error')}", flush=True)
            if result.get('signed'):
                continue
            # 未配置账号时 1 小时后再看，其他失败 10 分钟重试。
            time.sleep(3600 if result.get('configured') is False else 600)
        except Exception as exc:
            print(f"88FRP 自动签到异常：{exc}", flush=True)
            time.sleep(600)


def cleanup_tmp_once():
    # 只清理无归属的兜底目录 ~/Documents/tmp（删除超过 7 天的条目）；
    # 项目内的 tmp/ 由各任务按约定自行清理，守护程序不碰。
    if not TMP_DIR.is_dir():
        return
    cutoff = time.time() - TMP_MAX_AGE_DAYS * 86400
    removed = []
    for entry in TMP_DIR.iterdir():
        try:
            if entry.stat().st_mtime < cutoff:
                if entry.is_dir() and not entry.is_symlink():
                    shutil.rmtree(entry)
                else:
                    entry.unlink()
                removed.append(entry.name)
        except OSError:
            pass
    if removed:
        preview = ', '.join(removed[:5]) + ('…' if len(removed) > 5 else '')
        print(f"临时目录清理：删除 {len(removed)} 项（>{TMP_MAX_AGE_DAYS} 天）：{preview}", flush=True)


def cleanup_loop():
    # 每天 0 点过后清理一次 ~/Documents/tmp；启动时先跑一遍。
    while not STOPPING:
        try:
            cleanup_tmp_once()
        except Exception as exc:
            print(f"临时目录清理异常：{exc}", flush=True)
        now = time.localtime()
        day_left = 86400 - (now.tm_hour * 3600 + now.tm_min * 60 + now.tm_sec)
        time.sleep(day_left + 60)


def shutdown(*_):
    global STOPPING
    STOPPING = True
    for n in ('tunnel', 'tool-service', 'harness', 'practice'):
        stop_proc(n)


def acquire_instance_lock():
    global INSTANCE_LOCK_FILE
    INSTANCE_LOCK_FILE = open(INSTANCE_LOCK_PATH, 'a+')
    try:
        fcntl.flock(INSTANCE_LOCK_FILE.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print('unified supervisor already running; exiting', flush=True)
        raise SystemExit(0)
    INSTANCE_LOCK_FILE.seek(0)
    INSTANCE_LOCK_FILE.truncate()
    INSTANCE_LOCK_FILE.write(str(os.getpid()))
    INSTANCE_LOCK_FILE.flush()


def main():
    acquire_instance_lock()
    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    for n in ('practice', 'harness', 'tool-service', 'tunnel'):
        spawn(n)
    # Practice 前端由同一 HTTP 服务托管，不重复启动第二个进程。
    threading.Thread(target=monitor, daemon=True).start()
    threading.Thread(target=checkin_loop, daemon=True).start()
    threading.Thread(target=cleanup_loop, daemon=True).start()
    server = http.server.ThreadingHTTPServer((CONTROL_HOST, CONTROL_PORT), Handler)
    server.daemon_threads = True
    print(f'unified supervisor {CONTROL_HOST}:{CONTROL_PORT} pid={os.getpid()}', flush=True)
    try:
        server.serve_forever()
    finally:
        server.server_close()
        shutdown()

if __name__ == '__main__':
    main()
