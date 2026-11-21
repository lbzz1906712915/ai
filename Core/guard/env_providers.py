"""运行时上游：查最新版、拼下载地址、校验和解包后的入口。

只做「描述」，不落地：下载、解包、切换由 env_control 统一执行。新增一个运行时 =
在 catalog/units.toml 登记 provider（必要时带 repo），需要新上游口径时才在这里加函数。

平台口径统一用 host.SYSTEM / host.machine()，不要在业务层判断 sys.platform。
"""

import base64
import json
import os
import pathlib
import re
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from . import platform as host

TIMEOUT = 20
UA = {'User-Agent': 'guard-env/1.0'}


def _proxy_url():
    """本机代理地址；没开代理（或端口没人听）返回 None。

    实测口径（2026-11-21）：小请求直连更快（几 KB 的元数据直连 1~2s，过代理反而 5~11s，
    代理每次新连接有固定握手开销）；但大文件直连会被限速到几十 KB/s，甚至 TLS 握手超时
    （ffmpeg 9.1 直连 60 秒只下到 1.4MB，走代理 4MB/s 七秒下完）。
    所以：查元数据直连优先、下载安装包代理优先，两边都保留回退。
    """
    from . import config
    port = config.proxy_egress_port()
    return f'http://127.0.0.1:{port}' if port else None


class _ExplicitProxy(urllib.request.ProxyHandler):
    """显式代理，跳过 proxy_bypass 判断。

    守护进程入口设了 no_proxy='*'（其余出网一律直连的纪律），标准 ProxyHandler 会先问
    proxy_bypass()，见到 '*' 就把代理丢掉静默直连（2026-11-21 实测：加 proxy 与不加
    速度一样）。这里既然是自己点名要走代理，就不再让豁免变量否决。
    """

    def proxy_open(self, req, proxy, type):
        proxy_type, user, password, hostport = urllib.request._parse_proxy(proxy)
        if user and password:
            import base64 as _b64
            creds = _b64.b64encode(f'{urllib.parse.unquote(user)}:{urllib.parse.unquote(password)}'
                                  .encode()).decode('ascii')
            req.add_header('Proxy-authorization', 'Basic ' + creds)
        req.set_proxy(urllib.parse.unquote(hostport), proxy_type or type)
        return None


def _open(req, proxy, timeout):
    if proxy:
        opener = urllib.request.build_opener(_ExplicitProxy({'http': proxy, 'https': proxy}))
        return opener.open(req, timeout=timeout)
    return urllib.request.urlopen(req, timeout=timeout)


def _hops(via_proxy):
    proxy = _proxy_url()
    return (proxy, None) if via_proxy else (None, proxy)


# 直连被限速/被墙的域名（2026-11-21 实测：martin-riedl 直连读正文卡死、evermeet 走 CDN 直连反复断、
# github 大文件直连接近 0 字节）：这些一律代理优先。其余小请求直连更快，走上面的默认顺序。
PROXY_FIRST_HOSTS = (
    'ffmpeg.martin-riedl.de', 'evermeet.cx', 'www.osxexperts.net', 'osxexperts.net',
    'github.com', 'objects.githubusercontent.com', 'api.github.com', 'nodejs.org',
)


def _proxy_first(url):
    host = urllib.parse.urlsplit(str(url)).hostname or ''
    return any(host == item or host.endswith('.' + item) for item in PROXY_FIRST_HOSTS)


def _hops_for(url, via_proxy):
    return _hops(via_proxy != _proxy_first(url))


# 国内镜像：只换通道不换字节，装完仍按上游 sha256 校验，镜像给错文件当场被拒。
# 2026-11-21 实测：gradle 腾讯 26MB/s、华为 10MB/s，官方直连 148KB/s；
# nodejs 清华 45MB/s、华为 10MB/s；github 走 ghfast 3.7MB/s、ghproxy.net 0.29MB/s。
MIRRORS = (
    ('https://services.gradle.org/distributions/',
     ('https://mirrors.cloud.tencent.com/gradle/',
      'https://mirrors.huaweicloud.com/gradle/')),
    ('https://nodejs.org/dist/',
     ('https://mirrors.tuna.tsinghua.edu.cn/nodejs-release/',
      'https://mirrors.huaweicloud.com/nodejs/')),
)
GH_MIRRORS = ('https://ghfast.top/', 'https://ghproxy.net/')


def _mirror_urls(url):
    for prefix, group in MIRRORS:
        if url.startswith(prefix):
            tail = url[len(prefix):]
            return [base + tail for base in group]
    if url.startswith('https://github.com/'):
        return [base + url for base in GH_MIRRORS]
    return []


