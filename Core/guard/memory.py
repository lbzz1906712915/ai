"""长期记忆（真相源 ai/memory）：只读检索 + 归档链路的写入/查重/校验。

职责边界：
- 检索只读：搜索、目录、取原文。
- 写入单一入口 `write()`：AI 不再手改 md——frontmatter 由字段拼、README 登记行由接口补、
  created 保留原值、updated 取当天，写完立刻 verify，机械规则不过就回滚原文件。
- dupcheck/verify 是配套机械步骤：写入前查重信号、写入后格式校验（verify 也可单独调）。
- 确定性：同一份记忆文件 + 同一查询 = 同一排序；无随机、无外部依赖、无网络。
- 路径安全：kind=doc 的 file 只接受记忆根内的相对路径，穿越一律拒绝。

检索口径：
- CJK 按二元切分（含停用字对的丢弃），ASCII/数字按词；字段加权 name > description > 正文。
- 记忆根 README.md 是人工目录与登记簿，命中指针行视作文档元数据的一部分参与加权。
- mtime 签名缓存：文件未变不重建索引，变了整表重建（文件量级几十个，重建毫秒级）。
"""
import datetime
import math
import os
import pathlib
import re
import threading
import time

from . import config

ROOT = config.MEMORY_ROOT
MAX_FILE_BYTES = 512 * 1024          # 单文件参与索引的上限
SNIPPET_CHARS = 160                  # 命中片段长度
HARD_STOP = set('的了是在我你他她这那和与有个一不吧吗呢就要会能就都也很被把让给用上下中前后里去来到还又再才没为以从而且或及等之其把什么怎样说啊嗯哦请帮忙')

# 索引缓存按根分格并加锁（2026-09-14 审计）：ThreadingHTTPServer 并发下曾无锁读写
# 同一 dict（存在读到半旧 docs 的窗口），且线上根与测试临时根交替时缓存互踩全量重建。
_INDEX_LOCK = threading.Lock()
_CACHE = {}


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


_ALIAS_SEPS = re.compile(r'[,，、;；|]')


def parse_aliases(raw):
    """aliases 字段 → 词表：逗号/顿号/分号分隔，去空去重保序（也接受已经切好的 list）。"""
    if isinstance(raw, (list, tuple)):
        items = [str(x) for x in raw]
    else:
        items = _ALIAS_SEPS.split(str(raw or ''))
    out = []
    for item in items:
        word = item.strip().strip('"\'').strip()
        if word and word not in out:
            out.append(word)
    return out


def alias_text(meta):
    """aliases 的检索用文本（小写、空格分隔）。"""
    return ' '.join(parse_aliases(meta.get('aliases'))).lower()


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
        'aliases': parse_aliases(meta.get('aliases')),
        'aliases_text': alias_text(meta),
        'type': meta.get('type', 'note'),
        'scope': meta.get('scope', ''),
        'status': meta.get('status', ''),
        'confidence': meta.get('confidence', ''),
        'hits': meta.get('hits', ''),
        'last_hit': meta.get('last_hit', ''),
        'superseded_by': meta.get('superseded_by', ''),
        'related': parse_aliases(meta.get('related')),
        'pinned': meta.get('pinned', '').lower() in ('1', 'true', 'yes'),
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
    key = str(root)
    with _INDEX_LOCK:
        entry = _CACHE.get(key)
        sig = _signature(root)
        if entry is None or entry['sig'] != sig:
            entry = {'sig': sig, 'docs': _collect(root)}
            _CACHE[key] = entry
        return entry['docs']


def _pointer_lines(root):
    """记忆根 README.md 里指向各文件的行：- [file](file) — 描述。"""
    pointers = {}
    mem = root / 'README.md'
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
    out = {k: doc[k] for k in ('file', 'name', 'description', 'type', 'scope', 'created', 'updated', 'bytes', 'lines')}
    # 生命周期字段只在有值时出现：老文件不补默认值，索引输出保持原样
    for key in ('status', 'confidence', 'last_hit', 'superseded_by'):
        if doc.get(key):
            out[key] = doc[key]
    # aliases 给调用方看「这条能被哪些别名搜到」，空表就不占字段位
    if doc.get('aliases'):
        out['aliases'] = list(doc['aliases'])
    if doc.get('related'):
        out['related'] = list(doc['related'])
    return out


