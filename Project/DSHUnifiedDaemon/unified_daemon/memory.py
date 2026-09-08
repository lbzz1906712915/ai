"""长期记忆检索（只读）：对 engramory 真相源 ai/memory 做确定性全文索引。

职责边界：
- 这里只读：搜索、目录、取原文；写入仍由 engramory 机制与索引护栏负责。
- 确定性：同一份记忆文件 + 同一查询 = 同一排序；无随机、无外部依赖、无网络。
- 路径安全：kind=doc 的 file 只接受记忆根内的相对路径，穿越一律拒绝。

检索口径：
- CJK 按二元切分（含停用字对的丢弃），ASCII/数字按词；字段加权 name > description > 正文。
- MEMORY.md 是索引，命中指针行视作文档元数据的一部分参与加权。
- mtime 签名缓存：文件未变不重建索引，变了整表重建（文件量级几十个，重建毫秒级）。
"""
import os
import pathlib
import re
import time

from . import config

ROOT = config.MEMORY_ROOT
MAX_FILE_BYTES = 512 * 1024          # 单文件参与索引的上限
SNIPPET_CHARS = 160                  # 命中片段长度
HARD_STOP = set('的了是在我你他她这那和与有个一不吧吗呢就要会能就都也很被把让给用上下中前后里去来到还又再才没为以从而且或及等之其把什么怎样说啊嗯哦请帮忙')

_CACHE = {'sig': None, 'docs': []}


# ---- 词元 ----

def tokens_for(query):
    """查询词元：CJK 二元 + ASCII 词，保序去重。"""
    out = []
    seen = set()
    for run in re.findall(r'[a-z0-9]+|[\u4e00-\u9fff]+', str(query).lower()):
        if not re.fullmatch(r'[\u4e00-\u9fff]+', run):
            if len(run) >= 2 and run not in seen:
                seen.add(run)
                out.append(run)
            continue
        if len(run) == 1:
            if run not in HARD_STOP and run not in seen:
                seen.add(run)
                out.append(run)
            continue
        for i in range(len(run) - 1):
            pair = run[i:i + 2]
            if pair in seen or HARD_STOP & set(pair):
                continue
            seen.add(pair)
            out.append(pair)
    return out


def _count(text, token):
    if not token:
        return 0
    return text.count(token)


# ---- 索引 ----

def _parse_frontmatter(text):
    meta = {}
    body = text
    if text.startswith('---'):
        parts = text.split('\n---', 2)
        if len(parts) >= 2:
            head = parts[0][3:].strip('\r\n')
            body = '\n---'.join(parts[1:]) if len(parts) > 2 else parts[1]
            for line in head.splitlines():
                m = re.match(r'([A-Za-z][A-Za-z0-9_-]*)\s*:\s*(.*)', line.strip())
                if m and m.group(2).strip():
                    meta[m.group(1)] = m.group(2).strip().strip('"\'')
    return meta, body


def _load_doc(path, root):
    stat = path.stat()
    rel = path.relative_to(root).as_posix()
    try:
        text = path.read_text(encoding='utf-8', errors='replace')
    except OSError:
        text = ''
    meta, body = _parse_frontmatter(text)
    name = meta.get('name') or path.stem
    return {
        'file': rel,
        'path': str(path),
        'name': name,
        'description': meta.get('description', ''),
        'type': meta.get('type', 'note'),
        'scope': meta.get('scope', ''),
        'created': meta.get('created', ''),
        'updated': meta.get('updated', ''),
        'bytes': stat.st_size,
        'lines': text.count('\n') + (1 if text and not text.endswith('\n') else 0),
        'body': body,
        'mtime': stat.st_mtime,
    }


def _collect(root):
    docs = []
    for path in sorted(root.rglob('*.md')):
        if not path.is_file() or path.stat().st_size > MAX_FILE_BYTES:
            continue
        docs.append(_load_doc(path, root))
    return docs


def _signature(root):
    sig = []
    for path in sorted(root.rglob('*.md')):
        try:
            if path.is_file():
                stat = path.stat()
                sig.append((str(path), stat.st_mtime_ns, stat.st_size))
        except OSError:
            continue
    return tuple(sig)


def _index(root):
    sig = _signature(root)
    if _CACHE['sig'] != sig:
        _CACHE['sig'] = sig
        _CACHE['docs'] = _collect(root)
    return _CACHE['docs']


def _pointer_lines(root):
    """MEMORY.md 里指向各文件的行：- [file](file) — 描述。"""
    pointers = {}
    mem = root / 'MEMORY.md'
    try:
        text = mem.read_text(encoding='utf-8', errors='replace')
    except OSError:
        return pointers
    for line in text.splitlines():
        m = re.search(r'\(([^)]+\.md)\)', line)
        if m:
            pointers.setdefault(m.group(1), line.strip())
    return pointers


def _meta(doc):
    return {k: doc[k] for k in ('file', 'name', 'description', 'type', 'scope', 'created', 'updated', 'bytes', 'lines')}


# ---- kind=index ----

def index_docs(root=None):
    root = pathlib.Path(root) if root else ROOT
    docs = _index(root)
    return {'root': str(root), 'count': len(docs), 'docs': [_meta(d) for d in docs]}


# ---- kind=search ----

def _score(doc, toks, weights, pointer):
    score = 0
    matched = []
    name_l = doc['name'].lower()
    desc_l = doc['description'].lower()
    body_l = doc['body'].lower()
    point_l = pointer.lower() if pointer else ''
    for tok, w in zip(toks, weights):
        hit = 0
        if tok in name_l:
            hit += 4
        if tok in desc_l:
            hit += 3
        if point_l and tok in point_l:
            hit += 2
        n = min(_count(body_l, tok), 8)
        if n:
            hit += n
        if hit:
            matched.append(tok)
            score += hit * w
    return score, matched


