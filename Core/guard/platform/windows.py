"""Windows 实现：netstat/tasklist/PowerShell/ffplay 的等价能力。

三处没有系统等价物，按"显式缺失"处理而不是伪造：
- launchd 自启与守护自重启：需要先注册成 Windows 服务（GUARD_SERVICE_NAME），否则 restart_daemon 返回 False。
- dns-sd 浏览/订阅：走 zeroconf（纯 Python，与 mac 的 dns-sd 同一份文本输出形状）；没装时降级为"没发现服务"。
- TCC 完整磁盘访问：Windows 没有这个概念，权限失败就是普通 ACL 错误。

注意：本文件尚未在真机 Windows 上验证（2026-11-19 仅完成代码路径），迁移时优先复核
processes/applications/metrics 三处的 PowerShell 输出字段。
"""
import json
import os
import pathlib
import re
import shutil
import socket
import subprocess
import sys
import time

from .base import Unsupported, disk_percent as _disk_percent, run as _run

name = 'windows'
PS = ['powershell', '-NoProfile', '-NonInteractive', '-Command']
_TOTAL_MEM = {'at': 0.0, 'bytes': 0}
_CPU_SAMPLE = {'at': 0.0, 'per_pid': {}}
_PLAYER = {'proc': None}


def _ps(script, timeout=8):
    # 先把管道输出钉成 UTF-8：中文 Windows 默认按 GBK 写管道，含中文路径的 JSON 会解码成乱码。
    return _run(PS + ['[Console]::OutputEncoding=[Text.Encoding]::UTF8;' + script], timeout=timeout)


def _json(res):
    text = (res.stdout or '').strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except ValueError:
        return None


def _total_memory():
    now = time.time()
    if _TOTAL_MEM['bytes'] and now - _TOTAL_MEM['at'] < 60:
        return _TOTAL_MEM['bytes']
    data = _json(_ps('(Get-CimInstance Win32_OperatingSystem).TotalVisibleMemorySize'))
    try:
        _TOTAL_MEM.update(bytes=int(data) * 1024, at=now)
    except (TypeError, ValueError):
        pass
    return _TOTAL_MEM['bytes']


def _process_names():
    """pid → 可执行名（netstat 只有 pid），一次 tasklist 全量取。"""
    out = {}
    res = _run(['tasklist', '/fo', 'csv', '/nh'], timeout=8)
    for line in (res.stdout or '').splitlines():
        cols = [c.strip('"') for c in line.split('","')]
        if len(cols) >= 2 and cols[1].isdigit():
            out[int(cols[1])] = cols[0].strip('"')
    return out


def listeners():
    names = _process_names()
    out = []
    res = _run(['netstat', '-ano', '-p', 'TCP'], timeout=8)
    for line in (res.stdout or '').splitlines():
        fields = line.split()
        if len(fields) < 5 or fields[0] != 'TCP' or fields[3] != 'LISTENING':
            continue
        raw_port = fields[1].rsplit(':', 1)[-1]
        pid = fields[4]
        if not raw_port.isdigit() or not pid.isdigit():
            continue
        out.append({'command': names.get(int(pid), 'unknown'),
                    'pid': int(pid), 'port': int(raw_port)})
    return out


def lan_address():
    """UDP connect 只选路不发包；拿不到再退回 ipconfig 解析。"""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(('1.1.1.1', 80))
            ip = s.getsockname()[0]
            if ip and not ip.startswith('127.'):
                return ip
    except OSError:
        pass
    res = _run(['ipconfig'], timeout=5)
    for line in (res.stdout or '').splitlines():
        m = re.search(r'IPv4[^:]*:\s*((?:\d{1,3}\.){3}\d{1,3})', line)
        if m and not m.group(1).startswith(('127.', '169.254.')):
            return m.group(1)
    return None


def preferred_lan_address():
    """Windows 不分 Wi-Fi/有线：直接取默认路由地址。"""
    return lan_address() or ''


