"""中枢 MCP 桥（Python stdio）：清单两级来源、实参类型转发、记忆前置门槛。

2026-11-15（P3.5）：桥从 Node（`mcp-hub/server.mjs`）改为 Python 实现。改的是运行时，
转发契约一条没动——工具名仍由 `capabilities()` 的 `mcpTool` 决定、声明为 array/object
的实参才 JSON 解析、有副作用的工具在本会话 `guard_memory_search` 之前一律拦下。
另加一条新保障：守护不在线时用本地 `capabilities()` 兜底，不再以 0 工具启动。
"""
import io
import json
import pathlib
import tempfile
import unittest
import urllib.error
from unittest import mock

from guard import mcp_hub


def _cap(**over):
    cap = {'id': 'memory.search', 'method': 'GET', 'path': '/v1/memory', 'mcpTool': 'guard_memory_search',
           'readOnly': True, 'summary': '记忆检索',
           'schema': {'type': 'object', 'additionalProperties': False,
                      'properties': {'kind': {'type': 'string', 'description': '检索模式',
                                              'enum': ['index', 'search']},
                                     'limit': {'type': 'integer', 'description': '条数'}},
                      'required': ['kind']}}
    cap.update(over)
    return cap


class ToolNameTest(unittest.TestCase):
    def test_清单自带的_mcpTool_优先(self):
        self.assertEqual(mcp_hub.tool_name(_cap(mcpTool='guard_memory_search')), 'guard_memory_search')

    def test_没有_mcpTool_时按同一规则派生(self):
        self.assertEqual(mcp_hub.tool_name({'id': 'market.lowxi-analysis'}), 'guard_market_lowxi_analysis')


class PropTypesTest(unittest.TestCase):
    def test_基本类型(self):
        self.assertEqual(mcp_hub.prop_types({'type': 'string'}), ['string'])
        self.assertEqual(mcp_hub.prop_types({'type': ['string', 'null']}), ['string', 'null'])
        self.assertEqual(mcp_hub.prop_types({}), [])
        self.assertEqual(mcp_hub.prop_types(None), [])

    def test_oneOf_合并去重(self):
        prop = {'oneOf': [{'type': 'string'}, {'type': 'string'}, {'type': 'integer'}]}
        self.assertEqual(mcp_hub.prop_types(prop), ['string', 'integer'])


class SchemaTest(unittest.TestCase):
    def test_有_schema_时只取顶层声明(self):
        schema = mcp_hub.schema_for(_cap())
        self.assertEqual(schema['required'], ['kind'])
        self.assertIs(schema['additionalProperties'], False)
        self.assertEqual(set(schema['properties']), {'kind', 'limit'})

    def test_旧目录按_params_拼兜底清单(self):
        cap = {'id': 'pairing.start', 'params': {'ip': '局域网地址（必填）',
                                                 'roles': ['planner', 'executor'],
                                                 'body': {'名': '名字'}}}
        schema = mcp_hub.schema_for(cap)
        self.assertEqual(schema['required'], ['ip', 'roles'])
        self.assertEqual(schema['properties']['ip']['type'], 'string')
        self.assertEqual(schema['properties']['roles']['enum'], ['planner', 'executor'])
        self.assertIn('[body]', schema['properties']['名']['description'])

    def test_描述带齐方法与必填标记(self):
        text = mcp_hub.describe(_cap(), mcp_hub.schema_for(_cap()))
        self.assertIn('[GET /v1/memory] memory.search', text)
        self.assertIn('（只读）', text)
        self.assertIn('- kind（必填）: string', text)

    def test_有副作用工具的提示语(self):
        cap = _cap(id='skill.set', method='POST', path='/v1/skill/{name}', readOnly=False)
        text = mcp_hub.describe(cap, mcp_hub.schema_for(cap))
        self.assertIn('（有副作用）', text)
        self.assertNotIn('须先执行', text)


class PathParamTest(unittest.TestCase):
    def test_模板参数名(self):
        self.assertEqual(mcp_hub.path_param_names('/v1/schedule/tasks/{id}'), ['id'])
        self.assertEqual(mcp_hub.path_param_names('/v1/market'), [])
        self.assertEqual(mcp_hub.path_param_names('/v1/files/{path}/meta'),
                         ['path'])


