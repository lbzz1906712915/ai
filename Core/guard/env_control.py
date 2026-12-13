"""版本控制器（运行环境管理）：check / update / rollback / channel。

真相源仍是 assets/runtime/runtime.json（id/version/path/bin）；
上游口径在 env_providers.py，本模块只负责下载、校验、冒烟、原子切换与记录。

安全口径（2026-11-19 用户定）：
- 默认 stable：check 只报告，不自动安装；update 必须显式带 {"confirm": true}。
- 切换 = 校验和 + 冒烟都通过后，原子改写 runtime.json（tmp + os.replace）。
- 全局一把环境锁：同一时刻只允许一个安装/回滚，失败清理 staging 并自动还原旧目录。
- 每个运行时只保留当前 + 上一版：切新版时把当前目录改名 <version>.prev-<时间戳>。
- 上游没给校验和就拒绝安装，不拿"下载完就算数"冒充校验。
"""

import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request

from . import config, env_providers, log, platform as host

RECORDS_PATH = pathlib.Path(config.STATE_DIR) / 'env-records.json'
LOCK_PATH = pathlib.Path(config.STATE_DIR) / 'env.lock'
RUNTIME_JSON = config.RUNTIME_TABLE_PATH
STAGING_SUFFIX = '.staging'
CHANNELS = ('stable', 'pinned', 'beta')
_VERSION_DIGITS = re.compile(r'\d+')


def _log():
    return log.get_logger()


# ---------------------------------------------------------------- 运行时表读写
def _read_raw():
    """先读本机表，没有再用共用 runtime.json 打底（Windows 首次切换时本地表还不存在）。"""
    for path in (RUNTIME_JSON, pathlib.Path(config.RUNTIME_ROOT) / 'runtime.json'):
        try:
            return json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
    return {}


def _runtimes():
    return list(_read_raw().get('runtimes') or [])


def _entry(unit_id):
    for item in _runtimes():
        if item.get('id') == unit_id:
            return item
    return None


def _write_runtimes(items):
    """原子改写：tmp + os.replace，任何一步失败都留旧表（守护按旧表继续跑）。

    只替换 runtimes 数组：表头的 note/schemaVersion 与每条的手写备注（source/notes/
    dependents 等）都原样保留——环境控制器管版本，不接管人写的资产说明。
    """
    payload = _read_raw()
    payload['schemaVersion'] = payload.get('schemaVersion') or 2
    payload['updatedAt'] = time.strftime('%Y-%m-%d')
    payload['runtimes'] = items
    tmp = RUNTIME_JSON.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    os.replace(tmp, RUNTIME_JSON)


def _set_entry(unit_id, version, root):
    """把某单元的 version/path/bin 写回运行时表；路径一律相对 AI_ROOT。"""
    base = pathlib.Path(config.AI_ROOT)
    rel_root = str(root.relative_to(base))
    rel_bin = env_providers.bin_rel(unit_id)
    # Windows 写 binWindows：共用表里 mac 那条 bin 不能被覆盖，config._runtime_bin 也只认 binWindows。
    bin_key = 'binWindows' if os.name == 'nt' else 'bin'
    items = _runtimes()
    hit = False
    for item in items:
        if item.get('id') == unit_id:
            item['version'] = version
            item['path'] = rel_root
            if rel_bin:
                item[bin_key] = str((root / rel_bin).relative_to(base))
            hit = True
            break
    if not hit:
        items.append({'id': unit_id, 'version': version, 'path': rel_root,
                      bin_key: str((root / rel_bin).relative_to(base)) if rel_bin else ''})
    _write_runtimes(items)


# ---------------------------------------------------------------- 记录
def records(unit_id=None):
    try:
        ops = json.loads(RECORDS_PATH.read_text(encoding='utf-8')).get('ops') or []
    except (OSError, ValueError):
        ops = []
    if unit_id:
        ops = [op for op in ops if op.get('unit') == unit_id]
    return ops


def _record(op):
    ops = records()
    ops.append(op)
    payload = {'ops': ops[-300:]}
    try:
        RECORDS_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = RECORDS_PATH.with_suffix('.json.tmp')
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        os.replace(tmp, RECORDS_PATH)
    except OSError as exc:
        _log().warning(f'环境操作记录写不进去：{exc}')


