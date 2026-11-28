"""设备侧原生引擎：把图交给手机上的扫描全能王自身代码处理。

与上一版的根本区别（别再改回去）：
上一版是自己用 JNI 原语串链路（decode → DetectBorder → CropDewarp → enhance → encode），
trim、去阴影、摩尔纹、CPU 核数全靠猜常量。现在直接反射调它自己的
`ImageProgressClient.executeProgress`：

    decodeImage → checkDocDirection → deBlurImage → rotateBeforeTrim
    → checkAndDetectImageBorder → detectImageCurveBorder → rotateBorderAndRawImage
    → autoScaleBeforeEnhance → trimImage → deMoireImage → detectRotation
    → doImageDetectService → rotateImage → enhanceImage → saveImage

也就是说「扫描效果」完全由扫描王的代码决定，本仓库只负责：把它的类加载起来、
把 Context 喂给它、把档位码传进去。

## 为什么要 APK
dexPath 必须指向 APK 本体，不能指向拆开的 dex 目录。拆开后 `META-INF/services`
丢失，`kotlinx-coroutines` 的 Main dispatcher 找不到，
`CsApplication.<init>` 直接 `ExceptionInInitializerError`。实测过的坑。

## 为什么卸载扫描王也能跑
唯一的外部依赖是 Context。装了就用 `createPackageContext` 读真机偏好；
没装就用 `FsContext` 自造（自有数据目录 + MemPrefs + APK 资源表）。
两条路径跑同一张样张，六档产物**逐字节一致**（md5 相同），所以卸载不影响结果。

## 设备侧布局
`/data/local/tmp/guard-scan/`
  lib/         9 个 so（含 deBlur 用的 libimageprocessor）
  app.apk      扫描王本体（dexPath + 资源）
  launcher.dex 入口（挂 CLASSPATH）
  helper.dex   我们的桥 + com.m 空壳（只在 DexClassLoader 上）
  io/          输入输出
  ctx/         卸载扫描王时的自造数据目录

一次 JVM 启动约 1.2 秒，单张全链 0.35~0.55 秒，所以批量一次进多张摊薄启动成本。

几个实测踩到的点，别再改回去：
- so 必须与扫描王的类在**同一个 DexClassLoader** 里 System.load；由 system loader
  加载会报 `UnsatisfiedLinkError: No implementation found ... is the library loaded?`
- `app_process` 必须 `Looper.prepareMainLooper()`，否则 `ActivityThread.systemMain()` 抛
  "Can't create handler inside thread ... that has not called Looper.prepare()"
- 跑完必须显式 `halt(0)`：它的 `ThreadTimeOutChecker` 用非守护 Timer，JVM 不会自己退出。
- `enhanceImageS` 的返回值不能当成败判据（-1/0/1 都出过图），只看产物。
- 18(GRAY_2) 会让进程 SIGABRT（rc=134），批量下会连带丢掉后面所有任务。
"""
import hashlib
import json
import pathlib
import subprocess
import threading
import time

from .. import config

ASSET_DIR = pathlib.Path(config.SCAN_ENGINE_ASSETS)
LIB_DIR = ASSET_DIR / 'lib' / 'arm64-v8a'
APK = ASSET_DIR / 'camscanner.apk'
LAUNCHER = ASSET_DIR / 'launcher.dex'
HELPER = ASSET_DIR / 'helper.dex'

REMOTE = '/data/local/tmp/guard-scan'
REMOTE_IO = REMOTE + '/io'
REMOTE_CTX = REMOTE + '/ctx'

LICENSE = '79421895ae6636767d7300455003-PnzFpnaare'

