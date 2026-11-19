"""把守护打成解压即用的 macOS 程序包（P6）。

产物（`~/AI/output/dist/`）：
    方寸-<版本>-mac<arch>/方寸.app          可直接双击/安装的程序包
    方寸-<版本>-mac<arch>/使用说明.md
    方寸-<版本>-mac<arch>.zip               整个目录的压缩包（保留符号链接与执行权限）

包里有什么：内嵌 CPython 3.12 运行时 + 依赖（pyyaml / pypdf）+ guard 程序本体。
包里没有什么：业务数据（仍在 `~/AI`，可用 GUARD_AI_ROOT 指到别处）、安装包（dl/）、状态（state/）。

用法：
    python3 scripts/build_dist.py            # 只打包
    python3 scripts/build_dist.py --verify   # 打包后解压到临时目录、用备用端口真跑一遍再关掉
"""
import json
import os
import pathlib
import platform
import re
import shutil
import signal
import subprocess
import sys
import time
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
HOME = pathlib.Path.home()
TMP = HOME / 'AI' / '.tmp' / 'dist-stage'
OUT = HOME / 'AI' / 'output' / 'dist'
RUNTIME_SRC = HOME / '.local' / 'share' / 'uv' / 'python' / 'cpython-3.12.16-macos-aarch64-none'
SITE_SRC = ROOT / '.venv' / 'lib' / 'python3.12' / 'site-packages'
TPL = ROOT / 'packaging' / 'macos'

# 进包的目录/文件：程序本体，不含业务数据
APP_ITEMS = ['guard', 'config', 'h5', 'toolplane', 'scripts', 'openapi.yaml', 'guard.py']
IGNORE = shutil.ignore_patterns('__pycache__', '*.pyc', '.DS_Store')


def version():
    text = (ROOT / 'guard' / 'config.py').read_text(encoding='utf-8')
    m = re.search(r"^GATEWAY_VERSION = '([^']+)'", text, re.M)
    if not m:
        raise SystemExit('读不到 config.GATEWAY_VERSION')
    return m.group(1)


def run(cmd, **kw):
    print('  $ ' + ' '.join(str(c) for c in cmd))
    return subprocess.run([str(c) for c in cmd], check=True, **kw)


def build():
    ver = version()
    arch = platform.machine()          # arm64 / x86_64
    name = f'方寸-{ver}-{arch}'
    stage = TMP / name
    app = stage / '方寸.app'
    res = app / 'Contents' / 'Resources'

    for p in (RUNTIME_SRC, SITE_SRC, TPL):
        if not p.exists():
            raise SystemExit(f'缺少打包素材：{p}')

    shutil.rmtree(TMP, ignore_errors=True)
    (app / 'Contents' / 'MacOS').mkdir(parents=True)
    res.mkdir(parents=True)

    # 1) 内嵌运行时与依赖（ditto 保留符号链接、权限位）
    print('拷入 Python 运行时与依赖…')
    run(['ditto', RUNTIME_SRC, res / 'python'])
    run(['ditto', SITE_SRC, res / 'site-packages'])

    # 2) 程序本体
    print('拷入 guard 程序本体…')
    appdir = res / 'app'
    appdir.mkdir()
    for item in APP_ITEMS:
        src = ROOT / item
        dst = appdir / item
        if src.is_dir():
            shutil.copytree(src, dst, ignore=IGNORE, symlinks=True)
        else:
            shutil.copy2(src, dst)

    # 3) 壳：Info.plist / 启动器 / 安装卸载脚本 / 说明
    (app / 'Contents' / 'Info.plist').write_text(
        (TPL / 'Info.plist').read_text(encoding='utf-8').replace('{{VERSION}}', ver),
        encoding='utf-8')
    for pair in (('launcher.sh', app / 'Contents' / 'MacOS' / 'fangcun'),
                 ('install.command', res / 'install.command'),
                 ('uninstall.command', res / 'uninstall.command')):
        shutil.copy2(TPL / pair[0], pair[1])
        pair[1].chmod(0o755)
    shutil.copy2(TPL / '使用说明.md', stage / '使用说明.md')

    # 4) 机械自检：关键文件在不在、内嵌解释器能不能导入整套程序
    must = [app / 'Contents' / 'Info.plist', app / 'Contents' / 'MacOS' / 'fangcun',
            res / 'python' / 'bin' / 'python3', appdir / 'guard.py',
            appdir / 'guard' / 'main.py', res / 'site-packages' / 'yaml', res / 'install.command']
    missing = [str(p) for p in must if not p.exists()]
    if missing:
        raise SystemExit('包内缺件：' + '、'.join(missing))
    probe = subprocess.run(
        [str(res / 'python' / 'bin' / 'python3'), '-c',
         'import sys, yaml, pypdf; sys.path.insert(0, sys.argv[1]);'
         ' from guard import main, control; print("import-ok")', str(appdir)],
        env={**os.environ, 'PYTHONPATH': str(res / 'site-packages'),
             'GUARD_STATE_DIR': str(TMP / 'probe-state')},
        capture_output=True, text=True)
    if 'import-ok' not in probe.stdout:
        raise SystemExit('包内程序导入失败：\n' + probe.stdout + probe.stderr)

    # 5) 压缩（--keepParent 让解压后是一个目录，不是一堆散文件）
    OUT.mkdir(parents=True, exist_ok=True)
    zip_path = OUT / f'{name}.zip'
    if zip_path.exists():
        zip_path.unlink()
    print('压缩…')
    run(['ditto', '-c', '-k', '--sequesterRsrc', '--keepParent', stage, zip_path])
    size = zip_path.stat().st_size / 1024 / 1024
    total = sum(p.stat().st_size for p in stage.rglob('*') if p.is_file()) / 1024 / 1024
    print(f'产物：{zip_path}（{size:.0f} MB，解压后 {total:.0f} MB）')
    return stage, zip_path


