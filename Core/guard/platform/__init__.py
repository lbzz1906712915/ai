"""平台适配层：OS 专属调用（ps/lsof/launchctl/ioreg/dns-sd/afplay…）的唯一入口。

业务模块只调本模块的函数，不自己拼系统命令；换平台 = 新增一个实现模块，业务代码不动。

当前实现：
- macos.py：现有 macOS 行为的原样搬移，口径与改造前逐字一致（含电池温度 0.01°C、TCC 目录探测）。
- windows.py：tasklist/netstat/PowerShell/ffplay 的等价实现；mDNS 走 zeroconf，脚本按后缀挑解释器
  （.ps1/.py/.bat/.sh，.sh 需 Git for Windows）；launchd 与 TCC 没有系统等价物，显式 Unsupported 或降级，绝不伪造结果。

新增能力时先在这里定义函数，再在两个实现里各写一份；缺实现就抛 Unsupported。
"""
import platform as _platform
import sys

from .base import Unsupported

# 平台标识（业务层判断 Windows/macOS 用；不叫 sys.platform，避免与 stdlib 混淆）
SYSTEM = 'darwin' if sys.platform == 'darwin' else ('windows' if sys.platform.startswith('win') else sys.platform)


def machine():
    """CPU 架构：arm64 / x86_64 / AMD64，下载时选包用。"""
    return _platform.machine()

if sys.platform == 'darwin':
    from . import macos as _impl
elif sys.platform.startswith('win'):
    from . import windows as _impl
else:
    from .base import NullImpl as _impl

IMPL_NAME = _impl.name


def exe(stem):
    """可执行文件名：Windows 补 .exe，其余平台原样返回。"""
    return f'{stem}.exe' if sys.platform.startswith('win') else stem


# ---- 系统信息 ----
def listeners():
    """TCP 监听端口清单：[{command, pid, port}]，不含本进程过滤（调用方判断）。"""
    return _impl.listeners()


def lan_address():
    """本机局域网 IPv4；读不到返回 None。"""
    return _impl.lan_address()


def preferred_lan_address():
    """优先 Wi-Fi 接口的局域网 IPv4（早听推流用），拿不到返回空串。"""
    return _impl.preferred_lan_address()


def processes():
    """进程占用：[{pid, uid, cpuPercent, memoryPercent, command, args}]。"""
    return _impl.processes()


def applications():
    """程序粒度清单：[{name, pid, bundleId, path, type, front, pids}]；无此概念的平台返回 []。"""
    return _impl.applications()


def boot_seconds():
    """开机时长（秒）；读不到 None。"""
    return _impl.boot_seconds()


def metrics():
    """首页指标：cpuPercent / temperatureC / memoryPercent / batteryPercent。"""
    return _impl.metrics()


def disk_percent():
    return _impl.disk_percent()


def instance_id():
    """实例标识：主机名 + 当前用户（mac 用 uid，Windows 用用户名）。"""
    return _impl.instance_id()


def current_user():
    """当前用户标识，与 pid_owner() 的返回值同口径比较。"""
    return _impl.current_user()


def pid_owner(pid):
    """进程属主；进程不存在返回 None。"""
    return _impl.pid_owner(pid)


# ---- 进程与端口 ----
def pid_listening(port):
    """监听指定端口的 pid 清单。"""
    return _impl.pid_listening(port)


def pids_matching(pattern):
    """命令行匹配正则的 pid 清单。"""
    return _impl.pids_matching(pattern)


def kill_pids(pids):
    return _impl.kill_pids(pids)


def alive(pid):
    """进程是否还活着。Windows 上绝不能用 os.kill(pid, 0)——那边的 os.kill
    除 CTRL_C/CTRL_BREAK 外一律走 TerminateProcess，探活会把进程直接杀掉。"""
    return _impl.alive(pid)


def terminate(pid, force=False):
    """终止进程（连同子进程树，尽力而为）；返回是否发出成功。

    pid 取 Popen.pid（macOS 上 start_new_session 使它同时是进程组号）。
    Windows 走 taskkill /T，没有进程组也带得走子进程。
    """
    return _impl.terminate(pid, force=force)


# ---- 音频 ----
def audio_duration(path):
    """音频时长（秒）；读不到 0.0，不猜。"""
    return _impl.audio_duration(path)


def audio_volume():
    """系统输出音量：{'volume': 0-100, 'muted': bool}；平台没有该概念时返回 None。"""
    return _impl.audio_volume()


def set_audio_volume(volume, muted=None):
    """设置系统输出音量；平台没有该概念时抛 Unsupported。"""
    return _impl.set_audio_volume(volume, muted=muted)


def play_audio(path):
    """本机扬声器播放，返回 Popen（放完自退）；平台没有播放器时抛 Unsupported。"""
    return _impl.play_audio(path)


def stop_audio():
    """停掉本机播放进程，返回终止数量。"""
    return _impl.stop_audio()


def interface_address(iface):
    """指定网络接口的 IPv4；拿不到返回空串。"""
    return _impl.interface_address(iface)


# ---- mDNS ----
def mdns_browse(service_type, timeout_ms=6000):
    """浏览服务实例，返回 {ok, stdout, stderr, exitCode}（dns-sd 常驻，按时间窗取输出）。"""
    return _impl.mdns_browse(service_type, timeout_ms)


def mdns_resolve(instance, service_type, timeout_ms=6000):
    """解析服务 SRV，返回同形状 dict。"""
    return _impl.mdns_resolve(instance, service_type, timeout_ms)


def mdns_listen(service_type):
    """长驻订阅（Popen）；平台没有该工具返回 None，调用方跳过事件通道。"""
    return _impl.mdns_listen(service_type)


# ---- 脚本、重启、文件锁 ----
def run_script(path, args=()):
    """跑项目脚本（macOS 走 zsh，Windows 按 .ps1/.py/.bat/.sh 挑解释器）；不认识的后缀抛 Unsupported。"""
    return _impl.run_script(path, args)


def script_shell():
    """项目 shell 脚本的解释器（macOS: /bin/zsh；Windows: Git for Windows 的 bash）都没装时抛 Unsupported。"""
    return _impl.script_shell()


def restart_daemon(delay_seconds):
    """排一次守护自重启：成功返回 (True, 说明)，失败 (False, 原因)。"""
    return _impl.restart_daemon(delay_seconds)


def try_lock(fileobj):
    """非阻塞独占锁：拿到 True，已被占用 False。"""
    return _impl.try_lock(fileobj)


def unlock(fileobj):
    return _impl.unlock(fileobj)


__all__ = ['IMPL_NAME', 'Unsupported', 'exe', 'listeners', 'lan_address', 'preferred_lan_address',
           'processes',
           'applications', 'boot_seconds', 'metrics', 'disk_percent', 'instance_id',
           'current_user', 'pid_owner', 'pid_listening', 'pids_matching', 'kill_pids',
           'alive', 'terminate',
           'audio_duration', 'audio_volume', 'set_audio_volume', 'play_audio', 'stop_audio', 'interface_address',
           'mdns_browse', 'mdns_resolve', 'mdns_listen', 'run_script', 'script_shell',
           'restart_daemon',
           'try_lock', 'unlock']
