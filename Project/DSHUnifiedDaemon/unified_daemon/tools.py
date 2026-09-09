"""工具面（8888 单监听内的 /v1/* 路由，仅本机回环可调）：dsh-gateway 的工具面，
由原 tool-service.js 合并进守护进程，2026-09-06 起与管理面共用 8888 端口（单监听双面）。

保持与旧 Node 实现完全一致的行为契约（AI 插件 dsh-tool-service.mjs 无感知）：
- Envelope schemaVersion '1.1'：ok/requestId/operation/service/fetchedAt/data/warnings/error，
  成功时 payload 平铺进顶层；错误时不平铺、operation 为 "METHOD /path"。
- 成功 HTTP 200；错误码/消息/状态码逐条对齐；X-Request-Id 回传。
- 安全边界从"端口隔离"改为"路由+来源闸门"：/v1/* 只允许本机回环来源调用，
  局域网/公网来源访问 /v1/* 一律 403；长任务（构建/更新/行情）都在请求线程内 spawn+超时，
  不阻塞监督循环。
"""
import hashlib
import http.server
import json
import os
import pathlib
import platform
import re
import secrets
import subprocess
import threading
import time
import urllib.parse

from . import archive, config, control, memory, util

SCHEMA_VERSION = '1.1'
SERVICE_ID = config.GATEWAY_NAME  # Envelope 身份字段：dsh-gateway（schema const 同步，插件不校验）
SERVICE_VERSION = config.GATEWAY_VERSION  # 与守护共用同一版本号（统一身份）
STARTED_AT = time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime()) + 'Z'
PRESETS_ROOT = config.PRESET_ROOT  # 线上默认 ~/.dsh/.agent-presets；演练用 DSH_PRESET_ROOT 指向临时目录
DSH_ROOT = config.BASE / 'dsh'  # Harness 安装目录（npm 更新与运行对象），不再是脚本/契约的存放地
STOCK_SCRIPTS = config.MARKET_SCRIPTS  # 行情抓取脚本随实现同项目（scripts/market）
MAX_BODY = 1024 * 1024
NODE_BIN = config.NODE_BIN
VAULT_FILE = config.VAULT_FILE  # 配置存档（模型/隧道重要信息）落盘文件；测试用 DSH_VAULT_FILE 覆写
NOTE_MAX = 4000
SOURCE_MAX = 200

def _device_aliases():
    """友好名 → adb 传输名。设备列表本就动态探测，这里只是别名表；
    真机标识不写死：默认值仅为本机便利，可用 DSH_DEVICE_ALIASES='alias=transport,...' 覆盖或追加。"""
    out = {'lbzz': 'adb-7PZHLB6DQKXWYDJN-mnJNt3._adb-tls-connect._tcp'}
    for pair in os.environ.get('DSH_DEVICE_ALIASES', '').split(','):
        if '=' in pair:
            key, value = pair.split('=', 1)
            if key.strip() and value.strip():
                out[key.strip()] = value.strip()
    return out


DEVICE_ALIASES = _device_aliases()
PROJECTS = {
    'harness': {'name': 'Harness Android 壳', 'root': str(pathlib.Path.home() / 'Library' / 'Application Support' / 'DeepSeekHarness' / 'ai' / 'Project' / 'Harness'),
                'apk': 'app/build/outputs/apk/debug/app-debug.apk',
                'build': [config.GRADLE_BIN, ':app:testDebugUnitTest',
                          ':app:assembleDebug', '--console=plain'],
                'packageName': 'com.lbzz.harness'},
    'practice': {'name': 'Practice 壳',
                 'root': str(pathlib.Path.home() / 'Library' / 'Application Support' / 'DeepSeekHarness' / 'ai' / 'Project' / 'practice'),
                 'script': 'shell/tools/build-macos-install.sh', 'apk': 'shell/PracticeShell.apk',
                 'packageName': 'com.practice.exam'},
    'service-manager': {'name': 'DSH 服务管理器',
                        'root': str(config.PROJECT_ROOT / 'DSHServiceManager'),
                        'script': 'build-install-debug.sh',
                        'apk': 'app/build/outputs/apk/debug/app-debug.apk',
                        'packageName': 'com.lbzz.servicemanager'},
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
    return f"dsh-{_base36(int(time.time() * 1000))}-{secrets.token_hex(4)}"


def request_id(headers):
    supplied = headers.get('X-Request-Id')
    if supplied is not None:
        if len(supplied) < 1 or len(supplied) > 200:
            raise ToolError('INVALID_REQUEST_ID', 'X-Request-Id 长度必须在 1..200')
        return supplied
    return new_request_id()


def now_iso():
    return time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime()) + f'.{int(time.time() * 1000) % 1000:03d}Z'


ENVELOPE_RESERVED = ('schemaVersion', 'ok', 'requestId', 'service', 'fetchedAt', 'error', 'warnings')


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

