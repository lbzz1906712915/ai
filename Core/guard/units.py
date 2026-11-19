"""资产台账：把服务、定时任务、运行时、设备、知识与项目收成同一套「受管单元」。

设计口径（2026-11-19 用户定）：
- 唯一台账 = 本模块读取的三处既有定义（config.FIXED_SERVICES / schedule.JOBS /
  assets/runtime/runtime.json）+ catalog/units.toml 的补充声明。任何单元都只在这里汇总一次，
  不在别处再维护第二份清单。
- kind 只决定「渲染分组 + 可用动词」，不影响能不能被管：服务、任务、环境共用 run/start/stop。
- 本模块不直接碰系统命令（走 guard/platform），也不写 HTTP（走 api/units.py）。
"""

import json
import pathlib
import tomllib

from . import config, schedule

CATALOG_PATH = config.PROJECT_ROOT / 'catalog' / 'units.toml'

KINDS = ('service', 'task', 'runtime', 'knowledge', 'device', 'project', 'api')

# 每类单元对外承诺的动词：不支持的一律显式拒绝，不静默成功。
ACTIONS = {
    'service': ('start', 'stop', 'restart'),
    'task': ('run', 'enable', 'disable'),
    'runtime': ('check', 'update', 'rollback', 'channel'),
    'project': ('build',),
    'knowledge': (),
    'device': (),
    'api': (),
}

_catalog_cache = None
_catalog_stamp = None


def _load_catalog():
    """读 catalog/units.toml；文件没改就复用（守护常驻，避免每次端点解析 TOML）。"""
    global _catalog_cache, _catalog_stamp
    try:
        stamp = CATALOG_PATH.stat().st_mtime_ns
    except OSError:
        stamp = None
    if _catalog_cache is not None and stamp == _catalog_stamp:
        return _catalog_cache
    entries = []
    if stamp is not None:
        with CATALOG_PATH.open('rb') as fh:
            data = tomllib.load(fh)
        entries = list(data.get('unit') or [])
    _catalog_cache, _catalog_stamp = entries, stamp
    return entries


def _declared():
    """catalog 声明 → {id: 声明}。kind=alias 的条目单独返回。"""
    units, aliases = {}, {}
    for item in _load_catalog():
        uid = str(item.get('id') or '').strip()
        if not uid:
            raise ValueError('catalog/units.toml 有 unit 缺 id')
        item = dict(item)
        if item.get('kind') == 'alias':
            aliases[uid] = str(item.get('alias_of') or '').strip()
        else:
            units[uid] = item
    return units, aliases


def _runtime_registry():
    """assets/runtime/runtime.json：版本真相源（id/version/path/bin）。"""
    path = pathlib.Path(config.RUNTIME_ROOT) / 'runtime.json'
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return {str(item.get('id')): item for item in data.get('runtimes') or [] if item.get('id')}


def _service_units(base=None):
    if base is None:
        from . import snapshot  # 延迟导入：snapshot 依赖 config/proc，避免循环
        base = snapshot.snapshot()
    state = base.get('services') or {}
    out = []
    for sid, meta in config.FIXED_SERVICES.items():
        if meta.get('alias_of'):
            continue  # 别名不是一个单元，路由层按 canonical() 解析
        live = state.get(sid) or {}
        # detail 直接带 /status 里的整行服务状态：pid、巡检节奏、selfHeal、tag、hasLogs、
        # taskId 全在，App 换成资产面后不用再打第二趟接口拼一张卡。
        detail = dict(live)
        detail.update({k: meta[k] for k in ('taskId',) if meta.get(k)})
        out.append({
            'id': sid,
            'kind': 'task' if meta.get('schedule_task') else 'service',
            'name': meta.get('name') or sid,
            'owner': 'system',
            'status': 'running' if live.get('running') else 'stopped',
            'healthy': bool(live.get('healthy')),
            'port': meta.get('port') or 0,
            'external': bool(meta.get('external')),
            'actions': list(ACTIONS['service']) if not meta.get('schedule_task') else list(ACTIONS['task']),
            'dependsOn': [],
            'detail': detail,
            'taskId': meta.get('schedule_task'),
            # 服务槽位：{config.FIXED_SERVICES} 里登记过的那几行。首页只展示这些，
            # 纯排班任务（情绪面/ETF 等）是 kind=task 但没有槽位，不进服务清单。
            'slot': True,
        })
    return out


def _task_units():
    out = []
    for jid in schedule.JOBS:
        t = schedule.task(jid)
        if not t:
            continue
        out.append({
            'id': jid,
            'kind': 'task',
            'name': t.get('name') or jid,
            'owner': 'system',
            'status': 'enabled' if t.get('enabled') else 'disabled',
            'enabled': bool(t.get('enabled')),
            'healthy': bool(t.get('lastOk')) if t.get('lastRunAt') else None,
            'actions': list(ACTIONS['task']),
            'dependsOn': [],
            # 任务详情原样带上：App 的定时任务卡要 purpose/tag/time/scheduleLabel/nextRunAt，
            # 没必要让客户端为了这些再打一次详情接口。
            'detail': t,
            'removed': bool(t.get('removed')),
        })
    return out


def _runtime_units(declared):
    versions = _runtime_registry()
    out = []
    for uid, meta in versions.items():
        extra = declared.get(uid) or {}
        out.append({
            'id': uid,
            'kind': 'runtime',
            'name': uid,
            'owner': 'system',
            'status': meta.get('version'),
            'healthy': None,
            'version': meta.get('version'),
            'channel': extra.get('channel', 'stable'),
            'provider': extra.get('provider', 'manual'),
            'repo': extra.get('repo'),
            'path': meta.get('path'),
            'bin': meta.get('bin'),
            'actions': list(ACTIONS['runtime']),
            'dependsOn': list(extra.get('depends_on') or []),
        })
    # 声明了但还没装（Windows 首次引导、或换机克隆）：仍然出现在台账里，状态为 missing
    for uid, extra in declared.items():
        if extra.get('kind') != 'runtime' or uid in versions:
            continue
        out.append({
            'id': uid, 'kind': 'runtime', 'name': uid, 'owner': 'system',
            'status': 'missing', 'healthy': False,
            'channel': extra.get('channel', 'stable'),
            'provider': extra.get('provider', 'manual'),
            'repo': extra.get('repo'),
            'path': None, 'bin': None,
            'actions': list(ACTIONS['runtime']),
            'dependsOn': list(extra.get('depends_on') or []),
        })
    return out


def _static_units(declared):
    out = []
    for uid, extra in declared.items():
        kind = extra.get('kind')
        if kind in ('runtime', 'alias') or not kind:
            continue
        if kind not in KINDS:
            raise ValueError(f'catalog 里的 {uid} kind 非法：{kind}')
        out.append({
            'id': uid,
            'kind': kind,
            'name': extra.get('name') or uid,
            'owner': extra.get('owner') or 'system',
            'status': 'missing' if extra.get('version') is None and extra.get('kind') == 'runtime'
                      else (extra.get('note') or 'registered'),
            'healthy': None,
            'actions': list(extra.get('actions') or ACTIONS.get(kind, ())),
            'dependsOn': list(extra.get('depends_on') or []),
            'entry': extra.get('entry'),
            'note': extra.get('note'),
        })
    return out


def _validate(units, aliases):
    """机械校验：id 唯一、依赖存在、服务端口不冲突、别名指向真实单元。启动即失败，不带着脏台账跑。"""
    seen = set()
    for unit in units:
        uid = unit['id']
        if uid in seen:
            raise ValueError(f'台账 id 重复：{uid}')
        seen.add(uid)
    for unit in units:
        for dep in unit.get('dependsOn') or []:
            if dep not in seen:
                raise ValueError(f'{unit["id"]} 依赖了不存在的单元：{dep}')
    ports = {}
    for unit in units:
        port = unit.get('port') or 0
        if unit['kind'] != 'service' or not port:
            continue
        if port in ports:
            raise ValueError(f'服务端口冲突：{unit["id"]} 与 {ports[port]} 都用 {port}')
        ports[port] = unit['id']
    for alias, target in aliases.items():
        if target not in seen:
            raise ValueError(f'别名 {alias} 指向不存在的单元：{target}')
    return True


def units(base=None):
    """全部受管单元（不含别名）；同一 id 只出现一次。

    base 是 snapshot.snapshot() 的结果，首页一次取全时传进来复用，
    避免 /api/v1/snapshot 为了同一份服务状态跑两遍健康探测。
    """
    declared, aliases = _declared()
    merged = {}
    # 顺序即渲染顺序：服务 → 任务 → 运行时 → 知识/设备/项目/API
    overrides = {uid: item for uid, item in declared.items() if uid in config.FIXED_SERVICES}
    for unit in _service_units(base):
        override = overrides.get(unit['id'])
        if override:
            if override.get('kind'):
                unit['kind'] = override['kind']
                unit['actions'] = list(ACTIONS.get(unit['kind'], unit['actions']))
            if override.get('owner'):
                unit['owner'] = override['owner']
        merged[unit['id']] = unit
    service_tasks = {u.get('taskId') for u in merged.values() if u.get('taskId')}
    for unit in _task_units():
        if unit['id'] in merged or unit['id'] in service_tasks:
            # 已被服务槽位收走的任务（android_keepalive）：补运行细节，不重复出行
            row = merged.get(unit['id']) or next(
                (u for u in merged.values() if u.get('taskId') == unit['id']), None)
            if row is not None:
                row.setdefault('detail', {}).update(unit.get('detail') or {})
            continue
        merged[unit['id']] = unit
    for unit in _runtime_units(declared):
        merged[unit['id']] = unit
    for unit in _static_units(declared):
        if unit['id'] not in merged:
            merged[unit['id']] = unit
    # catalog 覆盖：代码里已登记的行按声明改 kind/归属/依赖，实时状态字段原样保留
    for uid, extra in declared.items():
        row = merged.get(uid)
        if row is None:
            continue
        if extra.get('kind') and extra['kind'] != 'alias':
            row['kind'] = extra['kind']
            row['actions'] = list(ACTIONS.get(extra['kind'], row.get('actions') or []))
        for key in ('owner', 'name'):
            if extra.get(key):
                row[key] = extra[key]
        if extra.get('depends_on'):
            row['dependsOn'] = list(extra['depends_on'])
    ordered = list(merged.values())
    _validate(ordered, aliases)
    return ordered


def canonical(unit_id):
    """别名 → 真实单元 id；未知 id 原样返回（由调用方报 404）。"""
    _declared_units, aliases = _declared()
    return aliases.get(unit_id, unit_id)


def unit(unit_id):
    target = canonical(str(unit_id or '').strip())
    for item in units():
        if item['id'] == target:
            return item
    return None


def snapshot():
    """首页一次取全：单元分组 + 设备 + 运行时版本；状态全部派生，不另存。"""
    from . import snapshot as _snap
    base = _snap.snapshot()
    items = units(base)
    groups = []
    for kind in ('service', 'task', 'runtime', 'knowledge', 'device', 'project', 'api'):
        members = [u for u in items if u['kind'] == kind]
        if members:
            groups.append({'kind': kind, 'units': members})
    out = {
        'ok': True,
        'groups': groups,
        'units': items,
        'service': base.get('service'),
        'version': base.get('version'),
        'autoRelaunch': base.get('autoRelaunch'),
        'servicesOrder': [u['id'] for u in items if u.get('slot')],
        'devices': base.get('devices') or [],
        'debugTarget': base.get('debugTarget'),
        'full_disk_access': base.get('full_disk_access'),
        'serverTime': base.get('serverTime'),
    }
    return out


def act(unit_id, verb, body=None):
    """唯一动作通道：按 kind 分派，动词不在承诺清单里就显式拒绝。"""
    body = body if isinstance(body, dict) else {}
    target = canonical(unit_id)
    item = unit(target)
    if item is None:
        raise KeyError(unit_id)
    if verb not in (item.get('actions') or []):
        raise PermissionError(f'{target}（{item["kind"]}）不支持 {verb}；可用：'
                              f'{", ".join(item.get("actions") or []) or "无"}')
    if item['kind'] == 'service':
        return _act_service(target, item, verb)
    if item['kind'] == 'task':
        return _act_task(target, verb, body)
    if item['kind'] == 'runtime':
        from . import env_control
        return env_control.act(target, verb, body)
    if item['kind'] == 'project' and verb == 'build':
        from . import tools
        result = tools.android_build_install() if target == 'fangcun' else None
        return result or {'ok': False, 'message': f'{target} 没有登记构建入口'}
    raise PermissionError(f'{target} 不支持 {verb}')


def _act_service(sid, item, verb):
    from . import proc, runtime, snapshot as _snap
    if item.get('external'):
        return {'ok': False, 'message': f'{sid} 是外部进程，守护只监督不拥有，不执行 {verb}'}
    if verb == 'stop' and runtime.AUTO_RELAUNCH:
        return {'ok': False, 'error': 'auto-relaunch-enabled',
                'message': '自动拉起开启中，先关首页「自动拉起」再手动停止'}
    if verb in ('stop', 'restart'):
        proc.stop_proc(sid)
    if verb == 'restart':
        import time
        time.sleep(1)
    if verb in ('start', 'restart'):
        proc.spawn(sid)
    state = _snap.snapshot().get('services', {}).get(sid, {})
    return {'ok': bool(state.get('running')) if verb != 'stop' else not state.get('running'),
            'id': sid, 'operation': verb, 'state': state}


def _act_task(tid, verb, body):
    if verb == 'run':
        out = schedule.run_now(tid)
        return {'ok': True, 'id': tid, 'ran': True, 'seconds': out.get('seconds'),
                'task': schedule.task(tid)}
    enabled = verb == 'enable'
    return {'ok': True, 'id': tid, 'enabled': enabled, 'task': schedule.set_enabled(tid, enabled)}


def records(unit_id=None, limit=50):
    """运行记录：任务读排班记录，运行时读版本操作记录；服务读控制日志（有就带）。"""
    limit = max(1, min(int(limit or 50), 200))
    target = canonical(unit_id) if unit_id else None
    item = unit(target) if target else None
    if item and item['kind'] == 'task':
        return {'ok': True, 'unit': target, 'kind': 'task', 'records': schedule.runs(target)[-limit:]}
    if item and item['kind'] == 'runtime':
        from . import env_control
        return {'ok': True, 'unit': target, 'kind': 'runtime',
                'records': env_control.records(target)[-limit:]}
    if item:
        return {'ok': True, 'unit': target, 'kind': item['kind'], 'records': []}
    out = []
    for jid in schedule.JOBS:
        for run in schedule.runs(jid)[-5:]:
            out.append({'unit': jid, **(run if isinstance(run, dict) else {'result': run})})
    out.sort(key=lambda r: r.get('at') or r.get('finishedAt') or 0)
    return {'ok': True, 'records': out[-limit:]}