# ---- kind=index ----

def index_docs(root=None):
    root = pathlib.Path(root) if root else ROOT
    docs = _index(root)
    groups, order = _readme_sections(root)
    items = []
    for doc in docs:
        item = _meta(doc)
        # 大分类取自 README.md 的 ## 分组（登记簿是唯一真相源），未登记的文件留空由调用方兜底
        item['group'] = groups.get(doc['file'], '')
        items.append(item)
    return {'root': str(root), 'count': len(items), 'groups': order, 'docs': items}


# ---- kind=search ----

def _score(doc, toks, weights, pointer):
    score = 0
    matched = []
    name_l = doc['name'].lower()
    alias_l = doc.get('aliases_text') or ''
    desc_l = doc['description'].lower()
    body_l = doc['body'].lower()
    point_l = pointer.lower() if pointer else ''
    for tok, w in zip(toks, weights):
        hit = 0
        if tok in name_l:
            hit += 4
        # 别名是「同一个事实的另一种叫法」：权重压在名字之下、摘要之上，
        # 让「恒力」「P-08」这类口语/代号能命中，又不至于盖过正式标题。
        if alias_l and tok in alias_l:
            hit += 3.5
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
                 or tok in d['name'].lower() or tok in d['description'].lower()
                 or tok in (d.get('aliases_text') or ''))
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
    # 根也要 resolve：macOS 的 /var 是指向 /private/var 的软链，
    # 只解析子路径会让 relative_to 两边不一致，误判「越出记忆根」。
    root = pathlib.Path(root or ROOT).resolve()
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


# ---- 归档链路：写入前查重（dupcheck）/ 写入后校验（verify） ----


def _dupcheck_signals(text, root):
    """把候选事实折成（文件名, 触发信号）清单：三通道任一命中都算疑似重复。"""
    root = pathlib.Path(root) if root else ROOT
    text = str(text or '')
    toks = tokens_for(text)
    docs = _index(root)
    pointers = _pointer_lines(root)
    out = []
    for doc in docs:
        signals = []
        name = doc['name'].strip().lower()
        if name and (name == text.strip().lower() or name in text.lower()):
            signals.append('filename-exact')
        if toks:
            tokens = {t for t in toks if t in name.lower() or t in doc['description'].lower()}
            if len(tokens) >= 2:
                signals.append('keyword:' + ','.join(sorted(tokens)[:5]))
        norm = _norm_text(text)
        if len(norm) >= 20:
            for line in _norm_lines(doc['body']):
                if len(line) >= 20 and (line in norm or norm in line):
                    signals.append('verbatim:' + line[:24] + '…')
                    break
        for phrase in _cjk_phrases(text, 6):
            if phrase in doc['body'] or phrase in doc['description'] or phrase in name:
                signals.append('phrase:' + phrase[:24])
                break
        for file, lines in pointers.items():
            if file == doc['file']:
                continue
            # lines 是 _pointer_lines 存的整行字符串：直接 for 会按字符迭代，
            # 单字符永远过不了 len>=20 门槛——index-line 通道此前是死代码（2026-09-14 审计）。
            for line in lines.splitlines():
                nl = _norm_text(line)
                if len(nl) >= 20 and (nl in norm or norm in nl):
                    signals.append(f'index-line@{file}:' + line[:40])
                    break
        if signals:
            out.append({'file': doc['file'], 'name': doc['name'],
                        'description': doc['description'],
                        'signals': signals[:4], 'score': len(signals)})
    out.sort(key=lambda d: (-d['score'], d['file']))
    return out


def _cjk_phrases(text, min_len):
    """连续汉字串切成 8 字滑窗短语：CJK 没有空格分词，长公共串是最硬的重复证据。"""
    out = []
    for run in re.findall(r'[\u4e00-\u9fff]{%d,}' % min_len, text):
        size = min(8, len(run))
        for i in range(0, max(1, len(run) - size + 1)):
            out.append(run[i:i + size])
    return out[:32]


