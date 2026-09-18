"""函数绘图渲染器：公式 → PNG 字节。

替代前端浏览器里的 function-plot（D3 SVG 只能在页面内画，不能作为接口返回图片）。
服务端用 matplotlib（Agg 后端，无窗口依赖）出图，表达式语法与前端保持兼容：
x^2、sin(x)、pi/e、多函数用 ; 分隔，并额外支持隐式乘法（2x、3sin(x)）与
常见别名写法（ln、lg、arcsin）。

安全边界：绝不 eval 用户字符串原文。先词法归一化，再 ast.parse 成 AST，
逐节点白名单校验（只允许数字、变量 x、常量、四则/幂、白名单函数调用），
通过后在受限 numpy 命名空间里向量求值。

依赖纪律：numpy / matplotlib 全部懒加载。后端启动路径（pycore.handler 导入本模块）
不得因为绘图库缺失而失败，缺失时由接口返回可读的 503。
"""
import ast
import base64
import hashlib
import io
import math
import os
import re
import threading
from collections import OrderedDict

from . import config

# ---- 语法白名单 ----

CONSTANTS = {'pi': math.pi, 'e': math.e, 'tau': 2 * math.pi}

# 名称 -> (numpy 属性名, 参数个数)。log 取自然对数（与 JS Math.log 一致，
# 也和前端 function-plot 行为相同），lg 才是常用对数。
FUNC_SPECS = {
    'sin': ('sin', 1), 'cos': ('cos', 1), 'tan': ('tan', 1),
    'asin': ('arcsin', 1), 'acos': ('arccos', 1), 'atan': ('arctan', 1),
    'arcsin': ('arcsin', 1), 'arccos': ('arccos', 1), 'arctan': ('arctan', 1),
    'sinh': ('sinh', 1), 'cosh': ('cosh', 1), 'tanh': ('tanh', 1),
    'sqrt': ('sqrt', 1), 'cbrt': ('cbrt', 1), 'abs': ('absolute', 1),
    'exp': ('exp', 1), 'log': ('log', 1), 'ln': ('log', 1),
    'lg': ('log10', 1), 'log2': ('log2', 1), 'log10': ('log10', 1),
    'floor': ('floor', 1), 'ceil': ('ceil', 1), 'round': ('around', 1),
    'sign': ('sign', 1), 'maximum': ('maximum', 2), 'minimum': ('minimum', 2),
    'pow': ('power', 2), 'atan2': ('arctan2', 2), 'mod': ('mod', 2),
}

# 允许的运算符节点类型（求值时由 Python 原生运算符落到 numpy 上）。
ALLOWED_BIN_OPS = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow)

MAX_EXPRESSION_CHARS = 400
MAX_CURVES = 6
DEFAULT_X_RANGE = (-5.0, 5.0)
DEFAULT_SIZE = (900, 600)
MAX_SIZE = (2000, 1400)
MAX_SAMPLES = 4000
PALETTE = ['#5b8cff', '#16a394', '#e07939', '#a26be0', '#d45179', '#7c869c']
ALIAS_RE = re.compile(r'\b(ln|lg|arcsin|arccos|arctan)\b')

_TOKEN_RE = re.compile(r"""
    (?P<num>\d+\.\d+|\.\d+|\d+)
  | (?P<name>[A-Za-z_][A-Za-z_0-9]*)
  | (?P<op>\*\*|[+\-*/^%])
  | (?P<lp>\()
  | (?P<rp>\))
  | (?P<comma>,)
  | (?P<ws>\s+)
""", re.VERBOSE)


class PlotError(Exception):
    """绘图失败：由 PlotMixin 转成 {ok:false, error_code, message} 响应。"""

    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


# ---- 懒加载的重依赖 ----

_NUMPY = None
_MPL = None
_IMPORT_LOCK = threading.Lock()


def _np():
    global _NUMPY
    if _NUMPY is None:
        with _IMPORT_LOCK:
            if _NUMPY is None:
                try:
                    import numpy
                except ImportError as exc:
                    raise PlotError('PLOT_UNAVAILABLE', f'服务端缺少 numpy：{exc}', 503)
                _NUMPY = numpy
    return _NUMPY


