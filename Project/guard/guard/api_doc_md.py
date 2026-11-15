"""接口文档的静态正文：把每条接口渲染成 Markdown 落到 `Document/api-docs/`（2026-11-15 用户定）。

为什么单独一个模块：接口文档的内容必须能改文档就生效，不能改一次字段说明就重装 App。
所以正文由守护从两份 OpenAPI 规格（经 [api_spec] 摊平）生成静态 md，App 只负责渲染；
排版要改就改 App 里的通用文档组件，内容要改就改规格或直接改这些 md，两边互不牵连。

边界：本模块只写 `Document/api-docs/` 这一个目录，别处不碰。会变的数据（热度、累计次数、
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

_PLANE_LABEL = {'mgmt': '管理面', 'tools': '工具面（同 8888 监听，给 AI / MCP 用）'}


def folder() -> pathlib.Path:
    return pathlib.Path(config.DOCUMENT_ROOT) / 'api-docs'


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
    lines.append(f'`{method} {base}{path}`' if base else f'`{method} {path}`')
    lines.append('')

    # ② 入参格式
    lines += ['### 入参格式', '']
    params = _param_rows(spec)
    body = spec.get('body') or None
    if not params and not body:
        lines += ['这条接口没有入参。', '']
    if params:
        lines += ['**路径与查询参数**', '']
        lines += _table(['名称', '位置', '类型', '必填', '说明'], params, '没有参数。')
    if body:
        lines += [f'**请求体**（`{body.get("contentType") or "application/json"}`'
                  f'{"，必填" if body.get("required") else ""}）', '']
        lines += _table(['字段', '类型', '必填', '说明'], _field_rows(body.get('fields')), '没有字段表。')
        if body.get('example'):
            lines += ['```json', body['example'], '```', '']
    if not spec:
        lines += ['规格未登记，入参以接口自述与实际返回为准。', '']

    # ③ 出参格式
    lines += ['### 出参格式', '']
    response = spec.get('response') or None
    if response and response.get('desc'):
        lines += [response['desc'], '']
    if response and response.get('fields'):
        if response.get('envelope'):
            lines += ['字段为统一信封（`ok`/`data`/`warnings`/`error`…），业务内容在 `data` 里，'
                      '具体结构见下方「接口基本说明」。', '']
        lines += _table(['字段', '类型', '必填', '说明'], _field_rows(response.get('fields')),
                        '没有字段表。')
    elif spec:
        lines += ['规格里这条接口的出参只登记了类型，没有字段表。', '']
    else:
        lines += ['规格未登记，出参以实际返回为准。', '']

    # ④ 调用示例
    lines += ['### 调用示例', '']
    if spec.get('example'):
        lines += ['```bash', spec['example'], '```', '']
    else:
        lines += ['规格未登记示例。', '']

    # ⑤ 接口基本说明
    lines += ['### 接口基本说明', '']
    if spec.get('summary'):
        lines += [f'**{_one_line(spec["summary"])}**', '']
    if spec.get('tags'):
        lines += [f'标签：{"、".join(_one_line(t) for t in spec["tags"])}', '']
    lines += [f'所属面：{_PLANE_LABEL.get(plane, plane)}　分组：{module}', '']
    if item.get('purpose'):
        lines += [item['purpose'], '']
    if base:
        lines += [f'本机基址：`{base}`', '']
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
    """按功能模块把两面接口分组，并带上规格内容（延迟导入，避免与 control 循环）。"""
    from . import api_spec as _spec
    from . import control as _control
    from . import tools as _tools

    help_mgmt = _control.control_help()
    help_tools = _tools.tool_help()
    bases = {'mgmt': help_mgmt.get('base_url') or '', 'tools': help_tools.get('base_url') or ''}
    grouped = {}
    order = []
    for plane, routes in (('mgmt', help_mgmt.get('routes') or []),
                          ('tools', help_tools.get('routes') or [])):
        for r in routes:
            module = _control.api_module_for(plane, r.get('method'), r.get('path'))
            if module not in grouped:
                grouped[module] = []
                order.append(module)
            item = {'method': r.get('method'), 'path': r.get('path'), 'plane': plane,
                    'purpose': r.get('purpose') or ''}
            spec = _spec.spec_for(plane, r.get('method'), r.get('path'), bases.get(plane) or '')
            if spec:
                item['spec'] = spec
            grouped[module].append(item)
    return [(m, grouped[m]) for m in order]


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
