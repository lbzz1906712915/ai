"""「文档」页的数据源：~/AI/assets/Document 下的 Markdown 即板块（2026-11-13 用户定）。

边界：本模块只读该目录，不写、不缓存、不解析 Markdown——App 拿到原文自己渲染。
接口清单不是文件板块，仍由 /api/v1/api-docs 提供；这里只负责"有哪些文件板块、各是什么"。
新增板块只需往目录里丢一个 .md（第一行 `# 标题` 决定 App 显示的板块名），
不需要改代码、也不需要重装 App。

板块按目录分组（2026-11-24 用户定）：根目录的归「开发」，一级子目录名就是分组，
App 统一放进「开发功能」再分一层，不再单设「文档资料」模块。
id 仍是文件名去掉 .md，不搬历史文件。
"""
import pathlib
import re
import time

from . import config

MAX_BYTES = 512 * 1024   # 单份文档上限：手机上整篇塞进内存渲染，超了就是写错了
_ID = re.compile(r'^[0-9A-Za-z\u4e00-\u9fa5][0-9A-Za-z\u4e00-\u9fa5 ._\-]*$')

GROUP_DEV = '开发'
# 一级子目录名就是分组（如 `规范/`），App 在「开发功能」里按它再分一层。


def root() -> pathlib.Path:
    return pathlib.Path(config.DOCUMENT_ROOT)


def _title(text: str, fallback: str) -> str:
    for line in text.splitlines():
        line = line.strip()
        if line.startswith('# '):
            return line[2:].strip() or fallback
    return fallback


def _iso(mtime: float) -> str:
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(mtime))


def _entries():
    """目录里的全部板块：根目录 + 一级子目录的 *.md，附分组（根目录「开发」/ 子目录名）。"""
    folder = root()
    out = []
    if not folder.is_dir():
        return out
    for path in sorted(folder.glob('*.md')):
        if path.name.startswith(('_', '.')):
            continue
        out.append((path, GROUP_DEV))
    for sub in sorted(folder.iterdir()):
        if not sub.is_dir() or sub.name.startswith(('_', '.')):
            continue
        group = sub.name
        for path in sorted(sub.glob('*.md')):
            if path.name.startswith(('_', '.')):
                continue
            out.append((path, group))
    return out


def sections():
    """目录里的文档板块清单（按文件名排序，`_` 开头视为草稿不列出；同名只留一份）。"""
    items = []
    seen = set()
    for path, group in _entries():
        if path.stem in seen:
            continue
        seen.add(path.stem)
        try:
            text = path.read_text(encoding='utf-8', errors='replace')
            stat = path.stat()
        except OSError:
            continue
        items.append({'id': path.stem, 'title': _title(text, path.stem), 'group': group,
                      'bytes': stat.st_size, 'updatedAt': _iso(stat.st_mtime)})
    return {'ok': True, 'root': str(root()), 'sections': items}


_UI_MARKER = re.compile(r'^\s*@@')
_COLOR_MARKER = re.compile(r'@c\((#[0-9A-Fa-f]{6})\)')


def _plain(text):
    """去掉界面专属的渲染标记（整行 `@@组件名`、旧写法 `@c(#RRGGBB)`）。

    文档是给人和 AI 读的正文；渲染指令属于界面，界面自己按登记表与十六进制画，
    所以出口一律剥掉：`@@` 整行删除，`@c(#RRGGBB)` 还原成裸 `#RRGGBB`。
    """
    if '@@' not in text and '@c(' not in text:
        return text
    text = _COLOR_MARKER.sub(r'\1', text)
    return '\n'.join(line for line in text.splitlines() if not _UI_MARKER.match(line))


_HEADING = re.compile(r'^(#{1,3})\s+(.+)$')


def _split_sections(text):
    """按 1–3 级标题切段：[(heading, line_no, body, level)]；首个标题前的内容 heading 为空。"""
    out = []
    heading = ''
    level = 0
    start = 1
    buf = []
    for index, line in enumerate(text.splitlines(), start=1):
        match = _HEADING.match(line.strip())
        if match:
            if heading or any(part.strip() for part in buf):
                out.append((heading, start, '\n'.join(buf), level))
            heading = match.group(2).strip()
            level = len(match.group(1))
            start = index
            buf = []
        else:
            buf.append(line)
    if heading or any(part.strip() for part in buf):
        out.append((heading, start, '\n'.join(buf), level))
    return out


