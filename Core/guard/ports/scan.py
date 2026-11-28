"""扫描增强端口：一张原图 → 成品扫描图。

两条路径，按优先级：

1. **扫描王自身代码**（`scan_engine.py`，主路径）：把扫描王的 APK 与 9 个 arm64 so
   推到手机上，用 `app_process` + `DexClassLoader` 加载它自己的类，反射调
   `ImageProgressClient.executeProgress`。**扫描效果完全由它的代码决定**，
   本仓库只负责喂 Context 和档位码。不需要手机上装着扫描王 App。
2. **本机算法**（`scan_runner.py`，回退路径）：uv 现拉 numpy/opencv，自己定四角 +
   透视 + Sauvola。没有可用设备、引擎资产缺失或引擎报错时走这条，保证「有图就能出图」。

两条路径的实测差距（彩色文档样张，见 `.tmp/camscan/compare_engines.py`）：
  - 裁边：引擎会把纸边裁掉（1200x900 → 1188x888），本机算法不做裁边
  - 增强：引擎 enhance 保留 256 级灰阶与纸面质感；本机 enhance 退化成 2 级硬二值化
  - 所以回退产物能看，但不是扫描王效果，必须靠 `engine` 字段说清楚。

## 开关组合已对齐 App（别再自己加）
反编译 App 两条真实链路（`PageParaUtil` 拍照后处理、`ImageConsoleMainViewModel`
重新编辑），都只开 `enableTrim` / `setNeedCropDewrap` / `setNeedCropWhenNoBorder` /
`setNeedDetectDirectionAndRotate`，**不开** `setNeedDeBlurImage`、`setNeedAutoDeMoire`、
`setNeedDetectCurveBorder`。我们早前"全开"等于多做三步 App 默认不做的处理，
成品偏暗偏锐（白度实测低 7 个百分点）。现已按 App 组合为默认（`appLike=true`）。

## 与扫描王成品的差距（真值口径，2026-11-28 定）
唯一有真值的一页是驾照页（`扫描王成品.png` 1156x787）。**口径**：真值先缩到产物尺寸 →
ECC 仿射对齐 → 比 SSIM / L1（不要直接比直方：不对齐 + 插值会把差距放大成假差距，
早前「`brighten` 直方最贴」就是这么误判的）。

26 档全扫结果（`blackwhite` 19 档最优，已设为默认档，详见 `scan_engine.py`）：
  - 19 黑白  SSIM 0.9681  L1 5.72  横厚 4 竖厚 3  填充 0.467
  - 17 增强  SSIM 0.9621  L1 6.44  横厚 4 竖厚 3  填充 0.414（旧默认）
  - 11 省墨  SSIM 0.9584  L1 6.85  横厚 4 竖厚 4  填充 0.493
  - 真值本身 横厚 4 竖厚 3 填充 0.436 对比 255
差距不在颜色与拉伸（已证无各向异性：`sy/sx=1.0012`），在**笔画偏细、字块填充不足、行基线偏弯**
——即「字迹补全」与「字体对齐」。19 档把这几项都拉近真值。

回退是**显式**的：返回值里的 `engine` 字段说明这次是谁干的活，不静默当成扫描王效果。
"""
import json
import pathlib
import shutil
import subprocess
import time

from .. import config

RUNNER = pathlib.Path(__file__).resolve().parent.parent / 'scan_runner.py'

# 对外档位名 = 扫描王 App 底部滤镜条的显示名（从 APK 资源与 MultiEnhanceModel 反查得到）：
#   original=原图  brighten=增亮  enhance=增强锐化  blackwhite=黑白  saveink=省墨  gray=灰度
# 旧名 magic/color 保留为别名，避免已有调用方（端上、脚本）失效。
MODES = ('original', 'brighten', 'enhance', 'blackwhite', 'saveink', 'gray')
ALIASES = {'magic': 'enhance', 'linear': 'brighten', 'color': 'original'}
# 默认档 = 黑白(19)。判据不是「App 默认哪档」，而是「哪档最像扫描王成品」：
# 驾照页（唯一有扫描王真值的一页）按「真值→缩到产物尺寸→ECC 仿射→SSIM/L1」
# 验收，26 档全扫，19 档 SSIM 0.9681 / L1 5.72 全面优于 17 档的 0.9621 / 6.44，
# 且笔画厚度（横4 竖3）与真值一致、字块填充率 0.467 vs 真值 0.436（17 档只有 0.414）。
# 17 档「笔画偏细、填充不足」正是用户指出的「字迹补全」差距。详见 scan_engine.py。
DEFAULT_MODE = 'blackwhite'
# 显示名直接取扫描王 App 的文案（cs_542_renew_117~121 / cs_684_filter_grayscale），
# 端上原样展示即可，不必自己维护中英对照。
MODE_LABELS = {'original': '原图', 'brighten': '增亮', 'enhance': '增强锐化',
               'blackwhite': '黑白', 'saveink': '省墨', 'gray': '灰度'}