# 档位 = 扫描王 App 底部滤镜条的显示名，码取自 ScannerUtils 的常量配对：
#   原图(-1) / 增亮(15) / 增强锐化(17) / 黑白(19) / 省墨(11) / 灰度(10)
# 每个码都实测过产物；18(GRAY_2) 会让进程 SIGABRT，已从表里剔除。
MODE_SPECS = {
    'original': -1,      # 原图：只摆正/裁边，不做增强
    'brighten': 15,      # 增亮
    'enhance': 17,       # 增强锐化（扫描王默认档）
    'blackwhite': 19,    # 黑白
    'saveink': 11,       # 省墨
    'gray': 10,          # 灰度
    'magic': 17,         # 兼容旧调用：与 enhance 同码
    'color': -1,         # 兼容旧调用：彩色 = 原图
    'linear': 15,        # 兼容旧调用：与 brighten 同码
}
MODES = ('original', 'brighten', 'enhance', 'blackwhite', 'saveink', 'gray')
POISON_MODES = (18,)

# 实测：`enhance`(17) 并不是最贴真值的一档。驾照页（唯一有扫描王真值的一页）按
# 「真值 → 缩到产物尺寸 → ECC 仿射 → SSIM/L1」验收，26 档全扫结果：
#   19 黑白  SSIM 0.9681  L1 5.72  横厚 4 竖厚 3  填充 0.467  ← 最优
#   17 增强  SSIM 0.9621  L1 6.44  横厚 4 竖厚 3  填充 0.414  ← 旧默认
#   11 省墨  SSIM 0.9584  L1 6.85  横厚 4 竖厚 4  填充 0.493
#   15 增亮  SSIM 0.9547  L1 8.24  横厚 3 竖厚 3  填充 0.406
# 真值本身 横厚 4 竖厚 3 填充 0.436 对比 255；17 档的第二项差距正是「笔画偏细、
# 填充不足」——用户说的「字迹补全」不到位的量化来源。19 档把填充从 0.414 提到 0.467、
# 对比从 239 提到 246，笔画厚度与真值一致。
# 所以 `blackwhite` 才是与扫描王成品最接近的一档，默认档改它。
DEFAULT_MODE = 'blackwhite'
# 一次 adb shell 往返 + JVM 启动约 1.2s；单张处理按最坏 2s 留量
CALL_TIMEOUT = 120

# 扫描王的 saveImage 不看扩展名，一律 JPEG 编码（内部写 .img 再拷成目标名，
# 质量由 Const.getImageQuality 按像素数给 60/70）。所以扩展名写 .png 时内容是 JPEG。
# 用户要 PNG 就得自己转一次，否则「.png 打开是 JPEG」这种谎会一直留在产物里。
# 用系统自带 ffmpeg 转，不额外拉依赖。
PNG_SUFFIXES = ('.png',)

# 设备侧 IO 目录是固定路径，并发两个请求会互相覆盖。
# 守护是 ThreadingHTTPServer，所以这里必须串行化。
_DEVICE_LOCK = threading.Lock()


class EngineError(RuntimeError):
    """`kind` 与 `ports.scan.ScanError` 同形，上层按同一个白名单判可否重试。"""

    def __init__(self, kind, detail):
        kind = kind if kind in ('timeout', 'failed', 'unavailable') else 'failed'
        super().__init__(f'{kind}: {detail}')
        self.kind = kind
        self.detail = detail


def resolve_mode(name):
    """档位名 → 扫描王的 enhanceMode 数字码；未知档位按默认处理。"""
    return MODE_SPECS.get(str(name or '').lower(), MODE_SPECS[DEFAULT_MODE])


def _poisoned(mode):
    """崩码判定要看原始值。

    注意别只判 resolve_mode 的结果：`resolve_mode(18)` 会把整数 18 当成
    「未知档位名」回落到默认 17，于是崩码被悄悄改成正常档 —— 看起来没事，
    实际上用户要的那档没了。必须按传入值本身判。
    """
    for candidate in (mode, resolve_mode(mode)):
        try:
            if int(candidate) in POISON_MODES:
                return int(candidate)
        except (TypeError, ValueError):
            pass
    return None


def lib_names():
    if not LIB_DIR.is_dir():
        return []
    return sorted(p.name for p in LIB_DIR.glob('*.so'))