def _mpl():
    """matplotlib 懒加载 + Agg 后端。字体缓存目录落在 runtime/cache 下。"""
    global _MPL
    if _MPL is None:
        with _IMPORT_LOCK:
            if _MPL is None:
                os.environ.setdefault('MPLCONFIGDIR', str(config.RUNTIME_DIR / 'cache' / 'mpl'))
                try:
                    import matplotlib
                    matplotlib.use('Agg', force=True)
                    from matplotlib import pyplot
                except ImportError as exc:
                    raise PlotError('PLOT_UNAVAILABLE', f'服务端缺少 matplotlib：{exc}', 503)
                _MPL = (matplotlib, pyplot)
    return _MPL


def availability():
    """绘图依赖（numpy/matplotlib）是否可导入；不做实际渲染。

    注意：/health 不探测绘图（健康检查只反映进程可用性），
    本函数目前只有 tests/test_plot.py 在渲染用例前用它决定跳过与否。
    """
    import importlib.util
    try:
        return bool(importlib.util.find_spec('matplotlib') and importlib.util.find_spec('numpy'))
    except Exception:  # noqa: BLE001 — 探测失败一律视为不可用
        return False


def _funcs():
    np = _np()
    return {name: getattr(np, attr) for name, (attr, _arity) in FUNC_SPECS.items()}


# ---- 词法归一化：^ 转幂、隐式乘法、名称小写 ----

def _tokenize(text):
    pos, out = 0, []
    while pos < len(text):
        match = _TOKEN_RE.match(text, pos)
        if not match:
            raise PlotError('INVALID_FORMULA',
                            f'公式含不支持的字符：{text[pos]!r}（位置 {pos}）')
        pos = match.end()
        if match.lastgroup == 'ws':
            continue
        out.append((match.lastgroup, match.group()))
    return out


def _normalize(text):
    """用户写法 -> (Python 代码, 展示文本)。"""
    tokens = _tokenize(text)
    if not tokens:
        raise PlotError('EMPTY_FORMULA', '公式为空')
    pieces, prev = [], None
    for kind, value in tokens:
        if kind == 'name':
            value = value.lower()
        elif kind == 'op' and value == '^':
            value = '**'
        # 隐式乘法：前一个 token 收尾一个值、后一个开启一个值时补 *；
        # 函数名紧跟 ( 属调用，不补。
        if prev is not None:
            ends_value = prev[0] in ('num', 'name', 'rp')
            starts_value = kind in ('num', 'name', 'lp')
            is_call = prev[0] == 'name' and prev[1] in FUNC_SPECS and kind == 'lp'
            if ends_value and starts_value and not is_call:
                pieces.append('*')
        pieces.append(value)
        prev = (kind, value)
    code = ''.join(pieces)
    if not re.search(r'\bx\b', code):
        raise PlotError('NO_VARIABLE', '公式里必须出现变量 x')
    return code, re.sub(r'\s+', ' ', text).strip()


# ---- AST 白名单校验 ----

def _validate(node):
    if isinstance(node, ast.Expression):
        _validate(node.body)
        return
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise PlotError('INVALID_FORMULA', '只允许数字常量')
        return
    if isinstance(node, ast.Name):
        name = node.id.lower()
        if name != 'x' and name not in CONSTANTS and name not in FUNC_SPECS:
            raise PlotError('UNKNOWN_SYMBOL', f'不支持的符号：{node.id}')
        return
    if isinstance(node, ast.BinOp):
        if not isinstance(node.op, ALLOWED_BIN_OPS):
            raise PlotError('INVALID_FORMULA', '不支持的运算符')
        _validate(node.left)
        _validate(node.right)
        return
    if isinstance(node, ast.UnaryOp):
        if not isinstance(node.op, (ast.UAdd, ast.USub)):
            raise PlotError('INVALID_FORMULA', '一元运算只允许正负号')
        _validate(node.operand)
        return
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.keywords:
            raise PlotError('INVALID_FORMULA', '函数调用形式不支持')
        entry = FUNC_SPECS.get(node.func.id.lower())
        if entry is None:
            raise PlotError('UNKNOWN_FUNCTION', f'不支持的函数：{node.func.id}')
        if len(node.args) != entry[1]:
            raise PlotError('WRONG_ARITY', f'{node.func.id} 需要 {entry[1]} 个参数')
        for arg in node.args:
            _validate(arg)
        return
    if isinstance(node, ast.Load):
        return
    raise PlotError('INVALID_FORMULA', f'不支持的表达式结构：{type(node).__name__}')


