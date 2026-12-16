"""长期记忆（真相源 ai/memory）：只读检索 + 写入（自带查重与校验）。

职责边界：
- 检索只读：搜索、目录、取原文。
- 写入单一入口 `write()`：AI 不再手改 md——frontmatter 由字段拼、README 登记行由接口补、
  created 保留原值、updated 取当天；写入前查重（实质重复直接报错，不再只报不拦），
  写完整篇机械校验（verify），不过就回滚原文件。
- 查重与校验不单独开接口（2026-11-22 用户定）：查重是写入的前置步骤、校验是后置步骤，
  都并进 write；单独调等于把一次写入拆成三次往返。
- 确定性：同一份记忆文件 + 同一查询 = 同一排序；无随机、无外部依赖、无网络。
- 路径安全：kind=doc 的 file 只接受记忆根内的相对路径，穿越一律拒绝。

检索口径：
- CJK 按二元切分（含停用字对的丢弃），ASCII/数字按词；字段加权 name > description > 正文。
- 记忆根 README.md 是人工目录与登记簿，命中指针行视作文档元数据的一部分参与加权。
- mtime 签名缓存：文件未变不重建索引，变了整表重建（文件量级几十个，重建毫秒级）。
"""
import datetime
import json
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
ROUTE_CHARS = 48                     # L1 每篇只回一句「什么时候该看这篇」
INDEX_CHARS = 3200                   # L1 目录总预算，超出的条目记 omitted
# AI 侧完整目录的字节预算：opencode 的 tool_output 上限是 51200 字节，
# 实测完整目录回包 9.3 万字节会被硬截断（2026-12-07），所以工具面默认按这个预算分页。
INDEX_AI_BYTES = 40000
SECTION_LINES = 80                   # L3 默认一段最多这么多行
OUTLINE_MAX = 60                     # 标题树最多这么多条
COLD_DAYS = 365                      # 一年没碰过且非 core 的降到 cold
CLAIM_CHARS = 400                    # 单条主张正文上限：一句话能说清的事不许扩成几段
APPEND_CHARS = 1500                  # 追加到流水类记忆的单条上限（留用户原话，仍不许按关键字扩写）
DESC_CHARS = 80                      # 摘要上限：L1 目录一句路由，长摘要既不进预算也不好扫

# ---- 分层与容量闸（2026-12-08 用户定：治记忆膨胀）----
# 只收一层「激活记忆」时，写入速度远快于夜班合并速度（实测三周 93 篇），库只会越来越胖。
# 分三层：core 每会话注入的硬口径（沿用 pinned）、active 现行口径与取舍、archive 退出检索只按需点名读。
# active 设硬上限：超限就拒绝写入并点名该先合并谁——机械可判，不靠模型自觉。
LAYERS = ('core', 'active', 'archive')
ACTIVE_MAX_DOCS = 120                # active+core 的篇数上限
ACTIVE_MAX_CLAIMS = 400              # active+core 的主张数上限
RETIRE_DAYS = 90                     # 这么久没被真正命中过、且不在 core 的，审计点名成退役候选
SOFT_MAX_DOCS = 96                  # 软水位（80%）：超过就按 LRU 转 archive，收敛到软水位即停
SOFT_MAX_CLAIMS = 320
GRACE_DAYS = 7                       # 7 天内新写/改过的不参与 LRU 归档：刚落的记忆当夜不该被扫走
ARCHIVE_RETIRE_DAYS = 180            # archive 层这么久没被点名读就自动 retire（正文在 git 历史）
ARCHIVE_PER_NIGHT = 10              # 单夜最多归档篇数：一次动太多，第二天没法逐条复核
RETIRE_PER_NIGHT = 5                # 单夜最多删除篇数
USAGE_PATH = config.STATE_DIR / 'memory-usage.json'   # 真实命中时间（旁路，不写进记忆文件）
CORE_BRIEF_PATH = config.STATE_DIR / 'memory-core.md'  # core 层注入块（插件每会话读它）
CORE_BRIEF_CHARS = 2400             # 注入块预算：够放硬口径的标题与路由句，不够放正文
HEADING_RE = re.compile(r'^(#{1,6})\s+(.+)$')
_ROUTE_CUT = re.compile(r'——|--|：|:|。|；|;')
_MISC_SECTION = '未分组'             # write 没给 section 时的落点：不猜分类，也不塞进最后一个分组
LEAN_HINT = '按 section=标题 取一段；要全文传 full=true'
HARD_STOP = set('的了是在我你他她这那和与有个一不吧吗呢就要会能就都也很被把让给用上下中前后里去来到还又再才没为以从而且或及等之其把什么怎样说啊嗯哦请帮忙')

# 索引缓存按根分格并加锁（2026-09-14 审计）：ThreadingHTTPServer 并发下曾无锁读写
# 同一 dict（存在读到半旧 docs 的窗口），且线上根与测试临时根交替时缓存互踩全量重建。
_INDEX_LOCK = threading.Lock()
# README 的读-改-写与 unlink 必须串行：ThreadingHTTPServer 并发下曾出现两篇同时删、丢了一行墓碑。
# 用 RLock：write(mode=retire) 会再进 retire，auto_forget 又逐篇调 write。
_WRITE_LOCK = threading.RLock()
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
    pinned = meta.get('pinned', '').lower() in ('1', 'true', 'yes')
    layer = str(meta.get('layer') or '').strip().lower()
    if layer not in LAYERS:
        layer = 'core' if pinned else 'active'   # 老文件没有 layer：pinned 的算 core，其余算 active
    return {
        'file': rel,
        'path': str(path),
        'name': name,
        'description': meta.get('description', ''),
        'aliases': parse_aliases(meta.get('aliases')),
        'aliases_text': alias_text(meta),
        'type': meta.get('type', 'note'),
        'scope': meta.get('scope', ''),
        'related': parse_aliases(meta.get('related')),
        'pinned': pinned,
        'layer': layer,
        'created': meta.get('created', ''),
        'updated': meta.get('updated', ''),
        'bytes': stat.st_size,
        'lines': text.count('\n') + (1 if text and not text.endswith('\n') else 0),
        'body': body,
        'mtime': stat.st_mtime,
    }


def _hidden(path, root):
    """隐藏文件/目录不算记忆：写入接口本来就拒带点的路径，索引也不该把它们当篇。"""
    return any(part.startswith('.') for part in path.relative_to(root).parts)


def _collect(root):
    docs = []
    for path in sorted(root.rglob('*.md')):
        if not path.is_file() or path.stat().st_size > MAX_FILE_BYTES:
            continue
        if _hidden(path, root):
            continue
        docs.append(_load_doc(path, root))
    return docs


def _signature(root):
    sig = []
    for path in sorted(root.rglob('*.md')):
        try:
            if path.is_file() and not _hidden(path, root):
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


# ---- 真实命中记录（旁路，不写进记忆文件）----
# 为什么另立一份：记忆文件的 updated 会被合并/改写污染，而「这篇最近还有没有人真用到」
# 只能靠命中来记。写进记忆文件等于每次检索都改记忆，既脏又触发重索引。
def _usage_file(root=None):
    if root is None or pathlib.Path(root).resolve() == pathlib.Path(ROOT).resolve():
        return USAGE_PATH
    return pathlib.Path(root) / '.memory-usage.json'


def _usage_jsonl(root=None):
    return _usage_file(root).with_suffix('.jsonl')


USAGE_JSONL_MAX = 2000   # 旁路流水攒到这么多行就折叠进 json，免得无限增长