# ---------------------------------------------------------------- 锁
class _EnvLock:
    """全局环境锁：安装/回滚期间别的请求直接 409，不排队等半小时。"""

    def __enter__(self):
        LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
        self.fh = LOCK_PATH.open('a+')
        if not host.try_lock(self.fh):
            self.fh.close()
            raise PermissionError('另一个环境操作正在进行，等它结束再试')
        return self

    def __exit__(self, *exc):
        try:
            host.unlock(self.fh)
        finally:
            self.fh.close()
        return False


# ---------------------------------------------------------------- 查询
def _provider(unit_id):
    from . import units as registry
    item = registry.unit(unit_id) or {}
    return item.get('provider') or 'manual'


def _channel(unit_id):
    from . import units as registry
    item = registry.unit(unit_id) or {}
    return item.get('channel') or 'stable'


def check(unit_id):
    entry = _entry(unit_id) or {}
    provider = _provider(unit_id)
    current = entry.get('version')
    out = {'ok': True, 'id': unit_id, 'current': current, 'channel': _channel(unit_id),
           'provider': provider}
    try:
        latest = env_providers.latest(provider, unit_id, current)
        target = latest.get('version')
        out.update(latest=target, latestDate=latest.get('date'))
        out['updateAvailable'] = bool(target and _newer(target, current))
        if target and not current:
            out['note'] = f'本机未安装，上游最新版 {target}'
        elif target and not out['updateAvailable'] and target != current:
            out['note'] = '上游最新版比本地旧（可能是内部构建或不同分支）'
        if not env_providers.supported(unit_id):
            if out.get('updateAvailable'):
                out['note'] = f'可升级到 {target}，但 {provider} 未登记自动安装口径，需手工处理'
            else:
                out['updateAvailable'] = False
                if not out.get('note') and target and current and target != current:
                    out['note'] = f'{provider} 未登记自动安装口径，只能按 pinned 手工安装'
    except (ValueError, OSError, KeyError) as exc:
        out.update(latest=None, updateAvailable=False, note=str(exc)[:200])
    return out


def _newer(latest, current):
    """上游 latest 是否比 current 新。

    版本号不能只把数字拼成一条：Temurin 的 `17.0.21.1+2` 第四段是补丁、`+2` 是构建号，
    拼平了会把构建号 9 当成比补丁 1 大，反而判定"上游更旧"。这里拆成
    主版本数字段 / 正式版标记 / 预发布标记 / 构建号 四层比较。
    """
    a, b = _version_key(latest), _version_key(current)
    if not a or not b:
        return False
    return a > b


def _version_key(text):
    """可比较的版本键；解析不出数字就返回 None。"""
    raw = str(text or '').strip().lstrip('vV')
    if not raw:
        return None
    core, _, build = raw.partition('+')
    main, _, pre = core.partition('-')
    # 台账里的 ffmpeg 版本带平台后缀（9.0.1-arm64），它不是预发布标记，
    # 不剥掉会把"本地等于上游"误判成"本地更旧"。
    pre = re.sub(r'(?:^|[-.])(?:arm64|x64|x86_64|aarch64|amd64|universal|win64|darwin|linux|mac)$',
                 '', pre, flags=re.I)
    nums = tuple(int(x) for x in _VERSION_DIGITS.findall(main))
    if not nums:
        return None
    builds = tuple(int(x) for x in _VERSION_DIGITS.findall(build))
    return (nums, 0 if pre else 1, pre, builds)


# ---------------------------------------------------------------- 下载
# 下载看门狗：20 秒窗口内平均速度低于 50KB/s 就换通道（镜像/代理/直连），
# 全通道都过不去才报失败。零字节也在这个口径里——2026-11-21 ffmpeg 9.1 的更新就卡在
# 读正文不返回（1MiB 后十分钟零增长），当时靠 urllib 的 60 秒 socket 超时根本等不到。
MIN_BYTES_PER_SEC = 50 * 1024
SPEED_WINDOW = 20.0
DOWNLOAD_ROUNDS = 2
MAX_DOWNLOAD_SECONDS = 1800


