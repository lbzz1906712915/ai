"""macOS 实现：所有系统命令与输出解析只在这里出现（改造前散落在 snapshot/proc/util 等）。

口径说明：
- 电池温度取 AppleSmartBatteryPack 的 BatteryData.Temperature，单位 0.01°C；旧节点只剩历史均值。
- 整机内存占用 = (active + wired + compressor) 页 × page size / hw.memsize。
- 单进程内存占用 = phys_footprint / hw.memsize，与活动监视器、`footprint` 同口径。
  ps 的 %mem 是 RSS，把共享的只读页（dyld 缓存、二进制只读段）算进每个进程，
  长跑进程会被放大成好几倍（实测 opencode serve：ps 771MB / 实际 234MB）。
- 监听端口用 lsof，进程认领用 pgrep/lsof，与改造前逐字一致。
"""
import ctypes
import fcntl
import os
import pty
import re
import select
import signal
import socket
import subprocess
import time

from .base import Unsupported, disk_percent as _disk_percent, run as _run

name = 'macos'

LSOF = '/usr/sbin/lsof'
PS = '/bin/ps'
PGREP = '/usr/bin/pgrep'
IFCONFIG = '/sbin/ifconfig'
IPCONFIG = '/usr/sbin/ipconfig'
SYSCTL = '/usr/sbin/sysctl'
TOP = '/usr/bin/top'
PMSET = '/usr/bin/pmset'
IOREG = '/usr/sbin/ioreg'
VM_STAT = '/usr/bin/vm_stat'
LSAPPINFO = '/usr/bin/lsappinfo'
DNS_SD = '/usr/bin/dns-sd'
AFPLAY = '/usr/bin/afplay'
AFINFO = '/usr/bin/afinfo'
PKILL = '/usr/bin/pkill'
SHELL = '/bin/zsh'
LAUNCHCTL = '/bin/launchctl'
OSASCRIPT = '/usr/bin/osascript'


def listeners():
    result = _run([LSOF, '-nP', '-iTCP', '-sTCP:LISTEN'])
    out = []
    for line in (result.stdout or '').splitlines()[1:]:
        fields = line.split()
        if len(fields) < 10:
            continue
        endpoint = fields[-2] if fields[-1] == '(LISTEN)' else fields[-1]
        if ':' not in endpoint:
            continue
        raw_port = endpoint.rsplit(':', 1)[-1].rstrip(')')
        if not raw_port.isdigit():
            continue
        pid = fields[1]
        out.append({'command': fields[0], 'pid': int(pid) if pid.isdigit() else None,
                    'port': int(raw_port)})
    return out


def lan_address():
    for line in (_run([IFCONFIG]).stdout or '').splitlines():
        line = line.strip()
        if line.startswith('inet ') and not line.startswith('inet 127.') and '169.254.' not in line:
            return line.split()[1]
    return None


def preferred_lan_address():
    """**早听**取址口径：en0（Wi-Fi）优先、en1 兜底，都没有再扫全部接口。"""
    for iface in ('en0', 'en1'):
        ip = interface_address(iface)
        if ip:
            return ip
    return lan_address() or ''


class _RusageInfoV4(ctypes.Structure):
    """<sys/resource.h> 里 rusage_info_v4 的前 9 个字段：只读 resident_size 与 phys_footprint。

    后面还有几十个字段，本模块不读，就不在 Python 侧展开（缓冲区由 libproc 整体写入）。
    """
    _fields_ = [
        ('ri_uuid', ctypes.c_ubyte * 16),
        ('ri_user_time', ctypes.c_uint64),
        ('ri_system_time', ctypes.c_uint64),
        ('ri_pkg_idle_wkups', ctypes.c_uint64),
        ('ri_interrupt_wkups', ctypes.c_uint64),
        ('ri_pageins', ctypes.c_uint64),
        ('ri_wired_size', ctypes.c_uint64),
        ('ri_resident_size', ctypes.c_uint64),
        ('ri_phys_footprint', ctypes.c_uint64),
    ]


_RUSAGE_INFO_V4 = 4
_LIBPROC = None
_MEM_TOTAL = None


