"""受管服务进程的启停与监督（事件驱动：子进程退出即重启，不做定时轮询）。"""
import os
import pathlib
import re
import signal
import subprocess
import tempfile
import threading
import time

from . import config

from . import config, log, runtime, snapshot, util

# 启停互斥统一由 runtime 持有，控制面、监督线程和启动流程共享同一把锁。
START_LOCK = runtime.START_LOCK


class ExistingProcess:
    """对启动前已经存在的同类进程提供最小的 Popen 兼容接口。"""

    def __init__(self, pid):
        self.pid = int(pid)

    def poll(self):
        try:
            os.kill(self.pid, 0)
        except ProcessLookupError:
            return 1
        except PermissionError:
            return None
        return None

    def wait(self, timeout=None):
        deadline = time.time() + (timeout or 0)
        while self.poll() is None:
            if timeout is not None and time.time() >= deadline:
                raise subprocess.TimeoutExpired('existing process', timeout)
            time.sleep(0.5)
        return 0


def existing_pid(name):
    """按该服务的权威监听端口认领已存在实例，避免状态与真实服务脱节。"""
    meta = config.FIXED_SERVICES.get(name)
    if not meta:
        return None
    result = util.run_cmd(['/usr/sbin/lsof', '-nP', '-t', f"-iTCP:{meta['port']}", '-sTCP:LISTEN'])
    for line in result.stdout.splitlines():
        if line.strip().isdigit():
            return int(line.strip())
    # frpc 的 remotePort 只存在于远端 frps，本机无监听端口可查；
    # 崩溃接管时按命令行匹配认领，防止拉起第二个 frpc 造成双隧道互抢。
    # 同时匹配源配置与运行时配置两种路径（接管历史遗留实例）。
    if name == 'tunnel':
        result = util.run_cmd(['/usr/bin/pgrep', '-f', r'frpc.*frpc-mac\.toml'])
        for line in result.stdout.splitlines():
            if line.strip().isdigit():
                return int(line.strip())
    return None


_tunnel_lan_ip = None  # 上次拉起隧道时使用的局域网 IP，漂移探测据此感知外部网络变化


def _frpc_toml_with_localip(text, ip):
    """把 practice/管理面两条代理的 localIP 改写为 ip，其余代理（如 Harness 3082）不动。
    返回 (新文本, 是否发生变化)。公网与局域网流量因此被服务识别为非回环来源，触发设备白名单。"""
    ports = f'{config.PRACTICE_PORT}|{config.CONTROL_PORT}'
    parts = re.split(r'(?=^\[\[proxies\]\])', text, flags=re.M)
    changed = False
    for i, part in enumerate(parts):
        if re.search(rf'localPort\s*=\s*(?:{ports})\b', part):
            new = re.sub(r'localIP\s*=\s*"[^"]*"', f'localIP = "{ip}"', part, count=1)
            if new != part:
                parts[i] = new
                changed = True
    # Harness 中继端口与 relay 监听共用 config 的权威值，避免环境覆盖后两端漂移。
    if config.HARNESS_RELAY_PORT != 3083:
        for i, part in enumerate(parts):
            if re.search(r'localPort\s*=\s*3083\b', part):
                new = re.sub(r'localPort\s*=\s*3083\b',
                             f'localPort = {config.HARNESS_RELAY_PORT}', part, count=1)
                if new != part:
                    parts[i] = new
                    changed = True
    return ''.join(parts), changed


