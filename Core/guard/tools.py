"""工具面（8888 单监听内的 /v1/* 路由，仅本机回环可调）：guard 的工具面，
由原 tool-service.js 合并进守护进程，2026-09-06 起与管理面共用 8888 端口（单监听双面）。

行为契约与它取代的旧 Node 转发桥保持一致（旧桥已删除）：
- Envelope schemaVersion '1.1'：ok/requestId/operation/service/fetchedAt/data/warnings/error，
  成功时 payload 平铺进顶层；错误时不平铺、operation 为 "METHOD /path"。
- 成功 HTTP 200；错误码/消息/状态码逐条对齐；X-Request-Id 回传。
- 安全边界从"端口隔离"改为"路由+来源闸门"：/v1/* 只允许本机回环来源调用，
  局域网/公网来源访问 /v1/* 一律 403；长任务（构建/更新/行情）都在请求线程内 spawn+超时，
  不阻塞监督循环。
"""
import http.server
import hashlib
import json
import os
import pathlib
import re
import secrets
import shutil
import socket
import subprocess
import threading
import time
import urllib.parse

from . import (api_doc_md, api_usage, archive, components, config, control, diagrams, documents, dreams,
               exam_import, files,
               platform as host, search_all,
               log, memory, opencode_sessions, schedule, skill_store, util, websearch,
               wireless_adb)
from .services import (announcements as announcement_service, bili as bili_service,
                       chain as chain_service,
                       decision as decision_service, etf_flows as etf_service,
                       financials as financial_service, index_quote as index_service,
                       intraday as intraday_service, lowxi as lowxi_service,
                       quotes as quotes_service, sentiment as sentiment_service)

SCHEMA_VERSION = '1.1'
SERVICE_ID = config.GATEWAY_NAME  # Envelope 身份字段：guard（schema const 同步，插件不校验）
SERVICE_VERSION = config.GATEWAY_VERSION  # 与守护共用同一版本号（统一身份）
STARTED_AT = time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime()) + 'Z'
STOCK_SCRIPTS = config.MARKET_SCRIPTS  # 行情抓取脚本随实现同项目（scripts/market）
MAX_BODY = 1024 * 1024
VAULT_FILE = config.VAULT_FILE  # 配置存档（模型/隧道重要信息）落盘文件；测试用 GUARD_VAULT_FILE 覆写
NOTE_MAX = 4000
SOURCE_MAX = 200

def _device_aliases():
    """友好名 → adb 传输名/物理序列号。设备列表本就动态探测，这里只是别名表；
    真机标识不写死：默认值仅为本机便利，可用 GUARD_DEVICE_ALIASES='alias=transport,...' 覆盖或追加。
    tablet/phone 按物理序列号匹配（mDNS 传输名端口漂移时仍能按序列号找回）。"""
    out = {'tablet': 'c43806ba', 'phone': '7PZHLB6DQKXWYDJN',
           'lbzz': 'adb-7PZHLB6DQKXWYDJN-mnJNt3._adb-tls-connect._tcp'}
    for pair in os.environ.get('GUARD_DEVICE_ALIASES', '').split(','):
        if '=' in pair:
            key, value = pair.split('=', 1)
            if key.strip() and value.strip():
                out[key.strip()] = value.strip()
    return out


DEVICE_ALIASES = _device_aliases()


def _gradle_wrapper(root):
    """工程自带的 Gradle wrapper：Windows 是 gradlew.bat，POSIX 是 gradlew（同一份 wrapper）。"""
    return str(pathlib.Path(root) / ('gradlew.bat' if os.name == 'nt' else 'gradlew'))


PROJECTS = {
    'practice': {'name': 'Practice 壳',
                 'root': str(config.AI_ROOT / 'Project' / 'practice'),
                 'script': 'shell/tools/build-macos-install.sh', 'apk': 'shell/PracticeShell.apk',
                 'packageName': 'com.practice.exam'},
    'service-manager': {'name': '守护 服务管理器',
                        'root': str(config.AI_ROOT / 'Project' / 'fangcun' / 'android'),
                        'script': 'build-install-debug.sh',
                        'apk': 'app/build/outputs/apk/debug/app-debug.apk',
                        'packageName': 'com.lbzz.servicemanager'},
    'music': {'name': '音乐（洛雪音源播放器）',
              'root': str(config.AI_ROOT / 'Project' / 'music'),
              'apk': 'app/build/outputs/apk/debug/app-debug.apk',
              'build': [config.GRADLE_BIN, ':app:assembleDebug', '--console=plain'],
              'packageName': 'com.lbzz.music'},
    # AI资产是独立 App（原组件库/开发文档）：接口文档＋Document 规范＋组件样品，
    # 和主 App 同一个工程、同一个 :gallery:components，各装各的
    'component-library': {'name': 'AI资产',
                          'root': str(config.AI_ROOT / 'Project' / 'fangcun' / 'android'),
                          'apk': 'gallery/build/outputs/apk/debug/gallery-debug.apk',
                          # 走本工程自己的 wrapper：版本与主 App 构建保持一致，不用系统 gradle
                          'build': [_gradle_wrapper(config.AI_ROOT / 'Project' / 'fangcun' / 'android'),
                                    ':gallery:assembleDebug', '--console=plain'],
                          'packageName': 'com.lbzz.componentlibrary'},
    # 浏览器也是独立 App（2026-11-17 用户定）：浏览页从方寸整体搬出，同一工程、同一个 :gallery:components
    'browser': {'name': '浏览器',
                'root': str(config.AI_ROOT / 'Project' / 'fangcun' / 'android'),
                'apk': 'browser/build/outputs/apk/debug/browser-debug.apk',
                'build': [_gradle_wrapper(config.AI_ROOT / 'Project' / 'fangcun' / 'android'),
                          ':browser:assembleDebug', '--console=plain'],
                'packageName': 'com.lbzz.browser'},
}


class ToolError(Exception):
    def __init__(self, code, message, status=400, retryable=False, details=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.retryable = retryable
        self.details = details


def _base36(n):
    digits = '0123456789abcdefghijklmnopqrstuvwxyz'
    out = ''
    while n:
        n, r = divmod(n, 36)
        out = digits[r] + out
    return out or '0'


def new_request_id():
    return f"guard-{_base36(int(time.time() * 1000))}-{secrets.token_hex(4)}"


def request_id(headers):
    supplied = headers.get('X-Request-Id')
    if supplied is not None:
        if len(supplied) < 1 or len(supplied) > 200:
            raise ToolError('INVALID_REQUEST_ID', 'X-Request-Id 长度必须在 1..200')
        return supplied
    return new_request_id()


def now_iso():
    return time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime()) + f'.{int(time.time() * 1000) % 1000:03d}Z'


# Envelope 自有键一律不被 payload 平铺覆盖：data/operation 曾漏列，
# GET /v1/secret/{cat} 这类 payload 自带 data 键的接口会把 envelope.data 顶掉。
ENVELOPE_RESERVED = ('schemaVersion', 'ok', 'requestId', 'service', 'fetchedAt', 'error',
                     'warnings', 'data', 'operation')


def envelope(operation, rid, payload, warnings=None):
    base = {'schemaVersion': SCHEMA_VERSION, 'ok': True, 'requestId': rid, 'operation': operation,
            'service': SERVICE_ID, 'fetchedAt': now_iso(), 'data': payload,
            'warnings': warnings or [], 'error': None}
    if isinstance(payload, dict) and not isinstance(payload, list):
        # 平铺只为方便取数；保留键归 Envelope 所有。行情脚本自带 schemaVersion '2.0' 与本地时区
        # fetchedAt，若允许覆盖，契约承诺的 const '1.1' 与 UTC 口径当场失效（原值仍在 data 里可取）。
        base.update({k: v for k, v in payload.items() if k not in ENVELOPE_RESERVED})
    return base


def fail(operation, rid, error):
    if not isinstance(error, ToolError):
        error = ToolError(getattr(error, 'code', None) or 'INTERNAL_ERROR',
                          str(error) or error.__class__.__name__,
                          getattr(error, 'status', 500) or 500,
                          getattr(error, 'retryable', False) is True,
                          getattr(error, 'details', None))
    body = {'schemaVersion': SCHEMA_VERSION, 'ok': False, 'requestId': rid, 'operation': operation,
            'service': SERVICE_ID, 'fetchedAt': now_iso(), 'data': None, 'warnings': [],
            'error': {'code': error.code, 'message': error.message, 'retryable': error.retryable}}
    if error.details is not None:
        body['error']['details'] = error.details
    return body


# ---- 参数校验（错误码与旧实现一致） ----

def bool_param(query, name, fallback=False):
    raw = query.get(name, [None])[0]
    if raw is None:
        return fallback
    if raw not in ('true', 'false'):
        raise ToolError('INVALID_BOOLEAN', f'{name} 必须是 true 或 false')
    return raw == 'true'


def flag_param(query, name, fallback=False):
    """宽松布尔：桥注入精简档用 lean=1，模型手写 true/1/yes 都认。"""
    raw = str((query.get(name) or [''])[0] or '').strip().lower()
    if not raw:
        return fallback
    return raw in ('1', 'true', 'yes', 'on')


def bool_body(body, name, fallback=False):
    """JSON 请求体里的布尔值：接受真布尔，也认 'true'/'false' 字符串，其余一律报错。

    历史坑：参数被当字符串转发时，'true' 到了 `is True` 判断上会静默变 False
    （git.sync 的 apply=true 只盘点不提交）。这里把字符串形式一起认掉，
    语义不再依赖"刚好传了真布尔"这种巧合。
    """
    raw = body.get(name)
    if raw is None:
        return fallback
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str) and raw.strip().lower() in ('true', 'false'):
        return raw.strip().lower() == 'true'
    raise ToolError('INVALID_BOOLEAN', f'{name} 必须是布尔值 true/false')


def int_param(query, name, fallback, low, high):
    raw = query.get(name, [None])[0]
    if raw is None or raw == '':
        return fallback
    if not re.fullmatch(r'\d+', raw):
        raise ToolError('INVALID_INTEGER', f'{name} 必须是整数')
    n = int(raw)
    if n < low or n > high:
        raise ToolError('OUT_OF_RANGE', f'{name} 必须在 {low}..{high} 范围内')
    return n


def safe_part(value, label):
    if not isinstance(value, str) or not re.fullmatch(r'[a-z0-9][a-z0-9-]*', value):
        raise ToolError('INVALID_ARGUMENT', f'{label}格式无效')
    return value


# ---- 子进程执行 ----

def run(command, args, cwd, env=None, timeout_ms=120000, input_text=None):
    merged = dict(os.environ)
    merged.setdefault('JAVA_HOME', config.JAVA_HOME_DEFAULT)
    merged.setdefault('ANDROID_HOME', config.ANDROID_HOME_DEFAULT)
    merged['PATH'] = ':'.join([merged.get('PATH', ''), *config.BIN_PATH_DIRS])
    if env:
        merged.update(env)
    stdout, stderr, timed_out = '', '', False
    try:
        proc = subprocess.Popen([command, *args], cwd=str(cwd), env=merged,
                                stdin=subprocess.PIPE if input_text is not None else subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors='replace')
    except OSError as exc:
        return {'ok': False, 'exitCode': None, 'signal': None, 'stdout': '', 'stderr': str(exc),
                'timedOut': False}
    try:
        stdout, stderr = proc.communicate(input=input_text, timeout=timeout_ms / 1000)
    except subprocess.TimeoutExpired:
        timed_out = True
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
        try:
            stdout, stderr = proc.communicate(timeout=1)
        except Exception:
            pass
    return {'ok': proc.returncode == 0 and not timed_out, 'exitCode': proc.returncode,
            'signal': None, 'stdout': stdout or '', 'stderr': stderr or '', 'timedOut': timed_out}


