"""受管服务进程的启停与监督（monitor 循环）。"""
import os
import signal
import subprocess
import time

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
    return None


def spawn(name):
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
        env['PRACTICE_BACKEND_ADDRESS'] = '0.0.0.0:19531'
        # 关闭 Android ID 校验；公网入口由 FRP 暴露时不再要求 X-Android-ID。
        env['PRACTICE_REQUIRE_DEVICE_AUTH'] = '0'
        env['PRACTICE_PUBLIC_DEVICE_IDS'] = ''
    proc = subprocess.Popen(config.COMMANDS[name],
                            cwd=str(config.PRACTICE_ROOT if name == 'practice' else config.BASE / 'dsh'),
                            env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                            start_new_session=True)
    runtime.PROCS[name] = proc


def stop_proc(name):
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


def monitor():
    while not runtime.STOPPING:
        with runtime.LOCK:
            for n in ('practice', 'harness', 'tool-service', 'tunnel'):
                if not runtime.PROCS.get(n) or runtime.PROCS[n].poll() is not None:
                    spawn(n)
        time.sleep(3)
