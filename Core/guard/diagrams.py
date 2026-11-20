"""图表库：archify 产物 → SVG 图片，落点、清单与定位。

渲染要起 Node（config.NODE_BIN + 技能库 archify CLI + Core/scripts 的 SVG 导出器），
只在这里做；HTTP 形状一律由 api/diagrams.py（管理面）与 tools.py（工具面）负责。

2026-11-20 起交付物是**一张 SVG 图片**，不是带工具栏的 HTML 查看器：浏览器原生看图、
手势放大，没有按钮。archify 产出的 HTML 只留在 `.src/` 里当渲染源与交付回执，
不进清单、不对外提供。
"""
import json
import os
import pathlib
import re
import subprocess
import time
import urllib.parse

from . import config

# 只认文件名主干：字母数字开头，允许 . _ -，长度封顶防超长路径
ID_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')

# 可以对外当图看的后缀（svg 是主产物；位图与历史 HTML 保留兼容）
VIEW_SUFFIXES = ('.svg', '.png', '.jpg', '.jpeg', '.webp', '.gif', '.html')
CONTENT_TYPES = {
    '.svg': 'image/svg+xml',
    '.png': 'image/png',
    '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.webp': 'image/webp',
    '.gif': 'image/gif',
    '.html': 'text/html; charset=utf-8',
}

# 渲染源（archify HTML + .delivery.json）放这里：隐藏目录既不进清单，也不会被当图打开
SRC_DIRNAME = '.src'


def root() -> pathlib.Path:
    return pathlib.Path(config.DIAGRAM_ROOT).resolve()


def source_dir() -> pathlib.Path:
    return root() / SRC_DIRNAME


def plugin_page() -> pathlib.Path:
    return (pathlib.Path(config.H5_ROOT) / 'diagrams' / 'index.html').resolve()


def _safe_id(raw):
    """id → 文件名主干；带后缀就去掉，带分隔符、..、非法字符一律当没有。"""
    name = str(raw or '').strip()
    suffix = pathlib.PurePath(name).suffix.lower()
    if suffix in VIEW_SUFFIXES:
        name = name[:-len(suffix)]
    if not ID_RE.match(name) or '..' in name:
        return ''
    return name


def file_for(raw_id):
    """id → 绝对路径；越出图表根或文件不存在返回 None。"""
    name = _safe_id(raw_id)
    if not name:
        return None
    base = root()
    for suffix in VIEW_SUFFIXES:
        target = (base / (name + suffix)).resolve()
        try:
            target.relative_to(base)
        except ValueError:
            continue
        if target.is_file():
            return target
    return None


def content_type(target):
    return CONTENT_TYPES.get(pathlib.PurePath(str(target)).suffix.lower(),
                             'application/octet-stream')


def items(limit=300):
    """清单：图表根下的图片（.svg 及常见位图），按修改时间倒序；不递归子目录。"""
    base = root()
    if not base.is_dir():
        return []
    rows = []
    for p in base.iterdir():
        if not p.is_file() or p.name.startswith('.'):
            continue
        if p.suffix.lower() not in VIEW_SUFFIXES:
            continue
        try:
            st = p.stat()
        except OSError:
            continue
        rows.append({'id': p.stem, 'name': p.name, 'size': st.st_size,
                     'mtimeTs': int(st.st_mtime),
                     'mtime': time.strftime('%Y-%m-%d %H:%M', time.localtime(st.st_mtime))})
    rows.sort(key=lambda r: r['mtimeTs'], reverse=True)
    return rows[:limit]



def list_location(device=''):
    """图库列表页（App 的「图表」插件）；device 有值就带上。"""
    page = '/h5/diagrams/index.html'
    return page + ('?' + urllib.parse.urlencode({'android_id': device}) if device else '')


def open_location(raw_id, device=''):
    """点链接后落到哪：直接落那张图（/api/v1/diagram/view），由浏览器原生渲染。

    以前是 302 进插件页再 iframe 套一层；2026-11-20 起图表就是一张 SVG 图片，
    点开由浏览器原生看图、手势放大，没有按钮也没有查看器底座。id 不合法返回空串，
    由调用方改开列表页。
    """
    name = _safe_id(raw_id)
    if not name:
        return ''
    query = {'id': name}
    if device:
        query['android_id'] = device
    return '/api/v1/diagram/view?' + urllib.parse.urlencode(query)


# 与 archify CLI 的 Types 同步：多一个少一个都在渲染前拒绝，不把 CLI 报错透给调用方
TYPES = ('architecture', 'workflow', 'sequence', 'dataflow', 'lifecycle', 'erd',
         'tree', 'class', 'timeline', 'waterfall', 'explainer')
