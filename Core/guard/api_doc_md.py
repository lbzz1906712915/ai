"""接口文档的静态正文：把每条接口渲染成 Markdown 落到 `assets/api-docs/`（2026-11-15 用户定）。

为什么单独一个模块：接口文档的内容必须能改文档就生效，不能改一次字段说明就重装 App。
所以正文由守护从两份 OpenAPI 规格（经 [api_spec] 摊平）生成静态 md，App 只负责渲染；
排版要改就改 App 里的通用文档组件，内容要改就改规格或直接改这些 md，两边互不牵连。

为什么不在 `Document/` 里（2026-11-15 用户定）：`Document/` 是规范类静态资源，接口文档是
从规格生成的产物，混在一起会让"文档"既指规范又指生成物。所以本模块写 `assets/api-docs/`。

边界：本模块只写 `assets/api-docs/` 这一个目录，别处不碰。会变的数据（热度、累计次数、
最近调用）**不写进文件**——写进去等于每次调用都重写磁盘，diff 全是噪音；这些由 App 拿
`/api/v1/api-docs` 的用量数据在文末拼一块，不占用静态文件。

六段书写顺序是用户定的硬口径：地址 → 入参 → 出参 → 示例 → 说明 → 调用情况。
前五段在这里，第六段（调用情况）由 App 用接口数据补，所以文件里没有它。
"""
import pathlib
import re
import time

from . import config

ROUTE_OPEN = '<!-- route: {method} {path} -->'
ROUTE_CLOSE = '<!-- /route -->'
_ROUTE_KEY = re.compile(r'^<!-- route: ([A-Z]+) (\S+) -->$')

# 接口地址不写死：App 端可以在设置里改基址，正文只放占位符，渲染时各自替换。
# 这样守护换域名/端口不用重写 md，AI资产 App 也不用重装。
BASE_TOKEN = '{{base}}'

_PLANE_LABEL = {'mgmt': '管理面', 'tools': '工具面（同 8888 监听，给 AI / MCP 用）'}


def folder() -> pathlib.Path:
    return pathlib.Path(config.API_DOC_ROOT)


def _one_line(text) -> str:
    return ' '.join(str(text or '').split())


def _cell(text) -> str:
    """markdown 表格单元格：竖线要转义，换行要压平。"""
    return _one_line(text).replace('|', '\\|')


def _table(header, rows, empty):
    if not rows:
        return [empty, '']
    out = ['| ' + ' | '.join(header) + ' |', '| ' + ' | '.join('---' for _ in header) + ' |']
    for row in rows:
        out.append('| ' + ' | '.join(_cell(c) for c in row) + ' |')
    out.append('')
    return out


def _param_rows(spec):
    rows = []
    for p in spec.get('params') or []:
        where = {'query': '查询串', 'path': '路径', 'header': '请求头'}.get(p.get('in'), p.get('in') or '')
        rows.append([f'`{p.get("name") or ""}`', where, p.get('type') or '', '是' if p.get('required') else '否',
                     p.get('desc') or ''])
    return rows


def _field_rows(fields):
    return [[f'`{f.get("name") or ""}`', f.get('type') or '', '是' if f.get('required') else '否',
             _one_line(f.get('desc')) or '—'] for f in fields or []]


def _route_md(module, item):
    """一条接口的正文：地址 / 入参 / 出参 / 示例 / 说明（调用情况由 App 补在文末）。"""
    method = str(item.get('method') or '').upper()
    path = str(item.get('path') or '')
    plane = item.get('plane') or 'mgmt'
    spec = item.get('spec') or {}
    base = (spec.get('baseUrl') or '').rstrip('/')
    # 标题行（METHOD + 路径 + 右侧调用频率）由 App 的文档组件渲染：频率会变，不能写进静态文件；
    # 组件那行还能就地带「复制」。正文从「调用地址」开始。
    lines = [ROUTE_OPEN.format(method=method, path=path), '']

    # ① 调用地址
    lines += ['### 调用地址', '']
    lines.append(f'`{method} {BASE_TOKEN}{path}`')
    lines.append('')

    # ② 入参：只留参数/字段表，不写「没有入参」这类叙述句（2026-11-16 用户定）
    lines += ['### 入参', '']
    params = _param_rows(spec)
    body = spec.get('body') or None
    if params:
        lines += ['**路径与查询参数**', '']
        lines += _table(['名称', '位置', '类型', '必填', '说明'], params, '没有参数。')
    if body:
        lines += [f'**请求体**（`{body.get("contentType") or "application/json"}`'
                  f'{"，必填" if body.get("required") else ""}）', '']
        lines += _table(['字段', '类型', '必填', '说明'], _field_rows(body.get('fields')), '没有字段表。')
        if body.get('example'):
            lines += ['```json', body['example'], '```', '']

    # ③ 出参：同上，只留字段表
    lines += ['### 出参', '']
    response = spec.get('response') or None
    if response and response.get('fields'):
        lines += _table(['字段', '类型', '必填', '说明'], _field_rows(response.get('fields')),
                        '没有字段表。')

    # ④ 调用示例
    lines += ['### 调用示例', '']
    if spec.get('example'):
        example = spec['example']
        if base and base in example:
            example = example.replace(base, BASE_TOKEN)
        lines += ['```bash', example, '```', '']
    else:
        lines += ['规格未登记示例。', '']

    # ⑤ 说明：规格的 description 是接口语义的唯一载体——口径、字段含义、边界、陷阱都写在这里。
    # 索引层那句话（规格 summary）只在 /help 与检索里用，不在这份正文里再说一遍。
    lines += ['### 说明', '']
    desc = (spec.get('description') or '').strip()
    if desc:
        lines += [desc, '']
    elif spec.get('summary'):
        lines += [f'**{_one_line(spec["summary"])}**', '']
    meta = []
    if spec.get('tags'):
        meta.append('标签：' + '、'.join(_one_line(t) for t in spec['tags']))
    meta.append(f'所属面：{_PLANE_LABEL.get(plane, plane)}　分组：{module}')
    lines += ['　'.join(meta), '']
    lines += [ROUTE_CLOSE, '']
    return lines