def _file_ok(p):
    try:
        return p.is_file() and p.stat().st_size > 0
    except OSError:
        return False


def assets_ready():
    """本机资产是否齐备：so、两个 dex、APK（dexPath 与资源）都得在。"""
    if not (_file_ok(LAUNCHER) and _file_ok(HELPER) and _file_ok(APK)):
        return False
    names = lib_names()
    return len(names) >= 9 and all(_file_ok(LIB_DIR / n) for n in names)


def missing_assets():
    """缺什么，说清楚，别只说「不可用」。"""
    need = []
    if not _file_ok(APK):
        need.append('camscanner.apk')
    if not _file_ok(LAUNCHER):
        need.append('launcher.dex')
    if not _file_ok(HELPER):
        need.append('helper.dex')
    for n in lib_names() or ['libscannercs.so']:
        if not _file_ok(LIB_DIR / n):
            need.append('lib/' + n)
    if len(lib_names()) < 9:
        need.append(f'lib 只有 {len(lib_names())} 个（需 9 个）')
    return need


def _adb(args, timeout=CALL_TIMEOUT, serial=None):
    argv = [config.ADB_BIN]
    if serial:
        argv += ['-s', serial]
    argv += list(args)
    try:
        proc = subprocess.run(argv, capture_output=True, timeout=timeout,
                              env=config.child_env())
    except subprocess.TimeoutExpired:
        raise EngineError('timeout', f'adb 超时（{timeout}s）：{args[:2]}') from None
    except OSError as exc:
        raise EngineError('failed', f'adb 起不来: {exc}') from None
    return (proc.returncode,
            (proc.stdout or b'').decode('utf-8', 'replace'),
            (proc.stderr or b'').decode('utf-8', 'replace'))


def devices():
    """已授权（状态 device）的传输名列表。"""
    rc, out, err = _adb(['devices'], timeout=20)
    if rc:
        raise EngineError('failed', f'adb devices 失败: {err.strip()[:200]}')
    found = []
    for line in out.splitlines()[1:]:
        line = line.strip()
        if not line or line.startswith('*'):
            continue
        parts = line.split()
        if len(parts) >= 2 and parts[1] == 'device':
            found.append(parts[0])
    return found


def pick_device(preferred=None):
    found = devices()
    if not found:
        raise EngineError('unavailable',
                          '没有已授权的 adb 设备；先在手机上打开无线调试并授权')
    preferred = preferred or config.SCAN_ENGINE_SERIAL
    if preferred and preferred in found:
        return preferred
    return found[0]


def _remote_size(serial, remote):
    rc, out, _ = _adb(['shell', f'stat -c %s {remote} 2>/dev/null || echo 0'],
                      timeout=30, serial=serial)
    try:
        return int((out or '0').strip() or 0)
    except ValueError:
        return 0


def _push_if_diff(serial, local, remote, force=False):
    """大小不同才推。APK 200MB，每次全推会让单张延迟多 10 秒。"""
    if not force and _remote_size(serial, remote) == local.stat().st_size:
        return False
    rc, _, err = _adb(['push', str(local), remote], timeout=CALL_TIMEOUT, serial=serial)
    if rc:
        raise EngineError('failed', f'推送失败 {local.name}: {err.strip()[:200]}')
    return True


def ensure_deployed(serial=None, force=False):
    """把库、APK、两个 dex 同步到设备（幂等：大小相同就跳过）。"""
    if not assets_ready():
        raise EngineError('unavailable',
                          f'本机引擎资产不全（缺 {", ".join(missing_assets()[:4])}）；'
                          f'先跑 scan_harness/build.sh 与 update_manifest.py')
    serial = serial or pick_device()
    _adb(['shell', f'mkdir -p {REMOTE}/lib {REMOTE_IO} {REMOTE_CTX}'],
         timeout=30, serial=serial)

    pushed = 0
    for local in sorted(LIB_DIR.glob('*.so')):
        if _push_if_diff(serial, local, f'{REMOTE}/lib/{local.name}', force):
            pushed += 1
    for local, name in ((LAUNCHER, 'launcher.dex'), (HELPER, 'helper.dex'),
                        (APK, 'app.apk')):
        if _push_if_diff(serial, local, f'{REMOTE}/{name}', force):
            pushed += 1

    # 设备上没有执行权限也能 app_process，但 io 目录必须可写
    _adb(['shell', f'chmod 777 {REMOTE}/lib/*.so {REMOTE}/io {REMOTE}/ctx'],
         timeout=30, serial=serial)
    return {'serial': serial, 'pushed': pushed, 'libs': len(lib_names())}