def usage_map(root=None):
    """每篇最后一次被真正命中的日期；读不到当全空（没有记录不等于没用过）。

    两个来源：守护自己记的 json，以及 loop-fuse 插件记的 jsonl（AI 主力检索是 grep/read，
    不走守护接口——只记接口的话这份数据几乎全空，退场判据就失真了）。
    """
    used = {}
    try:
        data = json.loads(_usage_file(root).read_text(encoding='utf-8'))
        if isinstance(data, dict):
            used = {str(k): str(v)[:10] for k, v in data.items()}
    except (OSError, ValueError):
        pass
    try:
        lines = _usage_jsonl(root).read_text(encoding='utf-8', errors='replace').splitlines()
    except OSError:
        lines = []
    for line in lines:
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except ValueError:
            continue
        name, day = str(item.get('file') or ''), str(item.get('at') or '')[:10]
        if name and day > used.get(name, ''):
            used[name] = day
    return used


def record_usage(files, root=None):
    """记一次真实命中；同一天已记过就不重写文件。写不进去也不影响检索本身。"""
    today = _today()
    used = usage_map(root)
    fresh = [f for f in dict.fromkeys(files) if f and used.get(f) != today]
    jsonl = _usage_jsonl(root)
    try:
        if jsonl.is_file() and sum(1 for _ in jsonl.open(encoding='utf-8')) > USAGE_JSONL_MAX:
            jsonl.write_text('', encoding='utf-8')     # 已并进 used，顺手清空流水
    except OSError:
        pass
    if not fresh:
        return
    for name in fresh:
        used[name] = today
    try:
        path = _usage_file(root)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(used, ensure_ascii=False, sort_keys=True), encoding='utf-8')
    except OSError:
        pass


def _brief_file(root=None):
    if root is None or pathlib.Path(root).resolve() == pathlib.Path(ROOT).resolve():
        return CORE_BRIEF_PATH
    return pathlib.Path(root) / '.memory-core.md'


def core_brief(root=None, refresh=True):
    """core 层注入块：每会话固定带上的硬口径，只给路由句与主张标题，不给正文。

    为什么只给标题：注入块每轮都占上下文，正文该按需读；标题足够回答「有没有这条规矩、
    在哪一篇」，细节去 read_doc。超预算就从尾部截断并报还剩多少条，不悄悄丢。
    """
    root = pathlib.Path(root) if root else ROOT
    from . import claims as _claims
    docs = sorted((d for d in _index(root)
                   if d['file'] != 'README.md' and d.get('layer') == 'core'),
                  key=lambda d: d['file'])
    head = ('# 核心记忆（每会话固定注入，layer=core）\n'
            '以下是硬口径与用户偏好，细节按文件名读；这里没有的再去检索。\n')
    lines, used, dropped, claim_total = [head], len(head), 0, 0
    for doc in docs:
        titles = [c['title'] for c in _claims.claims_of(doc)]
        claim_total += len(titles)
        rows = [f"- {doc['file']}：{route_line(doc)}"]
        rows += [f'  · {title}' for title in titles]
        for row in rows:
            if used + len(row) + 1 > CORE_BRIEF_CHARS:
                dropped += 1
                continue
            lines.append(row)
            used += len(row) + 1
    if dropped:
        tail = f'…（还有 {dropped} 行超预算没注入，按文件名读）'
        lines.append(tail)
    text = '\n'.join(lines).rstrip() + '\n'
    path = _brief_file(root)
    if refresh:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding='utf-8')
        except OSError:
            pass
    return {'text': text, 'path': str(path), 'files': [d['file'] for d in docs],
            'claims': claim_total, 'dropped': dropped, 'chars': len(text)}


def _refresh_core_brief(root=None):
    """core 变了就重写注入块；写不进去不影响写入本身。"""
    try:
        core_brief(root)
    except Exception:  # noqa: BLE001 — 注入块是旁路产物，坏了不该拦下记忆写入
        pass


def capacity(root=None):
    """active+core 的占用、上限，以及超限时该先动谁（最久没被真正命中的篇）。"""
    root = pathlib.Path(root) if root else ROOT
    docs = [d for d in _index(root) if d['file'] != 'README.md']
    live = [d for d in docs if d['layer'] != 'archive']
    from . import claims as _claims
    claim_count = sum(len(_claims.claims_of(d)) for d in live)
    used = usage_map(root)
    idle = sorted(live, key=lambda d: (used.get(d['file']) or d.get('updated') or '', d['file']))
    archive = [d for d in docs if d['layer'] == 'archive']
    due = [days for days in (_age_days(_last_used(d, used)) for d in archive) if days is not None]
    retire_due = None
    if due:
        # 最近一篇 archive 到期日：max(days) 离 180 天最近，到期日 = 今天 + (180 - days)
        retire_due = (datetime.date.today()
                      + datetime.timedelta(days=max(0, ARCHIVE_RETIRE_DAYS - max(due)))).isoformat()
    return {
        'docs': len(live), 'maxDocs': ACTIVE_MAX_DOCS,
        'claims': claim_count, 'maxClaims': ACTIVE_MAX_CLAIMS,
        'archived': len(archive),
        'softDocs': SOFT_MAX_DOCS, 'softClaims': SOFT_MAX_CLAIMS,
        'headroomDocs': ACTIVE_MAX_DOCS - len(live),
        'headroomClaims': ACTIVE_MAX_CLAIMS - claim_count,
        'over': len(live) > ACTIVE_MAX_DOCS or claim_count > ACTIVE_MAX_CLAIMS,
        'overSoft': len(live) > SOFT_MAX_DOCS or claim_count > SOFT_MAX_CLAIMS,
        # 白名单（core / user / pinned）永久占额度，能自动腾的只有剩下的部分：
        # 14 篇免疫时软水位 96 实际只给 82 篇留了位置，这个数要看得见
        'churnable': sum(1 for d in live if not _whitelisted(d)),
        'retireDue': retire_due,
        'leastUsed': [d['file'] for d in idle[:8]],
    }


def _age_days(stamp, today=None):
    """日期串 → 距今天数；解析不了返回 None（当它没有命中记录，不参与自动动作）。"""
    try:
        return ((today or datetime.date.today())
                - datetime.date.fromisoformat(str(stamp or '')[:10])).days
    except ValueError:
        return None


def _last_used(doc, used):
    """「最近真用到」：命中记录优先，没有才用 updated，再没有用 created。"""
    return used.get(doc['file']) or doc.get('updated') or doc.get('created') or ''


def _whitelisted(doc):
    """自动遗忘白名单：core（含 pinned）与用户偏好永不自动进退，删不删由人定。"""
    return doc.get('layer') == 'core' or doc.get('type') == 'user' or bool(doc.get('pinned'))