def _norm_text(text):
    return re.sub(r'[\s\u200b\u200c\u200d\ufeff]+', '', str(text or '')).lower()


def _norm_lines(body):
    for line in body.splitlines():
        norm = _norm_text(line)
        if len(norm) >= 20:
            yield norm


def dupcheck(payload, root=None):
    """POST /v1/memory/dupcheck：候选事实 vs 现有记忆，三通道（文件名/检索/逐字）查重。"""
    facts = payload.get('facts') if isinstance(payload, dict) else None
    if not isinstance(facts, list) or not (1 <= len(facts) <= 20):
        raise ValueError('facts 必须是 1..20 条候选事实的数组')
    items = []
    for i, fact in enumerate(facts):
        text = (fact.get('text') if isinstance(fact, dict) else fact) or ''
        text = str(text).strip()
        if len(text) < 8:
            raise ValueError(f'facts[{i}].text 过短（至少 8 字符）')
        if len(text) > 2000:
            raise ValueError(f'facts[{i}].text 过长（上限 2000 字符）')
        matches = _dupcheck_signals(text, root)
        items.append({'index': i, 'text': text,
                      'duplicate': any(m['score'] >= 2 for m in matches),
                      'matches': matches[:3]})
    return {'count': len(items), 'items': items,
            'verdict': '写入前请人工比对 matches 命中项；duplicate=true 只代表信号≥2，不是禁写'}


_REQUIRED_META = ('name', 'description', 'type')
_KNOWN_TYPES = {'feedback', 'project', 'reference', 'user', 'note'}
# 生命周期状态：active 现行 / provisional 待巩固 / disputed 有矛盾待裁决 /
# superseded 已被新结论取代 / archived 已退役（archive/ 目录另有一条路径）
_KNOWN_STATUS = {'active', 'provisional', 'disputed', 'superseded', 'archived'}


# ---- 全库审计（只读）：巩固阶段的候选生成器 ----

_AUDIT_DEFAULTS = {'staleDays': 90, 'overlap': 0.15, 'maxLines': 200, 'maxSectionChars': 1000}


def _bound(value, fallback, low, high, cast):
    try:
        n = cast(value)
    except (TypeError, ValueError):
        return fallback
    if isinstance(n, float) and (n != n):          # NaN
        return fallback
    return max(low, min(high, n))


def _audit_text(doc):
    """参与聚类的文本：正文 + 摘要（frontmatter 的 name/aliases 不进，避免把同一项目的兄弟文件硬凑一起）。"""
    return doc['body'] + '\n' + doc['description']


def _idf_vectors(docs):
    """tf-idf 向量：高频词（每个文件都出现的「守护」「用户」）自动降权，聚类看的是同一条事实而不是同一主题。"""
    df = {}
    for doc in docs:
        for tok in set(tokens_for(_audit_text(doc))):
            df[tok] = df.get(tok, 0) + 1
    total = max(1, len(docs))
    vectors = {}
    for doc in docs:
        counts = {}
        for tok in tokens_for(_audit_text(doc)):
            counts[tok] = counts.get(tok, 0) + 1
        vectors[doc['file']] = {
            tok: (1 + math.log(count)) * math.log(1 + total / df[tok])
            for tok, count in counts.items()
        }
    return vectors


def _cosine(a, b):
    if not a or not b:
        return 0.0
    if len(a) > len(b):
        a, b = b, a
    dot = sum(weight * b.get(tok, 0.0) for tok, weight in a.items())
    na = math.sqrt(sum(w * w for w in a.values()))
    nb = math.sqrt(sum(w * w for w in b.values()))
    return dot / (na * nb) if na and nb else 0.0