def processes():
    """Get-Process 的 CPU 是累计秒数：与上一拍做差除以墙钟，得到每进程占用百分比。"""
    total = _total_memory()
    data = _json(_ps('Get-Process | Select-Object Id,ProcessName,CPU,WorkingSet64,Path '
                     '| ConvertTo-Json -Compress'))
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list):
        return []
    now = time.time()
    elapsed = max(0.5, now - _CPU_SAMPLE['at']) if _CPU_SAMPLE['at'] else 0.0
    cores = os.cpu_count() or 1
    prev = _CPU_SAMPLE['per_pid']
    cur = {}
    rows = []
    for item in data:
        try:
            pid = int(item.get('Id'))
            cpu_total = float(item.get('CPU') or 0.0)
            ws = float(item.get('WorkingSet64') or 0)
        except (TypeError, ValueError):
            continue
        cur[pid] = cpu_total
        cpu_pct = 0.0
        if elapsed and pid in prev:
            cpu_pct = max(0.0, (cpu_total - prev[pid]) / elapsed / cores * 100.0)
        mem_pct = (ws / total * 100.0) if total else 0.0
        path = item.get('Path') or ''
        rows.append({'pid': pid, 'uid': None, 'cpuPercent': round(cpu_pct, 1),
                     'memoryPercent': round(mem_pct, 1), 'command': item.get('ProcessName') or '',
                     'args': path or item.get('ProcessName') or ''})
    _CPU_SAMPLE.update(at=now, per_pid=cur)
    return rows


def applications():
    """Windows 没有 lsappinfo；用主窗口标题近似"前台程序"，后台项只按进程名给一条。"""
    data = _json(_ps('Get-Process | Select-Object Id,ProcessName,Path,MainWindowTitle '
                     '| ConvertTo-Json -Compress'))
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list):
        return []
    out = []
    for item in data:
        try:
            pid = int(item.get('Id'))
        except (TypeError, ValueError):
            continue
        title = (item.get('MainWindowTitle') or '').strip()
        name = item.get('ProcessName') or title or str(pid)
        out.append({'name': title or name, 'pid': pid, 'bundleId': '',
                    'path': item.get('Path') or '',
                    'type': 'Foreground' if title else 'BackgroundOnly',
                    'pids': {pid}, 'front': bool(title)})
    return out


def boot_seconds():
    res = _ps('(Get-CimInstance Win32_OperatingSystem).LastBootUpTime.ToFileTimeUtc()')
    text = (res.stdout or '').strip()
    if not text.isdigit():
        return None
    # FILETIME：100ns since 1601-01-01
    boot = float(text) / 1e7 - 11644473600.0
    return max(0, int(time.time() - boot))


def disk_percent():
    return _disk_percent('C:\\' if os.path.exists('C:\\') else '/')


def metrics():
    out = {'cpuPercent': None, 'temperatureC': None, 'memoryPercent': None,
           'batteryPercent': None, 'diskPercent': disk_percent(), 'uptimeSeconds': boot_seconds()}
    data = _json(_ps(
        '$os=Get-CimInstance Win32_OperatingSystem;'
        '$cpu=(Get-CimInstance Win32_Processor | Measure-Object LoadPercentage -Average).Average;'
        '$bat=Get-CimInstance Win32_Battery;'
        '[pscustomobject]@{cpu=$cpu;free=$os.FreePhysicalMemory;total=$os.TotalVisibleMemorySize;'
        'battery=($bat | Select-Object -First 1).EstimatedChargeRemaining} | ConvertTo-Json -Compress'))
    if isinstance(data, dict):
        try:
            if data.get('cpu') is not None:
                out['cpuPercent'] = round(float(data['cpu']), 1)
            free, total = float(data.get('free') or 0), float(data.get('total') or 0)
            if total > 0:
                out['memoryPercent'] = round((total - free) / total * 100, 1)
            if data.get('battery') is not None:
                out['batteryPercent'] = int(data['battery'])
        except (TypeError, ValueError):
            pass
    # 电池温度不是所有机型都暴露，且多数要管理员权限：拿不到就留 None。
    temp = _json(_ps('(Get-CimInstance -Namespace root/wmi -ClassName '
                     'MSAcpi_ThermalZoneTemperature -ErrorAction SilentlyContinue | '
                     'Select-Object -First 1).CurrentTemperature'))
    try:
        if temp is not None:
            celsius = float(temp) / 10.0 - 273.15
            if 5.0 <= celsius <= 90.0:
                out['temperatureC'] = round(celsius, 1)
    except (TypeError, ValueError):
        pass
    return out


