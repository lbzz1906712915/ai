"""连接修复编排：通过 Bridge（OpenCode）完成自诊断与最小修复。"""
import subprocess

from . import bridge, config, model_catalog


DIAGNOSIS = (
    '你是连接修复助手。请立即自我诊断当前守护程序与各受管服务的连接：检查服务可达性、'
    '模型配置和必要的本地服务状态；发现问题后执行安全、可逆的最小修复。不要只给建议，完成检查后返回：'
    '诊断结果、执行过的修复、仍需用户处理的事项。不要删除用户数据或修改凭据。'
)


def _bridge_run(model):
    """一次性探活：opencode run 单发诊断指令（不经聊天桥，直接起 CLI 跑完即退）。"""
    command = [config.BRIDGE_BIN, 'run', DIAGNOSIS]
    if model:
        provider, sep, mid = model.partition('/')
        if not sep:  # 只给模型 id：供应商沿用用户当前聊天选择
            provider = (bridge.get_model_selection() or ('', ''))[0]
            mid = model
        # 按 BRIDGE_PROVIDER_ALIAS/_MODEL_ALIAS 翻成 opencode 口径（与聊天发问同一套）
        sel = bridge._resolve_model(provider, mid)
        if sel:
            command += ['-m', f"{sel['providerID']}/{sel['modelID']}"]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=180,
                                env=bridge.launch_env(), cwd=str(config.BRIDGE_AGENT_DIR))
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {'ok': False, 'via': 'bridge', 'error': 'bridge-unavailable', 'message': str(exc)}
    output = (result.stdout or '').strip()[-8000:]
    if result.returncode != 0:
        return {'ok': False, 'via': 'bridge', 'error': 'bridge-failed',
                'message': (result.stderr or output or 'Bridge 修复失败').strip()[-2000:]}
    return {'ok': True, 'via': 'bridge', 'message': 'Bridge（OpenCode）已完成自诊断与修复',
            'output': output, 'model': model or ''}


def models():
    """返回 APP 直接消费的平面模型清单；来源仍是守护程序动态模型库。"""
    payload = model_catalog.list_models()
    flattened = []
    for provider in payload.get('providers', []):
        provider_id = provider.get('id', '')
        provider_name = provider.get('name', provider_id)
        for model in provider.get('models', []):
            if not isinstance(model, dict) or not model.get('id'):
                continue
            item = dict(model)
            item['provider'] = provider_id
            item['providerName'] = provider_name
            flattened.append(item)
    return {'ok': bool(payload.get('ok')), 'models': flattened,
            'providers': payload.get('providers', [])}


def run(model=None):
    model = str(model or '').strip() or None
    return _bridge_run(model)