def _normalize_numbers(value):
    """对齐旧 Node 实现的 JSON 序列化：JS Number 对整数值不输出小数点。

    上游脚本可能输出 1305.0，旧实现经 JSON.parse/stringify 后变成 1305；
    这里把整数浮点转回 int，保证新旧实现的响应字节级一致。
    """
    if isinstance(value, dict):
        return {k: _normalize_numbers(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_normalize_numbers(v) for v in value]
    if isinstance(value, float) and value.is_integer() and abs(value) < 2 ** 53:
        return int(value)
    return value


def run_json_command(script, args, operation, timeout_ms=30000):
    result = run(config.PYTHON_BIN, [str(STOCK_SCRIPTS / script), *args], STOCK_SCRIPTS, {},
                 timeout_ms)
    if result['timedOut']:
        raise ToolError('UPSTREAM_TIMEOUT', f'{operation} 上游执行超时', 504, True)
    if not result['stdout'].strip():
        raise ToolError('UPSTREAM_EMPTY', result['stderr'] or f'{operation} 未返回数据', 502, True)
    try:
        return _normalize_numbers(json.loads(result['stdout']))
    except ValueError:
        raise ToolError('UPSTREAM_INVALID_JSON', f'{operation} 返回格式无效', 502, True,
                        {'stderr': result['stderr'][:300]})


def run_service(operation, fn, *args, timeout_ms=30000, **kwargs):
    """把服务层函数当本地调用跑，超时按旧子进程口径报 `UPSTREAM_TIMEOUT`。

    2026-11-15：行情脚本全部只剩命令行外壳（逻辑在 `guard/services/`），网关不再为了
    调一个函数而起 Python 子进程——少一次解释器启动、一次模块重载和一次 JSON 往返。
    限时等待在 `util.call_with_timeout`（排班任务共用同一份实现）。
    """
    try:
        payload = util.call_with_timeout(operation, fn, *args, seconds=timeout_ms / 1000,
                                         **kwargs)
    except util.CallTimeout:
        raise ToolError('UPSTREAM_TIMEOUT', f'{operation} 上游执行超时', 504, True) from None
    # 旧路径经过 JSON 序列化，整数值的浮点会被 JS 风格压成整数；这里保持同一整形。
    return _normalize_numbers(payload)


# ---- 行情 ----

def market_quote(query):
    symbol = query.get('symbol', query.get('code', [None]))[0]
    if not symbol or not re.fullmatch(r'(?:sh|sz|bj)?[0-9]{6}', symbol, re.IGNORECASE):
        raise ToolError('INVALID_SYMBOL', 'symbol 必须是 6 位 A 股代码，可带 sh/sz/bj 前缀')
    analysis = bool_param(query, 'analysis', False)
    all_ = bool_param(query, 'all', False)
    intraday = bool_param(query, 'intraday', False)
    kline = int_param(query, 'kline', 60 if analysis else 0, 0, 120)
    # `--all` 在旧外壳里同时打开分时；analysis 走同一条“全量”路径。
    payload = run_service('A股行情', quotes_service.quote, symbol,
                          all_=all_ or analysis,
                          intraday=intraday or all_ or analysis,
                          kline_n=kline)
    if analysis and isinstance(payload, dict):
        payload['analysisRequested'] = True
    return payload


def market_script(script, query):
    symbols = [s.strip() for s in (query.get('symbols', [''])[0] or '').split(',') if s.strip()]
    if script == 'global_quote.py':
        try:
            return run_service('全球指数', index_service.global_indices, symbols)
        except index_service.UnknownInstruments as exc:
            raise ToolError('INVALID_ARGUMENT', '未知标的: ' + ', '.join(exc.keys)) from None
        except Exception as exc:            # noqa: BLE001  与旧脚本一致：失败也回一条可读信封
            return index_service.error_envelope(index_service.GLOBAL_SOURCE, exc)
    if script == 'gold_quote.py':
        try:
            return run_service('上海金', index_service.gold_au9999)
        except Exception as exc:            # noqa: BLE001
            return index_service.error_envelope(index_service.GOLD_SOURCE, f'未取得Au99.99数据: {exc}')
    try:
        return run_service('SOX', index_service.sox)
    except Exception as exc:                # noqa: BLE001
        return index_service.error_envelope(index_service.SOX_SOURCE, exc)


def market_announcement(query):
    symbol = query.get('symbol', query.get('code', [None]))[0]
    if not symbol or not re.fullmatch(r'[0-9]{6}', symbol):
        raise ToolError('INVALID_SYMBOL', 'symbol 必须是 6 位 A 股代码')
    count = int_param(query, 'count', 20, 1, 50)
    since = query.get('since', [None])[0]
    if since and not re.fullmatch(r'\d{4}-\d{2}-\d{2}', since):
        raise ToolError('INVALID_DATE', 'since 必须是 YYYY-MM-DD')
    try:
        return run_service('公告', announcement_service.list_announcements, symbol,
                           count=count, since=since)
    except (announcement_service.AnnouncementNotFound,
            announcement_service.cninfo.CompanyNotFound) as exc:
        return {'error': str(exc)}
    except Exception as exc:                # noqa: BLE001  与旧脚本一致：一行错误信封
        return {'error': f'{type(exc).__name__}: {exc}'}


def market_financial(query):
    """财报三大报表：东财 F10 利润表/资产负债表/现金流量表最近 N 期 + 最新摘要。

    tables 可选子集（income/balance/cashflow），periods 1-12 期（默认 8）；
    衍生比例（毛利率/资产负债率/经营现金流净利比）为纯口径计算，非评价。"""
    symbol = query.get('symbol', query.get('code', [None]))[0]
    if not symbol or not re.fullmatch(r'(?:sh|sz|bj)?[0-9]{6}', symbol, re.IGNORECASE):
        raise ToolError('INVALID_SYMBOL', 'symbol 必须是 6 位 A 股代码，可带 sh/sz/bj 前缀')
    periods = int_param(query, 'periods', 8, 1, 12)
    tables = (query.get('tables', [''])[0] or '').strip()
    table_list = [t.strip() for t in tables.split(',') if t.strip()] if tables \
        else list(financial_service.DEFAULT_TABLES)
    payload = run_service('财报三大报表', financial_service.report, symbol,
                          periods=periods, tables=table_list, timeout_ms=60000)
    if isinstance(payload, dict) and payload.get('ok') is False:
        raise ToolError(payload.get('error') or 'FINANCIAL_FAILED',
                        payload.get('message') or '财报查询失败', 502, True)
    return payload


# ---- Android 构建 / 安装 ----

_ADB_DEVICE_RE = re.compile(r'^(.+?)\s+(device|offline|unauthorized|recovery|sideload|bootloader|downloaded)(?:\s.*)?$')


def _parse_adb_transports(stdout):
    """adb devices 输出里状态为 device（已授权）的传输名；未授权/离线不算可发现。"""
    transports = []
    for line in (stdout or '').splitlines()[1:]:
        line = line.strip()
        if not line or line.startswith('*') or line.startswith('List of'):
            continue
        match = _ADB_DEVICE_RE.match(line)
        if match and match.group(2) == 'device':
            transports.append(match.group(1).strip())
    return transports


_WIRELESS_AUTOCONNECT = None
_WIRELESS_LOCK = threading.Lock()


def _wireless_autoconnect():
    """无线调试自动重连单例：adb server 端口漂移时把 mDNS 上的设备连回来。"""
    global _WIRELESS_AUTOCONNECT
    with _WIRELESS_LOCK:
        if _WIRELESS_AUTOCONNECT is None:
            def runner(args, timeout_ms):
                return run(args[0], args[1:], os.getcwd(), {}, timeout_ms)
            _WIRELESS_AUTOCONNECT = wireless_adb.WirelessAutoconnect(
                runner, config.ADB_BIN, endpoint_path=config.ANDROID_ENDPOINTS_PATH)
        return _WIRELESS_AUTOCONNECT


# adb 设备属性缓存：ro.serialno / ro.product.model 对同一传输是不变量，每次无线往返约
# 200ms；/status 要给 tablet+phone 两卡各枚举一遍设备，不缓存就为同一属性付双倍网络代价
# （实测把 /status 拖慢到 2.5-3s，超过 App 探测 1.8s 读超时→局域网被判连不上）。
# 连接在否 / busy / 发现一律不缓存——adb devices 每次真跑，只缓存"这台设备叫什么、什么型号"。
_ADB_PROP_TTL = 120
_ADB_PROP_CACHE = {}  # (传输, 属性) -> (时间戳, 值)；读失败不写缓存，下次重试


def _adb_prop(transport, prop, timeout_ms=8000):
    """取设备 getprop 属性，按 (传输, 属性) 做 TTL 缓存，消除 /status 的重复无线往返。"""
    key = (transport, prop)
    now = time.time()
    hit = _ADB_PROP_CACHE.get(key)
    if hit and now - hit[0] < _ADB_PROP_TTL:
        return hit[1]
    out = run(config.ADB_BIN, ['-s', transport, 'shell', 'getprop', prop],
              os.getcwd(), {}, timeout_ms)
    value = out['stdout'].strip() if out['ok'] else ''
    if value:
        _ADB_PROP_CACHE[key] = (now, value)
    return value


def _physical_serial(transport):
    """物理序列号：同一台手机的多条传输（IP 直连 / mDNS 名）指向同一个序列号。"""
    return _adb_prop(transport, 'ro.serialno', 10000) or transport  # 读不到兜底，宁多装一次也不漏装


def _device_model(transport):
    """读取当前传输对应的机型；失败只返回空，不把旧地址当成新设备。"""
    return _adb_prop(transport, 'ro.product.model')


def _dynamic_alias_transport(alias, transports, by_serial):
    """按当前在线设备机型解析 phone/tablet，避免依赖会漂移的 mDNS 别名。"""
    expected = config.DEVICE_MODELS.get(alias, '').lower().replace(' ', '')
    if not expected:
        return None
    for serial, transport in by_serial.items():
        model = _device_model(transport).lower().replace(' ', '')
        if model and (model == expected or expected in model or model in expected):
            return transport
    return None


def pair_android_device(args):
    """受控完成无线调试配对并连接；地址只用于本次操作，不写死旧设备别名。"""
    host = args.get('host') or args.get('address')
    pair_port = args.get('pairPort')
    connect_port = args.get('connectPort') or args.get('wirelessPort')
    code = args.get('code') or args.get('pairCode')
    if not all(isinstance(v, (str, int)) for v in (host, pair_port, connect_port, code)):
        raise ToolError('INVALID_ARGUMENT', 'host、pairPort、connectPort、code 均必填')
    host = str(host).strip()
    try:
        pair_port = int(pair_port); connect_port = int(connect_port)
    except (TypeError, ValueError):
        raise ToolError('INVALID_ARGUMENT', '端口必须是整数') from None
    if not re.fullmatch(r'[A-Za-z0-9.:-]+', host) or not (1 <= pair_port <= 65535) or not (1 <= connect_port <= 65535):
        raise ToolError('INVALID_ARGUMENT', '主机地址或端口无效')
    code = str(code).strip()
    if not re.fullmatch(r'\d{6}', code):
        raise ToolError('INVALID_ARGUMENT', '配对码必须是 6 位数字')
    # adb 新版支持把配对码作为位置参数；不用交互式 stdin，避免守护进程 DEVNULL/管道导致 protocol fault。
    pair = run(config.ADB_BIN, ['pair', f'{host}:{pair_port}', code], os.getcwd(), {}, 30000)
    if not pair['ok']:
        raise ToolError('PAIR_FAILED', pair['stderr'] or pair['stdout'] or '无线调试配对失败', 409, True,
                        {'phase': 'pair', 'host': host, 'port': pair_port, 'exitCode': pair['exitCode']})
    connect = run(config.ADB_BIN, ['connect', f'{host}:{connect_port}'], os.getcwd(), {}, 30000)
    if not connect['ok']:
        raise ToolError('CONNECT_FAILED', connect['stderr'] or connect['stdout'] or '无线调试连接失败', 409, True,
                        {'phase': 'connect', 'host': host, 'port': connect_port, 'exitCode': connect['exitCode']})
    devices = connected_devices(None)
    return {'ok': True, 'paired': True, 'connected': True, 'host': host,
            'pairPort': pair_port, 'connectPort': connect_port,
            'output': (pair['stdout'] + connect['stdout']).strip(),
            'devices': devices}


def _tcp_probe(endpoint, timeout=3.0):
    """纯 TCP 探活：把「网络到不了」和「adb 自己失败」区分开（诊断用，不改设备）。"""
    if not endpoint or ':' not in endpoint:
        return {'ok': False, 'error': 'no endpoint'}
    host, _, port = endpoint.rpartition(':')
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return {'ok': True, 'host': host, 'port': int(port)}
    except Exception as exc:
        return {'ok': False, 'host': host, 'port': int(port), 'error': f'{type(exc).__name__}: {exc}'}


def reconnect_wireless_devices(force=True):
    """无线调试自动重连（显式入口）：把 mDNS 上的 _adb-tls-connect 服务 connect 进 adb。

    端口漂移（手机端无线调试重启）时，adb server 守着旧端口，设备就从设备列表里消失；
    这里按 mDNS 广播重新连接。已授权过的设备直接连上；未授权/未配对按 adb 原话回报，不猜。"""
    result = _wireless_autoconnect().autoconnect(force=force)
    listing = run(config.ADB_BIN, ['devices'], os.getcwd(), {}, 15000)
    devices = _parse_adb_transports(listing['stdout']) if listing['ok'] else []
    probe = _tcp_probe(next((r.get('endpoint') for r in result.get('results') or []
                             if r.get('endpoint')), None))
    if not result.get('connected') and probe.get('ok'):
        # 网络通、adb 不通：adb 的报错（No route to host）有误导性，真实原因在手机端
        diagnosis = ('网络可达（TCP 握手成功），adb 的 TLS 握手被 adbd 拒绝：'
                     '多半是手机端弹着「允许调试」确认，或当前 Wi-Fi 尚未配对，需要一次性配对码')
    elif not result.get('connected'):
        diagnosis = (result.get('failed') or [{}])[0].get('reason', '')
    else:
        diagnosis = ''
    return {
        'ok': bool(result.get('connected')) or bool(devices),
        'scanned': result.get('scanned', 0),
        'services': result.get('services', []),
        'connected': result.get('connected', []),
        'failed': result.get('failed', []),
        'results': result.get('results', []),
        'mdnsRaw': result.get('mdnsRaw', ''),
        'adbServerRestarted': bool(result.get('adbServerRestarted')),
        'adbVersion': (run(config.ADB_BIN, ['version'], os.getcwd(), {}, 15000).get('stdout') or '').strip()[:200],
        'tcpProbe': probe,
        'diagnosis': diagnosis,
        'adbDevicesRaw': (listing.get('stdout') or '').strip()[:600] if listing['ok'] else '',
        'needsPairing': bool(result.get('needsPairing')),
        'at': result.get('at'),
        'devices': devices,
        'note': '未授权/未配对时需要手机「使用配对码配对设备」的一次性配对码',
    }


# 无线传输探活结果缓存（transport → (时刻, 端口是否通)）。
# /status 每 8 秒就要判两台设备，逐次现探会把管理面拖慢；15 秒内复用结论——
# 端口真的死了，最多也只会被当成"在线"多 15 秒，比一直挂着假在线强。
_TRANSPORT_ALIVE_TTL = 15.0
_TRANSPORT_ALIVE = {}
_TRANSPORT_ALIVE_LOCK = threading.Lock()


def _wireless_transport_dead(transport):
    """列表里有、端口却已不通的无线传输：True。USB/序列号传输与探测异常一律不算死。"""
    head, _, port = (transport or '').partition(':')
    if not port.isdigit():
        return False
    now = time.time()
    with _TRANSPORT_ALIVE_LOCK:
        hit = _TRANSPORT_ALIVE.get(transport)
        if hit and now - hit[0] < _TRANSPORT_ALIVE_TTL:
            return not hit[1]
    try:
        ok = bool(_wireless_autoconnect().port_probe(head, int(port)))
    except OSError:
        ok = True       # 句柄耗尽不等于端口关闭（与扫描侧同口径）
    except Exception:  # noqa: BLE001 — 探活出问题别把设备判死
        ok = True
    with _TRANSPORT_ALIVE_LOCK:
        _TRANSPORT_ALIVE[transport] = (now, ok)
        if len(_TRANSPORT_ALIVE) > 32:      # 端口每轮都可能换，别把缓存养成无界表
            for key in [k for k, v in _TRANSPORT_ALIVE.items() if now - v[0] >= _TRANSPORT_ALIVE_TTL]:
                _TRANSPORT_ALIVE.pop(key, None)
    return not ok


def connected_devices(device_serial):
    """列出已连接且授权的设备，每台物理机只返回一条当前传输。
    phone/tablet 先按当前机型动态解析；物理序列号其次；mDNS 别名只作兼容兜底。
    一台都没连上时先做一次无线调试自动重连（端口漂移的兜底，冷却窗口内不重复扫描）。"""
    requested = str(device_serial).strip().lower() if device_serial else ''
    listing = run(config.ADB_BIN, ['devices'], os.getcwd(), {}, 15000)
    if not listing['ok']:
        raise ToolError('ADB_UNAVAILABLE', listing['stderr'] or '无法读取 ADB 设备列表', 503, True)
    transports = _parse_adb_transports(listing['stdout'])
    # 假在线摘除：无线调试重新打开后端口变了，adb server 还把旧端口挂在 device 列表里。
    # 不摘就会一路当在线——设备卡显示已连接、保活闸门判"都在线"跳过重连（2026-11-13 平板实录）。
    stale = [t for t in transports if _wireless_transport_dead(t)]
    if stale:
        log.get_logger().warning(f'无线传输端口已不通（adb 仍显示在线），先断开：{"、".join(stale)}')
        for t in stale:
            run(config.ADB_BIN, ['disconnect', t], os.getcwd(), {}, 8000)
        transports = [t for t in transports if t not in stale]
    if not transports:
        # 无线调试服务重启后端口会变，adb server 还守着旧端口；自动把 mDNS 上的服务连回来
        try:
            _wireless_autoconnect().autoconnect()
        except Exception:
            pass
        retry = run(config.ADB_BIN, ['devices'], os.getcwd(), {}, 15000)
        if retry['ok']:
            transports = _parse_adb_transports(retry['stdout'])
    by_serial, order = {}, []
    for transport in transports:
        serial = _physical_serial(transport)
        if serial not in by_serial:
            by_serial[serial] = transport
            order.append(serial)
    if requested in ('phone', 'tablet'):
        dynamic = _dynamic_alias_transport(requested, transports, by_serial)
        if dynamic:
            return [dynamic]
    resolved = DEVICE_ALIASES.get(requested, device_serial)
    if resolved:
        if resolved in transports:
            return [resolved]
        if resolved in by_serial:  # 别名过期（mDNS 端口漂移）时按物理序列号找回
            return [by_serial[resolved]]
        # 物理序列号读不到时（部分机型限制 ro.serialno），mDNS 传输名里内嵌的设备序列号兜底
        mdns = [t for t in transports if t.startswith('adb-' + resolved)]
        if mdns:
            return mdns[:1]
        raise ToolError('DEVICE_NOT_FOUND', f'设备未连接或未授权: {device_serial}', 409, True)
    if not order:
        raise ToolError('DEVICE_NOT_FOUND', '没有已连接且已授权的 Android 设备', 409, True)
    return [by_serial[serial] for serial in order]


# ---- Android 繁忙设备 ----
# 被标记繁忙的设备：构建安装入口一律止步（不装包、不跑任何落设备的测试），保护设备稳定；
# 未标记的设备默认可安装调试；清单为空时所有设备放行。状态是普通 JSON 文件，不是内存态，
# 守护重启不丢，也方便人工排障时直接看文件。

BUSY_FILE = config.DEVICE_BUSY_PATH  # 测试/演练用 GUARD_DEVICE_BUSY_PATH 指到临时文件
BUSY_MAX = 200  # 防呆上限：清单只增不减时会涨到不可读，超过即拒绝继续登记


def _read_busy():
    try:
        raw = json.loads(BUSY_FILE.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        raise ToolError('DEVICE_BUSY_STATE_UNREADABLE',
                        f'繁忙状态文件无法解析，请修复或删除后重试: {BUSY_FILE}', 500)
    return raw if isinstance(raw, dict) else {}


# 状态文件唯一的"读-改-写"互斥锁：繁忙清单与密钥库都是整档覆盖落盘，
# 两个并发请求各拿一份旧档、后写的会整档抹掉先写的改动（lost update）。
STATE_STORE_LOCK = threading.Lock()


def _write_busy(state):
    BUSY_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = BUSY_FILE.with_name(f'{BUSY_FILE.name}.tmp-{os.getpid()}-{int(time.time() * 1000)}')
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    os.chmod(tmp, 0o600)
    os.replace(tmp, BUSY_FILE)


def busy_key_for_device(device_serial):
    """登记/解除用的繁忙键：把友好名（tablet/phone）、mDNS 传输名统一折算成物理序列号，
    同一台设备多套叫法落到同一个键。设备此刻离线时无法 getprop，退为别名展开值或字面值——
    别名在表内仍能正确折算（tablet→c43806ba），纯字面值则要求之后按同样的叫法解除。"""
    raw = str(device_serial or '').strip()
    if not raw:
        raise ToolError('INVALID_SERIAL', 'deviceSerial 必须是非空字符串', 400)
    resolved = DEVICE_ALIASES.get(raw.lower(), raw)
    try:
        transports = connected_devices(resolved)
    except ToolError:
        return resolved  # 不在线：没有探测对象，按别名/字面值登记
    if transports:
        return _physical_serial(transports[0]) or resolved
    return resolved


def busy_devices():
    state = _read_busy()
    entries = []
    for key, meta in state.items():
        note = meta.get('note', '') if isinstance(meta, dict) else ''
        set_at = meta.get('setAt') if isinstance(meta, dict) else None
        entries.append({'deviceSerial': key, 'note': str(note)[:NOTE_MAX], 'setAt': set_at})
    return {'busy': entries, 'busyCount': len(entries),
            'policy': '繁忙设备：构建安装一律止步（不装包、不跑测试）；未标记的设备默认可安装调试；'
                      '清单为空时所有设备放行'}


def set_busy(args):
    serial = args.get('deviceSerial')
    if not isinstance(serial, str) or not serial.strip():
        raise ToolError('INVALID_SERIAL', 'deviceSerial 必须是非空字符串', 400)
    if len(serial) > 200:
        raise ToolError('INVALID_SERIAL', 'deviceSerial 长度必须在 1..200', 400)
    note = args.get('note')
    if note is not None and not isinstance(note, str):
        raise ToolError('INVALID_NOTE', 'note 必须是字符串', 400)
    busy = args.get('busy')
    if busy is None:
        busy = True  # 缺省即标记；解除必须显式 busy=false
    elif isinstance(busy, str) and busy.strip().lower() in ('true', 'false'):
        busy = busy.strip().lower() == 'true'
    if not isinstance(busy, bool):
        raise ToolError('INVALID_BUSY', 'busy 必须是布尔值', 400)
    key = busy_key_for_device(serial)
    with STATE_STORE_LOCK:
        state = _read_busy()
        if busy:
            if len(state) >= BUSY_MAX and key not in state:
                raise ToolError('BUSY_LIST_FULL', f'繁忙清单已达上限 {BUSY_MAX} 条，请先解除不用的标记', 500)
            state[key] = {'note': (note or '')[:NOTE_MAX], 'setAt': now_iso()}
            _write_busy(state)
        else:
            state.pop(key, None)  # 未标记过的解除是幂等成功
            _write_busy(state)
    # applied=本次动作（true 标记/false 解除）；busy 键让给清单列表，避免同名字段互相覆盖
    return dict(busy_devices(), deviceSerial=key, applied=busy)


def _filter_busy_targets(devices):
    """把目标传输列表按繁忙状态分组，返回 (可安装传输, 跳过明细)。
    双通道匹配：物理序列号（登记时的主键）与传输名（历史字面值兜底）任一命中即视为繁忙。"""
    busy = {str(k).strip().lower() for k in _read_busy()}
    if not busy:
        return list(devices), []
    keep, skipped = [], []
    for transport in devices:
        phys = _physical_serial(transport)
        if phys.strip().lower() in busy or transport.strip().lower() in busy:
            skipped.append({'deviceSerial': phys, 'transport': transport})
        else:
            keep.append(transport)
    return keep, skipped


def _busy_rejection(skipped):
    return ToolError('DEVICE_BUSY',
                     '目标设备均已标记繁忙，已停止构建安装与测试: '
                     + ', '.join(s['deviceSerial'] for s in skipped)
                     + '（设备卡开关关闭即不安装；解除: POST /v1/android/busy {"deviceSerial":"…","busy":false}）',
                     409, False, {'busyDevices': [s['deviceSerial'] for s in skipped]})


def discover_cards():
    """慢路：两台已知设备的实时发现（adb devices ＋ 列表为空时的无线自动重连决策树）。

    自动重连要按 mDNS 逐级试探（mdns check/connect、dns-sd 解析、直连），设备不在
    adb 列表时最坏 35 秒级（2026-11-11 /status 拖慢 App 工具页下拉的实测根因）。
    所以这是一条必须能被缓存包住的纯发现：只回 key/name/serial/transport/discovered
    五个展示字段，不掺繁忙态——busy 只是一次快文件读，由 debug_targets 每次现贴，
    设备卡开关始终即时生效。"""
    cards = []
    for key in ('tablet', 'phone'):
        serial = str(DEVICE_ALIASES.get(key, ''))  # 离线时按别名展开，繁忙态仍可按序列号判
        transport, discovered = '', False
        try:
            transports = connected_devices(key)
        except Exception:
            transports = []  # 没连、没授权、adb 不可用：一律按"当前不可发现"处理
        if transports:
            transport = transports[0]
            serial = _physical_serial(transport)
            discovered = True
        cards.append({'key': key, 'name': config.DEVICE_MODELS.get(key, key),
                      'serial': serial, 'transport': transport, 'discovered': discovered})
    return cards


def debug_targets(discovery=None):
    """设备侧调试（adb shell / am start / dumpsys / uiautomator / screencap 等一切直连设备的操作）
    该用哪台：唯一判定出口。真相源只有设备卡开关（繁忙清单）与实时发现——开关打开（未标记繁忙）
    且当前可发现，才算可调试；唯一可用设备才给 debugTarget，多台可用或没有可用设备时 usable=false
    并给出原因，由调用方停下问用户，不猜。禁止拿安装回执或本机 adb devices 反推调试目标：
    安装事实不等于调试授权。繁忙清单读不了时调试目标按 fail-closed 处理（宁可不给，不放行）。
    discovery 传缓存好的发现卡（/status 快路，见 snapshot.device_discovery_cached）就不再现场
    探测；缺省现场发现，构建安装等决策路径行为不变。"""
    busy, busy_known = set(), True
    try:
        busy = {str(k).strip().lower() for k in _read_busy()}
    except ToolError:
        busy_known = False  # 展示面照旧出卡，调试判定不给目标
    cards = []
    for base in (discovery if discovery is not None else discover_cards()):
        key = base['key']
        transport = base.get('transport', '')
        discovered = bool(base.get('discovered'))
        serial = base.get('serial') or str(DEVICE_ALIASES.get(key, ''))
        hit_busy = bool(serial) and serial.strip().lower() in busy
        if not hit_busy and transport:
            hit_busy = transport.strip().lower() in busy  # 双通道匹配，与安装守卫同口径
        cards.append({'key': key, 'name': config.DEVICE_MODELS.get(key, key), 'serial': serial,
                      'transport': transport, 'discovered': discovered, 'busy': hit_busy,
                      'debuggable': discovered and not hit_busy and busy_known})
    usable = [c for c in cards if c['debuggable']]
    if len(usable) == 1:
        only = usable[0]
        target = {'usable': True, 'key': only['key'], 'name': only['name'], 'serial': only['serial'],
                  'transport': only['transport'],
                  'reason': '唯一空闲在线设备（设备卡开关打开），设备侧调试就用它'}
    else:
        if not busy_known:
            reason = '繁忙清单读不了，无法判定调试目标（先修 ~/.guard/device-busy.json）'
        elif not any(c['discovered'] for c in cards):
            reason = '没有已连接且已授权的 Android 设备，先连上再调试'
        elif not usable:
            reason = '在线设备都已标记繁忙（设备卡开关关闭），要调试先解除繁忙'
        else:
            reason = '多台设备都空闲在线，需明确指定调试哪台（不猜）'
        target = {'usable': False, 'key': '', 'name': '', 'serial': '', 'transport': '', 'reason': reason}
    return {'devices': cards, 'debugTarget': target}


# Gradle 的尾巴里这些行没有任何诊断价值：任务统计、UP-TO-DATE 清单、失败横幅。
# 以前取「最后一行」当摘要，结果每次都回 "59 actionable tasks: 2 executed, 57 up-to-date"，
# 真正的编译错误在 stderr 第一行，得再翻一次 details 才看得见（2026-11-20 实测踩到）。
_GRADLE_NOISE = re.compile(
    r'^(?:\d+ actionable tasks:'
    r'|BUILD (?:FAILED|SUCCESSFUL) in'
    r'|\[Incubating\]|Deprecated Gradle features'
    r'|You can use|See https://|Get more help|Run with --'
    r'|>\s*(?:Run with|Get more help|Try:|See )'
    r'|Starting a Gradle Daemon|Gradle build daemon|Daemon (?:will )?stop'
    r'|Performing Streamed Install'
    r'|w: |WARNING:'
    r'|==> )')
_COMPILER_LINE = re.compile(r'^(?:e:\s|error:|ERROR:|adb: |.*:\d+:\d+:\s+error:)')
_TASK_FAILED = re.compile(r'^>\s*Task .*FAILED$')
_TASK_LINE = re.compile(r'^>\s*Task ')


def _failure_summary(result):
    """从构建/安装输出里挑一行真正说明问题的，按诊断价值分档。"""
    lines = [line.strip() for line in
             (str(result.get('stderr') or '') + '\n' + str(result.get('stdout') or '')).splitlines()
             if line.strip()]
    for line in lines:                       # 1) 编译器定位行，最精确
        if _COMPILER_LINE.match(line):
            return line
    for line in lines:                       # 2) 失败的 Gradle 任务
        if _TASK_FAILED.match(line):
            return line
    for index, line in enumerate(lines):     # 3) what went wrong 的第一段正文
        if line.startswith('* What went wrong:'):
            rest = [x for x in lines[index + 1:index + 6]
                    if not _GRADLE_NOISE.match(x) and not x.startswith('* ')
                    and not _TASK_LINE.match(x)]
            if rest:
                return rest[0]
    # 4) 都没有就照实说：输出里确实没有定位行，别再拿统计行冒充结论
    if result.get('timedOut'):
        return '进程超时（已等待上限）'
    code = result.get('exitCode')
    return (f'失败（退出码 {code}）：输出里没有可定位的错误行，'
            '要原始 stdout/stderr 传 full=true')


def _process_failure_details(result, phase, command, cwd):
    """保留失败原始证据，并给客户端一个可直接显示的诊断摘要。"""
    stdout = str(result.get('stdout') or '')
    stderr = str(result.get('stderr') or '')
    return {
        'phase': phase,
        'command': [str(x) for x in command],
        'cwd': str(cwd),
        'exitCode': result.get('exitCode'),
        'timedOut': bool(result.get('timedOut')),
        'summary': _failure_summary(result)[:1000],
        # stdout/stderr 已经覆盖全部内容，不再额外拼一份 output（同内容第三遍，纯占体积）
        'stdout': stdout[-12000:],
        'stderr': stderr[-12000:],
    }


# ---- 横竖屏锁定复原（厂商安装器会改，边界钉在自己这侧）----
# HyperOS/MIUI 的系统安装器（adb install 会拉起竖屏的"安装确认"页）在安装期间改掉
# Settings.System 的 accelerometer_rotation / user_rotation，装完不还原：用户 2026-09-10 与
# 2026-09-26 两次点名"不要改变我手机的锁定状态，有可能是已锁定也可能是未锁定"。
# 厂商的行为我们改不动，就把不变量做在自己身上：装前记基准、装后核对，
# 只有被安装期改掉的那一项才写回用户自己的原值；没改掉就一个字节都不写；
# 装前读不到基准（离线、无权限）一律不复原——没有基准的"复原"就是瞎猜，宁可不写。
ROTATION_KEYS = ('accelerometer_rotation', 'user_rotation')


def read_rotation_lock(serial):
    """读设备当前的横竖屏锁定两项设置；读不到的项直接不出现在结果里，不编值。"""
    values = {}
    for key in ROTATION_KEYS:
        got = run(config.ADB_BIN, ['-s', serial, 'shell', 'settings', 'get', 'system', key],
                  config.PROJECT_ROOT, {}, 15000)
        value = (got['stdout'] or '').strip()
        if got['ok'] and value and value != 'null':
            values[key] = value
    return values


def restore_rotation_lock(serial, before):
    """装后核对：被安装期改掉的写回用户原值，没改掉的零写入；结果原样回报供调用方核对。"""
    after = read_rotation_lock(serial)
    restored = []
    if before:
        for key, want in before.items():
            now = after.get(key)
            if now is None or now == want:
                continue
            back = run(config.ADB_BIN, ['-s', serial, 'shell', 'settings', 'put', 'system', key, want],
                       config.PROJECT_ROOT, {}, 15000)
            if back['ok']:
                restored.append({'key': key, 'flippedTo': now, 'restoredTo': want})
                after[key] = want
    return {'baseline': bool(before), 'before': before, 'afterInstall': after, 'restored': restored}


def install_apk(project, device_serial):
    apk = pathlib.Path(project['root'], project['apk'])
    if not apk.exists():
        raise ToolError('ARTIFACT_NOT_FOUND', f"APK不存在: {project['apk']}", 500)
    devices = connected_devices(device_serial)
    keep, skipped = _filter_busy_targets(devices)
    if not keep:
        raise _busy_rejection(skipped)
    installed, output, error, rotation = [], '', '', []
    grants, launches = [], []
    for serial in keep:
        # 安装只执行 APK 覆盖安装；严禁在工具服务里写入 Android 系统设置，
        # 特别是 accelerometer_rotation / user_rotation 等屏幕旋转开关。
        # 装前先记下用户的横竖屏锁定，装后只把"被安装期改掉的那一项"复原成他自己的原值。
        before = read_rotation_lock(serial)
        try:
            install = run(config.ADB_BIN, ['-s', serial, 'install', '-r', str(apk)],
                          project['root'], {}, 180000)
            output += install['stdout']
            error += install['stderr']
            if not install['ok'] and 'INSTALL_FAILED_USER_RESTRICTED' in (install['stderr'] or ''):
                # 厂商 ROM（MIUI 等）会拦掉 adb install：弹确认框，超时即判定为用户取消。
                # 改走 shell 身份安装：先推到 /data/local/tmp，再 pm install -r。
                install = install_via_shell(project, serial, apk)
                output += install['stdout']
                error += install['stderr']
            if not install['ok'] and any(code in (install['stderr'] or '') for code in
                                         ('INSTALL_FAILED_DUPLICATE_PACKAGE',
                                          'INSTALL_FAILED_ALREADY_EXISTS')):
                # 本机 HyperOS/MIUI 上 -r 偶发报「重复包」；改成先推后装（--no-streaming）
                # 能过去。已知坑，别让调用方再手工补一条 adb（2026-11-20 实测）。
                install = run(config.ADB_BIN,
                              ['-s', serial, 'install', '-r', '--no-streaming', str(apk)],
                              project['root'], {}, 180000)
                output += install['stdout']
                error += install['stderr']
            if not install['ok']:
                raise ToolError('INSTALL_TIMEOUT' if install['timedOut'] else 'INSTALL_FAILED',
                                f"APK安装超时: {serial}" if install['timedOut'] else f"APK安装失败: {serial}",
                                504 if install['timedOut'] else 500, install['timedOut'],
                                _process_failure_details(
                                    install, 'install',
                                    [config.ADB_BIN, '-s', serial, 'install', '-r', str(apk)],
                                    project['root']) | {'deviceSerial': serial})
            verify = run(config.ADB_BIN, ['-s', serial, 'shell', 'pm', 'path',
                                                   project['packageName']], project['root'], {}, 15000)
            if not verify['ok'] or 'package:' not in verify['stdout']:
                raise ToolError('INSTALL_VERIFY_FAILED', f'安装校验失败: {serial}', 500, False,
                                _process_failure_details(
                                    verify, 'verify',
                                    [config.ADB_BIN, '-s', serial, 'shell', 'pm', 'path', project['packageName']],
                                    project['root']) | {'deviceSerial': serial,
                                                           'installOutput': error[-12000:]})
            installed.append(_physical_serial(serial))  # 报物理序列号：一台手机一条记录，不再按传输重复计数
            # 项目显式声明的权限与启动动作：只对本项目生效，装完即做，不碰系统设置。
            for perm in project.get('permissions', []):
                grant = run(config.ADB_BIN, ['-s', serial, 'shell', 'pm', 'grant',
                                             project['packageName'], perm],
                            project['root'], {}, 20000)
                grants.append({'permission': perm, 'ok': grant['ok'],
                               'detail': (grant['stdout'] or grant['stderr']).strip()[:200],
                               'deviceSerial': _physical_serial(serial)})
            launch = project.get('launch')
            if launch:
                started = run(config.ADB_BIN, ['-s', serial, 'shell', 'am', 'start', '-n', launch],
                              project['root'], {}, 30000)
                launches.append({'component': launch, 'ok': started['ok'],
                                 'detail': (started['stdout'] or started['stderr']).strip()[:300],
                                 'deviceSerial': _physical_serial(serial)})
        finally:
            # 装失败时厂商安装器也可能已经改过开关，复原照做，不让用户回来发现"锁定被取消"
            rotation.append(dict(restore_rotation_lock(serial, before), deviceSerial=_physical_serial(serial)))
    return {'ok': True, 'installExitCode': 0, 'installedDeviceIds': installed,
            'skippedDevices': skipped, 'stdout': output, 'stderr': error,
            'rotationGuard': rotation, 'permissionGrants': grants, 'launches': launches}


def install_via_shell(project, serial, apk):
    """厂商 ROM 拦掉 adb install 时的兜底：推送到 /data/local/tmp 后用 shell 身份 pm install。"""
    remote = f"/data/local/tmp/{project['packageName']}.apk"
    push = run(config.ADB_BIN, ['-s', serial, 'push', str(apk), remote],
               project['root'], {}, 120000)
    if not push['ok']:
        return push
    result = run(config.ADB_BIN, ['-s', serial, 'shell', 'pm', 'install', '-r', remote],
                 project['root'], {}, 180000)
    run(config.ADB_BIN, ['-s', serial, 'shell', 'rm', '-f', remote],
        project['root'], {}, 20000)
    return result



# ---- 构建产物发布：覆盖 /dl/<project>-latest.apk 并刷新 versions.json ----
# 只留最新一版（用户定：不留 -prev 回滚包），链接固定不变。

def _aapt2_bin():
    """取本机最新的 aapt2 可执行文件；没有就返回 None（版本信息留空，不猜）。"""
    base = pathlib.Path(config.ANDROID_HOME_DEFAULT) / 'build-tools'
    found = [p / 'aapt2' for p in base.glob('*') if (p / 'aapt2').is_file()]
    return max(found, key=lambda p: p.parent.name) if found else None


def _apk_identity(apk):
    """从 APK 本体读 package/versionCode/versionName——清单据此比对，不手填避免漂移。"""
    bin_path = _aapt2_bin()
    if not bin_path:
        return {}
    got = run(str(bin_path), ['dump', 'badging', str(apk)], str(apk.parent), {}, 60000)
    line = ((got.get('stdout') or '').splitlines() or [''])[0] if got['ok'] else ''
    ident = {}
    for key, pattern in (('packageName', r"package: name='([^']*)'"),
                         ('versionCode', r"versionCode='([^']*)'"),
                         ('versionName', r"versionName='([^']*)'")):
        hit = re.search(pattern, line)
        if hit:
            ident[key] = hit.group(1)
    if 'versionCode' in ident:
        try:
            ident['versionCode'] = int(ident['versionCode'])
        except ValueError:
            ident.pop('versionCode')
    return ident


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _write_versions(root, entry):
    """把一条发布记录写进 versions.json；同项目旧记录被替换，顺序按首次发布排。"""
    manifest = root / 'versions.json'
    items = []
    if manifest.is_file():
        try:
            items = json.loads(manifest.read_text(encoding='utf-8')).get('items') or []
        except (ValueError, OSError):
            items = []
    items = [it for it in items if isinstance(it, dict) and it.get('project') != entry['project']]
    items.append(entry)
    items.sort(key=lambda it: it.get('project') or '')
    payload = {'schemaVersion': 1,
               'updated': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
               'items': items}
    tmp = root / '.versions.json.part'
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    os.replace(tmp, manifest)
    return payload


def publish_apk(pid, project):
    """构建成功后发布到公开下载目录：先写临时文件再原子替换，半包不会被下载到。

    发布失败不抛异常——构建已经成功，装机结果照常回，失败原因如实放进 published。
    """
    try:
        apk = pathlib.Path(project['root'], project['apk'])
        if not apk.is_file():
            return {'ok': False, 'error': 'artifact-not-found',
                    'message': f"构建产物不存在: {project['apk']}"}
        root = pathlib.Path(config.DL_ROOT)
        root.mkdir(parents=True, exist_ok=True)
        name = f'{pid}-latest.apk'
        target = root / name
        tmp = root / f'.{name}.part'
        shutil.copyfile(apk, tmp)
        os.replace(tmp, target)
        ident = _apk_identity(apk)
        entry = {
            'project': pid,
            'name': project['name'],
            'packageName': ident.get('packageName') or project.get('packageName'),
            'versionCode': ident.get('versionCode'),
            'versionName': ident.get('versionName'),
            'size': target.stat().st_size,
            'sha256': _sha256(target),
            'url': f'/dl/{name}',
            # 强制更新下限：这一版就是最低可用版本，旧版 App 启动时会被拦下。
            # 与 versionCode 同源（从 APK 本体读），不手填——发布即生效。
            'minVersionCode': ident.get('versionCode'),
            'publishedAt': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        }
        _write_versions(root, entry)
        return {'ok': True, 'path': str(target), **entry}
    except Exception as exc:  # noqa: BLE001 — 发布不影响构建结果，失败只回报
        log.get_logger().warning(f'安装包发布失败（{pid}）：{exc}')
        return {'ok': False, 'error': 'publish-failed', 'message': str(exc)[:300]}


# 编译守护进程默认常驻：Gradle daemon 与 Kotlin compile daemon 在 8G 机器上合计约 2G，
# 构建完不退就一直占着（2026-11-15 用户定：构建收尾一并退出，下次构建由工具自己拉起来）。
KOTLIN_DAEMON_MARKERS = ('kotlin-build-tools-compat', 'KotlinCompileDaemon')


def _kotlin_daemon_pids():
    """找出 Kotlin 编译守护进程 PID：按命令行特征匹配，不按名字猜。"""
    pids = []
    for entry in host.processes():
        args = entry.get('args') or ''
        if any(marker in args for marker in KOTLIN_DAEMON_MARKERS):
            try:
                pids.append(int(entry['pid']))
            except (TypeError, ValueError, KeyError):
                pass
    return pids


def _stop_build_daemons(project):
    """构建收尾停掉常驻编译守护进程；只对 Gradle 项目做，失败只回报不影响构建结果。"""
    root = pathlib.Path(project['root'])
    wrapper = pathlib.Path(_gradle_wrapper(root))
    if not wrapper.exists():
        return {'stopped': False, 'reason': 'not-gradle'}
    out = {'stopped': False, 'gradle': 'skipped', 'kotlin': []}
    try:
        res = run(str(wrapper), ['--stop'], root, {'GUARD_BUILD_ALLOW': '1'}, 60000)
        out['gradle'] = 'stopped' if res['ok'] else f"failed:{res['exitCode']}"
    except Exception as exc:  # noqa: BLE001 —— 清理失败不该把构建结果改成失败
        out['gradle'] = f'error:{str(exc)[:120]}'
    for pid in _kotlin_daemon_pids():
        try:
            host.terminate(pid)
            out['kotlin'].append(pid)
        except OSError:
            pass
    if out['kotlin']:
        time.sleep(1)
        for pid in out['kotlin']:
            if not host.alive(pid):
                continue
            try:
                host.terminate(pid, force=True)
            except OSError:
                pass
    out['stopped'] = out['gradle'] == 'stopped' or bool(out['kotlin'])
    return out


def build_project(args):
    pid = safe_part(args.get('project') or 'service-manager', 'project')
    project = PROJECTS.get(pid)
    if not project:
        raise ToolError('PROJECT_NOT_FOUND', f'不支持的项目: {pid}', 404)
    # 未指定单台目标时，按设备卡开关安装到全部已发现且未繁忙设备；明确目标才锁定单台。
    device = args.get('device')
    serial = args.get('deviceSerial') or (None if not device or str(device).strip().lower() == 'all' else device)
    # 繁忙守卫前置：目标全忙时连构建都不跑（构建含单元测试，落设备的动作全部止步），
    # 免得白等几分钟构建才发现设备不能碰；部分繁忙时照常构建，安装阶段逐台跳过并上报。
    # 一台都没连 ≠ 不能构建：照常构建，产物落临时目录供手动安装（2026-11-01 用户定）；
    # 但明确点名了某台设备却找不到仍要报错——那是目标错了，不是没设备。
    try:
        devices = connected_devices(serial)
    except ToolError as err:
        if err.code != 'DEVICE_NOT_FOUND' or serial:
            raise
        devices = []
    targets, skipped = _filter_busy_targets(devices)
    if not targets and devices:
        raise _busy_rejection(skipped)
    offline = not devices
    # GUARD_BUILD_ALLOW：本地构建闸门的通行证，只有守护侧调用时才有（2026-10-29）
    if project.get('build'):
        result = run(project['build'][0], project['build'][1:], project['root'],
                     {'GUARD_BUILD_ALLOW': '1'}, 600000)
    elif os.name == 'nt':
        # Windows 没有 zsh，.sh 构建脚本无法执行；如实拒绝，不装作构建过。
        raise ToolError('PLATFORM_UNSUPPORTED',
                        f"{project['name']} 的构建入口是 {project['script']}（.sh 脚本），"
                        'Windows 上没有 zsh；请在 mac 上构建，或把脚本改写为 PowerShell/.bat',
                        501)
    else:
        env = {'GUARD_BUILD_ALLOW': '1'}
        if pid == 'practice':
            env['PRACTICE_INSTALL_TARGET'] = 'none'
        result = run(host.script_shell(),
                     [str(pathlib.Path(project['root'], project['script'])), '--no-install'],
                     project['root'], env, 600000)
    # 构建一结束就清守护进程：成功失败都清，内存不能等下次构建才还回来。
    daemons = _stop_build_daemons(project)
    if not result['ok']:
        command = (project['build'] if project.get('build') else
                   [host.script_shell(), str(pathlib.Path(project['root'], project['script'])),
                    '--no-install'])
        details = _process_failure_details(result, 'build', command, project['root'])
        details['buildDaemons'] = daemons
        raise ToolError('BUILD_TIMEOUT' if result['timedOut'] else 'BUILD_FAILED',
                        ('Android 构建超时（已等待 10 分钟）' if result['timedOut']
                         else f"Android 构建失败：{details['summary']}"),
                        504 if result['timedOut'] else 500, result['timedOut'], details)
    # 构建成功即发布到 /dl/：不管这次有没有设备、装了几台，对外链接始终是最新产物。
    published = publish_apk(pid, project)
    if offline:
        # 无设备：构建产物复制到 ~/AI/.tmp/apk/（每日清理兜底，要留久一点就及时取走），如实回路径
        apk = pathlib.Path(project['root'], project['apk'])
        if not apk.exists():
            raise ToolError('ARTIFACT_NOT_FOUND', f"APK不存在: {project['apk']}", 500)
        dest_dir = pathlib.Path(config.TMP_DIR) / 'apk'
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / f"{pid}-{time.strftime('%Y%m%d-%H%M%S')}.apk"
        shutil.copyfile(apk, dest)
        return {'ok': True, 'installed': False, 'noDevice': True,
                'message': f'没有已连接设备：只构建未安装，安装包已放 {dest}',
                'artifactPath': str(dest), 'artifactSize': dest.stat().st_size,
                'published': published,
                'buildDaemons': daemons,
                'project': pid, 'projectName': project['name'],
                'device': device, 'requestedDevice': serial or 'all',
                'debugTarget': debug_targets()['debugTarget'],
                'buildExitCode': result['exitCode']}
    install = install_apk(project, serial)
    # 装完最自然的下一步是"到设备上核对"，但安装事实不等于调试授权：这里给的是按设备卡开关
    # 与实时发现算出的调试目标（与 /status 的 debugTarget 同一判定），不是"装过哪台"。
    judgment = debug_targets()
    install.update({'project': pid, 'projectName': project['name'],
                    'device': device, 'requestedDevice': serial or 'all',
                    'debugTarget': judgment['debugTarget'],
                    'published': published,
                    'buildDaemons': daemons,
                    'artifact': {'kind': 'apk', 'relativePath': project['apk'], 'exists': True},
                    'buildExitCode': result['exitCode']})
    return install


# ---- B 站视频内容提取（字幕优先，没字幕走本机语音转写，实现见 guard/services/bili.py）----

def bili_extract(query):
    """GET /v1/bili：B 站视频元数据 + 字幕/音频转写。长任务：整段转写可到十几分钟。"""
    target = (query.get('url', query.get('bv', [None]))[0] or '').strip()
    if not target:
        raise ToolError('INVALID_ARGUMENT', 'url 必填：BV 号、视频页 URL 或 b23.tv 短链')
    if len(target) > 500:
        raise ToolError('INVALID_ARGUMENT', 'url 超过 500 字符')
    try:
        payload, warnings = run_service('B 站视频提取', bili_service.extract, target,
                                        timeout_ms=(config.ASR_TIMEOUT + 120) * 1000)
    except bili_service.BiliError as exc:
        raise ToolError(exc.code, exc.message, exc.status, exc.retryable) from None
    return 'bili.extract', payload, [w for w in (warnings or []) if isinstance(w, str)]


# ---- 联网搜索（上游 = 守护托管的 open-websearch daemon，实现见 guard/websearch.py） ----

# "这台机器此刻拿不到外部结果"的两类失败要分开：服务没起（503，可重试）与上游回了
# 业务错误（502）。参数类问题一律走既有的 INVALID_ARGUMENT / OUT_OF_RANGE，不新造码。
# 上游自己的码放在 details.upstreamCode 里透出去，排查时能对上服务日志那行。
_UNREACHABLE_CODES = ('upstream_unreachable', 'upstream_not_ready', 'start_failed',
                      'browser_unavailable')


def _search_error(exc):
    """上游异常 → 对外 ToolError：分类可判别，且不把上游原文当成功回给模型。"""
    if exc.code in ('bad_request', 'engine_not_allowed', 'validation_failed'):
        return ToolError('INVALID_ARGUMENT', exc.message, 400, False,
                         {'upstreamCode': exc.code})
    if exc.code == 'upstream_timeout':
        return ToolError('UPSTREAM_TIMEOUT', exc.message, 504, True,
                         {'upstreamCode': exc.code})
    if exc.code == 'upstream_bad_json':
        return ToolError('UPSTREAM_INVALID_JSON', exc.message, 502, True,
                         {'upstreamCode': exc.code})
    unavailable = exc.code in _UNREACHABLE_CODES
    code = 'SEARCH_UNAVAILABLE' if unavailable else 'SEARCH_UPSTREAM'
    # browser_unavailable 是能力边界（本机没装 Playwright），重试没有意义
    retryable = exc.code != 'browser_unavailable'
    return ToolError(code, exc.message, 503 if unavailable else 502, retryable,
                     {'upstreamCode': exc.code})


def _split_engines(raw):
    return [e.strip() for e in (raw or '').split(',') if e.strip()]


def search_web(query):
    """GET /v1/search：多引擎网页搜索（默认 baidu，白名单由守护锁定）。"""
    text = (query.get('q', query.get('query', ['']))[0] or '').strip()
    if not text:
        raise ToolError('INVALID_ARGUMENT', 'q 必填：要搜索的词或句子')
    if len(text) > 400:
        raise ToolError('INVALID_ARGUMENT', 'q 超过 400 字符')
    limit = int_param(query, 'limit', None, 1, 50)
    engines = _split_engines((query.get('engines', [''])[0] or ''))
    try:
        payload = websearch.search(text, limit=limit, engines=engines)
    except websearch.WebSearchError as exc:
        raise _search_error(exc) from None
    warnings = []
    if not payload.get('count'):
        warnings.append('SEARCH_EMPTY_RESULTS：上游回 0 条，通常是站点改版或反爬，换引擎或改词重试')
    if payload.get('partialFailures'):
        warnings.append('SEARCH_PARTIAL：部分引擎失败，结果只覆盖成功的那几个')
    return warnings, payload


def search_fetch(query):
    """GET /v1/search/fetch：把指定 URL 读成正文（配合 search 用，先搜再取）。"""
    target = (query.get('url', [''])[0] or '').strip()
    if not target:
        raise ToolError('INVALID_ARGUMENT', 'url 必填：要抓取正文的页面地址')
    if len(target) > 1000:
        raise ToolError('INVALID_ARGUMENT', 'url 超过 1000 字符')
    if not target.lower().startswith(('http://', 'https://')):
        raise ToolError('INVALID_ARGUMENT', 'url 必须是 http(s) 地址')
    max_chars = int_param(query, 'maxChars', None, 1000, 200000)
    render_mode = (query.get('renderMode', [''])[0] or '').strip()
    if render_mode and render_mode not in ('request', 'auto', 'browser'):
        raise ToolError('INVALID_ARGUMENT', 'renderMode 只能是 request/auto/browser')
    try:
        data = websearch.fetch(target, max_chars=max_chars, render_mode=render_mode or None)
    except websearch.WebSearchError as exc:
        raise _search_error(exc) from None
    return [], data


def search_status(query):
    """GET /v1/search/status：上游自述版本/能力/生效引擎，供排查"搜索没结果"用。"""
    try:
        data = websearch.status()
    except websearch.WebSearchError as exc:
        raise _search_error(exc) from None
    return [], data


def git_sync(args):
    """Git 资产盘点/提交/推送：一次调用出结果，替代技能侧多轮手工 git 命令。

    安全判定全部在脚本内本地完成（origin 归属、新增文件密钥特征），不做网络探测。
    """
    repos = args.get('repos')
    if isinstance(repos, str):
        repos = [r.strip() for r in repos.split(',') if r.strip()]
    if not isinstance(repos, list) or not (1 <= len(repos) <= 10):
        raise ToolError('INVALID_REPOS', 'repos 必须是 1-10 个仓库别名或绝对路径')
    for repo in repos:
        # 绝对路径允许空格（常见于 macOS Application Support）；别名仍限制为安全字符。
        if not isinstance(repo, str) or not repo or len(repo) > 400:
            raise ToolError('INVALID_REPOS', f'仓库标识无效: {repo!r}')
        if not (repo.startswith('/') or re.fullmatch(r'[\w.-]{1,200}', repo)):
            raise ToolError('INVALID_REPOS', f'仓库标识无效: {repo!r}')
    apply_changes = bool_body(args, 'apply', False)
    message = args.get('message') or ''
    if apply_changes and not str(message).strip():
        raise ToolError('INVALID_MESSAGE', 'apply=true 时 message 必填')
    if len(str(message)) > 4000:
        raise ToolError('MESSAGE_TOO_LARGE', 'message 超过长度限制', 413)
    script = config.GIT_SYNC_SCRIPT
    if not script.exists():
        raise ToolError('SCRIPT_MISSING', f'同步脚本缺失: {script}', 500)
    cmd = [str(script), '--repos', ','.join(repos)]
    if apply_changes:
        cmd += ['--apply', '--message', str(message)]
    if bool_body(args, 'force', False):
        cmd.append('--force')
    result = run(config.PYTHON_BIN, cmd, config.PROJECT_ROOT, {}, 180000)
    if result['timedOut']:
        raise ToolError('GIT_SYNC_TIMEOUT', 'Git 同步执行超时', 504, True)
    if not result['stdout'].strip():
        raise ToolError('GIT_SYNC_EMPTY', result['stderr'][:400] or 'Git 同步无输出', 502, True)
    try:
        payload = json.loads(result['stdout'])
    except ValueError:
        raise ToolError('GIT_SYNC_INVALID_JSON', 'Git 同步返回格式无效', 502, True,
                        {'stderr': result['stderr'][:300]})
    if not isinstance(payload, dict):
        raise ToolError('GIT_SYNC_INVALID_JSON', 'Git 同步返回格式无效', 502, True)
    return payload


# ---- 统一密钥/配置库（按分类区分：github、frp、llm、xiaomi 等）----
# 全部落在 VAULT_FILE（默认 ~/.guard/config-vault.json，0600），历史数据挂在 categories 下。
# 调用方按分类读写：需要 GitHub 信息就 GET /v1/secret/github，隧道信息就 GET /v1/secret/frp。

SECRET_CATEGORY_RE = re.compile(r'^[a-z0-9][a-z0-9-]{0,63}$')


def _check_category(category):
    if not isinstance(category, str) or not SECRET_CATEGORY_RE.match(category):
        raise ToolError('INVALID_ARGUMENT', 'secret 分类只能是小写字母/数字/连字符（如 github、frp、llm）')


def _optional_text(value, label, limit):
    if value is None:
        return None
    if not isinstance(value, str):
        raise ToolError('INVALID_ARGUMENT', f'{label} 必须是字符串')
    if len(value) > limit:
        raise ToolError('INVALID_ARGUMENT', f'{label} 超过最大长度 {limit}')
    return value


def _write_secret_doc(doc):
    """原子写入整档：tmp -> 0600 -> os.replace；失败抛 VAULT_WRITE_FAILED。"""
    tmp = pathlib.Path(f'{VAULT_FILE}.tmp-{os.getpid()}-{int(time.time() * 1000)}')
    try:
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding='utf-8')
        os.chmod(tmp, 0o600)
        os.replace(tmp, VAULT_FILE)
    except OSError as exc:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise ToolError('VAULT_WRITE_FAILED', f'密钥库写入失败: {exc}', 500)


def _read_secret_doc():
    data = util.read_json_file(VAULT_FILE)
    return data if isinstance(data, dict) else {}


def secret_list():
    """列出所有已保存的分类（键名 + updatedAt）；未保存过返回 count=0。"""
    doc = _read_secret_doc()
    cats = doc.get('categories', {})
    if not isinstance(cats, dict):
        cats = {}
    items = sorted([{'name': k, 'updatedAt': v.get('updatedAt')} for k, v in cats.items()],
                   key=lambda x: x['name'])
    return {'count': len(items), 'categories': items}


def secret_store(category, body):
    """保存某一分类的密钥/配置，整分类替换（同分类覆盖）。body {data, note?, source?}。

    llm 分类额外同步旧顶层 doc['llm']：Practice 的 _providers_from_vault 仍读 doc['llm']，
    只写 categories.llm 会让 Practice 退回一份过期快照（其它分类只需 categories.*）。
    """
    _check_category(category)
    data = body.get('data')
    if not isinstance(data, (dict, list)):
        raise ToolError('INVALID_ARGUMENT', 'data 必须是对象或数组，且必填')
    note = _optional_text(body.get('note'), 'note', NOTE_MAX)
    source = _optional_text(body.get('source'), 'source', SOURCE_MAX)
    with STATE_STORE_LOCK:  # 与繁忙清单同纪律：整档读-改-写必须互斥
        doc = _read_secret_doc()
        cats = doc.get('categories')
        if not isinstance(cats, dict):
            cats = doc['categories'] = {}
        entry = {'updatedAt': now_iso(), 'data': data}
        if note is not None:
            entry['note'] = note
        if source is not None:
            entry['source'] = source
        cats[category] = entry
        # llm 分类同步旧顶层 doc['llm']（Practice 的 _providers_from_vault 仍读 doc['llm']）
        if category == 'llm' and isinstance(data, dict) and isinstance(data.get('providers'), list):
            doc['llm'] = {'providers': data['providers']}
        doc['version'] = 1
        doc['updatedAt'] = now_iso()
        _write_secret_doc(doc)
    return {'exists': True, 'category': category, 'updatedAt': entry['updatedAt']}


def secret_get(category):
    """读取某一分类的密钥/配置；该分类未保存过时 exists=False 且 data=None。"""
    _check_category(category)
    doc = _read_secret_doc()
    cats = doc.get('categories', {})
    if not isinstance(cats, dict):
        cats = {}
    entry = cats.get(category)
    if not isinstance(entry, dict) or 'data' not in entry:
        return {'exists': False, 'category': category, 'data': None}
    return {'exists': True, 'category': category, 'updatedAt': entry.get('updatedAt'),
            'data': entry.get('data'), 'note': entry.get('note'), 'source': entry.get('source')}


# ---- 密钥库·平铺条目（items[]）----
# 与 categories 并存于同一个 vault 文件（0600）：categories 留给程序读的结构化配置
# （llm 被 Practice 读、frp 被隧道读），items 是给人手拿的平铺条目——SSH 私钥、GitHub
# token、各家 API Key、网站账号密码同一层，kind 只是标签，不构成层级（2026-11-13 用户定）。
# 读取分权：清单接口不回 secret/account；取值必须带一次性会话令牌 + 条目 id，一条一取。

VAULT_ITEM_MAX = 500
VAULT_ITEM_SECRET_MAX = 1024 * 1024   # SSH 私钥这类大文本也装得下
VAULT_TOKEN_TTL = 600                 # 10 分钟
VAULT_TOKEN_MAX = 20
_VAULT_TOKENS = {}                    # token -> {'device': str, 'expires': float}


def _item_text(value, label, limit, required=False):
    if value is None:
        if required:
            raise ToolError('INVALID_ARGUMENT', f'{label} 必填')
        return ''
    if not isinstance(value, str):
        raise ToolError('INVALID_ARGUMENT', f'{label} 必须是字符串')
    if len(value) > limit:
        raise ToolError('INVALID_ARGUMENT', f'{label} 超过最大长度 {limit}')
    return value


def _items_of(doc):
    items = doc.get('items')
    if not isinstance(items, list):
        items = []
    doc['items'] = [i for i in items if isinstance(i, dict) and i.get('id')]
    return doc['items']


def _public_item(item):
    """清单口径：只回书目，永不出现 secret/account。"""
    return {'id': item.get('id'), 'name': item.get('name'), 'kind': item.get('kind'),
            'host': item.get('host'), 'note': item.get('note'),
            'updatedAt': item.get('updatedAt')}


def vault_token(device):
    """签发一次性会话令牌：进密钥页取一次，10 分钟、绑设备、退页作废。"""
    now = time.time()
    for key, meta in list(_VAULT_TOKENS.items()):
        if meta['expires'] <= now:
            _VAULT_TOKENS.pop(key, None)
    if len(_VAULT_TOKENS) >= VAULT_TOKEN_MAX:
        oldest = min(_VAULT_TOKENS.items(), key=lambda kv: kv[1]['expires'])[0]
        _VAULT_TOKENS.pop(oldest, None)
    token = secrets.token_hex(24)
    _VAULT_TOKENS[token] = {'device': device or '', 'expires': now + VAULT_TOKEN_TTL}
    return {'ok': True, 'token': token, 'expiresIn': VAULT_TOKEN_TTL}


def _check_vault_token(token, device):
    meta = _VAULT_TOKENS.get(token or '')
    if not meta:
        raise ToolError('VAULT_TOKEN_INVALID', '令牌无效或已过期，重新进一次密钥页', 401)
    if meta['expires'] <= time.time():
        _VAULT_TOKENS.pop(token, None)
        raise ToolError('VAULT_TOKEN_EXPIRED', '令牌已过期，重新进一次密钥页', 401)
    if (meta.get('device') or '') != (device or ''):
        raise ToolError('VAULT_TOKEN_DEVICE', '令牌不是这台设备签发的', 403)
    return meta


def vault_items():
    """密钥清单：条目无层级，只回 name/kind/host 这类书目信息。"""
    doc = _read_secret_doc()
    items = sorted(_items_of(doc), key=lambda i: (i.get('name') or '', i.get('id') or ''))
    return {'ok': True, 'count': len(items), 'items': [_public_item(i) for i in items]}


def vault_item_get(body):
    """取一条的值：body {id, token}；一次一条，令牌绑设备。"""
    if not isinstance(body, dict):
        raise ToolError('INVALID_ARGUMENT', '请求体要是一段 JSON')
    _check_vault_token(body.get('token'), body.get('device'))
    item_id = body.get('id')
    doc = _read_secret_doc()
    for item in _items_of(doc):
        if item.get('id') == item_id:
            return {'ok': True, 'item': dict(item)}
    raise ToolError('VAULT_ITEM_NOT_FOUND', '没有这个条目，可能已被删掉', 404)


def vault_item_save(body):
    """新增或修改一条：body {id?, name, kind?, host?, account?, secret, note?}。

    令牌只校验写权限的调用方（App 密钥页）；id 缺省即新增。
    """
    if not isinstance(body, dict):
        raise ToolError('INVALID_ARGUMENT', '请求体要是一段 JSON')
    _check_vault_token(body.get('token'), body.get('device'))
    name = _item_text(body.get('name'), 'name', 80, required=True).strip()
    if not name:
        raise ToolError('INVALID_ARGUMENT', 'name 必填')
    payload = {
        'name': name,
        'kind': _item_text(body.get('kind'), 'kind', 24).strip(),
        'host': _item_text(body.get('host'), 'host', 200).strip(),
        'account': _item_text(body.get('account'), 'account', 200),
        'secret': _item_text(body.get('secret'), 'secret', VAULT_ITEM_SECRET_MAX),
        'note': _item_text(body.get('note'), 'note', 500),
    }
    with STATE_STORE_LOCK:
        doc = _read_secret_doc()
        items = _items_of(doc)
        item_id = body.get('id')
        now = now_iso()
        if item_id:
            for item in items:
                if item.get('id') == item_id:
                    item.update(payload)
                    item['updatedAt'] = now
                    doc['version'] = 1
                    doc['updatedAt'] = now
                    _write_secret_doc(doc)
                    return {'ok': True, 'item': _public_item(item)}
            raise ToolError('VAULT_ITEM_NOT_FOUND', '没有这个条目，可能已被删掉', 404)
        if len(items) >= VAULT_ITEM_MAX:
            raise ToolError('VAULT_ITEM_LIMIT', f'条目最多 {VAULT_ITEM_MAX} 条，先删几条')
        item = dict(payload, id=secrets.token_hex(6), createdAt=now, updatedAt=now)
        items.append(item)
        doc['version'] = 1
        doc['updatedAt'] = now
        _write_secret_doc(doc)
        return {'ok': True, 'item': _public_item(item)}


def vault_item_delete(body):
    """按 id 删一条：body {id, token}。"""
    if not isinstance(body, dict):
        raise ToolError('INVALID_ARGUMENT', '请求体要是一段 JSON')
    _check_vault_token(body.get('token'), body.get('device'))
    item_id = body.get('id')
    with STATE_STORE_LOCK:
        doc = _read_secret_doc()
        items = _items_of(doc)
        kept = [i for i in items if i.get('id') != item_id]
        if len(kept) == len(items):
            raise ToolError('VAULT_ITEM_NOT_FOUND', '没有这个条目，可能已被删掉', 404)
        doc['items'] = kept
        doc['version'] = 1
        doc['updatedAt'] = now_iso()
        _write_secret_doc(doc)
    return {'ok': True, 'removed': True}


# 一次性搬运：把 categories 里的手工密钥摊成平铺条目。
# llm/frp/practice 是程序读的结构化配置，一律跳过——平铺会破坏调用方（Practice 读 doc['llm']）。
VAULT_IMPORT_SKIP = ('llm', 'frp', 'practice')


def vault_import(body):
    """把历史分类密钥导入 items[]（幂等：同名同 kind 已存在就跳过）。"""
    if not isinstance(body, dict):
        raise ToolError('INVALID_ARGUMENT', '请求体要是一段 JSON')
    _check_vault_token(body.get('token'), body.get('device'))
    imported, skipped = [], []
    with STATE_STORE_LOCK:
        doc = _read_secret_doc()
        cats = doc.get('categories', {})
        items = _items_of(doc)
        have = {(i.get('name'), i.get('kind')) for i in items}
        now = now_iso()
        for name, entry in sorted((cats or {}).items()):
            if name in VAULT_IMPORT_SKIP or not isinstance(entry, dict) or 'data' not in entry:
                skipped.append(name)
                continue
            if (name, name) in have:
                skipped.append(name)
                continue
            data = entry.get('data')
            secret = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=2)
            items.append({'id': secrets.token_hex(6), 'name': name, 'kind': name,
                          'host': '', 'account': '',
                          'secret': secret[:VAULT_ITEM_SECRET_MAX],
                          'note': entry.get('note') or '',
                          'createdAt': entry.get('updatedAt') or now, 'updatedAt': now})
            imported.append(name)
        if imported:
            doc['version'] = 1
            doc['updatedAt'] = now
            _write_secret_doc(doc)
    return {'ok': True, 'imported': imported, 'skipped': skipped}