# 本机算法只认这三档，其余映射过来（blackwhite/saveink 落到 magic：都是高对比白纸黑字）
FALLBACK_MODES = {'original': 'color', 'brighten': 'magic', 'enhance': 'magic',
                  'blackwhite': 'magic', 'saveink': 'magic', 'gray': 'gray'}
# 拍照页 4000x3000 也要能处理，但给个上限防止误传超大图把内存撑爆
MAX_PIXELS = 40_000_000


class ScanError(RuntimeError):
    """`kind` 只有两个值：`timeout`（可重试）与 `failed`（参数/环境问题，不可重试）。

    构造时把 `kind` 归一到白名单：上层是按 `kind == 'timeout'` 决定回 504 还是 500 的，
    拼错一个字符串就会静默降级成「不可重试」。这里一并存 `retryable`，接口层不用再判断。
    """

    def __init__(self, kind, detail):
        kind = kind if kind in ('timeout', 'failed') else 'failed'
        super().__init__(f'{kind}: {detail}')
        self.kind = kind
        self.detail = detail
        self.retryable = kind == 'timeout'


def _tail(raw):
    return (raw or b'').decode('utf-8', 'replace').strip()[-400:]


def _int_or(value, default):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _engine_enabled():
    """引擎是否该试：开关打开、资产齐备。设备可用性交给调用时判断。"""
    if not config.SCAN_ENGINE_ENABLED:
        return False
    try:
        from . import scan_engine
    except Exception:  # pragma: no cover - 端口缺失等同于不可用
        return False
    return scan_engine.assets_ready()


def engine_status():
    """设备引擎自述；关掉时如实说关掉了，不假装可用。"""
    if not config.SCAN_ENGINE_ENABLED:
        return {'available': False, 'enabled': False, 'reason': '引擎开关已关闭（GUARD_SCAN_ENGINE=0）'}
    try:
        from . import scan_engine
    except Exception as exc:  # pragma: no cover
        return {'available': False, 'enabled': True, 'reason': f'端口加载失败: {exc}'}
    report = scan_engine.status()
    report['enabled'] = True
    return report


def _run_engine(jobs, auto_crop=True, timeout=None):
    """交给设备原生引擎。任何「设备不可用」类问题都返回 None 让上层回退。"""
    from . import scan_engine
    try:
        return scan_engine.run_batch(jobs, auto_crop=auto_crop, timeout=timeout)
    except scan_engine.EngineError as exc:
        if exc.kind == 'unavailable':
            return None
        # 设备在但引擎跑挂了：是有信息量的错误，不静默回退到另一套算法
        raise ScanError('timeout' if exc.kind == 'timeout' else 'failed',
                        f'设备引擎: {exc.detail}') from None


def _run_local(src, dst, mode, auto_crop, grow, work, timeout):
    """本机算法（uv + opencv）。`src`/`dst` 是 Path。"""
    argv = [config.UV_BIN, 'run', '--no-project', '--quiet',
            '--with', 'numpy', '--with', 'opencv-python-headless', '--with', 'pillow',
            str(RUNNER), str(src), str(dst), mode,
            '1' if auto_crop else '0', str(max(0, _int_or(grow, 0)))]
    cwd = pathlib.Path(work) if work else src.parent
    try:
        proc = subprocess.run(argv, capture_output=True, timeout=timeout,
                              cwd=str(cwd), env=config.child_env())
    except subprocess.TimeoutExpired:
        raise ScanError('timeout', f'扫描处理超时（{timeout}s 上限）') from None
    if proc.returncode:
        raise ScanError('failed', f'扫描处理失败: {_tail(proc.stderr) or "无输出"}')
    if not dst.is_file():
        raise ScanError('failed', f'扫描处理完成但没有产物: {_tail(proc.stdout)}')

    info = {'engine': 'local', 'bytes': dst.stat().st_size}
    for line in reversed((proc.stdout or b'').decode('utf-8', 'replace').splitlines()):
        line = line.strip()
        if line.startswith('{'):
            try:
                info.update(json.loads(line))
            except ValueError:
                pass
            break
    return info


def normalize_mode(mode):
    """档位名归一到 MODES 里的名字；旧别名（magic/linear/color）与未知值都兜住。"""
    key = str(mode or '').strip().lower()
    key = ALIASES.get(key, key)
    return key if key in MODES else DEFAULT_MODE


