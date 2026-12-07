"""主张（claim）层：记忆的原子单位不是文件，是一条可独立判断、可独立失效的主张。

为什么要有这一层（2026-11-20 结论）：
- 文件既是存储单位又是检索单位，导致 36K 的长文把整篇相似度稀释到 0.166，查重永不触发；
  检索也只能答「哪篇像」，答不了「哪条说」。口语问法实测 top1 只有 6/10。
- 这里把文件降级成**容器**，正文按主张切块，每块带机器头（kind/since/check/links），
  检索、查重、失效、验证全部落在块上；文件仍可整篇读，README 登记照旧。

块格式（机器头是 markdown 注释，渲染时不可见）：

    <!-- claim: id=C-1a2b3c kind=judgment since=2026-11-10 links=C-9f8e7d -->
    ### 缩量极致＝阶段底，已被证伪
    正文……
    **Why:** ……
    **How to apply:** ……

字段：
- kind: fact（命令/接口可重新算出）/ judgment（判断、踩坑、用户原话）/ rule（必须机械执行的硬规则）/ state（时效状态）
- since: 这条主张从哪天开始成立（不是写入日）
- check: kind=fact 的验证命令，退出码 0 ＝ 仍然成立；缺省表示无验证器
- links: 逗号分隔的主张 ID，边由主张互指构成；`claim:` 头里不写 id 时按标题内容寻址

对外只有读 + 一处受控写（`set_links` 只改机器头的 links 字段）。迁移与新建记忆的切块走
`annotate()`，由 `memory.write` 与 `scripts/claims-migrate.py` 共用同一套规则。
"""
import hashlib
import math
import pathlib
import re
import unicodedata

from . import memory

MARK = re.compile(r'^[ \t]*<!--\s*claim:\s*(.*?)-->', re.M)
HEADING = re.compile(r'^#{2,4}\s+(.+?)\s*$', re.M)
FIELD = re.compile(r'([a-z][a-z-]*)=([^\s]+)')
KINDS = ('fact', 'judgment', 'rule', 'state')
# check 字段只作元数据保留：没有任何生产路径会执行它（2026-12-07 删掉只被测试调用的
# check_claim/run_checks——一个能按记忆正文里的字符串跑命令的能力，不该留在库里）。

# 切块与分类：正文 → 主张的机械规则（写入与迁移必须完全一致，否则同一段会切成两种东西）
JUDGMENT_WORDS = ('用户原话', '拍板', '踩坑', '证伪', '推翻', '改口', '纠偏', '教训',
                  '不准', '失效', '不要再', '别', '根因', '实测', '误判', '风险')
RULE_WORDS = ('必须', '一律', '不得', '禁止', '只允许', '硬规则', '红线', '只走')
FACT_HINTS = ('`GET ', '`POST ', '`/v1/', '`/api/', 'curl ', 'python ', 'bash ',
              'launchctl ', 'adb ', 'ffmpeg ')
DATE = re.compile(r'(20\d{2}-\d{2}-\d{2})')
BOLD_LEAD = re.compile(r'^\*\*(.{1,60}?)\*\*[：:]?')
HEAD = re.compile(r'^(#{2,4})\s+(.+?)\s*$', re.M)
FENCE = re.compile(r'^```.*?^```', re.M | re.S)
GENERIC = {'事实', '判断', '结论', '背景', '依据', '理由', '做法', '格式', '用法', '现状',
           '问题', '原因', '现象', '口径', '规则', '注意', '示例', 'After', 'Why'}


def claim_id(title):
    """内容寻址 ID：同一句主张在任何文件里都得到同一个 ID。"""
    norm = unicodedata.normalize('NFKC', str(title or '')).lower()
    norm = re.sub(r'[\W_]+', '', norm)
    return 'C-' + hashlib.sha1(norm.encode('utf-8')).hexdigest()[:6]


def _fields(raw):
    out = {}
    for key, value in FIELD.findall(raw or ''):
        if value != '-':
            out[key] = value
    return out