def instance_id():
    return f'{socket.gethostname()}:{os.environ.get("USERNAME", "")}'


def current_user():
    return os.environ.get('USERNAME', '')


def pid_owner(pid):
    data = _json(_ps(f'(Get-CimInstance Win32_Process -Filter "ProcessId={int(pid)}")'
                     '.GetOwner().User'))
    return str(data).strip() if data else None


def pid_listening(port):
    res = _run(['netstat', '-ano', '-p', 'TCP'], timeout=8)
    pids = []
    for line in (res.stdout or '').splitlines():
        fields = line.split()
        if len(fields) >= 5 and fields[0] == 'TCP' and fields[3] == 'LISTENING' \
                and fields[1].rsplit(':', 1)[-1] == str(port) and fields[4].isdigit():
            pids.append(int(fields[4]))
    return pids


def pids_matching(pattern):
    """按命令行正则匹配：Get-CimInstance Win32_Process 的 CommandLine。"""
    escaped = pattern.replace("'", "''")
    script = ("Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match '"
              + escaped + "' } | Select-Object -ExpandProperty ProcessId")
    data = _json(_ps(script, timeout=15))
    if data is None:
        return []
    if isinstance(data, int):
        return [data]
    return [int(x) for x in data] if isinstance(data, list) else []


def kill_pids(pids):
    count = 0
    for pid in pids:
        try:
            os.kill(int(pid), 9)
            count += 1
        except (OSError, ValueError):
            pass
    return count


def alive(pid):
    """用 OpenProcess + GetExitCodeProcess 判断存活。

    不能用 os.kill(pid, 0)：Windows 实现里它等价于 TerminateProcess(pid, 0)，
    探活即杀进程。"""
    import ctypes
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    try:
        code = ctypes.c_ulong()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return False
        return code.value == 259  # STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


def terminate(pid, force=False):
    """taskkill /T 带走整棵进程树；不加 /F 是温和结束，force 才强杀。"""
    argv = ['taskkill', '/PID', str(int(pid)), '/T']
    if force:
        argv.append('/F')
    return _run(argv, timeout=10).returncode == 0


def audio_duration(path):
    """ffprobe 读时长；Windows 无 afinfo，assets 的 ffmpeg 目录里有 ffprobe。"""
    res = _run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                '-of', 'default=nw=1:nk=1', str(path)], timeout=10)
    try:
        return float((res.stdout or '').strip())
    except ValueError:
        return 0.0


def play_audio(path):
    """回退播放用 ffplay（无窗口、放完退出）；没有 ffplay 时明确报缺失。"""
    try:
        proc = subprocess.Popen(['ffplay', '-nodisp', '-autoexit', '-loglevel', 'quiet', str(path)],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, creationflags=0x00000008)
    except OSError as exc:
        raise Unsupported(f'Windows 本机播放需要 ffplay（assets/runtime/ffmpeg）：{exc}')
    _PLAYER['proc'] = proc
    return proc


def stop_audio():
    proc, _PLAYER['proc'] = _PLAYER['proc'], None
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
            return 1
        except OSError:
            return 0
    return 0


def audio_volume():
    """系统输出音量：Windows 没有等价的静音/音量 CLI，读不到就返回 None（不伪造读数）。"""
    return None


def set_audio_volume(volume, muted=None):
    raise Unsupported('Windows 暂无系统音量控制实现（等真机验证后再补）')