def refresh_frpc_localip():
    """拉起隧道前渲染 frpc 运行时配置：把业务代理的拨号地址刷成当前局域网 IP（端口一律不变）。
    源配置在项目 config/ 下（守护可读写）；结果写到 Documents 之外的运行时路径——
    launchd 环境里 frpc 自己打开 Documents 内的文件会撞 TCC 同意墙（open 永久挂起）。
    返回 True 表示运行时配置有变化——运行中的 frpc 不会重读配置，调用方须换新实例。"""
    global _tunnel_lan_ip
    ip = snapshot.lan_address()
    try:
        text = config.FRPC_CONFIG.read_text(encoding='utf-8')
    except OSError as exc:
        log.get_logger().warning(f'frpc 源配置读取失败，隧道将沿用现有运行时配置: {exc}')
        return False
    if ip:
        _tunnel_lan_ip = ip
        text, _ = _frpc_toml_with_localip(text, ip)
    try:
        config.FRPC_RUNTIME_CONFIG.parent.mkdir(parents=True, exist_ok=True)
        old = None
        if config.FRPC_RUNTIME_CONFIG.exists():
            old = config.FRPC_RUNTIME_CONFIG.read_text(encoding='utf-8')
        if old != text:
            # 同目录临时文件 + fsync + replace，避免 frpc 读到半截 TOML。
            fd, tmp_name = tempfile.mkstemp(prefix=f'.{config.FRPC_RUNTIME_CONFIG.name}.',
                                            dir=str(config.FRPC_RUNTIME_CONFIG.parent))
            try:
                with os.fdopen(fd, 'w', encoding='utf-8') as tmp:
                    tmp.write(text)
                    tmp.flush()
                    os.fsync(tmp.fileno())
                os.replace(tmp_name, config.FRPC_RUNTIME_CONFIG)
            finally:
                try:
                    os.unlink(tmp_name)
                except FileNotFoundError:
                    pass
            if ip:
                log.get_logger().info(f'frpc 运行时配置已渲染（localIP={ip}）')
            return True
        return False
    except OSError as exc:
        log.get_logger().warning(f'frpc 运行时配置写入失败，隧道将沿用现有配置: {exc}')
        return False


def _credential_value(key):
    """从 Deepseek 凭据引用文件读一个 key 的值；失败返回 None。"""
    try:
        text = config.GOOSE_CREDENTIAL_REF.read_text(encoding='utf-8')
    except OSError:
        return None
    m = re.search(rf'^\s*{re.escape(key)}:\s*(.+)$', text, re.M)
    return m.group(1).strip() if m else None


def _goose_secret():
    """goose serve 的 ACP 密钥：环境变量优先，否则读/建一个持久密钥文件（0600）。"""
    val = os.environ.get('GOOSE_SERVER__SECRET_KEY')
    if val:
        return val
    try:
        val = config.GOOSE_SERVE_SECRET_FILE.read_text(encoding='utf-8').strip()
        if val:
            return val
    except OSError:
        pass
    import secrets as _secrets
    val = _secrets.token_hex(32)
    try:
        config.GOOSE_SERVE_SECRET_FILE.parent.mkdir(parents=True, exist_ok=True)
        config.GOOSE_SERVE_SECRET_FILE.write_text(val, encoding='utf-8')
        os.chmod(config.GOOSE_SERVE_SECRET_FILE, 0o600)
    except OSError:
        pass
    return val


def _goose_env(base_env):
    """补齐 goose serve 需要、但守护进程环境可能缺失的变量（尽量不覆盖已有值）。"""
    for k, v in config.GOOSE_RUNTIME_ENV.items():
        base_env.setdefault(k, v)
    for k in config.GOOSE_API_KEYS:
        if not base_env.get(k):
            val = _credential_value(k)
            if val:
                base_env[k] = val
    if not base_env.get('GOOSE_SERVER__SECRET_KEY'):
        base_env['GOOSE_SERVER__SECRET_KEY'] = _goose_secret()
    return base_env