def _download(url, dest, progress=None, algo='sha256'):
    """按候选通道轮流下载，全部慢就再轮一圈；谁快谁用，都过不去才熔断。

    单通道一次失败不代表通道不能用（2026-11-21 实测同一代理地址 6 次里 58KB/s~3.5MB/s
    都有，还有一次 20 秒收不到字节），所以给每轮都留重试位。
    """
    from . import env_providers
    channels = env_providers.download_channels(url)
    attempts = []
    for round_no in range(1, DOWNLOAD_ROUNDS + 1):
        for channel in channels:
            label = _channel_label(channel, url)
            if round_no > 1:
                label = f'{label}#{round_no}'
            try:
                got, size = _download_once(channel, dest, progress, algo)
                if attempts:
                    _log().info(f'下载改用{label}成功：{url}')
                return got, size
            except _ChannelTooSlow as exc:
                attempts.append(f'{label}({exc})')
                _log().info(f'下载通道{label}熔断：{exc}，换下一条')
            except (urllib.error.URLError, OSError) as exc:
                attempts.append(f'{label}({type(exc).__name__})')
                _log().info(f'下载通道{label}失败：{type(exc).__name__}，换下一条')
    tried = '、'.join(attempts) or '无可用通道'
    raise ValueError(
        f'下载过慢已熔断（阈值 {MIN_BYTES_PER_SEC // 1024}KB/s × {int(SPEED_WINDOW)}s，'
        f'{len(channels)} 条通道各试 {DOWNLOAD_ROUNDS} 轮）：{tried}')


def _channel_label(channel, url):
    if channel['url'] == url:
        return channel['label']
    return f"{channel['label']}:{channel['url'].split('/')[2]}"


class _ChannelTooSlow(Exception):
    pass


def _download_once(channel, dest, progress, algo):
    """用系统 curl 下载一段：内置 `--speed-limit/--speed-time` 就是我们要的看门狗。

    两个必须显式处理的点：
    1. 守护进程入口设了 no_proxy='*'（其余出网一律直连的纪律），curl 也认这个变量，
       不把它从子进程环境里摘掉，--proxy 会被直接忽略（2026-11-21 实测：加不加 --proxy
       结果都是几十 KB/s 直连）。所以走代理时清掉 no_proxy/NO_PROXY 再 `--noproxy ''`。
    2. 不用 urllib 读流：同一代理地址在守护进程里 urllib 会 20 秒收不到字节（read1 阻塞），
       curl 同环境能跑到 3~4MB/s。阈值口径 20 秒平均低于 50KB/s 即中断。
    """
    cmd = ['/usr/bin/curl', '-L', '--fail', '--silent', '--show-error',
           '--speed-limit', str(MIN_BYTES_PER_SEC), '--speed-time', str(int(SPEED_WINDOW)),
           '--connect-timeout', '15', '--max-time', str(MAX_DOWNLOAD_SECONDS),
           '-o', str(dest), '--user-agent', 'guard-env/1.0']
    env = os.environ.copy()
    if channel.get('proxy'):
        cmd += ['--proxy', channel['proxy'], '--noproxy', '']
        for key in ('no_proxy', 'NO_PROXY'):
            env.pop(key, None)
    else:
        cmd += ['--noproxy', '*']
    cmd.append(channel['url'])
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env)
    if proc.returncode == 28:
        reason = (proc.stderr or '').strip()[:160]
        raise _ChannelTooSlow(f'20s 低于 {MIN_BYTES_PER_SEC // 1024}KB/s（{reason or "超时"}）')
    if proc.returncode != 0:
        raise OSError((proc.stderr or f'curl 退出码 {proc.returncode}').strip()[:200])
    size = dest.stat().st_size
    if progress:
        progress(size, size)
    return _digest_file(dest, algo), size


CACHE_DIR = pathlib.Path(config.STATE_DIR) / 'env-cache'