class CoerceTest(unittest.TestCase):
    def test_布尔与数字(self):
        self.assertIs(mcp_hub.coerce_value('x', 'true', ['boolean']), True)
        self.assertIs(mcp_hub.coerce_value('x', 'false', ['boolean']), False)
        self.assertEqual(mcp_hub.coerce_value('x', '3', ['integer']), 3)
        self.assertEqual(mcp_hub.coerce_value('x', 2.5, ['number']), 2.5)
        for bad in ('yes', ''):
            with self.assertRaises(ValueError):
                mcp_hub.coerce_value('x', bad, ['boolean'])
        with self.assertRaises(ValueError):
            mcp_hub.coerce_value('x', 'abc', ['integer'])

    def test_结构化字段才解析_JSON(self):
        self.assertEqual(mcp_hub.coerce_value('x', '["a","b"]', ['array']), ['a', 'b'])
        self.assertEqual(mcp_hub.coerce_value('x', '{"a":1}', ['object']), {'a': 1})
        with self.assertRaises(ValueError):
            mcp_hub.coerce_value('x', 'not json', ['array'])
        # 自由文本长得像 JSON 也原样透传
        self.assertEqual(mcp_hub.coerce_value('x', '{"a":1}', ['string']), '{"a":1}')

    def test_未声明类型原样透传(self):
        self.assertEqual(mcp_hub.coerce_value('x', {'a': 1}, []), {'a': 1})


class _FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


class CallCapabilityTest(unittest.TestCase):
    def _call(self, meta, args, body='{"ok": true}', status=None):
        seen = {}

        def fake_urlopen(request, timeout=None):
            seen.update(url=request.full_url, method=request.get_method(),
                        data=request.data, timeout=timeout, headers=dict(request.headers))
            if status:
                raise urllib.error.HTTPError(request.full_url, status, 'boom', {},
                                            io.BytesIO(body.encode()))
            return _FakeResponse(body.encode())

        with mock.patch.object(mcp_hub.urllib.request, 'urlopen', fake_urlopen):
            result = mcp_hub.call_capability(meta, args)
        return result, seen

    def _meta(self, method, path, props, legacy=False):
        return {'method': method, 'path': path, 'readOnly': True, 'legacy': legacy,
                'typed': not legacy, 'schema': {'type': 'object', 'properties': props}}

    def test_GET_拼_query_并按声明类型编码(self):
        meta = self._meta('GET', '/v1/market', {'symbol': {'type': 'string'},
                                               'all': {'type': 'boolean'},
                                               'boards': {'type': 'array'}})
        (is_error, payload), seen = self._call(meta, {'symbol': '600519', 'all': 'true',
                                                     'boards': '["BK0433"]', 'skip': None})
        self.assertFalse(is_error)
        self.assertEqual(payload, {'ok': True})
        self.assertEqual(seen['method'], 'GET')
        self.assertIn('symbol=600519', seen['url'])
        self.assertIn('all=true', seen['url'])
        self.assertIn('boards=%5B%22BK0433%22%5D', seen['url'])   # 结构化字段压成紧凑 JSON
        self.assertNotIn('skip', seen['url'])

    def test_路径参数替换且不进_query(self):
        meta = self._meta('GET', '/v1/schedule/tasks/{id}', {'id': {'type': 'string'}})
        _, seen = self._call(meta, {'id': 'etf'})
        self.assertTrue(seen['url'].endswith('/v1/schedule/tasks/etf'), seen['url'])

    def test_POST_打_JSON_body(self):
        meta = self._meta('POST', '/v1/memory/write', {'file': {'type': 'string'},
                                                      'body': {'type': 'string'}})
        _, seen = self._call(meta, {'file': 'a.md', 'body': '正文'})
        self.assertEqual(seen['method'], 'POST')
        self.assertEqual(json.loads(seen['data'].decode()), {'file': 'a.md', 'body': '正文'})

    def test_旧目录保留摊平与解析约定(self):
        meta = self._meta('GET', '/v1/memory', {}, legacy=True)
        _, seen = self._call(meta, {'q': '{"kind": "search"}', 'limit': 3})
        self.assertIn('kind=search', seen['url'])
        self.assertIn('limit=3', seen['url'])
        meta = self._meta('POST', '/v1/memory/write', {}, legacy=True)
        _, seen = self._call(meta, {'file': 'a.md'})
        self.assertEqual(json.loads(seen['data'].decode()), {'file': 'a.md'})

    def test_上游错误码翻成_isError_但保留原文(self):
        body = json.dumps({'ok': False, 'error': {'code': 'NOT_FOUND'}})
        (is_error, payload), _ = self._call(self._meta('GET', '/v1/x', {}), {}, body=body, status=404)
        self.assertTrue(is_error)
        self.assertEqual(payload['error']['code'], 'NOT_FOUND')

    def test_非_JSON_回包给原文片段(self):
        (is_error, payload), _ = self._call(self._meta('GET', '/v1/x', {}), {}, body='<html>500</html>')
        self.assertFalse(is_error)
        self.assertEqual(payload, {'ok': True, 'raw': '<html>500</html>'})

    def test_full_参数原样转发(self):
        meta = self._meta('GET', '/v1/market', {'symbol': {'type': 'string'}})
        _, seen = self._call(meta, {'symbol': '600519', 'full': True})
        self.assertIn('full=true', seen['url'])

    def test_原样转发所有参数_不再注入精简档(self):
        # 2026-11-22：桥不做二次加工，调用方给的参数一条不改地转发
        for cap_id, path in (('memory.search', '/v1/memory'), ('docs.get', '/v1/docs/{id}'),
                             ('skill.get', '/v1/skill/{name}')):
            meta = self._meta('GET', path, {})
            meta['id'] = cap_id
            _, seen = self._call(meta, {'q': '按钮'})
            self.assertIn('q=%E6%8C%89%E9%92%AE', seen['url'], cap_id)
            self.assertNotIn('lean=', seen['url'], cap_id)
            self.assertNotIn('full=', seen['url'], cap_id)

    def test_search_all_full_原样转发(self):
        meta = self._meta('GET', '/v1/search/all', {'q': {'type': 'string'}})
        meta['id'] = 'search'
        _, seen = self._call(meta, {'q': '按钮', 'full': True})
        self.assertIn('full=true', seen['url'])
        self.assertNotIn('detail=', seen['url'])


