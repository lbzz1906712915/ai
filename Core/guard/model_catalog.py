"""守护侧模型清单：库（model_store）为唯一真相源，不再投影到任何外部应用。

边界（2026-10-04 用户定案：守护配置的模型清单独立成库，不依赖任何外部应用；
2026-10-28 Goose 删除后，原 Goose 投影层一并移除）：
- 库（model_store，~/.guard/models.db）是守护侧清单的真相源，供守护 App 额度页展示。
- opencode.json 由守护统一维护（~/AI/agents/opencode 是真相源，~/.config/opencode 是软链）。
- 不访问供应商上游：清单只由库决定，读取是本地操作。

模块原名 harness_models，Python 模块名与 HTTP 路径都已去掉 harness 字样
（HTTP 路径现为 /api/v1/models/*，2026-10-29 改名，守护 App 已同步）。
"""
import json
import pathlib
import re
import threading

from . import config, model_store, opengo_catalog

# 供应商 id → 展示名兜底。
_PROVIDER_NAMES = {'bai': 'b.ai', 'deepseek-official': 'DeepSeek', 'cmd': 'Command Code',
                   'opencode-zen': 'OpenCode', 'tokenhub': 'TokenHub'}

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


def _bridge_default_model():
    """Bridge（opencode）的默认模型（opencode.json 顶层 model 字段），翻成模型库口径。

    给端上当"还没选过模型"的落地值：聊天页不再有"跟随默认"那档，
    第一次进来时落一个真实存在的模型（opencode 当前默认那个），而不是空着等。
    """
    try:
        raw = (pathlib.Path(config.BRIDGE_AGENT_DIR) / 'opencode.json').read_text(encoding='utf-8')
        s = json.loads(raw)
    except (OSError, ValueError):
        return None
    if not isinstance(s, dict):
        return None
    ref = str(s.get('model') or '').strip()  # 形如 "bai/deepseek-v4.1-flash"
    pid, sep, mid = ref.partition('/')
    if not sep or not pid or not mid:
        return None
    db_provider = next((k for k, v in config.BRIDGE_PROVIDER_ALIAS.items() if v == pid), pid)
    return {'provider': db_provider, 'model': mid}


_SYNC_SOURCE = 'opencode.json'


def _sync_from_bridge_config():
    """把 opencode.json 里本地配置的 provider.models 并进模型库（只补不覆盖）。

    库里已经有的模型保持开关/名称/参数原样；配置里删掉的、且是本函数加进来的
    （extra.source 标记）才跟着删，手工 upsert 的行不动。没在库里出现过的供应商
    不自动建组：新开一家仍要一次性 upsert，免得配了密钥就冒出整组没人维护的模型。
    """
    try:
        raw = (pathlib.Path(config.BRIDGE_AGENT_DIR) / 'opencode.json').read_text(encoding='utf-8')
        spec = json.loads(raw)
    except (OSError, ValueError):
        return
    declared_providers = spec.get('provider') if isinstance(spec, dict) else None
    if not isinstance(declared_providers, dict):
        return
    engine_to_db = {}
    for db_pid in model_store.providers():
        engine_to_db.setdefault(config.bridge_provider_for(db_pid), db_pid)
    for engine_pid, entry in declared_providers.items():
        db_pid = engine_to_db.get(engine_pid)
        if not db_pid or not isinstance(entry, dict):
            continue
        declared = entry.get('models')
        if not isinstance(declared, dict) or not declared:
            continue
        existing = {m['id']: m for m in model_store.list_models(db_pid)}
        for model_id, model_spec in declared.items():
            if model_id in existing:
                continue
            model_spec = model_spec if isinstance(model_spec, dict) else {}
            limit = model_spec.get('limit') if isinstance(model_spec.get('limit'), dict) else {}
            model_store.upsert_model(
                db_pid, model_id, name=model_spec.get('name'),
                context_window=limit.get('context'), max_tokens=limit.get('output'),
                extra={'source': _SYNC_SOURCE})
        for model_id, row in existing.items():
            if model_id in declared:
                continue
            if (row.get('extra') or {}).get('source') == _SYNC_SOURCE:
                model_store.remove_model(db_pid, model_id)


