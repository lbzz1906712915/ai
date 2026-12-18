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
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def import_everything():
    """逐个 import guard 下能在这台机器上加载的模块：任何 POSIX-only 顶层依赖都会在这里暴露。"""
    import guard
    from guard import platform as host

    # 独立脚本（子进程跑，不在服务端 import 图里）：scan_runner 顶层 import cv2/numpy，
    # lite 版不带这两个包，也不提供扫描增强接口——它不该被当成冒烟失败。
    standalone = {'guard.scan_runner'}

    failed = []
    skipped = 0
    for mod in pkgutil.walk_packages(guard.__path__, prefix='guard.'):
        name = mod.name
        leaf = name.rsplit('.', 1)[-1]
        if leaf.startswith('_') or name in standalone:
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


def _grid_ids(tools):
    """App 工具宫格的条目：排除核心坞（core）、首页长条（homeStrip）和分组页（group）。"""
    return [str(t.get('id') or '') for t in tools
            if not t.get('core') and not t.get('homeStrip') and not t.get('group')]


def check_tool_grid(base, manifest):
    """工具宫格回归：lite 不列已裁掉的工具（如 manju），宫格条目与登记表一致。"""
    problems = []
    try:
        _, body = _get(base + '/api/v1/tools')
    except Exception as exc:  # noqa: BLE001 — 接口本身不通也要报成这一项失败
        return [f'/api/v1/tools 请求失败：{type(exc).__name__}: {exc}']
    tools = body.get('tools')
    if body.get('ok') is not True or not isinstance(tools, list):
        return ['/api/v1/tools 不回 ok，或 tools 不是数组']
    expected = [t for t in manifest.TOOLS if t.get('lite', True)]
    expectations = [str(t.get('id') or '') for t in expected]
    actual = [str(t.get('id') or '') for t in tools]
    if actual != expectations:
        problems.append(f'lite 工具清单与登记表不一致：接口 {actual}，期望 {expectations}')
    if 'manju' in actual:
        problems.append('lite 工具宫格仍列出已裁掉的 manju（漫剧追更）')
    expected_grid = _grid_ids(expected)
    actual_grid = _grid_ids(tools)
    if actual_grid != expected_grid:
        problems.append(f'lite 工具宫格条目不对：接口 {actual_grid}，期望 {expected_grid}')
    if any(t.get('lite') is False for t in tools):
        problems.append('lite 的 /api/v1/tools 返回了 lite=False 的工具')
    return problems


def main():
    print('== Windows 冒烟自检 ==')
    # 冒烟验的就是 Windows 精简版：先在进程里定好版本，再 import guard（排班表在 import 时成形）。
    os.environ.setdefault('GUARD_EDITION', 'lite')
    import_everything()

    from guard import schedule, tool_manifest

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
        if help_body.get('edition') != 'lite':
            problems.append(f'/help 的 edition 不是 lite：{help_body.get("edition")!r}')
        if not units.get('ok'):
            problems.append('定时任务清单不回 ok')
        grid_problems = check_tool_grid(base, tool_manifest)
        problems.extend(grid_problems)
        if not grid_problems:
            print('  工具宫格通过：lite 清单不含 manju，宫格条目与登记表一致')
        # lite 版的裁剪要真的生效：范围外接口 404，自述里也不能留「行情」这种空菜单。
        if '行情' in (help_body.get('menu') or {}):
            problems.append('/help 里还留着「行情」菜单')
        for probe in ('/api/v1/stocks/quotes?symbols=600346', '/v1/market?kind=quote',
                      '/api/v1/manju/follows'):
            try:
                _get(base + probe, timeout=5)
                problems.append(f'{probe} 应 404，实际有应答')
            except urllib.error.HTTPError as exc:
                if exc.code != 404:
                    problems.append(f'{probe} 应 404，实际 {exc.code}')
            except Exception as exc:  # noqa: BLE001 — 连不上算失败
                problems.append(f'{probe} 探测失败：{type(exc).__name__}: {exc}')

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