def forget_plan(root=None, archive_days=RETIRE_DAYS, archive_max=ARCHIVE_PER_NIGHT,
                grace_days=GRACE_DAYS, retire_days=ARCHIVE_RETIRE_DAYS,
                retire_max=RETIRE_PER_NIGHT, soft_docs=SOFT_MAX_DOCS,
                soft_claims=SOFT_MAX_CLAIMS):
    """自动遗忘候选（只读、确定性）：取回、转 archive、到期删，三份名单同输入同输出。

    判据都是机械的：archive 篇最近被点名读过就取回现行层（不取回等于单向门，误归档只能靠 grep）；
    active 篇 90 天没被真命中就转 archive；archive 满 180 天没被点名读就 retire
    （README 留墓碑，正文在 git 历史）。容量高于软水位时按 LRU 补位，主张超软水位时先挑主张多的。
    """
    root = pathlib.Path(root) if root else ROOT
    docs = [d for d in _index(root) if d['file'] != 'README.md']
    used = usage_map(root)
    live = [d for d in docs if d['layer'] != 'archive']
    archived = [d for d in docs if d['layer'] == 'archive']
    from . import claims as _claims
    claim_counts = {d['file']: len(_claims.claims_of(d)) for d in live}
    claims_now = sum(claim_counts.values())
    entries = []
    for doc in live:
        if _whitelisted(doc):
            continue
        days = _age_days(_last_used(doc, used))
        if days is None or days < grace_days:
            continue
        entries.append({'file': doc['file'], 'days': days,
                        'lastUsed': used.get(doc['file']) or ''})
    entries.sort(key=lambda e: (-e['days'], e['file']))
    chosen = [e for e in entries if e['days'] >= archive_days][:archive_max]
    picked = {e['file'] for e in chosen}
    docs_left, claims_left = len(live), claims_now
    for entry in chosen:
        docs_left -= 1
        claims_left -= claim_counts[entry['file']]
    if docs_left > soft_docs or claims_left > soft_claims:
        # 主张超软水位时先挑主张多的篇：按 LRU 挑走的都是 1-2 条的短篇，主张永远降不下来。
        # 篇数超水位仍按 LRU——这两条口径各自对准各自的上限。
        order = entries
        if claims_left > soft_claims:
            order = sorted(entries, key=lambda e: (-claim_counts[e['file']], -e['days'], e['file']))
        for entry in order:
            if len(chosen) >= archive_max:
                break
            # 边腾边算：够到水位就停，不能把单夜额度用完为止
            if docs_left <= soft_docs and claims_left <= soft_claims:
                break
            if entry['file'] in picked:
                continue
            chosen.append(entry)
            picked.add(entry['file'])
            docs_left -= 1
            claims_left -= claim_counts[entry['file']]
    promoted = []
    for doc in archived:
        if _whitelisted(doc):
            continue
        # 只看真实命中：归档动作本身会刷 updated，用 updated 判断会形成「夜里删、天亮取回」的死循环
        hit = used.get(doc['file']) or ''
        days = _age_days(hit) if hit else None
        if days is not None and days <= grace_days:
            promoted.append({'file': doc['file'], 'days': days, 'lastUsed': hit})
    promoted.sort(key=lambda e: (-e['days'], e['file']))
    retired = []
    for doc in sorted(archived, key=lambda d: d['file']):
        if _whitelisted(doc):
            continue
        days = _age_days(_last_used(doc, used))
        if days is not None and days >= retire_days:
            retired.append({'file': doc['file'], 'days': days,
                            'lastUsed': used.get(doc['file']) or ''})
    return {'promote': promoted[:archive_max],
            'archive': chosen, 'retire': retired[:retire_max],
            'capacity': {'docs': len(live), 'claims': claims_now},
            'soft': {'docs': soft_docs, 'claims': soft_claims}}


def _warn(logger, message):
    if logger is None:
        return
    try:
        logger.warning(message)
    except Exception:  # noqa: BLE001 — 日志坏了不该拖垮遗忘
        pass


def auto_forget(root=None, logger=None, retire=True, archive_max=ARCHIVE_PER_NIGHT,
                retire_max=RETIRE_PER_NIGHT):
    """自动遗忘：L1 逐篇转 archive，L2 到期 retire。逐条降级，收敛后重跑零动作。

    为什么敢自动做：判据机械、动作单夜有上限、archive 可逆、retire 留墓碑且正文在 git 历史。
    """
    root = pathlib.Path(root) if root else ROOT
    plan = forget_plan(root, archive_max=archive_max, retire_max=retire_max)
    out = {'promoted': [], 'archived': [], 'retired': [], 'skipped': []}
    for item in plan['promote']:
        rel = item['file']
        try:
            write({'file': rel, 'mode': 'meta', 'layer': 'active'}, root=root)
            out['promoted'].append(item)
        except (OSError, ValueError) as exc:  # noqa: PERF203 — 单篇失败不影响其余篇
            _warn(logger, f'取回归档 {rel} 失败：{str(exc)[:120]}')
            out['skipped'].append({'file': rel, 'action': 'promote', 'error': str(exc)[:120]})
    for item in plan['archive']:
        rel = item['file']
        try:
            write({'file': rel, 'mode': 'meta', 'layer': 'archive'}, root=root)
            out['archived'].append(item)
        except (OSError, ValueError) as exc:  # noqa: PERF203 — 单篇失败不影响其余篇
            _warn(logger, f'自动归档 {rel} 失败：{str(exc)[:120]}')
            out['skipped'].append({'file': rel, 'action': 'archive', 'error': str(exc)[:120]})
    if retire:
        for item in plan['retire']:
            rel = item['file']
            try:
                write({'file': rel, 'mode': 'retire'}, root=root)
                out['retired'].append(item)
            except (OSError, ValueError) as exc:  # noqa: PERF203
                _warn(logger, f'自动退役 {rel} 失败：{str(exc)[:120]}')
                out['skipped'].append({'file': rel, 'action': 'retire', 'error': str(exc)[:120]})
    out['capacity'] = capacity(root)
    return out


def repair_registry(root=None):
    """把有正文却没登记行的篇补进 README「未分组」：登记簿是前置索引，漂移了就等于没登记。

    只在班次里跑：write 本身就会登记，漂移只来自绕过 write 直接落盘的文件（已发生 2 篇）。
    纯追加、不碰已有行、不刷 updated，重跑零动作。
    """
    root = pathlib.Path(root) if root else ROOT
    readme = root / 'README.md'
    with _WRITE_LOCK:
        try:
            text = readme.read_text(encoding='utf-8')
        except OSError:
            return {'added': [], 'error': 'README.md 读不到'}
        pointers = _pointer_lines(root)
        added = []
        for doc in sorted((d for d in _index(root) if d['file'] != 'README.md'),
                          key=lambda d: d['file']):
            if doc['file'] in pointers:
                continue
            text, did = _readme_register(text, doc['file'], route_line(doc))
            if did:
                added.append(doc['file'])
        if added:
            readme.write_text(text, encoding='utf-8')
        return {'added': added}


def _meta(doc):
    out = {k: doc[k] for k in ('file', 'name', 'description', 'type', 'scope', 'layer', 'created',
                              'updated', 'bytes', 'lines')}
    # aliases 给调用方看「这条能被哪些别名搜到」，空表就不占字段位
    if doc.get('aliases'):
        out['aliases'] = list(doc['aliases'])
    if doc.get('related'):
        out['related'] = list(doc['related'])
    return out


# ---- 分层取数（精简档） ----
# 2026-11-20 用户定：AI 取数分三层——L1 目录只回一句路由、L2 命中只回摘要、L3 按段取正文。
# 2026-11-22 修正：这三层是**可选参数**（lean=true 才走），守护不再默认注入——
# 调用方没点名就别替他决定看多少，否则同一份内容两套口径、差好几倍。

def route_line(doc):
    """路由句：只回答「什么时候该看这篇」，取 description 的第一个分句。

    所以写 description 时第一分句就要能独立回答「该不该读」——把「AI 干活算不算干完」
    这类空话放前面，目录里这一行就白占了。
    """
    text = (doc.get('description') or '').strip()
    if not text:
        text = next((ln.strip().lstrip('#').strip() for ln in doc['body'].splitlines() if ln.strip()), '')
    head = _ROUTE_CUT.split(text, 1)[0].strip()
    head = re.sub(r'\s+', ' ', head)
    if len(head) > ROUTE_CHARS:
        head = head[:ROUTE_CHARS].rstrip('，、,;；—-') + '…'
    return head