def interface_address(iface):
    """iface 在 Windows 上是网卡别名（如 "Wi-Fi"）；取不到回退默认路由地址。"""
    res = _ps(f"(Get-NetIPAddress -InterfaceAlias '{iface}' -AddressFamily IPv4 "
              '-ErrorAction SilentlyContinue | Select-Object -First 1).IPAddress')
    ip = (res.stdout or '').strip()
    return ip if ip and not ip.startswith('127.') else (lan_address() or '')


def _mdns_line(service_type, event, instance):
    """dns-sd -B 的一行（时间戳 + Add/Rmv + 服务类型 + 实例名）；业务层的解析器只认这个形状。"""
    return (f'{time.strftime("%H:%M:%S")}.000  {event}        2  15 local.  '
            f'{service_type}.  {instance}')


class _BrowseCollector:
    """zeroconf 的回调攒成行：浏览是"按时间窗取输出"，所以先收后放。"""

    def __init__(self, service_type):
        self.service_type = service_type
        self.lines = []

    def add_service(self, zc, service_type, name):
        self.lines.append(_mdns_line(self.service_type, 'Add', name))

    def remove_service(self, zc, service_type, name):
        self.lines.append(_mdns_line(self.service_type, 'Rmv', name))

    def update_service(self, zc, service_type, name):
        pass


def _zeroconf():
    """没装 zeroconf 返回 None：调用方按"平台没有该工具"降级，不抛出去。"""
    try:
        from zeroconf import Zeroconf
    except ImportError:
        return None
    return Zeroconf()


def _service_full(service_type):
    return service_type if service_type.endswith('.') else f'{service_type}.local.'


def mdns_browse(service_type, timeout_ms=6000):
    zc = _zeroconf()
    if zc is None:
        return {'ok': False, 'stdout': '', 'stderr': '未安装 zeroconf：Windows 的 mDNS 浏览不可用',
                'exitCode': None}
    from zeroconf import ServiceBrowser
    listener = _BrowseCollector(service_type)
    browser = ServiceBrowser(zc, _service_full(service_type), listener)
    try:
        time.sleep(max(0.2, timeout_ms / 1000.0))
        return {'ok': True, 'stdout': '\n'.join(listener.lines), 'stderr': '', 'exitCode': 0}
    finally:
        browser.cancel()
        zc.close()


def mdns_resolve(instance, service_type, timeout_ms=6000):
    """实例 → 主机:端口；解析不到回空输出（调用方按"没发现"继续走 adb 直连）。"""
    zc = _zeroconf()
    if zc is None:
        return {'ok': False, 'stdout': '', 'stderr': '未安装 zeroconf：Windows 的 mDNS 解析不可用',
                'exitCode': None}
    name = instance if instance.endswith('.') else f'{instance}.{_service_full(service_type)}'
    try:
        info = zc.get_service_info(_service_full(service_type), name, timeout=int(timeout_ms))
    finally:
        zc.close()
    if info is None:
        return {'ok': True, 'stdout': '', 'stderr': '', 'exitCode': 0}
    host = info.server.rstrip('.') if info.server else (info.parsed_addresses() or [''])[0]
    return {'ok': True, 'stdout': f'{instance} {host}:{info.port}', 'stderr': '', 'exitCode': 0}


class _MdnsStream:
    """mdns_listen 的订阅：zeroconf 回调 → 管道；对外像 Popen（stdout 可迭代、terminate 收尾）。"""

    def __init__(self, service_type):
        self.service_type = service_type
        self._zc = None
        self._browser = None
        read_fd, self._write_fd = os.pipe()
        self.stdout = os.fdopen(read_fd, 'rb', buffering=0)

    def _write(self, line):
        try:
            os.write(self._write_fd, (line + '\n').encode('utf-8'))
        except OSError:
            pass   # 读端已收：丢掉这一行，不影响订阅

    def start(self):
        from zeroconf import ServiceBrowser, Zeroconf
        self._zc = Zeroconf()
        service_type = self.service_type

        class _Listener:
            def add_service(inner, zc, st, name):
                self._write(_mdns_line(service_type, 'Add', name))

            def remove_service(inner, zc, st, name):
                self._write(_mdns_line(service_type, 'Rmv', name))

            def update_service(inner, zc, st, name):
                pass

        self._browser = ServiceBrowser(self._zc, _service_full(service_type), _Listener())
        return self

    def poll(self):
        return None

    def terminate(self):
        try:
            if self._browser is not None:
                self._browser.cancel()
            if self._zc is not None:
                self._zc.close()
        except Exception:  # noqa: BLE001 —— 收尾永远不抬错误
            pass
        try:
            self.stdout.close()
        except OSError:
            pass
        try:
            os.close(self._write_fd)
        except OSError:
            pass