class ManifestTest(unittest.TestCase):
    def test_不进_MCP_的能力既不列举也不可调(self):
        """mcp=False：密钥库、内部流程、android 配对/重连，既不进清单也不进解析表。"""
        caps = [_cap(id='secret.set', method='POST', mcpTool='guard_secret_set', mcp=False),
                _cap(id='memory.write', method='POST', mcpTool='guard_memory_write')]
        gateway = mcp_hub.build_gateway(caps)
        self.assertNotIn('secret.set', gateway['description'])
        self.assertIn('memory.write', gateway['description'])
        index, legacy = mcp_hub.build_capability_index(caps)
        self.assertNotIn('secret.set', index)
        self.assertNotIn('guard_secret_set', legacy)
        self.assertIn('memory.write', index)

    def test_守护不在线时退回本地清单(self):
        manifest = mcp_hub.Manifest()
        with mock.patch.object(mcp_hub.Manifest, '_fetch_http', side_effect=OSError('拒绝连接')), \
                mock.patch.object(mcp_hub.Manifest, '_local', return_value=[_cap()]):
            manifest.refresh(force=True)
        self.assertEqual([t['name'] for t in manifest.tools], [mcp_hub.GATEWAY_NAME])
        self.assertIn('memory.search', manifest.index)

    def test_刷新失败沿用上次清单(self):
        manifest = mcp_hub.Manifest()
        with mock.patch.object(mcp_hub.Manifest, '_fetch_http', return_value=[_cap()]):
            manifest.refresh(force=True)
        with mock.patch.object(mcp_hub.Manifest, '_fetch_http', side_effect=OSError('超时')):
            manifest.refresh(force=True)
        self.assertEqual(len(manifest.tools), 1)
        self.assertIn('memory.search', manifest.index)
        self.assertIn('guard_memory_search', manifest.legacy)

    def test_两者都失败不抛也不清空(self):
        manifest = mcp_hub.Manifest()
        with mock.patch.object(mcp_hub.Manifest, '_fetch_http', side_effect=OSError('x')), \
                mock.patch.object(mcp_hub.Manifest, '_local', side_effect=ImportError('y')):
            manifest.refresh(force=True)
        self.assertEqual(manifest.tools, [])
        self.assertEqual(manifest.index, {})

    def test_空清单不覆盖已有工具(self):
        manifest = mcp_hub.Manifest()
        with mock.patch.object(mcp_hub.Manifest, '_fetch_http', return_value=[_cap()]):
            manifest.refresh(force=True)
        with mock.patch.object(mcp_hub.Manifest, '_fetch_http', return_value=[]):
            manifest.refresh(force=True)
        self.assertEqual(len(manifest.tools), 1)
        self.assertIn('memory.search', manifest.index)