def parse_blocks(body):
    """正文 → 主张块列表。块头紧跟标题，块尾到下一个 claim 头（或一级/二级标题）为止。"""
    text = body or ''
    marks = list(MARK.finditer(text))
    blocks = []
    for i, mark in enumerate(marks):
        limit = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        tail = text[mark.end():limit]
        heading = HEADING.search(tail)
        if not heading or tail[:heading.start()].strip():
            continue                      # 块头孤悬：后面没跟标题，不算主张
        title = heading.group(1).strip()
        content = tail[heading.end():]
        cut = re.search(r'^##\s+', content, re.M)
        if cut:
            content = content[:cut.start()]
        fields = _fields(mark.group(1))
        blocks.append({
            'id': fields.get('id') or claim_id(title),
            'title': title,
            'kind': fields.get('kind') or 'judgment',
            'since': fields.get('since') or '',
            'check': fields.get('check') or '',
            'links': [x for x in (fields.get('links') or '').split(',') if x],
            'text': content.strip(),
            'start': mark.start(),
            'end': mark.end() + heading.end() + len(content),
        })
    return blocks


def claims_of(doc):
    """一篇记忆里的主张：补出处（文件、行号、是否已归档/被替换）。"""
    out = []
    for block in parse_blocks(doc.get('body') or ''):
        item = dict(block)
        item.pop('raw', None)
        item['file'] = doc['file']
        item['name'] = doc.get('name') or ''
        item['description'] = doc.get('description') or ''
        item['aliases'] = ' '.join(doc.get('aliases') or [])
        item['updated'] = doc.get('updated') or ''
        item['line'] = (doc.get('body') or '')[:block['start']].count('\n') + 1
        out.append(item)
    return out


def _docs(root):
    return [d for d in memory._index(pathlib.Path(root) if root else memory.ROOT)
            if d['file'] != 'README.md']


def index(root=None, include_archive=True):
    """全库主张索引（按文件顺序，确定性）。未迁移的段落不在其中，见 coverage()。

    include_archive=False 排除归档层：检索与补边只看现行口径，但写入查 ID 仍要看到全库，
    免得归档里的标题与新写入撞 ID。
    """
    out = []
    for doc in _docs(root):
        if not include_archive and doc.get('layer') == 'archive':
            continue
        out.extend(claims_of(doc))
    return out


def coverage(root=None):
    """迁移进度：还有多少篇是「整篇搬运」而不是主张。巩固班次按这个数报账。"""
    docs = _docs(root)
    files = claims = paragraphs = covered = 0
    unmigrated = []
    for doc in docs:
        body = doc.get('body') or ''
        blocks = parse_blocks(body)
        spans = [(b['start'], b['end']) for b in blocks]
        for para in re.finditer(r'[^\n]+(?:\n(?!\n)[^\n]+)*', body):
            if not para.group().strip() or re.match(r'^#{1,4}\s', para.group()):
                continue          # 标题行不是主张本体，不计入未覆盖
            paragraphs += 1
            if any(s <= para.start() < e for s, e in spans):
                covered += 1
        if blocks:
            files += 1
            claims += len(blocks)
        else:
            unmigrated.append(doc['file'])
    return {'files': len(docs), 'migratedFiles': files, 'claims': claims,
            'paragraphs': paragraphs, 'coveredParagraphs': covered,
            'unmigratedFiles': unmigrated}


# ---- 检索：返回主张，不返回整篇 ----

def _idf(claims):
    """全库都出现的词（「守护」「用户」）自动降权，剩下的才是能定位一条主张的词。"""
    df = {}
    for claim in claims:
        for tok in set(memory.tokens_for(claim['title'] + ' ' + claim['text'])):
            df[tok] = df.get(tok, 0) + 1
    total = max(1, len(claims))
    return {tok: math.log(1 + total / n) for tok, n in df.items()}