def _tier(doc):
    """冷热档：pinned=core，一年未更新的=cold，其余 normal。"""
    if doc.get('pinned'):
        return 'core'
    stamp = (doc.get('updated') or '')[:10]
    try:
        day = datetime.date.fromisoformat(stamp)
    except ValueError:
        return 'normal'
    return 'cold' if (datetime.date.today() - day).days > COLD_DAYS else 'normal'


# ---- kind=index ----

def index_docs(root=None, group=None, lean=False, offset=0, limit=None, max_bytes=None,
               include_archived=False):
    """记忆目录。offset/limit 翻页；max_bytes 按整份回包字节数从尾部收，超出部分记 omitted。

    README 是登记簿不是记忆本体，archive 层退出检索——两者都不进目录（要看归档传
    include_archived=true）。默认参数（offset=0、limit=None、max_bytes=None）就是全量，
    App 的记忆页照旧拿全量；AI 侧由 tools.dispatch_memory 注入 max_bytes，避免整份目录
    超过工具输出上限被硬截断。
    """
    root = pathlib.Path(root) if root else ROOT
    all_docs = _index(root)
    docs = [d for d in all_docs if d['file'] != 'README.md'
            and (include_archived or d['layer'] != 'archive')]
    groups, order = _readme_sections(root)
    counts = {}
    for doc in docs:
        key = groups.get(doc['file'], '')
        counts[key] = counts.get(key, 0) + 1
    live_total = len(docs)
    items = []
    for doc in docs:
        key = groups.get(doc['file'], '')
        # group 收窄只作用于精简档：完整档是 App 的目录数据，保持全量不变
        if group and lean and key != group:
            continue
        if lean:
            # 只回 file + route：group/updated/tier 在整份目录里每条要花 40 多字，
            # 32 篇就白占 1300 字；分组已由 counts 交代，冷热档对「要不要读」没帮助
            items.append({'file': doc['file'], 'route': route_line(doc)})
        else:
            item = _meta(doc)
            item['group'] = key
            items.append(item)
    listed = len(items)
    if offset:
        items = items[offset:]
    if limit is not None:
        items = items[:limit]
    payload = {'root': str(root), 'count': len(items), 'total': live_total,
               'groups': order, 'counts': counts, 'docs': items}
    if offset or limit is not None:
        payload['offset'] = offset
        payload['nextOffset'] = offset + len(items) if offset + len(items) < listed else None
    if lean:
        order = [g for g in order if counts.get(g)]
        payload['groups'] = order
        payload['omitted'] = 0
        payload['hint'] = '要正文按 file + section=标题 取一段；group= 收窄某一类，全目录传 full=true'
        # 预算按整份回包算（含表头）：超了从尾部收，omitted 把差额交代清楚
        while len(payload['docs']) > 1 and len(json.dumps(payload, ensure_ascii=False)) > INDEX_CHARS:
            payload['docs'].pop()
            payload['count'] -= 1
            payload['omitted'] += 1
        return payload
    if max_bytes:
        # 完整档同理：按字节预算从尾部收，交代清楚还剩多少、怎么翻
        payload['omitted'] = 0
        while len(payload['docs']) > 1 and len(json.dumps(payload, ensure_ascii=False).encode()) > max_bytes:
            payload['docs'].pop()
            payload['count'] -= 1
            payload['omitted'] += 1
        if payload['omitted']:
            payload['hint'] = (f'目录太长，只回了前 {payload["count"]} 篇（共 {listed} 篇）。'
                               f'要继续翻传 offset={payload["count"]}，或按 group/lean=true 收窄')
    return payload


def updated_on(day=None, root=None):
    """当天 `updated` 的记忆文件清单：台账不再记产出，本班落了哪几篇看文件自己。"""
    day = str(day or _today())
    return sorted(d['file'] for d in index_docs(root=root)['docs']
                  if str(d.get('updated') or '') == day)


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


def search_docs(query, limit=5, root=None, lean=False, with_body=False):
    """确定性全文检索。with_body=True 时每条命中附带正文：调用方（search_all 的逐词闸门）
    不必再逐篇读盘——索引刚核过签名，正文就在缓存里。"""
    root = pathlib.Path(root) if root else ROOT
    toks = tokens_for(query)
    if not toks:
        raise ValueError('q 不能为空（检索需给出词元）')
    docs = _index(root)
    pointers = _pointer_lines(root)
    # 归档层退出检索：它只按需点名读（read_doc），不再占检索结果与上下文预算
    pool = [d for d in docs if d['layer'] != 'archive']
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
        if lean:
            hits.append({'file': doc['file'], 'name': doc['name'], 'route': route_line(doc),
                         'snippet': _snippet(doc, toks), 'score': round(score, 2),
                         'updated': doc['updated'], 'tier': _tier(doc),
                         'ref': f'memory.doc file={doc["file"]}'})
            continue
        hit = _meta(doc)
        hit['score'] = round(score, 2)
        hit['matched'] = matched[:8]
        hit['snippet'] = _snippet(doc, toks)
        if with_body:
            hit['body'] = doc['body']
        hits.append(hit)
    record_usage([h['file'] for h in hits], root)   # 检索命中即真实使用
    return {'root': str(root), 'query': str(query), 'tokens': len(toks), 'count': len(hits), 'hits': hits}


# ---- kind=doc ----

def _sections(text):
    """按标题切段：返回 [{heading, level, line, end, body}]，line 是标题所在行（1 起）。"""
    rows, cur, buf = [], None, []
    no = 0
    for no, line in enumerate(text.splitlines(), start=1):
        match = HEADING_RE.match(line.strip())
        if match:
            if cur is not None:
                cur['body'] = '\n'.join(buf).strip('\n')
                cur['end'] = no - 1
                rows.append(cur)
            cur = {'heading': match.group(2).strip(), 'level': len(match.group(1)),
                   'line': no, 'end': no, 'body': ''}
            buf = []
        elif cur is not None:
            buf.append(line)
    if cur is not None:
        cur['body'] = '\n'.join(buf).strip('\n')
        cur['end'] = no
        rows.append(cur)
    return rows


def _outline(text):
    rows = _sections(text)
    heads = [{'level': seg['level'], 'heading': seg['heading'], 'line': seg['line']} for seg in rows]
    return heads[:OUTLINE_MAX], len(heads)


def _span_end(rows, start):
    """段尾：同级或更高级的标题才算下一段（H1 要把下面的 H2/H3 一起带上）。"""
    level = rows[start]['level']
    for index in range(start + 1, len(rows)):
        if rows[index]['level'] <= level:
            return index
    return len(rows)


def _render_span(rows, start, end):
    """把 [start, end) 的段拼回 Markdown：首段只留正文，子段带上标题。"""
    parts = []
    for index in range(start, end):
        seg = rows[index]
        body = seg['body'].strip()
        parts.append(body if index == start else (f'{"#" * seg["level"]} {seg["heading"]}\n{body}').strip())
    return '\n\n'.join(part for part in parts if part)


def _pick_section(text, wanted):
    rows = _sections(text)
    low = wanted.strip().lower()
    if low:
        for match in (lambda h: h == low, lambda h: h.startswith(low), lambda h: low in h):
            for index, seg in enumerate(rows):
                if match(seg['heading'].lower()):
                    return index, rows
    names = '、'.join(seg['heading'] for seg in rows[:10]) or '（无标题）'
    raise ValueError(f'没有这个段：{wanted}；可选：{names}')


