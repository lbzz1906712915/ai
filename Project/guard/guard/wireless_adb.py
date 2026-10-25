"""无线调试（adb over Wi-Fi）自动重连。

背景：Android 11+ 的无线调试每次服务重启（开关一次、或者手机重启）都会换一个随机监听端口，
而 Mac 上常驻的 adb server 仍握着旧端口，于是设备从 `adb devices` 里凭空消失，守护端只能报
"未发现设备"。本模块负责把局域网 mDNS 上广播的 `_adb-tls-connect` 服务重新 connect 进 adb，
让设备自动回到可发现状态。

边界：
- 只做 connect（不改设备设置、不装包、不启动 App、不解锁）。
- 已配对过的设备直接可连；未授权/未配对会失败，按 adb 原话如实回报，不猜。
- 任何一次尝试都留原始输出片段，便于事后取证。
- 冷却窗口内不重复扫描（`adb mdns check` + dns-sd 都有秒级开销），显式 force 可跳过冷却。
"""
import os
import pty
import re
import select
import subprocess
import threading
import time

SERVICE_RE = re.compile(r'(adb-[A-Za-z0-9]+-[A-Za-z0-9]+)\._adb-tls-connect\._tcp')
BARE_SERVICE_RE = re.compile(r'(adb-[A-Za-z0-9]+-[A-Za-z0-9]+)')
REACHABLE_RE = re.compile(r'can be reached at ([^\s:]+):(\d+)')
HOSTPORT_RE = re.compile(r'((?:\d{1,3}\.){3}\d{1,3}|[A-Za-z0-9._-]+):(\d{2,5})')

DEFAULT_COOLDOWN = 45.0


def pty_runner(args, timeout_ms=6000):
    """用伪终端跑常驻命令（dns-sd）并按时间窗取输出。

    dns-sd 一直常驻不退出，管道缓冲会在被 kill 时整块丢失；伪终端是行缓冲，
    每次打印立即可见，进程再被 terminate 也不丢行。"""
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


def parse_services(text):
    """从 adb mdns / dns-sd 的输出里取无线调试服务实例名。

    两种输出形状都认：
    - `adb-XXXX._adb-tls-connect._tcp`（adb mdns check 的整名）
    - dns-sd 浏览行里「服务类型列 + 实例名列」分开写的样子：
      `... _adb-tls-connect._tcp. adb-XXXX-mnJNt3 (2)`
    """
    names = []
    for line in (text or '').splitlines():
        if '_adb-tls-connect' not in line:
            continue
        found = SERVICE_RE.findall(line)
        if not found:
            # dns-sd 浏览行的服务类型列本身长得像实例名（adb-tls-connect），要剔掉
            found = [name for name in BARE_SERVICE_RE.findall(line) if name != 'adb-tls-connect']
        names.extend(found)
    return names