def _engine_providers():
    """OpenCode 侧的分组清单：OpenGo 按厂商分组 + OpenCode 内置免费目录。

    数据源是引擎当前实况（2026-11-05 用户定案：模型页直接读 OpenCode 模型清单，
    不再只认模型库）：OpenGo 走 opengo_catalog 的实时清单，免费目录走 bridge 的
    /provider。模型库四家仍按原口径跟在后面，库里的开关照旧生效。

    返回 (providers, errors, notes, variants)：variants 是 {(bridge provider, model id): [档位]}，
    给模型库那几家复用（cmd/b.ai 等模型本身就在引擎清单里，只是分组由库决定）。
    任一来源失败只记错误不抛——模型页不能整页空白。
    """
    providers, errors, notes = [], [], []
    connected = set()
    free_models = []
    variant_map = {}
    try:
        from . import bridge
        # 只读已活的引擎：读清单不该顺手拉起 serve（/api/v1/models 要快），
        # 引擎没起来时这一页只列模型库四家，并如实说明。
        if bridge._bridge.alive():  # noqa: SLF001
            snap = bridge.provider_catalog()
            connected = set(snap.get('connected') or [])
            for p in snap.get('providers') or []:
                pid = p.get('id') or ''
                for m in p.get('models') or []:
                    vs = m.get('variants') or []
                    if pid and m.get('id') and vs:
                        variant_map[(pid, m['id'])] = list(vs)
                if pid == 'opencode':
                    free_models = p.get('models') or []
        else:
            notes.append('Bridge 未运行，暂不列 OpenCode 分组')
    except Exception as exc:  # noqa: BLE001
        errors.append(f'engine: {type(exc).__name__}: {str(exc)[:120]}')

    # 2026-11-05 用户定：只列配好的。OpenCode Go 没连接就一条都不出（连上游都不打），
    # 配好 OPENCODE_API_KEY、opencode 认成 connected 后，这些厂商分组自动出现。
    opengo_connected = 'opencode-go' in connected
    if opengo_connected:
        groups, opengo_error = opengo_catalog.catalog()
        if opengo_error:
            errors.append(f'opengo: {opengo_error}')
        for group in groups:
            # 本地写死的可见名单（config.OPENGO_VISIBLE_VENDORS）：网页版的分组开关本地
            # 读不到，改为在守护侧按厂商过滤。名单是厂商 key，不是模型 id，
            # 上游新增同厂商模型自动出现，新增别家厂商则默认不显示。
            if group['vendor'] not in config.OPENGO_VISIBLE_VENDORS:
                continue
            models = [{'id': m['id'], 'name': m['name'],
                       'description': m.get('description') or '',
                       **({'pricing': m['pricing']} if m.get('pricing') else {}),
                       **({'variants': variant_map[('opencode-go', m['id'])]}
                          if ('opencode-go', m['id']) in variant_map else {}),
                       'enabled': True}
                      for m in group['models']]
            if not models:
                continue
            providers.append({
                'id': 'opengo-' + group['vendor'],
                'name': 'OpenCode Go · ' + group['name'],
                'models': models,
                'configured': True,
                'bridgeProvider': 'opencode-go',
                'source': 'opengo',
                'group': group['name'],
            })
    else:
        notes.append('OpenCode Go 未连接，已隐藏其厂商分组（配好密钥后自动出现）')

    if free_models and config.OPENCODE_FREE_VISIBLE:
        # 2026-11-08 用户定案：免费模型单独 Free 分组，且同样只收国产三家。
        # 内置免费目录的模型 id 无厂商段且目录里混着同 id 的收费模型（实测
        # deepseek-v4.1-flash、qwen3.8-flash 都在其中），免费判定只认 id 的
        # -free 后缀；厂商归属按 config.OPENCODE_FREE_VENDOR_PREFIXES 前缀，
        # 两者都不沾的不进组、不猜。
        picked = []
        for m in free_models:
            mid = str(m.get('id') or '').strip().lower()
            if mid.endswith('-free') and any(mid.startswith(p) for p, _ in config.OPENCODE_FREE_VENDOR_PREFIXES):
                picked.append(m)
        if picked:
            providers.append({
                'id': 'opencode-free',
                'name': 'Free',
                'models': [{'id': m['id'], 'name': m['name'], 'description': '', 'enabled': True,
                            **({'variants': variant_map[('opencode', m['id'])]}
                               if ('opencode', m['id']) in variant_map else {})}
                           for m in picked],
                'configured': True,
                'bridgeProvider': 'opencode',
                'source': 'opencode',
                'group': 'Free',
            })
    return providers, errors, notes, variant_map


