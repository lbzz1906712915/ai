"""受管服务进程的启停与监督（monitor 循环）。"""
import os
import signal
import subprocess
import time

from . import config

from . import config, runtime, util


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
            time.sleep(0.1)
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
    if name == 'tunnel':
        pattern = 'frpc.*' + str(config.FRPC_CONFIG)
        result = util.run_cmd(['/usr/bin/pgrep', '-f', pattern])
        for line in result.stdout.splitlines():
            if line.strip().isdigit():
                return int(line.strip())
    return None


def spawn(name):
    if name in config.EXTERNAL_SERVICES:
        # 外部托管（launchd）服务：守护既不启动也不认领，彻底不介入其生命周期。
        return
    if name in config.BUILTIN_SERVICES:
        # 内置服务（工具面随守护进程运行）：没有独立子进程，无可 spawn。
        return
    if runtime.PROCS.get(name) and runtime.PROCS[name].poll() is None:
        return
    # LaunchAgent/手动启动切换期间，旧进程可能仍在运行但不再登记在本进程内。
    # 先认领它；只有确认不存在时才真正启动新实例。
    pid = existing_pid(name)
    if pid:
        runtime.PROCS[name] = ExistingProcess(pid)
        return
    out = open(config.LOGS / f'unified-{name}.log', 'ab', buffering=0)
    env = dict(os.environ)
    env['PYTHONUNBUFFERED'] = '1'
    if name == 'practice':
        # Practice 使用统一控制器登记的业务端口，状态接口对外提供真实入口。
        env['PRACTICE_BACKEND_ADDRESS'] = f'0.0.0.0:{config.PRACTICE_PORT}'
        # 关闭 Android ID 校验；公网入口由 FRP 暴露时不再要求 X-Android-ID。
        env['PRACTICE_REQUIRE_DEVICE_AUTH'] = '0'
        env['PRACTICE_PUBLIC_DEVICE_IDS'] = ''
    proc = subprocess.Popen(config.COMMANDS[name],
                            cwd=str(config.PRACTICE_ROOT if name == 'practice' else config.BASE / 'dsh'),
                            env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                            start_new_session=True)
    runtime.PROCS[name] = proc


def stop_proc(name):
    if name in config.EXTERNAL_SERVICES:
        # 外部托管服务禁止由守护停止；如需操作走 harness_control()（透传 launchctl）。
        return
    if name in config.BUILTIN_SERVICES:
        # 内置服务与守护同进程：停止它等于杀死守护，一律拒绝实际停止。
        return
    proc = runtime.PROCS.get(name)
    if not proc or proc.poll() is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=8)
    except Exception:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except Exception:
            pass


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
    return True, '工具面随守护进程内嵌运行，健康状态见 18883 /health；重启守护进程即重启工具面'


def monitor():
    while not runtime.STOPPING:
        with runtime.LOCK:
            for n in config.MANAGED_SERVICES:
                if not runtime.PROCS.get(n) or runtime.PROCS[n].poll() is not None:
                    spawn(n)
        time.sleep(3)