def mdns_listen(service_type):
    stream = _MdnsStream(service_type)
    try:
        return stream.start()
    except Exception:  # noqa: BLE001 —— 起不了订阅就返回 None，业务层跳过事件通道
        stream.terminate()
        return None


# ---- 脚本执行 ----
# 平台差异只在"用哪个解释器"：.ps1 走 PowerShell，.py 走当前解释器，.bat/.cmd 走 cmd，
# .sh 走 Git for Windows 自带 bash（克隆来的 Android 工程的构建入口都是 shell 脚本）。
_BASH_PATHS = (
    r'C:\Program Files\Git\bin\bash.exe',
    r'C:\Program Files (x86)\Git\bin\bash.exe',
    r'C:\Program Files\Git\usr\bin\bash.exe',
)


def bash_path():
    """Git for Windows 的 bash；没装返回空串（不假装有）。"""
    for cand in _BASH_PATHS:
        if os.path.isfile(cand):
            return cand
    return shutil.which('bash') or ''


def script_command(path, args=()):
    """按后缀选解释器；不认识的后缀抛 Unsupported，不把文件当可执行程序硬跑。"""
    suffix = pathlib.Path(str(path)).suffix.lower()
    if suffix == '.ps1':
        return PS[:3] + ['-ExecutionPolicy', 'Bypass', '-File', str(path), *args]
    if suffix == '.py':
        return [sys.executable, str(path), *args]
    if suffix in ('.bat', '.cmd'):
        return ['cmd', '/c', str(path), *args]
    if suffix == '.sh':
        bash = bash_path()
        if not bash:
            raise Unsupported('执行 .sh 需要 Git for Windows（装好后自动识别其 bash）')
        return [bash, str(path), *args]
    raise Unsupported(f'Windows 不认识的脚本类型：{suffix or str(path)}')


def run_script(path, args=()):
    return _run(script_command(path, args), timeout=1800)


def script_shell():
    bash = bash_path()
    if not bash:
        raise Unsupported('执行 .sh 需要 Git for Windows（装好后自动识别其 bash）')
    return bash


def restart_daemon(delay_seconds):
    service = os.environ.get('GUARD_SERVICE_NAME', '')
    task = os.environ.get('GUARD_TASK_NAME', 'FangcunGuard')
    delay = max(1, int(delay_seconds))
    if service:
        action = (f"Restart-Service -Name '{service}' -Force")
        how = f'Windows 服务 {service}'
    else:
        # 默认安装方式是当前用户级计划任务（不需要管理员）：先结束再启动。
        action = (f"schtasks /End /TN '{task}' 2>$null; Start-Sleep -Seconds 2; "
                  f"schtasks /Run /TN '{task}'")
        how = f'计划任务 {task}'
    script = f'Start-Sleep -Seconds {delay}; {action}'
    try:
        subprocess.Popen(PS + [script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=0x08000000)
    except OSError as exc:
        return False, f'守护换新没排上（需先注册 {how}）：{exc}'
    return True, f'守护 {delay}s 后由 {how} 重启'


def try_lock(fileobj):
    import msvcrt
    try:
        fileobj.seek(0)
        msvcrt.locking(fileobj.fileno(), msvcrt.LK_NBLCK, 1)
        return True
    except OSError:
        return False


def unlock(fileobj):
    import msvcrt
    try:
        fileobj.seek(0)
        msvcrt.locking(fileobj.fileno(), msvcrt.LK_UNLCK, 1)
    except OSError:
        pass