def read_doc(file, tail=None, root=None, section=None, lines=None, outline=False, lean=False):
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
    record_usage([doc['file']], root)   # 点名读过也算真命中：退场判据要看见它
    payload = _meta(doc)
    payload['path'] = str(path)
    payload['totalLines'] = content.count('\n') + (1 if content and not content.endswith('\n') else 0)
    if outline:
        heads, head_total = _outline(content)
        payload['outline'] = heads
        payload['outlineTotal'] = head_total
        payload['hint'] = LEAN_HINT
        return payload
    if section:
        index, rows = _pick_section(content, section)
        seg = rows[index]
        end = _span_end(rows, index)
        body = _render_span(rows, index, end)
        payload['section'] = seg['heading']
        payload['line'] = seg['line']
        payload['content'] = body[:20000]
        payload['truncated'] = len(body) > 20000
        if end < len(rows):
            payload['nextSection'] = rows[end]['heading']
        return payload
    if lines:
        first, last = lines
        rows = content.splitlines()
        first = max(1, min(int(first), len(rows) or 1))
        last = max(first, min(int(last), len(rows)))
        payload['line'] = first
        payload['content'] = '\n'.join(rows[first - 1:last])
        payload['truncated'] = last < len(rows)
        return payload
    if tail is not None:
        rows = content.splitlines()
        n = max(1, min(int(tail), 2000))
        payload['truncated'] = len(rows) > n
        payload['content'] = '\n'.join(rows[-n:])
        return payload
    if lean:
        heads, head_total = _outline(content)
        payload['outline'] = heads
        payload['outlineTotal'] = head_total
        payload['hint'] = LEAN_HINT
        rows = _sections(content)
        if rows:
            # 首段（通常是 H1 标题）会把全篇都包进来：有子标题时从第一段子标题起给，
            # 否则「取一段」就等于整篇，精简档就白改了
            start = 1 if len(rows) > 1 else 0
            body = _render_span(rows, start, _span_end(rows, start))
            cut = body.splitlines()
            if len(cut) > SECTION_LINES:
                body = '\n'.join(cut[:SECTION_LINES]) + '\n…（还有更多，按 section=标题 或 lines= 取）'
                payload['truncated'] = True
            payload['section'] = rows[start]['heading']
            payload['content'] = body
            end = _span_end(rows, start)
            if end < len(rows):
                payload['nextSection'] = rows[end]['heading']
        else:
            cut = content.splitlines()
            payload['truncated'] = len(cut) > SECTION_LINES
            payload['content'] = '\n'.join(cut[:SECTION_LINES])
        return payload
    payload['content'] = content[:200000]
    return payload


# ---- 写入前查重：只拦「实质重复」，近似命中不拦（实测真库零误报） ----

# 判重只看正文实体：归一化后一个实质内容行 >= 20 字（短行是标题/清单项，到处撞）；
# 整段被包含 >= 40 字；n-gram 覆盖率 >= 0.6 且候选 >= 80 字。
# 关键词重合、CJK 短语、文件名撞名这些弱信号一律不拦——2026-11-22 实测 39 篇里
# 弱信号 score>=2 会误拦 10 篇（「大秦铁路」「决策」「执行」这类词全库共用），
# 拿它当禁令等于逼调用方随身带逃生口，最后没人认真看。
_DUP_MIN_LINE = 20
_DUP_MIN_BLOCK = 40
_DUP_MIN_BODY = 40
_DUP_COVERAGE = 0.6
_DUP_SHINGLE = 12


class DuplicateMemory(ValueError):
    """写入被查重拦下：新正文与现有记忆实质重复。由 tools 层翻成 MEMORY_DUPLICATE。"""

    def __init__(self, message, duplicates):
        super().__init__(message)
        self.duplicates = duplicates


class MemoryFull(ValueError):
    """写入被容量闸拦下：active+core 已到上限，得先合并或退役再写。由 tools 层翻成 MEMORY_FULL。"""

    def __init__(self, message, capacity):
        super().__init__(message)
        self.capacity = capacity


def _capacity_gate(root, existing_text, old_meta, body, layer):
    """容量闸：写完会超上限就拒绝，并点名最该先动的几篇。

    只看净增：改已有篇、往 archive 里写都不占额度；新建篇、或 append 让主张数越线才算。
    """
    if layer == 'archive':
        return
    from . import claims as _claims
    cap = capacity(root)
    was_live = existing_text is not None and \
        str(old_meta.get('layer') or '').strip().lower() != 'archive'
    before_claims = len(_claims.parse_blocks(_parse_frontmatter(existing_text)[1])) if was_live else 0
    after_claims = len(_claims.parse_blocks(body or ''))
    docs_after = cap['docs'] + (0 if was_live else 1)
    claims_after = cap['claims'] - before_claims + after_claims
    if docs_after <= ACTIVE_MAX_DOCS and claims_after <= ACTIVE_MAX_CLAIMS:
        return
    cap = dict(cap, afterDocs=docs_after, afterClaims=claims_after)
    raise MemoryFull(
        f'记忆库已到上限：写完是 {docs_after}/{ACTIVE_MAX_DOCS} 篇、{claims_after}/{ACTIVE_MAX_CLAIMS} 条主张。'
        f"先合并或退役再写——最久没被命中的几篇：{'、'.join(cap['leastUsed'][:5]) or '（无）'}；"
        '跑 memory.dispatch kind=audit 看近重复簇；确实该留长就标 layer=archive（退出检索、只按需点名读）',
        cap)


def _norm_text(text):
    return re.sub(r'[\s\u200b\u200c\u200d\ufeff]+', '', str(text or '')).lower()


def _dup_units(body):
    """正文折成可比单元：(长行集合, 长段落集合)：跳过标题与机器头。"""
    lines, blocks = set(), set()
    for line in body.splitlines():
        s = line.strip()
        if not s or s.startswith('#') or s.startswith('<!--'):
            continue
        norm = _norm_text(s)
        if len(norm) >= _DUP_MIN_LINE:
            lines.add(norm)
    for block in re.split(r'\n\s*\n', body):
        norm = _norm_text(block)
        if len(norm) >= _DUP_MIN_BLOCK:
            blocks.add(norm)
    return lines, blocks


def _shingles(text):
    norm = _norm_text(text)
    if len(norm) < _DUP_SHINGLE:
        return {norm} if norm else set()
    return {norm[i:i + _DUP_SHINGLE] for i in range(len(norm) - _DUP_SHINGLE + 1)}


def _hard_duplicates(body, description, root, exclude=None):
    """新正文 vs 现有记忆：返回实质重复清单（每项带证据），近似命中不算。"""
    root = pathlib.Path(root) if root else ROOT
    body = str(body or '')
    # 包含判定只看正文：描述会拼在候选尾部，混进去就永远不可能是「原样搬运」。
    own = _norm_text(body)
    candidate = _norm_text(body + '\n' + str(description or ''))
    if len(own) < _DUP_MIN_LINE:
        return []
    cand_shingles = _shingles(candidate)
    lines, blocks = _dup_units(body)
    out = []
    for doc in _index(root):
        if exclude and doc['file'] == exclude:
            continue
        other = _norm_text(doc['body'])
        if len(other) < _DUP_MIN_LINE:
            continue
        evidence = []
        if len(own) >= _DUP_MIN_BODY and own in other:
            evidence.append('整篇已在该文件里')
        elif len(other) >= _DUP_MIN_BODY and other in own and doc['file'] != 'README.md':
            evidence.append('该文件整篇已在新正文里')
        shared_lines = sorted(lines & _dup_units(doc['body'])[0])
        if shared_lines:
            evidence.append('逐字同段：' + shared_lines[0][:28])
        shared_blocks = sorted(blocks & _dup_units(doc['body'])[1])
        if shared_blocks:
            evidence.append('整段相同：' + shared_blocks[0][:28])
        if not evidence and len(candidate) >= 80 and cand_shingles:
            other_shingles = _shingles(doc['body'])
            if other_shingles:
                cover = len(cand_shingles & other_shingles) / len(cand_shingles)
                if cover >= _DUP_COVERAGE:
                    evidence.append(f'与新正文重合 {cover:.0%}')
        if evidence:
            out.append({'file': doc['file'], 'name': doc['name'],
                        'description': doc['description'], 'evidence': evidence})
    out.sort(key=lambda d: d['file'])
    return out


