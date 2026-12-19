"""把守护打成解压即用的程序包：macOS 的 方寸.app 与 Windows 的绿色目录。

产物（`~/AI/output/fangcun/dist/`）：
    方寸-<版本>-mac<arch>/方寸.app          可直接双击/安装的程序包
    方寸-<版本>-mac<arch>.zip               整个目录的压缩包（保留符号链接与执行权限）
    方寸-<版本>-win64/                      绿色目录：app + python + site-packages + 安装脚本
    方寸-<版本>-win64.zip

包里有什么：内嵌 CPython 运行时 + 依赖（pyyaml / pypdf / zeroconf）+ guard 程序本体。
包里没有什么：业务数据（仍在 `~/AI`，可用 GUARD_AI_ROOT 指到别处）、安装包（dl/）、状态（state/）。

Windows 包打出来就是精简版（启动脚本置 GUARD_EDITION=lite）：只留 App 的聊天/文件/
技能/规则/模型/单元/定时任务与记忆/归档，其余接口在入口 404；运行期过滤，不是另一份代码。

用法：
    python3 scripts/build_dist.py                    # 按当前平台打包
    python3 scripts/build_dist.py --verify           # 解压到临时目录、备用端口真跑一遍
    python3 scripts/build_dist.py --target windows   # 只能在 Windows 上打（CI 也是）
    python scripts/build_dist.py --target windows --verify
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
import urllib.error
import urllib.request
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
HOME = pathlib.Path.home()
# AI 资产根：与守护同一口径，CI 里用 GUARD_AI_ROOT 把产物收到 runner 临时目录
AI = pathlib.Path(os.environ.get('GUARD_AI_ROOT') or (HOME / 'AI'))
TMP = AI / '.tmp' / 'dist-stage'
OUT = AI / 'output' / 'fangcun' / 'dist'
RUNTIME_SRC = HOME / '.local' / 'share' / 'uv' / 'python' / 'cpython-3.12.16-macos-aarch64-none'
SITE_SRC = ROOT / '.venv' / 'lib' / 'python3.12' / 'site-packages'
TPL = ROOT / 'packaging' / 'macos'
WIN_TPL = ROOT / 'packaging' / 'windows' / 'package'
# Windows 内嵌运行时：python.org 官方的 embeddable zip（无安装器、解压即用）。
# 版本与依赖跟 macOS 包同一套，只换目标平台；升级只改这里。
WIN_PYTHON = os.environ.get('GUARD_WIN_PYTHON', '3.12.10')
WIN_DEPS = ('pyyaml>=6.0', 'pypdf>=4.0', 'zeroconf>=0.131')
# Windows 那台没有 WiFi 可直连，App 只能从公网进，frpc 必须随包发（不指望目标机装过）。
FRP_VERSION = '0.72.0'
FRP_WIN_URL = (f'https://github.com/fatedier/frp/releases/download/v{FRP_VERSION}/'
               f'frp_{FRP_VERSION}_windows_amd64.zip')

# 进包的目录/文件：程序本体，不含业务数据
APP_ITEMS = ['guard', 'config', 'catalog', 'h5', 'toolplane', 'scripts', 'openapi.yaml', 'guard.py']
IGNORE = shutil.ignore_patterns('__pycache__', '*.pyc', '.DS_Store', '.pytest_cache')


def version():
    text = (ROOT / 'guard' / 'config.py').read_text(encoding='utf-8')
    m = re.search(r"^GATEWAY_VERSION = '([^']+)'", text, re.M)
    if not m:
        raise SystemExit('读不到 config.GATEWAY_VERSION')
    return m.group(1)


def run(cmd, **kw):
    print('  $ ' + ' '.join(str(c) for c in cmd))
    return subprocess.run([str(c) for c in cmd], check=True, **kw)


def build_macos():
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


def _fetch(url, dest):
    """下载打包素材：GitHub release 偶发断连，重试三次再放弃（已下载过的直接跳过）。"""
    print(f'  $ 下载 {url}')
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=120) as r, open(dest, 'wb') as fh:
                shutil.copyfileobj(r, fh)
            return
        except OSError as exc:
            if attempt == 2:
                raise SystemExit(f'下载失败（{exc}）：{url}\n可以手动下载后放到 {dest}')
            time.sleep(2 * (attempt + 1))


_WIN_EXCLUDE = (
    # 语音识别（含 B 站字幕转写链路）
    'guard/api/asr.py', 'guard/services/dictation.py', 'guard/ports/asr.py',
    # 漫剧追更
    'guard/api/manju.py', 'guard/manju.py', 'h5/manju',
    # 行情
    'guard/stock_quote.py',
    # 浏览器
    'guard/browser.py',
    # B 站
    'guard/services/bili.py', 'guard/ports/bili.py',
    # 安卓构建配对
    'guard/wireless_adb.py',
    # macOS 本机控制（含早听/本机音频退出）
    'guard/platform/macos.py', 'guard/morning_audio.py',
    # mDNS 上线监听（心跳上报）
    'guard/android_mdns_listen.py',
    # /dl 安装包托管（Windows 不托管安装包）
    'guard/api/downloads.py',
)


def _strip_win_excluded(appdir):
    """Windows 精简版包里直接删掉不在 Windows 上提供的功能文件；路由表也已裁掉，不留空壳。"""
    for rel in _WIN_EXCLUDE:
        target = appdir / rel
        if target.is_dir():
            shutil.rmtree(target, ignore_errors=True)
        elif target.exists():
            target.unlink()


def build_windows():
    """Windows 绿色包：内嵌 CPython + 依赖 + 程序本体 + 安装脚本。

    在 macOS/Linux 上也能打：内嵌运行时与依赖都是现成 wheel/zip，按目标平台取二进制即可。
    代价是打出来的包**没在本机试跑过**（python.exe 跑不起来），只能靠 CI 或真机验收。
    """
    cross = sys.platform != 'win32'
    ver = version()
    name = f'方寸-{ver}-win64'
    stage = TMP / name
    py_dir = stage / 'python'

    for p in (WIN_TPL,):
        if not p.exists():
            raise SystemExit(f'缺少打包素材：{p}')

    shutil.rmtree(stage, ignore_errors=True)
    py_dir.mkdir(parents=True)

    # 1) 内嵌运行时
    embed = TMP / f'python-{WIN_PYTHON}-embed-amd64.zip'
    if not embed.exists():
        _fetch(f'https://www.python.org/ftp/python/{WIN_PYTHON}/python-{WIN_PYTHON}-embed-amd64.zip',
               embed)
    with zipfile.ZipFile(embed) as z:
        z.extractall(py_dir)

    # 2) 依赖装进 site-packages（只取 wheel，不在目标机编译）
    site = stage / 'site-packages'
    print('安装依赖…')
    pip_args = [sys.executable, '-m', 'pip', 'install', '--disable-pip-version-check',
                '--no-compile', '--only-binary=:all:', '--target', site]
    if cross:
        # 跨平台：按目标解释器与平台取二进制（含 cp312-win_amd64 的 .pyd）
        pip_args += ['--platform', 'win_amd64', '--python-version', '3.12',
                     '--implementation', 'cp']
    run([*pip_args, *WIN_DEPS])

    # 3) 程序本体
    print('拷入 guard 程序本体…')
    appdir = stage / 'app'
    appdir.mkdir()
    for item in APP_ITEMS:
        src = ROOT / item
        dst = appdir / item
        if src.is_dir():
            shutil.copytree(src, dst, ignore=IGNORE, symlinks=True)
        else:
            shutil.copy2(src, dst)

    _strip_win_excluded(appdir)

    # 4) 解开内嵌解释器的 ._pth：默认只认同目录，且禁用 site/环境变量。
    #    这两行就是把 app 与 site-packages 接进来的唯一开关；漏掉时症状是
    #    「python.exe 能跑、一 import guard 就 ModuleNotFoundError」。
    pth = next(py_dir.glob('python*._pth'), None)
    if pth is None:
        raise SystemExit('内嵌运行时里没有 ._pth，包结构变了')
    # embeddable 包里的标准库归档固定叫 python<主><次>.zip（3.12.10 → python312.zip），
    # 不能把补丁号拼进去（曾写成 python31210.zip，Windows 上解释器一启动就找不到标准库）。
    win_zip = 'python' + ''.join(WIN_PYTHON.split('.')[:2]) + '.zip'
    pth.write_text(f'{win_zip}\n.\n'
                   '..\\site-packages\n..\\app\nimport site\n', encoding='utf-8')

    # 5) 壳：启动 / 安装 / 卸载 / 说明
    for name_file in ('run-guard.cmd', 'run-guard.vbs', 'install.ps1', 'uninstall.ps1', '使用说明.md'):
        shutil.copy2(WIN_TPL / name_file, stage / name_file)

    # 5b) frpc：精简版唯一的外部入口。只用官方 release 里的二进制，不在目标机装东西。
    print('放入 frpc（Windows amd64）…')
    frp_zip = TMP / f'frp_{FRP_VERSION}_windows_amd64.zip'
    if not frp_zip.exists():
        _fetch(FRP_WIN_URL, frp_zip)
    with zipfile.ZipFile(frp_zip) as z:
        member = next((n for n in z.namelist() if n.endswith('/frpc.exe')), None)
        if member is None:
            raise SystemExit(f'frp 包里没有 frpc.exe：{frp_zip}')
        (stage / 'frpc').mkdir()
        with z.open(member) as src, open(stage / 'frpc' / 'frpc.exe', 'wb') as dst:
            shutil.copyfileobj(src, dst)

    # 6) 机械自检：内嵌解释器能不能导入整套程序（不启服务、不碰网络）。
    #    跨平台打包跑不了 python.exe，改成检查关键二进制与文件到位；真导入等 CI/真机。
    if cross:
        must = [py_dir / 'python.exe', site / 'yaml' / '_yaml.cp312-win_amd64.pyd',
                site / 'zeroconf' / '_core.py', appdir / 'guard' / 'main.py',
                stage / 'frpc' / 'frpc.exe', appdir / 'config' / 'frpc-windows.toml']
        missing = [str(p) for p in must if not p.exists()]
        if missing:
            raise SystemExit('跨平台打包缺件：\n' + '\n'.join(missing))
        print('  ! 跨平台打包：未在 Windows 上试跑，安装前建议先在真机跑 install.ps1')
    else:
        probe = subprocess.run(
            [str(py_dir / 'python.exe'), '-c',
             'import sys; sys.path.insert(0, sys.argv[1]);'
             ' import yaml, pypdf, zeroconf; from guard import main, control; print("import-ok")',
             str(appdir)],
            env={**os.environ, 'GUARD_STATE_DIR': str(TMP / 'probe-state'),
                 'GUARD_EDITION': 'lite'},
            capture_output=True, text=True)
        if 'import-ok' not in probe.stdout:
            raise SystemExit('包内程序导入失败：\n' + probe.stdout + probe.stderr)

    # 7) 压缩
    OUT.mkdir(parents=True, exist_ok=True)
    zip_path = OUT / f'{name}.zip'
    if zip_path.exists():
        zip_path.unlink()
    print('压缩…')
    shutil.make_archive(str(OUT / name), 'zip', root_dir=stage.parent, base_dir=stage.name)
    size = zip_path.stat().st_size / 1024 / 1024
    total = sum(p.stat().st_size for p in stage.rglob('*') if p.is_file()) / 1024 / 1024
    print(f'产物：{zip_path}（{size:.0f} MB，解压后 {total:.0f} MB）')
    return stage, zip_path


def verify_windows(stage, ver):
    """直接拿打出来的目录试跑：备用端口 + 临时状态，验完就关。

    与 macOS 的 --verify 同一口径（真起一遍再打接口），只是不起 .app、不碰线上子服务。
    """
    py = stage / 'python' / 'python.exe'
    appdir = stage / 'app'
    work = TMP / 'win-verify'
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    port = 18998
    env = {**os.environ,
           'GUARD_EDITION': 'lite',
           'GUARD_CONTROL_PORT': str(port),
           'GUARD_STATE_DIR': str(work / 'state'),
           'GUARD_INSTANCE_LOCK': str(work / 'guard.lock'),
           'GUARD_SCHEDULE_STATE_PATH': str(work / 'schedule-state.json'),
           'GUARD_LOG_FILE': str(work / 'run.log'),
           # 只验 HTTP 面：不认领、不启停本机任何子服务
           'GUARD_SKIP_MANAGED_SERVICES': '1',
           'PYTHONUTF8': '1'}
    (work / 'schedule-state.json').write_text(
        json.dumps({'version': 2, 'deleted': [], 'jobs': {'opencode_distill': {'enabled': False}}}),
        encoding='utf-8')
    log_path = work / 'run.log'
    with open(log_path, 'wb') as logfh:
        proc = subprocess.Popen([str(py), str(appdir / 'guard.py')], env=env,
                                stdout=logfh, stderr=subprocess.STDOUT,
                                creationflags=getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0))
    print(f'  试跑 pid={proc.pid}，端口 {port}（lite 版，子服务不启停）')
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

        problems = []
        _, help_body = _get(f'http://127.0.0.1:{port}/help')
        _, units = _get(f'http://127.0.0.1:{port}/api/v1/units?kind=task')
        if not help_body.get('ok'):
            problems.append('/help 不回 ok')
        if body.get('version') != ver:
            problems.append(f'/api/v1/snapshot 版本 {body.get("version")!r} 与包版本 {ver!r} 不一致')
        if [u['id'] for u in units.get('units') or []] != ['opencode_distill']:
            problems.append(f'lite 版任务清单不对：{[u["id"] for u in units.get("units") or []]}')
        if '行情' in (help_body.get('menu') or {}):
            problems.append('/help 里还留着「行情」菜单')
        for probe in ('/api/v1/stocks/quotes?symbols=600346', '/v1/market?kind=quote'):
            try:
                _get(f'http://127.0.0.1:{port}{probe}')
                problems.append(f'{probe} 应 404，实际有应答')
            except urllib.error.HTTPError as exc:
                if exc.code != 404:
                    problems.append(f'{probe} 应 404，实际 {exc.code}')
        text = log_path.read_text('utf-8', 'replace')
        if 'Traceback' in text:
            problems.append('日志里有 Traceback')
        if problems:
            raise SystemExit('试跑有问题：' + '；'.join(problems))
        print('  试跑通过：snapshot/help/任务清单/裁剪 404 均符合预期')
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()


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
    work = AI / '.tmp' / 'dist-verify'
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
           'GUARD_WEBSEARCH_PORT': '18895',
           'GUARD_STATE_DIR': str(state),
           'GUARD_INSTANCE_LOCK': str(state / 'guard.lock'),
           'GUARD_SCHEDULE_STATE_PATH': str(sched),
           'GUARD_API_LOGS_DIR': str(state / 'api-logs'),
           'GUARD_LOG_FILE': str(work / 'run.log'),
           # 自检只验 HTTP 面：不认领、不启停线上正在跑的 tunnel/bridge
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


def _sha256(path):
    import hashlib
    digest = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def publish_windows(zip_path, ver):
    """把 Windows 包写进公开下载目录并登记 versions.json（自更新通道的落点）。

    两个文件名：固定 `fangcun-win64-latest.zip` 给 Windows 守护自更新拉，
    带版本号的一份留着手工下载；versions.json 里的 project=fangcun-win64 是同一真相。
    """
    root = pathlib.Path(os.environ.get('GUARD_DL_ROOT') or (ROOT / 'dl'))
    root.mkdir(parents=True, exist_ok=True)
    latest_name = 'fangcun-win64-latest.zip'
    version_name = f'fangcun-{ver}-win64.zip'
    for name in (latest_name, version_name):
        tmp = root / f'.{name}.part'
        shutil.copyfile(zip_path, tmp)
        os.replace(tmp, root / name)
    latest = root / latest_name
    manifest = root / 'versions.json'
    items = []
    if manifest.is_file():
        try:
            items = json.loads(manifest.read_text(encoding='utf-8')).get('items') or []
        except (ValueError, OSError):
            items = []
    project = 'fangcun-win64'
    entry = {
        'project': project,
        'name': '方寸守护（Windows）',
        'platform': 'windows',
        'edition': 'lite',
        'versionName': ver,
        'size': latest.stat().st_size,
        'sha256': _sha256(latest),
        'url': f'/dl/{latest_name}',
        'downloadUrl': f'/dl/{version_name}',
        'publishedAt': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
    }
    items = [it for it in items if isinstance(it, dict) and it.get('project') != project]
    items.append(entry)
    items.sort(key=lambda it: it.get('project') or '')
    payload = {'schemaVersion': 1,
               'updated': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
               'items': items}
    tmp = root / '.versions.json.part'
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    os.replace(tmp, manifest)
    print(f'已发布更新通道：{latest}（{latest.stat().st_size / 1024 / 1024:.0f} MB），'
          f'清单项目 {project} = {ver}')
    return latest


def main():
    target = 'windows' if os.name == 'nt' else 'macos'
    if '--target' in sys.argv:
        target = sys.argv[sys.argv.index('--target') + 1].strip().lower()
    if target == 'windows':
        stage, zip_path = build_windows()
    elif target == 'macos':
        stage, zip_path = build_macos()
    else:
        raise SystemExit(f'不认识的 --target {target!r}（只支持 macos / windows）')
    if '--verify' in sys.argv:
        if target == 'windows':
            if sys.platform != 'win32':
                raise SystemExit('--verify 要用包里的 python.exe 真起一遍，只能在 Windows 上跑')
            verify_windows(stage, version())
        else:
            verify(zip_path, version())
    if target == 'windows' and '--no-publish' not in sys.argv:
        publish_windows(zip_path, version())
    print('完成。')


if __name__ == '__main__':
    main()
