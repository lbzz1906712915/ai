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
expected = {'/health','/help','/health/live','/health/ready','/v1/system','/v1/catalog','/v1/dsh','/v1/market','/v1/bili','/v1/memory','/v1/memory/dupcheck','/v1/memory/verify','/v1/archive/sessions','/v1/archive/digest','/v1/archive/ledger','/v1/archive/purge','/v1/android/build','/v1/android/busy','/v1/plugins/persist','/v1/git/sync','/v1/secret','/v1/secret/{category}'}
check(expected <= set(paths), f'OpenAPI 缺少路径: {sorted(expected-set(paths))}')
check(len(re.findall(r'^      operationId:', text, re.M)) == len(re.findall(r'^    (get|post|put|delete|patch):', text, re.M)), '每个 HTTP 操作必须有 operationId')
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
    """读取 OpenAPI 的 (path, method) 操作，避免只按路径校验漏掉 POST/GET 漂移。"""
    cur, method, ops = None, None, {}
    for line in doc.splitlines():
        hit = re.match(r'^  (/[^:]+):$', line)
        if hit:
            cur, method = hit.group(1), None
            continue
        hit = re.match(r'^    (get|post|put|delete|patch|head|options|trace):$', line)
        if hit and cur:
            method = hit.group(1).upper()
            ops[(cur, method)] = None
            continue
        hit = re.match(r'^      operationId:\s*(\S+)', line)
        if hit and cur and method:
            ops[(cur, method)] = hit.group(1)
    return ops


def _check_help_sync(doc, doc_name, help_fn, impl_name):
    try:
        routes = help_fn()['routes']
        listed = {(r['path'], str(r['method']).upper()) for r in routes}
    except Exception as exc:
        errors.append(f'调用 {impl_name} 的 /help 失败，无法三方比对: {exc}')
        return
    operations = _pair_operations(doc)
    contract = set(operations)
    legacy = {pair for pair, op in operations.items() if op and op.endswith('Legacy')}
    phantom = sorted(listed - contract)
    hidden = sorted(contract - listed - legacy)
    check(not phantom, f'{doc_name} /help 列出了契约中不存在的路径/方法: {phantom}')
    check(not hidden, f'{doc_name} 契约有但 /help 未宣传（非兼容入口）: {hidden}')
    missing_ids = sorted(pair for pair, op in operations.items() if not op)
    check(not missing_ids, f'{doc_name} 存在缺少 operationId 的方法: {missing_ids}')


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

check("/v1/dsh" in text, 'OpenAPI 缺少 DSH 接口（状态/更新合并到 /v1/dsh）')
check('DshUpdateRequest:' in text and 'DshUpdateResult:' in text and 'DshStatus:' in text, 'OpenAPI 缺少 DSH 更新 Schema')
check('dsh-gateway' in text, 'OpenAPI 应使用统一服务身份 dsh-gateway')

if errors:
    print(json.dumps({'ok': False, 'errors': errors}, ensure_ascii=False, indent=2))
    sys.exit(1)
print(json.dumps({'ok': True, 'openapi': '3.1.0', 'paths': len(paths), 'schema': 'envelope.schema.json', 'implementationFiles': [p.name for p in impl_files], 'implementationRoutesChecked': len(expected)}, ensure_ascii=False, indent=2))
