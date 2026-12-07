"""公共方法封装：时间、子进程、JSON 容错、控制日志追加、文本清理。

所有模块只通过本模块做通用操作，行为单点定义；本模块不依赖其他业务模块（config 除外）。
"""
import json
import os
import pathlib
import re
import subprocess
import threading
import time

from . import config, platform as host


def now_iso_utc():
    """当前 UTC 时间，ISO 格式（'2026-08-30T12:00:00Z'）。"""
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


def today_local():
    """本地日期（'2026-08-30'）。"""
    return time.strftime('%Y-%m-%d')


def seconds_until_midnight():
    """距本地下一个 0 点的秒数（用于每天定时循环）。"""
    now = time.localtime()
    return 86400 - (now.tm_hour * 3600 + now.tm_min * 60 + now.tm_sec)


def run_cmd(argv, timeout=2):
    """统一样板执行子进程：静默捕获输出，超时 2 秒，失败不抛异常。

    全仓几十个调用方都按"永不抛"的契约写（拿完 stdout 就走、超时 500 都不接），
    而 subprocess.run 超时抛的是 TimeoutExpired（不是 OSError），启动路径与状态
    路径都曾因此崩过（2026-09-14 审计）。超时/启动失败在内部转成 returncode=-1
    的 CompletedProcess：returncode==0 判断、stdout 空遍历等既有写法自动落入失败分支。

    解码一律用 errors='replace'：lsof/ps 输出里出现截断的多字节字符时，
    text=True 的严格解码会抛 UnicodeDecodeError（2026-10-25 /status 500 的根因），
    按字节捕获再宽松解码，坏字节替换为 U+FFFD，调用方行为不变。
    """
    try:
        proc = subprocess.run(argv, capture_output=True, timeout=timeout, check=False)
        enc = 'utf-8'
        stdout = (proc.stdout or b'').decode(enc, 'replace')
        stderr = (proc.stderr or b'').decode(enc, 'replace')
        return subprocess.CompletedProcess(list(argv), proc.returncode, stdout, stderr)
    except (subprocess.SubprocessError, OSError) as exc:
        return subprocess.CompletedProcess(list(argv), returncode=-1, stdout='', stderr=str(exc))


class CallTimeout(TimeoutError):
    """`call_with_timeout` 的超时信号：只表示"等够了"，worker 线程可能还在跑。"""


def call_with_timeout(operation, fn, *args, seconds=30.0, **kwargs):
    """在 daemon 线程里跑一个函数，超过 `seconds` 抛 `CallTimeout`，其余异常原样抛回。

    Python 不能强杀线程，所以这道闸门只解决"调用方不能无限等"：把长任务从请求线程/
    排班线程里摘出去，超时后由调用方决定当次算失败，worker 自己在上游 socket 超时后退出。
    网关的行情直调与收盘后的两个抓取任务共用这一份实现，不再各写一套线程 + join。
    """
    box = {}

    def _target():
        try:
            box['value'] = fn(*args, **kwargs)
        except BaseException as exc:        # noqa: BLE001  原样抛回调用方
            box['error'] = exc

    worker = threading.Thread(target=_target, name=f'task:{operation}', daemon=True)
    worker.start()
    worker.join(seconds)
    if worker.is_alive():
        raise CallTimeout(f'{operation} 超过 {seconds:g}s')
    if 'error' in box:
        raise box['error']
    return box.get('value')


def fail_payload(code, message, **extra):
    """控制面统一的失败形状：error 是机器码，message 是给人看的一句话。"""
    payload = {'ok': False, 'error': code, 'message': message}
    payload.update(extra)
    return payload


def read_json_file(path, default=None):
    """安全读 JSON 文件；文件不存在/损坏返回 default（默认 None）。"""
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return default


def write_json_file(path, data, indent=None):
    """安全写 JSON 文件（原子：同目录 tmp + replace）；失败静默。

    直写会让读方撞上半截 JSON（进程被 SIGKILL 或磁盘满时），这些状态文件
    （自动拉起开关、繁忙清单、签到记忆等）解析失败会静默回默认值——
    半截 JSON 等于开关被无感重置，必须原子替换。

    indent 给人工要看的生成物用；状态文件留默认紧凑格式。"""
    tmp = path.with_name(f'.{path.name}.tmp-{os.getpid()}-{int(time.time() * 1000)}')
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=indent), encoding='utf-8')
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, path)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass


def log_source_path(port):
    """服务的日志文件路径（唯一口径）：隧道读 frpc 的运行日志（在 /private/tmp，
    TCC 同意墙之外），其余读服务接口日志 ~/.guard/api-logs/{port}.log。"""
    if port == config.TUNNEL_LOG_PORT:
        return pathlib.Path(config.TUNNEL_LOG_PATH)
    return config.API_LOGS / f'{port}.log'


def has_log_file(port):
    """这个端口有没有可展示的日志：文件存在且已经写过内容。

    端上据此决定「点不点得进日志页」——没有监听端口（port=0，如无线保活、MCP 中枢）、
    或压根不写接口日志的外部引擎（如 OpenCode 引擎 4096 从不由守护记日志）都会是 False。
    空文件也算没有：点进去只会看到一片空白。
    """
    try:
        if not port:
            return False
        return log_source_path(int(port)).stat().st_size > 0
    except (OSError, TypeError, ValueError):
        return False


def append_api_log(port, line):
    """向服务控制操作日志（~/.guard/api-logs/{port}.log）追加一行。

    文件超过 config.API_LOG_MAX_BYTES 就先滚一份 .1（同目录 os.replace，旧 .1 被覆盖）：
    单个服务日志曾无上限长到 300MB，日志页每次整份读要 2 秒，也是「点开守护没日志」的根因之一。
    """
    path = config.API_LOGS / f'{port}.log'
    try:
        if path.exists() and path.stat().st_size >= config.API_LOG_MAX_BYTES:
            try:
                os.replace(path, path.with_name(path.name + '.1'))
            except OSError:
                pass
        with path.open('a', encoding='utf-8') as handle:
            handle.write(line + '\n')
    except OSError:
        pass


def read_log_entries(path, max_bytes=None):
    """按行读日志文件，返回 [(该行在文件中的字节偏移, 行文本)]。

    max_bytes 给定时只读尾部窗口（300MB 级文件不再整份读进内存/磁盘），
    窗口首行若被截断就丢掉。定位用字节偏移而不是行号：行号会随日志追加整体漂移，
    偏移不会，详情接口据此稳定定位（见 guard/control.py 的 /api/v1/logs/detail）。
    """
    try:
        size = path.stat().st_size
    except OSError:
        return []
    start = max(0, size - max_bytes) if max_bytes else 0
    try:
        with path.open('rb') as handle:
            handle.seek(start)
            data = handle.read()
    except OSError:
        return []
    if not data:
        return []
    if start > 0:
        nl = data.find(b'\n')
        if nl < 0:
            return []       # 窗口里连一个完整行都没有：宁可空，也不吐半行
        start += nl + 1
        data = data[nl + 1:]
    entries = []
    pos = start
    for raw in data.split(b'\n'):
        if raw:
            entries.append((pos, raw.decode('utf-8', 'replace')))
        pos += len(raw) + 1
    return entries


def read_line_at(path, offset):
    """按字节偏移取一行（日志详情用）；读不到返回 None。"""
    try:
        with path.open('rb') as handle:
            handle.seek(max(0, offset))
            return handle.readline().decode('utf-8', 'replace').rstrip('\n')
    except OSError:
        return None


# ---- 接口输入/输出记录（守护控制面、工具面与被管服务共用同一形状） ----
# 每条接口调用写成一行 JSON：{t,port,m,p,in,status,out,d}
#   t      ISO 时间；m  HTTP 方法；p  路径+查询串；in  请求输入（GET=query/POST=body）
#   status HTTP 状态码；out 响应 JSON；d  人读展示行（兼容旧的纯文本日志解析）
API_RECORD_OUT_LIMIT = 6000       # 响应/输入落盘的 JSON 字符串长度上限
API_RECORD_IN_LIMIT = 2000


def compact_value(value, limit):
    """把任意可 JSON 化的值压到上限以内；超出则换成带截断标记的结构。"""
    if value is None:
        return None
    try:
        s = json.dumps(value, ensure_ascii=False)
    except (TypeError, ValueError):
        return {'_text': str(value)}
    if len(s) <= limit:
        return value
    # '_chars'：len(str) 是字符数不是字节数，旧字段名 '_bytes' 对落盘审计说谎（2026-09-14 审计）。
    return {'_truncated': True, '_chars': len(s), '_text': s[:limit]}


