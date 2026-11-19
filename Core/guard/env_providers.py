"""运行时上游：查最新版、拼下载地址、校验和解包后的入口。

只做「描述」，不落地：下载、解包、切换由 env_control 统一执行。新增一个运行时 =
在 catalog/units.toml 登记 provider（必要时带 repo），需要新上游口径时才在这里加函数。

平台口径统一用 host.SYSTEM / host.machine()，不要在业务层判断 sys.platform。
"""

import base64
import json
import os
import re
import subprocess
import urllib.request

from . import platform as host

TIMEOUT = 20
UA = {'User-Agent': 'guard-env/1.0'}


def _json(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return json.loads(resp.read().decode('utf-8'))


def _text(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return resp.read().decode('utf-8', 'replace')


def _triple():
    """平台三元组：python-build-standalone / uv 的发布包命名用。"""
    machine = host.machine()
    arch = 'aarch64' if machine in ('arm64', 'aarch64') else 'x86_64'
    if host.SYSTEM == 'darwin':
        return arch, f'{arch}-apple-darwin'
    if host.SYSTEM == 'windows':
        return arch, f'{arch}-pc-windows-msvc'
    return arch, f'{arch}-unknown-linux-gnu'


def _os_tag():
    return {'darwin': 'darwin', 'windows': 'windows'}.get(host.SYSTEM, 'linux')


def _github_release(repo):
    return _json(f'https://api.github.com/repos/{repo}/releases/latest')


def _asset(release, name):
    for item in release.get('assets') or []:
        if item.get('name') == name:
            return item
    return None


def _digest(asset):
    digest = str((asset or {}).get('digest') or '')
    return digest.split(':', 1)[1] if digest.startswith('sha256:') else None


def _version_tuple(text):
    return tuple(int(part) for part in re.findall(r'\d+', str(text))[:3])


# ---------------------------------------------------------------- 每个 provider
def _nodejs(unit_id, current=None):
    rows = _json('https://nodejs.org/dist/index.json')
    version = None
    for row in rows:
        ver = str(row.get('version') or '').lstrip('v')
        if ver and '-' not in ver:
            version = ver
            break
    return {'version': version, 'date': rows[0].get('date') if rows else None}, version


def _node_plan(version):
    arch, _ = _triple()
    arch = 'arm64' if arch == 'aarch64' else 'x64'
    if host.SYSTEM == 'darwin':
        name, ext = f'node-v{version}-darwin-{arch}', 'tar.gz'
    elif host.SYSTEM == 'windows':
        name, ext = f'node-v{version}-win-{arch}', 'zip'
    else:
        name, ext = f'node-v{version}-linux-{arch}', 'tar.gz'
    filename = f'{name}.{ext}'
    sha = None
    try:
        for line in _text(f'https://nodejs.org/dist/v{version}/SHASUMS256.txt').splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[1] == filename:
                sha = parts[0]
                break
    except OSError:
        pass
    return {'url': f'https://nodejs.org/dist/v{version}/{filename}', 'filename': filename,
            'archive': ext, 'sha256': sha}


def _python(unit_id, current=None):
    release = _github_release('astral-sh/python-build-standalone')
    _, triple = _triple()
    want = '.'.join(str(current or '3.14').split('.')[:2])
    best, best_ver = None, None
    for asset in release.get('assets') or []:
        name = str(asset.get('name') or '')
        match = re.match(rf'cpython-({re.escape(want)}\.\d+)\+\d+-{re.escape(triple)}-install_only\.tar\.gz$', name)
        if not match:
            continue
        ver = match.group(1)
        if best_ver is None or _version_tuple(ver) > _version_tuple(best_ver):
            best, best_ver = asset, ver
    if best is None:
        raise ValueError(f'上游没有 CPython {want}.x 的 {triple} 构建')
    return ({'version': best_ver, 'date': release.get('published_at'), 'url': best.get('browser_download_url'),
             'sha256': _digest(best)}, best_ver)


def _python_plan(version):
    release = _github_release('astral-sh/python-build-standalone')
    _, triple = _triple()
    pattern = re.compile(rf'cpython-{re.escape(version)}\+\d+-{re.escape(triple)}-install_only\.tar\.gz$')
    for asset in release.get('assets') or []:
        if pattern.match(str(asset.get('name') or '')):
            return {'url': asset['browser_download_url'], 'filename': asset['name'],
                    'archive': 'tar.gz', 'sha256': _digest(asset)}
    raise ValueError(f'上游没有 CPython {version} 的 {triple} 构建（最新 release 里未找到）')


def _gradle(unit_id, current=None):
    data = _json('https://services.gradle.org/versions/current')
    return {'version': str(data.get('version') or ''), 'date': data.get('buildTime')}, data.get('version')


def _gradle_plan(version):
    filename = f'gradle-{version}-bin.zip'
    sha = None
    try:
        sha = _text(f'https://services.gradle.org/distributions/{filename}.sha256').strip().split()[0]
    except OSError:
        pass
    return {'url': f'https://services.gradle.org/distributions/{filename}', 'filename': filename,
            'archive': 'zip', 'sha256': sha}


def _temurin(unit_id, current=None):
    major = str(current or '17').split('.')[0]
    arch = 'aarch64' if host.machine() in ('arm64', 'aarch64') else 'x64'
    os_name = 'mac' if host.SYSTEM == 'darwin' else ('windows' if host.SYSTEM == 'windows' else 'linux')
    rows = _json('https://api.adoptium.net/v3/assets/latest/'
                 f'{major}/hotspot?architecture={arch}&image_type=jdk&os={os_name}&vendor=eclipse')
    if not rows:
        raise ValueError(f'Adoptium 没有 JDK {major} 的 {os_name}/{arch} 包')
    return ({'version': rows[0]['version'].get('openjdk_version') or rows[0]['version']['semver'],
             'date': rows[0].get('release_name')},
            rows[0]['version'].get('openjdk_version') or rows[0]['version']['semver'])


def _temurin_plan(version):
    arch = 'aarch64' if host.machine() in ('arm64', 'aarch64') else 'x64'
    os_name = 'mac' if host.SYSTEM == 'darwin' else ('windows' if host.SYSTEM == 'windows' else 'linux')
    rows = _json(f'https://api.adoptium.net/v3/assets/version/{version}'
                 f'?architecture={arch}&image_type=jdk&os={os_name}&vendor=eclipse')
    if not rows:
        raise ValueError(f'Adoptium 没有 JDK {version} 的 {os_name}/{arch} 包')
    pkg = rows[0]['binary']['package']
    return {'url': pkg['link'], 'filename': pkg['name'],
            'archive': 'zip' if pkg['name'].endswith('.zip') else 'tar.gz',
            'sha256': pkg.get('checksum')}


# ---------------------------------------------------------------- opencode（官方 npm）
OPENCODE_META = 'https://opencode.ai/update/api/latest/cli/npm'
OPENCODE_SCOPE = '@opencode'


def _integrity_hex(integrity, algo):
    """npm 的 dist.integrity 是 "sha512-<base64>"，换成十六进制给下载校验用。"""
    text = str(integrity or '')
    prefix = f'{algo}-'
    if not text.startswith(prefix):
        return None
    try:
        return base64.b64decode(text[len(prefix):]).hex()
    except (ValueError, TypeError):
        return None


def _opencode_target():
    """平台包名口径与官方安装脚本一致：os-arch[-baseline][-musl]。"""
    arch = 'arm64' if host.machine() in ('arm64', 'aarch64') else 'x64'
    os_name = {'darwin': 'darwin', 'windows': 'windows'}.get(host.SYSTEM, 'linux')
    baseline = False
    if arch == 'x64':
        if os_name == 'darwin':
            try:
                out = subprocess.run(['sysctl', '-n', 'hw.optional.avx2_0'],
                                     capture_output=True, text=True, timeout=5).stdout.strip()
            except (OSError, subprocess.SubprocessError):
                out = '0'
            baseline = out != '1'
        elif os_name == 'linux':
            try:
                baseline = 'avx2' not in open('/proc/cpuinfo', encoding='utf-8', errors='replace').read().lower()
            except OSError:
                baseline = True
        elif os_name == 'windows':
            try:
                import ctypes
                baseline = not ctypes.windll.kernel32.IsProcessorFeaturePresent(40)
            except (AttributeError, OSError):
                baseline = False
    musl = False
    if os_name == 'linux':
        musl = os.path.exists('/etc/alpine-release')
        if not musl:
            try:
                musl = 'musl' in subprocess.run(['ldd', '--version'], capture_output=True,
                                                text=True, timeout=5).stdout.lower()
            except (OSError, subprocess.SubprocessError):
                pass
    target = f'{os_name}-{arch}'
    if baseline:
        target += '-baseline'
    if musl:
        target += '-musl'
    return target


def _opencode(unit_id, current=None):
    meta = _json(OPENCODE_META)
    version = str(meta.get('version') or '').lstrip('v')
    if not version:
        raise ValueError('官方更新接口没有返回版本号')
    return {'version': version, 'date': meta.get('time_updated')}, version


def _opencode_plan(version):
    target = _opencode_target()
    name = f'{OPENCODE_SCOPE}/cli-{target}'
    data = _json(f'https://registry.npmjs.org/{name.replace("/", "%2f")}/{version}')
    dist = data.get('dist') or {}
    sha512 = _integrity_hex(dist.get('integrity'), 'sha512')
    if not dist.get('tarball') or not sha512:
        raise ValueError(f'官方 npm 没有 {name}@{version} 的包或校验和')
    return {'url': dist['tarball'], 'filename': f'cli-{target}-{version}.tgz',
            'archive': 'tar.gz', 'sha512': sha512}


def _github(unit_id, current=None):
    from . import units as registry
    repo = (registry.unit(unit_id) or {}).get('repo')
    if not repo:
        raise ValueError(f'{unit_id} 没登记 repo，无法查上游')
    release = _github_release(repo)
    name = _github_asset_name(unit_id, release, current)
    asset = _asset(release, name)
    if asset is None:
        raise ValueError(f'{repo} 最新 release 里没有 {name}')
    return ({'version': str(release.get('tag_name') or '').lstrip('v'),
             'date': release.get('published_at')}, str(release.get('tag_name') or '').lstrip('v'))


def _github_asset_name(unit_id, release, version):
    arch, triple = _triple()
    if unit_id == 'uv':
        return f'uv-{triple}.zip' if host.SYSTEM == 'windows' else f'uv-{triple}.tar.gz'
    if unit_id == 'frpc':
        os_name = 'darwin' if host.SYSTEM == 'darwin' else ('windows' if host.SYSTEM == 'windows' else 'linux')
        return f'frp_{version}_{os_name}_{"arm64" if arch == "aarch64" else "amd64"}.tar.gz'
    if unit_id == 'opencode':
        if host.SYSTEM == 'darwin':
            return f'opencode-darwin-{"arm64" if arch == "aarch64" else "x64"}.zip'
        if host.SYSTEM == 'windows':
            return f'opencode-windows-{"arm64" if arch == "aarch64" else "x64"}.zip'
        return f'opencode-linux-{"arm64" if arch == "aarch64" else "x64"}.zip'
    # 通用兜底：release 里第一份当前平台的压缩包
    for item in release.get('assets') or []:
        name = str(item.get('name') or '')
        if name.endswith(('.tar.gz', '.zip')) and (_os_tag() in name or 'universal' in name):
            return name
    raise ValueError(f'{unit_id} 没有登记资产命名口径')


def _github_plan(unit_id, version):
    from . import units as registry
    repo = (registry.unit(unit_id) or {}).get('repo')
    tag = f'v{version}'
    try:
        release = _json(f'https://api.github.com/repos/{repo}/releases/tags/{tag}')
    except OSError:
        release = _github_release(repo)
    name = _github_asset_name(unit_id, release, version)
    asset = _asset(release, name)
    if asset is None:
        raise ValueError(f'{repo} {tag} 里没有 {name}')
    archive = 'zip' if name.endswith('.zip') else 'tar.gz'
    return {'url': asset['browser_download_url'], 'filename': name,
            'archive': archive, 'sha256': _digest(asset)}


def _manual(unit_id, current=None):
    raise ValueError(f'{unit_id} 按 pinned 人工维护，没有登记上游查询口径')


LATEST = {
    'nodejs-dist': _nodejs,
    'python-build-standalone': _python,
    'gradle-services': _gradle,
    'temurin': _temurin,
    'opencode-npm': _opencode,
    'github-release': _github,
    'manual': _manual,
}

PLAN = {
    'nodejs-dist': lambda unit, ver: _node_plan(ver),
    'python-build-standalone': lambda unit, ver: _python_plan(ver),
    'gradle-services': lambda unit, ver: _gradle_plan(ver),
    'temurin': lambda unit, ver: _temurin_plan(ver),
    'opencode-npm': lambda unit, ver: _opencode_plan(ver),
    'github-release': _github_plan,
}

# 解包后的入口（相对版本目录）；Windows 可执行文件补 .exe
BIN_REL = {
    'node': ('bin/node', 'node.exe'),
    'python': ('bin/python3.14', 'python.exe'),
    'gradle': ('bin/gradle', 'bin/gradle.bat'),
    'jdk': ('Contents/Home/bin/java', 'bin/java.exe'),
    'uv': ('uv', 'uv.exe'),
    'frpc': ('frpc', 'frpc.exe'),
    'zstd': ('zstd', 'zstd.exe'),
    'ffmpeg': ('bin/ffmpeg', 'ffmpeg.exe'),
    'opencode': ('bin/opencode', 'opencode.exe'),
    'android-sdk': ('platform-tools/adb', 'platform-tools/adb.exe'),
}

SMOKE = {
    'node': ['-v'],
    'python': ['-c', 'import sys; print(sys.version)'],
    'gradle': ['--version'],
    'jdk': ['-version'],
    'uv': ['--version'],
    'frpc': ['-v'],
    'zstd': ['--version'],
    'ffmpeg': ['-version'],
    'opencode': ['--version'],
    'android-sdk': ['version'],
}

# 版本目录名的前缀（各上游解包后的习惯命名不一，切换时统一成一份口径）
DIR_PREFIX = {'jdk': 'temurin-', 'python': 'cpython-', 'node': 'v'}


def dir_name(unit_id, version):
    return f'{DIR_PREFIX.get(unit_id, "")}{version}'


def version_from_dir(unit_id, name):
    prefix = DIR_PREFIX.get(unit_id, '')
    return name[len(prefix):] if prefix and name.startswith(prefix) else name


def bin_rel(unit_id):
    mac_rel, win_rel = BIN_REL.get(unit_id, ('', ''))
    return win_rel if host.SYSTEM == 'windows' else mac_rel


def smoke_args(unit_id):
    return list(SMOKE.get(unit_id) or ['--version'])


def latest(provider, unit_id, current=None):
    func = LATEST.get(provider)
    if func is None:
        raise ValueError(f'未登记的 provider：{provider}')
    return func(unit_id, current)[0]


def plan(provider, unit_id, version):
    func = PLAN.get(provider)
    if func is None:
        raise ValueError(f'{unit_id}（{provider}）没有登记下载口径，按 pinned 手工安装')
    return func(unit_id, version)


def supported(unit_id):
    from . import units as registry
    item = registry.unit(unit_id) or {}
    return item.get('provider') in PLAN