def search(query, limit=5, root=None):
    """主张级检索：标题权重 3、出处（文件名/摘要/别名）1.5、正文 1，正文按长度归一回。

    只按正文算分会让 200 字的长主张永远压过一句精准短句；把出处也计入，
    「错题本怎么算的」才能落到 practice-wrong-book 那条，而不是别篇偶尔提到错题本的段落。
    """
    toks = memory.tokens_for(query)
    if not toks:
        raise ValueError('q 不能为空（检索需给出词元）')
    items = index(root, include_archive=False)
    idf = _idf(items)
    hits = []
    for claim in items:
        title = claim['title'].lower()
        meta = ' '.join([claim['file'].rsplit('.', 1)[0].replace('-', ' '),
                         claim.get('name') or '', claim.get('description') or '',
                         claim.get('aliases') or '']).lower()
        body = claim['text'].lower()
        # 正文越长，同样命中数越不稀奇：按 sqrt 长度打折
        damp = (1 + len(body) / 600) ** 0.5
        score = 0.0
        matched = []
        for tok in toks:
            weight = idf.get(tok, 1.0)
            if tok in title:
                score += 3 * weight
                matched.append(tok)
            elif tok in meta:
                score += 1.5 * weight
                matched.append(tok)
            elif tok in body:
                score += weight / damp
                matched.append(tok)
        if score <= 0:
            continue
        hits.append({
            'id': claim['id'], 'title': claim['title'], 'kind': claim['kind'],
            'file': claim['file'], 'line': claim['line'],
            'since': claim['since'], 'links': claim['links'],
            'score': round(score, 2), 'matched': matched[:6],
            'text': claim['text'][:memory.SNIPPET_CHARS * 3],
        })
    # 路由：先用文件级检索给篇排序，再在每篇里取最匹配的一条主张。
    # 原因（实测 2026-11-20）：只按主张打分，长文被切碎后整篇会「消失」——
    # 「App 首页那五个格子」的答案分散在多条里，单条都拼不过别篇的巧合命中。
    # 文件级排序保证「先找到对的篇」，主张级打分保证「返回的是对的那条」。
    route = {}
    routed = memory.search_docs(query, 30, root=root)['hits']
    for position, doc in enumerate(routed):
        route[doc['file']] = position
    best = {}
    for hit in hits:
        current = best.get(hit['file'])
        if current is None or (hit['score'], hit['id']) > (current['score'], current['id']):
            best[hit['file']] = hit
    ordered = sorted(best.values(),
                     key=lambda h: (route.get(h['file'], 10 ** 6), -h['score'], h['id']))
    return {'query': query, 'tokens': len(toks), 'count': len(ordered[:limit]),
            'hits': ordered[:limit], 'scanned': len(items),
            'filesRanked': len(routed)}


# ---- 边与断链 ----

def graph(root=None):
    """主张互指图：边数、断链（links 指向不存在的 ID）、孤点。"""
    claims = index(root)
    known = {c['id'] for c in claims}
    edges, broken = [], []
    for claim in claims:
        for target in claim['links']:
            edges.append({'from': claim['id'], 'to': target})
            if target not in known:
                broken.append({'from': claim['id'], 'to': target, 'file': claim['file']})
    out_deg, in_deg = {}, {}
    for edge in edges:
        out_deg[edge['from']] = out_deg.get(edge['from'], 0) + 1
        in_deg[edge['to']] = in_deg.get(edge['to'], 0) + 1
    isolated = [c['id'] for c in claims if not out_deg.get(c['id']) and not in_deg.get(c['id'])]
    return {'claims': len(claims), 'edges': len(edges), 'broken': broken,
            'isolated': isolated, 'isolatedCount': len(isolated)}


# ---- 写边：只改 claim 头的 links 字段，正文一字不动 ----