RENDER_TIMEOUT = 180
EXPORT_TIMEOUT = 120


class RenderError(Exception):
    """渲染失败的统一出口：tools.py 翻成 ToolError，不把子进程细节抖出去。"""

    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def archify_bin():
    return pathlib.Path(config.SKILL_ROOT) / 'archify' / 'bin' / 'archify.mjs'


def _clean_slug(raw):
    """标题转文件名：只留 ASCII 安全字符；没剩东西就用时间戳，不报错。"""
    s = re.sub(r'[^A-Za-z0-9._-]+', '-', str(raw or '')).strip('-._')[:64]
    if not s or not s[0].isalnum():
        return 'diagram-' + time.strftime('%Y%m%d-%H%M%S')
    return s


def _with_locale(candidate):
    """默认中文界面：只补 meta.locale，不动调用方传进来的对象。"""
    data = json.loads(json.dumps(candidate, ensure_ascii=False))
    meta = data.get('meta')
    if not isinstance(meta, dict):
        meta = {}
        data['meta'] = meta
    if not str(meta.get('locale') or '').strip():
        meta['locale'] = 'zh-CN'
    return data


def _export_svg(source, target):
    """archify HTML → 独立 SVG：调 Core/scripts/diagram-svg-export.mjs（无头 Chromium 点它自己的导出）。"""
    script = pathlib.Path(__file__).resolve().parent.parent / 'scripts' / 'diagram-svg-export.mjs'
    if not script.is_file():
        raise RenderError('DRAW_ENGINE_MISSING', 'SVG 导出器不在位', 503)
    work = pathlib.Path(config.AI_ROOT) / '.tmp'
    try:
        proc = subprocess.run(
            [config.NODE_BIN, str(script), str(source), str(target), 'light'],
            capture_output=True, text=True, timeout=EXPORT_TIMEOUT, cwd=str(work))
    except subprocess.TimeoutExpired:
        raise RenderError('DRAW_TIMEOUT', f'导出 SVG 超过 {EXPORT_TIMEOUT}s，已放弃', 504)
    if not target.is_file() or not target.stat().st_size:
        detail = ((proc.stdout or '') + (proc.stderr or '')).strip()[-400:]
        raise RenderError('DRAW_FAILED', '导出 SVG 失败' + (f'：{detail}' if detail else ''), 502)


_SVG_TAG = re.compile(r'<svg\b[^>]*>')
_STYLE_ATTR = re.compile(r'\sstyle="([^"]*)"')
_SIZE_PROPS = re.compile(r'(?:^|;)\s*(?:width|height|min-width|min-height)\s*:[^;]*')


def _staticize_svg(target):
    """把导出的 SVG 收成一张「图」：按屏宽铺开、保持比例、去掉入场动画。

    archify 导出的是查看器里的最终态，但根上的 data-animation 会让支持的浏览器
    再跑一遍描边动画；有些看图器不跑 CSS 动画，可能停在透明初态。这里删掉动画钩子，
    只留静态结果。

    尺寸用「固有宽高 + CSS width:100%;height:100%」：宽高属性给不看 CSS 的看图器
    当内在尺寸，CSS 让根 svg 铺满视口，再由 preserveAspectRatio（默认 xMidYMid meet）
    把图心居中；只写 width 会让根元素高度退回 100% 视口、图贴顶。
    """
    text = target.read_text(encoding='utf-8')
    m = _SVG_TAG.search(text)
    if not m:
        return
    tag = m.group(0)

    style_m = _STYLE_ATTR.search(tag)
    css = style_m.group(1) if style_m else ''
    intrinsic_w = _px(css, 'width') or _attr_px(tag, 'width') or _viewbox_side(tag, 0)
    intrinsic_h = _px(css, 'height') or _attr_px(tag, 'height') or _viewbox_side(tag, 1)

    base = _SIZE_PROPS.sub('', css).strip().strip(';').strip()
    style = (base + '; ' if base else '') + 'width: 100%; height: 100%'
    if intrinsic_w and intrinsic_h:
        tag = re.sub(r'\swidth="[^"]*"', f' width="{intrinsic_w}"', tag, count=1)
        tag = re.sub(r'\sheight="[^"]*"', f' height="{intrinsic_h}"', tag, count=1)
        if ' height="' not in tag:
            tag = tag.replace(' xmlns=', f' height="{intrinsic_h}" xmlns=', 1)
        if ' width="' not in tag:
            tag = tag.replace(' xmlns=', f' width="{intrinsic_w}" xmlns=', 1)
    tag = _STYLE_ATTR.sub(lambda mm: '', tag, count=1)
    tag = tag.replace(' xmlns=', f' style="{style}" xmlns=', 1)
    tag = re.sub(r'\sdata-animation="[^"]*"', '', tag, count=1)

    text = text.replace(m.group(0), tag, 1)
    # 逐个节点上的入场动画标记也一起去掉（只影响动画，不影响静态几何）
    text = re.sub(r'\sdata-animate="[^"]*"', '', text)
    target.write_text(text, encoding='utf-8')


