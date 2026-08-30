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


def strip_ansi(text):
    """清理 ANSI 转义序列（终端着色等）。"""
    return re.sub(r'\x1b\[[0-9;]*m', '', text)