# ---- 目录 / 健康 ----


def tool_help():
    """工具面 /help：接口自述（AI 优先读这里）。"""
    return {
        'ok': True,
        'name': config.GATEWAY_NAME,
        'service': SERVICE_ID,
        'version': config.GATEWAY_VERSION,
        'base_url': f'http://{config.LOOPBACK}:{config.TOOL_PORT}',
        'conventions': {
            'envelope': '所有响应为 Envelope（schemaVersion 1.1）：成功时 data 平铺进顶层，错误时看 error{code,message,retryable}',
            'requestId': '可带 X-Request-Id 头（1..200 字符），响应原样回传',
            '调用入口': 'AI 调用入口为 MCP 工具（guard_*），HTTP 路由仅供桥内部传输与本机运维，技能与 agent 不得 curl 直连；各路由对应工具名见下方 routes 标注',
            '文档': '机器可读契约见本项目 toolplane/openapi.yaml（Envelope schema：toolplane/schemas/envelope.schema.json）；POST 均有真实副作用',
            '管理面': f'服务启停/日志走 8888 管理面：curl http://{config.LOOPBACK}:8888/help',
        },
        'routes': [
            {'method': 'GET', 'path': '/health', 'purpose': '综合健康检查（含 daemonPid 心跳；快照请用 /status）（无 MCP 工具，仅运维）'},
            {'method': 'GET', 'path': '/help', 'purpose': '本自述（MCP: guard_system_help）'},
            {'method': 'GET', 'path': '/v1/catalog', 'purpose': '能力/项目目录，kind=capabilities 或 projects（MCP: guard_system_catalog）'},
            {'method': 'GET', 'path': '/v1/schedule/tasks', 'purpose': '定时任务排班清单（守护 App「定时任务」页同源）：id、名称、用途、开关、触发时刻、下次触发、上次运行结果；只读本地排班与运行记录，绝不打上游（MCP: guard_schedule_tasks_list）'},
            {'method': 'GET', 'path': '/v1/schedule/tasks/{id}', 'purpose': '单个定时任务详情：排班状态 + 最近 20 次运行流水（时间、触发方式、成败、耗时、结果摘要）；未知 id 404（MCP: guard_schedule_tasks_detail）'},
            {'method': 'GET', 'path': '/v1/market', 'purpose': '行情，kind=quote/global/gold/sox/announcement/financial/sentiment/decision/bottom/lowxi-analysis/chain/etf/hengli/muyuan/diantou（MCP: guard_market_query）'},
            {'method': 'GET', 'path': '/v1/bili', 'purpose': 'B 站视频内容提取，url=BV 号/视频页 URL/短链；元数据+CC 字幕或本机语音转写，长视频耗时可达十几分钟（MCP: guard_bili_extract）'},
            {'method': 'POST', 'path': '/v1/practice/exam/inspect', 'purpose': '读取本地军队文职原卷 PDF 的页数、文本和图像线索；仅抽取资料，不生成题目、不写 Practice。body {path, includePages?, maxPageChars?}（MCP: guard_practice_exam_inspect）'},
            {'method': 'POST', 'path': '/v1/practice/exam/page-images', 'purpose': '提取原卷指定页中内嵌图像，供真题题干/选项保真使用。body {path, page, maxImages?}（MCP: guard_practice_exam_page_images）'},
            {'method': 'POST', 'path': '/v1/practice/exam/parse', 'purpose': '从排版可提取的原卷+答案解析 PDF 抽取题目草案（题干/选项/答案），并列出可能含图像的页。body {path, answerPath, questionCount, multiStart?}（MCP: guard_practice_exam_parse）'},
            {'method': 'GET', 'path': '/v1/search', 'purpose': '联网搜索：q 必填（≤400字），engines 逗号分隔（省略用默认 baidu），limit 1-50；守护把请求转给本机托管的 open-websearch daemon（只绑回环、免密钥爬公开结果页），回 data.results[]（title/url/description/engine）+count+seconds；0 条会给 SEARCH_EMPTY_RESULTS 警告而不是假装成功（MCP: guard_search_web）'},
            {'method': 'GET', 'path': '/v1/search/all', 'purpose': '统一检索（本地六源：文档/记忆/组件/技能/接口文档/工具清单）：q 必填、空白拆词每个词都要出现，source 逗号分隔收窄到指定类型（doc/memory/component/skill/api/tool，也认中文，未知值 400），tags 逗号分隔可多个且必须全部命中（q 里 #标签 等价，标签登记在 assets/search-tags.json），perSource 1-10 默认 3；回 groups[] 每条带 tags、snippet、body（整节，超 2600 字截断并注明剩余字数，接口文档单条 4000 字）与 ref（全文去哪儿取），六源按同一关联度排序（标题=检索词 > 标题包含 > 副标题 > 标签 > 片段 > 正文），文档与记忆再按各自置信度砍弱命中（不到首条 40% 不回，至少留 1 条），六源全查时总长度按 12000 字封顶（按源平分，每源至少 1 条，裁掉的条数写进 warnings），单字符英文/数字词忽略，接口命中另带 module/method/path，单源出错只记 warnings（MCP: guard_search_all）'},
            {'method': 'GET', 'path': '/v1/search/fetch', 'purpose': '网页正文抓取：url 必填 http(s)，maxChars 1000-200000 默认 30000，renderMode request/auto/browser（本机未装 Playwright 时 browser 明确报 SEARCH_UNAVAILABLE）；与 /v1/search 配套——先搜到链接再取全文（MCP: guard_search_fetch）'},
            {'method': 'GET', 'path': '/v1/search/status', 'purpose': '联网搜索服务自述：上游版本、能力清单、生效引擎与搜索模式、守护侧端口与允许引擎；用来区分"搜索没结果是站点问题还是服务没起"（MCP: guard_search_status）'},
            {'method': 'GET', 'path': '/v1/memory', 'purpose': '长期记忆只读检索（真相源 ai/memory），kind=index 全目录 / search&q= 检索 / doc&file= 取原文（可 tail=N）/ claims&q= 主张级检索（先按篇路由，再回最匹配的一条主张＋出处＋失效状态）（MCP: guard_memory_search）'},
            {'method': 'POST', 'path': '/v1/memory/dupcheck', 'purpose': '归档链路·写入前查重：body {facts:[候选事实文本]}，对现有记忆做文件名/关键词/逐字/CJK短语/索引行五通道比对，返回每条的命中与信号（MCP: guard_memory_dupcheck）'},
            {'method': 'POST', 'path': '/v1/memory/verify', 'purpose': '归档链路·写入后校验：body {files:[.md 文件，记忆根相对路径]}，机械规则（存在/frontmatter必备字段/type/updated=今天/正文非空/记忆根README.md已登记）逐项检查（MCP: guard_memory_verify）'},
            {'method': 'POST', 'path': '/v1/memory/audit', 'purpose': '记忆健康审计（只读）：body {staleDays?, overlap?, maxLines?, maxSectionChars?}，回近重复簇（tf-idf 余弦）、超长段、过期未更新、未登记、失效链与断链；巩固阶段只按这份候选动手，接口本身不改文件（MCP: guard_memory_audit）'},
            {'method': 'POST', 'path': '/v1/memory/write', 'purpose': '记忆写入唯一入口：body {file, description, body, type?, name?, scope?, mode?, label?, section?}，接口自己拼 frontmatter（created 保留、updated 取今天）、补记忆根 README.md 登记行、写完立刻 verify，机械规则不过就回滚原文件；mode=append 追加流水条目（MCP: guard_memory_write）'},
            {'method': 'GET', 'path': '/v1/archive/digest', 'purpose': '归档链路：会话干净正文，sessionId 必填，maxMessages 1..500 默认200；自动剔除注入段（运行时上下文/压缩摘要/记忆召回）与重复消息（MCP: guard_archive_digest）'},
            {'method': 'GET', 'path': '/v1/archive/ledger', 'purpose': '归档链路：提炼台账（sessionId→产出的记忆文件），跨轮去重的事实源（MCP: guard_archive_ledger_get）'},
            {'method': 'POST', 'path': '/v1/archive/ledger', 'purpose': '归档链路：写台账，body {sessionId, memoryFiles:[0..20个.md文件名], note?}；0 条=判定"无长期价值"，此时 note 必填写明依据；带 remove:true 时删除该会话条目。台账中已有该 id 时允许更新纠错（MCP: guard_archive_ledger_set）'},
            {'method': 'GET', 'path': '/v1/dreams', 'purpose': '梦境报告·清单：每晚巩固班次写到 ~/AI/output/dreams/<日期>.md 的报告，按日期倒序回 date/summary/metrics（MCP: guard_dreams_list）'},
            {'method': 'GET', 'path': '/v1/dreams/{date}', 'purpose': '梦境报告·单日全文：date=YYYY-MM-DD，回 frontmatter 指标与给人读的叙述正文；没有这一天的报告 404（MCP: guard_dreams_get）'},
            {'method': 'GET', 'path': '/v1/opencode/sessions', 'purpose': 'OpenCode 会话·列：全部会话（v1/v2 双布局）id/标题/布局/消息数/时间，更新时间倒序（MCP: guard_opencode_sessions_list）'},
            {'method': 'GET', 'path': '/v1/opencode/session/digest', 'purpose': 'OpenCode 会话·读：某会话干净正文（分角色，剔注入段与重复），sessionId 必填，maxMessages 1..500 默认200（MCP: guard_opencode_session_digest）'},
            {'method': 'POST', 'path': '/v1/opencode/session/delete', 'purpose': 'OpenCode 会话·删：body {sessionId}；v2 走 serve API，v1 serve 看不见则直写 SQLite；幂等——会话已不在返回 deleted=false。提炼类流程约定"先落台账再删"（MCP: guard_opencode_session_delete）'},
            {'method': 'POST', 'path': '/v1/android/pair', 'purpose': '无线调试配对并连接；body {host,pairPort,connectPort,code}，成功后返回实时设备列表（MCP: guard_android_pair）'},
            {'method': 'POST', 'path': '/v1/android/reconnect', 'purpose': '无线调试自动重连：每台设备按三级顺序 adb connect——①mDNS 广播的 _adb-tls-connect 端点 ②上次成功端口（last-good 记忆，存 android-endpoints.json，连上即持久化）③限时全端口扫描兜底（1024-65535 并发扫设备 IP，约 15 秒上限，仅 force=true 时启用；扫到 device 状态才算命中并保留，offline 立即断开清理）。手机端无线调试重启后端口会变，且 Mac 的 Bonjour 缓存可能是死记录（广播不到时 dns-sd 永远回旧端口），单靠 mDNS 不可信；失败 reason 逐级如实区分（mDNS 死记录已跳过/last-good 被拒/扫描无 adb 服务），扫描耗时如实回报 scanSeconds；未授权/未配对会如实回报 needsPairing；body {force?: true 默认强制并允许扫描，false 走冷却窗口且不扫描}（MCP: guard_android_reconnect）'},
            {'method': 'POST', 'path': '/v1/android/build', 'purpose': '构建并安装 APK；未指定单台目标时安装到所有已发现且设备卡开关打开的设备，明确 device/deviceSerial 时仅安装该设备；未调试或关闭开关的设备跳过。一台设备都没连时照常构建：只构建不安装，安装包复制到 ~/AI/.tmp/apk/ 并在回包 artifactPath 给出路径（noDevice:true）；明确点名设备却找不到仍报错。设备侧只做覆盖安装（install -r）与包校验（pm path），不唤醒、不解锁、不启动 APP；横竖屏锁定归用户：装前记基准、装后核对，被厂商安装器（HyperOS/MIUI 竖屏安装确认页）改掉的项一律写回用户原值，结果里的 rotationGuard 逐台说明有没有动过；构建一结束就停掉常驻的 Gradle 与 Kotlin 编译守护进程（约 2G 内存），回包 buildDaemons 说明停了哪些，下次构建由工具自动重启。回包只说结论：成功给版本/设备/APK 路径，不再附 Gradle 任务清单；失败时 error.details.summary 是编译器定位行（e: file:…）或失败任务行，要原始 stdout/stderr 用 MCP full=true；-r 遇 INSTALL_FAILED_DUPLICATE_PACKAGE 自动改 --no-streaming 重试一次（MCP: guard_android_build_install）'},
            {'method': 'GET', 'path': '/v1/android/busy', 'purpose': '查询繁忙设备清单：安装与测试一律止步的设备（物理序列号），空清单=全部设备放行（MCP: guard_android_busy_list）'},
            {'method': 'POST', 'path': '/v1/android/busy', 'purpose': '标记/解除设备繁忙：body {deviceSerial 必填, busy?: 默认 true, note?}；标记后该设备拒绝 APK 安装与测试，保护设备稳定（MCP: guard_android_busy_set）'},
            {'method': 'POST', 'path': '/v1/git/sync', 'purpose': 'Git 资产盘点/提交/推送，body {repos:[别名或路径], apply:bool, message, force?}（MCP: guard_git_sync）'},
            {'method': 'GET', 'path': '/v1/secret', 'purpose': '列出密钥库全部已保存分类（MCP: guard_secret_list）'},
            {'method': 'GET', 'path': '/v1/secret/{category}', 'purpose': '读某分类密钥/配置，如 github、frp、llm（MCP: guard_secret_get）'},
            {'method': 'POST', 'path': '/v1/secret/{category}', 'purpose': '写某分类密钥/配置，body {data, note?, source?}，整分类覆盖（MCP: guard_secret_set）'},
            {'method': 'GET', 'path': '/v1/docs', 'purpose': '内容库·清单：一次给全两大内容根——Document/ 下的文档板块（id/标题/字节/更新时间）与接口文档的模块名清单，AI 先取这一条就知道有哪些内容可读（MCP: guard_docs_list）'},
            {'method': 'GET', 'path': '/v1/docs/{id}', 'purpose': '内容库·读文档：某文档板块的 Markdown 原文（title/markdown/bytes），单份上限 512KB（MCP: guard_docs_get）'},
            {'method': 'GET', 'path': '/v1/components', 'purpose': '组件库·清单：全部组件一行一个（英文名、中文名、用途、参数）；组件库没有 md，本体在 App 组件页（MCP: guard_components_list）'},
            {'method': 'GET', 'path': '/v1/components/{name}', 'purpose': '组件库·取一个组件：英文名或中文名均可，未登记 404（MCP: guard_components_get）'},
            {'method': 'GET', 'path': '/v1/api-doc/{module}', 'purpose': '内容库·读接口文档：某功能模块整篇 Markdown（调用地址/入参/出参/示例/说明），与 App 接口文档页同一份文件（MCP: guard_api_doc_get）'},
            {'method': 'GET', 'path': '/v1/skill', 'purpose': '技能库·查：列出全部技能（名称/描述/大小，按名寻址不暴露位置）（MCP: guard_skill_list）'},
            {'method': 'GET', 'path': '/v1/skill/{name}', 'purpose': '技能库·读：某技能 SKILL.md 全文+附属文件相对清单（MCP: guard_skill_get）'},
            {'method': 'POST', 'path': '/v1/skill/{name}', 'purpose': '技能库·增/改：body {content} 整篇覆盖 SKILL.md，frontmatter 必备 name/description 且名实一致（MCP: guard_skill_set）'},
            {'method': 'POST', 'path': '/v1/skill/{name}/delete', 'purpose': '技能库·删：删除整个技能目录，body {confirm} 须逐字等于技能名（MCP: guard_skill_delete）'},
            {'method': 'POST', 'path': '/v1/diagram/render', 'purpose': '图表·渲染：body {type, candidate, slug?, quality?}，用技能库 archify 把 candidate JSON 渲染成**一张 SVG 图片**（archify 的 HTML 只是中间源，收在图表库的隐藏 .src/ 里），落图表库（默认 ~/AI/.tmp/diagrams）并返回 id/path/bytes/url（/api/v1/diagram/open 深链，302 到 view）与 open（/api/v1/diagram/view 直链）；SVG 无工具栏、无脚本，浏览器原生看图、手势放大；布局与配色由渲染器决定（MCP: guard_diagram_render）'},
        ],
    }


