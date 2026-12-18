"""守护自更新（Windows 精简版）：从 Mac 的公开下载清单查新版、拉包、校验、换包重启。

通道与手机 App 相同：读 `/dl/versions.json`，按项目 `fangcun-win64` 比对 versionName。
手机 App 拉的是 APK，Windows 守护拉的是绿色包 zip；后者不能边跑边覆盖自己，
所以由脱离本进程的 PowerShell 帮手等本进程退出后再解压覆盖，并重新拉起计划任务。

自动检测只在 Windows 精简版上跑（启动后先等一会儿，之后每小时一次）；
接口与命令行都能手动触发，状态落 `state/update-state.json` 供 App/脚本查看。
"""
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request

from . import config, edition, log

_LOG = None
_LOCK = threading.Lock()
_WORKER = None
_STOP = threading.Event()

_STATE = {
    'phase': 'idle',          # idle | checking | downloading | verifying | applying | failed | done
    'message': '',
    'latestVersion': '',
    'updateAvailable': False,
    'checkedAt': '',
    'downloaded': 0,
    'total': 0,
    'lastResult': None,
}


def _logger():
    global _LOG
    if _LOG is None:
        _LOG = log.get_logger()
    return _LOG


def _state_path():
    return pathlib.Path(config.STATE_DIR) / 'update-state.json'


def _snapshot():
    return dict(_STATE)


def _save_state():
    try:
        path = _state_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(_STATE, ensure_ascii=False, indent=2), encoding='utf-8')
        os.replace(tmp, path)
    except OSError:
        pass


def _set(**kw):
    with _LOCK:
        _STATE.update(kw)
        if 'phase' in kw or 'message' in kw:
            _save_state()


def current_version():
    return config.GATEWAY_VERSION


def manifest_url():
    """更新清单地址：默认从 Mac 公网隧道取，IP 跟随本机 frpc 配置里的 serverAddr。"""
    override = (os.environ.get('GUARD_UPDATE_MANIFEST_URL') or config.UPDATE_MANIFEST_URL or '').strip()
    if override:
        return override
    host = config.frp_server_host()
    port = int(os.environ.get('GUARD_UPDATE_SOURCE_PORT') or config.UPDATE_SOURCE_PORT)
    return f'http://{host}:{port}/dl/versions.json'


def _version_tuple(value):
    bits = re.findall(r'\d+', str(value or ''))
    return tuple(int(x) for x in bits) if bits else ()


def is_newer(latest, current):
    a, b = _version_tuple(latest), _version_tuple(current)
    if a and b:
        return a > b
    return bool(latest) and str(latest) != str(current)


def _package_root():
    override = (os.environ.get('GUARD_UPDATE_PACKAGE_DIR') or '').strip()
    if override:
        return pathlib.Path(override)
    root = pathlib.Path(config.PROJECT_ROOT).parent
    return root if (root / 'python' / 'python.exe').is_file() else None


def status():
    """当前状态（不联网）；打包方式与更新源一并给出，方便排查。"""
    with _LOCK:
        snap = dict(_STATE)
    root = _package_root()
    return {
        'ok': True,
        'supported': edition.lite() and sys.platform == 'win32' and root is not None,
        'currentVersion': current_version(),
        'latestVersion': snap.get('latestVersion') or '',
        'updateAvailable': bool(snap.get('updateAvailable')),
        'phase': snap.get('phase') or 'idle',
        'message': snap.get('message') or '',
        'downloaded': snap.get('downloaded') or 0,
        'total': snap.get('total') or 0,
        'checkedAt': snap.get('checkedAt') or '',
        'source': manifest_url(),
        'auto': bool(config.UPDATE_AUTO),
        'intervalSec': config.UPDATE_INTERVAL_SEC,
    }


def _fetch_manifest(url, timeout=10):
    req = urllib.request.Request(url, headers={'Accept': 'application/json',
                                               'User-Agent': f'guard/{current_version()}'})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode('utf-8'))


def _resolve_item(manifest, base_url):
    items = manifest.get('items') if isinstance(manifest, dict) else None
    if not isinstance(items, list):
        return None
    for item in items:
        if isinstance(item, dict) and item.get('project') == config.UPDATE_MANIFEST_PROJECT:
            raw = str(item.get('url') or '').strip()
            url = raw if raw.startswith('http') else urllib.parse.urljoin(base_url, raw)
            out = dict(item)
            out['url'] = url
            return out
    return None