def run(command, args, cwd, env=None, timeout_ms=120000):
    merged = dict(os.environ)
    merged.setdefault('JAVA_HOME', config.JAVA_HOME_DEFAULT)
    merged.setdefault('ANDROID_HOME', config.ANDROID_HOME_DEFAULT)
    merged['PATH'] = f"{merged.get('PATH', '')}:{config.HOMEBREW_PREFIX}/bin"
    if env:
        merged.update(env)
    stdout, stderr, timed_out = '', '', False
    try:
        proc = subprocess.Popen([command, *args], cwd=str(cwd), env=merged,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, errors='replace')
    except OSError as exc:
        return {'ok': False, 'exitCode': None, 'signal': None, 'stdout': '', 'stderr': str(exc),
                'timedOut': False}
    try:
        stdout, stderr = proc.communicate(timeout=timeout_ms / 1000)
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


def run_node_cli(mode, timeout_ms, body=None):
    """调用项目内 scripts/update-dsh.js 的 CLI：--status / --update [--no-restart]。"""
    args = [str(config.UPDATE_SCRIPT), f'--{mode}']
    if mode == 'update' and body and body.get('restart') is False:
        args.append('--no-restart')
    result = run(NODE_BIN, args, config.PROJECT_ROOT, {'DSH_INSTALL_DIR': str(DSH_ROOT)}, timeout_ms)
    if result['timedOut']:
        raise ToolError('UPSTREAM_TIMEOUT', 'DSH 更新执行超时', 504, True)
    try:
        payload = json.loads(result['stdout'])
    except ValueError:
        raise ToolError('UPSTREAM_INVALID_JSON', 'update-dsh 返回格式无效', 502, True,
                        {'stderr': result['stderr'][:300]})
    if result['exitCode'] != 0:
        err = payload if isinstance(payload, dict) and payload.get('code') else {}
        raise ToolError(err.get('code', 'INSTALL_FAILED' if mode == 'update' else 'UPSTREAM_FAILED'),
                        err.get('message', 'update-dsh 执行失败'),
                        int(err.get('status', 500)), err.get('retryable') is True,
                        err.get('details'))
    return payload


# ---- 行情 ----

def market_quote(query):
    symbol = query.get('symbol', query.get('code', [None]))[0]
    if not symbol or not re.fullmatch(r'(?:sh|sz|bj)?[0-9]{6}', symbol, re.IGNORECASE):
        raise ToolError('INVALID_SYMBOL', 'symbol 必须是 6 位 A 股代码，可带 sh/sz/bj 前缀')
    analysis = bool_param(query, 'analysis', False)
    all_ = bool_param(query, 'all', False)
    intraday = bool_param(query, 'intraday', False)
    kline = int_param(query, 'kline', 60 if analysis else 0, 0, 120)
    args = [symbol]
    if all_ or analysis:
        args.append('--all')
    if intraday:
        args.append('--intraday')
    if kline > 0:
        args.extend(['--kline', str(kline)])
    payload = run_json_command('quote.py', args, 'A股行情')
    if analysis and isinstance(payload, dict):
        payload['analysisRequested'] = True
    return payload


def market_script(script, query):
    symbols = [s.strip() for s in (query.get('symbols', [''])[0] or '').split(',') if s.strip()]
    operation = {'global_quote.py': '全球指数', 'gold_quote.py': '上海金', 'sox_quote.py': 'SOX'}[script]
    return run_json_command(script, symbols if script == 'global_quote.py' else [], operation)


def market_announcement(query):
    symbol = query.get('symbol', query.get('code', [None]))[0]
    if not symbol or not re.fullmatch(r'[0-9]{6}', symbol):
        raise ToolError('INVALID_SYMBOL', 'symbol 必须是 6 位 A 股代码')
    count = int_param(query, 'count', 20, 1, 50)
    since = query.get('since', [None])[0]
    if since and not re.fullmatch(r'\d{4}-\d{2}-\d{2}', since):
        raise ToolError('INVALID_DATE', 'since 必须是 YYYY-MM-DD')
    args = [symbol, '--count', str(count)]
    if since:
        args.extend(['--since', since])
    return run_json_command('announcement.py', args, '公告')


# ---- Android 构建 / 安装 ----

_ADB_DEVICE_RE = re.compile(r'^(.+?)\s+(device|offline|unauthorized|recovery|sideload|bootloader|downloaded)(?:\s.*)?$')


def _physical_serial(transport):
    """物理序列号：同一台手机的多条传输（IP 直连 / mDNS 名）指向同一个序列号。"""
    out = run(config.ADB_BIN, ['-s', transport, 'shell', 'getprop', 'ro.serialno'],
              os.getcwd(), {}, 10000)
    serial = out['stdout'].strip() if out['ok'] else ''
    return serial or transport  # 读不到就用传输名兜底，宁多装一次也不漏装


def connected_devices(device_serial):
    """列出已连接且授权的设备，每台物理机只返回一条传输。
    传输名可能含空格（mDNS 序列号如 "adb-xxx (2)._adb-tls-connect._tcp"），
    逐行按行尾状态词解析，不按空白切列。"""
    requested = str(device_serial).strip().lower() if device_serial else ''
    resolved = DEVICE_ALIASES.get(requested, device_serial)
    listing = run(config.ADB_BIN, ['devices'], os.getcwd(), {}, 15000)
    if not listing['ok']:
        raise ToolError('ADB_UNAVAILABLE', listing['stderr'] or '无法读取 ADB 设备列表', 503, True)
    transports = []
    for line in listing['stdout'].splitlines()[1:]:
        line = line.strip()
        if not line or line.startswith('*') or line.startswith('List of'):
            continue
        match = _ADB_DEVICE_RE.match(line)
        if match and match.group(2) == 'device':
            transports.append(match.group(1).strip())
    by_serial, order = {}, []
    for transport in transports:
        serial = _physical_serial(transport)
        if serial not in by_serial:
            by_serial[serial] = transport
            order.append(serial)
    if resolved:
        if resolved in transports:
            return [resolved]
        if resolved in by_serial:  # 别名过期（mDNS 端口漂移）时按物理序列号找回
            return [by_serial[resolved]]
        raise ToolError('DEVICE_NOT_FOUND', f'设备未连接或未授权: {device_serial}', 409, True)
    if not order:
        raise ToolError('DEVICE_NOT_FOUND', '没有已连接且已授权的 Android 设备', 409, True)
    return [by_serial[serial] for serial in order]