class WirelessAutoconnect:
    """把 mDNS 上的无线调试服务 connect 进 adb。runner 可注入，便于单测。"""

    def __init__(self, runner, adb_bin, cooldown=DEFAULT_COOLDOWN, pty_run=None, ip_resolver=None):
        self.runner = runner
        self.adb_bin = adb_bin
        self.cooldown = cooldown
        self.pty_run = pty_run or pty_runner
        self.ip_resolver = ip_resolver  # 单测注入；生产走 socket + dscacheutil
        self._lock = threading.Lock()
        self._last_at = 0.0
        self._last_result = None

    # ---- 基础能力 ----

    def _run(self, args, timeout_ms=15000):
        try:
            return self.runner(args, timeout_ms)
        except Exception as exc:  # 守护侧不能因为探测失败而崩
            return {'ok': False, 'stdout': '', 'stderr': str(exc), 'exitCode': None}

    def _run_pty(self, args, timeout_ms=6000):
        try:
            return self.pty_run(args, timeout_ms)
        except Exception as exc:
            return {'ok': False, 'stdout': '', 'stderr': str(exc), 'exitCode': None}

    def list_services(self):
        """局域网里广播的 _adb-tls-connect 服务实例名（去重保序）。

        首选 adb 自带的 mdns 探测；adb 的 mdns 不可用时退回 macOS 自带 dns-sd 浏览
        （dns-sd 常驻不退出，用伪终端按时间窗取输出，否则管道缓冲会在被杀时整块丢失）。"""
        names = []
        res = self._run([self.adb_bin, 'mdns', 'check'], 15000)
        text = (res.get('stdout') or '') + '\n' + (res.get('stderr') or '')
        names.extend(parse_services(text))
        self._mdns_raw = text.strip()[:400]
        if not names:
            res = self._run_pty(['dns-sd', '-B', '_adb-tls-connect._tcp', 'local.'], 6000)
            names.extend(parse_services(res.get('stdout') or ''))
        out, seen = [], set()
        for name in names:
            if name not in seen:
                seen.add(name)
                out.append(name)
        return out

    def resolve_endpoint(self, service):
        """服务实例 → host:port（用 dns-sd 解析 mDNS 的 SRV 记录）。

        主机名会先换成点分十进制 IP：adb connect 解析不了 .local 名字（会报 No route to host）。"""
        res = self._run_pty(['dns-sd', '-L', service, '_adb-tls-connect._tcp', 'local.'], 6000)
        text = res.get('stdout') or ''
        host = port = None
        m = REACHABLE_RE.search(text)
        if m:
            host, port = m.group(1).rstrip('.'), m.group(2)
        else:
            m = HOSTPORT_RE.search(text)
            if m:
                host, port = m.group(1).rstrip('.'), m.group(2)
        if not host or not port:
            return None
        ip = self.resolve_ip(host)
        return f"{ip or host}:{port}"

    def resolve_ip(self, host):
        """主机名 → 点分十进制 IP（socket 走 mDNSResponder，失败再用 dscacheutil）。"""
        if self.ip_resolver is not None:
            return self.ip_resolver(host)
        try:
            import socket
            ip = socket.gethostbyname(host)
            if ip and re.fullmatch(r'(?:\d{1,3}\.){3}\d{1,3}', ip):
                return ip
        except Exception:
            pass
        res = self._run(['dscacheutil', '-q', 'host', '-a', 'name', host], 8000)
        m = re.search(r'ip_address:\s*((?:\d{1,3}\.){3}\d{1,3})', res.get('stdout') or '')
        return m.group(1) if m else None

    def connect_service(self, service):
        """优先 `adb mdns connect`（adb 自己解析），失败再用 dns-sd 解析出的 host:port 直连。"""
        attempts = []
        res = self._run([self.adb_bin, 'mdns', 'connect', service], 20000)
        detail = ((res.get('stdout') or '') + (res.get('stderr') or '')).strip()
        if 'unknown mdns command' in detail.lower():
            attempts.append({'method': 'adb mdns connect', 'ok': False, 'unsupported': True,
                             'detail': detail[:300]})
        else:
            ok = bool(res.get('ok')) and _connect_succeeded(detail)
            attempts.append({'method': 'adb mdns connect', 'ok': ok, 'detail': detail[:300]})
            if ok:
                return {'service': service, 'connected': True, 'endpoint': None, 'attempts': attempts}
        endpoint = self.resolve_endpoint(service)
        if endpoint:
            res2 = self._run([self.adb_bin, 'connect', endpoint], 20000)
            detail2 = ((res2.get('stdout') or '') + (res2.get('stderr') or '')).strip()
            ok2 = bool(res2.get('ok')) and _connect_succeeded(detail2)
            attempts.append({'method': f'adb connect {endpoint}', 'ok': ok2, 'detail': detail2[:300]})
            if ok2:
                return {'service': service, 'connected': True, 'endpoint': endpoint, 'attempts': attempts}
            return {'service': service, 'connected': False, 'endpoint': endpoint, 'attempts': attempts,
                    'reason': _reason(detail2)}
        return {'service': service, 'connected': False, 'endpoint': None, 'attempts': attempts,
                'reason': 'mDNS 服务解析不出 host:port'}

    # ---- 对外 ----

    def autoconnect(self, force=False):
        """扫描并重连；冷却窗口内直接复用上次结果。"""
        with self._lock:
            now = time.time()
            if not force and self._last_result is not None and now - self._last_at < self.cooldown:
                cached = dict(self._last_result)
                cached['cached'] = True
                return cached
            services = self.list_services()
            results = [self.connect_service(service) for service in services]
            restarted = False
            if services and not any(r.get('connected') for r in results) and any(_server_stale(r) for r in results):
                # 常驻几天的旧 adb server 可能对新无线端点一直报 No route to host：重启后再试一次
                self.restart_server()
                restarted = True
                results = [self.connect_service(service) for service in services]
            result = {
                'scanned': len(services),
                'services': services,
                'results': results,
                'connected': [r['service'] for r in results if r.get('connected')],
                'failed': [r for r in results if not r.get('connected')],
                'needsPairing': any(_needs_pairing(r) for r in results if not r.get('connected')),
                'mdnsRaw': getattr(self, '_mdns_raw', ''),
                'adbServerRestarted': restarted,
                'at': time.strftime('%Y-%m-%dT%H:%M:%S+08:00', time.gmtime(now)),
                'cached': False,
            }
            self._last_at = now
            self._last_result = result
            return result

    def restart_server(self):
        """重启 adb server（常驻旧进程可能对新无线端点一直报 No route to host）。"""
        self._run([self.adb_bin, 'kill-server'], 15000)
        return self._run([self.adb_bin, 'start-server'], 30000)

    def last_result(self):
        return self._last_result


def _connect_succeeded(detail):
    """adb connect 失败时也常返回 exit 0，只认输出里的 connected to。"""
    text = (detail or '').lower()
    if 'failed to connect' in text or 'no route to host' in text or 'cannot connect' in text:
        return False
    return 'connected to' in text


def _server_stale(result):
    """连接失败是否像「adb server 网络状态过期」：No route to host / connection refused。"""
    text = ' '.join(str(a.get('detail') or '') for a in result.get('attempts') or []).lower()
    return 'no route to host' in text or 'connection refused' in text


def _reason(detail):
    text = (detail or '').lower()
    if 'unauthorized' in text or 'not authorized' in text:
        return '设备未授权：在手机上允许调试，或用「使用配对码配对设备」重新配对'
    if 'failed to authenticate' in text or 'authentication' in text:
        return '认证失败：当前网络未配对，需要配对码重新配对'
    if 'connection refused' in text:
        return '连接被拒：手机端无线调试端口可能又变了'
    if 'failed to connect' in text or 'cannot connect' in text:
        return '连接失败：手机与本机可能不在同一网段'
    return (detail or '连接失败')[:200]


def _needs_pairing(result):
    text = str(result.get('reason') or '') + ' ' + ' '.join(
        str(a.get('detail') or '') for a in result.get('attempts') or [])
    text = text.lower()
    return 'unauthorized' in text or 'authentication' in text or '授权' in text or '配对' in text
