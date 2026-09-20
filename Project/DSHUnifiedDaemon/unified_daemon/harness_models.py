"""Harness 模型目录与兼容优先的可见性开关。

边界：
- 目录和供应商分组来自 Harness 官方 RPC，不从额度接口猜模型。
- 开关只改对应供应商 settings 的 models 数组；其他配置字段不碰。
- 关闭前把完整模型对象备份到守护状态，重新打开时原样恢复。
- 不调用 session/selectModel，不改变任何会话当前模型。
"""
import json
import os
import threading
import urllib.error
import urllib.request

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


def _provider_key(provider, value):
    env_name = value.get('apiKeyEnv') if isinstance(value, dict) else None
    if isinstance(env_name, str) and os.environ.get(env_name):
        return os.environ[env_name]
    aliases = {'deepseek-official': 'deepseek', 'tokenhub-gpt': 'tokenhub', 'bai': 'bai', 'meta': 'meta'}
    return config.provider_api_key(aliases.get(provider, provider))


def _discover_provider(provider, value):
    """从供应商兼容的 GET /models 读取完整目录，不修改 Harness 配置。"""
    base = (value or {}).get('baseURL') or (value or {}).get('baseUrl')
    if not isinstance(base, str) or not base.strip():
        return []
    url = base.rstrip('/') + '/models'
    headers = {'Accept': 'application/json', 'User-Agent': 'DSH-ServiceManager/1.0'}
    key = _provider_key(provider, value or {})
    if key:
        headers['Authorization'] = 'Bearer ' + key
    req = urllib.request.Request(url, headers=headers, method='GET')
    try:
        with urllib.request.urlopen(req, timeout=12) as response:
            payload = json.loads(response.read(4 * 1024 * 1024 + 1).decode('utf-8'))
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError, ValueError):
        return []
    raw = payload.get('data') if isinstance(payload, dict) else None
    if not isinstance(raw, list):
        raw = payload.get('models') if isinstance(payload, dict) else None
    if not isinstance(raw, list):
        return []
    out = []
    seen = set()
    for item in raw:
        if isinstance(item, str):
            model_id, name = item, item
        elif isinstance(item, dict):
            model_id = item.get('id') or item.get('model')
            name = item.get('name') or model_id
        else:
            continue
        if isinstance(model_id, str) and model_id.strip() and model_id not in seen:
            seen.add(model_id)
            out.append({'id': model_id, 'name': name or model_id})
    return out


def _model_list(entry, namespace):
    value = namespace.get('value', {}) if isinstance(namespace, dict) else {}
    models = _path_get(value, entry.get('settingsPath', []))
    models = models.get('models') if isinstance(models, dict) else None
    return [x for x in (models or []) if isinstance(x, dict) and x.get('id')]


def _visible_rows():
    configurable = _configurable()
    settings = _settings((_rpc('settings/describe') or {}).get('namespaces', []))
    state = _read_state()
    disabled = state.get('disabled', {}) if isinstance(state.get('disabled'), dict) else {}
    providers = _rpc('llm/listProviders')
    rows = []
    for provider_info in providers if isinstance(providers, list) else []:
        provider = provider_info.get('id') if isinstance(provider_info, dict) else None
        if not provider:
            continue
        entry = configurable.get(provider, {})
        ns = settings.get(entry.get('settingsNs', ''))
        current = _model_list(entry, ns or {})
        value = _path_get(ns.get('value', {}) if ns else {}, entry.get('settingsPath', []))
        upstream_models = _discover_provider(provider, value if isinstance(value, dict) else {})
        discovered = upstream_models or [{'id': m.get('id'), 'name': m.get('name') or m.get('id')} for m in current]
        disabled_for_provider = disabled.get(provider, {})
        for model_id, model in disabled_for_provider.items():
            if model_id not in {m.get('id') for m in discovered}:
                discovered.append({'id': model_id, 'name': model.get('name') or model_id})
        models = [{
            'id': m['id'], 'name': m.get('name') or m['id'],
            'enabled': m['id'] in {x.get('id') for x in current} and m['id'] not in disabled_for_provider,
            'available': True,
        } for m in discovered if m.get('id')]
        rows.append({'id': provider, 'name': provider_info.get('name') or entry.get('displayName') or provider,
                     'models': models, 'source': 'upstream' if upstream_models else 'configured'})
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
        discovered = _discover_provider(provider, container)
        discovered_by_id = {m['id']: m for m in discovered}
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
                model = discovered_by_id.get(model_id)
            if not isinstance(model, dict):
                raise ValueError('供应商目录中没有这个模型，无法启用')
            # 上游目录对象只取 id/name；其余参数沿用 Harness 默认值，避免伪造供应商参数。
            if model_id not in by_id:
                current.append(dict(model))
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