def _snippet(doc, toks):
    body = doc['body']
    best = None
    for tok in toks:
        pos = body.lower().find(tok)
        if pos >= 0 and (best is None or pos < best):
            best = pos
    if best is None:
        first = next((ln for ln in body.splitlines() if ln.strip()), '')
        return first[:SNIPPET_CHARS]
    start = max(0, best - SNIPPET_CHARS // 3)
    frag = body[start:start + SNIPPET_CHARS]
    frag = re.sub(r'\s+', ' ', frag).strip()
    return ('…' if start > 0 else '') + frag + ('…' if start + SNIPPET_CHARS < len(body) else '')


def search_docs(query, limit=5, root=None):
    root = pathlib.Path(root) if root else ROOT
    toks = tokens_for(query)
    if not toks:
        raise ValueError('q 不能为空（检索需给出词元）')
    docs = _index(root)
    pointers = _pointer_lines(root)
    # 退役历史件（archive/）不参与检索排名，仍可 index 列出与 doc 取原文。
    pool = [d for d in docs if not d['file'].startswith('archive/')]
    # IDF 折扣：越常见的词元权重越低（1/sqrt(df)），罕见词才能主导排序。
    weights = []
    for tok in toks:
        df = sum(1 for d in pool if tok in d['body'].lower()
                 or tok in d['name'].lower() or tok in d['description'].lower())
        weights.append(1.0 / (df ** 0.5) if df else 1.0)
    scored = []
    for doc in pool:
        score, matched = _score(doc, toks, weights, pointers.get(doc['file'], ''))
        if score > 0:
            scored.append((score, doc['file'], doc, matched))
    scored.sort(key=lambda row: (-row[0], row[1]))
    hits = []
    for score, _file, doc, matched in scored[:max(1, min(int(limit), 20))]:
        hit = _meta(doc)
        hit['score'] = round(score, 2)
        hit['matched'] = matched[:8]
        hit['snippet'] = _snippet(doc, toks)
        hits.append(hit)
    return {'root': str(root), 'query': str(query), 'tokens': len(toks), 'count': len(hits), 'hits': hits}


# ---- kind=doc ----

def read_doc(file, tail=None, root=None):
    root = pathlib.Path(root).resolve() if root else ROOT
    rel = pathlib.PurePosixPath(str(file))
    if rel.is_absolute() or '..' in rel.parts or not rel.parts or rel.suffix != '.md':
        raise ValueError('file 必须是记忆根内的相对 .md 路径')
    path = (root / rel).resolve()
    try:
        path.relative_to(root.resolve())
    except ValueError:
        raise ValueError('file 越出记忆根') from None
    if not path.is_file():
        raise FileNotFoundError(str(rel))
    doc = _load_doc(path, root)
    content = doc.pop('body')
    payload = _meta(doc)
    payload['path'] = str(path)
    if tail is not None:
        lines = content.splitlines()
        n = max(1, min(int(tail), 2000))
        payload['truncated'] = len(lines) > n
        content = '\n'.join(lines[-n:])
    payload['content'] = content[:200000]
    return payload


# ---- kind=persona ----

def persona_docs(max_chars=6000, root=None):
    root = pathlib.Path(root) if root else ROOT
    pdir = root / 'persona'
    out = []
    if not pdir.is_dir():
        return {'root': str(root), 'count': 0, 'files': out}
    budget = int(max_chars)
    for path in sorted(pdir.glob('*.md')):
        doc = _load_doc(path, root)
        content = doc.pop('body')
        take = content[:max(0, budget)]
        budget -= len(take)
        entry = _meta(doc)
        entry['truncated'] = len(content) > len(take)
        entry['content'] = take
        out.append(entry)
    return {'root': str(root), 'count': len(out), 'files': out}


# ---- 路由 ----

def dispatch(query, root=None):
    """GET /v1/memory 入口：返回 (operation, payload, warnings)。root 仅供测试注入。"""
    kind = (query.get('kind', [None])[0] or '').strip().lower()
    if not kind:
        kind = 'index'
    if kind == 'index':
        return 'memory.index', index_docs(root), []
    if kind == 'search':
        q = (query.get('q', query.get('query', ['']))[0] or '').strip()
        limit = _int(query, 'limit', 5, 1, 20)
        if not q:
            raise ValueError('q 必填：检索词')
        if len(q) > 400:
            raise ValueError('q 过长（上限 400 字符）')
        return 'memory.search', search_docs(q, limit, root), []
    if kind == 'doc':
        file = (query.get('file', [None])[0] or '').strip()
        if not file:
            raise ValueError('file 必填：记忆根内相对路径')
        tail = query.get('tail', [None])[0]
        tail_n = _int({'tail': [tail]}, 'tail', None, 1, 2000) if tail else None
        return 'memory.doc', read_doc(file, tail_n, root), []
    if kind == 'persona':
        return 'memory.persona', persona_docs(root=root), []
    raise ValueError('kind 必须是: doc / index / persona / search')


def _int(query, name, fallback, low, high):
    raw = query.get(name, [None])[0]
    if raw is None or raw == '':
        return fallback
    if not re.fullmatch(r'\d+', str(raw)):
        raise ValueError(f'{name} 必须是整数')
    n = int(raw)
    if n < low or n > high:
        raise ValueError(f'{name} 必须在 {low}..{high} 范围内')
    return n