class BridgeTest(unittest.TestCase):
    CAPS = [
        {'id': 'memory.search', 'method': 'GET', 'path': '/v1/memory',
         'mcpTool': 'guard_memory_search', 'readOnly': True},
        {'id': 'search', 'method': 'GET', 'path': '/v1/search/all',
         'mcpTool': 'guard_search', 'readOnly': True},
        {'id': 'archive.ledger.add', 'method': 'POST', 'path': '/v1/archive/ledger',
         'mcpTool': 'guard_archive_ledger_add', 'readOnly': False},
        {'id': 'skill.set', 'method': 'POST', 'path': '/v1/skill/{name}',
         'mcpTool': 'guard_skill_set', 'readOnly': False},
    ]

    def _bridge(self):
        out = io.StringIO()
        bridge = mcp_hub.Bridge(out)
        caps = [dict(c, schema={'type': 'object', 'properties': {}}) for c in self.CAPS]
        bridge.manifest.tools = [mcp_hub.build_gateway(caps)]
        bridge.manifest.by_name = {t['name']: t for t in bridge.manifest.tools}
        bridge.manifest.index, bridge.manifest.legacy = mcp_hub.build_capability_index(caps)
        # 清单已就绪：跳过 refresh 的网络/import 分支，测试只验协议与门槛
        bridge.manifest.fetched_at = mcp_hub.time.monotonic()
        return bridge, out

    @staticmethod
    def _last(out):
        return json.loads(out.getvalue().strip().splitlines()[-1])

    def test_initialize_回协议版本(self):
        bridge, out = self._bridge()
        bridge.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
                       'params': {'protocolVersion': '2025-03-26'}})
        self.assertEqual(self._last(out)['result']['protocolVersion'], '2025-03-26')

    def test_写类工具直接可用(self):
        # 2026-11-22：桥不再设「先检索才准写」的门槛，write 调用直达守护
        bridge, out = self._bridge()
        with mock.patch.object(mcp_hub, 'call_capability', return_value=(False, {'ok': True})) as call:
            bridge.handle({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call',
                           'params': {'name': 'guard_archive_ledger_add', 'arguments': {}}})
        call.assert_called_once()
        self.assertFalse(self._last(out)['result']['isError'])

    def test_网关_op_解析到同一能力(self):
        bridge, out = self._bridge()
        with mock.patch.object(mcp_hub, 'call_capability', return_value=(False, {'ok': True})) as call:
            bridge.handle({'jsonrpc': '2.0', 'id': 60, 'method': 'tools/call',
                           'params': {'name': 'guard', 'arguments': {'op': 'memory.search', 'args': {'kind': 'search'}}}})
            self.assertFalse(self._last(out)['result']['isError'])
            # args 平铺写法也收
            bridge.handle({'jsonrpc': '2.0', 'id': 61, 'method': 'tools/call',
                           'params': {'name': 'guard', 'arguments': {'op': 'memory.search', 'kind': 'index'}}})
        self.assertEqual(call.call_args_list[0][0][1].get('kind'), 'search')
        self.assertEqual(call.call_args_list[1][0][1].get('kind'), 'index')

    def test_网关_未知_op_指向清单文件(self):
        bridge, out = self._bridge()
        bridge.handle({'jsonrpc': '2.0', 'id': 71, 'method': 'tools/call',
                       'params': {'name': 'guard', 'arguments': {'op': 'nope'}}})
        message = self._last(out)['error']['message']
        self.assertIn('未知能力', message)
        self.assertIn(mcp_hub.MANIFEST_DOC, message)

    def test_同一读请求重发也原样回(self):
        # 2026-11-22：桥不做内容去重，同一请求调两次就转发两次、回两份完整结果
        bridge, out = self._bridge()
        big = {'ok': True, 'hits': [{'file': 'a.md', 'snippet': '关键结论' * 200}]}
        with mock.patch.object(mcp_hub, 'call_capability', return_value=(False, big)) as call:
            args = {'name': 'guard_memory_search', 'arguments': {'kind': 'search', 'q': '箱体'}}
            bridge.handle({'jsonrpc': '2.0', 'id': 40, 'method': 'tools/call', 'params': args})
            first = self._last(out)['result']['content'][0]['text']
            bridge.handle({'jsonrpc': '2.0', 'id': 41, 'method': 'tools/call', 'params': args})
            second = self._last(out)['result']['content'][0]['text']
        self.assertEqual(call.call_count, 2)
        self.assertEqual(first, second)
        self.assertNotIn('[去重]', second)

    def test_未知工具与未知方法(self):
        bridge, out = self._bridge()
        bridge.handle({'jsonrpc': '2.0', 'id': 5, 'method': 'tools/call',
                       'params': {'name': 'guard_nope', 'arguments': {}}})
        self.assertEqual(self._last(out)['error']['code'], -32602)
        bridge.handle({'jsonrpc': '2.0', 'id': 6, 'method': 'nope'})
        self.assertEqual(self._last(out)['error']['code'], -32601)

    def test_调用抛错也回一条可读结果(self):
        bridge, out = self._bridge()
        with mock.patch.object(mcp_hub, 'call_capability', side_effect=RuntimeError('断了')):
            bridge.handle({'jsonrpc': '2.0', 'id': 7, 'method': 'tools/call',
                           'params': {'name': 'guard_memory_search', 'arguments': {}}})
        result = self._last(out)['result']
        self.assertTrue(result['isError'])
        self.assertIn('RuntimeError: 断了', result['content'][0]['text'])

    def test_envelope_原样回_不剥副本(self):
        # 守护给什么转什么：桥不再挑字段，也不做摘要压缩
        payload = {'schemaVersion': '1.1', 'ok': True, 'requestId': 'r', 'operation': 'search',
                   'service': 'guard', 'fetchedAt': 't', 'warnings': [], 'error': None,
                   'data': {'count': 1, 'groups': [{'source': 'doc', 'hits': [{'title': '按钮' * 200}]}]},
                   'count': 1, 'groups': [{'source': 'doc', 'hits': [{'title': '按钮' * 200}]}]}
        text = mcp_hub.Bridge(io.StringIO())._text_result(payload, False)['content'][0]['text']
        self.assertEqual(json.loads(text), payload)

    def test_长正文原样不截断(self):
        # 曾经这里硬切 16000 字符，切在字符串中间就是非法 JSON
        payload = {'ok': True, 'body': '主张正文' * 12000, 'items': list(range(35))}
        text = mcp_hub.Bridge(io.StringIO())._text_result(payload, False)['content'][0]['text']
        self.assertEqual(json.loads(text), payload)
        self.assertNotIn('已截断', text)

    def test_清单不带_full_开关(self):
        tools = mcp_hub.build_tools([_cap()])
        self.assertNotIn('full', tools[0]['inputSchema']['properties'])

    def test_notification_不回包(self):
        bridge, out = self._bridge()
        bridge.handle({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
        self.assertEqual(out.getvalue(), '')

    def test_serve_等到在跑的请求收尾(self):
        bridge, out = self._bridge()
        bridge.serve(io.StringIO('{"jsonrpc":"2.0","id":8,"method":"ping"}\n'))
        self.assertEqual(self._last(out)['result'], {})


if __name__ == '__main__':
    unittest.main()
