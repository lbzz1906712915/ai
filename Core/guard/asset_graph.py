"""资产全景图（`GET /api/v1/asset-graph`）：把四域资产拼成一张 nodes/links 给神经网络页画。

为什么在守护拼、不在页面拼（2026-11-27 用户定）：页面只有一条 /api/v1/asset-graph 可取，
而图里的东西分散在六个模块（记忆、文档、技能、组件、接口、单元）。拼法必须只有一处，
否则 App 侧一份、守护一份，两边迟早对不上。这个模块就是那一处。

四域是用户定案的信息架构（替代原来按「先做了哪个页面」长出来的七个主干）：
- 知识 knowledge：记忆、文档
- 能力 capability：技能、组件、工具
- 接口 interface：功能模块 + 路由
- 运行 runtime：服务、任务、运行时、项目、设备、进程内 API

「文件」不是域：它是跨域存储视图，留在 App 侧栏当工具页，不进图。

边的口径：只连真实关系，不编装饰——
- `domain`  分组枢纽挂到它所属的域；
- `contains` 子项挂到所属分组枢纽；
- `claim`   记忆里 claim 的 links= 互指（借 claims.index，不逐篇拉 HTTP）；
- `depends` 受管单元的 dependsOn。

节点的 `page` 写的是「在 App 里去哪看」；没页面的写 None，页面那边就如实说没接入，
不把一个点做成看着亮却点不动的假入口。

缓存 60 秒：一次要读 77 篇记忆元数据 + 31 个单元（单元要跑一次快照，约 0.7 秒），
每次开页面都重算没必要；`force=1` 可绕过（排障用）。
"""
import threading
import time

from . import (claims, components, control, documents, memory, skill_store,
               tool_manifest, units)

# 四域是图的骨架，也是配色与图例的唯一来源：页面只渲染 domains[]，不自己写字面量。
DOMAINS = [
    {'id': 'knowledge', 'name': '知识', 'caption': '记忆与文档',
     'color': '#5AD1C8'},
    {'id': 'capability', 'name': '能力', 'caption': '技能、组件与工具',
     'color': '#7FB4FF'},
    {'id': 'interface', 'name': '接口', 'caption': '功能模块与路由',
     'color': '#C08BFF'},
    {'id': 'runtime', 'name': '运行', 'caption': '服务、任务与运行时',
     'color': '#F3C46B'},
]

_DOMAIN = {d['id']: d for d in DOMAINS}

# 页面目标：`page` 是给用户看的入口名，`target` 是 App 里那一页的稳定标识。
#
# 为什么要 target（2026-11-27 用户定）：神经网络页就跑在 AI资产 的 WebView 里，
# 点一个节点就该跳进对应的原生页。页面若只按显示文案反查，改一个字就断一条路；
# 所以显示名与目标在这里成对定义一次，页面只透传 target，App 只认 target。
PAGES = {
    'home': '仪表盘',
    'memory': '记忆',
    'files': '文件',
    'dev': '开发功能 · 文档',
    'library': '开发功能 · 组件库',
    'api': '中枢',
    'browser': '浏览器 · 应用',
}