def install_apk(project, device_serial):
    apk = pathlib.Path(project['root'], project['apk'])
    if not apk.exists():
        raise ToolError('ARTIFACT_NOT_FOUND', f"APK不存在: {project['apk']}", 500)
    devices = connected_devices(device_serial)
    installed, output, error = [], '', ''
    for serial in devices:
        # 安装只执行 APK 覆盖安装；严禁在工具服务里写入 Android 系统设置，
        # 特别是 accelerometer_rotation / user_rotation 等屏幕旋转开关。
        install = run(config.ADB_BIN, ['-s', serial, 'install', '-r', str(apk)],
                      project['root'], {}, 180000)
        output += install['stdout']
        error += install['stderr']
        if not install['ok']:
            raise ToolError('INSTALL_TIMEOUT' if install['timedOut'] else 'INSTALL_FAILED',
                            f"APK安装超时: {serial}" if install['timedOut'] else f"APK安装失败: {serial}",
                            504 if install['timedOut'] else 500, install['timedOut'],
                            {'deviceSerial': serial, 'exitCode': install['exitCode'],
                             'stderr': error[-2000:]})
        verify = run(config.ADB_BIN, ['-s', serial, 'shell', 'pm', 'path',
                                               project['packageName']], project['root'], {}, 15000)
        if not verify['ok'] or 'package:' not in verify['stdout']:
            raise ToolError('INSTALL_VERIFY_FAILED', f'安装校验失败: {serial}', 500, False,
                            {'deviceSerial': serial, 'exitCode': verify['exitCode'] or 1,
                             'stderr': error + (verify['stderr'] or f'安装校验失败: {serial}')})
        installed.append(_physical_serial(serial))  # 报物理序列号：一台手机一条记录，不再按传输重复计数
    return {'ok': True, 'installExitCode': 0, 'installedDeviceIds': installed,
            'stdout': output, 'stderr': error}


def build_project(args):
    pid = safe_part(args.get('project') or 'service-manager', 'project')
    project = PROJECTS.get(pid)
    if not project:
        raise ToolError('PROJECT_NOT_FOUND', f'不支持的项目: {pid}', 404)
    if project.get('build'):
        result = run(project['build'][0], project['build'][1:], project['root'], {}, 600000)
    else:
        env = {'PRACTICE_INSTALL_TARGET': 'none'} if pid == 'practice' else {}
        result = run('/bin/zsh', [str(pathlib.Path(project['root'], project['script'])),
                                  '--no-install'], project['root'], env, 600000)
    if not result['ok']:
        raise ToolError('BUILD_TIMEOUT' if result['timedOut'] else 'BUILD_FAILED',
                        'Android构建超时' if result['timedOut'] else 'Android构建失败',
                        504 if result['timedOut'] else 500, result['timedOut'],
                        {'exitCode': result['exitCode'], 'stderr': result['stderr'][-2000:]})
    install = install_apk(project, args.get('deviceSerial'))
    install.update({'project': pid, 'projectName': project['name'],
                    'artifact': {'kind': 'apk', 'relativePath': project['apk'], 'exists': True},
                    'buildExitCode': result['exitCode'], 'buildStdout': result['stdout'],
                    'buildStderr': result['stderr']})
    return install


# ---- 插件持久化 ----

# Cordis 加载器要求插件导出 apply（函数）或 default；缺形状的文件一旦登记，所有新建会话都会启动失败。
APPLY_SHAPE = re.compile(
    r'export\s+(?:async\s+)?function\s+apply\b'
    r'|export\s+const\s+apply\b'
    r'|export\s*\{[^}]*\bapply\b[^}]*\}'
    r'|export\s+default\b')


def plugin_shape_warnings(source):
    if not source or not source.strip():
        return []  # 空源码由 persist 直接拒绝，无需形状告警
    if APPLY_SHAPE.search(source):
        return []
    return [{'code': 'PLUGIN_MISSING_APPLY',
             'message': '插件源码没有 apply 导出，Cordis 加载时会抛 invalid plugin 并导致新建会话失败；'
                        '请补 export function apply(ctx) 或 export default 后再登记'}]


