"""接口文档的入参/出参/示例，直接从两份 OpenAPI 规格读（接口文档页唯一数据来源）。

为什么单独一个模块：`openapi.yaml`（管理面）与 `toolplane/openapi.yaml`（工具面）已经是
这两面接口的契约真相源。`summary` 是索引层的一句话（`/help` 的 `routes[].summary`、检索
命中的摘要都读它），`description` 是正文（接口文档「说明」段），`parameters` /
`requestBody` / `responses` 是字段级机械信息。路由表只留方法、路径与别名，
其余（一句话说明、参数说明）一律现场从规格投影——同一句话不写第二份，改一处就全对。
两边按 `(方法, 路径)` 对齐，规格里没有的接口返回 None，由调用方退回空串，不编造。

只用标准库 + PyYAML（本机系统解释器自带；没装时整体降级成 None，不影响接口文档主体）。
"""
import json
import pathlib

from . import config

SPEC_FILES = {
    'mgmt': config.PROJECT_ROOT / 'openapi.yaml',
    'tools': config.PROJECT_ROOT / 'toolplane' / 'openapi.yaml',
}

_CACHE = {}


def _load(plane):
    """读一份规格并展开 ref，结果按面缓存（规格文件是项目内的静态契约，运行期不变）。"""
    if plane in _CACHE:
        return _CACHE[plane]
    path = SPEC_FILES.get(plane)
    ops = {}
    doc = {}
    if path is not None:
        try:
            import yaml  # 延迟导入：没装 PyYAML 时整块能力降级，不拖垮接口文档
            doc = yaml.safe_load(path.read_text(encoding='utf-8')) or {}
        except Exception:
            doc = {}
    for raw_path, item in (doc.get('paths') or {}).items():
        if not isinstance(item, dict):
            continue
        for method, op in item.items():
            if method.lower() not in ('get', 'post', 'put', 'delete', 'patch'):
                continue
            if isinstance(op, dict):
                ops[(method.upper(), raw_path)] = op
    _CACHE[plane] = (doc, ops)
    return _CACHE[plane]


def _resolve(doc, node, depth=0):
    """顺着 `$ref` 展开（只认本项目内的 #/ 引用），`allOf` 合并成一个对象。"""
    if depth > 8 or not isinstance(node, dict):
        return node if isinstance(node, dict) else {}
    if '$ref' in node:
        target = doc
        for key in str(node['$ref']).lstrip('#/').split('/'):
            if not isinstance(target, dict):
                return {}
            target = target.get(key) or {}
        return _resolve(doc, target, depth + 1)
    if isinstance(node.get('allOf'), list):
        merged = {k: v for k, v in node.items() if k != 'allOf'}
        props, required = {}, []
        for part in node['allOf']:
            part = _resolve(doc, part, depth + 1)
            props.update(part.get('properties') or {})
            required.extend(part.get('required') or [])
        if props:
            merged.setdefault('properties', {}).update(props)
            merged['required'] = (merged.get('required') or []) + required
        return merged
    for key in ('oneOf', 'anyOf'):
        if isinstance(node.get(key), list) and node[key]:
            first = _resolve(doc, node[key][0], depth + 1)
            merged = {k: v for k, v in node.items() if k != key}
            merged.update(first)
            return merged
    return node


def _type_name(schema, doc):
    schema = _resolve(doc, schema)
    if '$ref' in (schema if isinstance(schema, dict) else {}):
        return str(schema['$ref']).rsplit('/', 1)[-1]
    kind = schema.get('type')
    if isinstance(kind, list):
        kind = '|'.join(str(k) for k in kind)
    if not kind:
        return 'object' if schema.get('properties') else 'any'
    if kind == 'array':
        return 'array<' + _type_name(schema.get('items') or {}, doc) + '>'
    return str(kind)