def project_catalog():
    return [{'id': pid, 'name': p['name'], 'packageName': p['packageName'],
             'artifact': {'kind': 'apk', 'relativePath': p['apk'],
                          'exists': pathlib.Path(p['root'], p['apk']).exists()},
             'action': 'android.build-install'} for pid, p in PROJECTS.items()]


def docs_catalog():
    """内容库清单：文档板块 + 接口文档模块一次给全，AI 不用猜有哪些内容、叫什么名。"""
    docs = [{'id': sec['id'], 'title': sec['title'], 'bytes': sec['bytes'],
             'updatedAt': sec['updatedAt']}
            for sec in documents.sections().get('sections') or []]
    api_docs = []
    folder = api_doc_md.folder()
    for name in api_doc_md.module_names():
        try:
            stat = (folder / f'{name}.md').stat()
        except OSError:
            continue
        api_docs.append({'module': name, 'bytes': stat.st_size,
                         'updatedAt': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(stat.st_mtime))})
    return {'ok': True, 'docs': docs, 'apiDocs': api_docs}


def capabilities():
    """能力目录：MCP 桥的输入 schema 与 OpenAPI 契约同源（参数类型/必填/路径参数一致）。

    每个能力带 mcpTool 字段：AI 侧的正式调用名（`guard/mcp_hub.py` 的桥直接取这个字段，
    不再自己按规则重算，名字只有一处真相）。AI 调用入口为 MCP 工具（guard_*），
    HTTP 路由仅供桥内部传输与本机运维，技能与 agent 不得 curl 直连。

    每个能力带一份 JSON Schema（draft-07 子集）：
    - properties.type 决定桥的转发方式：boolean 归一为真布尔，array/object 才解析 JSON，
      string 原样透传（自由文本不因长得像 JSON 就被改写）；
    - path 里的 {name} 是路径参数，桥会替换并做 URL 编码，不再把它当 query/body 键；
    - required 只放恒定必填项，条件必填（如 kind=search 才要 q）写在 description 里。
    """
    def prop(kind, description, **extra):
        out = {'type': kind, 'description': description}
        out.update(extra)
        return out

    def obj(properties, required=None):
        schema = {'type': 'object', 'additionalProperties': False, 'properties': properties}
        if required:
            schema['required'] = list(required)
        return schema

    def cap(cid, method, path, summary, schema, read_only=False, side_effects=False, idempotent=None):
        # 与桥（guard/mcp_hub.py::tool_name）同规则：guard_ + id 中非字母数字归一为下划线、去尾部下划线
        item = {'id': cid, 'method': method, 'path': path,
                'mcpTool': 'guard_' + re.sub(r'[^a-zA-Z0-9]+', '_', cid).strip('_'),
                'readOnly': read_only, 'sideEffects': side_effects}
        if idempotent is not None:
            item['idempotent'] = idempotent
        item['summary'] = summary
        item['schema'] = schema
        return item

    market_props = {
        'kind': prop('string', '行情种类：A股实时/全球指数/上海金/费城半导体/公告/财报三大报表/板块情绪/买卖决策审计/'
                              '盘中低吸/低吸三档/石化链价差/ETF动向/个股综合(hengli、muyuan、diantou)；输出是状态描述非买卖指令',
                     enum=['quote', 'global', 'gold', 'sox', 'announcement', 'financial',
                           'sentiment', 'decision', 'bottom', 'lowxi-analysis', 'chain', 'etf',
                           'hengli', 'muyuan', 'diantou']),
        'symbol': prop('string', '6 位 A 股代码，可带 sh/sz/bj 前缀；quote/announcement/financial/decision/bottom/lowxi-analysis 必填'),
        'code': prop('string', 'symbol 别名，两者都给时以 symbol 为准'),
        'symbols': prop('string', '逗号分隔全球指数 key；global 用，省略即全部；etf 用：逗号分隔 6 位 ETF 代码，省略即宽基篮子'),
        'all': prop('boolean', 'quote：全部标的快照'),
        'intraday': prop('boolean', 'quote：分时数据'),
        'analysis': prop('boolean', 'quote：附估值分析块'),
        'kline': prop('integer', 'quote：0-120 根日K；decision/bottom：60-750（默认500）'),
        'count': prop('integer', 'announcement：条数 1-50（默认20）'),
        'since': prop('string', 'announcement：起始日 YYYY-MM-DD'),
        'periods': prop('integer', 'financial：报表期数 1-12（默认8）'),
        'tables': prop('string', 'financial：报表子集，逗号分隔 income/balance/cashflow（默认全三张）'),
        'guba': prop('boolean', 'sentiment/decision：抓股吧讨论原料，更慢'),
        'boards': prop('string', 'sentiment/decision：逗号分隔板块代码'),
        'budget': prop('integer', 'bottom：总金额元，折算 40/30/30 档'),
        'horizon': prop('string', 'lowxi-analysis：短/中/长', enum=['short', 'mid', 'long']),
        'window': prop('integer', 'chain/hengli/muyuan/diantou：分位窗口交易日 60-750（默认250）'),
        'days': prop('integer', 'etf：主力资金日K历史根数 5-60（默认20）'),
        'history': prop('boolean', 'chain：附各指标最近 120 日序列'),
    }
    memory_props = {
        'kind': prop('string', '默认按 q 判断：给了 q 走 search，没给走 index；doc/claims 要显式传',
                     enum=['index', 'search', 'doc', 'claims']),
        'q': prop('string', '检索词；kind=search 或 claims 时必填（≤400 字符）'),
        'limit': prop('integer', 'kind=search：返回条数 1-20（默认 5）'),
        'group': prop('string', 'kind=index 精简档：只看某一个 ## 大分类（如 工程项目）'),
        'file': prop('string', '记忆根内相对 .md 路径；kind=doc 时必填'),
        'section': prop('string', 'kind=doc：段标题（正文里的 # 标题），只回这一段'),
        'lines': prop('string', 'kind=doc：行段，形如 12-40（从 1 起）'),
        'outline': prop('boolean', 'kind=doc：只回标题树，用来挑段'),
        'tail': prop('integer', 'kind=doc：只取最后 N 行，1-2000'),
        'whole': prop('boolean', '整篇/全量：等同桥的 full=true，桥未升级时用它取全文'),
    }
    secret_props = {
        'category': prop('string', '分类名：小写字母/数字/连字符，如 github、frp、llm'),
    }
    return [
        cap('market.query', 'GET', '/v1/market',
            '行情查询：kind 决定口径；输出是状态描述非买卖指令，最终判断按 ai/memory/user-investment-principles.md 原则。',
            obj(market_props, required=['kind']), read_only=True),
        cap('bili.extract', 'GET', '/v1/bili',
            'B 站视频内容提取：url 传 BV 号/视频页 URL/b23.tv 短链，回元数据 + 正文（优先 CC 字幕，'
            '没有字幕才下音频做本机语音转写，长视频耗时可达十几分钟）。',
            obj({'url': prop('string', 'BV 号、视频页 URL 或 b23.tv 短链（≤500 字符）')},
                required=['url']), read_only=True),
        cap('system.help', 'GET', '/help',
            '守护接口全量清单（管理面 /api/v1/*、工具面 /v1/*）与参数约定；调守护接口前先查这里，不猜路径。',
            obj({}), read_only=True),
        cap('system.catalog', 'GET', '/v1/catalog',
            '能力/项目目录：kind=capabilities 本机能力清单 / projects 可构建 Android 项目。'
            '调守护接口前先查这里与 GET /help，不要凭印象猜路径。',
            obj({'kind': prop('string', '目录种类：capabilities 能力清单 / projects 可构建项目',
                              enum=['capabilities', 'projects'])},
                required=['kind']), read_only=True),
        cap('schedule.tasks.list', 'GET', '/v1/schedule/tasks',
            '定时任务排班清单：id、名称、开关、触发时刻、下次触发与上次运行结果；只读本地排班，不打上游。',
            obj({}), read_only=True),
        cap('schedule.tasks.detail', 'GET', '/v1/schedule/tasks/{id}',
            '单个定时任务详情：排班状态 + 最近 20 次运行流水（时间/成败/耗时/结果摘要）。',
            obj({'id': prop('string', '任务 id，见清单 tasks[].id')}, required=['id']), read_only=True),
        cap('search.web', 'GET', '/v1/search',
            '联网搜索（多引擎，本机免密钥上游）：q 必填，回结构化结果（title/url/description/engine）。',
            obj({'q': prop('string', '搜索词或完整问句，≤400 字符'),
                 'engines': prop('string', '逗号分隔引擎名，省略即用默认引擎；允许清单见 search.status'),
                 'limit': prop('integer', '返回条数 1-50（上游默认 10）')},
                required=['q']), read_only=True),
        cap('search.fetch', 'GET', '/v1/search/fetch',
            '抓取指定 URL 的正文（先 search 拿到链接再取全文）；重 JS 页面可能取不出正文。',
            obj({'url': prop('string', 'http(s) 完整地址，≤1000 字符'),
                 'maxChars': prop('integer', '正文上限 1000-200000，默认 30000'),
                 'renderMode': prop('string', 'request=纯HTTP，auto=HTTP失败再上浏览器，browser=强制浏览器；本机未装 Playwright 时 browser 会明确报错',
                                    enum=['request', 'auto', 'browser'])},
                required=['url']), read_only=True),
        cap('search.all', 'GET', '/v1/search/all',
            '统一检索（本地内容，不联网）：一次查六源——文档、记忆、组件、技能、接口文档、工具清单，'
            '每个词都要出现；默认只回标题+摘要+片段+ref（不带正文），detail=true 才带命中的那一节'
            '（超 2600 字截断并注明剩余字数，接口文档单条放宽到 4000 字，参数表不截半截）。'
            '六源按同一关联度排序：标题=检索词 > 标题包含 > 副标题 > 标签 > 片段 > 正文，'
            '文档与记忆再按各自置信度砍弱命中（不到首条 40% 不回）；'
            '总长度精简档 4000 字、detail=true 12000 字封顶（按源平分，每源至少 1 条，裁掉的条数写进 warnings），'
            '单字符英文/数字词直接忽略；'
            'source 收到某一源或多源，tags 让多个标签同时命中（AND），精确查找时两样一起用。'
            '找「这个项目/我自己怎么规定的、有什么组件、工具怎么调」先调它，别一处处试。',
            obj({'q': prop('string', '检索词，按空白拆成多个词（每个词都要出现）；也可写 #标签 当过滤'),
                 'source': prop('string', '只查这几类，逗号分隔；可选 doc/memory/component/skill/api/tool，也认中文标签，省略＝六源全查'),
                 'tags': prop('string', '标签过滤，逗号分隔可多个且必须全部命中（AND）；标签见 assets/search-tags.json'),
                 'perSource': prop('integer', '每个源最多回几条，1-10，默认 3'),
                 'detail': prop('boolean', 'true=附带命中的那一段正文（默认只回摘要与 ref）')},
                required=['q']), read_only=True),
        cap('search.status', 'GET', '/v1/search/status',
            '联网搜索服务自述：上游版本/能力/生效引擎与模式，用来判断"搜索没结果"是站点问题还是服务没起。',
            obj({}), read_only=True),
        cap('practice.exam.inspect', 'POST', '/v1/practice/exam/inspect',
            '读军队文职原卷 PDF 的页数/文本/图像线索；只抽取，不生成题目、不写 Practice。',
            obj({'path': prop('string', '原卷 PDF 绝对路径（须在文稿/军队文职目录内，否则 403）'),
                 'includePages': prop('boolean', '附逐页文本'),
                 'maxPageChars': prop('integer', '单页文本截断长度，默认 12000')},
                required=['path']), read_only=True),
        cap('practice.exam.page-images', 'POST', '/v1/practice/exam/page-images',
            '提取原卷指定页内嵌图像（base64），供真题题干/选项保真。',
            obj({'path': prop('string', '原卷 PDF 绝对路径（须在文稿/军队文职目录内，否则 403）'),
                 'page': prop('integer', '页码，从 1 起'),
                 'maxImages': prop('integer', '最多提取几张，默认 20')},
                required=['path', 'page']), read_only=True),
        cap('practice.exam.parse', 'POST', '/v1/practice/exam/parse',
            '从排版可提取的原卷+答案解析 PDF 抽题目草案（题干/选项/答案），并列含图像页。',
            obj({'path': prop('string', '原卷 PDF 绝对路径（须在文稿/军队文职目录内，否则 403）'),
                 'answerPath': prop('string', '答案解析 PDF 绝对路径（同上目录约束）'),
                 'questionCount': prop('integer', '题目总数'),
                 'multiStart': prop('integer', '多选题起始编号，可选'),
                 'includePageImages': prop('boolean', '列出含图像页，默认 true')},
                required=['path', 'answerPath', 'questionCount']), read_only=True),
        cap('memory.search', 'GET', '/v1/memory',
            '长期记忆只读检索（真相源 ai/memory）；调一次即解锁本会话有副作用工具。'
            '默认精简三层：index 一篇一行路由句、search 只回摘要+片段+ref、doc 只回标题树+首段；'
            '要正文按 section=标题 或 lines=a-b 取一段，整篇才传 full=true。',
            obj(memory_props), read_only=True),
        cap('memory.dupcheck', 'POST', '/v1/memory/dupcheck',
            '归档·写入前查重：候选事实 vs 现有记忆，逐条命中信号。',
            obj({'facts': prop('array', '1-20 条候选事实（一句原文，不概括改写）',
                               items={'type': 'string'}, minItems=1, maxItems=20)},
                required=['facts']), read_only=True),
        cap('memory.verify', 'POST', '/v1/memory/verify',
            '归档·写入后机械校验：文件存在/frontmatter/type/updated/索引。',
            obj({'files': prop('array', '1-20 个记忆 .md 文件（记忆根相对路径）',
                               items={'type': 'string'}, minItems=1, maxItems=20)},
                required=['files']), read_only=True),
        cap('memory.audit', 'POST', '/v1/memory/audit',
            '记忆健康审计（只读）：近重复簇、超长段、过期未更新、未登记、失效链与断链，供巩固阶段挑候选。',
            obj({'staleDays': prop('integer', '超过多少天未更新算过期（默认 90）'),
                 'overlap': prop('number', '聚类相似度阈值 0.01-1（tf-idf 余弦，默认 0.15）'),
                 'maxLines': prop('integer', '单文件行数上限（默认 200）'),
                 'maxSectionChars': prop('integer', '单段字符上限（默认 1000）')}),
            read_only=True),
        cap('memory.write', 'POST', '/v1/memory/write',
            '记忆写入唯一入口：按字段落 md（自动拼 frontmatter、补 README 登记、写完自校验，不过则回滚）。'
            'mode=upsert 覆盖正文（created 保留），mode=append 追加流水条目，mode=meta 只改 frontmatter（补 aliases）。',
            obj({'file': prop('string', '记忆根相对 .md 路径，如 android-view-to-compose-migration.md 或 user-investment-principles.md'),
                 'description': prop('string', '一句话摘要（必填；检索与 README 登记都靠它）'),
                 'body': prop('string', '正文 Markdown（必填）；type=feedback/project 需含 **Why:** 与 **How to apply:**'),
                 'type': prop('string', '记忆类型：feedback/project/reference/user/note，缺省 note',
                              enum=['feedback', 'project', 'reference', 'user', 'note']),
                 'name': prop('string', '条目名，缺省取文件名'),
                 'scope': prop('string', '作用域，缺省 global'),
                 'aliases': prop('string', '别名/口语别称，逗号分隔、最多 12 条每条 30 字内（如：恒力, 恒力石化, 600346）；'
                                          '用户换种说法能搜到靠它，写入时尽量给'),
                 'mode': prop('string', 'upsert=覆盖正文（默认）/ append=追加到正文末尾 / meta=只改 frontmatter（正文原样保留）',
                              enum=['upsert', 'append', 'meta']),
                 'label': prop('string', 'README 登记行的一句话标签，缺省取 description 前 40 字'),
                 'lenient': prop('boolean', 'true=跳过「一句话」字数闸（只给合并/迁移存量用，新记忆别开）'),
                 'section': prop('string', 'README 分组标题（如「通用执行纪律」）；缺省追加到文件末尾')},
                required=['file', 'description', 'body']), side_effects=True),
        cap('archive.digest', 'GET', '/v1/archive/digest',
            '读会话归档摘要：提炼要点与关联记忆。',
            obj({'sessionId': prop('string', '会话 ID（session-…）'),
                 'maxMessages': prop('integer', '正文消息上限 1-500（默认 200）')},
                required=['sessionId']), read_only=True),
        cap('archive.ledger.get', 'GET', '/v1/archive/ledger',
            '读归档台账：哪些会话沉淀了哪些记忆。', obj({}), read_only=True),
        cap('archive.ledger.set', 'POST', '/v1/archive/ledger',
            '写归档台账：登记/纠错/删除某会话的长期价值产出。',
            obj({'sessionId': prop('string', '会话 ID（session-…）；已在台账可更新纠错'),
                 'memoryFiles': prop('array', '0-20 个 .md 文件名；0 条=无长期价值',
                                     items={'type': 'string'}, minItems=0, maxItems=20),
                 'note': prop('string', '备注；memoryFiles 为空时必填判定依据'),
                 'remove': prop('boolean', '删除该 sessionId 条目（默认 false）')},
                required=['sessionId']), side_effects=True, idempotent=True),
        cap('dreams.list', 'GET', '/v1/dreams',
            '读梦境报告清单（每晚巩固班次写到 ~/AI/output/dreams 的叙述与指标），按日期倒序。',
            obj({'limit': prop('integer', '返回条数 1-400（默认 60）')}), read_only=True),
        cap('dreams.get', 'GET', '/v1/dreams/{date}',
            '读某一天的梦境报告全文：frontmatter 指标 + 给人读的叙述正文。',
            obj({'date': prop('string', 'YYYY-MM-DD')}, required=['date']), read_only=True),
        cap('opencode.sessions.list', 'GET', '/v1/opencode/sessions',
            '列 OpenCode 全部会话：提炼前先看有哪些、各自多大。',
            obj({}), read_only=True),
        cap('opencode.session.digest', 'GET', '/v1/opencode/session/digest',
            '读 OpenCode 单会话干净正文：分角色、剔注入段与重复。',
            obj({'sessionId': prop('string', '会话 ID（ses_…）'),
                 'maxMessages': prop('integer', '正文消息上限 1-500（默认 200）')},
                required=['sessionId']), read_only=True),
        cap('opencode.session.delete', 'POST', '/v1/opencode/session/delete',
            '删 OpenCode 会话：v2 走 serve API，v1 则直写 SQLite；幂等。',
            obj({'sessionId': prop('string', '会话 ID（ses_…）')}, required=['sessionId']),
            side_effects=True, idempotent=True),
        cap('android.build-install', 'POST', '/v1/android/build',
            '构建并安装 APK 到指定/全部设备；无设备连接时只构建，产物落 ~/AI/.tmp/apk/ 回 artifactPath。'
            '失败时 error.details.summary 是编译器定位行（e: file:…）或失败任务行，不再复述 Gradle 任务统计；'
            '构建成功只回版本/设备/APK 路径，原始 stdout/stderr 仅失败时给、要全文用 MCP full=true。',
            obj({'project': prop('string', 'practice/service-manager/music/component-library/browser（缺省 service-manager）',
                                 enum=['practice', 'service-manager', 'music', 'component-library', 'browser']),
                 'device': prop('string', 'phone|tablet 单台，可选；不传装到所有已发现且开关打开的设备'),
                 'deviceSerial': prop('string', '旧参数名，与 device 同效')}),
            side_effects=True, idempotent='best-effort'),
        cap('android.busy.list', 'GET', '/v1/android/busy',
            '查繁忙设备：被标记设备的构建安装一律止步。', obj({}), read_only=True),
        cap('android.pair', 'POST', '/v1/android/pair',
            '无线调试配对：host/pairPort/connectPort/code 取自手机「使用配对码配对设备」弹窗'
            '（配对与连接端口不是同一个，配对码一次性）；成功后 adb connect 回设备列表。',
            obj({'host': prop('string', '手机 IP 或主机名'),
                 'pairPort': prop('integer', '配对端口'),
                 'connectPort': prop('integer', '连接端口'),
                 'code': prop('string', '6 位一次性配对码')},
                required=['host', 'pairPort', 'connectPort', 'code']),
            side_effects=True, idempotent=False),
        cap('android.reconnect', 'POST', '/v1/android/reconnect',
            '重连无线设备：mDNS→last-good→限时扫描三级，成功端口持久化。',
            obj({'force': prop('boolean', '强制重扫并启用全端口扫描兜底（默认 true）；'
                                         'false 只试 mDNS 与 last-good 记忆端口')}),
            side_effects=True, idempotent='best-effort'),
        cap('android.busy.set', 'POST', '/v1/android/busy',
            '标记/解除设备繁忙；解除未标记过的设备也算成功。',
            obj({'deviceSerial': prop('string', '设备序列号/别名 tablet/phone'),
                 'busy': prop('boolean', 'true 标记 / false 解除（默认 true）'),
                 'note': prop('string', '备注，≤4000 字符')},
                required=['deviceSerial']), side_effects=True, idempotent=True),
        cap('git.sync', 'POST', '/v1/git/sync',
            'Git 资产盘点/提交/推送：apply=false 只盘点；true 才提交并推送（须用户明确授权）。',
            obj({'repos': prop('array', '1-10 个仓库别名（当前只有 ai）或绝对路径',
                               items={'type': 'string'}, minItems=1, maxItems=10),
                 'apply': prop('boolean', 'false 只盘点；true 提交并推送'),
                 'message': prop('string', '提交信息；apply=true 必填'),
                 'force': prop('boolean', '越过新增文件的密钥特征拦截（默认 false）')},
                required=['repos']), side_effects=True, idempotent='best-effort'),
        cap('secret.list', 'GET', '/v1/secret',
            '列出密钥库已保存的分类。', obj({}), read_only=True),
        cap('secret.get', 'GET', '/v1/secret/{category}',
            '读某一分类的密钥/配置；未保存过则 exists=false。',
            obj(secret_props, required=['category']), read_only=True),
        cap('secret.set', 'POST', '/v1/secret/{category}',
            '保存某分类密钥/配置，整分类替换。',
            obj({'category': prop('string', '分类名：小写字母/数字/连字符，如 github、frp、llm'),
                 'data': {'description': '该分类的密钥/配置（对象或数组），明文',
                          'oneOf': [{'type': 'object'}, {'type': 'array', 'items': {}}]},
                 'note': prop('string', '任意备注（≤4000 字符）'),
                 'source': prop('string', '写入来源标识（如 manual）')},
                required=['category', 'data']), side_effects=True, idempotent=False),
        cap('docs.list', 'GET', '/v1/docs',
            '内容库·清单：Document/ 文档板块 + 接口文档模块名一次给全。'
            '找内容先 search.all（source=doc 只回命中的那一段）；清单与整篇读是给「确实要知道有哪些」「确实要整篇」用的。',
            obj({}), read_only=True),
        cap('docs.get', 'GET', '/v1/docs/{id}',
            '内容库·读文档：默认精简——标题树 + 首段；section=标题 只取那一段；full=true 才整篇分页（每页 8000 字符）。'
            '找内容先 search.all（source=doc）拿片段，别整篇拉。',
            obj({'id': prop('string', '文档板块 id（文件名去 .md），如 开发规范、组件库'),
                 'section': prop('string', '段标题（# 标题），只回这一段'),
                 'outline': prop('boolean', '只回标题树'),
                 'maxChars': prop('integer', 'full=true 时每页最多多少字符，500-20000，默认 8000'),
                 'offset': prop('integer', 'full=true 时从第几个字符开始，0 起，翻页看 nextOffset')},
                required=['id']), read_only=True),
        cap('components.list', 'GET', '/v1/components',
            '组件库·清单：全部组件一行一个（英文名、中文名、用途、参数），组件本体在 App 组件页，不再有 md。'
            '按词找组件用 search.all（source=component），这里只用来「确实要知道有哪些」。',
            obj({}), read_only=True),
        cap('components.get', 'GET', '/v1/components/{name}',
            '组件库·取一个组件：英文名或中文名都行，回用途、参数表、现成用法、取值、注意事项。',
            obj({'name': prop('string', '组件名：英文名如 FathomButton，或中文名如 按钮')},
                required=['name']), read_only=True),
        cap('api_doc.get', 'GET', '/v1/api-doc/{module}',
            '内容库·读接口文档：某功能模块整篇 Markdown，与 App 接口文档页同一份文件。',
            obj({'module': prop('string', '模块名，见 docs.list 的 apiDocs，如 安卓、文档')},
                required=['module']), read_only=True),
        cap('skill.list', 'GET', '/v1/skill',
            '技能库·查：全部技能（名称/描述/大小/更新时间）。按技能名寻址，不含存储位置。',
            obj({}), read_only=True),
        cap('skill.get', 'GET', '/v1/skill/{name}',
            '技能库·读：默认 SKILL.md 全文与附属文件清单（技能就是执行说明，按段取反而多一次往返）；'
            'outline=true 只回标题树、section=标题 只回那一段；不存在 404。',
            obj({'name': prop('string', '技能名：小写字母开头的 1-64 位小写字母/数字/连字符/下划线'),
                 'section': prop('string', '只回这一段（正文里的标题）'),
                 'outline': prop('boolean', '只回标题树')},
                required=['name']), read_only=True),
        cap('skill.set', 'POST', '/v1/skill/{name}',
            '技能库·增/改：整篇覆盖 SKILL.md。content 须以 --- frontmatter 开头的完整文本，'
            '含 name 与 description，且 frontmatter name 与寻址技能名一致。',
            obj({'name': prop('string', '技能名：小写字母开头的 1-64 位小写字母/数字/连字符/下划线'),
                 'content': prop('string', '完整 SKILL.md 文本（≤256KB），整篇覆盖')},
                required=['name', 'content']), side_effects=True, idempotent=True),
        cap('skill.delete', 'POST', '/v1/skill/{name}/delete',
            '技能库·删：删整个技能（连同附属文件）；confirm 逐字等于技能名，防误删。',
            obj({'name': prop('string', '技能名：小写字母开头的 1-64 位小写字母/数字/连字符/下划线'),
                 'confirm': prop('string', '确认词，逐字等于技能名')},
                required=['name', 'confirm']), side_effects=True, idempotent=False),
        cap('diagram.render', 'POST', '/v1/diagram/render',
            '图表·渲染：把 archify 的 candidate JSON 渲染成一张 SVG 图片，落到图表库（默认 ~/AI/.tmp/diagrams），返回 id 与深链。质量门自动跑 validate/deliver/check，再用无头 Chromium 走 archify 自己的「导出 SVG」得到独立图片；HTML 源留在隐藏的 .src/ 里。本机无 Chrome 时导出会失败（DRAW_ENGINE_MISSING）。',
            obj({'type': prop('string', '图类型：architecture/workflow/sequence/dataflow/lifecycle/erd/tree/class/timeline/waterfall/explainer'),
                 'slug': prop('string', '文件名主干，建议 ASCII；省略或全非法字符时用时间戳命名'),
                 'quality': prop('string', 'standard|showcase，默认 standard；showcase 边距更大、更细致'),
                 'candidate': prop('object', 'archify candidate JSON 对象；布局与配色由渲染器决定，调用方只描述内容')},
                required=['type', 'candidate']), side_effects=True, idempotent=False),
    ]