def _libproc():
    """libproc 句柄（懒加载）：取不到就返回 None，调用方退回 ps 的口径。"""
    global _LIBPROC
    if _LIBPROC is None:
        try:
            lib = ctypes.CDLL('/usr/lib/libproc.dylib', use_errno=True)
            lib.proc_pid_rusage.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
            lib.proc_pid_rusage.restype = ctypes.c_int
            _LIBPROC = lib
        except (OSError, AttributeError):
            _LIBPROC = False
    return _LIBPROC or None


def _proc_rusage(pid):
    """单进程物理占用（字节）：phys_footprint，与活动监视器同口径。

    无权限（root 等他人进程会 EPERM）或进程刚退出时返回 None。
    """
    lib = _libproc()
    if lib is None:
        return None
    buf = ctypes.create_string_buffer(4096)
    if lib.proc_pid_rusage(pid, _RUSAGE_INFO_V4, buf) != 0:
        return None
    return ctypes.cast(buf, ctypes.POINTER(_RusageInfoV4)).contents.ri_phys_footprint


def _physical_memory():
    """整机物理内存（字节）；读不到返回 0（调用方退回 ps 百分比）。"""
    global _MEM_TOTAL
    if _MEM_TOTAL is None:
        out = (_run([SYSCTL, '-n', 'hw.memsize'], timeout=2).stdout or '').strip()
        _MEM_TOTAL = int(out) if out.isdigit() else 0
    return _MEM_TOTAL


def processes():
    rows = []
    total = _physical_memory()
    result = _run([PS, '-axo', 'pid=,uid=,pcpu=,pmem=,comm=,args='], timeout=3)
    for line in (result.stdout or '').splitlines():
        parts = line.strip().split(None, 5)
        if len(parts) < 5:
            continue
        try:
            pid, uid = int(parts[0]), int(parts[1])
            cpu, mem = float(parts[2]), float(parts[3])
        except ValueError:
            continue
        rusage = _proc_rusage(pid)
        if rusage is not None and total:
            # 有权限读 proc_pid_rusage 时用物理占用（活动监视器口径）；
            # 非本用户进程（EPERM）退回 ps 的 %mem，至少给个上界。
            mem = round(rusage / total * 100.0, 1)
        rows.append({'pid': pid, 'uid': uid, 'cpuPercent': cpu, 'memoryPercent': mem,
                     'command': parts[4].rsplit('/', 1)[-1],
                     'args': parts[5].strip() if len(parts) > 5 else parts[4]})
    return rows


def applications():
    """lsappinfo 一次列出前台应用与后台挂起程序；coalition 的 pid 集合供调用方聚合占用。"""
    text = _run([LSAPPINFO, 'list'], timeout=4).stdout or ''
    parsed, cur = [], None
    for line in text.splitlines():
        head = re.match(r'^\s*\d+\)\s+"(.*?)"\s+ASN:', line)
        if head:
            cur = {'name': head.group(1), 'pid': 0, 'bundleId': '', 'path': '',
                   'type': '', 'pids': set(), 'front': '(in front)' in line}
            parsed.append(cur)
            continue
        if cur is None:
            continue
        s = line.strip()
        if s.startswith('pid ='):
            m = re.search(r'pid\s*=\s*(\d+)', s)
            if m:
                cur['pid'] = int(m.group(1))
            t = re.search(r'type="([^"]+)"', s)
            if t:
                cur['type'] = t.group(1)
        elif s.startswith('bundleID='):
            m = re.search(r'bundleID="([^"]+)"', s)
            if m:
                cur['bundleId'] = m.group(1)
        elif s.startswith('bundle path='):
            m = re.search(r'"(.*)"', s)
            if m:
                cur['path'] = m.group(1)
        elif s.startswith('coalition:'):
            m = re.search(r'\{([^}]*)\}', s)
            if m:
                cur['pids'] = {int(x) for x in m.group(1).split() if x.isdigit()}
    return parsed


def boot_seconds():
    p = _run([SYSCTL, '-n', 'kern.boottime'], timeout=2)
    m = re.search(r'sec\s*=\s*(\d+)', p.stdout or '')
    if m:
        return max(0, int(time.time()) - int(m.group(1)))
    return None


def disk_percent():
    return _disk_percent('/')