def _job_ids(appdir, res):
    """包内程序登记的定时任务 id：验收时全部关掉，免得试跑真的去碰手机和网络。"""
    out = subprocess.run(
        [str(res / 'python' / 'bin' / 'python3'), '-c',
         'import sys, json; sys.path.insert(0, sys.argv[1]);'
         ' from guard import schedule; print(json.dumps(sorted(schedule.JOBS)))', str(appdir)],
        env={**os.environ, 'PYTHONPATH': str(res / 'site-packages'),
             'GUARD_STATE_DIR': str(TMP / 'probe-state-2')},
        capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def _get(url, timeout=3):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.status, json.loads(r.read().decode('utf-8'))


def verify(zip_path, ver):
    """解压到临时目录、用备用端口真起一遍，确认它能独立运行。"""
    work = HOME / 'AI' / '.tmp' / 'dist-verify'
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    print('解压到临时目录试跑…')
    run(['ditto', '-x', '-k', zip_path, work], stdout=subprocess.DEVNULL)

    app = next(work.glob('*/方寸.app'), None)
    if app is None:
        raise SystemExit('解压后找不到 方寸.app')
    res = app / 'Contents' / 'Resources'
    appdir = res / 'app'
    port = 18999
    state = work / 'state'
    sched = work / 'schedule-state.json'
    jobs = _job_ids(appdir, res)
    sched.write_text(json.dumps({'version': 2, 'deleted': [],
                                 'jobs': {j: {'enabled': False} for j in jobs}}),
                     encoding='utf-8')

    env = {**os.environ,
           'GUARD_CONTROL_PORT': str(port),
           'GUARD_QUOTA_RELAY_PORT': '18896',
           'GUARD_BAI_PROXY_PORT': '18898',
           'GUARD_OPENGO_PROXY_PORT': '18897',
           'GUARD_WEBSEARCH_PORT': '18895',
           'GUARD_STATE_DIR': str(state),
           'GUARD_INSTANCE_LOCK': str(state / 'guard.lock'),
           'GUARD_SCHEDULE_STATE_PATH': str(sched),
           'GUARD_API_LOGS_DIR': str(state / 'api-logs'),
           'GUARD_LOG_FILE': str(work / 'run.log'),
           # 自检只验 HTTP 面：不认领、不启停线上正在跑的 practice/tunnel/bridge
           'GUARD_SKIP_MANAGED_SERVICES': '1'}
    log_path = work / 'run.log'
    with open(log_path, 'wb') as logfh:
        proc = subprocess.Popen([str(app / 'Contents' / 'MacOS' / 'fangcun')], env=env,
                                stdout=logfh, stderr=subprocess.STDOUT, start_new_session=True)
    print(f'  试跑 pid={proc.pid}，端口 {port}（定时任务已全部关闭）')
    try:
        deadline = time.time() + 90
        last = ''
        while time.time() < deadline:
            if proc.poll() is not None:
                raise SystemExit('试跑进程提前退出，日志：\n' + log_path.read_text('utf-8', 'replace')[-2000:])
            try:
                code, body = _get(f'http://127.0.0.1:{port}/api/v1/snapshot')
                if code == 200 and body.get('ok'):
                    break
            except Exception as exc:  # noqa: BLE001 — 起服务期间连接失败是常态
                last = str(exc)
            time.sleep(1)
        else:
            raise SystemExit('90 秒内 /api/v1/snapshot 没应答：' + last)

        _, help_body = _get(f'http://127.0.0.1:{port}/help')
        _, units = _get(f'http://127.0.0.1:{port}/api/v1/units?kind=task')
        text = log_path.read_text('utf-8', 'replace')
        state_log = state / 'guard.log'
        if state_log.exists():
            text += state_log.read_text('utf-8', 'replace')
        problems = []
        if not help_body.get('ok'):
            problems.append('/help 不回 ok')
        if 'Traceback' in text:
            problems.append('日志里有 Traceback')
        if not units.get('ok'):
            problems.append('定时任务单元清单不回 ok')
        version_now = body.get('version')
        print(f'  /api/v1/snapshot ok，版本 {version_now}；/help ok；任务 {len(units.get("units") or [])} 个（全关）')
        if version_now != ver:
            problems.append(f'/api/v1/snapshot 版本 {version_now!r} 与包版本 {ver!r} 不一致')
        if not (units.get('units') or []):
            problems.append('定时任务单元清单是空的（登记表没加载到）')
        if problems:
            raise SystemExit('试跑有问题：' + '；'.join(problems))
    finally:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except OSError:
            pass
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    print('试跑通过，已关闭；临时目录 ' + str(work))


def main():
    stage, zip_path = build()
    if '--verify' in sys.argv:
        verify(zip_path, version())
    print('完成。')


if __name__ == '__main__':
    main()