_VENDORS = ('DeepSeek', 'MiniMax', 'LongCat', 'Nemotron', 'Tidepool', 'Iceman', 'SubQ', 'Flint',
            'Gemini', 'Claude', 'Qwen', 'GLM', 'MiMo', 'Kimi', 'Muse', 'Beam', 'Step', 'Hy4',
            'Grok', 'GPT', 'Ling')


def _split_vendor(raw):
    """'DeepSeek V4.1 Flash' → ('DeepSeek', 'V4.1 Flash')；不认识的厂商返回 ('', raw)。"""
    low = raw.lower()
    for vendor in sorted(_VENDORS, key=len, reverse=True):
        if low.startswith(vendor.lower()):
            return vendor, raw[len(vendor):].lstrip(' -_')
    return '', raw


def _short_name(raw):
    """去掉厂商名、版本号与日期，只留型号后缀；去完为空就退回原名。"""
    vendor, rest = _split_vendor(str(raw or '').strip())
    text = rest if vendor and rest else str(raw or '').strip()
    text = re.sub(r'^[vV]?\d+(?:\.\d+)*[\s\-_]*', '', text)
    text = re.sub(r'\b[vV]\d+(?:\.\d+)*\b', '', text)
    text = re.sub(r'\b\d{4}\b', '', text)
    text = re.sub(r'\b\d+(?:\.\d+)+\b', '', text)
    text = re.sub(r'[\s\-_]{2,}', ' ', text).strip(' -_')
    return text or str(raw or '').strip()


def _shorten_names(provider):
    """整组一起改名；撞名的用厂商名区分。"""
    models = provider.get('models') or []
    short = []
    for model in models:
        short.append(_short_name(model.get('name') or model.get('id')))
    counts = {}
    for name in short:
        counts[name] = counts.get(name, 0) + 1
    for model, name in zip(models, short):
        if counts[name] > 1:
            vendor, _ = _split_vendor(str(model.get('name') or model.get('id') or ''))
            name = f'{vendor} {name}'.strip() if vendor else name
        model['name'] = name
    return provider


def _payload():
    """对外清单：OpenCode 分组在前，模型库四家在后；关闭态模型也返回。"""
    providers, errors, notes, variant_map = _engine_providers()
    for provider in model_store.providers():
        bridge_pid = config.bridge_provider_for(provider)
        models = []
        for m in model_store.list_models(provider):
            row = {'id': m['id'], 'name': m['name'], 'enabled': m['enabled']}
            vs = variant_map.get((bridge_pid, m['id']))
            if vs:
                # 思考强度档位（OpenCode model variant），端上「思考」弹窗直接照这份摆
                row['variants'] = vs
            models.append(row)
        providers.append({'id': provider, 'name': _display_name(provider),
                          'models': models, 'configured': True, 'source': 'library'})
    for provider in providers:
        _shorten_names(provider)
    payload = {'ok': True, 'providers': providers}
    if errors:
        payload['engineError'] = '; '.join(errors)
    if notes:
        payload['notes'] = notes
    default = _bridge_default_model()
    if default:
        payload['default'] = default
    return payload


def list_models():
    with _LOCK:
        # 同步失败不挡读清单：配置写坏了顶多这次没补上新模型。
        try:
            _sync_from_bridge_config()
        except Exception:  # noqa: BLE001
            pass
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