def link_adjacent(root=None, max_pairs=12, soft_cap=4):
    """同篇相邻主张互连：同一篇里挨着的两条本来就是一条线索，这类边是白送的。

    实测 2026-12-08：跨篇信号（余弦/稀有词）一晚只能连十几对，而同篇相邻有 173 对，
    补边永远追不上写入。相邻边不靠相似度，机械可判。
    soft_cap：某条已有这么多边就不再加，免得把位置占满、后面真正跨篇的边连不进去。
    """
    root = pathlib.Path(root) if root else memory.ROOT
    pairs = 0
    edges = 0
    files = 0
    for doc in _docs(root):
        if doc.get('layer') == 'archive':
            continue
        blocks = parse_blocks(doc.get('body') or '')
        mapping = {}
        for left, right in zip(blocks, blocks[1:]):
            if pairs >= max_pairs:
                break
            if right['id'] in left['links'] or left['id'] in right['links']:
                continue
            if len(left['links']) >= soft_cap or len(right['links']) >= soft_cap:
                continue
            mapping.setdefault(left['id'], []).append(right['id'])
            mapping.setdefault(right['id'], []).append(left['id'])
            pairs += 1
        if not mapping:
            continue
        try:
            edges += set_links(doc['file'], mapping, root=root)['added']
            files += 1
        except (OSError, ValueError):
            continue
        if pairs >= max_pairs:
            break
    return {'pairs': pairs, 'edges': edges, 'files': files}


def split_fat_claims(root=None, limit=None, max_files=5):
    """把超长且能按段落拆开的主张拆成多条：只加机器头与标题，正文一字不改。

    只拆「多段落」的主张：单段长文（实测 61 条超长里 51 条）要拆只能重写，那是判断题，
    交回给人；多段落的能机械拆，拆完检索粒度立刻变细。含代码块的不拆——按空行切会把围栏切开。
    第一条沿用原标题与原 ID（保住指向它的边），其余各段按 title_of 取标题。
    """
    root = pathlib.Path(root) if root else memory.ROOT
    limit = int(limit or memory.CLAIM_CHARS)
    today = __import__('datetime').date.today().isoformat()
    report = []
    for doc in _docs(root):
        if len(report) >= max_files:
            break
        body = doc.get('body') or ''
        fat = [b for b in parse_blocks(body)
               if len(b['text']) > limit and '```' not in b['text']]
        if not fat:
            continue
        new_body, changed = body, []
        for block in reversed(fat):          # 从后往前改，前面的偏移不受影响
            units = _para_units(block['text'])
            if len(units) < 2:
                continue
            others = {b['id'] for b in parse_blocks(new_body)} - {block['id']}
            used = set(others)
            fields = {'id': block['id'], 'kind': block['kind'], 'since': block['since'],
                      'check': block['check'], 'links': ','.join(block['links']) or '-'}
            pieces = [_header(fields) + '\n### ' + _clean(block['title']) + '\n'
                      + units[0][1].rstrip() + '\n']
            used.add(block['id'])
            for title, text, _level in units[1:]:
                pieces.append(render(title, text, kind_of(text),
                                     since_of(text, block['since'] or today), '###', used))
            rendered = '\n'.join(pieces)
            # 内容守恒：拆条只该加机器头与标题，原正文的每一行都必须还在
            if any(ln.strip() and ln.strip() not in rendered for ln in block['text'].splitlines()):
                continue
            new_body = new_body[:block['start']] + rendered + new_body[block['end']:]
            changed.append({'title': block['title'][:24], 'chars': len(block['text']),
                            'into': len(units)})
        if not changed:
            continue
        try:
            memory.write({'file': doc['file'], 'body': new_body, 'mode': 'upsert',
                          'lenient': True, 'allowDuplicate': True}, root=root)
        except (OSError, ValueError, memory.MemoryFull) as exc:  # noqa: PERF203 — 单篇失败不影响其余
            report.append({'file': doc['file'], 'skipped': str(exc)[:100]})
            continue
        report.append({'file': doc['file'], 'split': changed})
    return report