_REQUIRED_META = ('name', 'description', 'type')
_KNOWN_TYPES = {'feedback', 'project', 'reference', 'user', 'note'}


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


def fat_claims(body, limit=CLAIM_CHARS):
    """主张块里超过「一句话」上限的条目：[(标题, 字数)]。

    这是记忆膨胀的主要形态：用户给几个关键字，落笔时按关键字铺开成解释、方案、
    考据过程，几万字里真正可复用的判断只有一句。写入侧按这条拦，审计侧按它报账。
    """
    try:
        from . import claims as _claims
        blocks = _claims.parse_blocks(body or '')
        if not blocks and (body or '').strip():
            # 还没切块的正文（未迁移的存量）：按同一套切块规则临时量一遍，不改文件
            blocks = [{'title': title, 'text': text}
                      for title, text, _level in _claims.split_units(body)]
    except Exception:                              # noqa: BLE001 — 审计不该因切块异常失败
        return []
    out = [(b['title'], len(b['text'].strip())) for b in blocks]
    return [item for item in out if item[1] > limit]


def audit(payload=None, root=None):
    """POST /v1/memory/audit：全库确定性审计，只读。

    实际回包：clusters（近重复簇）、oversized（超长篇/超长段）、stale（过期待复核）、
    unregistered（README 未登记）、missingAliases（缺别名）、fatClaims（关键字铺成几千字的段）、
    brokenLinks（related 断链）、claims（主张层切块覆盖率与互指图）、health（粗略健康分）。
    这里只做机械判断，不合并、不改文件——合并由巩固阶段按这些候选执行。
    """
    root = pathlib.Path(root or ROOT)
    payload = payload if isinstance(payload, dict) else {}
    stale_days = _bound(payload.get('staleDays'), _AUDIT_DEFAULTS['staleDays'], 1, 3650, int)
    overlap = _bound(payload.get('overlap'), _AUDIT_DEFAULTS['overlap'], 0.01, 1.0, float)
    max_lines = _bound(payload.get('maxLines'), _AUDIT_DEFAULTS['maxLines'], 20, 5000, int)
    max_section = _bound(payload.get('maxSectionChars'), _AUDIT_DEFAULTS['maxSectionChars'],
                         100, 100000, int)

    all_docs = _index(root)
    docs = [d for d in all_docs if d['file'] != 'README.md']
    pointers = _pointer_lines(root)
    today = datetime.date.today()

    oversized = []
    for doc in docs:
        longest = _longest_section(doc['body'])
        if doc['lines'] > max_lines or longest > max_section:
            oversized.append({'file': doc['file'], 'lines': doc['lines'],
                              'longestSectionChars': longest})
    oversized.sort(key=lambda d: (-d['longestSectionChars'], d['file']))

    stale = []
    for doc in docs:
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

    # 一句话原则的存量盘点：把「几个关键字铺成几千字」的条目逐条列出来
    fat = []
    for doc in docs:
        for title, size in fat_claims(doc['body']):
            fat.append({'file': doc['file'], 'title': title[:60], 'chars': size})
    fat.sort(key=lambda d: (-d['chars'], d['file']))

    broken = []
    existing = {d['file'] for d in all_docs}
    for doc in docs:
        targets = list(doc.get('related') or [])
        for target in targets:
            target = str(target).strip()
            if target.endswith('.md') and target not in existing:
                broken.append({'file': doc['file'], 'target': target})

    clusters = _cluster_docs(docs, overlap)
    clusters = clusters[:20]                     # 报告只带前 20 簇，全量看 index

    # 容量与退场：膨胀的刹车与候选清单（机械判据，不自动改文件）
    cap = capacity(root)
    # 自动遗忘名单（dry-run）：夜班按同一份判据动手，审计只报账、不改文件。
    # 2026-12-16：不再另算一份 retireCandidates——同一批篇两套口径（0 条 vs 10 篇）会互相打脸。
    plan = forget_plan(root)

    counts = {
        'docs': len(docs),
        'bytes': sum(d['bytes'] for d in docs),
        'unregistered': len(unregistered),
        'missingAliases': len(missing_aliases),
        'fatClaims': len(fat),
        'clusters': len(clusters),
        'oversized': len(oversized),
        'stale': len(stale),
        'brokenLinks': len(broken),
        'autoPromote': len(plan['promote']),
        'autoArchive': len(plan['archive']),
        'autoRetire': len(plan['retire']),
    }
    # 健康分是给人看的粗略刻度，不参与任何自动动作；口径写在返回的 basis 里
    score = 100
    score -= min(30, len(clusters) * 4)
    score -= min(20, len(oversized) * 3)
    score -= min(20, len(stale) * 4)
    score -= min(10, len(unregistered) * 2)
    # 主张层：切块进度与断链。迁移期两套口径并存，这里只报账，不参与健康分。
    from . import claims as _claims
    cov = _claims.coverage(root)
    graph_info = _claims.graph(root)
    claim_stats = {
        'migratedFiles': cov['migratedFiles'],
        'files': cov['files'],
        'claims': cov['claims'],
        'coveredParagraphs': cov['coveredParagraphs'],
        'paragraphs': cov['paragraphs'],
        'brokenLinks': len(graph_info['broken']),
        'isolated': graph_info['isolatedCount'],
        'edges': graph_info['edges'],
    }
    return {
        'root': str(root),
        'generatedAt': datetime.datetime.now().isoformat(timespec='seconds'),
        'params': {'staleDays': stale_days, 'overlap': overlap,
                   'maxLines': max_lines, 'maxSectionChars': max_section},
        'counts': counts,
        'health': {'score': max(0, score),
                   'basis': '100 起扣：簇×4（≤30）、超长×3（≤20）、过期×4（≤20）、未登记×2（≤10）'},
        'clusters': clusters,
        'oversized': oversized[:20],
        'stale': stale[:20],
        'unregistered': unregistered[:20],
        'missingAliases': missing_aliases[:20],
        'fatClaims': fat[:20],
        'brokenLinks': broken[:20],
        'capacity': cap,
        'autoPromoteCandidates': plan['promote'][:20],
        'autoArchiveCandidates': plan['archive'][:20],
        'autoRetireCandidates': plan['retire'][:20],
        'claims': claim_stats,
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
    for key in ('name', 'description', 'aliases', 'type', 'scope',
                'related', 'pinned', 'layer', 'created', 'updated'):
        value = str(meta.get(key) or '').replace('\n', ' ').strip()
        if value:
            lines.append(f'{key}: {value}')
    lines.append('---')
    return '\n'.join(lines) + '\n\n'


def _readme_register(text, rel, label, section=None):
    """在 README.md 登记一行；已有该文件条目就原样返回。

    没指定 section 时落文末的「未分组」：不能塞进最后一个分组，那样等于给错分类。
    """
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
    # 没指定分组就落「未分组」：不能硬塞进最后一个分组（备考／投资决策）
    head = f'## {_MISC_SECTION}'
    start = next((i for i, row in enumerate(lines) if row.strip() == head), None)
    if start is None:
        lines.extend(['', head, '', line])
    else:
        end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith('## ')), len(lines))
        last = max((i for i in range(start + 1, end) if lines[i].strip()), default=None)
        lines.insert((last + 1) if last is not None else start + 1, line)
    return '\n'.join(lines) + '\n', True