def persist_plugin(args):
    preset = safe_part(args.get('preset') or 'ai-agent', 'preset')
    tool_id = safe_part(args.get('toolId'), 'toolId')
    file_name = safe_part(args.get('fileName') or tool_id, 'fileName') + '.mjs'
    source = args.get('source')
    if not isinstance(source, str) or not source.strip():
        raise ToolError('INVALID_SOURCE', 'source 必须是非空 JavaScript 模块')
    if len(source) > MAX_BODY:
        raise ToolError('SOURCE_TOO_LARGE', 'source 超过大小限制', 413)
    dir_path = pathlib.Path(PRESETS_ROOT, preset).resolve()
    file_path = (dir_path / file_name).resolve()
    composition = (dir_path / 'agent.cordis.yml').resolve()
    if dir_path not in file_path.parents or dir_path not in composition.parents:
        raise ToolError('INVALID_PATH', '插件路径无效')
    if not composition.exists():
        raise ToolError('PRESET_NOT_FOUND', f'预设不存在: {preset}', 404)
    exists = file_path.exists()
    if exists and args.get('overwrite') is not True:
        raise ToolError('PLUGIN_EXISTS', f'插件文件已存在，需 overwrite=true: {file_name}', 409)
    tmp = pathlib.Path(f'{file_path}.tmp-{os.getpid()}-{int(time.time() * 1000)}')
    try:
        tmp.write_text(source, encoding='utf-8')
        os.chmod(tmp, 0o600)
        os.replace(tmp, file_path)
    except OSError as exc:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise ToolError('PLUGIN_WRITE_FAILED', str(exc), 500)
    text = composition.read_text(encoding='utf-8')
    marker = f'name: ./{file_name}'
    composition_updated = False
    if marker not in text:
        text += f'\n# Managed tool: {tool_id}\n- id: {tool_id}\n  name: ./{file_name}\n'
        # 原子替换：半截写入会损坏预设组合文件，后果是所有新建会话起不来（与插件文件同一套 tmp+replace）
        ct = pathlib.Path(f'{composition}.tmp-{os.getpid()}-{int(time.time() * 1000)}')
        try:
            ct.write_text(text, encoding='utf-8')
            os.chmod(ct, 0o600)
            os.replace(ct, composition)
        except OSError as exc:
            try:
                ct.unlink()
            except OSError:
                pass
            raise ToolError('PLUGIN_WRITE_FAILED', f'预设组合登记写入失败: {exc}', 500)
        composition_updated = True
    return {'preset': preset, 'toolId': tool_id, 'fileName': file_name, 'created': not exists,
            'overwritten': exists, 'compositionUpdated': composition_updated,
            'sourceSha256': hashlib.sha256(source.encode()).hexdigest()}


# ---- B 站视频内容提取 ----

def bili_extract(query):
    """GET /v1/bili：B 站视频元数据 + 字幕/音频转写。长任务：whisper 转写可到 13 分钟。"""
    target = (query.get('url', query.get('bv', [None]))[0] or '').strip()
    if not target:
        raise ToolError('INVALID_ARGUMENT', 'url 必填：BV 号、视频页 URL 或 b23.tv 短链')
    if len(target) > 500:
        raise ToolError('INVALID_ARGUMENT', 'url 超过 500 字符')
    if not config.BILI_SCRIPT.exists():
        raise ToolError('SCRIPT_MISSING', f'提取脚本缺失: {config.BILI_SCRIPT}', 500)
    result = run(config.PYTHON_BIN, [str(config.BILI_SCRIPT), target], config.BILI_SCRIPTS, {},
                 840000)
    if result['timedOut']:
        raise ToolError('UPSTREAM_TIMEOUT', 'B 站视频提取超时（840s 上限）', 504, True)
    if not result['stdout'].strip():
        raise ToolError('BILI_UPSTREAM', result['stderr'][:400] or 'B 站提取无输出', 502, True)
    try:
        payload = json.loads(result['stdout'])
    except ValueError:
        raise ToolError('UPSTREAM_INVALID_JSON', 'B 站提取返回格式无效', 502, True,
                        {'stderr': result['stderr'][:300]})
    if not isinstance(payload, dict):
        raise ToolError('UPSTREAM_INVALID_JSON', 'B 站提取返回格式无效', 502, True)
    if payload.get('ok') is False:
        raise ToolError(payload.get('errorCode') or 'BILI_UPSTREAM',
                        payload.get('message') or 'B 站提取失败',
                        int(payload.get('status') or 502),
                        payload.get('retryable') is True)
    warnings = [w for w in (payload.get('warnings') or []) if isinstance(w, str)]
    payload.pop('warnings', None)  # 拐进 Envelope 的 warnings 通道，payload 保持数据字段
    return warnings, payload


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
        if not isinstance(repo, str) or not re.fullmatch(r'[\w./-]{1,200}', repo):
            raise ToolError('INVALID_REPOS', f'仓库标识无效: {repo!r}')
    apply_changes = args.get('apply') is True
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
    if args.get('force') is True:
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
# 全部落在 VAULT_FILE（默认 ~/.dsh/config-vault.json，0600），历史数据挂在 categories 下。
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
    """保存某一分类的密钥/配置，整分类替换（同分类覆盖）。body {data, note?, source?}。"""
    _check_category(category)
    data = body.get('data')
    if not isinstance(data, (dict, list)):
        raise ToolError('INVALID_ARGUMENT', 'data 必须是对象或数组，且必填')
    note = _optional_text(body.get('note'), 'note', NOTE_MAX)
    source = _optional_text(body.get('source'), 'source', SOURCE_MAX)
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


# ---- 目录 / 健康 / 版本 ----

