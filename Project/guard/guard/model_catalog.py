"""守护侧模型清单：库（model_store）为唯一真相源，不再投影到任何外部应用。

边界（2026-10-04 用户定案：守护配置的模型清单独立成库，不依赖任何外部应用；
2026-10-28 Goose 删除后，原 Goose 投影层一并移除）：
- 库（model_store，~/.guard/models.db）是守护侧清单的真相源，供守护 App 额度页展示。
- Pi 的 models.json 由用户手工维护，守护不读写、不覆盖。
- 不访问供应商上游：清单只由库决定，读取是本地操作。

模块原名 harness_models，Python 模块名与 HTTP 路径都已去掉 harness 字样
（HTTP 路径现为 /api/v1/models/*，2026-10-29 改名，守护 App 已同步）。
"""
import json
import pathlib
import threading

from . import config, model_store

# 供应商 id → 展示名兜底。
_PROVIDER_NAMES = {'bai': 'b.ai', 'meta': 'Meta', 'tokenhub-gpt': 'TokenHub',
                   'deepseek-official': 'DeepSeek'}

_LOCK = threading.RLock()


def _display_name(provider):
    return _PROVIDER_NAMES.get(provider) or provider


def _known_providers():
    """库里有的供应商。"""
    return list(model_store.providers())


def _require_provider(provider):
    if not isinstance(provider, str) or not provider.strip():
        raise ValueError('provider 必须是非空字符串')
    provider = provider.strip()
    # 静态表里的供应商也认：库里最后一个模型被删光后，供应商还能通过 upsert 重新加回来。
    if provider not in _known_providers() and provider not in _PROVIDER_NAMES:
        raise ValueError(f'未知或未配置的供应商：{provider}')
    return provider


def _guard_removal(provider, model_id):
    """关掉/删掉一个模型前的一条硬线：每组至少留一个启用模型。"""
    keep = [m for m in model_store.list_models(provider) if m['enabled'] and m['id'] != model_id]
    if not keep:
        raise ValueError('每个供应商至少保留一个启用模型，不能全部关闭')


def _pi_default_model():
    """Pi agent 的默认模型（settings.json），翻成模型库口径。

    给端上当"还没选过模型"的落地值：聊天页不再有"跟随默认"那档，
    第一次进来时落一个真实存在的模型（Pi 当前默认那个），而不是空着等。
    """
    try:
        raw = (pathlib.Path(config.PI_AGENT_DIR) / 'settings.json').read_text(encoding='utf-8')
        s = json.loads(raw)
    except (OSError, ValueError):
        return None
    if not isinstance(s, dict):
        return None
    pid = str(s.get('defaultProvider') or '').strip()
    mid = str(s.get('defaultModel') or '').strip()
    if not pid or not mid:
        return None
    db_provider = next((k for k, v in config.PI_PROVIDER_ALIAS.items() if v == pid), pid)
    return {'provider': db_provider, 'model': mid}


def _payload():
    """对外清单：库里现有模型（含关闭态），顺序按入库先后。"""
    providers = []
    for provider in model_store.providers():
        models = [{'id': m['id'], 'name': m['name'], 'enabled': m['enabled']}
                  for m in model_store.list_models(provider)]
        providers.append({'id': provider, 'name': _display_name(provider),
                          'models': models, 'configured': True})
    payload = {'ok': True, 'providers': providers}
    default = _pi_default_model()
    if default:
        payload['default'] = default
    return payload


def list_models():
    with _LOCK:
        return _payload()


def enabled_models(provider):
    """这家供应商当前启用的模型 id 列表（库里顺序）。"""
    if not isinstance(provider, str) or not provider.strip():
        return []
    with _LOCK:
        return [m['id'] for m in model_store.list_models(provider.strip()) if m['enabled']]


def set_enabled(provider, model_id, enabled):
    if not isinstance(model_id, str) or not model_id.strip():
        raise ValueError('model 必须是非空字符串')
    if not isinstance(enabled, bool):
        raise ValueError('enabled 必须是布尔值')
    model_id = model_id.strip()
    with _LOCK:
        provider = _require_provider(provider)
        current = model_store.get_model(provider, model_id)
        if current is None:
            # 不去任何地方探目录：库里没有就是没配置过，先 upsert 加进来。
            raise ValueError(f'当前配置中没有模型：{model_id}；新增模型请用 upsert 带上名称与参数')
        if enabled:
            model_store.set_enabled(provider, model_id, True)
        else:
            _guard_removal(provider, model_id)
            model_store.set_enabled(provider, model_id, False)
        return _payload()


def upsert_model(provider, model_id, name=None, context_window=None, max_tokens=None, enabled=None):
    """新增或改写一个模型（只写库）。"""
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
        provider = _require_provider(provider)
        current = model_store.get_model(provider, model_id)
        if current is None and enabled is False:
            raise ValueError('新增模型不能直接是关闭状态')
        if current is not None and current['enabled'] and enabled is False:
            _guard_removal(provider, model_id)
        # 没给 enabled 时：老模型保持原状，新模型默认启用（新增就是要用）。
        if enabled is None:
            enabled = current['enabled'] if current else True
        model_store.upsert_model(provider, model_id, name, context_window, max_tokens, enabled=enabled)
        return _payload()


def remove_model(provider, model_id):
    if not isinstance(model_id, str) or not model_id.strip():
        raise ValueError('model 必须是非空字符串')
    model_id = model_id.strip()
    with _LOCK:
        provider = _require_provider(provider)
        current = model_store.get_model(provider, model_id)
        if current is None:
            raise ValueError(f'模型库里没有这个模型：{model_id}')
        if current['enabled']:
            _guard_removal(provider, model_id)
        model_store.remove_model(provider, model_id)
        return _payload()