def _write(payload, root=None):
    """POST /v1/memory/write：按结构化字段落一份记忆（frontmatter + 正文 + README 登记）。

    mode=upsert 覆盖正文（created 保留原值）；mode=append 追加到正文末尾（流水类条目）。
    写完立刻跑 verify：机械规则不过就回滚原文件并把失败项抛回，仓库不会留下半成品。
    """
    root = pathlib.Path(root or ROOT).resolve()
    if not isinstance(payload, dict):
        raise ValueError('请求体必须是 JSON 对象')
    rel, path = _safe_rel(payload.get('file'), root)
    mode = str(payload.get('mode') or 'upsert').strip().lower()
    if mode not in ('upsert', 'append', 'meta', 'retire'):
        raise ValueError('mode 只能是 upsert / append / meta / retire')
    if mode == 'retire':
        # 弃用当场删：用户说某功能没了就删这一篇，不留状态、不等班次。
        # 墓碑留在 README，告诉下次改造「这东西存在过、别重建」；正文在 git 历史里。
        out = retire({'files': [rel], 'label': payload.get('label')}, root=root)
        return dict(out, mode='retire')
    before = path.read_text(encoding='utf-8', errors='replace') if path.is_file() else None
    old_meta, old_body = _parse_frontmatter(before) if before else ({}, '')
    kind = str(payload.get('type') or '').strip() or str(old_meta.get('type') or '').strip() or 'note'
    if kind not in _KNOWN_TYPES:
        raise ValueError(f'type={kind!r}，应在 {sorted(_KNOWN_TYPES)}')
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
    # 摘要就是 L1 目录那一句路由：超过上限说明还在按关键字铺开写，直接拦（存量长摘要不改不追罚）
    given_desc = str(payload.get('description') or '').strip()
    if given_desc and given_desc != str(old_meta.get('description') or '').strip() and len(description) > DESC_CHARS:
        raise ValueError(f'description 最多 {DESC_CHARS} 字（现 {len(description)} 字）：'
                         '摘要只写「什么时候该看这条」，细节放正文')
    if mode == 'append' and old_body.strip():
        incoming, body = body, old_body.strip() + '\n\n' + body
    else:
        incoming = body
    # 主张层：新正文必须带机器头，否则新记忆永远进不了主张检索。
    # 写入路径与迁移脚本共用同一套切块规则；已带机器头的正文只做 ID 去重。
    new_part = body
    if mode != 'meta' and body.strip():
        from . import claims as _claims
        used = {item['id'] for item in _claims.index(root)}
        created_since = old_meta.get('created') or _today()
        if mode == 'append' and old_body.strip():
            old_part = old_body.strip()
            if not _claims.MARK.search(old_part):
                old_part = _claims.annotate(old_part, since=created_since, used=used)
            new_part = _claims.annotate(incoming, since=_today(), used=used)
            body = old_part.strip() + '\n\n' + new_part.strip()
        else:
            body = new_part = _claims.annotate(body, since=created_since, used=used)
    # 一句话原则：一条主张超过 CLAIM_CHARS 就退回重写
    lenient = payload.get('lenient') in (True, 'true', '1', 1)
    if mode != 'meta' and not lenient:
        limit = APPEND_CHARS if mode == 'append' else CLAIM_CHARS
        fat = fat_claims(new_part, limit)
        if fat:
            worst = '；'.join(f'{title[:24]}（{size} 字）' for title, size in fat[:3])
            raise ValueError(
                f'记忆要一句话：单条最多 {limit} 字，超了 {len(fat)} 条——{worst}。'
                '用户给了几个关键字就写几句结论，别按关键字铺开成解释、方案或过程；'
                '确需留长原文（用户原话、流水）按条拆开')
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

    def _md_ref(value, field):
        ref = str(value or '').strip()
        if not ref:
            return ''
        if (not ref.endswith('.md') or ref.startswith('/') or '\\' in ref
                or '..' in ref.split('/')):
            raise ValueError(f'{field} 必须是记忆根相对 .md 路径: {ref!r}')
        return ref

    related = parse_aliases(payload.get('related') or old_meta.get('related'))
    related = [_md_ref(item, 'related') for item in related]
    if len(related) > 12:
        raise ValueError('related 最多 12 条')
    pinned = payload.get('pinned', old_meta.get('pinned'))
    pinned = str(pinned).lower() in ('1', 'true', 'yes') if pinned is not None else False
    # 分层：老文件没有 layer——pinned 的算 core，其余算 active；archive 要显式标
    layer = str(payload.get('layer') or old_meta.get('layer') or '').strip().lower()
    if not layer:
        layer = 'core' if pinned else 'active'
    if layer not in LAYERS:
        raise ValueError(f'layer={layer!r}，应在 {list(LAYERS)}')
    if layer == 'core':
        pinned = True

    # 查重并进写入（2026-11-22 用户定：查重是写入的前置步骤，不单独开接口）。
    # 实质重复直接报错（MEMORY_DUPLICATE）：这类是该改原文件而不是新建，写下去只会留两份。
    # 近似命中不拦——实测弱信号全库误报 10/39，拿它当禁令等于逼调用方随身带逃生口。
    if mode != 'meta' and not (payload.get('allowDuplicate') in (True, 'true', '1', 1)):
        dup = _hard_duplicates(incoming, description, root, exclude=rel)
        if dup:
            detail = '；'.join(f"{d['file']}（{d['evidence'][0]}）" for d in dup[:3])
            raise DuplicateMemory(
                f'与现有记忆实质重复：{detail}。请改那一篇（mode=append 或 upsert），'
                '别新建第二份；确属不同主题就换写法再提交', dup)
    _capacity_gate(root, before, old_meta, body, layer)
    meta = {'name': name, 'description': description, 'aliases': ', '.join(aliases), 'type': kind,
            'scope': str(payload.get('scope') or '').strip() or old_meta.get('scope', '') or 'global',
            'related': ', '.join(related),
            'pinned': 'true' if pinned else '',
            'layer': layer,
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
    _refresh_core_brief(root)
    return {'ok': True, 'file': rel, 'mode': mode, 'created': meta['created'],
            'updated': meta['updated'], 'bytes': len(text.encode('utf-8')),
            'readmeRegistered': registered, 'verify': result,
            'verdict': 'ok=true 只代表机械规则全过（含查重：实质重复已在写入前拦下）；内容正确性仍由 AI 自查。'}

RETIRE_SECTION = '## 已退役（已删，勿重建）'
RETIRE_MARK = '（已删，勿重建）'


def write(payload, root=None):
    """写入入口：README 的读-改-写与 unlink 串行；RLock 允许 write→retire 与自动遗忘嵌套。"""
    with _WRITE_LOCK:
        return _write(payload, root)


def _retire(payload, root=None):
    """弃用一篇记忆：删正文，README 只留一行墓碑。

    判断题仍由模型做（用户明确说某功能删了），机械动作留在这里：摘登记行、写墓碑、删文件。
    墓碑是给下一次改造看的——不知道它存在过，就会当它从没发生过。
    """
    root = pathlib.Path(root or ROOT).resolve()
    files = payload.get('files') if isinstance(payload, dict) else None
    if not isinstance(files, list) or not (1 <= len(files) <= 20):
        raise ValueError('files 必须是 1..20 个记忆文件名的数组')
    retired = []
    for name in files:
        rel, path = _safe_rel(name, root)
        if not path.is_file():
            raise ValueError(f'记忆不存在: {rel}')
        meta, _body = _parse_frontmatter(path.read_text(encoding='utf-8', errors='replace'))
        # 墓碑只有一行，摘要就是全部价值：保留整句（含「现在改走哪条链路」），不只取首分句
        given = str(payload.get('label') or '').strip() if len(files) == 1 else ''
        label = (given or str(meta.get('description') or '')).strip().rstrip('。；;') or path.stem
        tombstone = f'- {path.stem}{RETIRE_MARK}：{label}'
        readme = root / 'README.md'
        before = readme.read_text(encoding='utf-8', errors='replace') if readme.is_file() else ''
        after = _readme_tombstone(before, rel, tombstone)
        if after != before:
            readme.write_text(after, encoding='utf-8')
        try:
            path.unlink()
        except OSError:
            if after != before:
                readme.write_text(before, encoding='utf-8')
            raise
        # 残留清理（2026-12-16 用户定）：命中记录与其他篇的 related 互指不清，容量与断链判据会看到幽灵
        _drop_usage(rel, root)
        _drop_related(rel, root)
        retired.append({'file': rel, 'name': meta.get('name') or path.stem,
                        'tombstone': tombstone})
    _refresh_core_brief(root)
    return {'ok': True, 'retired': retired,
            'notice': '正文已删；README 留了一行墓碑，台账与检索不再指向这个文件'}


def retire(payload, root=None):
    """弃用入口：与 write 共用一把写锁，避免并发删两篇时丢墓碑。"""
    with _WRITE_LOCK:
        return _retire(payload, root)


def _drop_usage(rel, root=None):
    """删掉旁路命中记录里的该文件：留着只会让容量与退场判据看到幽灵。"""
    path = _usage_file(root)
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        data = None
    if isinstance(data, dict) and rel in data:
        data.pop(rel, None)
        try:
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        except OSError:
            pass
    jsonl = _usage_jsonl(root)
    try:
        lines = jsonl.read_text(encoding='utf-8', errors='replace').splitlines()
    except OSError:
        return
    kept, dropped = [], False
    for line in lines:
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except ValueError:
            kept.append(line)
            continue
        if str(item.get('file') or '') == rel:
            dropped = True
            continue
        kept.append(line)
    if dropped:
        try:
            jsonl.write_text('\n'.join(kept) + ('\n' if kept else ''), encoding='utf-8')
        except OSError:
            pass


def _drop_related(rel, root):
    """从其他篇 frontmatter 的 related 里摘掉指向已删文件的精确条目：只动这一项，正文不碰。"""
    for path in sorted(root.rglob('*.md')):
        if path.name == 'README.md' or _hidden(path, root):
            continue
        try:
            text = path.read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        updated = _without_related(text, rel)
        if updated is None:
            continue
        try:
            path.write_text(updated, encoding='utf-8')
        except OSError:
            pass


def _without_related(text, rel):
    """related 行去掉 rel；没有该行或本来就不含 rel 时返回 None（调用方据此跳过写盘）。"""
    lines = text.splitlines(keepends=True)
    for i, line in enumerate(lines):
        m = re.match(r'^related\s*:\s*(.*?)(\r?\n)?$', line)
        if not m:
            continue
        items = [x.strip() for x in _ALIAS_SEPS.split(m.group(1)) if x.strip()]
        if rel not in items:
            return None
        items = [x for x in items if x != rel]
        if items:
            lines[i] = 'related: ' + ', '.join(items) + (m.group(2) or '')
        else:
            del lines[i]
        return ''.join(lines)
    return None


def _readme_tombstone(text, rel, tombstone):
    """摘掉指向 rel 的登记行，把墓碑追加到「已退役」一节；重复跑不写第二行。"""
    lines = text.rstrip('\n').split('\n') if text.strip() else ['# 记忆目录']
    pointer = re.compile(r'^\s*-\s*\[[^\]]*\]\(%s\)' % re.escape(rel))
    lines = [ln for ln in lines if not pointer.match(ln)]
    if any(ln.strip() == tombstone for ln in lines):
        return '\n'.join(lines) + '\n'
    start = next((i for i, ln in enumerate(lines) if ln.strip().startswith('## 已退役')), None)
    if start is None:
        lines.extend(['', RETIRE_SECTION, '', tombstone])
        return '\n'.join(lines) + '\n'
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith('## ')), len(lines))
    last = max((i for i in range(start + 1, end) if lines[i].strip()), default=start)
    lines.insert(last + 1, tombstone)
    return '\n'.join(lines) + '\n'