def gateway_self():
    """统一身份自述：两面共用的"这是什么"答案。"""
    return {
        'name': config.GATEWAY_NAME,
        'version': config.GATEWAY_VERSION,
        'pid': os.getpid(),
        'summary': 'DSH 本机网关：一个进程、一个监听面（8888）。管理路由（/help /status /api/*）对局域网开放；工具路由（/v1/*）仅本机回环可调，供 AI 工具使用。',
        'planes': {
            'tools': {'port': config.CONTROL_PORT, 'bind': config.CONTROL_HOST,
                      'routes': '/v1/*', 'audience': 'AI 工具（仅本机回环来源）',
                      'contract': 'Envelope schemaVersion 1.1（契约：toolplane/openapi.yaml）',
                      'help': '/help'},
            'control': {'port': config.CONTROL_PORT, 'bind': config.CONTROL_HOST,
                        'routes': '/status /api/* /help', 'audience': '局域网设备（Android 管理器，X-Android-ID 白名单）',
                        'contract': '自由 JSON（8888 契约冻结）',
                        'help': '/help'},
        },
    }


def tool_help():
    """工具面 /help：接口自述（AI 优先读这里）。"""
    return {
        'ok': True,
        'name': config.GATEWAY_NAME,
        'service': SERVICE_ID,
        'version': config.GATEWAY_VERSION,
        'base_url': f'http://127.0.0.1:{config.TOOL_PORT}',
        'conventions': {
            'envelope': '所有响应为 Envelope（schemaVersion 1.1）：成功时 data 平铺进顶层，错误时看 error{code,message,retryable}',
            'requestId': '可带 X-Request-Id 头（1..200 字符），响应原样回传',
            '文档': '机器可读契约见本项目 toolplane/openapi.yaml（Envelope schema：toolplane/schemas/envelope.schema.json）；POST 均有真实副作用',
            '管理面': '服务启停/日志走 8888 管理面：curl http://127.0.0.1:8888/help',
        },
        'routes': [
            {'method': 'GET', 'path': '/health', 'purpose': '综合健康检查（live+ready）'},
            {'method': 'GET', 'path': '/health/live', 'purpose': '存活探针'},
            {'method': 'GET', 'path': '/health/ready', 'purpose': '运行依赖就绪检查'},
            {'method': 'GET', 'path': '/help', 'purpose': '本自述'},
            {'method': 'GET', 'path': '/v1/system', 'purpose': '工具面信息，action=version 版本/出处、validate 契约自校验'},
            {'method': 'GET', 'path': '/v1/catalog', 'purpose': '能力/项目目录，kind=capabilities 或 projects'},
            {'method': 'GET', 'path': '/v1/dsh', 'purpose': 'Harness 运行状态'},
            {'method': 'POST', 'path': '/v1/dsh', 'purpose': '安装最新 Harness 并可选重启，body {restart?: bool}'},
            {'method': 'GET', 'path': '/v1/market', 'purpose': '行情，kind=quote/global/gold/sox/announcement/sentiment/decision'},
            {'method': 'GET', 'path': '/v1/bili', 'purpose': 'B站视频内容提取，url=BV号/视频页URL/短链；元数据+CC字幕或本机语音转写，长视频耗时可达十几分钟'},
            {'method': 'GET', 'path': '/v1/memory', 'purpose': '长期记忆只读检索（真相源 ai/memory），kind=index 全目录 / search&q= 检索 / doc&file= 取原文（可 tail=N）/ persona 人设区'},
            {'method': 'POST', 'path': '/v1/memory/dupcheck', 'purpose': '归档链路·写入前查重：body {facts:[候选事实文本]}，对现有记忆做文件名/关键词/逐字/CJK短语/索引行五通道比对，返回每条的命中与信号'},
            {'method': 'POST', 'path': '/v1/memory/verify', 'purpose': '归档链路·写入后校验：body {files:[.md文件名]}，机械规则（存在/frontmatter必备字段/type/updated=今天/正文非空/MEMORY.md已索引）逐项检查'},
            {'method': 'GET', 'path': '/v1/archive/sessions', 'purpose': '归档链路：归档会话清单+台账标记（是否已提炼/产出哪些记忆文件），一次拿全'},
            {'method': 'GET', 'path': '/v1/archive/digest', 'purpose': '归档链路：会话干净正文，sessionId 必填，maxMessages 1..500 默认200；自动剔除注入段（运行时上下文/压缩摘要/记忆召回）与重复消息'},
            {'method': 'GET', 'path': '/v1/archive/ledger', 'purpose': '归档链路：提炼台账（sessionId→产出的记忆文件），跨轮去重的事实源'},
            {'method': 'POST', 'path': '/v1/archive/ledger', 'purpose': '归档链路：写台账，body {sessionId, memoryFiles:[1..20个.md文件名], note?}；带 remove:true 时删除该会话条目'},
            {'method': 'POST', 'path': '/v1/archive/purge', 'purpose': '归档链路：批量删除已归档会话，body {sessionIds:[1..50]}；编排 查驻留→官方cancel→dsh-better delete→复核剩余，session-live 409 在此消化'},
            {'method': 'POST', 'path': '/v1/android/build', 'purpose': '构建并安装 APK，body {project, deviceSerial?}'},
            {'method': 'POST', 'path': '/v1/plugins/persist', 'purpose': '持久化 Agent 插件，body {toolId, source, overwrite?}'},
            {'method': 'POST', 'path': '/v1/git/sync', 'purpose': 'Git 资产盘点/提交/推送，body {repos:[别名或路径], apply:bool, message, force?}'},
            {'method': 'GET', 'path': '/v1/secret', 'purpose': '列出密钥库全部已保存分类'},
            {'method': 'GET', 'path': '/v1/secret/{category}', 'purpose': '读某分类密钥/配置，如 github、frp、llm'},
            {'method': 'POST', 'path': '/v1/secret/{category}', 'purpose': '写某分类密钥/配置，body {data, note?, source?}，整分类覆盖'},
        ],
    }