def _snippet(text, term, width=120):
    """命中处的那一行：不在字符中间截断，也不回整段（手机上一行够读，整段交段页）。"""
    best = ''
    for line in text.splitlines():
        flat = re.sub(r'\s+', ' ', line).strip()
        if not flat:
            continue
        if term in flat.lower():
            best = flat
            break
    if not best:
        best = re.sub(r'\s+', ' ', text).strip()
    if not best:
        return ''
    if len(best) <= width:
        return best
    index = max(0, best.lower().find(term))
    begin = max(0, min(index - width // 3, len(best) - width))
    piece = best[begin:begin + width]
    return ('…' if begin else '') + piece + ('…' if begin + width < len(best) else '')


def _body(body, limit=1200):
    """一段的正文（不含标题行），超长截断；AI 直接拿这一段，不用再取整份文件。"""
    text = body.strip()
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + '\n…（截断，全文见该文档）'


def search(query, limit=60):
    """跨全部文档板块按段搜索：命中标题或正文任一处即算，命中越靠前排序越前。

    中文不分词，按空白拆成的每个词都要出现（AND）；搜「字体 倍率」只回同时包含两词的段。
    同一段只回一条（按段标题去重，留命中最密的那条），每条带 `body`——只给这一段，
    调用方不必再取整份文件。
    返回 `hits[]`：doc（板块 id）、title、heading（段标题）、line、snippet（命中的那一行）、body。
    """
    terms = [term.lower() for term in (query or '').split() if term.strip()]
    if not terms:
        return {'ok': True, 'query': query or '', 'hits': []}
    hits = []
    for path, _group in _entries():
        try:
            text = _plain(path.read_text(encoding='utf-8', errors='replace'))
        except OSError:
            continue
        title = _title(text, path.stem)
        seen = set()
        for heading, line, body, _level in _split_sections(text):
            haystack = f'{title}\n{heading}\n{body}'.lower()
            if not all(term in haystack for term in terms):
                continue
            if heading in seen:
                continue
            seen.add(heading)
            # 只有标题、没有正文的父标题不单独回：点开只有一行字，真正的内容在子段里
            if not body.strip():
                continue
            weight = 0
            for term in terms:
                weight += 4 * heading.lower().count(term)
                weight += 2 * title.lower().count(term)
                weight += body.lower().count(term)
            hits.append({
                'doc': path.stem,
                'title': title,
                'heading': heading,
                'line': line,
                'snippet': _snippet(body or heading, terms[0]),
                'body': _body(body),
                'weight': weight,
            })
    hits.sort(key=lambda item: (-item['weight'], item['doc'], item['line']))
    return {'ok': True, 'query': query, 'hits': hits[:limit]}


def read(doc_id):
    """读一份文档板块的 Markdown 原文；id 只允许目录内文件名，拒绝任何路径穿越。"""
    doc_id = (doc_id or '').strip()
    path = _path(doc_id)
    text = _plain(path.read_text(encoding='utf-8', errors='replace'))
    return {'ok': True, 'id': doc_id, 'title': _title(text, doc_id), 'markdown': text,
            'bytes': len(text.encode('utf-8'))}


def _path(doc_id):
    doc_id = (doc_id or '').strip()
    if not doc_id or doc_id.startswith('_') or not _ID.match(doc_id):
        raise ValueError('bad-id')
    folder = root().resolve()
    path = (folder / f'{doc_id}.md').resolve()
    if path.parent != folder or not path.is_file():
        # 子目录里的板块按 id 找：id 仍是文件名，不接受带路径的写法
        path = next((p for p, _group in _entries() if p.stem == doc_id), None)
        if path is None:
            raise ValueError('not-found')
        path = path.resolve()
        if not path.is_relative_to(folder):
            raise ValueError('not-found')
    if path.stat().st_size > MAX_BYTES:
        raise ValueError('too-large')
    return path


def _text(doc_id):
    return _plain(_path(doc_id).read_text(encoding='utf-8', errors='replace'))


def outline(doc_id, limit=60):
    """只回标题树：AI 先看目录再决定取哪一段，不必整篇拉。"""
    text = _text(doc_id)
    rows = [(h, no, body) for h, no, body, _level in _split_sections(text) if h]
    return {'ok': True, 'id': doc_id, 'title': _title(text, doc_id),
            'outline': [{'heading': h, 'line': no} for h, no, _body in rows[:limit]],
            'outlineTotal': len(rows), 'totalChars': len(text)}


def section(doc_id, heading, limit=20000):
    """取标题对应的一段（1–3 级标题，含它下面的子标题）：整篇动辄上万字，只给要看的那一段。"""
    text = _text(doc_id)
    rows = _split_sections(text)
    low = (heading or '').strip().lower()
    picked = None
    for match in (lambda h: h == low, lambda h: h.startswith(low), lambda h: low in h):
        for index, (head, _no, _body, _level) in enumerate(rows):
            if low and head and match(head.lower()):
                picked = index
                break
        if picked is not None:
            break
    if picked is None:
        names = '、'.join(head for head, _no, _body, _level in rows if head) or '（无标题）'
        raise ValueError('bad-section:' + names)
    head, no, _body, level = rows[picked]
    # 同级或更高级的标题才收尾：H1 段把下面的 H2/H3 一起带上，否则「# 工程细则」只剩一行标题
    end = len(rows)
    for index in range(picked + 1, len(rows)):
        if rows[index][3] <= level:
            end = index
            break
    parts = []
    for index in range(picked, end):
        sub_head, _no, body, lv = rows[index]
        body = body.strip()
        # 首段只留正文（heading 单独给）；子段把标题一起带上，读起来才知道层级
        parts.append(body if index == picked else (f'{"#" * lv} {sub_head}\n{body}'.strip()))
    body = '\n\n'.join(part for part in parts if part)
    nxt = rows[end][0] if end < len(rows) else ''
    return {'ok': True, 'id': doc_id, 'title': _title(text, doc_id),
            'heading': head, 'line': no, 'markdown': body[:limit],
            'truncated': len(body) > limit, 'nextHeading': nxt,
            'totalChars': len(text)}