def _safe_name(path, idx):
    ext = pathlib.Path(path).suffix.lower() or '.jpg'
    return f'{REMOTE_IO}/in_{idx}{ext}'


def _parse_results(stdout):
    """从输出里摘 RESULT 行（一行一个 JSON），保持顺序。"""
    out = []
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith('RESULT '):
            continue
        raw = line[7:].strip()
        try:
            out.append(json.loads(raw))
        except ValueError:
            # 单行解析失败不该让整批失败：留个可诊断的壳
            out.append({'ok': False, 'error': 'bad-json', 'log': raw[:300]})
    return out


def _as_declared_format(path):
    """产物扩展名与真实格式对不上时转一次（引擎只会出 JPEG）。

    返回 True 表示做了转码。转失败就当没转 —— 图还在，只是格式不如声明，
    不该因为「想要 PNG」而让整张图丢掉。
    """
    p = pathlib.Path(path)
    if p.suffix.lower() not in PNG_SUFFIXES or not p.is_file():
        return False
    with open(p, 'rb') as fh:
        head = fh.read(8)
    if head.startswith(b'\x89PNG\r\n\x1a\n'):
        return False
    tmp = p.with_name(p.stem + '.from-jpeg.png')
    argv = [str(config.FFMPEG_BIN), '-v', 'error', '-y', '-i', str(p),
            '-compression_level', '6', str(tmp)]
    try:
        proc = subprocess.run(argv, capture_output=True, timeout=60,
                              env=config.child_env())
    except (subprocess.TimeoutExpired, OSError):
        return False
    if proc.returncode or not tmp.is_file() or tmp.stat().st_size == 0:
        try:
            tmp.unlink()
        except OSError:
            pass
        return False
    tmp.replace(p)
    return True


def _batch_cmd(jobfile):
    return (f'cd {REMOTE} && CLASSPATH={REMOTE}/launcher.dex '
            f'app_process -Djava.library.path={REMOTE}/lib /system/bin boot.Launcher '
            f'--apk {REMOTE}/app.apk --helper {REMOTE}/helper.dex --lib {REMOTE}/lib '
            f'--ctxdir {REMOTE_CTX} --license {LICENSE} --batch {jobfile}')


def _jobfile(lines, tag):
    tmp = pathlib.Path(config.TMP_DIR) / f'guard-scan-{tag}-{int(time.time() * 1000)}.txt'
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return tmp


def run_batch(jobs, serial=None, auto_crop=True, timeout=None):
    """一批图一次处理完（串行化：设备侧 IO 目录是固定路径，不能并发）。

    `jobs` 里每项 `{'src': 本机路径, 'dst': 本机路径, 'mode': 档位名}`。
    返回与 `jobs` 等长的 info 列表；单张失败只该张 `ok=false`，不影响其它。
    """
    with _DEVICE_LOCK:
        return _run_batch_locked(jobs, serial=serial, auto_crop=auto_crop, timeout=timeout)