def _digest_file(path, algo):
    digest = hashlib.new(algo)
    with path.open('rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _cached_archive(spec, expected, algo):
    """校验过的安装包留一份：解包/冒烟失败重试时不必再下一次上百兆。"""
    cache = CACHE_DIR / spec['filename']
    if not cache.exists():
        return None
    try:
        if _digest_file(cache, algo).lower() == expected.lower():
            return cache
    except OSError:
        pass
    cache.unlink(missing_ok=True)
    return None


def _unpack(archive, dest, fmt):
    dest.mkdir(parents=True, exist_ok=True)
    if fmt == 'zip':
        import zipfile
        with zipfile.ZipFile(archive) as zf:
            zf.extractall(dest)
            # zip 不解出可执行位：gradle 的 bin/gradle 会变成不可执行，冒烟直接 Permission denied。
            if os.name == 'posix':
                for info in zf.infolist():
                    mode = (info.external_attr >> 16) & 0o777
                    path = dest / info.filename
                    if mode & 0o111 and path.is_file():
                        os.chmod(path, os.stat(path).st_mode | (mode & 0o111))
    else:
        import tarfile
        with tarfile.open(archive, 'r:gz') as tf:
            tf.extractall(dest)
    # 单一顶层目录时上提一层，统一成 <unit>/<version>/<bin>
    children = list(dest.iterdir())
    if len(children) == 1 and children[0].is_dir():
        inner = children[0]
        for child in list(inner.iterdir()):
            shutil.move(str(child), str(dest / child.name))
        inner.rmdir()


def _normalize_bin(unit_id, root):
    """上游包内入口偶尔不在登记的相对路径（如 opencode 的二进制在包根）。

    只做一件确定的事：找到同名可执行文件就搬到登记位置，别让「路径差一层」把冒烟误判成坏包。
    """
    rel = env_providers.bin_rel(unit_id)
    if not rel or (root / rel).exists():
        return
    exe = pathlib.Path(rel).name
    for candidate in root.rglob(exe):
        if candidate.is_file():
            target = root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(candidate), str(target))
            return


def _tool_env():
    """冒烟要用的环境：gradle 脚本靠 JAVA_HOME 找 java，守护进程的 env 里没有。

    自装 JDK 是唯一真相，注入 JAVA_HOME 并把它放到 PATH 前面；JDK 还没有时原样返回。
    """
    env = os.environ.copy()
    jdk = str(config.JAVA_HOME_DEFAULT or '')
    if jdk and (pathlib.Path(jdk) / 'bin').is_dir():
        env['JAVA_HOME'] = jdk
        env['PATH'] = str(pathlib.Path(jdk) / 'bin') + os.pathsep + env.get('PATH', '')
    return env


def _smoke(unit_id, root):
    rel = env_providers.bin_rel(unit_id)
    if not rel:
        raise ValueError(f'{unit_id} 没有登记可执行入口，无法冒烟')
    exe = root / rel
    if not exe.exists():
        raise ValueError(f'冒烟失败：找不到入口 {exe}')
    proc = subprocess.run([str(exe)] + env_providers.smoke_args(unit_id),
                          capture_output=True, text=True, timeout=180, env=_tool_env())
    if proc.returncode != 0:
        message = (proc.stderr or proc.stdout or '冒烟失败').strip()
        raise ValueError(message[-200:])


# ---------------------------------------------------------------- 写：更新
def update(unit_id, version=None, confirm=False, progress=None):
    entry = _entry(unit_id)
    if entry is None:
        raise ValueError(f'运行时表里没有 {unit_id}，先登记再更新')
    provider = _provider(unit_id)
    channel = _channel(unit_id)
    if channel == 'pinned' and not version:
        raise ValueError(f'{unit_id} 走 pinned 通道，必须显式指定 version')
    if not version:
        version = (env_providers.latest(provider, unit_id, entry.get('version')) or {}).get('version')
    if not version:
        raise ValueError(f'{unit_id} 没有可安装的目标版本')
    if version == entry.get('version'):
        return {'ok': True, 'id': unit_id, 'noop': True, 'message': f'已是 {version}'}
    if not confirm:
        return {'ok': False, 'confirmRequired': True,
                'message': f'将把 {unit_id} 从 {entry.get("version")} 切到 {version}，'
                           '确认后重发并带 {"confirm": true}'}
    with _EnvLock():
        return _install(unit_id, entry, provider, version, progress)


