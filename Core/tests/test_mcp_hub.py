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
        cap = _cap(id='skill.set', method='POST', path='/v1/skill', readOnly=False)
        gate = dict(mcp_hub._GATE_CFG, requireSearchBeforeWrite=True)
        with mock.patch.object(mcp_hub, '_GATE_CFG', gate):
            self.assertIn('有副作用·调用前本会话须先执行 guard(op="search")',
                          mcp_hub.describe(cap, mcp_hub.schema_for(cap)))
        # 2026-11-21「MCP 非强制」：门槛关掉时不再写"须先检索"
        self.assertIn('（有副作用）', mcp_hub.describe(cap, mcp_hub.schema_for(cap)))
        self.assertNotIn('须先执行', mcp_hub.describe(cap, mcp_hub.schema_for(cap)))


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
        meta = self._meta('POST', '/v1/memory/verify', {'files': {'type': 'array'}})
        _, seen = self._call(meta, {'files': '["a.md"]'})
        self.assertEqual(seen['method'], 'POST')
        self.assertEqual(json.loads(seen['data'].decode()), {'files': ['a.md']})

    def test_旧目录保留摊平与解析约定(self):
        meta = self._meta('GET', '/v1/memory', {}, legacy=True)
        _, seen = self._call(meta, {'q': '{"kind": "search"}', 'limit': 3})
        self.assertIn('kind=search', seen['url'])
        self.assertIn('limit=3', seen['url'])
        meta = self._meta('POST', '/v1/memory/verify', {}, legacy=True)
        _, seen = self._call(meta, {'files': '["a.md"]'})
        self.assertEqual(json.loads(seen['data'].decode()), {'files': ['a.md']})

    def test_上游错误码翻成_isError_但保留原文(self):
        body = json.dumps({'ok': False, 'error': {'code': 'NOT_FOUND'}})
        (is_error, payload), _ = self._call(self._meta('GET', '/v1/x', {}), {}, body=body, status=404)
        self.assertTrue(is_error)
        self.assertEqual(payload['error']['code'], 'NOT_FOUND')

    def test_非_JSON_回包给原文片段(self):
        (is_error, payload), _ = self._call(self._meta('GET', '/v1/x', {}), {}, body='<html>500</html>')
        self.assertFalse(is_error)
        self.assertEqual(payload, {'ok': True, 'raw': '<html>500</html>'})

    def test_full_是桥的开关_不转发给守护(self):
        meta = self._meta('GET', '/v1/market', {'symbol': {'type': 'string'}})
        _, seen = self._call(meta, {'symbol': '600519', 'full': True})
        self.assertNotIn('full', seen['url'])

    def test_读类工具默认注入精简档(self):
        for cap_id, path in (('memory.search', '/v1/memory'), ('docs.get', '/v1/docs/abc'),
                             ('skill.get', '/v1/skill/practice')):
            meta = self._meta('GET', path, {})
            meta['id'] = cap_id
            _, seen = self._call(meta, {})
            self.assertIn('lean=true', seen['url'], cap_id)

    def test_full_取整篇时关掉精简档(self):
        meta = self._meta('GET', '/v1/memory', {})
        meta['id'] = 'memory.search'
        _, seen = self._call(meta, {'file': 'a.md', 'full': True})
        self.assertNotIn('lean=', seen['url'])
        self.assertIn('whole=true', seen['url'])
        meta = self._meta('GET', '/v1/docs/abc', {})
        meta['id'] = 'docs.get'
        _, seen = self._call(meta, {'full': True})
        self.assertNotIn('lean=', seen['url'])

    def test_search_all_full_翻成_detail(self):
        meta = self._meta('GET', '/v1/search/all', {'q': {'type': 'string'}})
        meta['id'] = 'search'
        _, seen = self._call(meta, {'q': '按钮', 'full': True})
        self.assertIn('detail=true', seen['url'])
        self.assertNotIn('full', seen['url'])