def _spawn_unlocked(name):
    if name in config.EXTERNAL_SERVICES:
        # 外部托管（launchd）服务：守护既不启动也不认领，彻底不介入其生命周期。
        return
    if name in config.BUILTIN_SERVICES:
        # 内置服务（工具面随守护进程运行）：没有独立子进程，无可 spawn。
        return
    if runtime.PROCS.get(name) and runtime.PROCS[name].poll() is None:
        return
    if name == 'tunnel':
        # frpc 不会重读配置：运行时配置（含拨号地址与当前局域网 IP 的一致性）有变化时，
        # 杀掉旧实例换新配置重启。spawn cwd 已在 Popen 处针对 tunnel 用 /private/tmp。
        if refresh_frpc_localip():
            old = existing_pid(name)
            if old:
                try:
                    os.killpg(old, signal.SIGTERM)
                    time.sleep(1)
                except OSError:
                    pass
    # LaunchAgent/手动启动切换期间，旧进程可能仍在运行但不再登记在本进程内。
    # 先认领它；只有确认不存在时才真正启动新实例。
    pid = existing_pid(name)
    if pid:
        runtime.PROCS[name] = ExistingProcess(pid)
        return
    # frpc 在 launchd 环境里打开 Documents 内任何文件都会撞 TCC 同意墙（open 永久挂起）；
    # 它只需读 ~/.dsh 下的运行时配置，但 stdout/stderr 日志若落在 Documents 同样会挂——
    # 因此 tunnel 的日志统一放 /private/tmp，由 supervisor 侧按需搬运或直接读取。
    if name == 'tunnel':
        out_path = pathlib.Path('/private/tmp/unified-tunnel.log')
    else:
        out_path = config.LOGS / f'unified-{name}.log'
    out = open(out_path, 'ab', buffering=0)
    env = dict(os.environ)
    env['PYTHONUNBUFFERED'] = '1'
    if name == 'goose':
        _goose_env(env)
    if name == 'practice':
        # Practice 使用统一控制器登记的业务端口，状态接口对外提供真实入口。
        env['PRACTICE_BACKEND_ADDRESS'] = f'0.0.0.0:{config.PRACTICE_PORT}'
        # 开启 practice 自带的设备白名单校验：本机回环免检（handler 内判断），
        # 局域网/公网来源必须带清单内 X-Android-ID。改清单后重启 practice 生效。
        env['PRACTICE_REQUIRE_DEVICE_AUTH'] = '1'
        try:
            ids = [line.strip().lower() for line in
                   config.DEVICE_ALLOWLIST.read_text(encoding='utf-8').splitlines() if line.strip()]
        except OSError:
            ids = []
        env['PRACTICE_PUBLIC_DEVICE_IDS'] = ','.join(ids)
    try:
        proc = subprocess.Popen(config.COMMANDS[name],
                                cwd=str(config.PRACTICE_ROOT) if name == 'practice' else
                                    ('/private/tmp' if name == 'tunnel' else str(config.BASE / 'dsh')),
                                env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                                start_new_session=True)
    except OSError as exc:
        out.close()
        log.get_logger().error(f'{name} 启动失败: {exc}')
        raise
    runtime.PROCS[name] = proc
    runtime.LOG_HANDLES[name] = out


def spawn(name):
    """统一启停锁，供 HTTP、监督线程和启动流程共享。"""
    with START_LOCK:
        return _spawn_unlocked(name)


def _close_log(name):
    handle = runtime.LOG_HANDLES.pop(name, None)
    if handle is not None:
        try:
            handle.close()
        except OSError:
            pass


def stop_proc(name):
    """只停止本进程登记的实例；未登记实例绝不按端口/命令行误杀。"""
    if name in config.EXTERNAL_SERVICES or name in config.BUILTIN_SERVICES:
        return False
    with START_LOCK:
        proc = runtime.PROCS.get(name)
        if not proc or proc.poll() is not None:
            runtime.PROCS.pop(name, None)
            _close_log(name)
            return False
        try:
            os.killpg(proc.pid, signal.SIGTERM)
            proc.wait(timeout=8)
        except Exception:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except Exception:
                pass
        finally:
            runtime.PROCS.pop(name, None)
            _close_log(name)
    return True


def harness_control(operation):
    """外部托管 harness 的启停控制：透传 launchctl（start/stop/restart）。

    stop 用 bootout（KeepAlive 不会再拉起）；start 未加载时 bootstrap、已加载时 kickstart；
    restart 用 kickstart -k。返回 (ok, message)。
    """
    uid = os.getuid()
    gui = f'gui/{uid}'
    label = config.HARNESS_LAUNCHD_LABEL
    if operation == 'stop':
        r = util.run_cmd(['/bin/launchctl', 'bootout', f'{gui}/{label}'], timeout=10)
    elif operation == 'start':
        loaded = util.run_cmd(['/bin/launchctl', 'print', f'{gui}/{label}'], timeout=10)
        if loaded.returncode == 0:
            r = util.run_cmd(['/bin/launchctl', 'kickstart', f'{gui}/{label}'], timeout=10)
        else:
            r = util.run_cmd(['/bin/launchctl', 'bootstrap', gui, str(config.HARNESS_LAUNCHD_PLIST)], timeout=10)
    elif operation == 'restart':
        r = util.run_cmd(['/bin/launchctl', 'kickstart', '-k', f'{gui}/{label}'], timeout=10)
    else:
        return False, f'不支持的操作: {operation}'
    detail = (r.stderr or r.stdout or '').strip().replace('\n', ' ')
    if r.returncode == 0:
        return True, detail or f'launchctl {operation} 已执行'
    return False, f'launchctl {operation} 失败(退出码 {r.returncode}): {detail}'