def _check_detail(timeout=10):
    source = manifest_url()
    cur = current_version()
    now = time.strftime('%Y-%m-%dT%H:%M:%S%z')
    try:
        manifest = _fetch_manifest(source, timeout=timeout)
        item = _resolve_item(manifest, source)
        if not item:
            result = {'ok': False, 'error': 'update-item-missing',
                      'message': '更新清单里没有 Windows 守护这一项',
                      'currentVersion': cur, 'latestVersion': '', 'updateAvailable': False,
                      'source': source, 'checkedAt': now}
            _set(phase='failed', message=result['message'], checkedAt=now, updateAvailable=False,
                 lastResult=result)
            return result
        latest = str(item.get('versionName') or '')
        available = is_newer(latest, cur)
        result = {
            'ok': True,
            'currentVersion': cur,
            'latestVersion': latest,
            'updateAvailable': available,
            'url': item.get('url') or '',
            'size': int(item.get('size') or 0),
            'sha256': str(item.get('sha256') or ''),
            'publishedAt': str(item.get('publishedAt') or ''),
            'source': source,
            'checkedAt': now,
        }
        _set(phase='idle' if not available else 'update-available',
             message='' if available else f'已是最新版本 {cur}',
             latestVersion=latest, updateAvailable=available, checkedAt=now,
             lastResult={k: v for k, v in result.items() if k != 'url'})
        return result
    except Exception as exc:  # noqa: BLE001 — 网络失败要如实回报而不是抛 500
        message = f'连不上更新通道：{str(exc)[:160]}'
        result = {'ok': False, 'error': 'update-check-failed', 'message': message,
                  'currentVersion': cur, 'latestVersion': '', 'updateAvailable': False,
                  'source': source, 'checkedAt': now}
        _set(phase='failed', message=message, checkedAt=now, updateAvailable=False,
             lastResult=result)
        return result


def check():
    """查一次更新清单（不下载）。"""
    _set(phase='checking', message='正在检查更新…')
    return _check_detail()


def _download(url, target, sha256):
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix('.part')
    req = urllib.request.Request(url, headers={'User-Agent': f'guard/{current_version()}'})
    digest = hashlib.sha256()
    got = 0
    with urllib.request.urlopen(req, timeout=60) as resp, open(tmp, 'wb') as fh:
        total = int(resp.headers.get('Content-Length') or 0)
        with _LOCK:
            _STATE.update(phase='downloading', message='正在下载更新包…', downloaded=0, total=total)
            _save_state()
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            fh.write(chunk)
            digest.update(chunk)
            got += len(chunk)
            with _LOCK:
                _STATE['downloaded'] = got
        fh.flush()
        os.fsync(fh.fileno())
    if sha256 and digest.hexdigest().lower() != sha256.lower():
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise ValueError('安装包校验失败（sha256 不一致）')
    os.replace(tmp, target)
    return got


_APPLY_PS1 = r'''
param(
    [Parameter(Mandatory=$true)][string]$Zip,
    [Parameter(Mandatory=$true)][string]$Root,
    [string]$TaskName = 'FangcunGuard',
    [string]$ServiceName = '',
    [Parameter(Mandatory=$true)][string]$Log
)
$ErrorActionPreference = 'Stop'
function Note([string]$m) {
    try { Add-Content -LiteralPath $Log -Value ("[{0}] {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $m) -Encoding UTF8 } catch {}
}
function Stop-Old {
    if ($ServiceName) {
        Stop-Service -Name $ServiceName -Force -ErrorAction SilentlyContinue
    } else {
        & schtasks.exe /End /TN $TaskName 2>$null | Out-Null
    }
    Start-Sleep -Seconds 2
    # 任务结束后仍有子进程（bridge / frpc）还抱着包内的 python.exe，一并停掉再覆盖
    Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
        Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($Root, [StringComparison]::OrdinalIgnoreCase) -and $_.ProcessId -ne $PID } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Start-Sleep -Seconds 1
}
function Start-New {
    if ($ServiceName) {
        Start-Service -Name $ServiceName -ErrorAction SilentlyContinue
    } else {
        & schtasks.exe /Run /TN $TaskName 2>$null | Out-Null
    }
}
Note "准备替换更新包：$Zip"
try {
    Start-Sleep -Seconds 4
    Stop-Old
    $stage = Join-Path (Split-Path -Parent $Zip) 'stage'
    if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force }
    Expand-Archive -LiteralPath $Zip -DestinationPath $stage -Force
    $inner = Get-ChildItem -LiteralPath $stage -Directory | Select-Object -First 1
    if (-not $inner) { throw '更新包里没有顶层目录' }
    & robocopy.exe $inner.FullName $Root /E /NFL /NDL /NJH /NJS /NP /R:3 /W:2 | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "覆盖文件失败（robocopy exit $LASTEXITCODE）" }
    Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue
    Start-New
    Note "更新完成并已重启：$Root"
} catch {
    Note ("更新失败：" + $_.Exception.Message)
    try { Start-New } catch {}
    exit 1
}
'''


