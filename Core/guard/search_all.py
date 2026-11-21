"""统一检索实现（`GET /v1/search/all` 与 `GET /api/v1/search/all`）：把点名的那一类内容里命中的几段摆出来。

工具面（`guard_search` 与 `/v1/search/all`）必须给 `source`：一次只查一类，不把全源全捞进上下文。
管理面 `/api/v1/search/all` 省略 `source` 时仍查全源（App 首页按来源分组展示，各自有折叠）。

记忆正文也走这里（`file=` / `kind=index`），agent 侧不需要第二个检索工具。

全源与取全文的方式：

| 源 | 内容 | ref 怎么用 |
| --- | --- | --- |
| 文档 | `assets/Document/*.md`（开发规范、工程细则、设计规范） | `docs.get(id)` / App 段页 |
| 记忆 | `knowledge/*.md`（长期记忆，不含 README） | 同一个工具：`guard_search(file='x.md')` |
| 代码 | `Core/`、`agents/`、`Project/`、`assets/skill/` 的源码文件 | 按 ref 里的路径直接读那一份 |
| 组件 | `assets/components.json`（登记表生成索引） | `components.get(name)` / App 组件页 |
| 技能 | `assets/skill/<name>/SKILL.md` | `skill.get(name)` |
| 接口文档 | `assets/api-docs/*.md`（按 `<!-- route: -->` 切块） | `api_doc.get(module)` |
| 工具 | 工具面 45 条能力（名字、用途、参数） | `system.help` 的菜单（`module=` 点名取一组） |

口径：
- 文档、组件沿用各自已有检索（都是空白拆词 AND）；记忆、代码、技能、接口文档、工具在这里统一按「每个词都要出现」筛。
- 代码源由 `code_index` 现算（扫一遍约 10 MB，按 mtime 复用），禁扫区不进索引；一个文件只回一条，
  带命中的行号与那几行正文，够判断是不是要找的地方，就不用整仓 grep。
- 每条默认只回命中的标题、副标题、片段与 `ref`（L2），`body` 留空并提示 `detail=true`；
  传 `detail=true`（App/管理面）才带这一段正文（超 2600 字截断；接口文档单条放宽到 4000 字）。
  带 `ref` 告诉调用方要全文去哪儿取；全源各回至多 `perSource` 条，避免一次塞满上下文。
- 一次检索的总长度：精简档 4000 字、`detail=true` 12000 字封顶（按有命中的源平分，每源至少留 1 条），
  想看更多就调大 `perSource` 或收窄 `tags`。
- 单字符的英文/数字词直接忽略：拼音逐键输入（`hen l`）的 `l` 会命中所有英文标题，只会带来噪音。
- 工具与接口文档是「怎么调用」，不是内容本体；按需在 `groups` 里取，不要当成答案。
- `source` 收到某一源或多源（`source=memory`、`source=doc,skill`，也认中文标签）；
  经 MCP 工具与 `/v1/search/all` 调用时必须给，未知类型直接报错，不静默回空——精确查找要的是「查错了告诉我」。
- `tags` 按标签**同时**收窄（AND）：`tags=表单,交互` 或 q 里写 `#表单 #交互`，两者等价可混用；
  标签登记在 `assets/search-tags.json`（`<source>:<id>` → 标签数组），改文件即生效。
  标签只用于收窄，q 里至少要有一个检索词。
- 全源共用一套关联度排序：标题就是检索词 > 标题包含 > 副标题 > 标签 > 片段 > 正文出现次数；
  搜「按钮」时标题是「按钮」的排第一，标题只含「按钮」的其次，正文顺带提一句的靠后。
- 文档与记忆另外按各自置信度（段权重、记忆检索分）砍弱命中：不到首条 40% 的不回（至少留 1 条），
  免得「顺带提了一句」的内容挤占上下文；想看全的显式把 `perSource` 调大。
"""
import json
import pathlib
import re

