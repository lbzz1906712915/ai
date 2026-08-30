"""隧道（frpc）运行日志读取。"""
from . import config, util


def tunnel_runtime_lines():
    # 隧道（frpc）没有控制操作日志文件；它的日志就是 frpc 自己的运行日志。
    try:
        raw = (config.LOGS / 'unified-tunnel.log').read_text(encoding='utf-8', errors='replace')
    except OSError:
        return []
    clean = util.strip_ansi(raw)
    return [line for line in clean.splitlines() if line.strip()]
