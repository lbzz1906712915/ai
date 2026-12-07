"""无线调试（adb over Wi-Fi）自动重连。

背景：Android 11+ 的无线调试每次服务重启（开关一次、或者手机重启）都会换一个随机监听端口，
而 Mac 上常驻的 adb server 仍握着旧端口，于是设备从 `adb devices` 里凭空消失，守护端只能报
"未发现设备"。本模块负责把局域网 mDNS 上广播的 `_adb-tls-connect` 服务重新 connect 进 adb，
让设备自动回到可发现状态。

mDNS 缓存不可单独信赖（2026-10 实测）：Mac 本机 Bonjour 缓存会长期挂着设备的死记录——
平板无线调试重启后监听端口已换，但新广播到不了 Mac（AP 疑似挡组播），dns-sd 永远回旧端口，
adb connect 永远 Connection refused。因此每台设备按三级顺序重连：
1. mDNS 给出的 endpoint；2. 端口池（最近几个成功端口，android-endpoints.json）；
3. 限时全端口扫描兜底（仅 force=true 时启用，冷却窗口内的普通重连不扫描）。
命中后把可用端口写回状态文件，守护重启不丢。

广播与实际端口脱节（2026-11-13 平板实测）：平板 mDNS 广播 39809、实际监听 38063，
广播没跟着端口变；连上去后会把"广播 vs 实际"的偏差报给日志。设备连广告都没了时
（Bonjour 里查不到它的服务），按配置 IP 走 connect_host：端口池按 IP 匹配 → 扫描。

边界：
- 只做 connect（不改设备设置、不装包、不启动 App、不解锁）。
- 已配对过的设备直接可连；未授权/未配对会失败，按 adb 原话如实回报，不猜。
- 任何一次尝试都留原始输出片段，便于事后取证；失败 reason 区分卡在哪一级，
  扫描耗时如实回报（scanSeconds），不把十几秒的兜底谎报成秒回。
- 扫描验证中状态为 offline 的端口立即 adb disconnect 清掉，不污染设备清单。
- 冷却窗口内不重复扫描（`adb mdns check` + dns-sd 都有秒级开销），显式 force 可跳过冷却。
"""
import concurrent.futures
import errno
import pathlib
import re
import socket
import threading
import time

from . import platform as host, util

SERVICE_RE = re.compile(r'(adb-[A-Za-z0-9]+-[A-Za-z0-9]+)\._adb-tls-connect\._tcp')
BARE_SERVICE_RE = re.compile(r'(adb-[A-Za-z0-9]+-[A-Za-z0-9]+)')
REACHABLE_RE = re.compile(r'can be reached at ([^\s:]+):(\d+)')
HOSTPORT_RE = re.compile(r'((?:\d{1,3}\.){3}\d{1,3}|[A-Za-z0-9._-]+):(\d{2,5})')
IP_RE = re.compile(r'(?:\d{1,3}\.){3}\d{1,3}')

DEFAULT_COOLDOWN = 45.0

# ---- 端口扫描兜底参数（限时并发 TCP 扫，只对已知设备 IP，不碰网段） ----
SCAN_PORT_MIN = 1024
SCAN_PORT_MAX = 65535
SCAN_BUDGET = 90.0          # TCP 扫段整体时限（秒），超时丢弃未完成部分
SCAN_WORKERS = 250          # 并发线程数：500 路会把 HyperOS 的 SYN 积压打爆、开放端口被静默丢包漏报（2026-10-29 实录：平板 45207 开放却扫出 0）
SCAN_PORT_TIMEOUT = 0.6     # 单端口 TCP 握手超时：0.12s 连一次重传都等不到，同样造成漏报
SCAN_HIGH_MIN = 30000       # adb 端口实测落点全在 3.5 万以上（35711/37497/39809/45207…），先扫高端口段、命中即停
SCAN_SKIP_PORTS = frozenset({7890})  # 已知非 adb 端口（本机代理等），跳过省验证时间
SCAN_MAX_CONNECTS = 8       # 开放端口里最多逐个 adb connect 验证的数量


def tcp_port_open(host, port, timeout=SCAN_PORT_TIMEOUT):
    """单端口 TCP 探活：能握手即算开放（是否 adb 由后续 adb connect 验证）。

    返回 True/False；进程文件句柄耗尽（EMFILE/ENFILE）时抛 OSError 子类给调用方
    单独记账——launchd 起的守护软限只有 256，把"开不出 socket"当"端口关闭"
    正是 2026-10-29 平板 45207 明明开放却扫出 0 的根因之一。"""
    return tcp_port_state(host, port, timeout) == 'open'