# 分组枢纽：域的下一层。`page` 是 App 里真实存在的入口；None = 暂时没有页面，
# 图上与详情面板都照实说，不假装能点进去。
HUBS = [
    {'id': 'hub:memory', 'domain': 'knowledge', 'name': '记忆', 'page': 'memory',
     'hint': '侧边栏「记忆」', 'val': 26},
    {'id': 'hub:doc', 'domain': 'knowledge', 'name': '文档', 'page': 'dev',
     'hint': '侧边栏「开发功能」里的文档清单', 'val': 14},
    # 技能没有专门页面，但就是 assets/skill 下的目录：文件页能直接翻到并读 SKILL.md
    {'id': 'hub:skill', 'domain': 'capability', 'name': '技能', 'page': 'files',
     'hint': '侧边栏「文件」→ AI → assets → skill', 'val': 18},
    {'id': 'hub:component', 'domain': 'capability', 'name': '组件', 'page': 'library',
     'hint': '侧边栏「开发功能」→ 组件库', 'val': 22},
    {'id': 'hub:tool', 'domain': 'capability', 'name': '工具', 'page': 'browser',
     'hint': '浏览器 App 的「应用」栏（含 H5 插件）', 'val': 16},
    {'id': 'hub:api', 'domain': 'interface', 'name': '功能接口', 'page': 'api',
     'hint': '侧边栏「中枢」（按模块分组的接口清单）', 'val': 30},
    {'id': 'hub:service', 'domain': 'runtime', 'name': '服务', 'page': 'home',
     'hint': '首页服务卡片与启停', 'val': 16},
    {'id': 'hub:task', 'domain': 'runtime', 'name': '定时任务', 'page': 'home',
     'hint': '首页定时任务卡', 'val': 12},
    {'id': 'hub:runtime', 'domain': 'runtime', 'name': '运行时', 'page': 'home',
     'hint': '首页环境卡', 'val': 10},
    {'id': 'hub:project', 'domain': 'runtime', 'name': '项目', 'page': 'home',
     'hint': '首页项目卡', 'val': 6},
    {'id': 'hub:device', 'domain': 'runtime', 'name': '设备', 'page': 'home',
     'hint': '首页设备卡', 'val': 6},
    {'id': 'hub:internal', 'domain': 'runtime', 'name': '进程内 API', 'page': 'home',
     'hint': '首页服务卡片', 'val': 6},
]

_HUB = {h['id']: h for h in HUBS}

# 中心 AI（2026-11-27 用户定）：AI 能调取上面这四域的全部资产，所以它放在图的正中心，
# 四个域围着它。它不是第五个域——不进 DOMAINS，因此不出现在底部图例里、也没有自己
# 的开关；它只有一条 `core` 连线连到每个域核，表示"从这一个口子能拿到全部"。
# val 定的是球在屏幕上的大小（屏幕半径 ∝ cbrt(val)）。2200 时竖屏实测半径 51.5px，
# 用户嫌太大；130 实测半径约 20px（直径 40px），仍明显大于域核的 13px，字也放得下。
CORE = {'id': 'core:ai', 'kind': 'ai', 'name': 'AI', 'val': 130,
        'desc': '总控入口：说清要做什么，它按记忆、文档、技能、组件、接口与运行单元的'
                '现状来答复，不必你自己一处处去翻。',
        'hint': '图谱中心：可以直接调取四域的资产'}

# 受管单元的 kind → 挂哪个枢纽。knowledge 类（memory/skill/api-docs 三条）是同一份资产
# 在台账里的登记行，不再是新节点，否则同一个技能在图上出现两次。
_UNIT_HUB = {'service': 'hub:service', 'task': 'hub:task', 'runtime': 'hub:runtime',
             'project': 'hub:project', 'device': 'hub:device', 'api': 'hub:internal'}

CACHE_TTL = 60.0
_CACHE = {'at': 0.0, 'payload': None}
_LOCK = threading.Lock()


def domains():
    """四域骨架（页面图例与配色读它）。"""
    return [dict(d) for d in DOMAINS]


def graph(force=False):
    """整张图：{ok, domains[], nodes[], links[], stats{warnings[]}}，进程内缓存 60 秒。"""
    now = time.monotonic()
    with _LOCK:
        if not force and _CACHE['payload'] is not None and now - _CACHE['at'] < CACHE_TTL:
            return _CACHE['payload']
    payload = _build()
    with _LOCK:
        _CACHE['at'] = time.monotonic()
        _CACHE['payload'] = payload
    return payload


def _build():
    nodes, links, warnings = [], [], []
    seen = set()

    def node(nid, kind, name, hub, val=3, desc='', page=None, **extra):
        if nid in seen:
            return
        seen.add(nid)
        domain = _HUB[hub]['domain'] if hub in _HUB else hub
        # page 存的是 App 里的目标键（见 PAGES），同时把显示名发下去：
        # 页面要能显示「去 App 里打开：中枢」，App 只按 target 认页，不按这段中文反查。
        target = page if page in PAGES else None
        nodes.append({'id': nid, 'kind': kind, 'name': name, 'domain': domain,
                      'hub': hub if hub in _HUB else '', 'val': val,
                      'desc': desc, 'page': PAGES[target] if target else None,
                      'target': target, **extra})

    def link(source, target, kind):
        if source in seen and target in seen:
            links.append({'source': source, 'target': target, 'kind': kind})

    # 骨架：四域 + 分组枢纽
    for d in DOMAINS:
        node('domain:' + d['id'], 'domain', d['name'], d['id'], val=40,
             desc=d['caption'], page=None, domain_id=d['id'],
             hint='骨架分组：点开它的枢纽看具体入口')
    # 中心 AI：不属于任何一个域（domain 留空），只和四个域核相连。
    # 页面按 kind==='ai' 认它，不靠顺序。
    nodes.append({'id': CORE['id'], 'kind': CORE['kind'], 'name': CORE['name'],
                  'domain': '', 'hub': '', 'val': CORE['val'],
                  'desc': CORE['desc'], 'page': None, 'target': None,
                  'hint': CORE['hint'], 'center': True})
    seen.add(CORE['id'])
    for d in DOMAINS:
        link(CORE['id'], 'domain:' + d['id'], 'core')
    for h in HUBS:
        node(h['id'], 'hub', h['name'], h['domain'], val=h['val'], desc=h['hint'],
             page=h['page'], hint=h['hint'])
        link(h['id'], 'domain:' + h['domain'], 'domain')

    # 记忆：元数据直接读索引模块（App 的「记忆」页同一份），不逐篇拉 HTTP
    try:
        for doc in memory.index_docs().get('docs') or []:
            nid = 'mem:' + doc['file']
            node(nid, 'memory', doc.get('name') or doc['file'], 'hub:memory', val=4,
                 desc=doc.get('description') or '', page='memory',
                 ref=doc['file'], group=doc.get('group') or '', updated=doc.get('updated') or '')
            link(nid, 'hub:memory', 'contains')
    except Exception as exc:  # 单个源坏了不拖垮整张图
        warnings.append('记忆不可用：%s' % exc)

    # 文档板块
    try:
        for sec in documents.sections().get('sections') or []:
            nid = 'doc:' + sec['id']
            node(nid, 'doc', sec.get('title') or sec['id'], 'hub:doc', val=8,
                 desc='%s · %.1f KB' % (sec.get('group') or '', (sec.get('bytes') or 0) / 1024.0),
                 page='dev', ref=sec['id'], group=sec.get('group') or '')
            link(nid, 'hub:doc', 'contains')
    except Exception as exc:
        warnings.append('文档不可用：%s' % exc)

    # 技能（工具面技能库的同一个 list_skills，不另扫目录）
    try:
        for sk in skill_store.list_skills().get('skills') or []:
            nid = 'skill:' + sk['name']
            node(nid, 'skill', sk['name'], 'hub:skill', val=6,
                 desc=sk.get('description') or '', page='files',
                 ref=sk['name'], hint='assets/skill/%s/SKILL.md' % sk['name'])
            link(nid, 'hub:skill', 'contains')
    except Exception as exc:
        warnings.append('技能不可用：%s' % exc)

    # 组件（登记表生成的索引）
    try:
        for item in components.listing().get('components') or []:
            nid = 'comp:' + item['name']
            node(nid, 'component', item.get('zh') or item['name'], 'hub:component', val=3,
                 desc=item.get('purpose') or '', page='library',
                 ref=item['name'], code=item.get('params') or '')
            link(nid, 'hub:component', 'contains')
    except Exception as exc:
        warnings.append('组件索引不可用：%s' % exc)

    # 工具宫格与 H5 插件
    try:
        for tool in tool_manifest.tools():
            nid = 'tool:' + tool['id']
            node(nid, 'tool', tool.get('name') or tool['id'], 'hub:tool', val=4,
                 desc=tool.get('description') or '', page='browser',
                 ref=tool['id'], plugin=tool.get('h5') or '')
            link(nid, 'hub:tool', 'contains')
    except Exception as exc:
        warnings.append('工具清单不可用：%s' % exc)

    # 接口：模块 + 路由，模块与 App 的接口文档页同一份分组实现
    try:
        for mod, routes in control.grouped_routes(with_spec=False):
            mid = 'api:' + mod
            node(mid, 'module', mod, 'hub:api', val=12,
                 desc='%d 条接口' % len(routes), page='api', ref=mod)
            link(mid, 'hub:api', 'contains')
            for route in routes:
                rid = 'route:%s:%s' % (route['method'], route['path'])
                node(rid, 'route', route['path'], 'hub:api', val=2,
                     desc='%s %s' % (route['method'], route.get('summary') or ''),
                     page='api', ref='%s %s' % (route['method'], route['path']),
                     method=route['method'], module=mod)
                link(rid, mid, 'contains')
    except Exception as exc:
        warnings.append('接口清单不可用：%s' % exc)

    # 运行类受管单元（服务/任务/运行时/项目/设备/进程内 API）
    try:
        rows = units.units()   # 跑一次快照就够：再调一次要多等一个快照周期
        for unit in rows:
            hub = _UNIT_HUB.get(unit.get('kind'))
            if hub is None:
                continue
            nid = 'unit:' + unit['id']
            node(nid, 'unit', unit.get('name') or unit['id'], hub, val=5,
                 desc='%s · %s' % (unit.get('kind'), unit.get('status') or ''),
                 page=_HUB[hub]['page'], ref=unit['id'],
                 unit_kind=unit.get('kind'), status=unit.get('status') or '')
            link(nid, hub, 'contains')
        for unit in rows:
            for dep in unit.get('dependsOn') or []:
                link('unit:' + unit['id'], 'unit:' + dep, 'depends')
    except Exception as exc:
        warnings.append('受管单元不可用：%s' % exc)

    # 记忆主张互指：claim 的 links= 指向另一个 claim id，落到所属文件的记忆节点上
    try:
        index = claims.index()          # 主张级索引，直接读文件，不逐篇打 HTTP
        owner = {}
        for claim in index:
            owner.setdefault(claim['id'], claim['file'])
        pairs = set()
        for claim in index:
            for target in claim.get('links') or []:
                other = owner.get(target)
                if not other or other == claim['file']:
                    continue
                a, b = sorted(('mem:' + claim['file'], 'mem:' + other))
                pairs.add((a, b))
        for a, b in sorted(pairs):
            link(a, b, 'claim')
    except Exception as exc:
        warnings.append('主张互引不可用：%s' % exc)

    stats = {'nodes': len(nodes), 'links': len(links),
             'byDomain': {}, 'byKind': {}, 'byLink': {}}
    for n in nodes:
        stats['byDomain'][n['domain']] = stats['byDomain'].get(n['domain'], 0) + 1
        stats['byKind'][n['kind']] = stats['byKind'].get(n['kind'], 0) + 1
    for l in links:
        stats['byLink'][l['kind']] = stats['byLink'].get(l['kind'], 0) + 1
    stats['generatedAt'] = time.strftime('%Y-%m-%dT%H:%M:%S')
    stats['warnings'] = warnings
    return {'ok': True, 'domains': domains(), 'nodes': nodes, 'links': links, 'stats': stats}