def ensure(unit_id, version=None):
    """克隆/换机引导用：缺什么装什么，不碰已就绪的版本，也不产生回滚点。"""
    entry = _entry(unit_id) or {'id': unit_id}
    version = version or entry.get('version')
    if not version:
        raise ValueError(f'{unit_id} 没有登记版本，无法引导安装')
    rel = env_providers.bin_rel(unit_id)
    root = pathlib.Path(config.RUNTIME_ROOT) / unit_id / env_providers.dir_name(unit_id, version)
    if rel and (root / rel).exists():
        return {'ok': True, 'id': unit_id, 'version': version, 'present': True}
    with _EnvLock():
        return _install(unit_id, entry, _provider(unit_id), version, retire=False)


def _install(unit_id, entry, provider, version, progress=None, retire=True):
    target = pathlib.Path(config.RUNTIME_ROOT) / unit_id / env_providers.dir_name(unit_id, version)
    if target.exists():
        if retire:
            raise ValueError(f'{target} 已存在，先确认是不是装了一半')
        shutil.rmtree(target)  # 引导场景：目录在但入口缺失，按坏包重装
    spec = env_providers.plan(provider, unit_id, version)
    # npm 只给 sha512（dist.integrity），Google 仓库只给 sha1；有哪个就按哪个校验。
    algo, expected = ('sha256', spec.get('sha256'))
    if not expected:
        algo, expected = ('sha512', spec.get('sha512'))
    if not expected:
        algo, expected = ('sha1', spec.get('sha1'))
    bin_expected = (spec.get('bin_sha256') or '').lower()
    if not expected and not bin_expected:
        raise ValueError(f'{unit_id} 上游没提供校验和，拒绝安装（{spec.get("url")}）')
    root = target.parent
    root.mkdir(parents=True, exist_ok=True)
    staging = root / (target.name + STAGING_SUFFIX)
    if staging.exists():
        shutil.rmtree(staging)
    archive = root / spec['filename']
    cached = _cached_archive(spec, expected, algo) if expected else None
    if cached is not None:
        archive = cached
    started = time.time()
    op = {'unit': unit_id, 'action': 'update', 'from': entry.get('version'), 'to': version,
          'at': int(started * 1000), 'ok': False}
    try:
        if cached is not None:
            got, size = expected, archive.stat().st_size
            _log().info(f'环境更新 {unit_id} {version}：复用已校验的安装包 {archive.name}')
        else:
            _log().info(f'环境更新 {unit_id} {entry.get("version")} → {version}：{spec["url"]}')
            got, size = _download(spec['url'], archive, progress, algo)
        if expected and got.lower() != expected.lower():
            raise ValueError(f'校验和不符（期望 {expected[:12]}…，实得 {got[:12]}…）')
        if cached is None:
            try:
                CACHE_DIR.mkdir(parents=True, exist_ok=True)
                shutil.copy2(archive, CACHE_DIR / spec['filename'])
            except OSError:
                pass
        op.update({algo: got, 'bytes': size})
        _unpack(archive, staging, spec.get('archive') or 'tar.gz')
        _normalize_bin(unit_id, staging)
        env_providers.post_install(provider, unit_id, staging,
                                   root / env_providers.dir_name(unit_id, entry.get('version')))
        # 有的发布页只给「解包后的二进制」校验值（osxexperts），压缩包本身没有摘要。
        if bin_expected:
            entry_rel = env_providers.bin_rel(unit_id)
            got_bin = _digest_file(staging / entry_rel, 'sha256')
            if got_bin.lower() != bin_expected:
                raise ValueError(f'二进制校验不符（期望 {bin_expected[:12]}…，实得 {got_bin[:12]}…）')
            op['bin_sha256'] = got_bin
        _smoke(unit_id, staging)
        previous = _retire_current(entry, root) if retire else None
        try:
            os.replace(staging, target)
            _set_entry(unit_id, version, target)
        except Exception:
            # 切一半失败：把旧目录还原，保证守护还能用原版本启动
            if previous is not None:
                os.replace(previous, root / env_providers.dir_name(unit_id, entry['version']))
            raise
        op.update(ok=True, seconds=round(time.time() - started, 1))
        _record(op)
        return {'ok': True, 'id': unit_id, 'from': op['from'], 'to': version,
                'seconds': op['seconds'],
                'note': '已切换 runtime.json；依赖该运行时的服务需重启后生效'}
    except Exception as exc:
        op.update(ok=False, error=str(exc)[:200], seconds=round(time.time() - started, 1))
        _record(op)
        shutil.rmtree(staging, ignore_errors=True)
        raise
    finally:
        if cached is None:
            archive.unlink(missing_ok=True)