def download_channels(url):
    """一条下载地址展开成候选通道，顺序 = 镜像 → 实测更快的一条 → 另一条。

    镜像排第一是因为它是原样字节（校验和不变）且国内直连快；代理/直连谁先谁后
    取决于域名实测口径（见 PROXY_FIRST_HOSTS）。
    """
    proxy = _proxy_url()
    order = [('代理', proxy), ('直连', None)] if _proxy_first(url) else [('直连', None), ('代理', proxy)]
    out, seen = [], set()
    candidates = [('镜像', m, None) for m in _mirror_urls(url)]
    candidates += [(label, url, hop) for label, hop in order if hop or label == '直连']
    for label, target, hop in candidates:
        key = (target, hop)
        if key in seen:
            continue
        seen.add(key)
        out.append({'label': label, 'url': target, 'proxy': hop})
    return out


def _fetch(url, via_proxy=False, timeout=TIMEOUT, headers=None):
    """取整段响应：开连接和读完都算一次尝试，失败再换另一条路。

    只回退"开连接"是不够的：martin-riedl 直连能握手、读正文时卡死（2026-11-21 实测），
    所以整段读也必须在 try 里，超时后照常切代理。
    """
    last = None
    for hop in _hops_for(url, via_proxy):
        try:
            req = urllib.request.Request(url, headers=headers or UA)
            with _open(req, hop, timeout) as resp:
                return resp.read()
        except (urllib.error.URLError, OSError) as exc:
            last = exc
    raise last


def open_url(url, timeout=TIMEOUT, headers=None):
    """取元数据（直连优先，名单内域名代理优先）；要整段内容用 [_fetch]。"""
    last = None
    for hop in _hops_for(url, False):
        try:
            return _open(urllib.request.Request(url, headers=headers or UA), hop, timeout)
        except (urllib.error.URLError, OSError) as exc:
            last = exc
    raise last


def open_channel(channel, timeout=60):
    """按通道开连接：channel 由 [download_channels] 给出（url + 可选代理）。"""
    req = urllib.request.Request(channel['url'], headers={'User-Agent': 'guard-env/1.0'})
    return _open(req, channel.get('proxy'), timeout)


def _json(url):
    return json.loads(_fetch(url).decode('utf-8'))


def _text(url):
    return _fetch(url).decode('utf-8', 'replace')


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
    # /assets/version 返回的是 release（binaries 列表），和 /assets/latest 的 asset 行结构不同；
    # 只挑与当前平台、jdk、hotspot、normal heap 匹配的那一份，不拿第一条凑数。
    for release in rows:
        for binary in release.get('binaries') or []:
            if binary.get('architecture') != arch or binary.get('os') != os_name:
                continue
            if binary.get('image_type') != 'jdk':
                continue
            if binary.get('jvm_impl') not in (None, 'hotspot'):
                continue
            if binary.get('heap_size') not in (None, 'normal'):
                continue
            pkg = binary.get('package') or {}
            if not pkg.get('link') or not pkg.get('name'):
                continue
            return {'url': pkg['link'], 'filename': pkg['name'],
                    'archive': 'zip' if pkg['name'].endswith('.zip') else 'tar.gz',
                    'sha256': pkg.get('checksum')}
    raise ValueError(f'Adoptium 的 JDK {version} 里没有 {os_name}/{arch} 的 jdk 包')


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


# ---------------------------------------------------------------- 官方源（只查不装）
ANDROID_REPO = 'https://dl.google.com/android/repository/repository2-3.xml'
FFMPEG_RELEASES = 'https://ffmpeg.org/releases/'
# FFmpeg 官方只发源码、不发二进制：macOS 取 osxexperts 的静态构建（页面给出 FFmpeg 文件的 sha256），
# 其它平台回退 martin-riedl 的静态构建（仓库页给出 zip 的 sha256）。
FFMPEG_BUILDS = 'https://www.osxexperts.net/'
FFMPEG_LINUX_BUILDS = 'https://ffmpeg.martin-riedl.de/'
ZSTD_REPO = 'meta/zstd'


