"""接口文档的入参/出参/示例（2026-11-15）：规格解析、缺登记时的兜底与覆盖率下限。

口径：`api_spec.spec_for` 只读 `openapi.yaml` 与 `toolplane/openapi.yaml`，规格里没有的接口
必须返回 None（由文档页如实写"未登记"），不许凭空造字段。
"""
import unittest

from guard import api_spec, control


class ApiSpecTest(unittest.TestCase):
    def test_tool_route_has_params_body_and_example(self):
        spec = api_spec.spec_for('tools', 'POST', '/v1/memory/write', 'http://127.0.0.1:8888')
        self.assertIsNotNone(spec)
        names = [f['name'] for f in spec['body']['fields']]
        self.assertIn('file', names)
        self.assertIn('body', names)
        self.assertIn('curl -X POST', spec['example'])
        self.assertTrue(spec['response']['envelope'], '工具面响应是统一信封')

    def test_management_route_without_schema_keeps_description(self):
        spec = api_spec.spec_for('mgmt', 'GET', '/api/v1/bridge/sessions', 'http://127.0.0.1:8888')
        self.assertIsNotNone(spec)
        self.assertEqual([p['name'] for p in spec['params']], ['limit'])
        # 规格用一句话写结构时，字段表为空但描述必须在，端上据此显示出参段
        self.assertEqual(spec['response']['fields'], [])
        self.assertTrue(spec['response']['desc'])

    def test_unknown_route_returns_none(self):
        self.assertIsNone(api_spec.spec_for('mgmt', 'GET', '/api/v1/not-a-route'))

    def test_payload_covers_most_routes(self):
        """规格是后补的，覆盖率只锁下限；掉太多说明解析坏了（路径对齐或 $ref 展开出错）。"""
        payload = control._api_docs_payload(with_spec=True)
        rows = [r for m in payload['modules'] for r in m['routes']]
        covered = [r for r in rows if r.get('spec')]
        self.assertGreater(len(rows), 100)
        self.assertGreaterEqual(len(covered) / len(rows), 0.95)

    def test_default_payload_skips_spec(self):
        """App 的接口页只读热度，正文走静态 md：默认不塞规格，别再回到 300 KB。"""
        rows = [r for m in control._api_docs_payload()['modules'] for r in m['routes']]
        self.assertTrue(rows)
        self.assertFalse([r for r in rows if r.get('spec')])


if __name__ == '__main__':
    unittest.main()