def version():
    payload = {'version': SERVICE_VERSION, 'startedAt': STARTED_AT,
               'node': f'python-{platform.python_version()} (embedded)', 'host': '127.0.0.1',
               'port': config.TOOL_PORT,
               'sourceProject': str(config.PROJECT_ROOT),
               'runtimeProject': str(DSH_ROOT)}
    payload.update(gateway_self())
    return payload


def ready():
    checks = {'node': os.path.exists(NODE_BIN), 'python': os.path.exists(config.PYTHON_BIN),
              'curl': os.path.exists('/usr/bin/curl'),
              'git': os.path.exists('/usr/bin/git'),
              'stockScripts': (STOCK_SCRIPTS / 'quote.py').exists(),
              'gitScript': config.GIT_SYNC_SCRIPT.exists(),
              'presetRoot': PRESETS_ROOT.exists()}
    checks['allCore'] = all(checks.values())
    return checks


def project_catalog():
    return [{'id': pid, 'name': p['name'], 'packageName': p['packageName'],
             'artifact': {'kind': 'apk', 'relativePath': p['apk'],
                          'exists': pathlib.Path(p['root'], p['apk']).exists()},
             'action': 'android.build-install'} for pid, p in PROJECTS.items()]


def capabilities():
    return [
        {'id': 'dsh.status', 'method': 'GET', 'path': '/v1/dsh', 'readOnly': True,
         'sideEffects': False},
        {'id': 'dsh.update', 'method': 'POST', 'path': '/v1/dsh', 'readOnly': False,
         'sideEffects': True, 'idempotent': 'best-effort'},
        {'id': 'market.query', 'method': 'GET', 'path': '/v1/market', 'readOnly': True,
         'sideEffects': False, 'params': {'kind': ['quote', 'global', 'gold', 'sox', 'announcement', 'sentiment', 'decision'],
                     'sentiment': {'guba': 'true|false（可选）', 'boards': '逗号分隔 BK 板块代码（可选）'},
                     'decision': {'symbol': '6位A股代码（必填）', 'kline': '箱体窗口交易日数，60-750，默认500',
                                  'guba': 'true|false（可选，附板块吧原料）', 'boards': '逗号分隔 BK 板块代码（可选自查）'}}},
        {'id': 'bili.extract', 'method': 'GET', 'path': '/v1/bili', 'readOnly': True,
         'sideEffects': False, 'params': {'url': 'BV号|视频页URL|b23.tv短链'}},
        {'id': 'memory.search', 'method': 'GET', 'path': '/v1/memory', 'readOnly': True,
         'sideEffects': False, 'params': {'kind': 'index|search|doc|persona',
                      'search': {'q': '检索词（必填，≤400字符）', 'limit': '1..20，默认5'},
                      'doc': {'file': '记忆根内相对 .md 路径（必填）', 'tail': '只取最后 N 行，1..2000'},
                      'persona': 'ai/memory/persona 区全文（内容有截断上限）'}},
        {'id': 'memory.dupcheck', 'method': 'POST', 'path': '/v1/memory/dupcheck',
         'readOnly': True, 'sideEffects': False,
         'params': {'facts': '1..20 条候选事实文本，返回每条的疑似重复命中与信号'}},
        {'id': 'memory.verify', 'method': 'POST', 'path': '/v1/memory/verify',
         'readOnly': True, 'sideEffects': False,
         'params': {'files': '1..20 个记忆 .md 文件名，逐项机械规则校验'}},
        {'id': 'archive.sessions', 'method': 'GET', 'path': '/v1/archive/sessions',
         'readOnly': True, 'sideEffects': False},
        {'id': 'archive.digest', 'method': 'GET', 'path': '/v1/archive/digest',
         'readOnly': True, 'sideEffects': False,
         'params': {'sessionId': '会话ID（必填）', 'maxMessages': '1..500，默认200'}},
        {'id': 'archive.ledger.get', 'method': 'GET', 'path': '/v1/archive/ledger',
         'readOnly': True, 'sideEffects': False},
        {'id': 'archive.ledger.set', 'method': 'POST', 'path': '/v1/archive/ledger',
         'readOnly': False, 'sideEffects': True, 'idempotent': True,
         'params': {'sessionId': '会话ID（必填）', 'memoryFiles': '1..20 个 .md 文件名',
                    'note': '备注（可选）', 'remove': 'true 时删除该条目'}},
        {'id': 'archive.purge', 'method': 'POST', 'path': '/v1/archive/purge',
         'readOnly': False, 'sideEffects': True, 'idempotent': 'best-effort',
         'params': {'sessionIds': '1..50 个会话ID；只删归档清单内的，逐条返回结果'}},
        {'id': 'android.build-install', 'method': 'POST', 'path': '/v1/android/build',
         'readOnly': False, 'sideEffects': True, 'idempotent': 'best-effort'},
        {'id': 'agent.plugin-persist', 'method': 'POST', 'path': '/v1/plugins/persist',
         'readOnly': False, 'sideEffects': True, 'idempotent': False},
        {'id': 'git.sync', 'method': 'POST', 'path': '/v1/git/sync',
         'readOnly': False, 'sideEffects': True, 'idempotent': 'best-effort'},
        {'id': 'secret.list', 'method': 'GET', 'path': '/v1/secret',
         'readOnly': True, 'sideEffects': False},
        {'id': 'secret.get', 'method': 'GET', 'path': '/v1/secret/{category}',
         'readOnly': True, 'sideEffects': False},
        {'id': 'secret.set', 'method': 'POST', 'path': '/v1/secret/{category}',
         'readOnly': False, 'sideEffects': True, 'idempotent': False},
    ]