def _android_archive(version=None):
    """Google 官方仓库里的 cmdline-tools;latest 包。

    version 传构建号时选中对应 archive；不传取仓库里的最新（目前即 latest 包）。
    """
    xml = _text(ANDROID_REPO)
    root = ET.fromstring(xml)
    os_name = 'macosx' if host.SYSTEM == 'darwin' else ('windows' if host.SYSTEM == 'windows' else 'linux')
    arch = 'aarch64' if host.machine() in ('arm64', 'aarch64') else 'x64'
    for pkg in root.findall('remotePackage'):
        if pkg.get('path') != 'cmdline-tools;latest':
            continue
        rev = pkg.find('revision')
        revision = None
        if rev is not None:
            revision = f'{rev.findtext("major") or ""}.{rev.findtext("minor") or "0"}'
        for archive in pkg.findall('./archives/archive'):
            if archive.findtext('host-os') != os_name:
                continue
            host_arch = archive.findtext('host-arch')
            if host_arch and host_arch != arch:
                continue
            complete = archive.find('complete')
            name = complete.findtext('url') if complete is not None else ''
            match = re.search(r'-(\d+)_latest\.zip$', name or '')
            if not match:
                continue
            build = match.group(1)
            if version and str(version) != build:
                continue
            return {'build': build, 'revision': revision,
                    'url': f'https://dl.google.com/android/repository/{name}',
                    'filename': name,
                    'archive': 'zip',
                    'sha1': (complete.findtext('checksum') or '').strip() or None}
    if version:
        raise ValueError(f'Google 仓库里没有构建号 {version} 的 {os_name}/{arch} cmdline-tools 包')
    raise ValueError(f'Google SDK 仓库里没有 {os_name}/{arch} 的 cmdline-tools 包')


def _android_sdk(unit_id, current=None):
    """台账里 android-sdk 的版本是 Google 的构建号，不是一个语义版本。"""
    pkg = _android_archive(None)
    return {'version': pkg['build'], 'date': pkg['revision']}, pkg['build']


def _android_sdk_plan(version):
    return _android_archive(version)


def _android_sdk_post(unit_id, staging, current_root):
    """cmdline-tools 包只是 SDK 的一部分：补齐平台/构建工具，否则升级会把 SDK 变成空壳。

    解包后包内容被上提到根（单一顶层目录），这里整包归位成 cmdline-tools/latest
    （sdkmanager 靠 latest/source.properties 判定组件完整），
    再从现有 SDK 克隆 platforms/build-tools/platform-tools/licenses 进来。
    """
    if current_root is None or not current_root.is_dir():
        raise ValueError('现有 android-sdk 目录不存在，无法补齐 platform-tools')
    latest = staging / 'cmdline-tools' / 'latest'
    latest.mkdir(parents=True, exist_ok=True)
    for child in list(staging.iterdir()):
        if child.name == 'cmdline-tools':
            continue
        shutil.move(str(child), str(latest / child.name))
    for name in ('platforms', 'build-tools', 'platform-tools', 'licenses'):
        src = current_root / name
        if not src.exists():
            continue
        dst = staging / name
        if dst.exists():
            shutil.rmtree(dst)
        # APFS 克隆拷贝，800MB 的 SDK 几秒完成；非 mac 回退普通拷贝
        try:
            subprocess.run(['cp', '-Rc', str(src), str(dst)], check=True,
                           capture_output=True, timeout=600)
        except (OSError, subprocess.SubprocessError):
            shutil.copytree(src, dst)


def _ffmpeg_arch():
    return 'arm64' if host.machine() in ('arm64', 'aarch64') else 'amd64'


def _ffmpeg(unit_id, current=None):
    """FFmpeg 官方 releases 目录（ffmpeg.org），取最高的正式版源码版本号。"""
    html = _text(FFMPEG_RELEASES)
    versions = set(re.findall(r'ffmpeg-(\d+\.\d+(?:\.\d+)?)\.tar\.xz', html))
    if not versions:
        raise ValueError('ffmpeg.org/releases 没解析到正式版')
    best = max(versions, key=_version_tuple)
    # 台账里的版本带平台后缀（9.0.1-arm64），本机只装自己平台的包，同口径才比得准。
    version = f'{best}-{_ffmpeg_arch()}'
    return {'version': version, 'date': None}, version