def metrics():
    out = {'cpuPercent': None, 'temperatureC': None, 'memoryPercent': None,
           'batteryPercent': None, 'diskPercent': disk_percent(), 'uptimeSeconds': boot_seconds()}
    try:
        p = _run([TOP, '-l', '1', '-n', '0'], timeout=3)
        m = re.search(r'CPU usage:\s*([0-9.]+)% user,\s*([0-9.]+)% sys', p.stdout or '')
        if m:
            out['cpuPercent'] = round(float(m.group(1)) + float(m.group(2)), 1)
    except Exception:  # noqa: BLE001 —— 指标读不到只留空
        pass
    try:
        p = _run([PMSET, '-g', 'batt'], timeout=3)
        m = re.search(r'(\d+)%', p.stdout or '')
        if m:
            out['batteryPercent'] = int(m.group(1))
    except Exception:  # noqa: BLE001
        pass
    try:
        p = _run([IOREG, '-r', '-c', 'AppleSmartBatteryPack', '-w', '0'], timeout=3)
        m = re.search(r'[^A-Za-z]"Temperature"\s*=\s*([0-9]+)', p.stdout or '')
        if m:
            temp = float(m.group(1)) / 100.0
            if 5.0 <= temp <= 90.0:
                out['temperatureC'] = round(temp, 1)
    except Exception:  # noqa: BLE001
        pass
    try:
        vm = _run([VM_STAT], timeout=3)
        total = _run([SYSCTL, '-n', 'hw.memsize'], timeout=3)
        page = re.search(r'page size of (\d+) bytes', vm.stdout or '')
        pages = dict(re.findall(r'^([^:]+):\s+(\d+)\.', vm.stdout or '', re.MULTILINE))
        total_bytes = int((total.stdout or '0').strip())
        used_pages = sum(int(pages.get(name, 0)) for name in
                         ('Pages active', 'Pages wired down', 'Pages occupied by compressor'))
        if page and total_bytes > 0:
            out['memoryPercent'] = round(used_pages * int(page.group(1)) / total_bytes * 100, 1)
    except Exception:  # noqa: BLE001
        pass
    return out


def instance_id():
    return f'{os.uname().nodename}:{os.getuid()}'


def current_user():
    return str(os.getuid())


def pid_owner(pid):
    result = _run([PS, '-o', 'uid=', '-p', str(pid)], timeout=3)
    owner = (result.stdout or '').strip()
    return owner or None


def pid_listening(port):
    result = _run([LSOF, '-nP', '-t', f'-iTCP:{port}', '-sTCP:LISTEN'])
    return [int(x) for x in (result.stdout or '').split() if x.strip().isdigit()]


def pids_matching(pattern):
    result = _run([PGREP, '-f', pattern])
    return [int(x.strip()) for x in (result.stdout or '').splitlines() if x.strip().isdigit()]


def kill_pids(pids):
    count = 0
    for pid in pids:
        try:
            os.kill(int(pid), 15)
            count += 1
        except (ProcessLookupError, PermissionError, ValueError):
            pass
    return count


def audio_duration(path):
    ok = _run([AFINFO, str(path)], timeout=10)
    m = re.search(r'estimated duration\D*([0-9.]+)\s*sec', ok.stdout or '', re.IGNORECASE)
    return float(m.group(1)) if m else 0.0


def play_audio(path):
    return subprocess.Popen([AFPLAY, str(path)], stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            start_new_session=True)


def stop_audio():
    result = _run([PKILL, '-f', AFPLAY], timeout=5)
    return 1 if result.returncode == 0 else 0


# 系统输出音量走 osascript 的 volume settings：读是两次输出（音量、静音），
# 写是两条语句一次执行。实测单次 ~0.1s，端上拖动滑条按松手才提交。
def audio_volume():
    """系统输出音量：{'volume': 0-100, 'muted': bool}；读不到返回 None。"""
    # osascript 只打印最后一条语句的结果，读数与静音必须在同一句里拼成 "音量,静音"
    res = _run([OSASCRIPT, '-e',
                'return ((output volume of (get volume settings)) as string) & "," &'
                ' ((output muted of (get volume settings)) as string)'], timeout=3)
    parts = [part.strip().lower() for part in (res.stdout or '').strip().split(',')]
    if len(parts) < 2 or not parts[0].isdigit():
        return None
    return {'volume': int(parts[0]), 'muted': parts[1] == 'true'}