def compile_formula(text):
    """公式字符串 -> (可执行 code 对象, 展示文本)。纯 Python，不碰绘图依赖。"""
    if len(text) > MAX_EXPRESSION_CHARS:
        raise PlotError('FORMULA_TOO_LONG', f'公式超过 {MAX_EXPRESSION_CHARS} 字符')
    code, display = _normalize(text)
    try:
        tree = ast.parse(code, mode='eval')
    except SyntaxError as exc:
        raise PlotError('INVALID_FORMULA', f'公式语法错误：{exc.msg}')
    _validate(tree)
    return compile(tree, '<formula>', 'eval'), display


def _eval_tree(compiled, xs):
    np = _np()
    env = dict(CONSTANTS)
    env.update(_funcs())
    env['x'] = xs
    with np.errstate(all='ignore'):
        value = eval(compiled, {'__builtins__': {}}, env)  # noqa: S307 — AST 已过白名单校验
    arr = np.asarray(value, dtype=float)
    if arr.ndim == 0:
        arr = np.full(xs.shape, float(arr))
    return arr


# ---- 取值范围与断点 ----

def _y_window(values, log_y):
    """稳健纵轴窗口：1~99 分位，避免 tan/1/x 的尖峰把曲线压成直线。"""
    np = _np()
    finite = values[np.isfinite(values)]
    if finite.size == 0:
        return None
    if finite.size > 8:
        lo, hi = (float(v) for v in np.percentile(finite, [1, 99]))
    else:
        lo, hi = float(finite.min()), float(finite.max())
    if log_y:
        positive = finite[finite > 0]
        if positive.size == 0:
            return None
        lo, hi = float(positive.min()), float(positive.max())
        # 对数轴用乘性留白，减出来的负下界在 log 轴上没有意义。
        if hi <= lo:
            hi = lo * 10 or 10.0
        return lo / 1.6, hi * 1.6
    if hi <= lo:
        span = max(abs(hi), 1.0)
        lo, hi = lo - span, hi + span
    pad = (hi - lo) * 0.08
    return lo - pad, hi + pad


def _split_breaks(values, window):
    """跨间断点置 NaN（tan、1/x），避免连出竖直假线。"""
    np = _np()
    out = np.asarray(values, dtype=float).copy()
    out[~np.isfinite(out)] = np.nan
    span = window[1] - window[0]
    if span > 0:
        jumps = np.where(np.abs(np.diff(out)) > span * 1.5)[0]
        out[jumps] = np.nan
    return out


def _xticks(x_min, x_max):
    step = max((x_max - x_min) / 10.0, 1e-9)
    magnitude = 10 ** math.floor(math.log10(step))
    for candidate in (1, 2, 2.5, 5, 10):
        if step <= candidate * magnitude:
            step = candidate * magnitude
            break
    ticks, value = [], math.ceil(x_min / step) * step
    while value <= x_max + step * 1e-6 and len(ticks) < 40:
        ticks.append(round(value, 10))
        value += step
    return ticks


def _fmt(value):
    if abs(value) < 1e-10:
        return '0'
    if abs(value) >= 1e4 or abs(value) < 1e-3:
        return f'{value:.1e}'
    text = f'{value:.4f}'.rstrip('0').rstrip('.')
    return text or '0'


# ---- 出图 ----

_RENDER_LOCK = threading.Lock()

THEME_DARK = {'figure': '#1f2430', 'axes': '#262c3a', 'text': '#e6e9f0',
              'grid': '#3a415a', 'axis': '#8d97ad'}
THEME_LIGHT = {'figure': '#ffffff', 'axes': '#fbfcfe', 'text': '#22262e',
               'grid': '#e3e8f0', 'axis': '#8a93a6'}


