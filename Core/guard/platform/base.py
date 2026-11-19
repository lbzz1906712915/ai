"""平台适配层的公共部分：命令执行、磁盘占用、能力缺失的显式报错。

这一层只允许依赖标准库：不许 import config/util，避免 config → platform → util → config 的环。
"""
import locale
import shutil
import subprocess


def _decode(raw):
    """系统命令输出解码：先按 UTF-8，失败退回本机代码页。

    Windows 上 tasklist/netstat/PowerShell 5.1 直接把控制台代码页（中文系统 is cp936）
    写进管道；固定 utf-8 解码会得到乱码或让 JSON 解析失败，进程/程序清单直接空掉。
    """
    if not raw:
        return ''
    try:
        return raw.decode('utf-8')
    except UnicodeDecodeError:
        pass
    try:
        return raw.decode(locale.getpreferredencoding(False))
    except (UnicodeDecodeError, LookupError):
        return raw.decode('utf-8', 'replace')


class Unsupported(RuntimeError):
    """当前平台没有等价能力：调用方要么降级、要么把话说清楚，不许静默返回假数据。"""


def run(argv, timeout=3, stdin=None):
    """统一命令执行：超时/不存在都折成 CompletedProcess，不抛异常（与 util.run_cmd 同口径）。"""
    try:
        proc = subprocess.run(argv, capture_output=True, timeout=timeout, check=False, stdin=stdin)
        return subprocess.CompletedProcess(list(argv), proc.returncode,
                                          _decode(proc.stdout),
                                          _decode(proc.stderr))
    except (subprocess.SubprocessError, OSError) as exc:
        return subprocess.CompletedProcess(list(argv), returncode=-1, stdout='', stderr=str(exc))


def disk_percent(path='/'):
    """启动盘已用占比（总容量 − 可用）。Windows 传盘符根，默认 '/' 在 Windows 也是当前盘。"""
    try:
        used = shutil.disk_usage(path)
        if used.total > 0:
            return round((used.total - used.free) / used.total * 100, 1)
    except OSError:
        pass
    return None


class NullImpl:
    """未知平台：所有能力显式 Unsupported，防止"看起来能跑"的假实现。"""
    name = 'unknown'

    def __getattr__(self, item):
        raise Unsupported(f'{item}：当前平台没有适配实现（支持 macOS / Windows）')