def _cluster_docs(docs, threshold):
    """并查集聚类：相似度过线就连成一簇，返回按相似度倒序的候选簇。"""
    files = [doc['file'] for doc in docs]
    vectors = _idf_vectors(docs)
    parent = {f: f for f in files}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    pairs = []
    for i, a in enumerate(files):
        for b in files[i + 1:]:
            sim = _cosine(vectors[a], vectors[b])
            if sim >= threshold:
                union(a, b)
                pairs.append((sim, a, b))
    groups = {}
    for f in files:
        groups.setdefault(find(f), []).append(f)
    clusters = []
    for root, members in groups.items():
        if len(members) < 2:
            continue
        rel = [p for p in pairs if find(p[1]) == root]
        best = max(p[0] for p in rel) if rel else 0.0
        # 簇内共同词元按权重取前 6 个，报告里给人看「为什么归成一簇」
        shared = set(vectors[members[0]])
        for member in members[1:]:
            shared &= set(vectors[member])
        top = sorted(shared, key=lambda t: -sum(vectors[m].get(t, 0.0) for m in members))[:6]
        clusters.append({
            'files': sorted(members),
            'maxSimilarity': round(best, 3),
            # 高相似度才建议合并；只是同主题的簇只加 related 链接，保住检索定位精度
            'action': 'merge' if best >= 0.25 else 'link',
            'shared': top,
        })
    clusters.sort(key=lambda c: (-c['maxSimilarity'], c['files'][0]))
    return clusters


def _longest_section(body):
    blocks = [b.strip() for b in re.split(r'\n\s*\n', body) if b.strip()]
    return max((len(b) for b in blocks), default=0)


def audit(payload=None, root=None):
    """POST /v1/memory/audit：全库确定性审计，只读。

    输出巩固阶段要用的候选：近重复簇、超长段、过期待复核、未登记、失效链、断链。
    这里只做机械判断，不合并、不改文件、不裁决矛盾——合并与失效由巩固阶段按这些候选执行。
    """
    root = pathlib.Path(root or ROOT)
    payload = payload if isinstance(payload, dict) else {}
    stale_days = _bound(payload.get('staleDays'), _AUDIT_DEFAULTS['staleDays'], 1, 3650, int)
    overlap = _bound(payload.get('overlap'), _AUDIT_DEFAULTS['overlap'], 0.01, 1.0, float)
    max_lines = _bound(payload.get('maxLines'), _AUDIT_DEFAULTS['maxLines'], 20, 5000, int)
    max_section = _bound(payload.get('maxSectionChars'), _AUDIT_DEFAULTS['maxSectionChars'],
                         100, 100000, int)

    all_docs = _index(root)
    docs = [d for d in all_docs
            if d['file'] != 'README.md' and not d['file'].startswith('archive/')]
    pointers = _pointer_lines(root)
    today = datetime.date.today()

    by_status = {}
    for doc in docs:
        status = (doc.get('status') or 'active').strip().lower() or 'active'
        by_status[status] = by_status.get(status, 0) + 1

    oversized = []
    for doc in docs:
        longest = _longest_section(doc['body'])
        if doc['lines'] > max_lines or longest > max_section:
            oversized.append({'file': doc['file'], 'lines': doc['lines'],
                              'longestSectionChars': longest})
    oversized.sort(key=lambda d: (-d['longestSectionChars'], d['file']))

    stale = []
    for doc in docs:
        if (doc.get('status') or '').lower() in ('superseded', 'archived'):
            continue
        # 用户偏好与红线不过期；显式 pinned 的条目也不进过期清单
        if doc.get('type') == 'user' or doc.get('pinned'):
            continue
        raw = (doc.get('updated') or doc.get('created') or '')[:10]
        try:
            day = datetime.date.fromisoformat(raw)
        except ValueError:
            stale.append({'file': doc['file'], 'updated': raw, 'days': None,
                          'reason': '没有可解析的 updated/created'})
            continue
        days = (today - day).days
        if days > stale_days:
            stale.append({'file': doc['file'], 'updated': raw, 'days': days,
                          'reason': f'超过 {stale_days} 天未更新'})
    stale.sort(key=lambda d: (-(d['days'] or 10 ** 6), d['file']))

    unregistered = sorted(d['file'] for d in docs if d['file'] not in pointers)
    missing_aliases = sorted(d['file'] for d in docs if not d.get('aliases'))

    disputed = []
    for doc in docs:
        status = (doc.get('status') or '').lower()
        target = doc.get('superseded_by') or ''
        if status in ('disputed', 'superseded') or target:
            disputed.append({'file': doc['file'], 'status': status or 'active',
                             'superseded_by': target or None})

    broken = []
    existing = {d['file'] for d in all_docs}
    for doc in docs:
        targets = list(doc.get('related') or [])
        if doc.get('superseded_by'):
            targets.append(doc['superseded_by'])
        for target in targets:
            target = str(target).strip()
            if target.endswith('.md') and target not in existing:
                broken.append({'file': doc['file'], 'target': target})

    clusters = _cluster_docs(docs, overlap)
    clusters = clusters[:20]                     # 报告只带前 20 簇，全量看 index
    counts = {
        'docs': len(docs),
        'archived': sum(1 for d in all_docs if d['file'].startswith('archive/')),
        'bytes': sum(d['bytes'] for d in docs),
        'unregistered': len(unregistered),
        'missingAliases': len(missing_aliases),
        'clusters': len(clusters),
        'oversized': len(oversized),
        'stale': len(stale),
        'disputed': len(disputed),
        'brokenLinks': len(broken),
    }
    # 健康分是给人看的粗略刻度，不参与任何自动动作；口径写在返回的 basis 里
    score = 100
    score -= min(30, len(clusters) * 4)
    score -= min(20, len(oversized) * 3)
    score -= min(20, len(stale) * 4)
    score -= min(10, len(unregistered) * 2)
    score -= min(20, len(disputed) * 5)
    return {
        'root': str(root),
        'generatedAt': datetime.datetime.now().isoformat(timespec='seconds'),
        'params': {'staleDays': stale_days, 'overlap': overlap,
                   'maxLines': max_lines, 'maxSectionChars': max_section},
        'counts': counts,
        'byStatus': by_status,
        'health': {'score': max(0, score),
                   'basis': '100 起扣：簇×4（≤30）、超长×3（≤20）、过期×4（≤20）、未登记×2（≤10）、失效×5（≤20）'},
        'clusters': clusters,
        'oversized': oversized[:20],
        'stale': stale[:20],
        'unregistered': unregistered[:20],
        'missingAliases': missing_aliases[:20],
        'disputed': disputed[:20],
        'brokenLinks': broken[:20],
        'verdict': '只读审计：clusters 只是候选，合并/判失效由巩固阶段按证据决定；本次不改任何文件',
    }