def _draw(plotted, x_min, x_max, window, options, colors):
    """画一张图并返回 PNG 字节（不落盘：出图是一次性视图，不留运行时垃圾）。"""
    matplotlib, pyplot = _mpl()
    width, height = options['width'], options['height']
    with _RENDER_LOCK:
        matplotlib.rcParams['font.sans-serif'] = ['Arial Unicode MS', 'Hiragino Sans GB',
                                                 'STHeiti', 'Songti SC', 'DejaVu Sans']
        matplotlib.rcParams['axes.unicode_minus'] = False
        fig, ax = pyplot.subplots(figsize=(width / 200.0, height / 200.0), dpi=200)
        fig.patch.set_facecolor(colors['figure'])
        ax.set_facecolor(colors['axes'])
        for index, (display, values, xs) in enumerate(plotted):
            ax.plot(xs, values, color=PALETTE[index % len(PALETTE)], linewidth=2.0,
                    label=f'y = {display}', solid_capstyle='round')
        ax.set_xlim(x_min, x_max)
        if options['log_y']:
            ax.set_yscale('log')
            ax.set_ylim(max(window[0], 1e-12), window[1])
        else:
            ax.set_ylim(window[0], window[1])
        ax.set_xticks(_xticks(x_min, x_max))
        ax.tick_params(colors=colors['text'], labelsize=9)
        ax.set_xlabel('x', color=colors['text'], fontsize=11)
        ax.set_ylabel('y', color=colors['text'], fontsize=11)
        ax.grid(options['grid'], color=colors['grid'], linewidth=0.8)
        ax.set_axisbelow(True)
        # 区间含 0 时坐标轴过原点，否则退回边框，保证刻度可读。
        for spine, inside in (('left', x_min < 0 < x_max), ('bottom', window[0] < 0 < window[1])):
            ax.spines[spine].set_color(colors['axis'])
            if inside:
                ax.spines[spine].set_position(('data', 0))
        ax.spines['top'].set_visible(False)
        ax.spines['right'].set_visible(False)
        if options['title']:
            ax.set_title(options['title'], color=colors['text'], fontsize=13, pad=10)
        ax.legend(loc='upper left', frameon=False, fontsize=10, labelcolor=colors['text'])
        fig.tight_layout(pad=1.4)
        buffer = io.BytesIO()
        fig.savefig(buffer, format='png', facecolor=fig.get_facecolor())
        pyplot.close(fig)
    return buffer.getvalue()


# ---- 渲染结果缓存（进程内 LRU）----
# 前端反复请求同一公式（答题页/工具页来回切），旧行为每次都全量重画。
# 只存内存，不落盘：runtime/cache/mpl 是 matplotlib 的字体缓存目录，与图像无关。
# 命中直接返回，不进 _RENDER_LOCK；键含全部影响成图的输入（含求值窗口，随输入派生）。
PLOT_CACHE_MAX_ITEMS = 64
PLOT_CACHE_MAX_BYTES = 16 * 1024 * 1024
_plot_cache = OrderedDict()  # key -> (approx_bytes, payload, warnings)
_plot_cache_bytes = 0
_plot_cache_lock = threading.Lock()


def _plot_cache_key(curves, x_min, x_max, options, theme_name):
    material = repr((tuple(curves), x_min, x_max, tuple(sorted(options.items())), theme_name))
    return hashlib.sha256(material.encode('utf-8')).hexdigest()


def _plot_cache_get(key):
    with _plot_cache_lock:
        hit = _plot_cache.get(key)
        if hit is None:
            return None
        _plot_cache.move_to_end(key)
        _size, payload, warnings = hit
        # 返回浅拷贝：PlotMixin 会把 warnings 写回 payload，禁止污染缓存本体。
        return dict(payload), list(warnings)


def _plot_cache_put(key, payload, warnings):
    global _plot_cache_bytes
    # 近似字节数取 dataUrl（base64 后最大件）+ 原始 PNG 字节两段，覆盖真实占用。
    size = len(payload['image']['dataUrl']) + payload['image']['bytes']
    with _plot_cache_lock:
        old = _plot_cache.pop(key, None)
        if old is not None:
            _plot_cache_bytes -= old[0]
        _plot_cache[key] = (size, payload, list(warnings))
        _plot_cache_bytes += size
        while _plot_cache and (len(_plot_cache) > PLOT_CACHE_MAX_ITEMS
                               or _plot_cache_bytes > PLOT_CACHE_MAX_BYTES):
            _k, (evicted, _p, _w) = _plot_cache.popitem(last=False)
            _plot_cache_bytes -= evicted


# ---- 参数解析（查询串都是字符串） ----

def _float(params, key, fallback):
    raw = params.get(key)
    if raw is None or raw == '':
        return float(fallback)
    try:
        return float(raw)
    except (TypeError, ValueError):
        raise PlotError('INVALID_NUMBER', f'{key} 必须是数字')


def _int(params, key, fallback, low, high):
    raw = params.get(key)
    if raw is None or raw == '':
        return int(fallback)
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise PlotError('INVALID_NUMBER', f'{key} 必须是整数')
    return max(low, min(high, value))


def _bool(params, key, fallback=False):
    raw = params.get(key)
    if raw is None or raw == '':
        return fallback
    if str(raw).strip().lower() in ('1', 'true', 'yes', 'on'):
        return True
    if str(raw).strip().lower() in ('0', 'false', 'no', 'off'):
        return False
    raise PlotError('INVALID_BOOLEAN', f'{key} 只能是 true/false')