def _module_md(module, items):
    lines = [f'# {module}', '']
    for item in items:
        lines += _route_md(module, item)
    return '\n'.join(lines).rstrip() + '\n'


def _safe_name(module) -> str:
    name = re.sub(r'[\\/:*?"<>|]', '-', str(module)).strip()
    return (name or '其他') + '.md'


def _modules():
    """按功能模块把两面接口分组，并带上规格内容。

    分组、模块顺序与 spec 都来自 control.grouped_routes()——与 App 的 /api/v1/api-docs
    同一份实现，避免两边各算一套导致模块顺序或归类走岔。延迟导入，避免与 control 循环。
    """
    from . import control as _control

    return _control.grouped_routes(with_spec=True)


def sync():
    """把模块正文写进静态目录：内容没变不落盘，规格里消失的模块文件删掉。

    调用方只需在守护启动和 `GET /api/v1/api-docs/md` 时各跑一次，返回实际写入的文件名。
    """
    target = folder()
    target.mkdir(parents=True, exist_ok=True)
    written = []
    keep = set()
    for module, items in _modules():
        name = _safe_name(module)
        keep.add(name)
        path = target / name
        text = _module_md(module, items)
        try:
            if path.is_file() and path.read_text(encoding='utf-8') == text:
                continue
        except OSError:
            pass
        path.write_text(text, encoding='utf-8')
        written.append(name)
    for stale in target.glob('*.md'):
        if stale.name not in keep:
            try:
                stale.unlink()
            except OSError:
                pass
    return written


def module_names():
    """静态目录里现有模块（文件名去掉 .md，按名字排序）。"""
    return sorted(p.stem for p in folder().glob('*.md') if p.is_file())


def module_md(module):
    """整篇模块正文（App 切模块时一次取走，切接口不再请求）。"""
    path = folder() / _safe_name(module)
    if not path.is_file():
        return None
    return path.read_text(encoding='utf-8', errors='replace')


def split_routes(text):
    """把模块文件切成 {(方法, 路径): 正文}；没按块写的文件返回空表。"""
    blocks = {}
    method = path = None
    buf = []
    for line in text.splitlines():
        m = _ROUTE_KEY.match(line.strip())
        if m:
            method, path, buf = m.group(1), m.group(2), []
            continue
        if method and line.strip() == ROUTE_CLOSE:
            blocks[(method, path)] = '\n'.join(buf).strip() + '\n'
            method = path = None
            continue
        if method:
            buf.append(line)
    return blocks


def _find(method, path):
    marker = ROUTE_OPEN.format(method=method, path=path)
    for file in sorted(folder().glob('*.md')):
        try:
            text = file.read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        if marker not in text:
            continue
        block = split_routes(text).get((method, path))
        if block is not None:
            stamp = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(file.stat().st_mtime))
            return {'module': file.stem, 'markdown': block, 'updated': stamp}
    return None


def route_md(method, path):
    """单条接口的正文；静态文件还没生成时先补一次（撞上的只可能是第一次请求）。"""
    method = str(method or '').upper()
    path = str(path or '')
    if not folder().is_dir() or not any(folder().glob('*.md')):
        sync()
    hit = _find(method, path)
    if hit is None and sync():
        # 文件在但这条接口是新增的：重生成一次再找，找不到就如实回空
        hit = _find(method, path)
    return hit
