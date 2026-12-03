"""技能视图：OpenCode 自带技能 + AI 资产技能库，两份分开列（App「技能」页）。

口径（2026-12-03 用户定）：
- 自带技能来自 serve 的 `GET /skill`，它把内置技能与资产技能一起回，用 path 前缀区分：
  `skill://<id>/SKILL.md` 是 OpenCode 自带的，绝对路径的是资产目录里的；
- 资产技能只认 `skill_store.list_skills()`（技能库唯一真相源），不另扫目录；
- 清单只给名字与描述，正文走 `content()` 单取（整篇）——清单里塞全文等于每次刷新都传十倍数据。
"""
from . import bridge, skill_store

BUILTIN_PREFIX = 'skill://'


def _serve_entries():
    """serve 的全部技能条目；serve 没起来时抛异常由调用方决定怎么兜。"""
    entries = bridge.skills()
    return [e for e in entries or [] if isinstance(e, dict)]


def _builtin(entries):
    """从 serve 的技能目录里挑出自带的那些（path 是 skill:// 前缀）。"""
    out = []
    for entry in entries:
        if not str(entry.get('path') or '').startswith(BUILTIN_PREFIX):
            continue
        name = str(entry.get('id') or '').strip()
        if not name:
            continue
        out.append({
            'name': name,
            'title': str(entry.get('name') or name),
            'description': str(entry.get('description') or '').strip(),
        })
    out.sort(key=lambda s: s['name'])
    return out


def listing():
    """两份清单：OpenCode 自带、资产技能；自带取不到时如实带 warning，资产部分照出。"""
    warnings = []
    try:
        builtin = _builtin(_serve_entries())
    except Exception as exc:  # noqa: BLE001 — serve 没起来只影响自带那一段
        warnings.append(f'OpenCode 自带技能读取失败：{exc}')
        builtin = []
    local = []
    for item in skill_store.list_skills().get('skills') or []:
        local.append({
            'name': item.get('name') or '',
            'title': item.get('name') or '',
            'description': (item.get('description') or '').strip(),
            'bytes': item.get('bytes') or 0,
            'updated': item.get('updated') or '',
        })
    groups = [
        {'source': 'builtin', 'label': 'OpenCode 自带', 'count': len(builtin), 'skills': builtin},
        {'source': 'asset', 'label': '我的资产', 'count': len(local), 'skills': local},
    ]
    return {'ok': True, 'count': len(builtin) + len(local),
            'groups': groups, 'warnings': warnings}


def content(name):
    """某个技能的 SKILL.md 全文。

    先查资产技能库（可改的那 7 个），没有再问 serve（自带的三个只在它那儿）；
    两边都没有就是不存在。source 如实标，App 才知道这份正文能不能改。
    """
    name = str(name or '').strip()
    if not name:
        raise FileNotFoundError(name)
    try:
        data = skill_store.get_skill(name)
        return {'ok': True, 'name': name, 'source': 'asset',
                'description': data.get('description') or '',
                'content': data.get('content') or '',
                'files': data.get('files') or []}
    except FileNotFoundError:
        pass
    for entry in _serve_entries():
        if str(entry.get('id') or '') != name:
            continue
        if not str(entry.get('path') or '').startswith(BUILTIN_PREFIX):
            continue
        return {'ok': True, 'name': name, 'source': 'builtin',
                'description': str(entry.get('description') or ''),
                'content': str(entry.get('content') or ''),
                'files': []}
    raise FileNotFoundError(name)