# ---- 写入：唯一的记忆改写入径（AI 不再手改 md）----

def _today():
    return time.strftime('%Y-%m-%d')


def _safe_rel(name, root):
    """记忆根内相对 .md 路径：越根、非 md、点开头、README 本身一律拒绝。"""
    rel = str(name or '').strip()
    if not rel:
        raise ValueError('file 必填：记忆根相对 .md 路径')
    if len(rel) > 200:
        raise ValueError('file 过长（上限 200 字符）')
    if not rel.endswith('.md') or rel.startswith('/') or rel.startswith('.') or '\\' in rel:
        raise ValueError(f'file 必须是记忆根相对路径的 .md 文件: {rel!r}')
    if '..' in rel.split('/'):
        raise ValueError(f'file 不得含 .. 路径段: {rel!r}')
    rel = pathlib.PurePosixPath(rel).as_posix()
    if rel == 'README.md':
        raise ValueError('README.md 是登记簿本体，走 section/label 由本接口维护，不接受直接写')
    path = (pathlib.Path(root) / rel).resolve()
    if root.resolve() not in path.parents:
        raise ValueError(f'file 越出记忆根: {rel!r}')
    return rel, path


def _frontmatter(meta):
    lines = ['---']
    for key in ('name', 'description', 'aliases', 'type', 'scope', 'status', 'confidence',
                'hits', 'last_hit', 'superseded_by', 'related', 'pinned', 'created', 'updated'):
        value = str(meta.get(key) or '').replace('\n', ' ').strip()
        if value:
            lines.append(f'{key}: {value}')
    lines.append('---')
    return '\n'.join(lines) + '\n\n'


