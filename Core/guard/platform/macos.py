"""macOS 实现：所有系统命令与输出解析只在这里出现（改造前散落在 snapshot/proc/util 等）。

口径说明：
- 电池温度取 AppleSmartBatteryPack 的 BatteryData.Temperature，单位 0.01°C；旧节点只剩历史均值。
- 内存占用 = (active + wired + compressor) 页 × page size / hw.memsize。
- 监听端口用 lsof，进程认领用 pgrep/lsof，与改造前逐字一致。
"""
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


def processes():
    rows = []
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