def _launch_helper(zip_path, root):
    work = pathlib.Path(config.STATE_DIR) / 'update'
    work.mkdir(parents=True, exist_ok=True)
    script = work / 'apply-update.ps1'
    script.write_text(_APPLY_PS1, encoding='utf-8')
    log_path = work / 'update.log'
    task = os.environ.get('GUARD_TASK_NAME', 'FangcunGuard')
    service = os.environ.get('GUARD_SERVICE_NAME', '')
    cmd = ['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
           '-File', str(script), '-Zip', str(zip_path), '-Root', str(root),
           '-TaskName', task, '-ServiceName', service, '-Log', str(log_path)]
    flags = 0x08000000 | 0x00000008  # CREATE_NO_WINDOW | DETACHED_PROCESS
    subprocess.Popen(cmd, cwd=str(root), stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=flags if os.name == 'nt' else 0)


def _apply_worker():
    log = _logger()
    try:
        detail = _check_detail()
        if not detail.get('ok'):
            _set(phase='failed', message=detail.get('message') or '检查更新失败')
            return
        if not detail.get('updateAvailable'):
            _set(phase='idle', message=f"已是最新版本 {current_version()}")
            return
        root = _package_root()
        if root is None or not edition.lite() or sys.platform != 'win32':
            msg = '只有装在 Windows 上的精简版守护能自更新'
            _set(phase='failed', message=msg)
            log.warning(msg)
            return
        latest = detail['latestVersion']
        target = pathlib.Path(config.STATE_DIR) / 'update' / f"{config.UPDATE_MANIFEST_PROJECT}-{latest}.zip"
        log.info(f'开始下载守护更新：{detail["url"]} -> {target}')
        _download(detail['url'], target, detail.get('sha256') or '')
        _set(phase='applying', message=f'已下载 {latest}，等待替换并重启…')
        log.info(f'更新包已校验，交给帮手替换：{target}')
        _launch_helper(target, root)
        time.sleep(1.0)
        # 本进程先停掉服务并退出，帮手在几秒后结束任务并覆盖文件
        from . import main as main_mod
        main_mod.shutdown()
    except Exception as exc:  # noqa: BLE001
        message = f'更新失败：{str(exc)[:200]}'
        log.warning(message)
        _set(phase='failed', message=message)


def apply():
    """下载并安装新版；已有任务在跑时不重复启动。"""
    global _WORKER
    if not edition.lite():
        return {'ok': False, 'error': 'unsupported',
                'message': '更新通道只给 Windows 精简版守护用'}
    with _LOCK:
        if _STATE.get('phase') in ('checking', 'downloading', 'applying'):
            return {'ok': True, 'started': False, 'state': dict(_STATE)}
        _STATE.update(phase='checking', message='正在检查更新…', lastResult=None)
        _save_state()
    _WORKER = threading.Thread(target=_apply_worker, name='guard-update', daemon=True)
    _WORKER.start()
    return {'ok': True, 'started': True, 'state': _snapshot()}


def _auto_loop():
    log = _logger()
    # 启动先留一点空窗：让守护/隧道/聊天桥都起来，再去拉清单
    if _STOP.wait(30):
        return
    while not _STOP.is_set():
        try:
            detail = _check_detail()
            if detail.get('ok') and detail.get('updateAvailable'):
                log.info(f"发现守护新版本 {detail.get('latestVersion')}（当前 {current_version()}），开始拉取")
                apply()
                return
            if not detail.get('ok'):
                log.warning(f"检查守护更新失败：{detail.get('message')}")
        except Exception as exc:  # noqa: BLE001
            log.warning(f'检查守护更新异常：{exc}')
        if _STOP.wait(max(60, config.UPDATE_INTERVAL_SEC)):
            break


def start():
    """启动后台自动检查（仅 Windows 精简版且未关闭自动更新）。"""
    if not config.UPDATE_AUTO or not edition.lite() or sys.platform != 'win32':
        return
    if _package_root() is None:
        return
    threading.Thread(target=_auto_loop, name='guard-update-auto', daemon=True).start()