def _constraints(schema, text=''):
    """把 schema 里的机械约束拼成一句话；description 里已经写过的数字不再重复。"""
    bits = []
    if isinstance(schema.get('enum'), list) and schema['enum']:
        vals = ' / '.join(str(v) for v in schema['enum'][:8])
        if not all(str(v) in text for v in schema['enum'][:8]):
            bits.append('取值 ' + vals)
    if schema.get('default') is not None and str(schema['default']).lower() not in text.lower():
        default = schema['default']
        show = default if isinstance(default, str) else json.dumps(default, ensure_ascii=False)
        bits.append('默认 ' + str(show))
    if schema.get('pattern') and str(schema['pattern']) not in text:
        bits.append('格式 ' + str(schema['pattern']))
    low, high = schema.get('minimum'), schema.get('maximum')
    if low is not None and high is not None:
        if str(low) not in text or str(high) not in text:
            bits.append('范围 %s-%s' % (low, high))
    elif low is not None and str(low) not in text:
        bits.append('最小 %s' % low)
    elif high is not None and str(high) not in text:
        bits.append('最大 %s' % high)
    for key, label in (('minLength', '最短 '), ('maxLength', '最长 ')):
        if schema.get(key) is not None and str(schema[key]) not in text:
            bits.append('%s%s' % (label, schema[key]))
    return '；'.join(bits)


ENVELOPE_DESC = {
    'schemaVersion': '信封版本，当前 1.1',
    'ok': '是否成功；失败看 error',
    'requestId': '本次请求的追踪 ID，与响应头同名',
    'operation': '操作名，与接口自述的 operationId 对应',
    'service': '响应来自哪个服务',
    'fetchedAt': '服务端处理时间',
    'data': '业务数据：这条接口真正要的内容，字段见下方「说明」',
    'warnings': '非致命提示，没有时为空数组',
    'error': '失败时的错误对象，成功时为 null',
    'code': '错误码',
    'message': '错误说明',
}


def _fields(doc, schema, prefix='', depth=0, required=(), nest=True):
    """把对象 schema 摊平成一行一字段的清单；嵌套对象最多再展开一层，免得表格失控。"""
    schema = _resolve(doc, schema)
    props = schema.get('properties') or {}
    rows = []
    for name, raw in props.items():
        node = _resolve(doc, raw)
        kind = _type_name(node, doc)
        desc = (node.get('description') or '').strip().replace('\n', ' ')
        limit = _constraints(node, desc)
        if limit:
            desc = f'{desc}（{limit}）' if desc else limit
        rows.append({
            'name': f'{prefix}{name}',
            'type': kind,
            'required': name in (schema.get('required') or required),
            'desc': desc or ENVELOPE_DESC.get(name, ''),
        })
        if not nest:
            continue
        nested = _resolve(doc, node.get('items') or {}) if node.get('type') == 'array' else node
        if depth < 1 and nested.get('properties'):
            rows.extend(_fields(doc, nested, f'{prefix}{name}[].' if node.get('type') == 'array'
                                else f'{prefix}{name}.', depth + 1))
    return rows


def _sample(doc, schema, depth=0):
    """按 schema 造一个可读的示例值：优先 example/default/enum，其余按类型给占位。"""
    schema = _resolve(doc, schema)
    if depth > 5:
        return None
    if 'example' in schema:
        return schema['example']
    if schema.get('default') is not None:
        return schema['default']
    if isinstance(schema.get('enum'), list) and schema['enum']:
        return schema['enum'][0]
    kind = schema.get('type')
    if kind == 'object' or schema.get('properties'):
        out = {}
        for name, raw in (schema.get('properties') or {}).items():
            out[name] = _sample(doc, raw, depth + 1)
        return out or {}
    if kind == 'array':
        item = _sample(doc, schema.get('items') or {}, depth + 1)
        return [] if item is None else [item]
    if kind == 'integer':
        return 1
    if kind == 'number':
        return 1.0
    if kind == 'boolean':
        return True
    if kind == 'null':
        return None
    return '...'