def validate_contract():
    """线上自检：跑项目内 scripts/validate-contract.py（契约↔实现不漂移）。"""
    result = run(config.PYTHON_BIN, [str(config.CONTRACT_VALIDATOR)], config.PROJECT_ROOT,
                 {}, 15000)
    if not result['stdout'].strip():
        raise ToolError('VALIDATION_FAILED', result['stderr'] or '契约校验无输出', 500)
    try:
        payload = json.loads(result['stdout'])
    except ValueError:
        raise ToolError('VALIDATION_FAILED', '契约校验输出格式无效', 500)
    if not payload.get('ok') or not result['ok']:
        raise ToolError('CONTRACT_INVALID', '接口契约校验失败', 500, False, payload)
    return payload


# ---- 路由分发 ----

def _choice(query, name, allowed):
    raw = (query.get(name, [None])[0] or '').strip().lower()
    if raw not in allowed:
        raise ToolError('INVALID_ARGUMENT', f'{name} 必须是: {" / ".join(sorted(allowed))}')
    return raw


def dispatch_system(query):
    action = _choice(query, 'action', {'version', 'validate'})
    if action == 'version':
        return 'system.version', version(), []
    return 'system.validate', validate_contract(), []


def dispatch_catalog(query):
    kind = _choice(query, 'kind', {'capabilities', 'projects'})
    if kind == 'capabilities':
        return 'catalog.capabilities', {'capabilities': capabilities()}, []
    return 'catalog.projects', {'projects': project_catalog()}, []


