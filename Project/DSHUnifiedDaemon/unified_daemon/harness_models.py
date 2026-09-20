"""Harness 模型目录与兼容优先的可见性开关。

边界：
- 目录和供应商分组来自 Harness 官方 RPC，不从额度接口猜模型。
- 开关只改对应供应商 settings 的 models 数组；其他配置字段不碰。
- 关闭前把完整模型对象备份到守护状态，重新打开时原样恢复。
- 不调用 session/selectModel，不改变任何会话当前模型。
"""
import json
import pathlib
import threading

from . import archive, config, util

_STATE_FILE = config.STATE_DIR / 'harness-model-visibility.json'
_LOCK = threading.RLock()


def _read_state():
    value = util.read_json_file(_STATE_FILE, {})
    return value if isinstance(value, dict) else {}


def _write_state(value):
    _STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    util.write_json_file(_STATE_FILE, value)


def _rpc(method, args=None):
    return archive._rpc(method, args or {})


def _configurable():
    rows = _rpc('llm/listConfigurableProviders')
    return {x.get('provider'): x for x in rows if isinstance(x, dict) and x.get('provider')}


def _settings(namespaces):
    return {x.get('ns'): x for x in namespaces if isinstance(x, dict) and x.get('ns')}


def _path_get(value, path):
    for key in path:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


def _model_key(provider, model):
    return f'{provider}\x00{model}'


def _catalog_rows():
    catalog = _rpc('session/modelCatalog')
    groups = catalog.get('groups', []) if isinstance(catalog, dict) else []
    return {g.get('id'): g for g in groups if isinstance(g, dict) and g.get('id')}


def _model_list(entry, namespace):
    value = namespace.get('value', {}) if isinstance(namespace, dict) else {}
    models = _path_get(value, entry.get('settingsPath', []))
    models = models.get('models') if isinstance(models, dict) else None
    return [x for x in (models or []) if isinstance(x, dict) and x.get('id')]


def _visible_rows():
    configurable = _configurable()
    settings = _settings((_rpc('settings/describe') or {}).get('namespaces', []))
    catalog = _catalog_rows()
    state = _read_state()
    disabled = state.get('disabled', {}) if isinstance(state.get('disabled'), dict) else {}
    rows = []
    provider_ids = list(catalog)
    for provider in disabled:
        if provider not in provider_ids:
            provider_ids.append(provider)
    for provider in provider_ids:
        group = catalog.get(provider, {})
        entry = configurable.get(provider, {})
        ns = settings.get(entry.get('settingsNs', ''))
        current = _model_list(entry, ns or {})
        disabled_for_provider = disabled.get(provider, {})
        by_id = {m.get('id'): m for m in current}
        for model_id, model in disabled_for_provider.items():
            if model_id not in by_id and isinstance(model, dict):
                by_id[model_id] = model
        live_models = {m.get('id'): m for m in group.get('models', []) if isinstance(m, dict)}
        models = []
        for model_id, model in by_id.items():
            models.append({
                'id': model_id,
                'name': model.get('name') or live_models.get(model_id, {}).get('name') or model_id,
                'enabled': model_id not in disabled_for_provider,
                'available': model_id in live_models or model_id in by_id,
            })
        if not models:
            continue
        rows.append({'id': provider, 'name': group.get('name') or entry.get('displayName') or provider,
                     'models': models})
    return {'ok': True, 'providers': rows}


def list_models():
    with _LOCK:
        return _visible_rows()


def _find_entry(provider):
    entry = _configurable().get(provider)
    if not entry:
        raise ValueError(f'未知或未配置的供应商：{provider}')
    return entry


def set_enabled(provider, model_id, enabled):
    if not isinstance(provider, str) or not provider.strip() or not isinstance(model_id, str) or not model_id.strip():
        raise ValueError('provider 和 model 必须是非空字符串')
    if not isinstance(enabled, bool):
        raise ValueError('enabled 必须是布尔值')
    provider = provider.strip()
    model_id = model_id.strip()
    with _LOCK:
        entry = _find_entry(provider)
        describe = _rpc('settings/describe')
        namespaces = _settings(describe.get('namespaces', []))
        ns_name = entry.get('settingsNs')
        namespace = namespaces.get(ns_name)
        if not namespace:
            raise ValueError(f'供应商配置不存在：{provider}')
        path = entry.get('settingsPath', [])
        value = namespace.get('value', {})
        container = _path_get(value, path)
        if not isinstance(container, dict):
            raise ValueError(f'供应商配置路径不存在：{provider}')
        current = [m for m in (container.get('models') or []) if isinstance(m, dict) and m.get('id')]
        state = _read_state()
        if not enabled:
            selected = namespaces.get('agent-default-model', {}).get('value', {})
            if selected.get('provider') == provider and selected.get('model') == model_id:
                raise ValueError('当前 Harness 默认模型不能关闭，请先在 Harness 中更换默认模型')
        disabled = state.setdefault('disabled', {})
        disabled_for_provider = disabled.setdefault(provider, {})
        by_id = {m.get('id'): m for m in current}
        if enabled:
            model = disabled_for_provider.get(model_id)
            if not isinstance(model, dict):
                raise ValueError('该模型没有可恢复的原始配置，请先在 Harness 模型设置中配置它')
            if model_id not in by_id:
                current.append(model)
            disabled_for_provider.pop(model_id, None)
        else:
            model = by_id.get(model_id)
            if model is None:
                raise ValueError(f'当前配置中没有模型：{model_id}')
            if len(current) <= 1:
                raise ValueError('每个供应商至少保留一个模型，不能全部关闭')
            disabled_for_provider[model_id] = model
            current = [m for m in current if m.get('id') != model_id]
        if disabled_for_provider:
            disabled[provider] = disabled_for_provider
        else:
            disabled.pop(provider, None)
        ops = [{'op': 'set', 'path': path + ['models'], 'value': current}]
        _rpc('settings/mutate', {'ns': ns_name, 'ops': ops,
                                 'expectedRevision': namespace.get('revision')})
        _write_state(state)
        return _visible_rows()
