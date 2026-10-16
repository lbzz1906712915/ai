"""守护侧模型库：只管守护自己的清单，与 Harness 无关。

边界（2026-10-04 用户定案：斩断守护配置的模型与 Harness 的联系）：
- Harness 的模型分组、模型清单与参数由 Harness 自己管（Web UI 写 cordis.patch.yml）。
  守护既不往 Harness 写（没有 settings/mutate 投影），也不从 Harness 读（不吸收、不种子、
  不对齐），更不读 Harness 的供应商元信息。这里的改动不会动 Harness 一根手指。
- 库（model_store，~/.dsh/models.db）是守护侧清单的真相源，唯一投影目标是 Goose 供应商 JSON。
- 供应商显示名与基址/密钥环境变量：取 Goose 供应商文件里现有的，其次用下面的静态表；
  两者都没有就沿用供应商 id。守护不再抄 Harness 的第二份。
- 不访问供应商上游：清单只由库决定，读取是本地操作。
- 不调用 session/selectModel，不改变任何会话当前模型。
"""
import threading
import time

from . import config, model_store, util

# Harness 供应商 id → Goose 自定义供应商文件名（不含 .json）。
_GOOSE_FILES = {'bai': 'bai', 'meta': 'meta', 'tokenhub-gpt': 'tokenhub'}
# Goose 侧还没有对应文件时的展示名兜底。
_PROVIDER_NAMES = {'bai': 'b.ai', 'meta': 'Meta', 'tokenhub-gpt': 'TokenHub',
                   'deepseek-official': 'DeepSeek'}

_LOCK = threading.RLock()


def _goose_path(provider):
    name = _GOOSE_FILES.get(provider)
    return config.GOOSE_PROVIDERS_DIR / f'{name}.json' if name else None


def _goose_document(provider):
    path = _goose_path(provider)
    if not path:
        return None, None
    document = util.read_json_file(path, None)
    return (document if isinstance(document, dict) else None), path


def _display_name(provider):
    document, _ = _goose_document(provider)
    if document:
        for key in ('display_name', 'name'):
            value = document.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return _PROVIDER_NAMES.get(provider) or provider


def _known_providers():
    """库里有的供应商，加上 Goose 目录里已有的供应商文件。"""
    found = list(model_store.providers())
    for path in sorted(config.GOOSE_PROVIDERS_DIR.glob('*.json')):
        if path.stem not in _GOOSE_FILES.values():
            continue
        provider = next((k for k, v in _GOOSE_FILES.items() if v == path.stem), None)
        if provider and provider not in found:
            found.append(provider)
    return found


def _require_provider(provider):
    if not isinstance(provider, str) or not provider.strip():
        raise ValueError('provider 必须是非空字符串')
    provider = provider.strip()
    if provider not in _known_providers() and provider not in _GOOSE_FILES:
        raise ValueError(f'未知或未配置的供应商：{provider}')
    return provider


def _guard_removal(provider, model_id):
    """关掉/删掉一个模型前的一条硬线：每组至少留一个启用模型。"""
    keep = [m for m in model_store.list_models(provider) if m['enabled'] and m['id'] != model_id]
    if not keep:
        raise ValueError('每个供应商至少保留一个启用模型，不能全部关闭')


def _payload():
    """对外清单：库里现有模型（含关闭态），顺序按入库先后。"""
    providers = []
    for provider in model_store.providers():
        models = [{'id': m['id'], 'name': m['name'], 'enabled': m['enabled']}
                  for m in model_store.list_models(provider)]
        providers.append({'id': provider, 'name': _display_name(provider),
                          'models': models, 'configured': True})
    return {'ok': True, 'providers': providers}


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


def _project_goose(provider, drop=()):
    """库里启用的模型写进 Goose 供应商 JSON：文件不存在就不凭空造。

    drop 是这次明确下架的模型 id：删掉就是删掉，不许以"保留未知条目"为名留在 Goose 里，
    否则下架过的死模型还会被选中，又在超时上绕一圈。
    """
    document, path = _goose_document(provider)
    if not path:
        return {'ok': True, 'skipped': '该供应商没有对应的 goose 配置文件'}
    if not isinstance(document, dict):
        return {'ok': True, 'skipped': f'goose 供应商文件不存在或不可读：{path}'}
    stored = model_store.list_models(provider)
    enabled = [m for m in stored if m['enabled']]
    if not enabled:
        raise ValueError('每个供应商至少保留一个启用模型，不能全部关闭')
    known_ids = {m['id'] for m in stored}
    # Goose 现有条目：库里没参数、但文件里有的，沿用原值；库里压根不认识的，原样保留。
    existing = {}
    for item in document.get('models') or []:
        if isinstance(item, dict) and isinstance(item.get('name'), str):
            existing[item['name']] = item
    entries = []
    for model in enabled:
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
    # 投影不许悄悄丢配置：库里不认识的条目继续留着（刚被明确下架的除外）。
    kept = []
    for model_id, item in existing.items():
        if model_id not in known_ids and model_id not in drop:
            entries.append(item)
            kept.append(model_id)
    document['models'] = entries
    util.write_json_file(path, document, indent=2)
    restarted, message = _restart_goose()
    return {'ok': True, 'path': str(path), 'models': len(entries),
            'kept': kept, 'restarted': restarted, 'message': message}


def _apply(provider, drop=()):
    """改完库立刻投影到 Goose，回包让调用方一眼看到落没落。"""
    payload = _payload()
    payload['projection'] = {'goose': _project_goose(provider, drop=drop)}
    return payload


def list_models():
    with _LOCK:
        return _payload()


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
        return _apply(provider)


def upsert_model(provider, model_id, name=None, context_window=None, max_tokens=None, enabled=None):
    """新增或改写一个模型（写库，随后投影到 Goose）。"""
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
        return _apply(provider)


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
        return _apply(provider, drop=(model_id,))