def _query_suffix(samples):
    """按 (参数名, 示例值, 必填, 有默认值) 拼查询串。

    只带必填的和自己声明了默认值的参数：可选参数全铺一遍会把示例拉成二十几个键的长串，
    反而看不清这条接口真正要什么。
    """
    picked = [(n, s) for n, s, req, _ in samples if req or _][:4]
    if not picked:
        picked = [(n, s) for n, s, _, _ in samples[:2]]
    parts = []
    for name, sample in picked:
        if sample is None or sample == '...':
            parts.append(f'{name}=')
        else:
            parts.append(f'{name}={sample}')
    return ('?' + '&'.join(parts)) if parts else ''


def spec_for(plane, method, path, base_url=''):
    """按 (面, 方法, 路径) 取一条接口的入参/出参/示例；规格没登记就返回 None。"""
    doc, ops = _load(plane)
    op = ops.get((str(method).upper(), path))
    if not op:
        return None
    params = []
    query = []
    for raw in op.get('parameters') or []:
        p = _resolve(doc, raw)
        node = _resolve(doc, p.get('schema') or {})
        desc = (p.get('description') or '').strip().replace('\n', ' ')
        # 取值范围/默认值由 schema 机械带出，不要求 description 再抄一遍数字：
        # 一处声明（schema），表格里自动显示，改动不会两个地方走岔。
        limit = _constraints(node, desc)
        if limit:
            desc = f'{desc}（{limit}）' if desc else limit
        params.append({
            'name': p.get('name') or '',
            'in': p.get('in') or 'query',
            'type': _type_name(node, doc),
            'required': bool(p.get('required')),
            'desc': desc,
        })
        if p.get('in') == 'query':
            query.append((p.get('name') or '', _sample(doc, node),
                          bool(p.get('required')), node.get('default') is not None))
    body = None
    raw_body = op.get('requestBody')
    if isinstance(raw_body, dict):
        raw_body = _resolve(doc, raw_body)
        media = raw_body.get('content') or {}
        schema = (media.get('application/json') or {}).get('schema')
        if schema is None and media:
            schema = next(iter(media.values())).get('schema')
        if schema is not None:
            body = {
                'required': bool(raw_body.get('required')),
                'contentType': 'application/json' if 'application/json' in media else (
                    next(iter(media)) if media else 'application/json'),
                'fields': _fields(doc, schema),
                'example': json.dumps(_sample(doc, schema), ensure_ascii=False, indent=2),
            }
    response = None
    resp = (op.get('responses') or {}).get('200') or (op.get('responses') or {}).get('201')
    if isinstance(resp, dict):
        resp = _resolve(doc, resp)
        media = resp.get('content') or {}
        schema = (media.get('application/json') or {}).get('schema')
        if schema is not None:
            top = _resolve(doc, schema)
            keys = set((top.get('properties') or {}).keys())
            # 统一信封（工具面 Envelope / 管理面 {ok,…}）：这一层字段是共用的，
            # data 里面的细结构由每条接口自述说明，端上照这个提示写，不假装有字段表。
            envelope = {'schemaVersion', 'requestId'} <= keys
            rows = _fields(doc, schema, nest=not envelope)
            response = {
                'desc': (resp.get('description') or '').strip(),
                'fields': rows,
                'envelope': envelope,
            }
    example = ''
    if base_url:
        head = f'curl -X {str(method).upper()} \'{base_url}{path}{_query_suffix(query)}\''
        if body is not None:
            head += " \\\n  -H 'Content-Type: application/json' \\\n  -d '" + body['example'] + "'"
        example = head
    return {
        'summary': (op.get('summary') or '').strip(),
        # 接口语义正文（口径、字段含义、边界）只写在规格的 description 里：散落到 README 或
        # 技能里就等于同一件事写两遍，改一处漏一处。空行分段，渲染时按段输出。
        'description': (op.get('description') or '').strip(),
        'tags': [str(t) for t in (op.get('tags') or [])],
        'params': params,
        'body': body,
        'response': response,
        'example': example,
        'baseUrl': base_url,
    }