def tcp_port_state(host, port, timeout=SCAN_PORT_TIMEOUT):
    """三态探活：'open' / 'refused'（对端明确拒绝，端口确实关了）/ 'timeout'（无回音）。

    判"设备掉线"必须区分后两者（2026-12-03 实录）：扫描兜底开 250 路 SYN 时，
    对已在线手机新开 TCP 有 55% 卡在 0.6s 超时，同时走 adb 会话探活 98 次全通。
    把超时当端口关闭，就会把健康连接主动 disconnect 掉，装机报"没有已连接设备"。
    超时只是"探不出来"，由调用方换 adb 会话确认；只有拒绝才能下"端口死了"的结论。"""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return 'open'
    except OSError as e:
        if e.errno in (errno.EMFILE, errno.ENFILE):
            raise
        if isinstance(e, (socket.timeout, TimeoutError)) or e.errno == errno.ETIMEDOUT:
            return 'timeout'
        return 'refused'


def _raise_fd_limit(need=2048):
    """扫描前尽力把 RLIMIT_NOFILE 软限抬到 need（不超过硬限）；失败静默，靠探测重试兜底。

    resource 是 POSIX 专用模块，Windows 上根本不存在——所以延迟导入，缺了就当没有限额。
    """
    try:
        import resource
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        if soft < need:
            resource.setrlimit(resource.RLIMIT_NOFILE, (min(need, hard), hard))
    except Exception:  # noqa: BLE001 — 平台没有该能力或权限不够，都不影响扫描
        pass


ENDPOINT_POOL_MAX = 5      # 每台设备记住最近几个成功端口：端口来回漂移时不必再全扫


class EndpointStore:
    """每台设备成功 adb connect 过的 endpoint 持久化（原子写，守护重启不丢）。

    键 = mDNS 实例名（adb-<serial>-<hash>，设备身份不变、端口会变）；
    值 = {endpoint, updatedAt, recent: [{endpoint, updatedAt}...]}，recent 是端口池。

    为什么要池子（2026-11-13 实测）：平板 mDNS 广播的端口会和实际监听端口脱节
    （广播 39809、实际 38063），断网重连后广告还是旧值，只记一个 last-good
    等于每次都得重扫 8 万端口（实测 86 秒）。记住最近几个端口后，端口在已知值之间
    来回切换时毫秒级就能连回。写失败静默——端口记忆是增益项，不影响本次重连结果。"""

    def __init__(self, path):
        self.path = pathlib.Path(path)

    def load(self):
        data = util.read_json_file(self.path, default=None)
        return data if isinstance(data, dict) else {}

    def endpoint(self, key):
        rec = self.load().get(key)
        if isinstance(rec, dict) and isinstance(rec.get('endpoint'), str) and rec['endpoint']:
            return rec['endpoint']
        return None

    def endpoints(self, key):
        """该设备成功过的端点，新的在前（兼容只有 endpoint 的旧记录）。"""
        rec = self.load().get(key)
        if not isinstance(rec, dict):
            return []
        out = []
        cur = rec.get('endpoint')
        if isinstance(cur, str) and cur:
            out.append(cur)
        for item in rec.get('recent') or []:
            ep = item.get('endpoint') if isinstance(item, dict) else item
            if isinstance(ep, str) and ep and ep not in out:
                out.append(ep)
        return out[:ENDPOINT_POOL_MAX]

    def remember(self, key, endpoint):
        if not key or not endpoint:
            return
        data = self.load()
        rec = data.get(key) if isinstance(data.get(key), dict) else {}
        recent = [r for r in (rec.get('recent') or [])
                  if isinstance(r, dict) and r.get('endpoint') and r['endpoint'] != endpoint]
        now = time.strftime('%Y-%m-%dT%H:%M:%S+08:00', time.gmtime())
        recent.insert(0, {'endpoint': endpoint, 'updatedAt': now})
        data[key] = {'endpoint': endpoint, 'updatedAt': now,
                     'recent': recent[:ENDPOINT_POOL_MAX]}
        util.write_json_file(self.path, data)

    def endpoints_for_host(self, host):
        """按 IP 找这台设备历史上成功过的端口（mDNS 完全没有广告时的唯一线索）。"""
        if not host:
            return []
        out = []
        for key in self.load():
            for endpoint in self.endpoints(key):
                if _host_of(endpoint) == host and endpoint not in out:
                    out.append(endpoint)
        return out

    def remember_host(self, host, endpoint):
        """按 IP 记一笔：设备连 mDNS 广告都没有时，下次靠它直连。"""
        if host and endpoint:
            self.remember(f'ip:{host}', endpoint)