def _curves(params):
    """公式集合：formula 可重复传，也可用 ; 分隔在一个值里给多条。"""
    raw = params.get('formula') or []
    if isinstance(raw, str):
        raw = [raw]
    curves = [part.strip() for value in raw for part in str(value).split(';') if part.strip()]
    if not curves:
        raise PlotError('EMPTY_FORMULA', 'formula 不能为空')
    if len(curves) > MAX_CURVES:
        raise PlotError('TOO_MANY_CURVES', f'最多同时绘制 {MAX_CURVES} 条曲线')
    return curves


def render(params):
    """按查询参数渲染函数图，返回 (payload, warnings)；payload 可直接作为响应体字段。

    params 用 urllib.parse.parse_qs 的形态（每个键是列表），这里统一取首个值。
    """
    single = {key: (value[0] if isinstance(value, list) and value else value)
              for key, value in params.items()}
    curves = _curves(params)

    x_min = _float(single, 'x_min', DEFAULT_X_RANGE[0])
    x_max = _float(single, 'x_max', DEFAULT_X_RANGE[1])
    if not (math.isfinite(x_min) and math.isfinite(x_max)) or x_max <= x_min:
        raise PlotError('INVALID_RANGE', '需要 x_max > x_min，且两者都是有限数')
    if x_max - x_min > 1e6:
        raise PlotError('INVALID_RANGE', 'x 区间跨度过大')

    title = single.get('title')
    if isinstance(title, str) and len(title) > 80:
        raise PlotError('TITLE_TOO_LONG', 'title 最长 80 字符')

    options = {'width': _int(single, 'width', DEFAULT_SIZE[0], 320, MAX_SIZE[0]),
               'height': _int(single, 'height', DEFAULT_SIZE[1], 240, MAX_SIZE[1]),
               'samples': _int(single, 'samples', 1200, 200, MAX_SAMPLES),
               'grid': _bool(single, 'grid', True),
               'log_y': _bool(single, 'log_y', False),
               'title': title.strip() if isinstance(title, str) and title.strip() else None}
    colors = THEME_DARK if str(single.get('theme') or '').lower() == 'dark' else THEME_LIGHT
    theme_name = 'dark' if colors is THEME_DARK else 'light'

    # 先查结果缓存：命中连 numpy 都不碰，也不进渲染锁。
    cache_key = _plot_cache_key(curves, x_min, x_max, options, theme_name)
    cached = _plot_cache_get(cache_key)
    if cached is not None:
        return cached

    np = _np()
    xs = np.linspace(x_min, x_max, options['samples'])
    warnings, series, window = [], [], None
    for raw_formula in curves:
        code, display = compile_formula(raw_formula)
        try:
            values = _eval_tree(code, xs)
        except ZeroDivisionError:
            raise PlotError('DIV_BY_ZERO', f'{raw_formula} 在给定区间内出现除零')
        except PlotError:
            raise
        except Exception as exc:  # noqa: BLE001 — 数值域问题统一转成可读提示
            raise PlotError('EVALUATION_FAILED', f'{raw_formula} 求值失败：{exc}')
        here = _y_window(values, options['log_y'])
        if here is None:
            raise PlotError('NO_REAL_VALUES', f'{raw_formula} 在 [{_fmt(x_min)}, {_fmt(x_max)}] 内无实数取值')
        window = here if window is None else (min(window[0], here[0]), max(window[1], here[1]))
        series.append((display, values))
        if ALIAS_RE.search(display.lower()):
            warnings.append(f'{display} 使用了别名写法，已按标准函数解析')

    plotted = [(display, _split_breaks(values, window), xs) for display, values in series]
    png = _draw(plotted, x_min, x_max, window, options, colors)

    payload = {
        'ok': True,
        'formula': curves[0] if len(curves) == 1 else '; '.join(curves),
        'formulas': [display for display, _, _ in plotted],
        'xRange': [x_min, x_max],
        'yRange': [round(window[0], 10), round(window[1], 10)],
        'samples': options['samples'],
        'curves': len(plotted),
        'theme': theme_name,
        'image': {'mediaType': 'image/png', 'bytes': len(png),
                  'width': options['width'], 'height': options['height'],
                  'dataUrl': 'data:image/png;base64,' + base64.b64encode(png).decode()},
    }
    # 存副本：调用方（PlotMixin）可能把 warnings 写进返回的 payload。
    _plot_cache_put(cache_key, dict(payload), warnings)
    return payload, warnings