def enhance(src, dst, mode=None, auto_crop=True, grow=0, work=None, timeout=None):
    """处理一张图，返回处理信息字典。

    `src` / `dst` 都是绝对路径；`work` 是回退路径的 cwd（默认取 src 的目录）。
    `grow` 只有本机算法关心（补笔粗细），原生引擎不吃这个参数。
    失败抛 ScanError，由 api 层翻成 JSON。

    `mode` 默认 None → 走 DEFAULT_MODE（黑白 19，与扫描王成品最接近的一档）。
    不要在这里写死 'enhance'，否则上面的 DEFAULT_MODE 不生效（真踩过）。

    回退策略：没有可用设备时静默回退（只是环境问题，用户无从下手）；
    设备在但引擎跑挂了时也回退，但把原因写进 `engineError`——图要给出来，
    却不能让上层以为这次是扫描王级别的效果。
    """
    src = pathlib.Path(src)
    dst = pathlib.Path(dst)
    if not src.is_file():
        raise ScanError('failed', f'输入图不存在: {src}')
    mode = normalize_mode(mode)
    timeout = timeout or config.SCAN_TIMEOUT
    dst.parent.mkdir(parents=True, exist_ok=True)

    engine_error = ''
    if _engine_enabled():
        infos = _run_engine([{'src': str(src), 'dst': str(dst), 'mode': mode}],
                            auto_crop=auto_crop, timeout=timeout)
        if infos:
            info = infos[0]
            if info.get('ok'):
                info = dict(info)
                info['engine'] = 'camscanner'
                info['mode'] = mode
                return info
            engine_error = str(info.get('error') or info.get('log') or '未知')[:300]

    info = _run_local(src, dst, FALLBACK_MODES.get(mode, 'magic'), auto_crop, grow, work, timeout)
    info['mode'] = mode
    info['fallback'] = True
    if engine_error:
        info['engineError'] = engine_error
    return info


def process_upload(src_name, mode=DEFAULT_MODE, auto_crop=True, grow=0, keep_source=False):
    """手机上传后的标准处理：原图在 `~/.AI/.tmp/`，成品写到同目录 `<名>-scan.png`。

    `keep_source` 为假时删掉原图——手机分享进来的原图只是中间物，
    留着会让 `.tmp` 越堆越多（清理按自然日，当天不清）。
    """
    src = pathlib.Path(src_name)
    if not src.is_absolute():
        src = pathlib.Path(config.TMP_DIR) / src
    if not src.is_file():
        raise ScanError('failed', f'输入图不存在: {src}')
    dst = src.with_name(f'{src.stem}-scan.png')
    started = time.time()
    info = enhance(src, dst, mode=mode, auto_crop=auto_crop, grow=grow, work=src.parent)
    info.update({'source': str(src), 'output': str(dst),
                 'elapsed': round(time.time() - started, 2)})
    if not keep_source:
        try:
            src.unlink()
        except OSError:
            pass
    return info


def move(dst, target_dir=None):
    """把成品挪进目标目录（默认 `~/AI/output/scan`），返回最终路径。"""
    dst = pathlib.Path(dst)
    out_dir = pathlib.Path(target_dir or config.SCAN_OUTPUT_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    final = out_dir / dst.name
    if final.exists():
        final = out_dir / f'{dst.stem}-{time.strftime("%H%M%S")}{dst.suffix}'
    shutil.move(str(dst), str(final))
    return final


def to_pdf(images, name='', keep_images=True, work=None, timeout=None):
    """多张图 → 一个多页 A4 PDF，返回 `{output, pages, bytes}`。

    成品优先落 `~/AI/output/scan`（与单图成品同处，`.tmp` 每天清、成品要留）；
    图片路径支持绝对路径与 `.tmp` 里的相对名，找不到就报错而不是静默跳过——
    少一页的 PDF 比失败的 PDF 更难发现。
    """
    paths = []
    for item in images:
        p = pathlib.Path(str(item))
        if not p.is_absolute():
            p = pathlib.Path(config.TMP_DIR) / p
        if not p.is_file():
            raise ScanError('failed', f'输入图不存在: {item}')
        paths.append(p)

    out_dir = pathlib.Path(config.SCAN_OUTPUT_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = pathlib.Path(name).stem if name else time.strftime('scan-%Y%m%d-%H%M%S')
    dst = out_dir / f'{stem}.pdf'
    if dst.exists():
        dst = out_dir / f'{stem}-{time.strftime("%H%M%S")}.pdf'

    timeout = timeout or config.SCAN_TIMEOUT
    argv = [config.UV_BIN, 'run', '--no-project', '--quiet',
            '--with', 'numpy', '--with', 'opencv-python-headless', '--with', 'pillow',
            str(RUNNER), 'pdf', str(dst), *[str(p) for p in paths]]
    try:
        proc = subprocess.run(argv, capture_output=True, timeout=timeout,
                              cwd=str(work or paths[0].parent), env=config.child_env())
    except subprocess.TimeoutExpired:
        raise ScanError('timeout', f'PDF 导出超时（{timeout}s 上限）') from None
    if proc.returncode or not dst.is_file():
        raise ScanError('failed', f'PDF 导出失败: {_tail(proc.stderr) or "无产物"}')
    if not keep_images:
        for p in paths:
            try:
                p.unlink()
            except OSError:
                pass
    return {'output': str(dst), 'pages': len(paths), 'bytes': dst.stat().st_size}