def _readme_register(text, rel, label, section=None):
    """在 README.md 登记一行；已有该文件条目就原样返回。"""
    if re.search(r'\]\(%s\)' % re.escape(rel), text):
        return text, False
    line = f'- [{pathlib.PurePosixPath(rel).stem}]({rel}) — {label}'
    lines = text.rstrip('\n').split('\n')
    if section:
        head = f'## {section}'.strip()
        start = next((i for i, row in enumerate(lines) if row.strip() == head), None)
        if start is None:
            raise ValueError(f'README.md 没有 section: {section!r}')
        end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith('## ')), len(lines))
        last = max((i for i in range(start + 1, end) if lines[i].strip()), default=None)
        if last is None:
            lines[start + 1:start + 1] = ['', line]
        else:
            lines.insert(last + 1, line)
        return '\n'.join(lines) + '\n', True
    lines.extend(['', line])
    return '\n'.join(lines) + '\n', True


def write(payload, root=None):
    """POST /v1/memory/write：按结构化字段落一份记忆（frontmatter + 正文 + README 登记）。

    mode=upsert 覆盖正文（created 保留原值）；mode=append 追加到正文末尾（流水类条目）。
    写完立刻跑 verify：机械规则不过就回滚原文件并把失败项抛回，仓库不会留下半成品。
    """
    root = pathlib.Path(root or ROOT).resolve()
    if not isinstance(payload, dict):
        raise ValueError('请求体必须是 JSON 对象')
    rel, path = _safe_rel(payload.get('file'), root)
    mode = str(payload.get('mode') or 'upsert').strip().lower()
    if mode not in ('upsert', 'append', 'meta'):
        raise ValueError('mode 只能是 upsert / append / meta')
    kind = str(payload.get('type') or '').strip() or 'note'
    if kind not in _KNOWN_TYPES:
        raise ValueError(f'type={kind!r}，应在 {sorted(_KNOWN_TYPES)}')
    before = path.read_text(encoding='utf-8', errors='replace') if path.is_file() else None
    old_meta, old_body = _parse_frontmatter(before) if before else ({}, '')
    body = str(payload.get('body') or '').strip()
    if mode == 'meta':
        # 只改 frontmatter（补 aliases、修摘要）：正文原样保留，避免为补一个别称把整篇重新粘一遍
        if not before or not old_body.strip():
            raise ValueError('mode=meta 只能用于已存在的记忆文件')
        body = old_body.strip()
    elif not body:
        raise ValueError('body 必填：记忆正文')
    name = str(payload.get('name') or '').strip() or old_meta.get('name') or path.stem
    description = str(payload.get('description') or '').strip() or old_meta.get('description', '')
    if not description:
        raise ValueError('description 必填：一句话摘要（检索与 README 都靠它）')
    if mode == 'append' and old_body.strip():
        body = old_body.strip() + '\n\n' + body
    if kind in ('feedback', 'project') and not ('**Why:**' in body and '**How to apply:**' in body):
        raise ValueError('type=feedback/project 的正文需要 **Why:** 与 **How to apply:** 两段')
    aliases = parse_aliases(payload.get('aliases'))
    if not aliases:
        aliases = parse_aliases(old_meta.get('aliases'))
    if len(aliases) > 12:
        raise ValueError('aliases 最多 12 条（别名是检索入口，不是同义词库）')
    too_long = [a for a in aliases if len(a) > 30]
    if too_long:
        raise ValueError('aliases 每条最多 30 字（过长会变成缩略段落，检索只会误命中）: ' + ','.join(too_long[:3]))

    # 生命周期字段：老文件不写就没有，写才出现；供巩固阶段判失效、降权与断链
    status = str(payload.get('status', old_meta.get('status')) or '').strip().lower()
    if status and status not in _KNOWN_STATUS:
        raise ValueError(f'status={status!r}，应在 {sorted(_KNOWN_STATUS)}')
    confidence = payload.get('confidence', old_meta.get('confidence'))
    if confidence not in (None, ''):
        try:
            confidence = float(confidence)
        except (TypeError, ValueError):
            raise ValueError('confidence 必须是 0..1 的数字') from None
        if not 0 <= confidence <= 1:
            raise ValueError('confidence 必须在 0..1 之间')
        confidence = f'{confidence:g}'
    else:
        confidence = ''
    hits = payload.get('hits', old_meta.get('hits'))
    if hits not in (None, ''):
        try:
            hits = int(hits)
        except (TypeError, ValueError):
            raise ValueError('hits 必须是非负整数') from None
        if hits < 0:
            raise ValueError('hits 必须是非负整数')
    else:
        hits = ''
    last_hit = str(payload.get('last_hit', old_meta.get('last_hit')) or '').strip()[:10]
    if last_hit:
        try:
            datetime.date.fromisoformat(last_hit)
        except ValueError:
            raise ValueError('last_hit 必须是 YYYY-MM-DD') from None

    def _md_ref(value, field):
        ref = str(value or '').strip()
        if not ref:
            return ''
        if (not ref.endswith('.md') or ref.startswith('/') or '\\' in ref
                or '..' in ref.split('/')):
            raise ValueError(f'{field} 必须是记忆根相对 .md 路径: {ref!r}')
        return ref

    superseded_by = _md_ref(payload.get('superseded_by', old_meta.get('superseded_by')),
                            'superseded_by')
    related = parse_aliases(payload.get('related') or old_meta.get('related'))
    related = [_md_ref(item, 'related') for item in related]
    if len(related) > 12:
        raise ValueError('related 最多 12 条')
    pinned = payload.get('pinned', old_meta.get('pinned'))
    pinned = str(pinned).lower() in ('1', 'true', 'yes') if pinned is not None else False

    meta = {'name': name, 'description': description, 'aliases': ', '.join(aliases), 'type': kind,
            'scope': str(payload.get('scope') or '').strip() or old_meta.get('scope', '') or 'global',
            'status': status, 'confidence': confidence, 'hits': hits, 'last_hit': last_hit,
            'superseded_by': superseded_by, 'related': ', '.join(related),
            'pinned': 'true' if pinned else '',
            'created': old_meta.get('created') or _today(), 'updated': _today()}
    text = _frontmatter(meta) + body + '\n'
    label = str(payload.get('label') or '').strip() or description[:40]
    readme = root / 'README.md'
    readme_before = readme.read_text(encoding='utf-8', errors='replace') if readme.is_file() else '# memory/README.md\n'
    readme_after, registered = _readme_register(
        readme_before, rel, label, str(payload.get('section') or '').strip() or None)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')
    if registered:
        readme.write_text(readme_after, encoding='utf-8')
    result = verify({'files': [rel]}, root=root)
    if not result['ok']:
        failed = [f"{c['rule']}: {c.get('detail') or ''}" for it in result['items'] for c in it['checks'] if not c['ok']]
        if before is None:
            path.unlink(missing_ok=True)
        else:
            path.write_text(before, encoding='utf-8')
        if registered:
            readme.write_text(readme_before, encoding='utf-8')
        raise ValueError('机械校验未过，已回滚: ' + '；'.join(failed))
    return {'ok': True, 'file': rel, 'mode': mode, 'created': meta['created'],
            'updated': meta['updated'], 'bytes': len(text.encode('utf-8')),
            'readmeRegistered': registered, 'verify': result,
            'verdict': 'ok=true 只代表机械规则全过；内容正确性仍由 AI 自查'}