def _components_call(fn):
    """组件索引调用：索引缺失/损坏是 500 级配置问题，名字查不到是 404，参数空是 400。"""
    try:
        return fn()
    except FileNotFoundError:
        raise ToolError('INTERNAL', '组件索引还没生成：跑 tools/gen-component-doc.py（android 仓库）', 500) from None
    except ValueError as exc:
        reason = str(exc)
        if reason == 'not-found':
            raise ToolError('NOT_FOUND', '登记表里没有这个组件', 404) from None
        raise ToolError('INTERNAL' if reason.startswith('component-index') else 'INVALID_ARGUMENT',
                        '组件索引不可用' if reason.startswith('component-index') else '组件名不能为空',
                        500 if reason.startswith('component-index') else 400) from None


# ---- 路由分发 ----

def _choice(query, name, allowed, default=None):
    raw = (query.get(name, [None])[0] or '').strip().lower()
    if not raw:
        if default is None:
            raise ToolError('INVALID_ARGUMENT', f'{name} 必须是: {" / ".join(sorted(allowed))}')
        return default
    if raw not in allowed:
        raise ToolError('INVALID_ARGUMENT', f'{name} 必须是: {" / ".join(sorted(allowed))}')
    return raw


def dispatch_catalog(query):
    kind = _choice(query, 'kind', {'capabilities', 'projects'})
    if kind == 'capabilities':
        return 'catalog.capabilities', {'capabilities': capabilities()}, []
    return 'catalog.projects', {'projects': project_catalog()}, []