def set_audio_volume(volume, muted=None):
    """设置系统输出音量（0-100，越界夹紧）；muted 为 None 时不动静音开关。"""
    try:
        level = max(0, min(100, int(round(float(volume)))))
    except (TypeError, ValueError):
        raise Unsupported(f'音量必须是数字：{volume!r}')
    args = [OSASCRIPT, '-e', f'set volume output volume {level}']
    if muted is not None:
        args += ['-e', f'set volume output muted {"true" if muted else "false"}']
    res = _run(args, timeout=3)
    if res.returncode != 0:
        raise Unsupported(f'设置音量失败：{(res.stderr or "").strip()}')
    return audio_volume() or {'volume': level, 'muted': bool(muted)}


def interface_address(iface):
    res = _run([IPCONFIG, 'getifaddr', iface], timeout=3)
    if res.returncode == 0 and res.stdout.strip():
        return res.stdout.strip()
    return ''


def pty_run(args, timeout_ms=6000):
    """伪终端跑常驻命令（dns-sd 不退出，管道缓冲被杀时整块丢；pty 是行缓冲）。"""
    try:
        master, slave = pty.openpty()
    except OSError as exc:
        return {'ok': False, 'stdout': '', 'stderr': str(exc), 'exitCode': None}
    try:
        proc = subprocess.Popen(list(args), stdout=slave, stderr=slave,
                                stdin=subprocess.DEVNULL, close_fds=True)
    except OSError as exc:
        os.close(master)
        os.close(slave)
        return {'ok': False, 'stdout': '', 'stderr': str(exc), 'exitCode': None}
    os.close(slave)
    buf = b''
    deadline = time.time() + timeout_ms / 1000.0
    timed_out = False
    while True:
        remaining = deadline - time.time()
        if remaining <= 0:
            timed_out = True
            break
        ready, _, _ = select.select([master], [], [], min(0.4, remaining))
        if ready:
            try:
                chunk = os.read(master, 4096)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
        elif proc.poll() is not None:
            try:
                while True:
                    chunk = os.read(master, 4096)
                    if not chunk:
                        break
                    buf += chunk
            except OSError:
                pass
            break
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
    try:
        os.close(master)
    except OSError:
        pass
    return {'ok': True, 'stdout': buf.decode('utf-8', errors='replace'), 'stderr': '',
            'exitCode': proc.returncode, 'timedOut': timed_out}


def mdns_browse(service_type, timeout_ms=6000):
    return pty_run([DNS_SD, '-B', service_type, 'local.'], timeout_ms)


def mdns_resolve(instance, service_type, timeout_ms=6000):
    return pty_run([DNS_SD, '-L', instance, service_type, 'local.'], timeout_ms)


def mdns_listen(service_type):
    return subprocess.Popen([DNS_SD, '-B', service_type, 'local.'],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)


def run_script(path, args=()):
    return _run([SHELL, str(path), *args], timeout=1800)


def script_shell():
    return SHELL


def restart_daemon(delay_seconds):
    delay = max(1, int(delay_seconds))
    cmd = ['/bin/sh', '-c',
           f'sleep {delay}; {LAUNCHCTL} kickstart -k gui/{os.getuid()}/com.guard.daemon']
    try:
        subprocess.Popen(cmd, start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as exc:  # noqa: BLE001
        return False, f'守护换新没能排上: {str(exc)[:80]}'
    return True, f'守护 {delay}s 后由 launchd 换新'


def alive(pid):
    """进程是否还活着；0 号信号只做存在性检查，不会真的发信号。"""
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def terminate(pid, force=False):
    """先杀进程组（spawn 时 start_new_session 让子进程自成一组），失败退回单进程。"""
    sig = signal.SIGKILL if force else signal.SIGTERM
    try:
        os.killpg(int(pid), sig)
        return True
    except (ProcessLookupError, PermissionError):
        pass
    except OSError:
        pass
    try:
        os.kill(int(pid), sig)
        return True
    except OSError:
        return False


def try_lock(fileobj):
    try:
        fcntl.flock(fileobj.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except (BlockingIOError, OSError):
        return False


def unlock(fileobj):
    try:
        fcntl.flock(fileobj.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass
