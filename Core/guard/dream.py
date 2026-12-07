"""夜间巩固班次（每天 04:20）：审计 → 巩固 → 反思（每 7 天）。

分工沿用 opencode_distill 的口径：机械判断与文件动作留在守护里，判断题交给模型。

- 审计：memory.audit 的确定性结果（近重复簇、超长段、过期、未登记、断链），
  不改任何文件；
- 巩固：只按审计给出的簇动手，动作限两种——
    合并（相似度过线的簇：正文并进目标文件，写成功后再删源文件，不留备份）、
    加关联（只是同主题的簇：两边 related 互指，不合并，保住检索定位精度）；
- 反思：距上次满 7 天才开一班专用模型会话，只读观察（不给它任何写入口径），
  收尾取最后一段助手正文当报告里的「反思」一节；失败就跳过、不推进日期，下一班再试。

产物不落文件：小结与正文只写进班次日志（schedule 的任务状态里能看到小结那一行）。
没活干的日子小结是「今夜无晋升」。
"""
import datetime
import json
import math
import pathlib
import queue
import re
import time

from . import archive, bridge, config, log as _log, memory, opencode_sessions as osessions

MAX_CLUSTERS = 6              # 每晚最多处理 6 簇：一次动太多，人第二天没法逐条复核
MAX_MERGE_BYTES = 48000       # 合并后正文上限，超过就不合（宁可加关联，不让单篇变成检索墙）
CLAIM_LINK_THRESHOLD = 0.45   # 主张级判重阈值：段级实测真重复集中在 0.45–0.50
# 判「讲同一件事」：共享稀有词（全库出现 ≤3 次）≥ 6。
# 2026-12-08 实测：余弦阈值降不降没差别（≥0.30 全库只有 3 对），真正起作用的是稀有词共现；
# 8→6 多出 9 对跨篇，逐对看过全是同一系统/同一标的，没有噪声。
CLAIM_RARE_SHARED = 6
CLAIM_RARE_MAX_DF = 3         # 「稀有」的定义：全库不超过 3 条主张提到
CLAIM_LINK_MAX_PAIRS = 12     # 每晚最多连 12 对：边要能逐条复核，不能一夜间连成一片
ADJACENT_MAX_PAIRS = 12       # 同篇相邻主张每晚最多连这么多对（实测同篇相邻共 173 对，跨篇信号追不上）
SPLIT_MAX_FILES = 5           # 每晚最多拆 5 篇的超长主张：拆条会改文件，量要小到能逐条复核
CLAIM_MIN_CHARS = 60          # 太短的主张（一句话清单项）不参与补边，避免误连
REFLECT_TIMEOUT = 600         # 反思班次的最长等待：判断题不该拖满一晚
_WAIT_INTERVAL = 2.0

_REFLECT_PROMPT = """只读治理任务：给一份「记忆库今夜体检」，写一段给人看的反思。

规则（违反任何一条都算做错）：
1. **只读**：不要写记忆、不要合并文件、不要改 README、不要调 guard(op="memory.write")；
   你已经没有写入口径，判断只写进你的回复。
2. 先读 knowledge/README.md 索引看清全库，再挑 2-4 篇最值得看的直接读文件原文。
3. 输出不超过 400 字，用「观察 / 风险 / 建议」三小段，每段不超过三句。
4. 发现两条记忆互相矛盾时，只说"疑似矛盾：A ↔ B（分歧点）"，不要裁决谁对。
5. 不要复述下面给你的数字，除非它能支撑你的观察。

今夜体检（机械审计结果，非判断）：
{audit}

写完这一段就收班，不要等任何指令。
"""


# ---------------------------------------------------------------- 小工具
def _today():
    return time.strftime('%Y-%m-%d')


