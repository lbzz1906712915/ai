"""图表库：archify 产物的渲染、落点、清单与定位。

渲染要起 Node（config.NODE_BIN + 技能库 archify CLI），只在这里做；
HTTP 形状一律由 api/diagrams.py（管理面）与 tools.py（工具面）负责。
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


def root() -> pathlib.Path:
    return pathlib.Path(config.DIAGRAM_ROOT).resolve()


def plugin_page() -> pathlib.Path:
    return (pathlib.Path(config.H5_ROOT) / 'diagrams' / 'index.html').resolve()


def _safe_id(raw):
    """id → 文件名主干；带分隔符、..、非法字符一律当没有。"""
    name = str(raw or '').strip()
    if name.endswith('.html'):
        name = name[:-5]
    if not ID_RE.match(name) or '..' in name:
        return ''
    return name


def file_for(raw_id):
    """id → 绝对路径；越出图表根或文件不存在返回 None。"""
    name = _safe_id(raw_id)
    if not name:
        return None
    base = root()
    target = (base / (name + '.html')).resolve()
    try:
        target.relative_to(base)
    except ValueError:
        return None
    return target if target.is_file() else None


def items(limit=300):
    """清单：图表根下的 .html，按修改时间倒序；不递归子目录。"""
    base = root()
    if not base.is_dir():
        return []
    rows = []
    for p in base.glob('*.html'):
        if not p.is_file() or p.name.startswith('.'):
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


def open_location(raw_id, device=''):
    """点链接后落到哪：插件页 + open 参数；device 有值就一起带上。

    插件页自己认 ?open=<id>，不带就显示图库列表。返回相对路径，由调用方补 scheme/host。
    """
    name = _safe_id(raw_id)
    query = {'open': name} if name else {}
    if device:
        query['android_id'] = device
    page = '/h5/diagrams/index.html'
    return page + ('?' + urllib.parse.urlencode(query) if query else '')


# 与 archify CLI 的 Types 同步：多一个少一个都在渲染前拒绝，不把 CLI 报错透给调用方
TYPES = ('architecture', 'workflow', 'sequence', 'dataflow', 'lifecycle', 'erd',
         'tree', 'class', 'timeline', 'waterfall', 'explainer')
RENDER_TIMEOUT = 180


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


# 手机上是「应用外壳」布局：整页不滚动，顶栏/底栏钉在视口，只有图表区横向拖动。
# archify 原生把 .diagram-nav 绝对定位在横向滚动容器里，并靠 translateX(scrollLeft)
# 做补偿；一旦再叠加 fixed 就会反向漂移，所以这里把补偿关掉、直接固定。
_CHROME_FIX = """<style id="guard-viewer-chrome-fix">
/* 竖屏按宽度、横屏矮屏也走同一套外壳（手机横过来也是整屏看图） */
@media (max-width: 720px), (max-height: 560px) {
  /* 应用外壳：整页不滚，画布铺满屏幕，顶栏/底栏固定 */
  html, body { height: 100% !important; overflow: hidden !important;
               -webkit-text-size-adjust: 100%; text-size-adjust: 100%; }
  body {
    display: flex !important; flex-direction: column !important;
    padding: 0 !important; margin: 0 !important;
    overscroll-behavior: none;
  }
  /* 顶栏：固定高度、固定字号，放不下时自己横向滚 */
  .toolbar {
    position: fixed !important;
    top: env(safe-area-inset-top) !important; left: 0 !important;
    right: 0 !important; bottom: auto !important;
    width: auto !important; max-width: none !important; height: 3rem;
    margin: 0 !important; padding: 0 .5rem !important;
    justify-content: flex-start !important; flex-wrap: nowrap !important;
    overflow-x: auto; overflow-y: hidden; scrollbar-width: none;
    background: var(--bg);
    border-bottom: 1px solid var(--panel-border);
    z-index: 300;
  }
  .toolbar::-webkit-scrollbar { display: none; }
  .toolbar > *, .toolbar-group > * { flex: 0 0 auto; }
  .toolbar-group button { padding-inline: .5rem; }
  .toolbar #btn-theme { width: 3rem; }
  .toolbar .preset-menu, .toolbar .export-menu {
    max-height: calc(100dvh - 5rem); overflow-y: auto;
  }

  /* 画布：标题整块删掉，空间全部给图形 */
  .container {
    flex: 1 1 auto; min-height: 0; width: 100% !important; max-width: none !important;
    display: flex !important; flex-direction: column !important;
    gap: 0; margin: 0 !important;
    padding: calc(3rem + env(safe-area-inset-top)) 0
             calc(3rem + env(safe-area-inset-bottom)) !important;
  }
  .header { display: none !important; }
  /* 画布铺满整屏：去掉卡片边框，图形按屏幕宽度等比缩放 */
  .diagram-container,
  .diagram-container[data-wide-diagram="true"] {
    flex: 1 1 auto; min-height: 0; width: 100% !important; max-width: none !important;
    display: flex; flex-direction: column; align-items: safe center;
    margin: 0 !important; padding: 0 !important;
    border: 0 !important; border-radius: 0 !important;
    background: var(--bg);
    overflow-x: auto !important; overflow-y: hidden !important;
    -webkit-overflow-scrolling: touch; overscroll-behavior-x: contain;
    touch-action: pan-x;
  }
  /* 图形按可用高度等比铺满，宽度不够就横向拖 */
  .diagram-container > svg,
  .diagram-container[data-wide-diagram="true"] > svg {
    flex: 0 0 auto; height: 100% !important; width: auto !important;
    min-width: 0 !important; max-width: none !important;
  }

  /* 底栏：整条固定，高/字号不随缩放变，宽度自适应屏幕 */
  .diagram-nav {
    position: fixed !important;
    left: 0 !important; right: 0 !important;
    top: auto !important; bottom: 0 !important;
    width: auto !important; max-width: none !important;
    height: calc(3rem + env(safe-area-inset-bottom));
    padding: .25rem .75rem env(safe-area-inset-bottom) !important;
    display: flex; align-items: center; justify-content: flex-start;
    gap: .25rem; overflow: hidden; scrollbar-width: none;
    border: 0 !important; border-top: 1px solid var(--panel-border) !important;
    border-radius: 0 !important; background: var(--panel);
    transform: none !important; translate: none !important;
    z-index: 250 !important;
  }
  /* 底栏分两段：左边功能钮一条可横拖的窄带，右边缩放组钉死。
     这样“地图”钮缩放到可平移后才冒出来，也只会挤到左带里，
     缩放组永远不挪位、不会被顶出屏幕。 */
  .guard-nav-features {
    flex: 1 1 auto; min-width: 0;
    display: flex; align-items: center; gap: .25rem;
    overflow-x: auto; overflow-y: hidden; scrollbar-width: none;
    overscroll-behavior-x: contain;
  }
  .guard-nav-features::-webkit-scrollbar { display: none; }
  .guard-nav-zoom {
    flex: 0 0 auto; display: flex; align-items: center;
    gap: .25rem; margin-left: .25rem;
  }
  .diagram-nav button {
    flex: 0 0 auto; white-space: nowrap;
    height: 2.5rem !important; min-width: 2.5rem !important; font-size: 12px !important;
  }
  .diagram-nav [data-view="reset"] { min-width: 3.2rem !important; }
  .diagram-nav #btn-route-probe, .diagram-nav #btn-semantic-lens {
    padding-inline: .35rem !important; gap: .25rem !important;
  }
}
@media (max-width: 380px) {
  /* 窄屏收紧间距，底栏一行放得下、自己不横向滚 */
  .diagram-nav { padding-inline: .4rem !important; gap: .125rem !important; }
  .diagram-nav button { min-width: 2.25rem !important; }
  .diagram-nav [data-view="reset"] { min-width: 3rem !important; }
}
</style>
<script>
/* 底栏分段（幂等）：功能钮进左带，缩放组钉右端。DOM 结构变了也不影响按钮自己的监听。 */
(function () {
  function wrapNav() {
    var nav = document.querySelector('.diagram-nav');
    if (!nav || nav.querySelector('.guard-nav-features')) return;
    var features = document.createElement('div');
    features.className = 'guard-nav-features';
    var zoom = document.createElement('div');
    zoom.className = 'guard-nav-zoom';
    Array.prototype.slice.call(nav.children).forEach(function (node) {
      var isZoom = node.hasAttribute && node.hasAttribute('data-view');
      (isZoom ? zoom : features).appendChild(node);
    });
    nav.appendChild(features);
    nav.appendChild(zoom);
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', wrapNav);
  } else {
    wrapNav();
  }
})();
</script>
"""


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


_VIEWPORT = ('<meta name="viewport" content="width=device-width, initial-scale=1, '
             'maximum-scale=1, user-scalable=no, viewport-fit=cover">')


def _fix_chrome(target):
    """给生成的 HTML 补一段样式；重复渲染幂等，不叠加多份。

    手机上是整屏外壳，页面本身禁止捏合缩放，否则顶栏/底栏会跟着一起放大缩小；
    要看细节用底栏的 +/- 缩放图表。
    """
    try:
        text = target.read_text(encoding='utf-8')
    except OSError:
        return
    if 'guard-viewer-chrome-fix' in text or '</head>' not in text:
        return
    text = re.sub(r'<meta\s+name="viewport"[^>]*>', _VIEWPORT, text, count=1)
    if 'user-scalable=no' not in text:
        text = text.replace('</head>', _VIEWPORT + '</head>', 1)
    target.write_text(text.replace('</head>', _CHROME_FIX + '</head>', 1), encoding='utf-8')


def render(diagram_type, candidate, slug='', quality='standard'):
    """candidate JSON → 独立 HTML，落 DIAGRAM_ROOT，返回 id 与深链。

    只管渲染这一件事：校验类型、写临时 JSON、用守护的 Node 起 archify、
    检查产物真的落盘。布局质量由 archify 自己的 validate/deliver/check 保证。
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
    target = out_dir / f'{ident}.html'
    tmp_dir = pathlib.Path(config.AI_ROOT) / '.tmp'
    tmp_dir.mkdir(parents=True, exist_ok=True)
    src = tmp_dir / f'.diagram-{os.getpid()}-{int(time.time() * 1000)}.json'
    src.write_text(json.dumps(_with_locale(candidate), ensure_ascii=False), encoding='utf-8')
    try:
        proc = subprocess.run(
            [config.NODE_BIN, str(binary), 'finalize', dtype, str(src), str(target),
             '--quality', quality, '--json'],
            capture_output=True, text=True, timeout=RENDER_TIMEOUT, cwd=str(tmp_dir))
    except subprocess.TimeoutExpired:
        raise RenderError('DRAW_TIMEOUT', f'渲染超过 {RENDER_TIMEOUT}s，已放弃', 504)
    finally:
        try:
            src.unlink()
        except OSError:
            pass

    if not target.is_file():
        detail = ((proc.stderr or '') + (proc.stdout or '')).strip()[-600:]
        raise RenderError('DRAW_FAILED', '渲染器没产出 HTML' + (f'：{detail}' if detail else ''), 502)
    _fix_chrome(target)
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