def pty_runner(args, timeout_ms=6000):
    """跑 mDNS 常驻命令并按时间窗取输出：dns-sd 的伪终端细节交给平台适配层
    （Windows 没有 dns-sd，返回 ok=False，调用方按"没发现服务"继续走 adb/扫描）。"""
    if len(args) >= 3 and args[1] == '-B':
        return host.mdns_browse(args[2], timeout_ms)
    if len(args) >= 3 and args[1] == '-L':
        return host.mdns_resolve(args[2], args[3] if len(args) > 3 else '_adb-tls-connect._tcp',
                                 timeout_ms)
    return {'ok': False, 'stdout': '', 'stderr': f'不支持的 mDNS 命令：{args[0]}',
            'exitCode': None}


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
    """把 mDNS 上的无线调试服务 connect 进 adb。runner 可注入，便于单测。

    endpoint_path 给定时启用端口记忆（last-good 兜底 + 成功后持久化）；
    port_probe 单测注入，生产走真实 TCP 探活。"""

    def __init__(self, runner, adb_bin, cooldown=DEFAULT_COOLDOWN, pty_run=None, ip_resolver=None,
                 endpoint_path=None, scan_budget=SCAN_BUDGET, scan_workers=SCAN_WORKERS,
                 scan_port_timeout=SCAN_PORT_TIMEOUT, port_probe=None, port_state=None):
        self.runner = runner
        self.adb_bin = adb_bin
        self.cooldown = cooldown
        self.pty_run = pty_run or pty_runner
        self.ip_resolver = ip_resolver  # 单测注入；生产走 socket + dscacheutil
        self.store = EndpointStore(endpoint_path) if endpoint_path else None
        self.scan_budget = scan_budget
        self.scan_workers = scan_workers
        self.scan_port_timeout = scan_port_timeout
        self.port_probe = port_probe or tcp_port_open
        # 三态探活：判"掉线"要能区分"对端拒绝"和"无回音"，见 tcp_port_state 注释。
        # 注入了 port_probe 的单测只有二态，降级成"不通即拒绝"保持旧语义。
        if port_state:
            self.port_state = port_state
        elif port_probe:
            self.port_state = lambda host, port, timeout=SCAN_PORT_TIMEOUT: (
                'open' if self.port_probe(host, port, timeout) else 'refused')
        else:
            self.port_state = tcp_port_state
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

    def _try_connect(self, endpoint, method, attempts, timeout_ms=20000):
        """一次 adb connect 并记入 attempts；返回 (是否成功, 原始输出)。"""
        res = self._run([self.adb_bin, 'connect', endpoint], timeout_ms)
        detail = ((res.get('stdout') or '') + (res.get('stderr') or '')).strip()
        ok = bool(res.get('ok')) and _connect_succeeded(detail)
        attempts.append({'method': method, 'ok': ok, 'detail': detail[:300]})
        return ok, detail

    def transport_alive(self, transport):
        """adbd 现有的这条传输还能不能干活：判假在线的最终依据。

        为什么不能只看 TCP 探活（2026-12-03 实录）：扫描兜底开 250 路 SYN 时，
        对已在线手机新开 TCP 有 55% 卡在 0.6s 超时，而同期走 adb 会话探活 98 次全通。
        按 TCP 结果摘连接会把自己刚连好的健康会话 disconnect 掉，装机随即报"没有已连接设备"。

        口径：探活明确拒绝 → 死；无回音 → 由 adb 会话定夺；会话报 device not found 才判死。
        会话本身超时/报错一律按在线处理——宁可漏报假在线，也不能误断健康连接。"""
        host, _, port = (transport or '').partition(':')
        if not port.isdigit():
            return True
        try:
            state = self.port_state(host, int(port), self.scan_port_timeout)
        except OSError:
            state = 'open'      # 句柄耗尽等探测异常不下"端口关闭"的结论
        if state == 'refused':
            return False
        if state == 'open':
            return True
        return self._session_alive(transport)

    def _session_alive(self, transport):
        """TCP 探不出结果时，用 adb 现有会话确认（毫秒级，不新开无线连接）。"""
        res = self._run([self.adb_bin, '-s', transport, 'shell', 'true'], 8000)
        detail = ((res.get('stdout') or '') + (res.get('stderr') or '')).strip().lower()
        if 'not found' in detail or 'offline' in detail or 'no devices' in detail:
            return False
        return True

    def _probe_open(self, endpoint):
        """端口是否还开着：开着 + adb 连不上 = 设备在线但拒了本机证书（不是掉线）。"""
        host, _, port = (endpoint or '').partition(':')
        if not host or not port.isdigit():
            return False
        try:
            return bool(self.port_probe(host, int(port), self.scan_port_timeout))
        except OSError:
            return False   # 句柄耗尽等探测异常不下"端口关闭/被拒"的结论

    def _remember(self, service, endpoint):
        """成功连上即持久化端口（按服务名 + 按 IP 各记一笔）；写失败静默。"""
        if self.store and endpoint:
            self.store.remember(service, endpoint)
            host = _host_of(endpoint)
            if host:
                self.store.remember_host(host, endpoint)

    def connect_service(self, service, allow_scan=False):
        """单台设备的重连决策树：mDNS endpoint → last-good 记忆端口 → 限时全端口扫描。

        优先 `adb mdns connect`（adb 自己解析），失败再用 dns-sd 解析出的 host:port 直连；
        mDNS 记录可能是 Mac Bonjour 缓存里的死记录（设备换端口后广播不到这里），被拒不等于
        设备不可达，继续试上次成功连上的端口；仍失败且 allow_scan（force 路径）才做扫描兜底。"""
        attempts = []
        refused = []   # 端口开着但 adb 握不上手：设备在线、本机证书被它拒绝
        # 1) adb mdns connect（adb 自带解析）
        res = self._run([self.adb_bin, 'mdns', 'connect', service], 20000)
        detail = ((res.get('stdout') or '') + (res.get('stderr') or '')).strip()
        if 'unknown mdns command' in detail.lower():
            attempts.append({'method': 'adb mdns connect', 'ok': False, 'unsupported': True,
                             'detail': detail[:300]})
        else:
            ok = bool(res.get('ok')) and _connect_succeeded(detail)
            attempts.append({'method': 'adb mdns connect', 'ok': ok, 'detail': detail[:300]})
            if ok:
                endpoint = self.resolve_endpoint(service)  # 尽力学出真实端口，喂给端口记忆
                self._remember(service, endpoint)
                return {'service': service, 'connected': True, 'stage': 'mdns',
                        'endpoint': endpoint, 'attempts': attempts}
        # 2) dns-sd 解析出的 mDNS endpoint 直连
        mdns_endpoint = self.resolve_endpoint(service)
        mdns_detail = ''
        if mdns_endpoint:
            ok, mdns_detail = self._try_connect(mdns_endpoint, f'adb connect {mdns_endpoint} (mDNS)',
                                                attempts)
            if ok:
                self._remember(service, mdns_endpoint)
                return {'service': service, 'connected': True, 'stage': 'mdns',
                        'endpoint': mdns_endpoint, 'attempts': attempts}
        # 3) 端口池：这台设备成功过的端口，新的在前（mDNS 广播脱节时靠它救场）
        pool = self.store.endpoints(service) if self.store else []
        last_good = pool[0] if pool else None
        last_detail = ''
        tried_ports = {_port_of(mdns_endpoint)} - {None}
        for candidate in pool:
            port = _port_of(candidate)
            if candidate == mdns_endpoint or port is None or port in tried_ports:
                continue
            label = 'last-good' if candidate == last_good else 'port-pool'
            ok, detail = self._try_connect(candidate, f'adb connect {candidate} ({label})',
                                           attempts, timeout_ms=10000)
            tried_ports.add(port)
            last_detail = detail
            if ok:
                out = {'service': service, 'connected': True, 'stage': label,
                       'endpoint': candidate, 'attempts': attempts}
                if mdns_endpoint:
                    out['mdnsStale'] = True  # mDNS 端点被拒而记忆端口连上了：广播没跟上真实端口
                mismatch = _endpoint_mismatch(mdns_endpoint, candidate)
                if mismatch:
                    out['mdnsMismatch'] = mismatch
                return out
            # 端口开着却握不上手才算「设备在线但拒了本机证书」；端口已经关了（设备换了端口）
            # 不能这么判——那会把「端口变了」误报成「要重新配对」，还顺手跳过下面的扫描兜底。
            if self._probe_open(candidate):
                refused.append(candidate)
        if mdns_endpoint and self._probe_open(mdns_endpoint):
            # mDNS 广告的端口本身开着、adb 却握不上手：设备在线但拒了本机证书（TLS alert）。
            # 标成 refused 以跳过下面的全端口扫描——扫同一台设备扫不出结果，
            # 只会白等 90 秒（2026-12-04 平板实录：装机构建因此卡 8 分钟）。
            refused.append(mdns_endpoint)
        if refused:
            # 端口可达、adb 却连不上：设备在网，是证书不在它的授权表里（TLS alert）。
            # 全端口扫描救不了授权问题——换哪个端口都握不上手，如实回报并省掉 1-2 分钟扫描。
            return {'service': service, 'connected': False, 'stage': 'auth',
                    'endpoint': refused[0], 'attempts': attempts, 'needsPairing': True,
                    'reason': f'{refused[0]} 端口可达但 adb 拒绝本机证书：'
                              '在这台设备上重新配对（无线调试 → 使用配对码配对设备）'}
        # 4) 限时全端口扫描兜底（仅 force；冷却窗口内的普通重连不扫）
        host = _host_of(mdns_endpoint) or _host_of(last_good)
        scan_info = None
        if allow_scan and host and IP_RE.fullmatch(host):
            hit, scan_info = self.scan_adb_endpoint(host, exclude=tried_ports)
            attempts.append({'method': f'port scan {host}:{SCAN_PORT_MIN}-{SCAN_PORT_MAX}',
                             'ok': bool(hit), 'seconds': scan_info['seconds'],
                             'openPorts': scan_info['openPorts'], 'tried': scan_info['tried']})
            if hit:
                self._remember(service, hit)
                out = {'service': service, 'connected': True, 'stage': 'scan', 'endpoint': hit,
                       'attempts': attempts, 'scanSeconds': scan_info['seconds']}
                if mdns_endpoint:
                    out['mdnsStale'] = True
                mismatch = _endpoint_mismatch(mdns_endpoint, hit)
                if mismatch:
                    out['mdnsMismatch'] = mismatch
                return out
        return {'service': service, 'connected': False,
                'stage': 'scan' if scan_info else ('last-good' if last_detail else 'mdns'),
                'endpoint': mdns_endpoint, 'attempts': attempts,
                'scanSeconds': scan_info['seconds'] if scan_info else None,
                'reason': _failure_reason(mdns_endpoint, mdns_detail, last_good, last_detail,
                                          scan_info, allow_scan, host)}

    # ---- 按 IP 直连（mDNS 没广告时的兜底） ----

    def connect_host(self, host, allow_scan=False):
        """mDNS 上找不到这台设备时按 IP 直连：先试端口池里属于该主机的端口，再限时扫描。

        2026-11-13 实录：平板掉线后连 mDNS 广告都没了（Bonjour 里查不到它的服务），
        只按服务名重连的设备永远不会被尝试——这就是"掉一次再也回不来"的原因。
        有 IP 和端口池就能自己救回来，不依赖广播。"""
        attempts = []
        pool = self.store.endpoints_for_host(host) if self.store else []
        tried = set()
        refused = []
        for endpoint in pool:
            port = _port_of(endpoint)
            ok, _ = self._try_connect(endpoint, f'adb connect {endpoint} (port-pool)',
                                     attempts, timeout_ms=10000)
            if port is not None:
                tried.add(port)
            if ok:
                self._remember_host(host, endpoint)
                return {'connected': True, 'stage': 'port-pool', 'endpoint': endpoint,
                        'attempts': attempts}
            if port is not None and self._probe_open(endpoint):
                refused.append(endpoint)
        if refused:
            # 端口开着、adb 连不上：设备在线但拒了本机证书（TLS 握手 alert），不是掉线也不是换端口。
            # 扫描只会把同一台设备再试一遍，扫不出结果，直接如实回报。
            return {'connected': False, 'stage': 'auth', 'endpoint': refused[0],
                    'attempts': attempts, 'needsPairing': True,
                    'reason': f'{refused[0]} 端口可达但 adb 拒绝本机证书：'
                              '在这台设备上重新配对（无线调试 → 使用配对码配对设备）'}
        if allow_scan:
            hit, info = self.scan_adb_endpoint(host, exclude=tried)
            attempts.append({'method': f'port scan {host}:{SCAN_PORT_MIN}-{SCAN_PORT_MAX}',
                             'ok': bool(hit), 'seconds': info['seconds'],
                             'openPorts': info['openPorts'], 'tried': info['tried']})
            if hit:
                self._remember_host(host, hit)
                return {'connected': True, 'stage': 'scan', 'endpoint': hit,
                        'attempts': attempts, 'scanSeconds': info['seconds']}
            return {'connected': False, 'stage': 'scan', 'endpoint': None, 'attempts': attempts,
                    'scanSeconds': info['seconds'],
                    'reason': _failure_reason(None, '', None, '',
                                              info, True, host)}
        return {'connected': False, 'stage': 'port-pool', 'endpoint': None, 'attempts': attempts,
                'reason': f'{host} 无端口记忆（等设备重新广播，或 force 时全端口扫描）'}

    def _remember_host(self, host, endpoint):
        if self.store:
            self.store.remember_host(host, endpoint)

    # ---- 扫描兜底 ----

    def scan_adb_endpoint(self, host, exclude=frozenset()):
        """限时扫描 host 的 1024-65535，找出真正在监听 adb TLS 连接的端口。

        返回 (endpoint|None, info)；info 含实扫秒数（如实回报）、开放端口数与逐个
        adb connect 验证的台账。验证里状态为 device 才算命中并保留；offline 等
        非 device 状态立即 adb disconnect 清掉，不污染设备清单。"""
        start = time.time()
        open_ports = self._sweep_open_ports(host, start + self.scan_budget, exclude)
        tried = []
        hit = None
        for port in open_ports[:SCAN_MAX_CONNECTS]:
            endpoint = f'{host}:{port}'
            ok, detail = self._try_connect(endpoint, f'adb connect {endpoint} (scan)',
                                           [], timeout_ms=10000)
            if not ok:
                tried.append({'port': port, 'status': 'connect-refused', 'detail': detail[:200]})
                continue
            status = self._device_status(endpoint)
            tried.append({'port': port, 'status': status or 'unknown'})
            if status == 'device':
                hit = endpoint
                break
            self._run([self.adb_bin, 'disconnect', endpoint], 10000)
        return hit, {'seconds': round(time.time() - start, 2), 'openPorts': len(open_ports),
                     'tried': tried}

    def _sweep_open_ports(self, host, deadline, exclude):
        """并发 TCP 扫段，两段式：先扫高端口段（adb 实测落点），命中即停不再扫低段；
        整体到 deadline 即止损，返回已命中的开放端口（升序）。"""
        def sweep(low, high):
            found = []
            _raise_fd_limit(self.scan_workers * 4)  # launchd 软限 256 会掐死并发 socket
            pool = concurrent.futures.ThreadPoolExecutor(max_workers=self.scan_workers)
            futures = {}
            retry = []
            try:
                for p in range(low, high + 1):
                    if p in SCAN_SKIP_PORTS or p in exclude:
                        continue
                    futures[pool.submit(self.port_probe, host, p, self.scan_port_timeout)] = p
                try:
                    for fut in concurrent.futures.as_completed(futures,
                                                               timeout=max(0.05, deadline - time.time())):
                        try:
                            if fut.result():
                                found.append(futures[fut])
                        except OSError as e:
                            if e.errno in (errno.EMFILE, errno.ENFILE):
                                retry.append(futures[fut])  # 句柄耗尽≠端口关闭，稍后串行补探
                        except Exception:  # 单端口探测异常按关闭处理
                            pass
                except concurrent.futures.TimeoutError:
                    pass  # 到时限止损；已探到的开放端口仍然可用
            finally:
                pool.shutdown(wait=False, cancel_futures=True)
            for p in sorted(retry):  # 补探给足重试机会，宁可慢不可漏
                for _ in range(3):
                    try:
                        if self.port_probe(host, p, self.scan_port_timeout):
                            found.append(p)
                        break
                    except OSError:
                        time.sleep(0.2)
            return found
        found = sweep(SCAN_HIGH_MIN, SCAN_PORT_MAX)
        if found or time.time() >= deadline:
            return sorted(found)
        return sorted(found + sweep(SCAN_PORT_MIN, SCAN_HIGH_MIN - 1))

    def _device_status(self, endpoint):
        """`adb devices` 里该传输的状态（device/offline/unauthorized）；查不到返回 None。"""
        res = self._run([self.adb_bin, 'devices'], 10000)
        for line in (res.get('stdout') or '').splitlines()[1:]:
            parts = line.strip().split()
            if len(parts) >= 2 and parts[0] == endpoint:
                return parts[1]
        return None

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
            results = [self.connect_service(service, allow_scan=force) for service in services]
            restarted = False
            if services and not any(r.get('connected') for r in results) and any(_server_stale(r) for r in results):
                # 常驻几天的旧 adb server 可能对新无线端点一直报 No route to host：重启后再试一次
                # （只重走 mDNS 与端口记忆两级；扫描结论不随 server 重启改变，不再付第二遍扫描开销）
                self.restart_server()
                restarted = True
                results = [self.connect_service(service, allow_scan=False) for service in services]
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