def _read_json(path):
    try:
        return json.loads(pathlib.Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def _write_json(path, data):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    tmp.replace(path)


def _drop_readme_line(root, rel):
    """把记忆根 README.md 里指向 rel 的登记行摘掉（源文件删掉后留旧行就是死链）。"""
    readme = pathlib.Path(root) / 'README.md'
    try:
        text = readme.read_text(encoding='utf-8')
    except OSError:
        return False
    pattern = re.compile(r'^\s*-\s*\[[^\]]*\]\(%s\)' % re.escape(rel))
    lines = text.splitlines()
    kept = [ln for ln in lines if not pattern.match(ln)]
    if len(kept) == len(lines):
        return False
    readme.write_text('\n'.join(kept) + '\n', encoding='utf-8')
    return True


def _ledger_today():
    """今天这一夜提炼班处理过的会话数（台账只记「处理过」，落在哪天另看记忆文件）。"""
    entries = (archive.ledger_get() or {}).get('entries') or {}
    day = _today()
    return sum(1 for entry in entries.values()
               if isinstance(entry, dict) and str(entry.get('at') or '').startswith(day))


# ---------------------------------------------------------------- 巩固动作
def _merge_cluster(cluster, root, logger):
    """合并一簇：先归档每个源文件（拷贝成功再动正文），再改写目标文件并摘掉源文件。"""
    files = [f for f in cluster['files'] if (pathlib.Path(root) / f).is_file()]
    if len(files) < 2:
        return None
    docs = {}
    for rel in files:
        try:
            docs[rel] = memory.read_doc(rel, root=root)
        except (OSError, ValueError):
            return None
    target = max(files, key=lambda f: (len(docs[f].get('content') or ''), f))
    sources = [f for f in files if f != target]
    body = docs[target].get('content') or ''
    for rel in sources:
        body += (f"\n\n## 合并自 {pathlib.PurePosixPath(rel).stem}（{_today()} 巩固）\n\n"
                 + (docs[rel].get('content') or '').strip())
    if len(body.encode('utf-8')) > MAX_MERGE_BYTES:
        return {'skipped': f'合并后超过 {MAX_MERGE_BYTES // 1000}KB', 'target': target}

    aliases = []
    for rel in [target] + sources:
        for alias in (docs[rel].get('aliases') or []):
            if alias not in aliases:
                aliases.append(alias)
    related = []
    for rel in [target] + sources:
        for item in (docs[rel].get('related') or []):
            if item not in related and item != target:
                related.append(item)
    try:
        # allowDuplicate：合并本来就是「把几篇正文搬进目标篇」，源文件写完后立刻删除。
        # 不豁免的话查重必然命中源篇，整条巩固链会被自己拦死。
        memory.write({'file': target, 'body': body,
                      'description': docs[target].get('description') or '',
                      'type': docs[target].get('type') or 'note',
                      'name': docs[target].get('name') or '',
                      'aliases': aliases[:12], 'related': related[:12],
                      'lenient': True, 'allowDuplicate': True}, root=root)
    except (OSError, ValueError) as exc:  # noqa: BLE001
        # 目标没写成就一条源文件都不删：正文还在源文件里，宁可重复也不丢
        logger.warning(f'dream 合并目标写入失败（{target}）：{exc}')
        return {'skipped': f'目标写入失败: {str(exc)[:80]}', 'target': target}

    removed, failed = [], []
    for rel in sources:
        try:
            (pathlib.Path(root) / rel).unlink(missing_ok=True)
            _drop_readme_line(root, rel)
            removed.append(rel)
        except OSError as exc:  # noqa: BLE001 — 删不掉就留着，如实报账
            failed.append({'file': rel, 'error': str(exc)[:120]})
            logger.warning(f'dream 删除源文件 {rel} 失败：{exc}')
    return {'target': target, 'removed': removed, 'failed': failed}


def _link_cluster(cluster, root, logger):
    """同主题簇只加 related 互指：不合并，保住每篇的检索定位精度。"""
    files = [f for f in cluster['files'] if (pathlib.Path(root) / f).is_file()]
    if len(files) < 2:
        return None
    linked, failed = 0, []
    for rel in files:
        others = [f for f in files if f != rel]
        try:
            doc = memory.read_doc(rel, root=root)
            related = list(doc.get('related') or [])
            changed = False
            for other in others:
                if other not in related:
                    related.append(other)
                    changed = True
            if not changed:
                continue
            memory.write({'file': rel, 'mode': 'meta', 'type': doc.get('type') or 'note',
                          'name': doc.get('name') or '', 'related': related[:12]}, root=root)
            linked += 1
        except (OSError, ValueError) as exc:  # noqa: BLE001
            failed.append({'file': rel, 'error': str(exc)[:120]})
    return {'files': files, 'linked': linked, 'failed': failed} if (linked or failed) else None


def _link_claims(root, logger):
    """主张级补边：把散在别篇的同一事实/同一条线索连起来，不改正文。

    两种信号（实测 2026-11-20：只靠整段余弦，477 条里只有 3 对过 0.45，
    边永远连不起来；改用「稀有词共现」后，同一实体/接口的两条主张能稳定浮出）：

    - 重复（余弦 ≥ 0.45）：同一事实的两种写法。跨篇连边，同篇只登记待人合并；
    - 相关（共享稀有词 ≥ 8）：讲同一个系统/接口/标的。连边但不判重复。

    稀有词＝全库出现 ≤ 3 次的词，且长度 ≥ 2。太短的主张（一句话清单项）不参与。
    这一步补的是第三锚点（关联）——文件级 related 只能到篇，claim 级才能到条。
    """
    from . import claims as claim_layer
    items = [c for c in claim_layer.index(root)
             if len(c['text']) >= CLAIM_MIN_CHARS]
    if len(items) < 2:
        return {'pairs': [], 'edges': 0, 'duplicates': []}
    df, counts, rare = {}, {}, {}
    for item in items:
        toks = set(memory.tokens_for(item['title'] + ' ' + item['text']))
        counts[item['id']] = toks
        for tok in toks:
            df[tok] = df.get(tok, 0) + 1
    total = max(1, len(items))
    vectors = {}
    for cid, toks in counts.items():
        vectors[cid] = {tok: (1 + math.log(n)) * math.log(1 + total / df[tok])
                        for tok, n in _bag(toks).items()}
    for cid, toks in counts.items():
        rare[cid] = {tok for tok in toks if df[tok] <= CLAIM_RARE_MAX_DF and len(tok) >= 2}
    meta = {item['id']: item for item in items}
    ids = list(vectors)
    candidates, duplicates = [], []
    for i, left in enumerate(ids):
        for right in ids[i + 1:]:
            score = memory._cosine(vectors[left], vectors[right])
            shared = len(rare[left] & rare[right])
            near_dup = score >= CLAIM_LINK_THRESHOLD
            related = shared >= CLAIM_RARE_SHARED
            if not (near_dup or related):
                continue
            if meta[left]['file'] == meta[right]['file']:
                if near_dup:
                    duplicates.append({'score': round(score, 3),
                                       'file': meta[left]['file'],
                                       'a': left, 'b': right})
                continue
            if right in (meta[left].get('links') or []) or left in (meta[right].get('links') or []):
                continue
            candidates.append({'kind': 'duplicate' if near_dup else 'related',
                               'score': round(score, 3), 'shared': shared,
                               'a': left, 'b': right})
    # 重复优先（先合再连），同类里按证据强度排
    candidates.sort(key=lambda c: (c['kind'] != 'duplicate', -c['score'], -c['shared']))
    todo = candidates[:CLAIM_LINK_MAX_PAIRS]
    grouped = {}
    for pair in todo:
        grouped.setdefault(meta[pair['a']]['file'], {}).setdefault(pair['a'], []).append(pair['b'])
        grouped.setdefault(meta[pair['b']]['file'], {}).setdefault(pair['b'], []).append(pair['a'])
    edges = 0
    for rel, mapping in grouped.items():
        try:
            edges += claim_layer.set_links(rel, mapping, root=root)['added']
        except (OSError, ValueError) as exc:  # noqa: BLE001
            logger.warning(f'dream 补边失败 {rel}: {str(exc)[:160]}')
    return {'pairs': [{'kind': pair['kind'], 'score': pair['score'],
                       'shared': pair['shared'],
                       'from': meta[pair['a']]['file'], 'to': meta[pair['b']]['file'],
                       'titles': [meta[pair['a']]['title'][:24], meta[pair['b']]['title'][:24]],
                       'a': pair['a'], 'b': pair['b']} for pair in todo],
            'edges': edges, 'duplicates': duplicates[:10]}


def _bag(tokens):
    out = {}
    for tok in tokens:
        out[tok] = out.get(tok, 0) + 1
    return out


# ---------------------------------------------------------------- 反思（每 7 天）
def _reflection_due(state):
    last = str((state or {}).get('lastReflectDate') or '')[:10]
    if not last:
        return True
    try:
        day = datetime.date.fromisoformat(last)
    except ValueError:
        return True
    return (datetime.date.today() - day).days >= max(1, config.DREAM_REFLECT_DAYS)


def _day_state(state, day):
    """当日累计桶：同一天重跑（手动触发、失败重试）不能把已记的战果与反思冲掉。

    报告是「这一天做了什么」，不是「这一次跑了什么」——覆盖写同日期文件时若只带本轮数字，
    手动再跑一次就会显示「今夜无晋升」，反思正文也跟着丢，而节拍已经推进过了。
    """
    bucket = state.get('day') if isinstance(state.get('day'), dict) else {}
    if str(bucket.get('date') or '') != day:
        bucket = {'date': day, 'sessions': 0, 'memoryFiles': [], 'mergeItems': [],
                  'linkItems': [], 'skippedItems': [],
                  'reflection': '', 'reflectNote': ''}
    state['day'] = bucket
    return bucket


def _wait_session(sid, timeout):
    """等专用会话收尾：事件流里该会话出现 idle/error 即收班。返回 (ok, detail)。"""
    q = bridge.watch_events()
    try:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                ev = q.get(timeout=_WAIT_INTERVAL)
            except queue.Empty:
                continue
            if ev is None:
                return False, '事件流断开（桥退出）'
            if not isinstance(ev, dict):
                continue
            props = ev.get('properties') or {}
            if (props.get('sessionID') or '') != sid:
                continue
            kind = ev.get('type') or ''
            if kind == 'session.idle':
                return True, 'session.idle'
            if kind == 'session.error':
                return False, 'session.error'
        return False, '等待超时'
    finally:
        bridge.unwatch_events(q)


def _reflection_text(sid):
    """取专用会话最后一条助手正文当反思（会话一次性，读完即删）。"""
    try:
        data = osessions.digest(sid, max_messages=40, max_chars=60000)
    except (OSError, ValueError):
        return ''
    for msg in reversed(data.get('messages') or []):
        if msg.get('role') != 'assistant':
            continue
        text = str(msg.get('text') or '').strip()
        if text:
            return text[:2400]
    return ''


def _run_reflection(audit_payload, logger):
    """开一班只读模型会话，返回 (text, detail)。失败不抛：本班照写报告。"""
    brief = {
        'counts': audit_payload.get('counts'),
        'health': audit_payload.get('health'),
        'clusters': audit_payload.get('clusters'),
        'oversized': (audit_payload.get('oversized') or [])[:6],
        'stale': (audit_payload.get('stale') or [])[:6],
    }
    prompt = _REFLECT_PROMPT.replace(
        '{audit}', json.dumps(brief, ensure_ascii=False, indent=1)[:6000])
    sid = ''
    try:
        res = bridge.send_prompt('', prompt) or {}
        sid = res.get('sessionId') or ''
        if not sid:
            return '', '专用会话创建失败'
        logger.info(f'dream 反思班次开会话 {sid}')
        ok, detail = _wait_session(sid, REFLECT_TIMEOUT)
        text = _reflection_text(sid) if ok else ''
        if not ok:
            bridge.abort_session(sid)
            return '', detail
        return text, 'ok' if text else '收尾但没有正文'
    except Exception as exc:  # noqa: BLE001 — 反思失败不影响报告落盘
        logger.warning(f'dream 反思班次异常：{str(exc)[:160]}')
        return '', f'异常: {str(exc)[:100]}'
    finally:
        if sid:
            try:
                osessions.delete_session(sid)
            except Exception as exc:  # noqa: BLE001
                logger.warning(f'dream 反思会话删除失败：{exc}')


# ---------------------------------------------------------------- 报告
def _consolidate(audit_payload, root, logger):
    """按审计候选动手：高相似合并、同主题加关联；其余只记录。"""
    merged, linked, removed, skipped = [], [], [], []
    for cluster in (audit_payload.get('clusters') or [])[:MAX_CLUSTERS]:
        try:
            if cluster.get('action') == 'merge':
                out = _merge_cluster(cluster, root, logger)
                if not out:
                    continue
                if out.get('skipped'):
                    skipped.append({'files': cluster['files'], 'reason': out['skipped']})
                    continue
                merged.append({'target': out['target'], 'from': out.get('removed') or []})
            else:
                out = _link_cluster(cluster, root, logger)
                if out:
                    linked.append({'files': out['files'], 'count': out['linked']})
        except Exception as exc:  # noqa: BLE001 — 单簇失败不影响其余簇与报告
            logger.warning(f'dream 巩固簇失败 {cluster.get("files")}: {str(exc)[:160]}')
            skipped.append({'files': cluster.get('files'), 'reason': str(exc)[:120]})
    try:
        claim_links = _link_claims(root, logger)
    except Exception as exc:  # noqa: BLE001 — 补边失败只降级，不拖垮整班
        logger.warning(f'dream 主张补边失败: {str(exc)[:160]}')
        claim_links = {'pairs': [], 'edges': 0, 'duplicates': [], 'error': str(exc)[:120]}
    try:
        from . import claims as claim_layer
        adjacent = claim_layer.link_adjacent(root, max_pairs=ADJACENT_MAX_PAIRS)
    except Exception as exc:  # noqa: BLE001
        logger.warning(f'dream 同篇相邻补边失败: {str(exc)[:160]}')
        adjacent = {'pairs': 0, 'edges': 0, 'files': 0, 'error': str(exc)[:120]}
    try:
        from . import claims as claim_layer
        splits = claim_layer.split_fat_claims(root, max_files=SPLIT_MAX_FILES)
    except Exception as exc:  # noqa: BLE001
        logger.warning(f'dream 超长主张拆条失败: {str(exc)[:160]}')
        splits = [{'error': str(exc)[:120]}]
    archived = _archive_retire_candidates(audit_payload, root, logger)
    return {'merged': merged, 'linked': linked, 'skipped': skipped,
            'claimLinks': claim_links, 'adjacent': adjacent,
            'splits': splits, 'archived': archived}


def _archive_retire_candidates(audit_payload, root, logger):
    """把审计点名的退役候选转进 archive 层：退出检索、只按需点名读，文件一个字不删。

    为什么敢自动做：判据是机械的（90 天没被真正命中、不是 core、不是用户偏好），动作可逆
    （把 layer 改回 active 就回来了），正文与主张都在。删除仍然只由人决定。
    """
    out = []
    for item in (audit_payload.get('retireCandidates') or []):
        rel = item.get('file')
        if not rel:
            continue
        try:
            memory.write({'file': rel, 'mode': 'meta', 'layer': 'archive'}, root=root)
            out.append({'file': rel, 'days': item.get('days')})
        except (OSError, ValueError, memory.MemoryFull) as exc:  # noqa: PERF203
            logger.warning(f'dream 归档 {rel} 失败：{str(exc)[:120]}')
            out.append({'file': rel, 'error': str(exc)[:120]})
    return out


def make_room(logger=None):
    """提炼班次开跑前先腾容量：容量闸满了，新记忆会直接被拒（MEMORY_FULL）。

    只做可逆的那一步——把退役候选转进 archive；合不合并、删不删仍由人决定。
    """
    logger = logger or _log.get_logger()
    root = pathlib.Path(memory.ROOT)
    cap = memory.capacity(root)
    if not cap['over'] and cap['headroomDocs'] > 10:
        return {'ok': True, 'result': f"容量 {cap['docs']}/{cap['maxDocs']} 篇、"
                                      f"{cap['claims']}/{cap['maxClaims']} 条，余量够，本轮不腾",
                'capacity': cap, 'archived': []}
    audit_payload = memory.audit({}, root=root)
    archived = _archive_retire_candidates(audit_payload, root, logger)
    after = memory.capacity(root)
    return {'ok': True,
            'result': f"腾出 {len([a for a in archived if 'error' not in a])} 篇进 archive；"
                      f"容量 {after['docs']}/{after['maxDocs']} 篇、{after['claims']}/{after['maxClaims']} 条",
            'capacity': after, 'archived': archived}


def _render_body(day, audit_payload, cons, sessions, memory_files, reflection, reflect_note,
                 bucket=None):
    counts = audit_payload.get('counts') or {}
    health = (audit_payload.get('health') or {}).get('score')
    bucket = bucket or {}
    merge_items = list(bucket.get('mergeItems') or []) or [
        f"{', '.join(item['from'])} → {item['target']}（源文件已归档）"
        for item in cons['merged']]
    link_items = list(bucket.get('linkItems') or []) or [
        ' ↔ '.join(item['files']) for item in cons['linked']]
    lines = [f'# 夜班小结 · {day}', '', '## 这一夜做了什么', '']
    lines.append(f"- 审计：{counts.get('docs', 0)} 篇在库、{counts.get('clusters', 0)} 簇近重复、"
                 f"{counts.get('oversized', 0)} 篇超长、{counts.get('stale', 0)} 篇过期未更新、"
                 f"健康分 {health if health is not None else '—'}")
    lines.append(f"- 提炼：新会话 {sessions} 条，今日更新记忆 {len(memory_files)} 篇")
    if merge_items:
        for text in merge_items:
            lines.append(f'- 合并：{text}')
    else:
        lines.append('- 合并：0 簇（没有相似度过线的候选）')
    if link_items:
        for text in link_items:
            lines.append(f'- 加关联：{text}')
    else:
        lines.append('- 加关联：0 簇（同主题簇已在前几夜连好）')
    claim_links = cons.get('claimLinks') or {}
    pairs = claim_links.get('pairs') or []
    if pairs:
        for pair in pairs:
            label = '重复' if pair.get('kind') == 'duplicate' else '相关'
            lines.append(f"- 补边：{pair['from']} ↔ {pair['to']}"
                         f"（{label} {pair['score']} / 共词 {pair.get('shared', 0)}）")
    else:
        lines.append('- 补边：0 条（没有跨篇的重复或强相关主张对）')
    if claim_links.get('duplicates'):
        lines.append(f"- 同篇疑似重复：{len(claim_links['duplicates'])} 处，只登记不合并")
    adjacent = cons.get('adjacent') or {}
    if adjacent.get('edges'):
        lines.append(f"- 同篇相邻补边：{adjacent.get('pairs', 0)} 对、{adjacent['edges']} 条边")
    for item in (cons.get('splits') or []):
        if item.get('split'):
            detail = '；'.join(f"《{s['title']}》{s['chars']} 字→{s['into']} 条" for s in item['split'])
            lines.append(f"- 拆超长主张：{item['file']}——{detail}")
        elif item.get('skipped'):
            lines.append(f"- 拆超长主张暂缓：{item['file']}——{item['skipped']}")
    for item in (cons.get('archived') or []):
        if item.get('error'):
            lines.append(f"- 转归档失败：{item['file']}——{item['error']}")
        else:
            lines.append(f"- 转归档：{item['file']}（{item.get('days', '?')} 天没被命中，退出检索，正文保留）")
    cap = audit_payload.get('capacity') or {}
    if cap:
        lines.append(f"- 容量：现行 {cap.get('docs', 0)}/{cap.get('maxDocs', 0)} 篇、"
                     f"{cap.get('claims', 0)}/{cap.get('maxClaims', 0)} 条主张，"
                     f"归档层 {cap.get('archived', 0)} 篇")
    if bucket.get('skippedItems'):
        for text in bucket['skippedItems']:
            lines.append(f'- 暂缓：{text}')
    stale = audit_payload.get('stale') or []
    if stale:
        lines.append(f"- 过期待复核：{len(stale)} 篇（降权要人确认，本班不动）")
    lines.extend(['', '## 反思', ''])
    if reflection:
        lines.append(reflection.strip())
    else:
        lines.append(f'本夜没有反思：{reflect_note or "未到 7 天节拍"}')
    lines.append('')
    return '\n'.join(lines)


def run_once(logger=None):
    """巩固班次本体：审计 → 巩固 → 反思（按 7 天节拍）→ 写报告。

    同一天重跑（手动触发、失败重试）是把当天报告补全，不是新的一天：
    战果累计、已写好的反思保留，避免覆盖成「今夜无晋升」。
    """
    logger = logger or _log.get_logger()
    started = time.monotonic()
    root = pathlib.Path(memory.ROOT)
    day = _today()

    audit_payload = memory.audit({}, root=root)
    logger.info(f"dream 审计完成：{audit_payload['counts']}")

    # 落档篇数要在巩固前取：合并会把目标文件的 updated 也刷成今天
    memory_files = memory.updated_on(day, root=root)
    cons = _consolidate(audit_payload, root, logger)
    sessions = _ledger_today()

    state = _read_json(config.DREAM_STATE_PATH)
    bucket = _day_state(state, day)

    if _reflection_due(state):
        reflection, reflect_note = _run_reflection(audit_payload, logger)
        if reflection:
            state['lastReflectDate'] = day
    else:
        reflection = ''
        reflect_note = (f"上次反思 {state.get('lastReflectDate')}，"
                        f"未满 {config.DREAM_REFLECT_DAYS} 天")
    if not reflection and bucket.get('reflection'):
        # 今天已经反思过了（节拍已推进）：重跑要把它原样带回报告，不能显示「没有反思」
        reflection, reflect_note = bucket['reflection'], bucket.get('reflectNote') or ''

    merge_items = list(bucket.get('mergeItems') or [])
    for item in cons['merged']:
        text = f"{', '.join(item['from'])} → {item['target']}（源文件已删除）"
        if text not in merge_items:
            merge_items.append(text)
    link_items = list(bucket.get('linkItems') or [])
    for item in cons['linked']:
        text = ' ↔ '.join(item['files'])
        if text not in link_items:
            link_items.append(text)
    skipped_items = list(bucket.get('skippedItems') or [])
    for text in (f"{', '.join(i['files'])}——{i['reason']}" for i in cons['skipped']):
        if text not in skipped_items:
            skipped_items.append(text)

    bucket.update({
        'sessions': max(int(bucket.get('sessions') or 0), sessions),
        'memoryFiles': sorted(set(bucket.get('memoryFiles') or []) | set(memory_files)),
        'mergeItems': merge_items,
        'linkItems': link_items,
        'skippedItems': skipped_items,
        'reflection': reflection,
        'reflectNote': reflect_note,
    })
    _write_json(config.DREAM_STATE_PATH, state)
    # core 层变了（合并、归档、写入）就重写注入块：插件每会话读的是这份文件
    memory.core_brief(root)

    metrics = {
        'sessions': bucket['sessions'],
        'memoryFiles': len(bucket['memoryFiles']),
        'promoted': 0,
        'merged': len(merge_items),
        'clusters': (audit_payload.get('counts') or {}).get('clusters', 0),
        'health': (audit_payload.get('health') or {}).get('score'),
        'claimEdges': (cons.get('claimLinks') or {}).get('edges', 0),
        'claimPairs': len((cons.get('claimLinks') or {}).get('pairs') or []),
        'claimDuplicates': len((cons.get('claimLinks') or {}).get('duplicates') or []),
        'adjacentEdges': (cons.get('adjacent') or {}).get('edges', 0),
        'splitFiles': len([s for s in (cons.get('splits') or []) if s.get('split')]),
        'archived': len([a for a in (cons.get('archived') or []) if not a.get('error')]),
        'capacityDocs': (audit_payload.get('capacity') or {}).get('docs', 0),
        'capacityClaims': (audit_payload.get('capacity') or {}).get('claims', 0),
        'elapsedSec': int(time.monotonic() - started),
    }
    body = _render_body(day, audit_payload, cons, bucket['sessions'],
                        bucket['memoryFiles'], reflection, reflect_note,
                        bucket=bucket)
    parts = []
    if merge_items:
        parts.append(f"合并 {len(merge_items)} 簇")
    if link_items:
        parts.append(f"加关联 {len(link_items)} 簇")
    claim_pairs = len((cons.get('claimLinks') or {}).get('pairs') or [])
    if claim_pairs:
        parts.append(f"补边 {claim_pairs} 对")
    adjacent_edges = (cons.get('adjacent') or {}).get('edges', 0)
    if adjacent_edges:
        parts.append(f"相邻补边 {adjacent_edges} 条")
    split_files = len([s for s in (cons.get('splits') or []) if s.get('split')])
    if split_files:
        parts.append(f"拆超长 {split_files} 篇")
    archived_now = len([a for a in (cons.get('archived') or []) if not a.get('error')])
    if archived_now:
        parts.append(f"转归档 {archived_now} 篇")
    if not merge_items and not link_items and not claim_pairs and not adjacent_edges:
        parts.append('今夜无晋升')
    parts.append(f"审计 {(audit_payload.get('counts') or {}).get('docs', 0)} 篇")
    if reflection:
        parts.append('已写反思')
    summary = '，'.join(parts)
    if skipped_items:
        summary += f"；{len(skipped_items)} 簇暂缓（见日志）"
    # 小结进任务状态，正文进班次日志
    logger.info(f'dream 班次小结：{summary}')
    logger.info('dream 班次正文：\n' + body)
    ok = not cons['skipped']
    return {'ok': ok, 'result': summary, 'body': body, 'metrics': metrics,
            'retryIn': 900 if not ok else None}