class ManifestTest(unittest.TestCase):
    def test_慢活能力不进常驻清单但仍可按_id_调(self):
        """listed=False：清单里不占每轮上下文，index 里仍在，按 id 照样能调。"""
        caps = [_cap(id='bili.extract', mcpTool='guard_bili_extract', listed=False,
                     schema={'type': 'object', 'properties': {'url': {'type': 'string'}},
                             'required': ['url']}),
                _cap(id='memory.write', method='POST', mcpTool='guard_memory_write')]
        gateway = mcp_hub.build_gateway(caps)
        self.assertNotIn('bili.extract', gateway['description'])
        self.assertIn('memory.write', gateway['description'])
        index, legacy = mcp_hub.build_capability_index(caps)
        self.assertIn('bili.extract', index)
        self.assertEqual(legacy['guard_bili_extract'], 'bili.extract')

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

    def test_默认不再强制先检索(self):
        # 2026-11-21 用户定「MCP 非强制调用」：门槛开关默认 false，写类工具直接可用
        bridge, out = self._bridge()
        with mock.patch.object(mcp_hub, 'call_capability', return_value=(False, {'ok': True})) as call:
            bridge.handle({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call',
                           'params': {'name': 'guard_archive_ledger_add', 'arguments': {}}})
        call.assert_called_once()
        self.assertFalse(self._last(out)['result']['isError'])

    def test_开关打开时仍拦未检索的写工具(self):
        bridge, out = self._bridge()
        gate = dict(mcp_hub._GATE_CFG, requireSearchBeforeWrite=True)
        with mock.patch.object(mcp_hub, '_GATE_CFG', gate), \
                mock.patch.object(mcp_hub, 'call_capability') as call:
            bridge.handle({'jsonrpc': '2.0', 'id': 20, 'method': 'tools/call',
                           'params': {'name': 'guard_archive_ledger_add', 'arguments': {}}})
        call.assert_not_called()
        self.assertTrue(self._last(out)['result']['isError'])

    def test_检索一次后解锁且只解锁本会话(self):
        bridge, out = self._bridge()
        gate = dict(mcp_hub._GATE_CFG, requireSearchBeforeWrite=True)
        with mock.patch.object(mcp_hub, '_GATE_CFG', gate), \
                mock.patch.object(mcp_hub, 'call_capability', return_value=(False, {'ok': True})):
            bridge.handle({'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call',
                           'params': {'name': 'guard_search', 'arguments': {'q': '按钮'}}})
            self.assertTrue(bridge.memory_searched)
            bridge.handle({'jsonrpc': '2.0', 'id': 4, 'method': 'tools/call',
                           'params': {'name': 'guard_archive_ledger_add', 'arguments': {}}})
        self.assertFalse(self._last(out)['result']['isError'])
        self.assertFalse(mcp_hub.Bridge(io.StringIO()).memory_searched, '门槛按桥进程（即会话）生效')

    def test_网关_op_解析到同一能力(self):
        bridge, out = self._bridge()
        with mock.patch.object(mcp_hub, 'call_capability', return_value=(False, {'ok': True})) as call:
            bridge.handle({'jsonrpc': '2.0', 'id': 60, 'method': 'tools/call',
                           'params': {'name': 'guard', 'arguments': {'op': 'memory.search', 'args': {'kind': 'search'}}}})
            self.assertFalse(self._last(out)['result']['isError'])
            # args 平铺写法也收（换参数避开去重缓存）
            bridge.handle({'jsonrpc': '2.0', 'id': 61, 'method': 'tools/call',
                           'params': {'name': 'guard', 'arguments': {'op': 'memory.search', 'kind': 'index'}}})
        self.assertEqual(call.call_args_list[0][0][1].get('kind'), 'search')
        self.assertEqual(call.call_args_list[1][0][1].get('kind'), 'index')

    def test_网关_help_与未知_op(self):
        bridge, out = self._bridge()
        bridge.handle({'jsonrpc': '2.0', 'id': 70, 'method': 'tools/call',
                       'params': {'name': 'guard', 'arguments': {'op': 'help', 'args': {'op': 'memory.search'}}}})
        self.assertIn('memory.search', self._last(out)['result']['content'][0]['text'])
        bridge.handle({'jsonrpc': '2.0', 'id': 71, 'method': 'tools/call',
                       'params': {'name': 'guard', 'arguments': {'op': 'nope'}}})
        self.assertIn('未知能力', self._last(out)['error']['message']) if 'error' in self._last(out) else \
            self.assertIn('未知能力', str(self._last(out)))

    def test_记忆检索不再作为解锁口径(self):
        # 记忆正文也走 search，桥若还认 memory.search，那两个入口又分叉了
        bridge, out = self._bridge()
        with mock.patch.object(mcp_hub, 'call_capability', return_value=(False, {'ok': True})):
            bridge.handle({'jsonrpc': '2.0', 'id': 30, 'method': 'tools/call',
                           'params': {'name': 'guard_memory_search', 'arguments': {'q': '按钮'}}})
        self.assertFalse(bridge.memory_searched)

    def test_同一读请求十秒内重发只回开头(self):
        # 多轮会话反复调同一个检索是实测最大的浪费：重复请求回上次结果的开头，并留 refresh 逃生门
        bridge, out = self._bridge()
        big = {'ok': True, 'hits': [{'file': 'a.md', 'snippet': '关键结论' * 200}]}
        with mock.patch.object(mcp_hub, 'call_capability', return_value=(False, big)) as call:
            args = {'name': 'guard_memory_search', 'arguments': {'kind': 'search', 'q': '箱体'}}
            bridge.handle({'jsonrpc': '2.0', 'id': 40, 'method': 'tools/call', 'params': args})
            first = self._last(out)['result']['content'][0]['text']
            bridge.handle({'jsonrpc': '2.0', 'id': 41, 'method': 'tools/call', 'params': args})
            second = self._last(out)['result']['content'][0]['text']
            bridge.handle({'jsonrpc': '2.0', 'id': 42, 'method': 'tools/call',
                           'params': {'name': 'guard_memory_search',
                                      'arguments': {'kind': 'search', 'q': '箱体', 'refresh': True}}})
        self.assertEqual(call.call_count, 2, 'refresh=true 要绕过去重')
        self.assertIn('[去重]', second)
        self.assertIn('refresh=true', second)
        self.assertLessEqual(len(second), len(first))

    def test_full_请求不参与去重(self):
        bridge, out = self._bridge()
        with mock.patch.object(mcp_hub, 'call_capability', return_value=(False, {'ok': True})) as call:
            for rid in (50, 51):
                bridge.handle({'jsonrpc': '2.0', 'id': rid, 'method': 'tools/call',
                               'params': {'name': 'guard_memory_search',
                                          'arguments': {'kind': 'search', 'q': '箱体', 'full': True}}})
        self.assertEqual(call.call_count, 2)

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

    def test_envelope_只回平铺副本不回双份(self):
        # 工具面把 payload 同时放 data 和顶层；MCP 只该送一份，否则 AI 白读一遍
        payload = {'schemaVersion': '1.1', 'ok': True, 'requestId': 'r', 'operation': 'search',
                   'service': 'guard', 'fetchedAt': 't', 'warnings': [], 'error': None,
                   'data': {'count': 1, 'groups': [{'source': 'doc', 'hits': [{'title': '按钮' * 200}]}]},
                   'count': 1, 'groups': [{'source': 'doc', 'hits': [{'title': '按钮' * 200}]}]}
        text = mcp_hub.Bridge(io.StringIO())._text_result(payload, False)['content'][0]['text']
        self.assertIn('"count": 1', text)
        self.assertNotIn('"data"', text)
        self.assertLess(len(text), len(json.dumps(payload, ensure_ascii=False)))

    def test_顶层没副本时原样返回(self):
        payload = {'schemaVersion': '1.1', 'ok': True, 'data': {'a': 1}}
        self.assertEqual(mcp_hub._compact(payload), payload)

    def test_默认回摘要_长文本截断并提示传_full(self):
        payload = {'ok': True, 'body': '主张正文' * 1200, 'items': list(range(35))}
        text = mcp_hub.Bridge(io.StringIO())._text_result(payload, False)['content'][0]['text']
        self.assertIn('已截断', text)
        self.assertIn('full=true', text)
        self.assertNotIn('主张正文' * 1200, text)
        self.assertIn('另有 15 项', text)

    def test_正文类字段放宽到_4000_字(self):
        # 按段取数是精简档的核心：段正文不能被 600 字掐断
        payload = {'ok': True, 'content': '段正文' * 800}
        text = mcp_hub.Bridge(io.StringIO())._text_result(payload, False)['content'][0]['text']
        self.assertNotIn('已截断', text)
        self.assertIn('段正文' * 800, text)

    def test_full_true_回全文(self):
        long_text = '主张正文' * 500
        payload = {'ok': True, 'body': long_text, 'items': list(range(35))}
        text = mcp_hub.Bridge(io.StringIO())._text_result(payload, False, full=True)['content'][0]['text']
        self.assertIn(long_text, text)
        self.assertNotIn('已截断', text)
        self.assertIn('34', text)

    def test_失败回执不清洗到_600_字(self):
        # 排障靠 stderr 里的定位行，错误回执给更宽的额度（仍可 full=true 要全量）
        payload = {'ok': False, 'error': {'code': 'BUILD_FAILED',
                                          'details': {'stderr': 'e: file:///x.kt:1:1 ' + 'y' * 3000}}}
        text = mcp_hub.Bridge(io.StringIO())._text_result(payload, True)['content'][0]['text']
        self.assertIn('e: file:///x.kt:1:1', text)
        self.assertGreater(len(text), 2000)

    def test_清单里每个工具都多一个_full_开关(self):
        tools = mcp_hub.build_tools([_cap()])
        self.assertIn('full', tools[0]['inputSchema']['properties'])
        self.assertNotIn('full', tools[0]['inputSchema'].get('required') or [])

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
