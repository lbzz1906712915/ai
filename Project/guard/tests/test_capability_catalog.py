"""能力目录（守护侧唯一真相源）与 OpenAPI 契约的字段级一致性。

MCP 桥按能力目录里的 JSON Schema 转发实参：类型错一位，模型看到的签名就是错的
（布尔被当字符串、路径模板 {category} 不替换、自由文本被当 JSON 改写）。
这里把「目录 ↔ 契约」钉死，任何一方改字段而另一方没跟上，测试即红。
"""
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from guard import tools

try:
    import yaml
except ImportError:  # 没装 PyYAML 就跳过（本项目运行时不依赖 yaml）
    yaml = None

ROOT = pathlib.Path(__file__).resolve().parents[1]
OPENAPI = ROOT / 'toolplane' / 'openapi.yaml'
HTTP_METHODS = ('get', 'post', 'put', 'delete', 'patch')


def resolve(doc, node):
    seen = 0
    while isinstance(node, dict) and '$ref' in node and seen < 10:
        ref = node['$ref']
        cur = doc
        for seg in ref.lstrip('#/').split('/'):
            cur = cur[seg]
        node = cur
        seen += 1
    return node


def types_of(doc, node):
    node = resolve(doc, node)
    if not isinstance(node, dict):
        return set()
    variants = node.get('oneOf') or node.get('anyOf')
    if variants:
        out = set()
        for variant in variants:
            out |= types_of(doc, variant)
        return out
    kind = node.get('type')
    if isinstance(kind, list):
        return set(kind)
    if isinstance(kind, str):
        return {kind}
    return set()


def enums_of(doc, node):
    node = resolve(doc, node)
    if not isinstance(node, dict):
        return set()
    if isinstance(node.get('enum'), list):
        return set(node['enum'])
    out = set()
    for variant in (node.get('oneOf') or node.get('anyOf') or []):
        out |= enums_of(doc, variant)
    return out


@unittest.skipIf(yaml is None, '需要 PyYAML 才能解析 OpenAPI')
class CatalogContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = yaml.safe_load(OPENAPI.read_text())
        cls.paths = cls.doc['paths']
        cls.caps = {c['id']: c for c in tools.capabilities()}

    def _operation(self, cap):
        path = cap['path']
        self.assertIn(path, self.paths, f'契约缺路径 {path}')
        method = cap['method'].lower()
        self.assertIn(method, self.paths[path], f'契约缺 {method.upper()} {path}')
        return self.paths[path][method]

    def test_every_capability_has_a_schema(self):
        for cid, cap in self.caps.items():
            schema = cap.get('schema')
            self.assertIsInstance(schema, dict, f'{cid} 缺 schema')
            self.assertEqual(schema.get('type'), 'object', cid)
            props = schema.get('properties')
            self.assertIsInstance(props, dict, f'{cid} 缺 properties')
            for name, prop in props.items():
                self.assertTrue(types_of(self.doc, prop) or prop.get('oneOf'),
                                f'{cid}.{name} 没有声明类型')
                self.assertIsInstance(prop.get('description', ''), str, f'{cid}.{name} 描述必须是字符串')
            for name in schema.get('required', []):
                self.assertIn(name, props, f'{cid} 的 required[{name}] 不在 properties 里')

    def test_catalog_matches_openapi_fields(self):
        for cid, cap in self.caps.items():
            op = self._operation(cap)
            schema = cap['schema']
            props = schema['properties']
            path_params = set()
            for part in cap['path'].split('/'):
                if part.startswith('{') and part.endswith('}'):
                    path_params.add(part[1:-1])
            for name in path_params:
                self.assertIn(name, props, f'{cid} 的路径参数 {name} 没在 schema 里声明')
                declared = [p for p in op.get('parameters', [])
                            if isinstance(p, dict) and p.get('in') == 'path'
                            and p.get('name') == name]
                self.assertTrue(declared, f'{cid} 契约里没有 path 参数 {name}')

            body_props = {}
            if cap['method'] == 'POST':
                content = ((op.get('requestBody') or {}).get('content') or {})
                media = content.get('application/json') or {}
                body_schema = resolve(self.doc, media.get('schema') or {})
                body_props = body_schema.get('properties') or {}

            query_props = {}
            if cap['method'] == 'GET':
                for param in op.get('parameters', []):
                    param = resolve(self.doc, param)
                    if param.get('in') == 'query':
                        query_props[param.get('name')] = param.get('schema') or {}

            for name, prop in props.items():
                if name in path_params:
                    continue
                target = body_props.get(name) if cap['method'] == 'POST' else query_props.get(name)
                self.assertIsNotNone(target, f'{cid}.{name} 契约里没有对应字段')
                self.assertEqual(types_of(self.doc, prop), types_of(self.doc, target),
                                 f'{cid}.{name} 类型与契约不一致')
                if isinstance(prop.get('enum'), list):
                    self.assertTrue(set(prop['enum']) <= enums_of(self.doc, target),
                                    f'{cid}.{name} 取值与契约不一致')

    def test_contract_paths_are_all_known(self):
        """契约里的路径要么是能力目录里的能力，要么是显式登记的服务端点/HTTP-only 路由。

        新增契约路径而没登记，测试即红——避免“契约有、桥上没入口”的静默漂移。
        """
        service_paths = {'/help', '/health', '/health/live', '/health/ready',
                         '/v1/system', '/v1/catalog'}
        http_only_paths = {'/v1/practice/exam/inspect', '/v1/practice/exam/page-images',
                           '/v1/practice/exam/parse', '/v1/android/pair'}
        catalog_pairs = {(c['path'], c['method'].upper()) for c in self.caps.values()}
        known = service_paths | http_only_paths
        for path, item in self.paths.items():
            for method in HTTP_METHODS:
                if method not in item:
                    continue
                pair = (path, method.upper())
                if pair in catalog_pairs or path in known:
                    continue
                self.fail(f'契约里的 {method.upper()} {path} 既不是能力目录里的能力，'
                          f'也没登记为服务端点/HTTP-only 路由')


if __name__ == '__main__':
    unittest.main()
