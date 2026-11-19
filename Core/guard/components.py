"""组件库索引（`assets/components.json`）：组件库不再是 md，AI 查组件直接读这份索引。

唯一真相仍是 `FathomCatalog.kt`；索引由 `fangcun/android/tools/gen-component-doc.py` 从登记表
生成，生成物过期由 `--check` 拦截，所以这里不解析 Kotlin、也不缓存到进程里——
每次按文件 mtime 读，改完登记表重新生成即生效。
"""
import json
import pathlib

from . import config


def _index_path() -> pathlib.Path:
    return pathlib.Path(config.COMPONENT_INDEX)


def _load():
    path = _index_path()
    try:
        stat = path.stat()
    except OSError:
        raise FileNotFoundError('component-index-missing')
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        raise ValueError('component-index-broken')
    items = data.get('components') if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise ValueError('component-index-broken')
    return items, stat.st_mtime


def _haystack(item):
    parts = [item.get('name', ''), item.get('zh', ''), item.get('purpose', ''),
             item.get('params', ''), item.get('usage', ''), item.get('summary', '')]
    parts += [f"{p.get('name', '')} {p.get('type', '')} {p.get('note', '')}"
              for p in item.get('arguments') or [] if isinstance(p, dict)]
    parts += [str(note) for note in item.get('notes') or []]
    return '\n'.join(parts).lower()


def listing():
    """全部组件一行一个：名字、中文名、一句话用途、参数。"""
    items, _ = _load()
    return {'ok': True, 'count': len(items), 'components': [
        {'name': item.get('name', ''), 'zh': item.get('zh', ''),
         'purpose': item.get('purpose', ''), 'params': item.get('params', '')}
        for item in items
    ]}


def get(name):
    """按英文名或中文名取一个组件：用途、参数表、现成用法、取值、注意事项。"""
    wanted = (name or '').strip()
    if not wanted:
        raise ValueError('bad-name')
    items, _ = _load()
    for item in items:
        if wanted in (item.get('name'), item.get('zh')):
            return {'ok': True, **item}
    raise ValueError('not-found')


def search(query, limit=10):
    """按词检索组件：空白拆成的每个词都要命中（名称/中文名/用途/参数/用法/注意），按命中密度排序。

    只回命中的那几个组件，每条自带用途、参数表、现成用法——AI 拿到可直接照抄，不用再读整篇。
    """
    terms = [term.lower() for term in (query or '').split() if term.strip()]
    if not terms:
        return {'ok': True, 'query': query or '', 'hits': []}
    items, _ = _load()
    hits = []
    for item in items:
        haystack = _haystack(item)
        if not all(term in haystack for term in terms):
            continue
        weight = 0
        for term in terms:
            weight += 8 * str(item.get('zh', '')).lower().count(term)
            weight += 8 * str(item.get('name', '')).lower().count(term)
            weight += 3 * str(item.get('purpose', '')).lower().count(term)
            weight += haystack.count(term)
        hits.append({'weight': weight, 'item': item})
    hits.sort(key=lambda hit: (-hit['weight'], hit['item'].get('name', '')))
    out = []
    for hit in hits[:max(1, min(int(limit or 10), 50))]:
        item = hit['item']
        out.append({
            'name': item.get('name', ''),
            'zh': item.get('zh', ''),
            'purpose': item.get('purpose', ''),
            'params': item.get('params', ''),
            'arguments': item.get('arguments') or [],
            'usage': item.get('usage', ''),
            'notes': item.get('notes') or [],
            'tokens': item.get('tokens') or [],
            'source': item.get('source', ''),
        })
    return {'ok': True, 'query': query, 'count': len(out), 'hits': out}