def builtin_control(operation):
    """内置服务（工具面）的控制应答：随守护进程运行，无独立生命周期。

    返回 (ok, message)。restart/start 语义上等价于重启守护进程，不在这里执行。
    """
    if operation == 'stop':
        return False, '工具面已内置于守护进程，不能单独停止；如需重启请用守护进程重启'
    return True, '工具路由（/v1/*）随守护进程内嵌运行（8888 监听，仅本机回环可调），健康状态见 /health；重启守护进程即重启工具面'


def _supervise(name):
    """事件驱动的单服务监督：阻塞在子进程"退出"这个事件上，退出即自动重启。

    真正由本守护拉起的子进程（Popen）用无超时 wait()——操作系统在该信号上唤醒，
    全程零轮询、零 CPU；只有"启动前就存在、被我们认领"的旧实例（ExistingProcess）
    不是我们的子进程、无法阻塞 wait，才用带超时的兜底探测（仅这种情况）。
    """
    while not runtime.STOPPING:
        try:
            with runtime.LOCK:
                if not runtime.PROCS.get(name) or runtime.PROCS[name].poll() is not None:
                    spawn(name)
        except Exception as exc:
            # 启动异常不能杀死监督线程；保留可诊断状态并退避后重试。
            log.get_logger().error(f'{name} 启动/监督异常: {exc}')
            time.sleep(1)
            continue
        proc = runtime.PROCS.get(name)
        if proc is None:
            time.sleep(1)
            continue
        if isinstance(proc, subprocess.Popen):
            proc.wait()  # 阻塞到子进程退出；守护停机时 stop_proc 会终止子进程使其返回
        else:
            # ExistingProcess：非本守护的子级，无法阻塞 wait，只能低频探测其存活（每 2 秒）。
            while not runtime.STOPPING and proc.poll() is None:
                time.sleep(2)
        if runtime.STOPPING:
            break
        log.get_logger().warning(f'{name} 进程退出，自动重启')
        with runtime.LOCK:
            # 控制面可能已在 wait 返回前替换了实例；不能把新实例误删掉。
            if runtime.PROCS.get(name) is proc:
                runtime.PROCS.pop(name, None)
                _close_log(name)
        time.sleep(1)


def _tunnel_drift_probe():
    """frp 拨号地址随局域网 IP 漂移时须换新配置重启隧道。

    这不是内部可观测的状态，而是外部网络变化（DHCP 重分配/换网），本机没有可直接
    挂钩的进程事件；故保留一个低频探测，且仅在隧道进程确实存活时才唤醒，避免空转。
    """
    while not runtime.STOPPING:
        time.sleep(60)
        if runtime.STOPPING:
            return
        with runtime.LOCK:
            proc = runtime.PROCS.get('tunnel')
            if proc is None or proc.poll() is not None:
                continue
            if not _tunnel_lan_ip:
                continue
            ip = snapshot.lan_address()
            if ip and ip != _tunnel_lan_ip:
                log.get_logger().info(f'局域网 IP 变化 {_tunnel_lan_ip} → {ip}，重启隧道')
                stop_proc('tunnel')
                spawn('tunnel')


def start_supervisors():
    """为每个受管子服务启用一个独立监督线程（事件驱动），并启动隧道漂移探测。"""
    for n in config.MANAGED_SERVICES:
        threading.Thread(target=_supervise, args=(n,), daemon=True).start()
    threading.Thread(target=_tunnel_drift_probe, daemon=True).start()