from . import code_index, components, config, documents, memory

# 固定顺序：先规范与记忆（讲「怎么做」），再代码/组件/技能（能直接用），最后接口与工具（怎么调）。
SOURCES = ('doc', 'memory', 'code', 'component', 'skill', 'api', 'tool')
LABELS = {'doc': '文档', 'memory': '记忆', 'code': '代码', 'component': '组件',
          'skill': '技能', 'api': '接口文档', 'tool': '工具'}

# source 参数认常见写法，省得调用方回头查枚举；最终一律落到 SOURCES 的键
SOURCE_ALIASES = {
    'docs': 'doc', 'document': 'doc', 'documents': 'doc',
    'memories': 'memory', 'mem': 'memory', 'mems': 'memory',
    'codes': 'code', 'source': 'code', 'src': 'code', 'file': 'code', 'files': 'code',
    '源码': 'code', '代码': 'code',
    'components': 'component', 'comp': 'component',
    'skills': 'skill',
    'apis': 'api', 'api-doc': 'api', 'api_doc': 'api', 'apidoc': 'api',
    'tools': 'tool', 'tool-list': 'tool',
}

# 正文按节回整节：2026-11-16 实测 83 条命中里 68 条整节 ≤2600 字，卡 1200 会截掉
# 8/46 条，逼 AI 再按 ref 取一次，而取一次整篇 7KB+ 远贵于当场给全。超 2600 的才截。
BODY_MAX = 2600
# 接口文档一条就是「怎么调」的全部：参数表 + 示例常超 2600 字，截断后 AI 拿到的是半截表。
# 单独放宽到 4000（现有最长一条约 3100 字），仍按 perSource 限条数。
API_BODY_MAX = 4000
SNIPPET_MAX = 160

# 弱命中截断：低于首条 40% 的「顺带提过一句」不回，免得挤掉真正要看的那段。
STRONG_RATIO = 0.4

# 关联度（全源同一套）：标题就是检索词 > 标题包含 > 副标题 > 标签 > 片段 > 正文出现次数。
# 档差拉得开，搜「按钮」时标题叫「按钮」的永远排在只在用途里提一句的前面。
FIELD_WEIGHTS = {'title_exact': 40, 'title': 20, 'subtitle': 10,
                 'tag': 6, 'snippet': 4, 'body': 1}
BODY_HITS_MAX = 3

# 单次检索的总字符预算：全源全查时总量压到 12000 字，按有命中的源平分，各组从尾部裁；
# 裁掉的条数会写进 warnings（此前无声丢弃，AI 不知道还有结果被砍）。
# 想看某源更多就 source 收窄或调大 perSource，不收窄必然被这条兜住。
TOTAL_CHARS = 12000
LIGHT_CHARS = 4000

_ROUTE = re.compile(r'<!--\s*route:\s*([A-Z]+)\s+(\S+)\s*-->')
_HEADING = re.compile(r'^#{1,3} ')
_TITLE = re.compile(r'^# (.+)$', re.M)


def parse_sources(raw):
    """把 `source` 参数规整成 SOURCES 顺序的子集；空/未给回全部全源。

    接受：`memory`、`doc,skill`、`["doc", "skill"]`、重复参数、中文标签（记忆/接口文档…）。
    未知类型抛 ValueError 并带上可选值——精确查找时静默回空比报错更难查。
    """
    if isinstance(raw, str):
        raw = [raw]
    wanted, unknown = set(), []
    for item in raw or ():
        for token in str(item).replace('，', ',').split(','):
            token = token.strip()
            if not token:
                continue
            key = token.lower() if token.lower() in SOURCES else SOURCE_ALIASES.get(token.lower())
            if key is None:
                key = next((k for k, label in LABELS.items() if label == token), None)
            if key is None:
                unknown.append(token)
            else:
                wanted.add(key)
    if unknown:
        allowed = '、'.join(f'{key}（{LABELS[key]}）' for key in SOURCES)
        raise ValueError(f"不认识的检索类型：{'、'.join(unknown)}；可选 {allowed}")
    return tuple(key for key in SOURCES if not wanted or key in wanted)