def _px(css, prop):
    m = re.search(r'(?:^|;)\s*' + prop + r'\s*:\s*([\d.]+)px', css or '')
    return m.group(1) if m else ''


def _attr_px(tag, prop):
    m = re.search(r'\s' + prop + r'="([\d.]+)(?:px)?"', tag)
    return m.group(1) if m else ''


def _viewbox_side(tag, index):
    m = re.search(r'\sviewBox="[^"]*"', tag)
    if not m:
        return ''
    parts = re.findall(r'-?[\d.]+', m.group(0))
    try:
        return parts[index + 2]
    except IndexError:
        return ''


def render(diagram_type, candidate, slug='', quality='standard'):
    """candidate JSON → 一张 SVG 图片，落 DIAGRAM_ROOT，返回 id 与深链。

    archify 先产出完整 HTML（留在隐藏的 `.src/` 里当源与交付回执），再让浏览器按
    它自己的「导出 SVG」走一遍，落成 `<id>.svg`。对外只有这张图，没有工具栏、
    没有查看器底座；浏览器打开就是原生看图，手势放大。
    """
    dtype = str(diagram_type or '').strip()
    if dtype not in TYPES:
        raise RenderError('DRAW_UNSUPPORTED_TYPE',
                          f'不支持的图类型：{dtype or "（空）"}；可选：{"、".join(TYPES)}')
    if not isinstance(candidate, dict) or not candidate:
        raise RenderError('DRAW_BAD_CANDIDATE', 'candidate 必须是 archify 的 JSON 对象')
    binary = archify_bin()
    if not binary.is_file():
        raise RenderError('DRAW_ENGINE_MISSING', '技能库里的 archify 渲染器不在位', 503)
    if not pathlib.Path(config.NODE_BIN).is_file():
        raise RenderError('DRAW_ENGINE_MISSING', '守护的 Node 运行时不在位', 503)

    ident = _clean_slug(slug)
    out_dir = root()
    out_dir.mkdir(parents=True, exist_ok=True)
    src_dir = source_dir()
    src_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f'{ident}.svg'
    html = src_dir / f'{ident}.html'
    tmp_dir = pathlib.Path(config.AI_ROOT) / '.tmp'
    tmp_dir.mkdir(parents=True, exist_ok=True)
    src = tmp_dir / f'.diagram-{os.getpid()}-{int(time.time() * 1000)}.json'
    src.write_text(json.dumps(_with_locale(candidate), ensure_ascii=False), encoding='utf-8')
    try:
        proc = subprocess.run(
            [config.NODE_BIN, str(binary), 'finalize', dtype, str(src), str(html),
             '--quality', quality, '--json'],
            capture_output=True, text=True, timeout=RENDER_TIMEOUT, cwd=str(tmp_dir))
    except subprocess.TimeoutExpired:
        raise RenderError('DRAW_TIMEOUT', f'渲染超过 {RENDER_TIMEOUT}s，已放弃', 504)
    finally:
        try:
            src.unlink()
        except OSError:
            pass

    if not html.is_file():
        detail = ((proc.stderr or '') + (proc.stdout or '')).strip()[-600:]
        raise RenderError('DRAW_FAILED', '渲染器没产出 HTML' + (f'：{detail}' if detail else ''), 502)
    _export_svg(html, target)
    _staticize_svg(target)
    return {'id': ident, 'path': str(target), 'bytes': target.stat().st_size,
            'url': '/api/v1/diagram/open?id=' + urllib.parse.quote(ident)}



def missing_page():
    """插件没下载时的兜底页：一句话说清去哪儿拿。"""
    return ('<!DOCTYPE html><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<body style="margin:0;padding:40px 24px;font:15px/1.7 -apple-system,system-ui;'
            'background:#111;color:#e8eef4">'
            '<h1 style="font-size:17px;margin:0 0 10px">预览插件还没下载</h1>'
            '<p style="color:#9fb0bd;margin:0">去浏览器 App 的「应用」栏找到「图表」，'
            '点下载后再打开这个链接。</p></body>')
