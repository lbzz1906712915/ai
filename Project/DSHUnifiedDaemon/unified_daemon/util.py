"""公共方法封装：时间、子进程、JSON 容错、控制日志追加、文本清理。

所有模块只通过本模块做通用操作，行为单点定义；本模块不依赖其他业务模块（config 除外）。
"""
import json
import re
import subprocess
import time

from . import config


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
    """统一样板执行子进程：静默捕获输出，超时 2 秒，失败不抛异常。"""
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)


def read_json_file(path, default=None):
    """安全读 JSON 文件；文件不存在/损坏返回 default（默认 None）。"""
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return default


def write_json_file(path, data):
    """安全写 JSON 文件；失败静默（调用方不关心落盘失败）。"""
    try:
        path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    except OSError:
        pass


def append_api_log(port, line):
    """向服务控制操作日志（~/.dsh/api-logs/{port}.log）追加一行。"""
    try:
        with (config.API_LOGS / f'{port}.log').open('a', encoding='utf-8') as handle:
            handle.write(line + '\n')
    except OSError:
        pass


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
    return {'_truncated': True, '_bytes': len(s), '_text': s[:limit]}


def build_api_record(port, method, path, req_in, status, out, via='local'):
    """组装一条接口输入/输出记录（单行 JSON）。via 标记请求来源通道：local/tunnel/lan。"""
    t = now_iso_utc()
    return {
        't': t,
        'port': port,
        'm': method,
        'p': path,
        'in': compact_value(req_in or {}, API_RECORD_IN_LIMIT),
        'status': status,
        'out': compact_value(out, API_RECORD_OUT_LIMIT),
        'via': via,
        'd': f'{t} :{port} {method} {path}',
    }


def write_api_record(port, method, path, req_in, status, out, via='local'):
    """把一条接口记录写成 ~/.dsh/api-logs/{port}.log 的单行 JSON。"""
    try:
        record = build_api_record(port, method, path, req_in, status, out, via=via)
        append_api_log(port, json.dumps(record, ensure_ascii=False))
    except OSError:
        pass


_LAN_ADDR = {'v': None, 'at': 0.0}


def lan_self_address(max_age=10.0):
    """本机局域网 IPv4（带 10 秒缓存）。frpc 隧道转发流量在服务侧看到的来源就是它。"""
    now = time.time()
    if _LAN_ADDR['at'] and now - _LAN_ADDR['at'] < max_age:
        return _LAN_ADDR['v']
    ip = None
    try:
        for line in run_cmd(['/sbin/ifconfig']).stdout.splitlines():
            line = line.strip()
            if line.startswith('inet ') and not line.startswith('inet 127.') and '169.254.' not in line:
                ip = line.split()[1]
                break
    except (OSError, subprocess.SubprocessError):
        pass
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