def _tag_file():
    return pathlib.Path(config.SEARCH_TAGS_FILE)


_TAG_CACHE = {'sig': None, 'map': {}}


def _tag_map():
    """读标签登记：`{"tags": {"doc:设计规范": ["界面","规范"], ...}}`。

    按 mtime+size 缓存，改文件下一次检索即生效；文件缺失或坏了就当没有标签，不影响其余检索。
    """
    path = _tag_file()
    try:
        stat = path.stat()
    except OSError:
        return {}
    sig = (str(path), stat.st_mtime_ns, stat.st_size)  # 带上路径，免得换文件撞上同一签名
    if _TAG_CACHE.get('sig') == sig:
        return _TAG_CACHE['map']
    out = {}
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        raw = data.get('tags') if isinstance(data, dict) else {}
        for key, values in (raw or {}).items():
            source, _, ident = str(key).partition(':')
            if source not in SOURCES or not ident.strip() or not isinstance(values, list):
                continue
            tags = []
            for value in values:
                tag = str(value).strip().lower()
                if tag and tag not in tags:
                    tags.append(tag)
            if tags:
                out[f'{source}:{ident.strip()}'] = tags
    except (OSError, ValueError, AttributeError):
        out = {}
    _TAG_CACHE.update(sig=sig, map=out)
    return out


def _tags_for(source, ident, tag_map):
    return tag_map.get(f'{source}:{ident}', [])


def parse_tags(raw):
    """把 tags 参数规整成小写去重的标签列表；逗号/顿号/中文逗号都能分隔，可重复给。"""
    if isinstance(raw, str):
        raw = [raw]
    out = []
    for item in raw or ():
        for token in re.split(r'[,，、]', str(item)):
            tag = token.strip().lstrip('#').strip().lower()
            if tag and tag not in out:
                out.append(tag)
    return out


def _split_query(query):
    """q 里 `#标签` 单独拿出来当标签过滤（`# 表单` 这种分开写的不算），其余按空白拆词。"""
    terms, tags = [], []
    for raw in (query or '').split():
        token = raw.strip()
        if not token:
            continue
        if token.startswith('#'):
            tag = token.lstrip('#').strip().lower()
            if tag:
                tags.append(tag)
            continue
        terms.append(token.lower())
    return terms, tags


def _drop_noise_terms(terms):
    """丢掉单字符的英文/数字词：App 逐键输入拼音时 `hen l` 的 `l` 会命中所有英文标题。

    中文单字（字、图、表）是有效检索词，照留。
    """
    return [term for term in terms if len(term) > 1 or not term.isascii()]


def _hit_chars(hit):
    return len(json.dumps(hit, ensure_ascii=False))