def market_sentiment(query):
    guba = bool_param(query, 'guba', False)
    args = []
    if guba:
        args.append('--guba')
    boards = query.get('boards', [None])[0]
    if boards:
        boards = boards.strip()
        if not re.fullmatch(r'BK[0-9A-Za-z]{3,10}(?:,BK[0-9A-Za-z]{3,10})*', boards):
            raise ToolError('INVALID_SYMBOL', 'boards 必须是逗号分隔的板块代码（BK…，如 BK0433）')
        args.extend(['--boards', boards])
    payload = run_json_command('sentiment_fetch.py', args, '情绪面',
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
    args = [symbol, str(kline)]
    if guba:
        args.append('--guba')
    boards = query.get('boards', [None])[0]
    if boards:
        boards = boards.strip()
        if not re.fullmatch(r'BK[0-9A-Za-z]{3,10}(?:,BK[0-9A-Za-z]{3,10})*', boards):
            raise ToolError('INVALID_SYMBOL', 'boards 必须是逗号分隔的板块代码（BK…，如 BK0433）')
        args.append('--boards=' + boards)
    payload = run_json_command('decision_audit.py', args, '买卖决策审计', timeout_ms=150000)
    if isinstance(payload, dict):
        return payload, payload.pop('warnings', [])
    return payload, []


MARKET_KINDS = {
    'quote': market_quote,
    'global': lambda q: market_script('global_quote.py', q),
    'gold': lambda q: market_script('gold_quote.py', q),
    'sox': lambda q: market_script('sox_quote.py', q),
    'announcement': market_announcement,
    'sentiment': market_sentiment,
    'decision': market_decision,
}


def dispatch_market(query):
    kind = _choice(query, 'kind', set(MARKET_KINDS))
    result = MARKET_KINDS[kind](query)
    if isinstance(result, tuple):
        payload, warn = result
        return f'market.{kind}', payload, warn
    return f'market.{kind}', result, []


def dispatch_memory(query):
    """长期记忆只读检索（真相源 ai/memory，engramory 管辖写入口径）。"""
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
    except archive.HarnessUnavailable as exc:
        raise ToolError('HARNESS_UNAVAILABLE', str(exc), 503, True) from None
    except archive.DigestUnavailable as exc:
        raise ToolError('DIGEST_UNAVAILABLE', str(exc), 503, True) from None
    except OSError as exc:
        raise ToolError('ARCHIVE_LEDGER_IO', str(exc), 503, True) from None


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
        if path == '/health/live':
            return 'system.health.live', {'live': True}, []
        if path == '/health/ready':
            checks = ready()
            return 'system.health.ready', {'ready': checks['allCore'], 'checks': checks}, []
        if path == '/v1/system':
            return dispatch_system(query)
        if path == '/v1/catalog':
            return dispatch_catalog(query)
        if path == '/v1/dsh':
            return 'dsh.status', run_node_cli('status', 20000), []
        if path == '/v1/market':
            return dispatch_market(query)
        if path == '/v1/bili':
            warn, payload = bili_extract(query)
            return 'bili.extract', payload, warn
        if path == '/v1/memory':
            return dispatch_memory(query)
        if path == '/v1/archive/sessions':
            return 'archive.sessions', archive_call('sessions'), []
        if path == '/v1/archive/digest':
            max_msgs = int_param(query, 'maxMessages', 200, 1, 500)
            sid = (query.get('sessionId', [''])[0] or '').strip()
            return 'archive.digest', archive_call('digest', sid, max_msgs), []
        if path == '/v1/archive/ledger':
            return 'archive.ledger', archive_call('ledger_get'), []
        if path == '/v1/secret':
            return 'secret.list', secret_list(), []
        if path.startswith('/v1/secret/'):
            return 'secret.get', secret_get(path[len('/v1/secret/'):]), []
    elif method == 'POST':
        if path == '/v1/dsh':
            if 'restart' in body and not isinstance(body.get('restart'), bool):
                raise ToolError('INVALID_ARGUMENT', 'restart 必须是布尔值')
            return 'dsh.update', run_node_cli('update', 660000, body), []
        if path == '/v1/android/build':
            return 'android.build-install', build_project(body), []
        if path == '/v1/plugins/persist':
            return 'agent.plugin-persist', persist_plugin(body), plugin_shape_warnings(body.get('source'))
        if path == '/v1/git/sync':
            return 'git.sync', git_sync(body), []
        if path.startswith('/v1/secret/'):
            return 'secret.set', secret_store(path[len('/v1/secret/'):], body), []
        if path == '/v1/memory/dupcheck':
            return 'memory.dupcheck', memory_call('dupcheck', body), []
        if path == '/v1/memory/verify':
            return 'memory.verify', memory_call('verify', body), []
        if path == '/v1/archive/ledger':
            archive_body = body if isinstance(body, dict) else {}
            if archive_body.get('remove'):
                return 'archive.ledger.remove', archive_call(
                    'ledger_remove', archive_body.get('sessionId')), []
            return 'archive.ledger.add', archive_call(
                'ledger_add', archive_body.get('sessionId'),
                archive_body.get('memoryFiles'), archive_body.get('note') or ''), []
        if path == '/v1/archive/purge':
            purge_body = body if isinstance(body, dict) else {}
            return 'archive.purge', archive_call('purge', purge_body.get('sessionIds')), []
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
        req_in, out = self._redact(url, req_in, out)
        util.write_api_record(config.TOOL_PORT, self.command, url, req_in, status, out,
                              via=util.peer_via(client))

    def _write_json(self, code, value, rid):
        raw = json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('X-Request-Id', rid or value.get('requestId') or '')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type, X-Request-Id')
        self.send_header('Access-Control-Allow-Methods', 'GET,POST,OPTIONS')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        if code != 204:
            self.wfile.write(raw)

    def _read_body(self):
        length = int(self.headers.get('Content-Length') or 0)
        if length > MAX_BODY:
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
            out = fail(f'{self.command} {url}', rid, exc)
            self._access_log(url, status, self.client_address[0], req_in, out)
            self._write_json(status, out, rid)

    def do_GET(self):
        self._handle()

    def do_POST(self):
        self._handle()

    def do_OPTIONS(self):
        self._handle()


def _is_loopback(peer):
    """工具路由来源闸门：仅本机回环可调（IPv4 127.0.0.0/8 与 IPv6 ::1）。"""
    return bool(peer) and (peer.startswith('127.') or peer in ('::1', '[::1]'))


class GatewayHandler(ToolPlaneHandler, control.Handler):
    """8888 单监听双面路由（2026-09-06 端口统一）。

    - /v1/* 与 /health/{live,ready} → 工具面逻辑，且仅本机回环来源可调（403 LOOPBACK_ONLY）；
    - GET /health → 工具面心跳（含 daemonPid；快照请用 /status）；
    - GET /help → 合并自述：管理面文档为骨架，工具面自述整体挂在 tools 键；
    - 其余（/、/status、/api/*、/.well-known/dsh.json）→ 管理面逻辑。
    """

    def _handle(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if path.startswith('/v1/') or path in ('/health', '/health/live', '/health/ready'):
            if not _is_loopback(self.client_address[0] if self.client_address else ''):
                rid = request_id(self.headers)
                out = fail(f'{self.command} {self.path}', rid,
                           ToolError('LOOPBACK_ONLY', '工具路由（/v1/*）仅本机回环可调', 403))
                self._access_log(self.path, 403, self.client_address[0],
                                 {'query': dict(urllib.parse.parse_qs(parsed.query, keep_blank_values=True))}, out)
                self._write_json(403, out, rid)
                return
            super()._handle()
            return
        if path == '/help':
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
        parsed = urllib.parse.urlparse(self.path)
        if self._device_denied(urllib.parse.parse_qs(parsed.query)):
            return
        doc = control.control_help()
        doc['tools'] = tool_help()
        self.send_json(doc)