def _run_batch_locked(jobs, serial=None, auto_crop=True, timeout=None):
    jobs = list(jobs)
    if not jobs:
        return []
    for job in jobs:
        src = pathlib.Path(job['src'])
        if not src.is_file():
            raise EngineError('failed', f'输入图不存在: {src}')
        pathlib.Path(job['dst']).parent.mkdir(parents=True, exist_ok=True)
        bad = _poisoned(job.get('mode'))
        if bad is not None:
            raise EngineError('failed', f'档位 {bad} 会让引擎进程 SIGABRT，已拦截')

    serial = serial or pick_device()
    ensure_deployed(serial)
    timeout = timeout or max(CALL_TIMEOUT, 30 + 10 * len(jobs))

    remote_in = []
    remote_out = []
    lines = []
    for idx, job in enumerate(jobs):
        remote = _safe_name(job['src'], idx)
        rc, _, err = _adb(['push', str(job['src']), remote], timeout=CALL_TIMEOUT,
                          serial=serial)
        if rc:
            raise EngineError('failed', f'推图失败 {job["src"]}: {err.strip()[:200]}')
        remote_in.append(remote)

        ext = pathlib.Path(job['dst']).suffix.lower() or '.jpg'
        out = f'{REMOTE_IO}/out_{idx}{ext}'
        remote_out.append(out)
        # 每行：in|out|mode|trim
        lines.append('|'.join([remote, out, str(resolve_mode(job.get('mode'))),
                               '1' if auto_crop else '0']))

    tmp = _jobfile(lines, 'jobs')
    jobfile = f'{REMOTE}/jobs.txt'
    try:
        rc, _, err = _adb(['push', str(tmp), jobfile], timeout=CALL_TIMEOUT, serial=serial)
        if rc:
            raise EngineError('failed', f'推批次清单失败: {err.strip()[:200]}')
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass

    started = time.time()
    rc, out, err = _adb(['shell', _batch_cmd(jobfile)], timeout=timeout, serial=serial)
    elapsed = round(time.time() - started, 2)
    if rc != 0 and 'BATCH_DONE' not in out:
        raise EngineError('failed', f'引擎退出码 {rc}: {(err or out).strip()[-300:]}')

    results = _parse_results(out)
    by_input = {r.get('input'): r for r in results if r.get('input')}

    # 整批崩溃会连带丢掉它后面的所有任务：那些任务连 RESULT 行都没有。
    # 逐张重跑一次，把能救的救回来 —— 否则一张坏图会让整批静默少出图。
    for idx in [i for i in range(len(jobs)) if remote_in[i] not in by_input]:
        one = _retry_single(jobs[idx], remote_in[idx], serial, auto_crop)
        if one is not None:
            by_input[remote_in[idx]] = one

    infos = []
    for idx, job in enumerate(jobs):
        res = by_input.get(remote_in[idx])
        if not res:
            infos.append({'ok': False, 'input': job['src'], 'output': job['dst'],
                          'error': 'no-result', 'engineElapsed': elapsed,
                          'log': (out or err).strip()[-300:]})
            continue
        if res.get('ok'):
            dst = pathlib.Path(job['dst'])
            rc2, _, err2 = _adb(['pull', remote_out[idx], str(dst)],
                                timeout=CALL_TIMEOUT, serial=serial)
            if rc2 or not dst.is_file():
                infos.append({'ok': False, 'input': job['src'], 'output': job['dst'],
                              'error': 'pull', 'engineElapsed': elapsed,
                              'log': err2.strip()[:200]})
                continue
            res['output'] = str(dst)
            res['bytes'] = dst.stat().st_size
            if _as_declared_format(dst):
                res['bytes'] = dst.stat().st_size
                res['transcoded'] = 'png'
        res.setdefault('engineElapsed', elapsed)
        infos.append(res)
    return infos


