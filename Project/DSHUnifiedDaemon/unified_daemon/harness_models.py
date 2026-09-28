"""Harness/Goose 模型清单：守护侧模型库是唯一真相源，投影到两边。

边界：
- 真相源是模型库（model_store，~/.dsh/models.db），库里装的是一份"现有 Harness 模型
  配置"的整理结果；Harness settings 与 Goose 供应商 JSON 都是投影产物，可由库里内容
  随时重建，不再手工编辑。
- 不打供应商上游：清单只由库里内容决定（首次建库从现有 Harness 配置整理一次），
  所以读取是本地操作，不依赖任何供应商是否可达、也没有额度/超时问题。
- 供应商元信息（baseURL/apiKeyEnv/displayName/settingsNs/settingsPath）仍以 Harness
  配置为准，库里只存模型清单，不抄第二份。
- Harness 配置里新增/改过的模型会被吸收进库，但"配置里没有"不等于删除——下架要走接口。
- Harness 侧走官方 RPC（settings/mutate + 版本冲突保护）；Goose 侧原子写供应商 JSON，
  仅在 goose 正在运行时重启它（配置是启动时读的，没跑就不用管）。
- 只为目录下已存在的 Goose 供应商文件投影，不凭空造供应商；文件里库里没有的模型
  原样保留，不因为投影而悄悄丢掉。
- 不调用 session/selectModel，不改变任何会话当前模型。
"""
import json
import threading
import time

from . import config, model_store, util

# 旧版可见性覆盖层（只读一次做迁移种子，之后不再写）。
_LEGACY_STATE_FILE = config.STATE_DIR / 'harness-model-visibility.json'
# Harness 供应商 id → Goose 自定义供应商文件名（不含 .json）。
_GOOSE_FILES = {'bai': 'bai', 'meta': 'meta', 'tokenhub-gpt': 'tokenhub'}
# 库里管理、投影时单独摆位置的字段；其余字段进 extra 原样带回。
_MANAGED_KEYS = ('id', 'name', 'contextWindow', 'maxTokens')

_LOCK = threading.RLock()


def _rpc(method, args=None):
    from . import archive
    return archive._rpc(method, args or {})


def _path_get(value, path):
    for key in path:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


def _extra(model):
    """Harness 模型对象里我们不管理的字段（thinking/reasoningEffort 之类）。"""
    return {k: v for k, v in model.items() if k not in _MANAGED_KEYS}


def _provider_entries():
    """Harness 供应商元信息 + 该供应商命名空间的当前配置值。"""
    configurable = {}
    for item in _rpc('llm/listConfigurableProviders') or []:
        if isinstance(item, dict) and item.get('provider'):
            configurable[item['provider']] = item
    namespaces = {}
    for item in (_rpc('settings/describe') or {}).get('namespaces') or []:
        if isinstance(item, dict) and item.get('ns'):
            namespaces[item['ns']] = item
    entries = {}
    for info in _rpc('llm/listProviders') or []:
        if not isinstance(info, dict) or not info.get('id'):
            continue
        provider = info['id']
        entry = configurable.get(provider) or {}
        namespace = namespaces.get(entry.get('settingsNs') or '') or {}
        container = _path_get(namespace.get('value') or {}, entry.get('settingsPath') or [])
        entries[provider] = {
            'id': provider,
            'name': info.get('name') or entry.get('displayName') or provider,
            'settingsNs': entry.get('settingsNs'),
            'settingsPath': entry.get('settingsPath') or [],
            'revision': namespace.get('revision'),
            'namespace': namespace,
            'value': container if isinstance(container, dict) else {},
        }
    return entries


def _harness_models(meta):
    """Harness 配置里该供应商当前挂着的模型（手工编辑的入口）。"""
    return [m for m in (meta['value'].get('models') or [])
            if isinstance(m, dict) and isinstance(m.get('id'), str) and m['id'].strip()]


def _default_selection():
    for item in (_rpc('settings/describe') or {}).get('namespaces') or []:
        if isinstance(item, dict) and item.get('ns') == 'agent-default-model':
            return item.get('value') or {}
    return {}


def _seed_if_empty(entries):
    """库空时把"现有 Harness 模型配置"整理一次入库（外加旧可见性覆盖层的关闭记录）。

    只认 Harness 配置，不去供应商上游拉目录：清单要能离线、稳定地重建，
    上游有没有这个模型、能不能连上，都不该决定守护侧看到什么。"""
    if not model_store.is_empty():
        return False
    legacy = util.read_json_file(_LEGACY_STATE_FILE, {}) or {}
    disabled = legacy.get('disabled') if isinstance(legacy.get('disabled'), dict) else {}
    for provider, meta in entries.items():
        rows = []
        for model in _harness_models(meta):
            rows.append({'id': model['id'], 'name': model.get('name') or model['id'],
                         'contextWindow': model.get('contextWindow'),
                         'maxTokens': model.get('maxTokens'),
                         'extra': _extra(model), 'enabled': True})
        known = {row['id'] for row in rows}
        for model_id, model in (disabled.get(provider) or {}).items():
            if model_id in known or not isinstance(model, dict):
                continue
            rows.append({'id': model_id, 'name': model.get('name') or model_id,
                         'contextWindow': model.get('contextWindow'),
                         'maxTokens': model.get('maxTokens'),
                         'extra': _extra(model), 'enabled': False})
        if rows:
            model_store.replace_provider(provider, rows)
    return True


def _absorb(provider, meta):
    """把 Harness 配置里的手工改动吸收进库（配置赢），避免下次投影把它抹掉。

    只吸收"加了什么"和"参数改了什么"，不按缺席关模型：Harness 配置里没有某个
    模型只是投影产物（比如刚建库时 Goose 独有的模型还没写过去），不是删除指令。
    反过来，手工从 Harness 配置里删模型也不再生效——下一次投影会按库补回来，
    要下架就走接口关掉或删除。"""
    if not meta.get('settingsNs') or not meta.get('settingsPath'):
        return
    configured = {}
    for model in _harness_models(meta):
        configured[model['id']] = model
    stored = {m['id']: m for m in model_store.list_models(provider)}
    for model_id, model in configured.items():
        current = stored.get(model_id)
        if current is None:
            model_store.upsert_model(provider, model_id, model.get('name'), model.get('contextWindow'),
                                     model.get('maxTokens'), enabled=True, extra=_extra(model))
        elif (current['name'], current['contextWindow'], current['maxTokens']) != \
                (model.get('name') or model_id, model.get('contextWindow'), model.get('maxTokens')):
            model_store.upsert_model(provider, model_id, model.get('name'), model.get('contextWindow'),
                                     model.get('maxTokens'), enabled=current['enabled'],
                                     extra=_extra(model))


def _require_entry(provider):
    if not isinstance(provider, str) or not provider.strip():
        raise ValueError('provider 必须是非空字符串')
    entries = _provider_entries()
    meta = entries.get(provider.strip())
    if meta is None:
        raise ValueError(f'未知或未配置的供应商：{provider}')
    return meta


def _guard_removal(provider, model_id):
    """关掉/删掉一个模型前的两条硬线：默认模型、每组至少留一个。"""
    selected = _default_selection()
    if selected.get('provider') == provider and selected.get('model') == model_id:
        raise ValueError('当前 Harness 默认模型不能关闭，请先在 Harness 中更换默认模型')
    keep = [m for m in model_store.list_models(provider) if m['enabled'] and m['id'] != model_id]
    if not keep:
        raise ValueError('每个供应商至少保留一个启用模型，不能全部关闭')


def _payload(entries=None):
    """对外清单：库里现有模型（含关闭态），顺序按入库先后。

    不打上游：库是唯一真相源，读完顺手把 Harness 配置的手工改动吸收进来，
    发现两边不一致就补一次投影（幂等，一致时一次都不写）。"""
    entries = entries if entries is not None else _provider_entries()
    _seed_if_empty(entries)
    providers = []
    for provider, meta in entries.items():
        _absorb(provider, meta)
        stored = model_store.list_models(provider)
        models = [{'id': m['id'], 'name': m['name'], 'enabled': m['enabled']} for m in stored]
        providers.append({'id': provider, 'name': meta['name'], 'models': models,
                          'configured': True})
    return {'ok': True, 'providers': providers}


def _reconcile(entries):
    """Harness 配置被手工改过时，把投影拉回库里状态；一致时一个文件都不动。

    库是真相源，但 settings.yaml 是可以被手改的；读取时对齐一次，清单才不会
    一边显示启用、实际配置里却没有。"""
    fixed = {}
    for provider, meta in entries.items():
        if not meta.get('settingsNs') or not meta.get('settingsPath'):
            continue
        stored = [m['id'] for m in model_store.list_models(provider) if m['enabled']]
        configured = [m['id'] for m in _harness_models(meta)]
        if stored == configured:
            continue
        try:
            _project(provider, meta)
            fixed[provider] = {'before': configured, 'after': stored}
        except Exception as exc:
            fixed[provider] = {'before': configured, 'after': stored, 'error': str(exc)}
    return fixed


def list_models():
    with _LOCK:
        entries = _provider_entries()
        payload = _payload(entries)
        fixed = _reconcile(entries)
        if fixed:
            payload['reconciled'] = fixed
        return payload


def set_enabled(provider, model_id, enabled):
    if not isinstance(model_id, str) or not model_id.strip():
        raise ValueError('model 必须是非空字符串')
    if not isinstance(enabled, bool):
        raise ValueError('enabled 必须是布尔值')
    model_id = model_id.strip()
    with _LOCK:
        meta = _require_entry(provider)
        provider = meta['id']
        _seed_if_empty(_provider_entries())
        _absorb(provider, meta)
        current = model_store.get_model(provider, model_id)
        if enabled:
            if current is None:
                # 不再去上游探目录：库里没有就是没配置过，先 upsert 加进来。
                raise ValueError(f'当前配置中没有模型：{model_id}；新增模型请用 upsert 带上名称与参数')
            model_store.set_enabled(provider, model_id, True)
        else:
            if current is None:
                raise ValueError(f'当前配置中没有模型：{model_id}')
            _guard_removal(provider, model_id)
            model_store.set_enabled(provider, model_id, False)
        return _apply(provider, meta)


def upsert_model(provider, model_id, name=None, context_window=None, max_tokens=None, enabled=None):
    """新增或改写一个模型（库里写，随后投影到 Harness/Goose）。"""
    if not isinstance(model_id, str) or not model_id.strip():
        raise ValueError('model 必须是非空字符串')
    if name is not None and (not isinstance(name, str) or not name.strip()):
        raise ValueError('name 必须是非空字符串')
    for label, value in (('contextWindow', context_window), ('maxTokens', max_tokens)):
        if value is not None and (not isinstance(value, int) or isinstance(value, bool) or value <= 0):
            raise ValueError(f'{label} 必须是正整数')
    if enabled is not None and not isinstance(enabled, bool):
        raise ValueError('enabled 必须是布尔值')
    model_id = model_id.strip()
    with _LOCK:
        meta = _require_entry(provider)
        provider = meta['id']
        _seed_if_empty(_provider_entries())
        _absorb(provider, meta)
        current = model_store.get_model(provider, model_id)
        if current is None and enabled is False:
            raise ValueError('新增模型不能直接是关闭状态')
        if current is not None and current['enabled'] and enabled is False:
            _guard_removal(provider, model_id)
        # 没给 enabled 时：老模型保持原状，新模型默认启用（新增就是要用）。
        if enabled is None:
            enabled = current['enabled'] if current else True
        model_store.upsert_model(provider, model_id, name, context_window, max_tokens, enabled=enabled)
        return _apply(provider, meta)


def remove_model(provider, model_id):
    if not isinstance(model_id, str) or not model_id.strip():
        raise ValueError('model 必须是非空字符串')
    model_id = model_id.strip()
    with _LOCK:
        meta = _require_entry(provider)
        provider = meta['id']
        _seed_if_empty(_provider_entries())
        _absorb(provider, meta)
        current = model_store.get_model(provider, model_id)
        if current is None:
            raise ValueError(f'模型库里没有这个模型：{model_id}')
        if current['enabled']:
            _guard_removal(provider, model_id)
        model_store.remove_model(provider, model_id)
        return _apply(provider, meta)