def _fit_total(groups, budget=TOTAL_CHARS):
    """按源平分总字符预算，各组从尾裁（组内已按关联度降序），每组至少留 1 条。

    返回 (groups, dropped)：dropped 记被预算挤掉的条数，调用方要写进 warnings，
    否则 AI 只看得到留下的几条，不知道还有结果被砍。
    """
    if not groups or budget <= 0:
        return groups, 0
    share = max(budget // len(groups), 400)
    out, dropped = [], 0
    for group in groups:
        hits = list(group['hits'])
        size = sum(_hit_chars(hit) for hit in hits)
        while len(hits) > 1 and size > share:
            size -= _hit_chars(hits.pop())
            dropped += 1
        out.append(dict(group, count=len(hits), hits=hits))
    return out, dropped


def _clip(text, limit=BODY_MAX):
    text = (text or '').strip()
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + f'\n…（已截断，本节还有 {len(text) - limit} 字，全文按 ref 取）'


def _snippet(text, terms):
    """命中的那一行（没有就取首行），截到 160 字。"""
    for line in (text or '').splitlines():
        low = line.lower()
        if line.strip() and any(term in low for term in terms):
            return line.strip()[:SNIPPET_MAX]
    first = next((line.strip() for line in (text or '').splitlines() if line.strip()), '')
    return first[:SNIPPET_MAX]


def _sections(text):
    """按 1–3 级标题切段：[(heading, body)]；标题前的引言归 ('', 前言)。"""
    out, heading, buf = [], '', []
    for line in (text or '').splitlines():
        if _HEADING.match(line):
            if heading or any(part.strip() for part in buf):
                out.append((heading, '\n'.join(buf).strip()))
            heading, buf = line.lstrip('#').strip(), [line]
            continue
        buf.append(line)
    if heading or any(part.strip() for part in buf):
        out.append((heading, '\n'.join(buf).strip()))
    return out


def _has_content(body):
    """这一段除了标题行还有正文；只有标题的段（目录式）不能当命中内容回。"""
    return any(line.strip() and not _HEADING.match(line)
               for line in (body or '').splitlines())


def _best_section(text, terms):
    """命中最密的那一段（含标题行）；命中的只是标题、段里没正文时退到全文。

    记忆文档普遍是「# 标题 + ## 若干节」：词只出现在标题上时，命中段会是只有标题的空段，
    点进去就只剩一行标题——所以有正文的段优先，全篇只有标题才退到全文。
    """
    best, best_weight = None, -1
    fallback, fallback_weight = None, -1
    for heading, body in _sections(text):
        low = f'{heading}\n{body}'.lower()
        weight = sum(_mentions(term, low) for term in terms)
        if heading:
            weight += sum(4 * _mentions(term, heading.lower()) for term in terms)
        if weight > fallback_weight:
            fallback, fallback_weight = (heading, body), weight
        if _has_content(body) and weight > best_weight:
            best, best_weight = (heading, body), weight
    if best is not None:
        return best
    if fallback is not None:
        return '', text.strip()
    return '', text


def _hit(source, title, subtitle, snippet, body, ref, score=0, tags=(), body_max=BODY_MAX,
         extra=None, terms=()):
    # 全源统一按字段优先级重算分值，各源自带的权重只用来决定取哪几条，不再直接当关联度
    if terms:
        score = _relevance(terms, title, subtitle, tags, snippet, body)
    body_text = _clip(body, body_max)
    snippet_text = (snippet or '').strip()
    # 片段本来就是正文里的一行，正文已经带着它就别再回一份；正文被裁掉或不含片段时保留
    if snippet_text and body_text and snippet_text[:SNIPPET_MAX] in body_text:
        snippet_text = ''
    hit = {'source': source, 'label': LABELS[source], 'title': title, 'subtitle': subtitle,
           'snippet': snippet_text, 'body': body_text, 'ref': ref, 'score': score}
    if tags:
        hit['tags'] = list(tags)
    if extra:
        hit.update(extra)
    return hit


# 口语里的填充字：不承载检索意图，问句（「跑飞了怎么办」）靠它们才连成一句，
# 按二元组比对时要把含这些字的片段排除，否则「只差一个『怎么办』」就整条丢。
_FILLER_CHARS = set('的了着过吗呢吧啊呀嘛哦么怎什啥哪谁如何办用能可以要还又就都也才在了把被')


def _term_grams(term):
    """中文长词的比对单位：二元组，含填充字的片段先剔掉（剔空了就退回全量）。"""
    grams = [term[i:i + 2] for i in range(len(term) - 1)]
    content = [gram for gram in grams if not (set(gram) & _FILLER_CHARS)]
    return content or grams


def _mentions(term, text):
    """term 在 text 里算出现几次：字面命中优先；中文长词按二元组覆盖六成算一次提及。

    记忆是自然语言写的，用户问「音乐播放页」时正文往往写成「音乐 App 的播放页」；
    整词命不中不代表没关系，否则最该回的那条会以关联度 0 被丢掉。字面命中照旧优先，
    二元组只用来把「换个说法」救回来，不改变字面命中的排序。
    """
    if not term or not text:
        return 0
    hits = text.count(term)
    if hits:
        return hits
    if not re.fullmatch(r'[\u4e00-\u9fff]+', term) or len(term) < 3:
        return 0
    grams = _term_grams(term)
    matched = sum(1 for gram in grams if gram in text)
    return 1 if matched >= max(1, int(len(grams) * 0.6 + 0.5)) else 0


def _relevance(terms, title, subtitle='', tags=(), snippet='', body=''):
    """按字段给关联度：标题=检索词 40、标题包含 20、副标题 10、标签 6、片段 4、正文一处 1（至多 3）。

    多词查询按词累加（命中项本来就要包含全部词）；标题完全相等的档差最大，
    保证「搜按钮，标题是按钮的」排第一，而不是被用途里提了一句的挤到后面。
    """
    title_l = (title or '').lower().strip()
    subtitle_l = (subtitle or '').lower()
    tags_l = [str(tag).lower() for tag in tags or ()]
    snippet_l = (snippet or '').lower()
    body_l = (body or '').lower()
    score = 0
    for term in terms:
        term = (term or '').lower().strip()
        if not term:
            continue
        if title_l == term:
            score += FIELD_WEIGHTS['title_exact']
        elif _mentions(term, title_l):
            score += FIELD_WEIGHTS['title']
        if _mentions(term, subtitle_l):
            score += FIELD_WEIGHTS['subtitle']
        if any(_mentions(term, tag) for tag in tags_l):
            score += FIELD_WEIGHTS['tag']
        if _mentions(term, snippet_l):
            score += FIELD_WEIGHTS['snippet']
        score += min(_mentions(term, body_l), BODY_HITS_MAX) * FIELD_WEIGHTS['body']
    return score


def _cut_weak(scored):
    """`scored` 是 `[(源分, 命中)]`：低于首条 40% 的整条丢弃，至少留 1 条。

    源分是各源自己的置信度（文档段权重、记忆检索分），不是对外展示的关联度；
    关联度另算、负责排序，这里只决定「值不值得回」。
    """
    if not scored:
        return []
    top = max(score or 0 for score, _ in scored)
    if top <= 0 or len(scored) < 2:
        return [item for _, item in scored]
    kept = [item for score, item in scored if (score or 0) >= top * STRONG_RATIO]
    return kept or [scored[0][1]]


# ---- 六个源 ----

def _doc_hits(query, terms, limit, tag_map):
    # 多取几倍再按统一关联度重排：旧权重只决定先取哪几条，最终顺序看标题/副标题命中
    items = documents.search(query, max(limit * 3, 20))['hits']
    kept = _cut_weak([(item.get('weight', 0), item) for item in items])
    out = [_hit('doc', item['title'], item['heading'],
                item['snippet'], item['body'],
                f"docs.get('{item['doc']}')", item.get('weight', 0),
                _tags_for('doc', item['doc'], tag_map), terms=terms)
           for item in kept]
    out.sort(key=lambda hit: (-hit['score'], hit['title'], hit['subtitle']))
    return out[:limit]


def _memory_term_hit(term, low):
    """记忆源的逐词闸门：整词出现，或中文长词的二元组覆盖六成（口语说法也能进）。

    别的源按字面 AND 就行，记忆是自然语言写的，用户问「侧边栏宽度」时正文往往只写
    「侧边栏」「宽度」两处；整词不出现就整条丢掉，等于把最该命中的那条筛掉了。
    """
    return _mentions(term, low) > 0


def _memory_hits(query, terms, limit, tag_map):
    found = memory.search_docs(query, limit * 4)['hits']
    scored = []
    for item in found:
        file = item['file']
        if file == 'README.md':
            continue
        try:
            text = memory.read_doc(file)['content']
        except (OSError, ValueError):
            continue
        # aliases（口语别称/项目代号）也算命中证据：memory.search 已按别名打分，
        # 这里的逐词闸门不能只看正式标题，否则别名搜到了却被过滤掉。
        aliases = ' '.join(item.get('aliases') or [])
        low = f"{item.get('name', '')}\n{item.get('description', '')}\n{aliases}\n{text}".lower()
        if not all(_memory_term_hit(term, low) for term in terms):
            continue
        heading, body = _best_section(text, terms)
        # 文档头部是一句话结论，正文按命中段给；标题取记忆名，段标题放副标题
        subtitle = heading or item.get('description', '')[:80]
        scored.append((item.get('score', 0), _hit(
            'memory', item.get('name') or file, subtitle,
            item.get('snippet', ''), body,
            f"guard_search(file='{file}')", item.get('score', 0),
            _tags_for('memory', file, tag_map), terms=terms, extra={'file': file})))
    out = _cut_weak(scored)
    out.sort(key=lambda hit: (-hit['score'], hit['title']))
    return out[:limit]


def _component_hits(query, terms, limit, tag_map):
    out = []
    for item in components.search(query, max(limit * 3, 10))['hits']:
        params = '、'.join(f"{p.get('name', '')}（{p.get('type', '')}）"
                           for p in item.get('arguments') or [] if p.get('name'))
        body = [f"**用途**：{item.get('purpose', '')}"]
        if item.get('params'):
            body.append(f"**参数**：{item['params']}")
        if params:
            body.append(f"**逐条参数**：{params}")
        if item.get('usage'):
            body.append(f"**用法**：\n```kotlin\n{item['usage']}\n```")
        if item.get('notes'):
            body.append('**注意**：\n' + '\n'.join(f'- {note}' for note in item['notes']))
        out.append(_hit('component', item.get('zh') or item.get('name', ''),
                        f"组件 · {item.get('name', '')}",
                        item.get('purpose', ''), '\n\n'.join(body),
                        f"components.get('{item.get('name', '')}')", 0,
                        _tags_for('component', item.get('name', ''), tag_map),
                        terms=terms))
    out.sort(key=lambda hit: (-hit['score'], hit['title']))
    return out[:limit]


def _code_hits(terms, limit, tag_map):
    """代码源：按词定位到文件与行号，调用方直接读那几行，不用整仓 grep。

    分值与排序由 `code_index` 定（路径命中 > 定义行 > 正文提及，测试脚本降权），
    这里不再交给通用关联度重算——那套看不懂「谁的定义」。
    """
    out = []
    for item in code_index.search(terms, max(limit * 3, 20)):
        out.append(_hit('code', item['path'], item['subtitle'], item['snippet'],
                        item['body'], f"按路径读 {item['path']}", item['score'],
                        _tags_for('code', item['path'], tag_map)))
    out.sort(key=lambda hit: (-hit['score'], hit['title']))
    return out[:limit]


def _skill_hits(terms, limit, tag_map):
    root = pathlib.Path(config.SKILL_ROOT)
    out = []
    if not root.is_dir():
        return out
    for folder in sorted(root.iterdir()):
        entry = folder / 'SKILL.md'
        if not folder.is_dir() or folder.name.startswith(('.', '_')) or not entry.is_file():
            continue
        try:
            text = entry.read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        low = f'{folder.name}\n{text}'.lower()
        if not all(term in low for term in terms):
            continue
        description = ''
        match = re.search(r'^description:\s*(.+)$', text, re.M)
        if match:
            description = match.group(1).strip().strip('"\'')
        heading, body = _best_section(text, terms)
        out.append(_hit('skill', folder.name, heading or description[:80],
                        _snippet(body, terms), body,
                        f"skill.get('{folder.name}')", 0,
                        _tags_for('skill', folder.name, tag_map), terms=terms))
    out.sort(key=lambda hit: (-hit['score'], hit['title']))
    return out[:max(1, limit)]


def _api_hits(terms, limit, tag_map):
    root = pathlib.Path(config.API_DOC_ROOT)
    out = []
    if not root.is_dir():
        return out
    for path in sorted(root.glob('*.md')):
        try:
            text = path.read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        module = (_TITLE.search(text).group(1).strip() if _TITLE.search(text) else path.stem)
        marks = list(_ROUTE.finditer(text))
        for index, mark in enumerate(marks):
            end = marks[index + 1].start() if index + 1 < len(marks) else len(text)
            block = text[mark.end():end].strip()
            method, route = mark.group(1), mark.group(2)
            low = f'{module}\n{method} {route}\n{block}'.lower()
            if not all(term in low for term in terms):
                continue
            out.append(_hit('api', f'{method} {route}', module,
                            _snippet(block, terms), block,
                            f"api_doc.get('{module}')", 0,
                            _tags_for('api', module, tag_map),
                            body_max=API_BODY_MAX,
                            # App 要能直接跳到菜单里那页接口文档：给模块 + 方法 + 路径
                            extra={'module': module, 'method': method, 'path': route},
                            terms=terms))
    out.sort(key=lambda hit: (-hit['score'], hit['title']))
    return out[:max(1, limit)]


def _capabilities():
    # 延迟导入：tools 会 import 本模块，模块级互相 import 会成环
    from . import tools
    return tools.capabilities()


def _tool_hits(terms, limit, tag_map):
    out = []
    for cap in _capabilities():
        schema = cap.get('schema') or {}
        props = schema.get('properties') or {}
        required = set(schema.get('required') or [])
        param_lines = []
        for name, spec in props.items():
            desc = str((spec or {}).get('description', '')).strip()
            kind = str((spec or {}).get('type', '')).strip()
            flag = '必填' if name in required else '可选'
            param_lines.append(f"- `{name}`（{kind}，{flag}）：{desc}")
        haystack = '\n'.join([
            str(cap.get('id', '')), str(cap.get('mcpTool', '')), str(cap.get('path', '')),
            str(cap.get('summary', '')), '\n'.join(param_lines),
        ]).lower()
        if not all(term in haystack for term in terms):
            continue
        flags = '只读' if cap.get('readOnly') else '有副作用'
        # 2026-11-21 起 MCP 只暴露一个网关 guard，能力 id 就是 op
        body = [cap.get('summary', ''),
                f"**调用**：`{cap.get('method', '')} {cap.get('path', '')}`"
                f"（MCP: `guard(op=\"{cap.get('id', '')}\")`，{flags}）"]
        if param_lines:
            body.append('**参数**：\n' + '\n'.join(param_lines))
        out.append(_hit('tool', cap.get('mcpTool') or cap.get('id', ''),
                        f"{cap.get('method', '')} {cap.get('path', '')}",
                        cap.get('summary', ''), '\n\n'.join(body),
                        f"system.help（{cap.get('id', '')}）", 0,
                        _tags_for('tool', cap.get('id', ''), tag_map), terms=terms))
    out.sort(key=lambda hit: (-hit['score'], hit['title']))
    return out[:max(1, limit)]


def search(query, per_source=3, sources=None, tags=None, detail=True):
    """全源一次检索：返回 `groups[]`（只含有命中的源）与 `searched[]`（这次覆盖了哪些源）。

    每个词都要出现；各源沿用或补齐同一口径。`per_source` 限制单源条数（1-10）；
    结果按统一关联度从高到低排（标题就是检索词的排最前），文档与记忆另按各自置信度砍弱命中。
    `sources` 收窄范围（见 `parse_sources`），为空即全源全查；未知类型抛 ValueError。
    `tags` 是 AND 收窄：命中项必须带齐所有标签（q 里 `#标签` 等价），只能配检索词使用。
    `detail` 默认 True（库内语义：带命中的那一段）；工具面显式传 False 走精简档——
    只回标题+摘要+片段+ref，正文留空并提示按 ref 取一段。
    """
    per_source = max(1, min(int(per_source or 3), 10))
    chosen = parse_sources(sources)
    terms, inline_tags = _split_query(query)
    terms = _drop_noise_terms(terms)
    wanted = parse_tags(tags)
    for tag in inline_tags:
        if tag not in wanted:
            wanted.append(tag)
    if not terms:
        if wanted:
            raise ValueError('标签只能收窄，q 里至少要有一个检索词（如 q=按钮 tags=表单）')
        return {'ok': True, 'query': query or '', 'count': 0, 'searched': [], 'groups': []}

    tag_map = _tag_map()
    # 带标签过滤时先多取几倍再筛，免得被截在 per_source 之前
    fetch = per_source * 4 if wanted else per_source
    text_query = ' '.join(terms)  # 去掉 #标签 后的纯检索词，交给各源自带的检索
    runners = (
        ('doc', lambda: _doc_hits(text_query, terms, fetch, tag_map)),
        ('memory', lambda: _memory_hits(text_query, terms, fetch, tag_map)),
        ('code', lambda: _code_hits(terms, fetch, tag_map)),
        ('component', lambda: _component_hits(text_query, terms, fetch, tag_map)),
        ('skill', lambda: _skill_hits(terms, fetch, tag_map)),
        ('api', lambda: _api_hits(terms, fetch, tag_map)),
        ('tool', lambda: _tool_hits(terms, fetch, tag_map)),
    )
    groups, warnings = [], []
    for key, run in runners:
        if key not in chosen:
            continue
        try:
            hits = run()
        except Exception as exc:  # 单源坏了不影响其余源
            warnings.append({'source': LABELS[key], 'reason': f'{type(exc).__name__}: {exc}'})
            continue
        if wanted:
            hits = [hit for hit in hits
                    if all(tag in (hit.get('tags') or []) for tag in wanted)]
        # 关联度为 0 说明检索词只落在不可见的元数据里（如组件 summary），回给调用方等于空命中
        hits = [hit for hit in hits if (hit.get('score') or 0) > 0]
        # 文档与记忆再看一层：按统一关联度再砍一次，避免源分密集但明显只沾边的一起回
        if key in ('doc', 'memory'):
            hits = _cut_weak([(hit.get('score') or 0, hit) for hit in hits])
        hits = hits[:per_source]
        if not hits:
            continue
        groups.append({'source': key, 'label': LABELS[key], 'count': len(hits), 'hits': hits})
    if not detail:
        for group in groups:
            for hit in group['hits']:
                if hit.get('body'):
                    hit['body'] = ''
                    hit['hint'] = '要这一段正文传 detail=true，或按 ref 直接取该段'
    groups, dropped = _fit_total(groups, TOTAL_CHARS if detail else LIGHT_CHARS)
    total = sum(group['count'] for group in groups)
    budget = TOTAL_CHARS if detail else LIGHT_CHARS
    if dropped:
        warnings.append({'source': '总量',
                         'reason': (f'按 {budget} 字预算裁掉 {dropped} 条低关联结果；'
                                    '要看全就带 source 收窄或调大 perSource')})
    if wanted:
        known = {tag for values in tag_map.values() for tag in values}
        missing = [tag for tag in wanted if tag not in known]
        if missing:
            warnings.append({'source': '标签',
                             'reason': f"没有内容带这些标签：{'、'.join(missing)}"})
    return {'ok': True, 'query': query, 'count': total, 'tags': wanted,
            'searched': list(chosen), 'groups': groups, 'warnings': warnings}
