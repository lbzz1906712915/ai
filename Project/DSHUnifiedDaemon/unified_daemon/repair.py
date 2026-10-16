"""连接修复编排：优先使用 Harness 新会话自诊断，Harness 不可用时降级 Goose。"""
import subprocess
import uuid

from . import archive, config, harness_models


DIAGNOSIS = (
    '你是连接修复助手。请立即自我诊断当前 Harness 与守护程序连接：检查服务可达性、会话创建、'
    '模型配置和必要的本地服务状态；发现问题后执行安全、可逆的最小修复。不要只给建议，完成检查后返回：'
    '诊断结果、执行过的修复、仍需用户处理的事项。不要删除用户数据或修改凭据。'
)


def _harness(model):
    request = {'request': {}}
    if model:
        request['request']['model'] = model
    answer = archive._rpc('session/create', request)
    sid = (answer or {}).get('sessionId') if isinstance(answer, dict) else None
    if not sid:
        raise archive.HarnessUnavailable(f'session/create 未返回 sessionId: {answer}')
    prompt = archive._rpc('session/prompt', {'request': {
        'requestId': f'repair-{uuid.uuid4().hex[:12]}', 'sessionId': sid,
        'mode': 'queue', 'content': [{'type': 'text', 'text': DIAGNOSIS}],
    }})
    if not (prompt or {}).get('accepted'):
        raise archive.HarnessUnavailable(f'session/prompt 未接受: {prompt}')
    return {'ok': True, 'via': 'harness', 'sessionId': sid, 'accepted': True,
            'message': 'Harness 已新建诊断会话并开始自我修复', 'model': model or ''}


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
    return {'ok': True, 'via': 'goose', 'message': 'Harness 无法打开，已启用 Goose 完成诊断',
            'output': output, 'model': model or ''}


def models():
    """返回 APP 直接消费的平面模型清单；来源仍是守护程序动态模型库。"""
    payload = harness_models.list_models()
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
    try:
        return _harness(model)
    except Exception as exc:
        fallback = _goose(model)
        fallback['harnessError'] = str(exc)[:500]
        return fallback