def _project_harness(provider, meta, models):
    namespace = meta.get('settingsNs')
    path = meta.get('settingsPath') or []
    if not namespace or not path:
        return {'ok': False, 'message': f'{provider} 没有可写的 Harness 设置命名空间，Harness 侧未投影'}
    try:
        _rpc('settings/mutate', {'ns': namespace,
                                 'ops': [{'op': 'set', 'path': path + ['models'], 'value': models}],
                                 'expectedRevision': meta.get('revision')})
        return {'ok': True, 'message': '已写入 Harness 配置'}
    except Exception as exc:  # 版本冲突/写入失败都要如实回报，不能当成功
        return {'ok': False, 'message': f'写入 Harness 配置失败：{exc}'}


def _restart_goose():
    """goose 只在启动时读供应商文件：正在跑才重启，没跑就不动。"""
    try:
        from . import proc
        if proc.existing_pid('goose') is None:
            return False, 'goose 未运行，下次启动即生效'
        proc.stop_proc('goose')
        time.sleep(1)
        proc.spawn('goose')
        return True, 'goose 已重启并重读配置'
    except Exception as exc:
        return False, f'goose 重启失败（配置已写入，需手工重启）：{exc}'


def _project_goose(provider, meta, enabled_models, known_ids):
    name = _GOOSE_FILES.get(provider)
    if not name:
        return {'ok': True, 'skipped': '该供应商没有对应的 goose 配置文件'}
    path = config.GOOSE_PROVIDERS_DIR / f'{name}.json'
    document = util.read_json_file(path, None)
    if not isinstance(document, dict):
        return {'ok': True, 'skipped': f'goose 供应商文件不存在或不可读：{path}'}
    base = meta['value'].get('baseURL') or meta['value'].get('baseUrl')
    if isinstance(base, str) and base.strip():
        document['base_url'] = base
    env_name = meta['value'].get('apiKeyEnv')
    if isinstance(env_name, str) and env_name.strip():
        document['api_key_env'] = env_name
    # 库里没有参数、但 Goose 现有条目里有的，沿用原值：宁缺勿造，但也不无故丢配置。
    existing = {}
    for item in document.get('models') or []:
        if isinstance(item, dict) and isinstance(item.get('name'), str):
            existing[item['name']] = item
    entries = []
    for model in enabled_models:
        old = existing.get(model['id']) or {}
        item = {'name': model['id']}
        context_window = model['contextWindow'] if model['contextWindow'] is not None \
            else old.get('context_limit')
        max_tokens = model['maxTokens'] if model['maxTokens'] is not None else old.get('max_tokens')
        if context_window is not None:
            item['context_limit'] = context_window
        if max_tokens is not None:
            item['max_tokens'] = max_tokens
        entries.append(item)
    # 库压根不认识的条目原样保留：投影不是删配置的入口，要不要收进库由人工决定；
    # 但库里认识、只是被关掉的模型必须从 Goose 拿掉，否则"关掉"在 Goose 侧不生效。
    kept = []
    for model_id, item in existing.items():
        if model_id not in known_ids:
            entries.append(item)
            kept.append(model_id)
    document['models'] = entries
    util.write_json_file(path, document, indent=2)
    restarted, message = _restart_goose()
    return {'ok': True, 'path': str(path), 'models': len(entries),
            'kept': kept, 'restarted': restarted, 'message': message}


def _project(provider, meta):
    stored = model_store.list_models(provider)
    enabled = [m for m in stored if m['enabled']]
    if not enabled:
        raise ValueError('每个供应商至少保留一个启用模型，不能全部关闭')
    known_ids = {m['id'] for m in stored}
    models = []
    for model in enabled:
        item = {'id': model['id']}
        if model['name']:
            item['name'] = model['name']
        if model['contextWindow'] is not None:
            item['contextWindow'] = model['contextWindow']
        if model['maxTokens'] is not None:
            item['maxTokens'] = model['maxTokens']
        item.update(model['extra'] or {})
        models.append(item)
    return {'harness': _project_harness(provider, meta, models),
            'goose': _project_goose(provider, meta, enabled, known_ids)}


def _apply(provider, meta):
    """改完库立刻投影，回包带上投影结果，调用方一眼看到两边落没落。"""
    projection = _project(provider, meta)
    payload = _payload()
    payload['projection'] = projection
    return payload
