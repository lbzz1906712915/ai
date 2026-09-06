"""隧道（frpc）运行日志读取。"""
import pathlib

from . import util


def tunnel_runtime_lines():
    # 隧道（frpc）没有控制操作日志文件；它的日志就是 frpc 自己的运行日志。
    # frpc 由 launchd 环境的守护拉起，日志必须落在 Documents 之外（TCC 同意墙），故在 /private/tmp。
    try:
        raw = pathlib.Path('/private/tmp/unified-tunnel.log').read_text(encoding='utf-8', errors='replace')
    except OSError:
        return []
    clean = util.strip_ansi(raw)
    return [line for line in clean.splitlines() if line.strip()]
