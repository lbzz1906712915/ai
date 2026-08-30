#!/usr/bin/env python3
"""离线校验DSH工具服务的OpenAPI、公共Schema和实现路由。"""
import json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
errors = []

def check(condition, message):
    if not condition: errors.append(message)

schema = ROOT / 'schemas/envelope.schema.json'
try:
    envelope = json.loads(schema.read_text())
    check(envelope.get('type') == 'object', 'Envelope schema 必须是 object')
    check(set(['schemaVersion','ok','requestId','operation','service','fetchedAt','data','warnings','error']) <= set(envelope.get('required', [])), 'Envelope schema 缺少必填字段')
except Exception as exc:
    errors.append(f'无法读取Envelope schema: {exc}')

openapi = ROOT / 'openapi.yaml'
text = openapi.read_text()
check(text.startswith('openapi: 3.1.0'), 'OpenAPI 必须是3.1.0')
paths = re.findall(r'^  (/[^:]+):$', text, re.M)
expected = {'/health','/health/live','/health/ready','/v1/system/version','/v1/system/validate','/v1/catalog/capabilities','/v1/catalog/projects','/v1/projects','/v1/dsh/status','/v1/dsh/update','/v1/market/quote','/v1/market/global','/v1/market/gold','/v1/market/sox','/v1/market/announcement','/v1/android/build','/v1/build','/v1/plugins/persist'}
check(expected <= set(paths), f'OpenAPI 缺少路径: {sorted(expected-set(paths))}')
check(len(re.findall(r'^      operationId:', text, re.M)) == len(paths), '每个公开路径必须有operationId')
check('components:' in text and 'schemas:' in text, 'OpenAPI 缺少components/schemas')
check('X-Request-Id' in text, 'OpenAPI 缺少请求追踪头')

impl = (ROOT / 'tool-service.js').read_text()
for route in expected:
    check(route in impl, f'实现缺少路由: {route}')
check("schemaVersion: '1.1'" in impl, '实现Envelope版本与契约不一致')
check("/v1/dsh/status" in text and "/v1/dsh/update" in text, 'OpenAPI 缺少 DSH 更新接口')
check('DshUpdateRequest:' in text and 'DshUpdateResult:' in text and 'DshStatus:' in text, 'OpenAPI 缺少 DSH 更新 Schema')

if errors:
    print(json.dumps({'ok': False, 'errors': errors}, ensure_ascii=False, indent=2))
    sys.exit(1)
print(json.dumps({'ok': True, 'openapi': '3.1.0', 'paths': len(paths), 'schema': 'envelope.schema.json', 'implementationRoutesChecked': len(expected)}, ensure_ascii=False, indent=2))