def _retire_current(entry, root):
    """把当前版本目录改名成 <version>.prev-<时间戳>，只留最近一个回滚点。"""
    current = entry.get('version')
    if not current:
        return None
    src = root / env_providers.dir_name(entry.get('id'), current)
    if not src.exists():
        return None
    for old in root.glob(f'{src.name}.prev-*'):
        shutil.rmtree(old, ignore_errors=True)
    dest = root / f'{src.name}.prev-{int(time.time())}'
    os.replace(src, dest)
    return dest


# ---------------------------------------------------------------- 写：回滚
def rollback(unit_id):
    entry = _entry(unit_id)
    if entry is None:
        raise ValueError(f'运行时表里没有 {unit_id}')
    root = pathlib.Path(config.RUNTIME_ROOT) / unit_id
    candidates = sorted(root.glob('*.prev-*'), key=lambda p: p.stat().st_mtime, reverse=True)
    if not candidates:
        raise ValueError(f'{unit_id} 没有可回滚的上一版')
    prev = candidates[0]
    with _EnvLock():
        _smoke(unit_id, prev)
        raw = prev.name.split('.prev-')[0]
        version = env_providers.version_from_dir(unit_id, raw)
        target = root / env_providers.dir_name(unit_id, version)
        if target.exists():
            shutil.rmtree(target)
        os.replace(prev, target)
        _set_entry(unit_id, version, target)
    _record({'unit': unit_id, 'action': 'rollback', 'from': entry.get('version'), 'to': version,
             'at': int(time.time() * 1000), 'ok': True})
    return {'ok': True, 'id': unit_id, 'from': entry.get('version'), 'to': version,
            'note': '已切回上一版；依赖该运行时的服务需重启后生效'}


# ---------------------------------------------------------------- 写：通道
def set_channel(unit_id, channel):
    channel = str(channel or '').strip().lower()
    if channel not in CHANNELS:
        raise ValueError(f'通道只能是 {"/".join(CHANNELS)}')
    path = pathlib.Path(config.PROJECT_ROOT) / 'catalog' / 'units.toml'
    text = path.read_text(encoding='utf-8')
    # 只改本单元那一段的 channel：按 [[unit]] 切块，避免误改别的运行时。
    blocks = text.split('[[unit]]')
    hit = False
    for i, block in enumerate(blocks[1:], start=1):
        if f'id = "{unit_id}"' in block:
            lines = []
            for line in block.splitlines():
                if line.strip().startswith('channel ='):
                    line = f'channel = "{channel}"'
                lines.append(line)
            if 'channel =' not in block:
                lines.insert(1, f'channel = "{channel}"')
            blocks[i] = '\n'.join(lines)
            hit = True
            break
    if not hit:
        raise ValueError(f'catalog 里没有 {unit_id} 的声明段')
    path.write_text('[[unit]]'.join(blocks), encoding='utf-8')
    _record({'unit': unit_id, 'action': 'channel', 'to': channel,
             'at': int(time.time() * 1000), 'ok': True})
    return {'ok': True, 'id': unit_id, 'channel': channel}


def act(unit_id, verb, body=None):
    body = body if isinstance(body, dict) else {}
    if verb == 'check':
        return check(unit_id)
    if verb == 'update':
        return update(unit_id, body.get('version'), bool(body.get('confirm')))
    if verb == 'rollback':
        return rollback(unit_id)
    if verb == 'channel':
        return set_channel(unit_id, body.get('channel'))
    raise PermissionError(f'{unit_id} 不支持 {verb}')
