"""Windows 冒烟自检：只验「能不能起来 + 接口面是否正常」，不认领任何线上子服务。

用途：在真实 Windows（GitHub Actions 的 windows-latest）上跑，替代"靠读代码猜"。

跑三件事：
1. 把 guard 下所有模块都 import 一遍——POSIX-only 模块（resource/fcntl/pty）在导入期就会炸；
2. 以自检模式（GUARD_SKIP_MANAGED_SERVICES=1、定时任务全关、状态目录隔离）起守护；
3. 等 /api/v1/snapshot 与 /help 应答，并检查日志里没有 Traceback，然后停掉进程。

用法（在仓库 Core 目录）：
    python scripts/windows_smoke.py
退出码 0 = 通过；非 0 打印原因。
"""
import json
import os
import pathlib
import pkgutil
import re
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def import_everything():
    """逐个 import guard 下能在这台机器上加载的模块：任何 POSIX-only 顶层依赖都会在这里暴露。"""
    import guard
    from guard import platform as host

    failed = []
    skipped = 0
    for mod in pkgutil.walk_packages(guard.__path__, prefix='guard.'):
        name = mod.name
        leaf = name.rsplit('.', 1)[-1]
        if leaf.startswith('_'):
            continue
        # 平台实现模块只有当前平台那份会被真实加载：在 Windows 上导入 macos.py
        # 必然因 fcntl/pty 失败，那是设计如此，不能算冒烟失败。
        if name.startswith('guard.platform.') and leaf in ('macos', 'windows', 'linux') and leaf != host.IMPL_NAME:
            skipped += 1
            continue
        try:
            __import__(name)
        except Exception as exc:  # noqa: BLE001 — 汇总所有失败再一起报
            failed.append(f'{name}: {type(exc).__name__}: {exc}')
    if failed:
        raise SystemExit('导入失败：\n  ' + '\n  '.join(failed))
    print(f'  模块导入全部通过（{host.IMPL_NAME} 实现，跳过其他平台实现 {skipped} 个）')


def _get(url, timeout=5):
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return resp.status, json.loads(resp.read().decode('utf-8'))


def main():
    print('== Windows 冒烟自检 ==')
    import_everything()

    from guard import schedule

    work = pathlib.Path(tempfile.mkdtemp(prefix='guard-smoke-'))
    state = work / 'state'
    state.mkdir()
    (work / 'ai').mkdir()
    (work / 'docs').mkdir()
    # 定时任务全部关掉：冒烟只验 HTTP 面，不做行情抓取、不扫 ADB、不动外部网络。
    sched = work / 'schedule.json'
    sched.write_text(json.dumps({'version': 2, 'deleted': [],
                                 'jobs': {job: {'enabled': False} for job in schedule._ORDER}}),
                     encoding='utf-8')

    port = int(os.environ.get('SMOKE_PORT', '18899'))
    env = {**os.environ,
           'GUARD_CONTROL_PORT': str(port),
           'GUARD_STATE_DIR': str(state),
           'GUARD_LOG_FILE': str(work / 'guard.log'),
           'GUARD_INSTANCE_LOCK': str(state / 'guard.lock'),
           'GUARD_SCHEDULE_STATE_PATH': str(sched),
           'GUARD_API_LOGS_DIR': str(state / 'api-logs'),
           'GUARD_AI_ROOT': str(work / 'ai'),
           'GUARD_BASE_DIR': str(work / 'docs'),
           'GUARD_SKIP_MANAGED_SERVICES': '1'}
    log_path = work / 'run.log'
    with open(log_path, 'wb') as logfh:
        proc = subprocess.Popen([sys.executable, str(ROOT / 'guard.py')], cwd=str(ROOT), env=env,
                                stdout=logfh, stderr=subprocess.STDOUT)
    print(f'  启动 pid={proc.pid} 端口 {port}，日志 {log_path}')
    base = f'http://127.0.0.1:{port}'
    problems = []
    try:
        deadline = time.time() + 120
        last = ''
        while time.time() < deadline:
            if proc.poll() is not None:
                raise SystemExit('进程提前退出（退出码 %s），日志：\n%s'
                                 % (proc.returncode, log_path.read_text('utf-8', 'replace')[-3000:]))
            try:
                code, body = _get(base + '/api/v1/snapshot')
                if code == 200 and body.get('ok'):
                    break
            except Exception as exc:  # noqa: BLE001 — 起服务期间连不上是常态
                last = f'{type(exc).__name__}: {exc}'
            time.sleep(1)
        else:
            raise SystemExit(f'120 秒内 /api/v1/snapshot 没应答：{last}')

        _, help_body = _get(base + '/help')
        _, units = _get(base + '/api/v1/units?kind=task')
        print(f'  /api/v1/snapshot ok，版本 {body.get("version")}')
        print(f'  /help ok；定时任务 {len(units.get("units") or [])} 条（全关）')
        if not help_body.get('ok'):
            problems.append('/help 不回 ok')
        if not units.get('ok'):
            problems.append('定时任务清单不回 ok')

        text = log_path.read_text('utf-8', 'replace')
        state_log = state / 'guard.log'
        if state_log.exists():
            text += state_log.read_text('utf-8', 'replace')
        for line in text.splitlines():
            if re.search(r'Traceback|ModuleNotFoundError|AttributeError', line):
                problems.append(f'日志异常：{line[:200]}')
                break
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()

    if problems:
        raise SystemExit('冒烟失败：\n  ' + '\n  '.join(problems))
    print('  冒烟通过')


if __name__ == '__main__':
    main()