def set_links(file, links_by_id, root=None, max_links=8):
    """给指定主张补 links（双向边由调用方成对给）。返回 {added, skipped, missing}。

    唯一会改文件的函数，且只动机器头这一行：正文、标题、frontmatter 都不碰。
    巩固班次用它补边；人工改边照旧直接改 md 也可以。
    """
    root = pathlib.Path(root) if root else memory.ROOT
    path = root / file
    text = path.read_text(encoding='utf-8')
    added = skipped = 0
    missing = []
    for cid, targets in links_by_id.items():
        wanted = [t for t in dict.fromkeys(targets) if t and t != cid]
        if not wanted:
            skipped += 1
            continue
        for mark in MARK.finditer(text):
            if _fields(mark.group(1)).get('id') != cid:
                continue
            old = _fields(mark.group(1)).get('links') or ''
            merged = list(dict.fromkeys([x for x in old.split(',') if x] + wanted))[:max_links]
            if merged == [x for x in old.split(',') if x]:
                skipped += 1
                break
            fields = dict(_fields(mark.group(1)))
            fields['links'] = ','.join(merged)
            order = ['id', 'kind', 'since', 'check', 'links']
            head = ' '.join(f'{k}={fields[k]}' for k in order if k in fields)
            text = text[:mark.start()] + f'<!-- claim: {head} -->' + text[mark.end():]
            added += len(merged) - len([x for x in old.split(',') if x])
            break
        else:
            missing.append(cid)
    if added:
        path.write_text(text, encoding='utf-8')
    return {'added': added, 'skipped': skipped, 'missing': missing}


# ---------------------------------------------------------------- 切块与渲染（写入/迁移共用）
def _outside_fences(body):
    """返回不在围栏代码块里的区段，标题只在这些区段里算数（模板里的 ### 不是小节）。"""
    spans, last = [], 0
    for fence in FENCE.finditer(body):
        spans.append((last, fence.start()))
        last = fence.end()
    spans.append((last, len(body)))
    return spans


def _heads(body):
    out = []
    for start, end in _outside_fences(body):
        for match in HEAD.finditer(body, start, end):
            out.append(match)
    return out


def _clean(text):
    flat = re.sub(r'^[\s#>*\-]+', '', text.strip())
    flat = flat.replace('**', '')
    flat = re.sub(r'[\s*]+$', '', flat)
    return re.sub(r'\s+', ' ', flat).strip()


def title_of(text):
    lead = BOLD_LEAD.match(text.strip())
    if lead:
        candidate = _clean(lead.group(1)).strip('：:')
        if len(candidate) >= 4 and candidate not in GENERIC:
            return candidate
    flat = _clean(FENCE.sub(' ', text))
    cut = re.split(r'[。！？；;：:]', flat, maxsplit=1)[0].strip('*` ')
    if len(cut) < 4:                       # 「界面：…」这类短引导语不足以定位，取整句
        cut = re.split(r'[。！？；;]', flat, maxsplit=1)[0]
    return (cut[:40] + '…') if len(cut) > 40 else cut


def title_for(heading, text):
    """小节标题太泛（「事实」「结论」）时补上正文首句，否则几十条主张会撞成同一个 ID。

    带括号/限定的长标题（「事实（2026-11-18 复核；120 日窗口…）」）本身有信息，
    原样保留——把括号里的口径丢掉等于删正文（2026-11-20 实测丢过「缩量口径」定义）。
    """
    title = _clean(heading)
    bare = re.split(r'[（(：:]', title)[0].strip()
    if title and len(title) >= 6:
        return title
    if not title or bare in GENERIC or len(title) < 4:
        body = _clean(text).split('\n')[0]
        tail = re.split(r'[。！？；;]', body, maxsplit=1)[0]
        tail = (tail[:24] + '…') if len(tail) > 24 else tail
        return f'{bare}：{tail}' if tail else (title or bare)
    return title


def kind_of(text):
    if any(word in text for word in RULE_WORDS):
        return 'rule'
    if any(word in text for word in JUDGMENT_WORDS):
        return 'judgment'
    if any(hint in text for hint in FACT_HINTS):
        return 'fact'
    return 'judgment'


def since_of(text, fallback):
    found = DATE.findall(text)
    return found[0] if found else fallback