def verify(payload, root=None):
    """机械规则校验记忆文件（write() 写完自己就调，不单独开路由）；不判断内容对错。"""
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
        layer = str(meta.get('layer') or '').strip().lower()
        checks.append({'rule': 'frontmatter-layer', 'ok': not layer or layer in LAYERS,
                       'detail': None if not layer or layer in LAYERS else
                       f'layer={layer!r}，应在 {list(LAYERS)}（不写按 active）'})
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

    大分类就是登记簿的 ##：用户与协作方式 / 执行纪律 / 投资决策 / 备考。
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
    q = (query.get('q', query.get('query', ['']))[0] or '').strip()
    has_file = bool((query.get('file', [None])[0] or '').strip())
    lean = _flag(query, 'lean')
    # 不传 kind 时按自然写法分流：给了 file 取原文、给了 q 走检索，都没有才回全目录
    if not kind:
        kind = 'doc' if has_file else ('search' if q else 'index')
    if kind == 'index':
        group = (query.get('group', [None])[0] or '').strip() or None
        offset = _int(query, 'offset', 0, 0, 100000)
        limit = _int(query, 'limit', None, 1, 500)
        max_bytes = _int(query, 'maxBytes', None, 1000, 10 * 1024 * 1024)
        return 'memory.index', index_docs(root, group=group, lean=lean,
                                          offset=offset, limit=limit, max_bytes=max_bytes,
                                          include_archived=_flag(query, 'archived')), []
    if kind == 'search':
        limit = _int(query, 'limit', 5, 1, 20)
        if not q:
            raise ValueError('q 必填：检索词')
        if len(q) > 400:
            raise ValueError('q 过长（上限 400 字符）')
        return 'memory.search', search_docs(q, limit, root, lean=lean), []
    if kind == 'claims':
        from . import claims as claim_layer
        limit = _int(query, 'limit', 5, 1, 20)
        if not q:
            raise ValueError('q 必填：检索词')
        if len(q) > 400:
            raise ValueError('q 过长（上限 400 字符）')
        return 'memory.claims', claim_layer.search(q, limit, root), []
    if kind == 'core':
        return 'memory.core', core_brief(root), []
    if kind == 'doc':
        file = (query.get('file', [None])[0] or '').strip()
        if not file:
            raise ValueError('file 必填：记忆根内相对路径')
        tail = query.get('tail', [None])[0]
        tail_n = _int({'tail': [tail]}, 'tail', None, 1, 2000) if tail else None
        section = (query.get('section', [None])[0] or '').strip() or None
        line_range = None
        raw_lines = (query.get('lines', [None])[0] or '').strip()
        if raw_lines:
            found = re.fullmatch(r'(\d+)\s*-\s*(\d+)', raw_lines)
            if not found:
                raise ValueError('lines 形如 12-40（起始-结束行，1 起）')
            line_range = (int(found.group(1)), int(found.group(2)))
        return 'memory.doc', read_doc(file, tail_n, root, section=section, lines=line_range,
                                      outline=_flag(query, 'outline'),
                                      lean=lean and not _flag(query, 'whole')), []
    raise ValueError('kind 必须是: doc / index / search / claims / core')


def _flag(query, name):
    raw = str(query.get(name, [''])[0] or '').strip().lower()
    return raw in ('1', 'true', 'yes', 'on')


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