def verify(payload, root=None):
    """POST /v1/memory/verify：机械规则校验刚写的记忆文件（不判断内容对错）。"""
    root = pathlib.Path(root) if root else ROOT
    files = payload.get('files') if isinstance(payload, dict) else None
    if not isinstance(files, list) or not (1 <= len(files) <= 20):
        raise ValueError('files 必须是 1..20 个记忆文件名的数组')
    items = []
    all_ok = True
    for name in files:
        name = str(name or '').strip()
        checks = []
        if (not name.endswith('.md') or name.startswith('/') or name.startswith('.')
                or '..' in name.split('/') or '\\' in name):
            raise ValueError(f'files 条目必须是记忆根相对路径的 .md 文件: {name!r}')
        path = (root / name).resolve()
        try:
            rel = path.relative_to(root.resolve())
        except ValueError:
            raise ValueError(f'files 条目越出记忆根: {name!r}') from None
        if not path.is_file():
            items.append({'file': name, 'ok': False, 'checks': [{'rule': 'exists', 'ok': False,
                                                                'detail': '文件不存在'}]})
            all_ok = False
            continue
        text = path.read_text(encoding='utf-8', errors='replace')
        try:
            meta, body = _parse_frontmatter(text)
        except Exception:
            meta, body = {}, text
        checks.append({'rule': 'exists', 'ok': True})
        missing = [k for k in _REQUIRED_META if not str(meta.get(k) or '').strip()]
        checks.append({'rule': 'frontmatter-required', 'ok': not missing,
                       'detail': ('缺少字段: ' + ','.join(missing)) if missing else None})
        checks.append({'rule': 'frontmatter-type', 'ok': meta.get('type') in _KNOWN_TYPES,
                       'detail': None if meta.get('type') in _KNOWN_TYPES else
                       f'type={meta.get("type")!r}，应在 {sorted(_KNOWN_TYPES)}'})
        needs_rules = meta.get('type') in ('feedback', 'project')
        has_rules = '**Why:**' in body and '**How to apply:**' in body
        checks.append({'rule': 'why-how-required',
                       'ok': (not needs_rules) or has_rules,
                       'detail': None if (not needs_rules) or has_rules else
                       'type=feedback/project 的正文需要 **Why:** 与 **How to apply:** 两段'})
        checked = None
        for line in text.splitlines():
            if line.startswith('updated:'):
                checked = line.split(':', 1)[1].strip()
                break
        today = time.strftime('%Y-%m-%d')
        checks.append({'rule': 'updated-today', 'ok': checked == today,
                       'detail': None if checked == today else f'updated={checked or "缺失"}，应为 {today}'})
        checks.append({'rule': 'body-nonempty', 'ok': bool(body.strip()),
                       'detail': None if body.strip() else '正文为空'})
        in_index = re.search(r'\]\(%s\)' % re.escape(rel.as_posix()),
                             _README_TEXT(root)) is not None
        checks.append({'rule': 'indexed-in-memory', 'ok': in_index,
                       'detail': None if in_index else '记忆根 README.md 没有该文件的条目'})
        ok = all(c['ok'] for c in checks)
        all_ok = all_ok and ok
        # aliases 是检索层的推荐项，不是格式硬约束：只给提示，不参与 ok 判定
        hints = []
        if not parse_aliases(meta.get('aliases')):
            hints.append('没有 aliases：用户换种说法（口语别称、项目代号、股票简称）搜不到这条')
        item = {'file': name, 'ok': ok, 'checks': [c for c in checks if c['rule'] != 'exists']}
        if hints:
            item['hints'] = hints
        items.append(item)
    return {'ok': all_ok, 'count': len(items), 'items': items,
            'verdict': 'ok=true 只代表机械规则全过；内容正确性仍由 AI 自查'}


def _README_TEXT(root):
    try:
        return (pathlib.Path(root) / 'README.md').read_text(encoding='utf-8', errors='replace')
    except OSError:
        return ''

def _readme_sections(root):
    """README.md 登记簿 → ({相对路径: ## 大分类}, [大分类顺序])。

    大分类就是登记簿的六个 ##：用户与协作方式 / 执行纪律 / 工程项目 / 投资决策 / 备考 / 登记流水。
    只认 `- [名字](file.md)` 这种登记行；没登记的文件不在映射里，调用方按空分类处理。
    """
    text = _README_TEXT(root)
    groups, order, current = {}, [], None
    for line in text.splitlines():
        if line.startswith('## '):
            current = line[3:].strip()
            if current and current not in order:
                order.append(current)
        elif current and line.startswith('- ['):
            found = re.search(r'\]\(([^)]+)\)', line)
            if found:
                groups[found.group(1).strip()] = current
    return groups, order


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
    raise ValueError('kind 必须是: doc / index / search')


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
