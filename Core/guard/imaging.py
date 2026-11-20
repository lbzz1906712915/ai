"""SVG → PNG 预览位图：App 看图只有「图片预览」一条路。

为什么在守护侧渲：App 里 PNG 走 Compose 自己缩放（捏合/双击/拖动，缩小后仍居中），
SVG 原本交给 WebView 原生手势，缩小后被钉在左上、还会跟外层翻页抢手势——两套行为。
与其在 WebView 里复刻一遍 PNG 那套，不如先把矢量图变成位图，端上统一用同一个看图组件。

为什么用无头浏览器而不是解析 SVG：archify 产物（以及任何现代 SVG）的样式压在 CSS 里，
变量、color-mix()、:is() 选择器、marker、pattern 混着用，纯 Python 渲染器一律画成黑块。
浏览器是唯一能吃下这些的渲染器。

成本：冷启一次浏览器约 2 秒，所以按（绝对路径、mtime、大小、宽度）缓存 PNG；改图自动失效。
纯缓存目录，删掉只会让下次重渲。
"""
import hashlib
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import threading

from . import config

MIN_WIDTH = 320
MAX_WIDTH = 2600
MIN_HEIGHT = 120
MAX_HEIGHT = 8000
RENDER_TIMEOUT = 40
# 缓存上限：一张 2048 宽的图约 100~300 KB，300 份约 50 MB，够用了
CACHE_MAX_FILES = 300

# 同一时刻只起一个浏览器：守护是多线程的，手机连点几下不该叠出几个 Chromium
_RENDER_LOCK = threading.Lock()

_SVG_TAG = re.compile(r'<svg\b[^>]*>', re.I)
_ATTR = re.compile(r'\s{name}\s*=\s*"([0-9.]+)(?:px)?"', re.I)
_PNG_MAGIC = b'\x89PNG\r\n\x1a\n'


class PreviewError(Exception):
    """预览失败的统一出口：api 层翻成 JSON，不把子进程细节抖给调用方。"""

    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def cache_dir():
    d = pathlib.Path(config.SVG_PREVIEW_DIR)
    d.mkdir(parents=True, exist_ok=True)
    return d


def intrinsic_size(path, head=None):
    """读 SVG 自身的宽高（优先 width/height 属性，其次 viewBox）；读不出返回 None。

    只读文件头几 KB：图元几十上百 KB，宽高一定在根标签上。
    """
    try:
        if head is None:
            with open(path, 'rb') as fh:
                head = fh.read(8192)
        if isinstance(head, bytes):
            head = head.decode('utf-8', 'ignore')
    except OSError:
        return None
    tag = _SVG_TAG.search(head)
    if not tag:
        return None
    text = tag.group(0)

    def attr(name):
        m = _ATTR.pattern.format(name=name)
        found = re.search(m, text)
        return float(found.group(1)) if found else None

    w, h = attr('width'), attr('height')
    if w and h and w > 0 and h > 0:
        return w, h
    box = re.search(r'viewBox\s*=\s*"([^"]+)"', text, re.I)
    if box:
        parts = [p for p in re.split(r'[\s,]+', box.group(1).strip()) if p]
        if len(parts) == 4:
            try:
                bw, bh = float(parts[2]), float(parts[3])
            except ValueError:
                return None
            if bw > 0 and bh > 0:
                return bw, bh
    return None


def _key(path, mtime_ns, size, width):
    raw = f'{path}|{mtime_ns}|{size}|{width}'.encode('utf-8')
    return hashlib.sha1(raw).hexdigest()


def _prune(directory, keep=CACHE_MAX_FILES):
    try:
        files = [(p.stat().st_mtime, p) for p in directory.glob('*.png')]
    except OSError:
        return
    if len(files) <= keep:
        return
    files.sort()
    for _, old in files[:len(files) - keep]:
        try:
            old.unlink()
        except OSError:
            pass


def _render(target, width, height):
    """起一次无头 Chromium 把 SVG 截成 PNG（尺寸严格按 width×height）。"""
    chrome = config.CHROME_BIN
    if not chrome or not pathlib.Path(chrome).is_file():
        raise PreviewError('DRAW_ENGINE_MISSING', '没有可用的无头浏览器，SVG 预览渲不出来', 503)
    work = pathlib.Path(tempfile.mkdtemp(prefix='guard-svg-preview-', dir=str(_temp_root())))
    shot = work / 'out.png'
    args = [
        chrome,
        '--headless=new', '--disable-gpu', '--no-sandbox', '--hide-scrollbars',
        '--no-first-run', '--no-default-browser-check', '--disable-extensions',
        '--force-device-scale-factor=1',
        # 没有自带底色的 SVG（纯线稿）要留透明，App 那边用自己的页面底色衬
        '--default-background-color=00000000',
        # 别传 --user-data-dir：本机实测带它会渲完图也不退出，进程一直挂到超时
        f'--window-size={width},{height}',
        f'--screenshot={shot}',
        pathlib.Path(target).as_uri(),
    ]
    try:
        proc = subprocess.run(args, capture_output=True, text=True, timeout=RENDER_TIMEOUT)
        data = shot.read_bytes() if shot.is_file() else b''
        if not data.startswith(_PNG_MAGIC):
            detail = ((proc.stdout or '') + (proc.stderr or '')).strip()[-200:]
            raise PreviewError('DRAW_FAILED', '预览渲染失败' + (f'：{detail}' if detail else ''), 502)
        return data
    except subprocess.TimeoutExpired:
        raise PreviewError('DRAW_TIMEOUT', f'预览渲染超过 {RENDER_TIMEOUT}s，已放弃', 504)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _temp_root():
    root = pathlib.Path(config.TMP_DIR)
    root.mkdir(parents=True, exist_ok=True)
    return root


def preview_size(path, width):
    """按目标宽度和 SVG 固有比例算出窗口高宽；算不出比例时退回 16:9。"""
    width = max(MIN_WIDTH, min(MAX_WIDTH, int(width)))
    size = intrinsic_size(path)
    if not size:
        return width, max(MIN_HEIGHT, min(MAX_HEIGHT, round(width * 9 / 16)))
    src_w, src_h = size
    height = round(width * src_h / src_w)
    return width, max(MIN_HEIGHT, min(MAX_HEIGHT, height))


def png_for(target, width=2048, refresh=False):
    """取（必要时渲染）SVG 的预览 PNG 字节；同一个源文件同一个宽度只渲一次。"""
    path = pathlib.Path(target)
    if not path.is_file():
        raise PreviewError('not-found', '这个位置没有文件', 404)
    if path.suffix.lower() != '.svg':
        raise PreviewError('not-a-svg', '预览接口只处理 SVG，位图直接用 /api/v1/files/raw', 400)
    try:
        st = path.stat()
    except OSError as exc:
        raise PreviewError('stat-failed', str(exc), 500)
    width, height = preview_size(path, width)
    key = _key(str(path.resolve()), st.st_mtime_ns, st.st_size, width)
    directory = cache_dir()
    cached = directory / f'{key}.png'
    if not refresh:
        try:
            data = cached.read_bytes()
            if data.startswith(_PNG_MAGIC):
                return data
        except OSError:
            pass
    with _RENDER_LOCK:
        # 排队等锁的时候别人可能已经渲完同一张了，再确认一次
        if not refresh:
            try:
                return cached.read_bytes()
            except OSError:
                pass
        data = _render(path, width, height)
        tmp = cached.with_suffix('.tmp')
        try:
            tmp.write_bytes(data)
            os.replace(tmp, cached)
        except OSError:
            tmp.unlink(missing_ok=True)
        _prune(directory)
        return data