def _ffmpeg_plan(version):
    """官方只发源码：二进制取第三方静态构建，校验值来自发布页（zip 的 sha256）。

    macOS 主源用 martin-riedl（同一发布页提供 ffmpeg.zip + .sha256，且 macos/arm64 与
    linux/windows 同口径）；osxexperts 只补到 9.0.2 且只给解包后二进制的校验值，
    新版本它没有时按「没有登记来源」报错，不拿旧包冒充。
    """
    arch = _ffmpeg_arch()
    base = re.sub(r'[-.](?:arm64|aarch64|x64|x86_64|amd64)$', '', str(version), flags=re.I)
    filename = f'ffmpeg-{base}-{arch}.zip'
    platform_name = {'darwin': 'macos', 'linux': 'linux', 'windows': 'windows'}.get(host.SYSTEM)
    if not platform_name:
        raise ValueError(f'{host.SYSTEM} 没有登记 ffmpeg 二进制来源')
    html = _text(FFMPEG_LINUX_BUILDS)
    paths = sorted(set(re.findall(
        rf'/download/{platform_name}/{arch}/\d+_{re.escape(base)}/ffmpeg\.zip', html)))
    if paths:
        url = FFMPEG_LINUX_BUILDS.rstrip('/') + paths[-1]
        digest = (_text(url + '.sha256') or '').split()
        if not digest:
            raise ValueError('ffmpeg 校验文件为空')
        return {'url': url, 'filename': filename, 'sha256': digest[0], 'archive': 'zip'}
    if host.SYSTEM != 'darwin':
        raise ValueError(f'martin-riedl 没有 {platform_name}/{arch} 的 ffmpeg {base}')
    page = _text(FFMPEG_BUILDS)
    url = f'https://www.osxexperts.net/ffmpeg{base.replace(".", "")}'
    url += 'arm.zip' if arch == 'arm64' else 'intel.zip'
    if url not in page:
        raise ValueError(f'找不到 ffmpeg {base} 的 {arch} 静态构建（martin-riedl 与 osxexperts 都没有）')
    # 发布页把「SHA256 checksum of FFmpeg file」放在对应下载按钮之后：校验的是解包后的二进制。
    match = re.search(re.escape(url) + r'.{0,600}?checksum of FFmpeg file\s*:\s*([0-9a-fA-F]{64})',
                      page, re.S | re.I)
    if not match:
        raise ValueError(f'osxexperts 页面没给出 ffmpeg {base} 的校验值')
    return {'url': url, 'filename': filename, 'archive': 'zip',
            'bin_sha256': match.group(1).lower()}


def _ffmpeg_post(unit_id, staging, current_root):
    """zip 里就是裸 ffmpeg 可执行文件：归位到 bin/ffmpeg 并补可执行位。"""
    if not (staging / 'bin' / 'ffmpeg').exists():
        exe = staging / 'ffmpeg'
        if exe.is_file():
            (staging / 'bin').mkdir(parents=True, exist_ok=True)
            shutil.move(str(exe), str(staging / 'bin' / 'ffmpeg'))
    target = staging / 'bin' / 'ffmpeg'
    if not target.exists():
        raise ValueError('ffmpeg 包里没有 ffmpeg 可执行文件')
    os.chmod(target, os.stat(target).st_mode | 0o111)


def _zstd(unit_id, current=None):
    """zstd 官方仓库（facebook/zstd 已转 meta/zstd）的最新 release。"""
    release = _github_release(ZSTD_REPO)
    version = str(release.get('tag_name') or '').lstrip('v')
    if not version:
        raise ValueError('zstd 官方 release 没有 tag')
    return {'version': version, 'date': release.get('published_at')}, version



LATEST = {
    'nodejs-dist': _nodejs,
    'python-build-standalone': _python,
    'gradle-services': _gradle,
    'temurin': _temurin,
    'opencode-npm': _opencode,
    'github-release': _github,
    'android-sdkmanager': _android_sdk,
    'ffmpeg-releases': _ffmpeg,
    'zstd-github': _zstd,
    'manual': _manual,
}

PLAN = {
    'nodejs-dist': lambda unit, ver: _node_plan(ver),
    'python-build-standalone': lambda unit, ver: _python_plan(ver),
    'gradle-services': lambda unit, ver: _gradle_plan(ver),
    'temurin': lambda unit, ver: _temurin_plan(ver),
    'opencode-npm': lambda unit, ver: _opencode_plan(ver),
    'github-release': _github_plan,
    'android-sdkmanager': lambda unit, ver: _android_sdk_plan(ver),
    'ffmpeg-releases': lambda unit, ver: _ffmpeg_plan(ver),
}

# 解包后还要动的步骤（android-sdk 补 platform-tools；ffmpeg 归位裸二进制）
POST_INSTALL = {
    'android-sdkmanager': _android_sdk_post,
    'ffmpeg-releases': _ffmpeg_post,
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


def post_install(provider, unit_id, staging, current_root=None):
    func = POST_INSTALL.get(provider)
    if func is not None:
        func(unit_id, staging, current_root)


def supported(unit_id):
    from . import units as registry
    item = registry.unit(unit_id) or {}
    return item.get('provider') in PLAN