def _para_units(text):
    """段落级切块：`**Why:**`/`**How to apply:**` 并入上一条，分隔线不算主张。"""
    units = []
    for para in [p.strip() for p in re.split(r'\n\s*\n', text) if p.strip()]:
        if re.fullmatch(r'[-*_=\s]{3,}', para):
            continue
        if units and (para.startswith('**Why:**') or para.startswith('**How to apply:**')):
            units[-1][1] += '\n\n' + para
            continue
        units.append([title_of(para), para, ''])
    return units


def split_units(body):
    """正文 → [(标题, 正文, 标题级别)]。小节标题切块，首个标题之前的导语按段落切块。"""
    heads = _heads(body)
    units = []
    if heads:
        units.extend(_para_units(body[:heads[0].start()]))   # 导语不能丢：它常是最重要的判断
        for i, head in enumerate(heads):
            stop = heads[i + 1].start() if i + 1 < len(heads) else len(body)
            text = body[head.end():stop].strip()
            units.append([title_for(head.group(2), text), text, head.group(1)])
    else:
        units = _para_units(body)
    return units


def _header(fields):
    order = ['id', 'kind', 'since', 'check', 'links']
    return '<!-- claim: ' + ' '.join(f'{k}={fields[k]}' for k in order if k in fields) + ' -->'


def render(title, text, kind, since, level='###', used=None):
    cid = claim_id(title)
    if used is not None:
        if cid in used:      # 同篇同 ID：用正文再散列一次，避免两条不同主张共用一个 ID
            cid = claim_id(title + '·' + _clean(text)[:40])
        used.add(cid)
    head = f'{_header({"id": cid, "kind": kind, "since": since, "links": "-"})}\n' \
           f'{level or "###"} {_clean(title)}\n'
    return head + text.rstrip() + '\n'


def dedupe_ids(body):
    """同一文件里撞 ID 时，按正文重散列：ID 必须唯一，否则边和验证器会指错条。"""
    seen, out, last = set(), [], 0
    for mark in MARK.finditer(body):
        fields = _fields(mark.group(1))
        cid = fields.get('id')
        if not cid or cid not in seen:
            seen.add(cid)
            continue
        fields['id'] = claim_id(cid + '·' + _clean(body[mark.end():mark.end() + 80]))
        seen.add(fields['id'])
        out.append(body[last:mark.start()] + _header(fields))
        last = mark.end()
    if not out:
        return body
    out.append(body[last:])
    return ''.join(out)


def annotate(body, since=None, used=None):
    """给未切块的正文补机器头；已带机器头的正文只做 ID 去重，不再重切。

    写入路径必须走这里，否则新记忆永远是「整篇搬运」，主张层的检索与查重第二天就不准了。
    """
    body = str(body or '')
    # 只认「独占一行」的机器头：正文里讲格式时常会内联引用 `<!-- claim: … -->`，
    # 那不是已有主张头，按它判重会让整段永远不切块（2026-11-20 实测踩到）。
    if re.search(r'(?m)^\s*<!--\s*claim:', body):
        return dedupe_ids(body)
    if not body.strip():
        return body
    since = since or __import__('datetime').date.today().isoformat()
    # 文件级 H1 是篇名，不是主张：留在所有 claim 头之前。
    h1, rest = '', body
    found = re.match(r'\s*(#\s+[^\n]+\n)', body)
    if found:
        h1 = found.group(1).strip() + '\n\n'
        rest = body[found.end():]
    units = split_units(rest)
    if not units:
        return body
    used = used if used is not None else set()
    chunks = [render(title, text, kind_of(text), since_of(text, since), level, used)
              for title, text, level in units]
    rendered = h1 + '\n'.join(chunks)
    # 内容守恒：切块只该加机器头与标题，原正文的每一行都必须还在。
    for line in rest.splitlines():
        if line.strip() and line.strip() not in rendered:
            return body          # 有任何一行丢失就退回原文，宁可不切也不丢正文
    return rendered