def market_sentiment(query):
    guba = bool_param(query, 'guba', False)
    boards = query.get('boards', [None])[0]
    boards_filter = None
    if boards:
        boards = boards.strip()
        if not re.fullmatch(r'BK[0-9A-Za-z]{3,10}(?:,BK[0-9A-Za-z]{3,10})*', boards):
            raise ToolError('INVALID_SYMBOL', 'boards 必须是逗号分隔的板块代码（BK…，如 BK0433）')
        boards_filter = [s.strip().upper() for s in boards.split(',') if s.strip()]
    payload = run_service('情绪面', sentiment_service.report, guba=guba,
                          boards_filter=boards_filter,
                          timeout_ms=120000 if guba else 60000)
    # warnings 是 Envelope 保留字，payload 里的会被吞掉，显式走第三通道
    if isinstance(payload, dict):
        return payload, payload.pop('warnings', [])
    return payload, []


def market_decision(query):
    symbol = query.get('symbol', query.get('code', [None]))[0]
    if not symbol or not re.fullmatch(r'(?:sh|sz|bj)?[0-9]{6}', symbol, re.IGNORECASE):
        raise ToolError('INVALID_SYMBOL', 'symbol 必须是 6 位 A 股代码，可带 sh/sz/bj 前缀')
    kline = int_param(query, 'kline', 500, 60, 750)
    guba = bool_param(query, 'guba', False)
    boards = query.get('boards', [None])[0]
    boards_filter = None
    if boards:
        boards = boards.strip()
        if not re.fullmatch(r'BK[0-9A-Za-z]{3,10}(?:,BK[0-9A-Za-z]{3,10})*', boards):
            raise ToolError('INVALID_SYMBOL', 'boards 必须是逗号分隔的板块代码（BK…，如 BK0433）')
        boards_filter = [s.strip().upper() for s in boards.split(',') if s.strip()]
    try:
        payload = run_service('买卖决策审计', decision_service.audit, symbol, n=kline,
                              guba=guba, boards_filter=boards_filter, timeout_ms=150000)
    except decision_service.DecisionError as exc:
        return exc.envelope(), []
    except Exception as exc:                # noqa: BLE001  旧外壳把意外翻成 INTERNAL 信封
        return {'ok': False, 'errorCode': 'INTERNAL', 'message': f'{type(exc).__name__}: {exc}',
                'status': 500, 'retryable': True}, []
    if isinstance(payload, dict):
        return payload, payload.pop('warnings', [])
    return payload, []


