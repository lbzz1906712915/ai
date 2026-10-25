"""连接修复编排：通过 Goose 完成自诊断与最小修复。"""
import subprocess

from . import config, model_catalog


DIAGNOSIS = (
    '你是连接修复助手。请立即自我诊断当前守护程序与各受管服务的连接：检查服务可达性、'
    '模型配置和必要的本地服务状态；发现问题后执行安全、可逆的最小修复。不要只给建议，完成检查后返回：'
    '诊断结果、执行过的修复、仍需用户处理的事项。不要删除用户数据或修改凭据。'
)


def _goose(model):
    command = [config.GOOSE_BIN, 'run', '--no-session', '--quiet', '--text', DIAGNOSIS]
    if model:
        command += ['--model', model]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=120,
                                env=None)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {'ok': False, 'via': 'goose', 'error': 'goose-unavailable', 'message': str(exc)}
    output = (result.stdout or '').strip()[-8000:]
    if result.returncode != 0:
        return {'ok': False, 'via': 'goose', 'error': 'goose-failed',
                'message': (result.stderr or output or 'Goose 修复失败').strip()[-2000:]}
    return {'ok': True, 'via': 'goose', 'message': 'Goose 已完成自诊断与修复',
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
    return _goose(model)