def _host_of(endpoint):
    """endpoint '192.168.1.64:39809' → '192.168.1.64'；无值返回 None。"""
    if endpoint and ':' in endpoint:
        return endpoint.rpartition(':')[0] or None
    return None


def _port_of(endpoint):
    """endpoint → 端口号（int）；解析不出返回 None（供扫描排除已试过的端口）。"""
    if endpoint and ':' in endpoint:
        try:
            return int(endpoint.rpartition(':')[2])
        except ValueError:
            return None
    return None


def _endpoint_mismatch(advertised, actual):
    """mDNS 广播端点与实际连上的端点不一致时给一句人话。

    2026-11-13 实测：平板广播 39809、实际监听 38063，广播没跟着端口变，
    导致每次重连都得全端口扫。这里把偏差如实回给日志与接口，供排查。"""
    if not advertised or not actual or advertised == actual:
        return None
    if _host_of(advertised) != _host_of(actual):
        return None
    return {'advertised': advertised, 'actual': actual,
            'note': f'mDNS 广播端口 {_port_of(advertised)} 与实际监听 {_port_of(actual)} 不一致'
                    f'（已按实际端口 {actual} 记录）'}


def _failure_reason(mdns_endpoint, mdns_detail, last_good, last_detail, scan_info, allow_scan, host):
    """失败 reason 按级如实区分：卡在哪一级、扫描实扫了多久，绝不谎报成秒回。"""
    parts = []
    if mdns_endpoint:
        low = (mdns_detail or '').lower()
        dead = ('refused' in low or 'no route' in low or 'failed to connect' in low
                or 'cannot connect' in low)
        label = 'mDNS 死记录已跳过' if dead else 'mDNS 端点失败'
        parts.append(f'{label}：{mdns_endpoint} {_reason(mdns_detail)}')
    else:
        parts.append('mDNS 服务解析不出 host:port')
    if last_good:
        parts.append(f'last-good 被拒：{last_good} {_reason(last_detail)}')
    else:
        parts.append('该设备无端口记忆（首次连接或记忆文件为空）')
    if scan_info:
        statuses = {t.get('status') for t in scan_info['tried']}
        note = ''
        if 'unauthorized' in statuses:
            note = '；扫到未授权端口（设备未授权/需配对）'
        parts.append(f'扫描无 adb 服务：{host}:{SCAN_PORT_MIN}-{SCAN_PORT_MAX} 实扫 '
                     f'{scan_info["seconds"]:.1f}s，开放端口 {scan_info["openPorts"]} 个，'
                     f'验证 {len(scan_info["tried"])} 个均不可用{note}')
    elif allow_scan:
        parts.append('扫描兜底未执行：拿不到设备 IP')
    else:
        parts.append('扫描兜底未启用（仅 force=true 时执行）')
    return '；'.join(parts)


def _needs_pairing(result):
    text = str(result.get('reason') or '') + ' ' + ' '.join(
        str(a.get('detail') or '') for a in result.get('attempts') or [])
    text = text.lower()
    return 'unauthorized' in text or 'authentication' in text or '授权' in text or '配对' in text