def market_bottom(query):
    symbol = query.get('symbol', query.get('code', [None]))[0]
    if not symbol or not re.fullmatch(r'(?:sh|sz|bj)?[0-9]{6}', symbol, re.IGNORECASE):
        raise ToolError('INVALID_SYMBOL', 'symbol 必须是 6 位 A 股代码，可带 sh/sz/bj 前缀')
    budget = int_param(query, 'budget', 0, 0, 100_000_000)
    kline = int_param(query, 'kline', 500, 60, 750)
    try:
        payload = run_service('盘中低吸辅助', intraday_service.report, symbol,
                              budget=budget, kline_n=kline, timeout_ms=60000)
    except intraday_service.IntradayError as exc:
        return exc.envelope(), []
    if isinstance(payload, dict):
        return payload, payload.pop('warnings', [])
    return payload, []


def market_lowxi_analysis(query):
    """低吸三档分析（守护 App「低吸」页分析按钮）：短线 / 中线 / 长线。

    horizon=short（默认，沿用原行为）：日线级（下跌趋势中量能衰减 + MACD 反转）+ 分时威克夫（弹簧/二次测试/供给枯竭/上冲回落）+ 多周期均线体系门槛
    horizon=mid：周 K 趋势 + 威克夫中线阶段（吸筹/上涨/派发/下跌）+ 形态扫描 + 大盘相对强度 + 多周期均线体系计分
    horizon=long：月 K 合成 + 长均线（60/120/240 年线）+ 长期威克夫阶段 + PE_5y / PB_10y 历史分位
    均线体系=MA20/30/60/120/240（量化常用）：现价位置、多空排列与交叉动态作为短/中/长三档正式判据

    输出永远只是状态描述，不是买卖指令；最终决策按 ai/memory/user-investment-principles.md 原则。"""
    symbol = query.get('symbol', query.get('code', [None]))[0]
    if not symbol or not re.fullmatch(r'(?:sh|sz|bj)?[0-9]{6}', symbol, re.IGNORECASE):
        raise ToolError('INVALID_SYMBOL', 'symbol 必须是 6 位 A 股代码，可带 sh/sz/bj 前缀')
    horizon = _choice(query, 'horizon', {'short', 'mid', 'long'}, default='short')
    payload = run_service('低吸' + horizon + '档分析', lowxi_service.analyze, symbol, horizon,
                          timeout_ms=90000)
    if isinstance(payload, dict) and not payload.get('ok'):
        raise ToolError(payload.get('error') or 'ANALYSIS_FAILED',
                        payload.get('message') or '分析失败', 502, True)
    if isinstance(payload, dict):
        return payload, payload.pop('warnings', [])
    return payload, []


def market_chain(query):
    """石化链价差指数（PTA—聚酯链）：期货主连收盘价的确定性公式计算。

    口径：价差/比值只用主连日K收盘序列（同一口径、可算分位）；夜盘快照单列参考。
    主连换月跳变由 rollGuard 标记并从统计中剔除。输出是价差状态，不是买卖指令。"""
    window = int_param(query, 'window', 250, 60, 750)
    history = bool_param(query, 'history', False)
    payload = run_service('石化链价差', chain_service.report, window=window, history=history,
                          timeout_ms=60000)
    if isinstance(payload, dict) and payload.get('ok') is False:
        raise ToolError(payload.get('error') or 'CHAIN_SPREAD_FAILED',
                        payload.get('message') or '石化链价差计算失败', 502, True)
    if isinstance(payload, dict):
        return payload, payload.pop('warnings', [])
    return payload, []


def market_etf(query):
    """ETF 动向（宽基指数 ETF 份额/主力资金/成交额，日级）。

    份额=交易所最新披露总份额（T+1，push2 快照）；净申购估算依赖本地 etf.db 份额日序列
    （定时任务每工作日收盘后积累，冷启动返回 null 并给 warning）；主力=超大单+大单净额
    （东财口径，资金归属不可唯一判定）。输出是状态描述，非买卖指令。"""
    symbols = (query.get('symbols', [''])[0] or '').strip()
    codes = ''
    if symbols:
        bare = [s.strip().lower() for s in symbols.split(',') if s.strip()]
        if not all(re.fullmatch(r'(?:sh|sz)?[0-9]{6}', c) for c in bare):
            raise ToolError('INVALID_SYMBOL', 'etf 的 symbols 必须是逗号分隔的 6 位 ETF 代码（可带 sh/sz 前缀）')
        codes = ','.join(c[-6:] for c in bare)
    days = int_param(query, 'days', 20, 5, 60)
    payload = run_service('ETF动向', etf_service.report, codes, days=days, timeout_ms=90000)
    if isinstance(payload, dict):
        return payload, payload.pop('warnings', [])
    return payload, []


def market_hengli(query):
    """恒力石化（600346）综合分析：石化链价差 + 短/中/长三档（含威克夫分时+多周期均线体系）+ 机构五档评级。

    均线体系（MA20/30/60/120/240）为正式判据：短线深度偏空强制偏弱、中线偏多/偏空计 ±2 分、长线以年线 MA240 定牛熊。
    结论是三档 verdict、链价差分位与最新财报业绩的确定性加权
    （短0.15/中0.25/长0.25/链0.15/业绩0.20，对可用腿归一），
    按评分映射为买入/增持/持有/减持/卖出（conclusion.rating），
    评级仍是算法状态描述，不是买卖指令。"""
    window = int_param(query, 'window', 250, 60, 750)
    payload = run_json_command('hengli_report.py', ['--window', str(window)],
                               '恒力石化综合分析', timeout_ms=300000)
    if isinstance(payload, dict) and payload.get('ok') is False:
        raise ToolError(payload.get('error') or 'HENGLI_FAILED',
                        payload.get('message') or '恒力石化综合分析失败', 502, True)
    if isinstance(payload, dict):
        return payload, payload.pop('warnings', [])
    return payload, []


def market_muyuan(query):
    """牧原股份（002714）综合分析：生猪链（猪粮比/猪料比）+ 短/中/长三档（含威克夫分时+多周期均线体系）+ 机构五档评级。

    与恒力石化共用 stock_report_core.py：均线体系（MA20/30/60/120/240）作正式判据进入三档，
    三档 verdict 与产业链分位的确定性加权
    （短0.15/中0.25/长0.25/链0.15/业绩0.20，对可用腿归一），
    按评分映射买入/增持/持有/减持/卖出（conclusion.rating），
    评级仍是算法状态描述，不是买卖指令。
    另输出猪周期观察段（pigCycle，事实不进评分）：生猪期货期限结构（新浪在册月合约，
    远月升水=市场对未来猪价预期上行）+ 生猪现货价（外三元全国日均价，玄田数据/akshare 同源，
    日更，含近20日变动、一年分位与现货期货基差）+ 最近月度销售简报（销量/均价/能繁母猪存栏，公司公告口径）。"""
    window = int_param(query, 'window', 250, 60, 750)
    payload = run_json_command('muyuan_report.py', ['--window', str(window)],
                               '牧原股份综合分析', timeout_ms=300000)
    if isinstance(payload, dict) and payload.get('ok') is False:
        raise ToolError(payload.get('error') or 'MUYUAN_FAILED',
                        payload.get('message') or '牧原股份综合分析失败', 502, True)
    if isinstance(payload, dict):
        return payload, payload.pop('warnings', [])
    return payload, []


def market_diantou(query):
    """电投能源（002128）综合分析：煤电铝链（动力煤+沪铝）+ 短/中/长三档 + 业绩 + 机构五档评级。

    煤电铝一体化资源股：产业链位由产品价格趋势替代——动力煤（煤炭主业产品价格，高位=盈利弹性强）
    + 沪铝主连（电解铝新增长点产品价格），分位越高趋势越强（动人口径）；
    同时接业绩腿（fundamental.py 最新财报净利方向定腿+营收同比辅助），链与业绩两腿并进评分。
    与恒力/牧原共用 stock_report_core：均线体系（MA20/30/60/120/240）作正式判据进入三档，
    三档 verdict 与链/业绩分位确定性加权（短0.15/中0.25/长0.25/链0.15/业绩0.20，对可用腿归一），
    另输出抄底区间判定段（不参与评分）：动力煤周期低位+止跌 × 距年线/250日高折价 × 量能衰竭。
    评级仍是算法状态描述，不是买卖指令。"""
    window = int_param(query, 'window', 250, 60, 750)
    payload = run_json_command('diantou_report.py', ['--window', str(window)],
                               '电投能源综合分析', timeout_ms=300000)
    if isinstance(payload, dict) and payload.get('ok') is False:
        raise ToolError(payload.get('error') or 'DIANTOU_FAILED',
                        payload.get('message') or '电投能源综合分析失败', 502, True)
    if isinstance(payload, dict):
        return payload, payload.pop('warnings', [])
    return payload, []


MARKET_KINDS = {
    'quote': market_quote,
    'global': lambda q: market_script('global_quote.py', q),
    'gold': lambda q: market_script('gold_quote.py', q),
    'sox': lambda q: market_script('sox_quote.py', q),
    'announcement': market_announcement,
    'financial': market_financial,
    'sentiment': market_sentiment,
    'decision': market_decision,
    'bottom': market_bottom,
    'lowxi-analysis': market_lowxi_analysis,
    'chain': market_chain,
    'etf': market_etf,
    'hengli': market_hengli,
    'muyuan': market_muyuan,
    'diantou': market_diantou,
}


def dispatch_market(query):
    kind = _choice(query, 'kind', set(MARKET_KINDS))
    result = MARKET_KINDS[kind](query)
    if isinstance(result, tuple):
        payload, warn = result
        return f'market.{kind}', payload, warn
    return f'market.{kind}', result, []


def dispatch_memory(query):
    """长期记忆只读检索（真相源 ai/memory，engramory 管辖写入口径）。

    工具面默认走精简档（lean=1）：老桥没升级也能拿到一篇一行/一段的结果；
    管理面（/api/v1/memory，App 用）不走这里，仍拿完整元数据。
    """
    if 'lean' not in query and 'whole' not in query:
        query = dict(query, lean=['1'])
    try:
        return memory.dispatch(query)
    except ValueError as exc:
        raise ToolError('INVALID_ARGUMENT', str(exc)) from None
    except FileNotFoundError as exc:
        raise ToolError('NOT_FOUND', f'记忆文件不存在: {exc}', 404) from None
    except OSError as exc:
        raise ToolError('MEMORY_UNAVAILABLE', f'记忆目录不可读: {exc}', 503, True) from None


def memory_call(op, body):
    """归档链路的记忆机械步骤（dupcheck/verify）：body 是 JSON 对象，只读不改文件。"""
    if not isinstance(body, dict):
        raise ToolError('INVALID_ARGUMENT', '请求体必须是 JSON 对象')
    try:
        return getattr(memory, op)(body)
    except ValueError as exc:
        raise ToolError('INVALID_ARGUMENT', str(exc)) from None
    except OSError as exc:
        raise ToolError('MEMORY_UNAVAILABLE', f'记忆目录不可读: {exc}', 503, True) from None


def archive_call(op, *args):
    """归档链路 /v1/archive/*：参数直接透传给 archive 对应函数，异常归一为工具错误码。"""
    try:
        return getattr(archive, op)(*args)
    except ValueError as exc:
        raise ToolError('INVALID_ARGUMENT', str(exc)) from None
    except FileNotFoundError as exc:
        raise ToolError('NOT_FOUND', str(exc), 404) from None
    except archive.DigestUnavailable as exc:
        raise ToolError('DIGEST_UNAVAILABLE', str(exc), 503, True) from None
    except OSError as exc:
        raise ToolError('ARCHIVE_LEDGER_IO', str(exc), 503, True) from None


def opencode_call(op, *args):
    """OpenCode 会话 /v1/opencode/*：异常归一为工具错误码；会话库读不到算临时故障。"""
    try:
        return getattr(opencode_sessions, op)(*args)
    except ValueError as exc:
        raise ToolError('INVALID_ARGUMENT', str(exc)) from None
    except FileNotFoundError as exc:
        raise ToolError('NOT_FOUND', f'会话不存在：{exc.args[0] if exc.args else ""}', 404) from None
    except OSError as exc:
        raise ToolError('DIGEST_UNAVAILABLE', f'OpenCode 会话操作失败: {exc}', 503, True) from None


def skill_call(op, *args):
    """技能库 /v1/skill/*：异常归一为工具错误码；错误消息只含技能名，不回显路径。"""
    try:
        return getattr(skill_store, op)(*args)
    except ValueError as exc:
        raise ToolError('INVALID_ARGUMENT', str(exc)) from None
    except FileNotFoundError as exc:
        raise ToolError('NOT_FOUND', f'技能不存在：{exc.args[0] if exc.args else ""}', 404) from None
    except OSError as exc:
        raise ToolError('SKILL_IO', f'技能库读写失败: {exc}', 503, True) from None