# 设备令牌是 bearer 凭据：GET 常以 ?android_id=xxx 携带，曾原样进 api-logs 落盘
# （任何能读日志的进程即可冒用设备身份）。记账前统一打码（2026-09-14 审计）。
_TOKEN_QUERY_RE = re.compile(r'([?&]android_id=)[^&]*')


def redact_url(url):
    """把一个 URL/路径里的设备令牌打码，供对外回显（错误 Envelope 的 operation 等）。"""
    return _TOKEN_QUERY_RE.sub(r'\1***', str(url))


def _redact_tokens(value):
    if isinstance(value, str):
        return _TOKEN_QUERY_RE.sub(r'\1***', value)
    if isinstance(value, dict):
        return {k: (['***'] if k == 'android_id' else _redact_tokens(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_tokens(v) for v in value]
    return value


def build_api_record(port, method, path, req_in, status, out, via='local', src=''):
    """组装一条接口输入/输出记录（单行 JSON）。via 标记请求来源通道：local/tunnel/lan；
    src 标记调用来源设备（X-Android-ID 命中 DEVICE_TOKENS 时换成营销型号，如 Redmi K80 Ultra）。"""
    t = now_iso_utc()
    req_in = _redact_tokens(req_in or {})
    safe_path = _TOKEN_QUERY_RE.sub(r'\1***', path)
    record = {
        't': t,
        'port': port,
        'm': method,
        'p': safe_path,
        'in': compact_value(req_in, API_RECORD_IN_LIMIT),
        'status': status,
        'out': compact_value(_redact_tokens(out), API_RECORD_OUT_LIMIT),
        'via': via,
        'd': f'{t} :{port} {method} {safe_path}',
    }
    if src:
        record['src'] = src
    return record


def write_api_record(port, method, path, req_in, status, out, via='local', src=''):
    """把一条接口记录写成 ~/.guard/api-logs/{port}.log 的单行 JSON。"""
    try:
        record = build_api_record(port, method, path, req_in, status, out, via=via, src=src)
        append_api_log(port, json.dumps(record, ensure_ascii=False))
    except OSError:
        pass


_LAN_ADDR = {'v': None, 'at': 0.0}


def lan_self_address(max_age=10.0):
    """本机局域网 IPv4（带 10 秒缓存）。frpc 隧道转发流量在服务侧看到的来源就是它。"""
    now = time.time()
    if _LAN_ADDR['at'] and now - _LAN_ADDR['at'] < max_age:
        return _LAN_ADDR['v']
    try:
        ip = host.lan_address()
    except (OSError, subprocess.SubprocessError):
        ip = None
    _LAN_ADDR.update(v=ip, at=now)
    return ip


def peer_via(peer):
    """请求来源通道：回环=local（本机），frpc 转发地址（本机局域网 IP）=tunnel（隧道），其余=lan（局域网直连）。"""
    if not peer or peer.startswith('127.') or peer in ('::1', '[::1]'):
        return 'local'
    return 'tunnel' if peer == lan_self_address() else 'lan'


def parse_api_record(line):
    """解析单行日志；是接口记录返回 dict，否则返回 None。"""
    s = line.strip()
    if not s.startswith('{'):
        return None
    try:
        data = json.loads(s)
    except ValueError:
        return None
    if isinstance(data, dict) and data.get('m') and data.get('p'):
        return data
    return None


def strip_ansi(text):
    """清理 ANSI 转义序列（终端着色等）。"""
    return re.sub(r'\x1b\[[0-9;]*m', '', text)


def send_json_response(handler, code, payload):
    """给 BaseHTTPRequestHandler 回一个 JSON（状态码 + 正文长度齐全）。

    聊天桥与两个转发口原来各抄了一份同样的 _json；口径只留这一处，
    各 Handler 用 `_json = util.send_json_response` 绑成方法即可。
    """
    body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    handler.send_response(code)
    handler.send_header('Content-Type', 'application/json; charset=utf-8')
    handler.send_header('Content-Length', str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)
