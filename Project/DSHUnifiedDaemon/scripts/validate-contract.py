#!/usr/bin/env python3
"""离线校验工具面 OpenAPI、Envelope Schema 与实现路由（契约与实现同项目，路径全部项目内推导）。"""
import json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
errors = []

def check(condition, message):
    if not condition: errors.append(message)

schema = ROOT / 'toolplane/schemas/envelope.schema.json'
try:
    envelope = json.loads(schema.read_text())
    check(envelope.get('type') == 'object', 'Envelope schema 必须是 object')
    check(set(['schemaVersion','ok','requestId','operation','service','fetchedAt','data','warnings','error']) <= set(envelope.get('required', [])), 'Envelope schema 缺少必填字段')
except Exception as exc:
    errors.append(f'无法读取Envelope schema: {exc}')

openapi = ROOT / 'toolplane/openapi.yaml'
text = openapi.read_text()
check(text.startswith('openapi: 3.1.0'), 'OpenAPI 必须是3.1.0')
paths = re.findall(r'^  (/[^:]+):$', text, re.M)
expected = {'/health','/help','/health/live','/health/ready','/v1/system/version','/v1/system/validate','/v1/catalog/capabilities','/v1/catalog/projects','/v1/projects','/v1/dsh/status','/v1/dsh/update','/v1/market/quote','/v1/market/global','/v1/market/gold','/v1/market/sox','/v1/market/announcement','/v1/android/build','/v1/build','/v1/plugins/persist','/v1/git/sync'}
check(expected <= set(paths), f'OpenAPI 缺少路径: {sorted(expected-set(paths))}')
check(len(re.findall(r'^      operationId:', text, re.M)) == len(paths), '每个公开路径必须有operationId')
check('components:' in text and 'schemas:' in text, 'OpenAPI 缺少components/schemas')
check('X-Request-Id' in text, 'OpenAPI 缺少请求追踪头')

# 工具面实现就是本项目内的 tools.py（旧独立 tool-service.js 已退役删除）。
impl_files = [p for p in [ROOT / 'unified_daemon/tools.py'] if p.exists()]
check(bool(impl_files), '没有找到任何工具面实现文件')
version_markers = {'.py': "SCHEMA_VERSION = '1.1'"}
for impl in impl_files:
    impl_text = impl.read_text()
    for route in expected:
        check(route in impl_text, f'实现({impl.name})缺少路由: {route}')
    marker = version_markers.get(impl.suffix)
    check(marker is not None and marker in impl_text, f'实现({impl.name})Envelope版本与契约不一致')
# 三方一致：契约路径 ↔ 实现路由 ↔ /help 自述。
# 兼容入口（operationId 以 Legacy 结尾）允许不在 /help 宣传，其余路径必须双向对得上。
sys.path.insert(0, str(ROOT))


def _pair_operations(doc):
    cur, ops = None, {}
    for line in doc.splitlines():
        hit = re.match(r'^  (/[^:]+):$', line)
        if hit:
            cur = hit.group(1)
            ops[cur] = None
            continue
        hit = re.match(r'^      operationId:\s*(\S+)', line)
        if hit and cur:
            ops[cur] = hit.group(1)
    return ops


def _check_help_sync(doc, doc_name, help_fn, impl_name):
    try:
        listed = {r['path'] for r in help_fn()['routes']}
    except Exception as exc:
        errors.append(f'调用 {impl_name} 的 /help 失败，无法三方比对: {exc}')
        return
    contract = set(re.findall(r'^  (/[^:]+):$', doc, re.M))
    legacy = {p2 for p2, op in _pair_operations(doc).items() if op and op.endswith('Legacy')}
    phantom = sorted(listed - contract)
    hidden = sorted(contract - listed - legacy)
    check(not phantom, f'{doc_name} /help 列出了契约中不存在的路径: {phantom}')
    check(not hidden, f'{doc_name} 契约有但 /help 未宣传（非兼容入口）: {hidden}')


try:
    from unified_daemon import control as _control, tools as _tools
    _check_help_sync(text, '工具面', _tools.tool_help, 'tools.py')
    _check_help_sync((ROOT / 'openapi.yaml').read_text(), '管理面', _control.control_help, 'control.py')
except Exception as exc:
    errors.append(f'导入实现模块做三方比对失败: {exc}')

# 错误码与告警码：代码抛出/产出的全集必须与 toolplane/README.md 的清单表完全一致。
try:
    readme = (ROOT / 'toolplane/README.md').read_text()
except OSError as exc:
    readme = ''
    errors.append(f'读不到工具面 README，无法校验错误码清单: {exc}')
try:
    impl_src = (ROOT / 'unified_daemon/tools.py').read_text()
except OSError:
    impl_src = ''
if readme and impl_src:
    raised = set(re.findall(r"ToolError\(\s*'([A-Z_]{3,})'", impl_src))
    raised |= set(re.findall(r"'([A-Z][A-Z_]{3,})' if ", impl_src))
    raised |= set(re.findall(r"else '([A-Z][A-Z_]{3,})'", impl_src))
    raised |= set(re.findall(r"or '([A-Z][A-Z_]{3,})'", impl_src))
    warned = set(re.findall(r"'code':\s*'([A-Z_]{3,})'", impl_src))
    documented = set(re.findall(r'^\| `([A-Z][A-Z_]{3,})` \|', readme, re.M))
    missing = sorted((raised | warned) - documented)
    stale = sorted(documented - (raised | warned))
    check(not missing, f'代码里的错误/告警码未写进 toolplane/README.md 清单: {missing}')
    check(not stale, f'toolplane/README.md 清单里有代码不再产出的码: {stale}')

check("/v1/dsh/status" in text and "/v1/dsh/update" in text, 'OpenAPI 缺少 DSH 更新接口')
check('DshUpdateRequest:' in text and 'DshUpdateResult:' in text and 'DshStatus:' in text, 'OpenAPI 缺少 DSH 更新 Schema')
check('dsh-gateway' in text, 'OpenAPI 应使用统一服务身份 dsh-gateway')

if errors:
    print(json.dumps({'ok': False, 'errors': errors}, ensure_ascii=False, indent=2))
    sys.exit(1)
print(json.dumps({'ok': True, 'openapi': '3.1.0', 'paths': len(paths), 'schema': 'envelope.schema.json', 'implementationFiles': [p.name for p in impl_files], 'implementationRoutesChecked': len(expected)}, ensure_ascii=False, indent=2))