def dispatch(method, path, query, body):
    """返回 (operation, payload, warnings)；未匹配路由抛 NOT_FOUND。"""
    if method == 'GET':
        if path == '/help':
            return 'system.help', tool_help(), []
        if path == '/health':
            return 'system.health', {'ok': True, 'live': True, 'ready': True, 'service': SERVICE_ID,
                                     'name': config.GATEWAY_NAME, 'version': SERVICE_VERSION,
                                     'daemonPid': os.getpid(), 'port': config.TOOL_PORT,
                                     'projects': list(PROJECTS)}, []
        if path == '/v1/catalog':
            return dispatch_catalog(query)
        if path == '/v1/schedule/tasks':
            payload = schedule.tasks_payload()
            return 'schedule.tasks.list', {'tasks': payload['tasks'],
                                           'serverTime': payload['serverTime'],
                                           'timeZone': payload['timeZone']}, []
        if path.startswith('/v1/schedule/tasks/'):
            job_id = path[len('/v1/schedule/tasks/'):]
            detail = schedule.task_detail(job_id)
            if detail is None:
                raise ToolError('NOT_FOUND', f'没有这个定时任务：{job_id}', 404)
            return 'schedule.tasks.detail', detail, []
        if path == '/v1/android/busy':
            return 'android.busy.list', busy_devices(), []
        if path == '/v1/market':
            return dispatch_market(query)
        if path == '/v1/bili':
            return bili_extract(query)
        if path == '/v1/search':
            warn, payload = search_web(query)
            return 'search.web', payload, warn
        if path == '/v1/search/fetch':
            warn, payload = search_fetch(query)
            return 'search.fetch', payload, warn
        if path == '/v1/search/status':
            warn, payload = search_status(query)
            return 'search.status', payload, warn
        if path == '/v1/search/all':
            # 统一检索：本地六源一次搜完（不是联网搜索，联网走 /v1/search）
            q = (query.get('q', [''])[0] or '').strip()
            if not q:
                raise ToolError('INVALID_ARGUMENT', 'q 不能为空：要给检索词（按空白拆词，每个词都要出现）', 400)
            try:
                sources = search_all.parse_sources(query.get('source'))
            except ValueError as exc:  # 未知类型要明确报错，不静默回空
                raise ToolError('INVALID_ARGUMENT', str(exc), 400) from exc
            try:
                payload = search_all.search(q, int_param(query, 'perSource', 3, 1, 10),
                                            sources, query.get('tags'),
                                            detail=flag_param(query, 'detail'))
            except ValueError as exc:  # 例如只给了 #标签、没有检索词
                raise ToolError('INVALID_ARGUMENT', str(exc), 400) from exc
            # warnings 是 Envelope 保留键，留在 payload 里会被平铺逻辑丢掉（MCP 还会剥掉 data），
            # 单源报错与总量裁剪的提示就永远送不到 AI；提到信封层输出。
            return 'search.all', payload, payload.pop('warnings', [])
        if path == '/v1/memory':
            return dispatch_memory(query)
        if path == '/v1/archive/digest':
            max_msgs = int_param(query, 'maxMessages', 200, 1, 500)
            sid = (query.get('sessionId', [''])[0] or '').strip()
            return 'archive.digest', archive_call('digest', sid, max_msgs), []
        if path == '/v1/archive/ledger':
            return 'archive.ledger', archive_call('ledger_get'), []
        if path == '/v1/opencode/sessions':
            return 'opencode.sessions.list', {'sessions': opencode_call('list_sessions')}, []
        if path == '/v1/dreams':
            limit = int_param(query, 'limit', 60, 1, 400)
            return 'dreams.list', dreams.list_reports(limit), []
        if path.startswith('/v1/dreams/'):
            day = urllib.parse.unquote(path[len('/v1/dreams/'):])
            try:
                return 'dreams.get', dreams.read(day), []
            except ValueError as exc:
                raise ToolError('INVALID_ARGUMENT', str(exc)) from None
            except FileNotFoundError as exc:
                raise ToolError('NOT_FOUND', str(exc), 404) from None
        if path == '/v1/opencode/session/digest':
            max_msgs = int_param(query, 'maxMessages', 200, 1, 500)
            sid = (query.get('sessionId', [''])[0] or '').strip()
            return 'opencode.session.digest', opencode_call('digest', sid, max_msgs), []
        if path == '/v1/secret':
            return 'secret.list', secret_list(), []
        if path.startswith('/v1/secret/'):
            return 'secret.get', secret_get(path[len('/v1/secret/'):]), []
        if path == '/v1/docs':
            return 'docs.list', docs_catalog(), []
        if path.startswith('/v1/docs/'):
            doc_id = urllib.parse.unquote(path[len('/v1/docs/'):])
            try:
                section = (query.get('section', [''])[0] or '').strip()
                if section:
                    return 'docs.get', documents.section(doc_id, section), []
                if flag_param(query, 'outline'):
                    return 'docs.get', documents.outline(doc_id), []
                if flag_param(query, 'lean'):
                    heads = documents.outline(doc_id)
                    payload = {'ok': True, 'id': doc_id, 'title': heads['title'],
                               'outline': heads['outline'], 'outlineTotal': heads['outlineTotal'],
                               'hint': '按 section=标题 取一段；要整篇传 full=true'}
                    # 第一条标题通常是 H1 书名，会把全篇包进来：从第二条起给第一段正文
                    for head in heads['outline'][1:] or heads['outline']:
                        seg = documents.section(doc_id, head['heading'], limit=3000)
                        if seg['markdown'].strip():
                            payload.update({'section': seg['heading'], 'markdown': seg['markdown'],
                                            'nextHeading': seg['nextHeading']})
                            break
                    return 'docs.get', payload, []
                doc = documents.read(doc_id)
                # 分页：整篇动辄上万字，一次全塞进上下文只会把真正要看的那句冲掉
                size = int_param(query, 'maxChars', 8000, 500, 20000)
                start = int_param(query, 'offset', 0, 0, 10 ** 7)
                text = doc['markdown']
                piece = text[start:start + size]
                end = start + len(piece)
                return 'docs.get', {
                    'ok': True,
                    'id': doc['id'],
                    'title': doc['title'],
                    'markdown': piece,
                    'offset': start,
                    'nextOffset': end if end < len(text) else None,
                    'truncated': end < len(text),
                    'totalChars': len(text),
                }, []
            except ValueError as exc:
                reason = str(exc)
                raise ToolError('NOT_FOUND' if reason == 'not-found' else 'INVALID_ARGUMENT',
                                '读不到这份文档：' + doc_id, 404 if reason == 'not-found' else 400) from None
        if path.startswith('/v1/api-doc/'):
            module = urllib.parse.unquote(path[len('/v1/api-doc/'):])
            text = api_doc_md.module_md(module)
            if text is None:
                raise ToolError('NOT_FOUND', '没有这个接口文档模块：' + module, 404)
            return 'api_doc.get', {'ok': True, 'module': module, 'markdown': text,
                                   'bytes': len(text.encode('utf-8'))}, []
        if path == '/v1/components':
            return 'components.list', _components_call(components.listing), []
        if path.startswith('/v1/components/'):
            name = urllib.parse.unquote(path[len('/v1/components/'):])
            return 'components.get', _components_call(lambda: components.get(name)), []
        if path == '/v1/skill':
            return 'skill.list', skill_call('list_skills'), []
        if path.startswith('/v1/skill/'):
            name = urllib.parse.unquote(path[len('/v1/skill/'):])
            section = (query.get('section', [''])[0] or '').strip()
            if section:
                return 'skill.get', skill_call('section_skill', name, section), []
            if flag_param(query, 'outline'):
                return 'skill.get', skill_call('outline_skill', name), []
            return 'skill.get', skill_call('get_skill', name), []
    elif method == 'POST':
        if path == '/v1/practice/exam/inspect':
            source = str(body.get('path') or '').strip()
            if not source:
                raise ToolError('INVALID_ARGUMENT', 'path 必填')
            # 真题导入工具只允许访问文稿目录内的军队文职资料，避免把任意本机文件暴露给工具面。
            allowed_root = (pathlib.Path.home() / 'Documents' / '军队文职').resolve()
            candidate = pathlib.Path(source).expanduser().resolve()
            try:
                candidate.relative_to(allowed_root)
            except ValueError:
                raise ToolError('FORBIDDEN', 'path 必须位于文稿/军队文职目录内') from None
            try:
                return 'practice.exam.inspect', exam_import.inspect(candidate, bool(body.get('includePages')), int(body.get('maxPageChars', 12000))), []
            except (ValueError, RuntimeError) as exc:
                raise ToolError('INVALID_ARGUMENT', str(exc)) from None
        if path == '/v1/practice/exam/parse':
            source = str(body.get('path') or '').strip()
            answer_source = str(body.get('answerPath') or '').strip()
            count = body.get('questionCount')
            if not source or not answer_source or not count:
                raise ToolError('INVALID_ARGUMENT', 'path、answerPath、questionCount 必填')
            allowed_root = (pathlib.Path.home() / 'Documents' / '军队文职').resolve()
            candidates = [pathlib.Path(source).expanduser().resolve(), pathlib.Path(answer_source).expanduser().resolve()]
            for candidate in candidates:
                try:
                    candidate.relative_to(allowed_root)
                except ValueError:
                    raise ToolError('FORBIDDEN', 'PDF 路径必须位于文稿/军队文职目录内') from None
            try:
                return 'practice.exam.parse', exam_import.parse_exam(candidates[0], candidates[1], int(count), body.get('multiStart'), bool(body.get('includePageImages', True))), []
            except (ValueError, RuntimeError) as exc:
                raise ToolError('INVALID_ARGUMENT', str(exc)) from None
        if path == '/v1/practice/exam/page-images':
            source = str(body.get('path') or '').strip()
            if not source:
                raise ToolError('INVALID_ARGUMENT', 'path 必填')
            allowed_root = (pathlib.Path.home() / 'Documents' / '军队文职').resolve()
            candidate = pathlib.Path(source).expanduser().resolve()
            try:
                candidate.relative_to(allowed_root)
            except ValueError:
                raise ToolError('FORBIDDEN', 'path 必须位于文稿/军队文职目录内') from None
            try:
                return 'practice.exam.page_images', exam_import.extract_page_images(candidate, body.get('page'), int(body.get('maxImages', 20))), []
            except (ValueError, RuntimeError, TypeError) as exc:
                raise ToolError('INVALID_ARGUMENT', str(exc)) from None
        if path == '/v1/android/pair':
            return 'android.pair', pair_android_device(body), []
        if path == '/v1/android/reconnect':
            return 'android.reconnect', reconnect_wireless_devices(
                force=bool_body(body, 'force', True)), []
        if path == '/v1/android/build':
            payload = build_project(body)
            warnings = []
            if payload.get('skippedDevices'):
                warnings.append({'code': 'DEVICE_BUSY_SKIPPED',
                                 'message': '繁忙设备已跳过安装: '
                                            + ', '.join(s['deviceSerial'] for s in payload['skippedDevices'])})
            return 'android.build-install', payload, warnings
        if path == '/v1/android/busy':
            return 'android.busy.set', set_busy(body), []
        if path == '/v1/diagram/render':
            quality = str(body.get('quality') or 'standard').strip().lower()
            if quality not in ('standard', 'showcase'):
                raise ToolError('INVALID_ARGUMENT', 'quality 只能是 standard 或 showcase')
            try:
                payload = diagrams.render(str(body.get('type') or ''), body.get('candidate'),
                                          body.get('slug') or '', quality)
            except diagrams.RenderError as exc:
                # 逐码字面量重抛：契约扫描只认字面量码，动态转发会被判成未登记
                if exc.code == 'DRAW_UNSUPPORTED_TYPE':
                    raise ToolError('DRAW_UNSUPPORTED_TYPE', exc.message, exc.status) from None
                if exc.code == 'DRAW_BAD_CANDIDATE':
                    raise ToolError('DRAW_BAD_CANDIDATE', exc.message, exc.status) from None
                if exc.code == 'DRAW_ENGINE_MISSING':
                    raise ToolError('DRAW_ENGINE_MISSING', exc.message, exc.status) from None
                if exc.code == 'DRAW_TIMEOUT':
                    raise ToolError('DRAW_TIMEOUT', exc.message, exc.status) from None
                raise ToolError('DRAW_FAILED', exc.message, exc.status) from None
            payload['open'] = diagrams.open_location(payload['id'])
            return 'diagram.render', payload, []
        if path == '/v1/git/sync':
            return 'git.sync', git_sync(body), []
        if path.startswith('/v1/secret/'):
            return 'secret.set', secret_store(path[len('/v1/secret/'):], body), []
        if path.startswith('/v1/skill/'):
            seg = urllib.parse.unquote(path[len('/v1/skill/'):])
            if seg.endswith('/delete'):
                return 'skill.delete', skill_call('delete_skill', seg[:-len('/delete')],
                                                  body.get('confirm')), []
            return 'skill.set', skill_call('set_skill', seg, body.get('content')), []
        if path == '/v1/memory/dupcheck':
            return 'memory.dupcheck', memory_call('dupcheck', body), []
        if path == '/v1/memory/verify':
            return 'memory.verify', memory_call('verify', body), []
        if path == '/v1/memory/audit':
            return 'memory.audit', memory_call('audit', body), []
        if path == '/v1/memory/write':
            return 'memory.write', memory_call('write', body), []
        if path == '/v1/archive/ledger':
            archive_body = body if isinstance(body, dict) else {}
            if bool_body(archive_body, 'remove', False):
                return 'archive.ledger.remove', archive_call(
                    'ledger_remove', archive_body.get('sessionId')), []
            note = archive_body.get('note')
            if note is not None and not isinstance(note, str):
                raise ToolError('INVALID_ARGUMENT', 'note 必须是字符串')
            return 'archive.ledger.add', archive_call(
                'ledger_add', archive_body.get('sessionId'),
                archive_body.get('memoryFiles'), note or ''), []
        if path == '/v1/opencode/session/delete':
            body = body if isinstance(body, dict) else {}
            sid = str(body.get('sessionId') or '').strip()
            if not sid:
                raise ToolError('INVALID_ARGUMENT', 'sessionId 必填')
            return 'opencode.session.delete', opencode_call('delete_session', sid), []
    raise ToolError('NOT_FOUND', '找不到接口', 404)


class ToolPlaneHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *_):
        return

    def _redact(self, path, req_in, out):
        """敏感接口（密钥/vault）不落盘请求/响应原文，避免密钥进日志。"""
        if 'secret' not in path.lower() and 'vault' not in path.lower():
            return req_in, out
        return {'_redacted': True}, {'_redacted': True}

    def _access_log(self, url, status, client, req_in, out):
        api_usage.record(self.command, url, '本机' if util.peer_via(client) == 'local' else util.peer_via(client))
        req_in, out = self._redact(url, req_in, out)
        util.write_api_record(config.TOOL_PORT, self.command, url, req_in, status, out,
                              via=util.peer_via(client))

    def _write_json(self, code, value, rid):
        raw = json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('X-Request-Id', rid or value.get('requestId') or '')
        # CORS 从通配收紧为白名单回显（2026-09-14 审计）：Origin 在 _handle 入口已验
        # （外部来源 403），这里只回显自有来源并带 Vary，防止缓存串源。
        origin = control.request_origin(self.headers)
        if origin:
            self.send_header('Access-Control-Allow-Origin', origin)
            self.send_header('Access-Control-Allow-Headers', 'Content-Type, X-Request-Id')
            self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
            self.send_header('Access-Control-Allow-Credentials', 'false')
            self.send_header('Vary', 'Origin')
            if self.headers.get('Access-Control-Request-Private-Network'):
                # Chrome 私网访问预检（本机页面调本机端口会带上）：白名单已过滤，直接放行
                self.send_header('Access-Control-Allow-Private-Network', 'true')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        if code != 204:
            self.wfile.write(raw)

    def _read_body(self):
        raw = (self.headers.get('Content-Length') or '0').strip()
        try:
            length = int(raw)
        except ValueError:
            self.close_connection = True
            raise ToolError('INVALID_JSON', 'Content-Length 非法', 400)
        if length < 0:
            # 负数会让 rfile.read(-1) 在 keep-alive 连接上永久阻塞（2026-09-14 审计）
            self.close_connection = True
            raise ToolError('INVALID_JSON', 'Content-Length 非法', 400)
        if length > MAX_BODY:
            self.close_connection = True  # 超限不回读正文，残余字节会串乱下一请求，必须断链
            raise ToolError('BODY_TOO_LARGE', '请求体过大', 413)
        data = self.rfile.read(length) if length else b''
        if not data:
            return {}
        try:
            return json.loads(data.decode('utf-8'))
        except (ValueError, UnicodeDecodeError):
            raise ToolError('INVALID_JSON', 'JSON 格式错误', 400)

    def _handle(self):
        url = self.path
        parsed = urllib.parse.urlparse(url)
        rid = None
        status = 200
        req_in = {'query': dict(urllib.parse.parse_qs(parsed.query, keep_blank_values=True))}
        out = None
        # 浏览器跨站拦截：带 Origin 的请求只认自有来源（回环/局域网/隧道地址的任意端口）。
        # /v1/* 虽已限回环，但用户浏览器里任意网页同样在回环上——通配 CORS 等于对全网页
        # 开放了无鉴权的构建/重启/改档能力（2026-09-14 审计）。原生 App/curl 无 Origin，不受影响。
        if control.request_origin(self.headers) == '':
            status = 403
            out = fail(f"{self.command} {util.redact_url(url)}", None,
                       ToolError('CROSS_ORIGIN_FORBIDDEN', '跨站浏览器请求被拒绝：只允许本机自有页面来源', 403))
            self._access_log(url, status, self.client_address[0], req_in, out)
            self._write_json(403, out, None)
            return
        try:
            rid = request_id(self.headers)
            if self.command == 'OPTIONS':
                status = 204
                self._access_log(url, status, self.client_address[0], {}, {})
                self._write_json(204, {}, rid)
                return
            if self.command not in ('GET', 'POST'):
                raise ToolError('NOT_FOUND', '找不到接口', 404)
            body = self._read_body() if self.command == 'POST' else {}
            if not isinstance(body, dict):
                raise ToolError('INVALID_JSON', 'JSON 格式错误', 400)
            if self.command == 'POST':
                req_in['body'] = body
            operation, payload, warnings = dispatch(self.command, parsed.path, req_in['query'], body)
            out = envelope(operation, rid, payload, warnings)
            self._access_log(url, status, self.client_address[0], req_in, out)
            self._write_json(200, out, rid)
        except Exception as exc:  # noqa: BLE001 — 统一转 Envelope 错误
            status = exc.status if isinstance(exc, ToolError) else 500
            out = fail(f"{self.command} {util.redact_url(url)}", rid, exc)
            self._access_log(url, status, self.client_address[0], req_in, out)
            try:
                self._write_json(status, out, rid)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                # 客户端超时断开时不再制造第二个 500/Traceback，原始构建错误已在 out 中记录。
                self.close_connection = True

    def do_GET(self):
        self._handle()

    def do_POST(self):
        self._handle()

    def do_OPTIONS(self):
        self._handle()


def _is_loopback(peer):
    """工具路由来源闸门：仅本机回环可调（IPv4 回环整段与 IPv6 回环）。"""
    return bool(peer) and (peer.startswith(config.LOOPBACK_V4_PREFIX)
                           or peer in ('::1', '[::1]'))


class GatewayHandler(ToolPlaneHandler, control.Handler):
    """8888 单监听双面路由（2026-09-06 端口统一）。

    - /v1/* 与 GET /health → 工具面逻辑，且仅本机回环来源可调（403 LOOPBACK_ONLY）；
    - GET /health → 工具面心跳（含 daemonPid；快照请用 /status）；
    - GET /help → 合并自述：管理面文档为骨架，工具面自述整体挂在 tools 键；
    - 其余（/、/status、/api/*、/.well-known/guard.json）→ 管理面逻辑。
    """

    def _handle(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if path.startswith('/v1/') or path == '/health':
            if not _is_loopback(self.client_address[0] if self.client_address else ''):
                # 2026-09-09 低吸集成：只读行情对允许清单内的安卓设备开放（GET /v1/market），
                # 其余工具路由（构建/更新/记忆等）仍仅本机回环可调
                query = urllib.parse.parse_qs(parsed.query)
                device = self.headers.get('X-Android-ID', '') or query.get('android_id', [''])[0]
                remote_ok = (self.command == 'GET' and path == '/v1/market'
                             and files.allowed_device(device))
                if not remote_ok:
                    try:
                        rid = request_id(self.headers)
                    except ToolError:
                        rid = None  # 非法 X-Request-Id 不能让 403 分支抛异常断链：拒绝本身比回显请求号重要
                    out = fail(f'{self.command} {util.redact_url(self.path)}', rid,
                               ToolError('LOOPBACK_ONLY', '工具路由（/v1/*）仅本机回环可调', 403))
                    self._access_log(self.path, 403, self.client_address[0],
                                     {'query': dict(urllib.parse.parse_qs(parsed.query, keep_blank_values=True))}, out)
                    self._write_json(403, out, rid)
                    return
            super()._handle()
            return
        if path in ('/help', '/api/v1/help'):
            # /api/v1/help 别名必须与 /help 同语义（HELP 承诺"见 GET /help"，
            # 曾漏接导致别名只回管理面段落、无 tools 键，2026-09-14 审计）。
            try:
                self._help_union()
            except Exception as exc:  # noqa: BLE001 — 与管理面同纪律：任何异常都回 JSON
                try:
                    self.send_json({'ok': False, 'error': 'internal-error', 'message': str(exc)}, 500)
                except OSError:
                    pass
            return
        if self.command == 'GET':
            control.Handler.do_GET(self)
            return
        if self.command == 'POST':
            control.Handler.do_POST(self)
            return
        super()._handle()  # OPTIONS：工具面统一 204 CORS 预检

    def _help_union(self):
        """合并自述：先过管理面设备白名单（非回环需 X-Android-ID），再拼工具面段落。"""
        if self._cross_origin_denied():
            return
        parsed = urllib.parse.urlparse(self.path)
        if self._device_denied(urllib.parse.parse_qs(parsed.query)):
            return
        doc = control.control_help()
        doc['tools'] = tool_help()
        self.send_json(doc)