def _retry_single(job, remote_in, serial, auto_crop):
    """批次里没拿到结果的任务单独再跑一次，仍失败就返回 None。"""
    ext = pathlib.Path(job['dst']).suffix.lower() or '.jpg'
    remote_out = f'{REMOTE_IO}/retry{ext}'
    tmp = _jobfile(['|'.join([remote_in, remote_out, str(resolve_mode(job.get('mode'))),
                              '1' if auto_crop else '0'])], 'retry')
    jobfile = f'{REMOTE}/retry.txt'
    try:
        _adb(['push', str(tmp), jobfile], timeout=CALL_TIMEOUT, serial=serial)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass
    try:
        _, out, _ = _adb(['shell', _batch_cmd(jobfile)], timeout=CALL_TIMEOUT, serial=serial)
    except EngineError:
        return None
    parsed = _parse_results(out)
    if not parsed or not parsed[0].get('ok'):
        return None
    pulled = parsed[0]
    dst = pathlib.Path(job['dst'])
    rc, _, _ = _adb(['pull', remote_out, str(dst)], timeout=CALL_TIMEOUT, serial=serial)
    if rc or not dst.is_file():
        return None
    pulled['output'] = str(dst)
    pulled['bytes'] = dst.stat().st_size
    if _as_declared_format(dst):
        pulled['bytes'] = dst.stat().st_size
        pulled['transcoded'] = 'png'
    return pulled


def run_one(src, dst, mode=DEFAULT_MODE, serial=None, auto_crop=True, timeout=None):
    """单张处理，返回 info 字典（含 ok/bytes/costMs/border）。"""
    return run_batch([{'src': src, 'dst': dst, 'mode': mode}],
                     serial=serial, auto_crop=auto_crop, timeout=timeout)[0]


def probe_context(serial=None):
    """设备上跑一次「只为看 Context 走哪条路」的探测（不处理图）。

    用来回答一个问题：手机上装了扫描王没有、用了哪条 Context 路径、
    有没有退化到自造 Context。这些直接决定结果可信度，不能靠猜。
    """
    with _DEVICE_LOCK:
        serial = serial or pick_device()
        ensure_deployed(serial)
        rc, out, err = _adb(['shell', _batch_cmd(f'{REMOTE}/jobs-probe.txt')],
                            timeout=CALL_TIMEOUT, serial=serial)
    lines = [ln.strip() for ln in out.splitlines()
             if ln.startswith(('CTX3', 'CTX4', 'INIT', 'THREAD_CTX', 'BOOT_FAIL'))]
    used = ''
    installed = None
    for ln in lines:
        if 'createPackageContext' in ln and 'NameNotFoundException' in ln:
            installed = False
        elif '注入 ApplicationHelper' in ln:
            used = 'package' if 'pkg=com.intsig.camscanner filesDir=/data/user' in ln else 'self'
        elif '用自造 Context' in ln:
            installed = False if installed is None else installed
    return {'serial': serial, 'installed': installed, 'context': used, 'log': lines}


def status(serial=None):
    """能力自述：资产生效与否、设备列表、选定设备、可用档位。"""
    ready = assets_ready()
    report = {
        'available': ready,
        'assetDir': str(ASSET_DIR),
        'libs': len(lib_names()),
        'modes': list(MODES),
        'modeCodes': {m: MODE_SPECS[m] for m in MODES},
        'requiresCamscannerApp': False,
        'adb': str(config.ADB_BIN),
    }
    if not ready:
        report['missing'] = missing_assets()
    try:
        found = devices()
        report['devices'] = found
        preferred = serial or config.SCAN_ENGINE_SERIAL
        report['serial'] = preferred if preferred in found else (found[0] if found else '')
        report['available'] = ready and bool(found)
    except EngineError as exc:
        report['devices'] = []
        report['error'] = exc.detail
    if not report['available']:
        report['reason'] = ('本机引擎资产不全' if not ready
                            else '没有已授权的 adb 设备（手机需开无线调试并授权）')
    return report


def asset_fingerprint():
    """资产指纹：换库/换 dex 后端口层能自查是不是在跑旧东西。"""
    h = hashlib.sha256()
    for p in [APK, LAUNCHER, HELPER] + [LIB_DIR / n for n in lib_names()]:
        try:
            h.update(p.name.encode())
            h.update(str(p.stat().st_size).encode())
            with open(p, 'rb') as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b''):
                    h.update(chunk)
        except OSError:
            h.update(b'missing')
    return h.hexdigest()[:16]
