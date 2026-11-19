"""联网搜索转发层（guard/websearch.py）与其对外接口。

锁死四件事：
1. 引擎白名单与参数范围在守护这一侧就拦掉，不能让上游的 400 原文冒到端上；
2. 上游没起/超时/返 0 条，各自有明确语义，绝不把"没结果"渲染成"成功"；
3. 每次调用都往 `API_LOGS/{WEBSEARCH_PORT}.log` 落一行——守护 App 的「联网搜索」日志页
   读的就是这条流，少落一行就是端上点开空白；
4. 能力目录里的三个 search.* 能力与 MCP 工具名、readOnly 口径一致。
"""
import json
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from guard import config, tools, websearch


class _Upstream:
    """替身上游：记录调用、按需返回/抛错，绝不真联网。"""

    def __init__(self, responses=None, fail=None):
        self.responses = responses or {}
        self.fail = fail
        self.calls = []

    def __call__(self, path, payload=None, timeout=0.0):
        self.calls.append((path, payload))
        if self.fail is not None:
            raise self.fail
        if path in self.responses:
            return self.responses[path]
        raise AssertionError(f'替身没有配置 {path} 的返回')


class WebsearchBase(unittest.TestCase):
    def setUp(self):
        self._api_logs = config.API_LOGS
        self._tmp = tempfile.TemporaryDirectory()
        config.API_LOGS = pathlib.Path(self._tmp.name)
        config.API_LOGS.mkdir(parents=True, exist_ok=True)
        self._patches = []
        self.addCleanup(self._restore)
        self.addCleanup(self._tmp.cleanup)

    def _restore(self):
        config.API_LOGS = self._api_logs
        for target, attr, value in self._patches:
            setattr(target, attr, value)

    def patch(self, target, attr, value):
        self._patches.append((target, attr, getattr(target, attr)))
        setattr(target, attr, value)

    def logged(self):
        path = config.API_LOGS / f'{config.WEBSEARCH_PORT}.log'
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


class SearchArgsTest(WebsearchBase):
    def test_rejects_engine_outside_allowlist(self):
        # duckduckgo/brave 本机直连不通、sogou 实测返 0 条：白名单外必须在守护侧拦下
        with self.assertRaises(websearch.WebSearchError) as ctx:
            websearch.search('测试', engines=['duckduckgo'])
        self.assertEqual(ctx.exception.code, 'engine_not_allowed')

    def test_limit_range(self):
        for bad in (0, 51, 'abc'):
            with self.assertRaises(websearch.WebSearchError) as ctx:
                websearch.search('测试', limit=bad)
            self.assertEqual(ctx.exception.code, 'bad_request')

    def test_empty_query(self):
        with self.assertRaises(websearch.WebSearchError) as ctx:
            websearch.search('   ')
        self.assertEqual(ctx.exception.code, 'bad_request')

    def test_fetch_max_chars_range(self):
        for bad in (999, 200001, 'x'):
            with self.assertRaises(websearch.WebSearchError) as ctx:
                websearch.fetch('https://example.com', max_chars=bad)
            self.assertEqual(ctx.exception.code, 'bad_request')

    def test_fetch_requires_url(self):
        with self.assertRaises(websearch.WebSearchError) as ctx:
            websearch.fetch('')
        self.assertEqual(ctx.exception.code, 'bad_request')


class SearchFlowTest(WebsearchBase):
    def _ok_upstream(self, results):
        up = _Upstream(responses={'/search': {'status': 'ok', 'data': {
            'results': results, 'partialFailures': []}}})
        self.patch(websearch, '_request', up)
        self.patch(websearch, 'ensure_ready', lambda: None)
        return up

    def test_search_success_writes_service_log(self):
        up = self._ok_upstream([{'title': f'结果{i}', 'url': f'https://e{i}.com',
                                 'description': 'x' * 300, 'engine': 'baidu'} for i in range(12)])
        out = websearch.search('军队文职 大纲', limit=12)
        self.assertEqual(out['count'], 12)
        self.assertEqual(out['engines'], [config.WEBSEARCH_DEFAULT_ENGINE])
        self.assertEqual(up.calls[0][0], '/search')
        self.assertEqual(up.calls[0][1]['query'], '军队文职 大纲')
        rows = self.logged()
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row['port'], config.WEBSEARCH_PORT)
        self.assertEqual(row['in']['q'], '军队文职 大纲')
        self.assertEqual(row['status'], 200)
        self.assertEqual(row['out']['count'], 12)
        # 日志只留标题/链接/引擎：整段 description 会把日志页撑爆
        self.assertNotIn('description', row['out']['results'][0])
        self.assertLessEqual(len(row['out']['results']), websearch.LOG_RESULT_KEEP)

    def test_search_empty_results_still_logs_200(self):
        self._ok_upstream([])
        out = websearch.search('不可能有结果的词')
        self.assertEqual(out['count'], 0)
        rows = self.logged()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['status'], 200)
        self.assertEqual(rows[0]['out']['count'], 0)

    def test_upstream_unreachable_logs_failure(self):
        # 上游没起且拉不起来：必须落一行 502，且错误码是 start_failed（不是假装搜到 0 条）
        class _SpawnFails:
            @staticmethod
            def spawn(name):
                raise RuntimeError('spawn boom')

        self.patch(websearch, 'healthy', lambda: False)
        self.patch(websearch, 'proc', _SpawnFails)
        with self.assertRaises(websearch.WebSearchError) as ctx:
            websearch.search('测试')
        self.assertEqual(ctx.exception.code, 'start_failed')
        rows = self.logged()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['status'], 502)
        self.assertEqual(rows[0]['out']['code'], 'start_failed')


class FetchFlowTest(WebsearchBase):
    def test_fetch_success_logs_chars_and_title(self):
        up = _Upstream(responses={'/fetch-web': {'status': 'ok', 'data': {
            'title': '标题', 'url': 'https://e.com/a', 'content': '正' * 5000}}})
        self.patch(websearch, '_request', up)
        self.patch(websearch, 'ensure_ready', lambda: None)
        data = websearch.fetch('https://e.com/a', max_chars=4000)
        self.assertEqual(data['title'], '标题')
        self.assertEqual(up.calls[0][1]['maxChars'], 4000)
        rows = self.logged()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['out']['chars'], 5000)
        # 正文本身不进日志（5000 字进日志页等于刷屏），只留长度与标题
        self.assertNotIn('content', rows[0]['out'])

    def test_status_merges_guard_side_config(self):
        up = _Upstream(responses={'/status': {'status': 'ok', 'data': {
            'version': '2.2.0', 'runtime': 'ready',
            'configSummary': {'defaultSearchEngine': 'baidu'}}}})
        self.patch(websearch, '_request', up)
        data = websearch.status()
        self.assertEqual(data['guard']['port'], config.WEBSEARCH_PORT)
        self.assertEqual(data['guard']['allowedEngines'], ['baidu', 'bing'])
        self.assertTrue(data['guard']['entry'].endswith('open-websearch/build/index.js'))


class ToolSurfaceTest(WebsearchBase):
    """工具面（MCP 走的就是这一层）：错误码与告警必须可判别。"""

    def test_tool_blank_query_is_invalid_argument(self):
        # 参数类问题沿用既有码，不新造 SEARCH_ 前缀（契约表里已有 INVALID_ARGUMENT）
        with self.assertRaises(tools.ToolError) as ctx:
            tools.search_web({'q': ['']})
        self.assertEqual(ctx.exception.code, 'INVALID_ARGUMENT')
        self.assertEqual(ctx.exception.status, 400)

    def test_tool_disallowed_engine_maps_to_400(self):
        with self.assertRaises(tools.ToolError) as ctx:
            tools.search_web({'q': ['词'], 'engines': ['brave']})
        self.assertEqual(ctx.exception.code, 'INVALID_ARGUMENT')
        self.assertEqual(ctx.exception.details['upstreamCode'], 'engine_not_allowed')

    def test_tool_upstream_down_is_retryable_503(self):
        def boom(*a, **kw):
            raise websearch.WebSearchError('upstream_unreachable', 'Connection refused')
        self.patch(websearch, 'search', boom)
        with self.assertRaises(tools.ToolError) as ctx:
            tools.search_web({'q': ['词']})
        self.assertEqual(ctx.exception.code, 'SEARCH_UNAVAILABLE')
        self.assertEqual(ctx.exception.status, 503)
        self.assertTrue(ctx.exception.retryable)

    def test_tool_timeout_maps_to_504(self):
        def boom(*a, **kw):
            raise websearch.WebSearchError('upstream_timeout', '20s 内上游没回话')
        self.patch(websearch, 'search', boom)
        with self.assertRaises(tools.ToolError) as ctx:
            tools.search_web({'q': ['词']})
        self.assertEqual((ctx.exception.code, ctx.exception.status),
                         ('UPSTREAM_TIMEOUT', 504))

    def test_tool_empty_results_carry_warning(self):
        self.patch(websearch, 'search', lambda q, limit=None, engines=None: {
            'query': q, 'engines': ['baidu'], 'count': 0, 'seconds': 0.4,
            'results': [], 'partialFailures': []})
        warn, payload = tools.search_web({'q': ['词']})
        self.assertEqual(payload['count'], 0)
        self.assertTrue(any(w.startswith('SEARCH_EMPTY_RESULTS') for w in warn))

    def test_tool_fetch_rejects_non_http_url(self):
        with self.assertRaises(tools.ToolError) as ctx:
            tools.search_fetch({'url': ['file:///etc/passwd']})
        self.assertEqual(ctx.exception.code, 'INVALID_ARGUMENT')

    def test_dispatch_routes(self):
        self.patch(websearch, 'search', lambda q, limit=None, engines=None: {
            'query': q, 'engines': ['baidu'], 'count': 1, 'seconds': 0.3,
            'results': [{'title': 't', 'url': 'u'}], 'partialFailures': []})
        cap, payload, warn = tools.dispatch('GET', '/v1/search', {'q': ['词']}, {})
        self.assertEqual(cap, 'search.web')
        self.assertEqual(payload['count'], 1)
        self.assertEqual(warn, [])


class CapabilityCatalogTest(unittest.TestCase):
    def test_catalog_entries_and_mcp_names(self):
        caps = {c['id']: c for c in tools.capabilities()}
        expected = {'search.web': ('/v1/search', 'guard_search_web'),
                    'search.fetch': ('/v1/search/fetch', 'guard_search_fetch'),
                    'search.status': ('/v1/search/status', 'guard_search_status')}
        for cid, (path, tool_name) in expected.items():
            self.assertIn(cid, caps, f'能力目录缺少 {cid}')
            self.assertEqual(caps[cid]['path'], path)
            self.assertEqual(caps[cid]['mcpTool'], tool_name)
            self.assertTrue(caps[cid]['readOnly'], f'{cid} 应是只读能力')
            self.assertFalse(caps[cid]['sideEffects'])
        self.assertEqual(caps['search.web']['schema']['required'], ['q'])
        self.assertEqual(caps['search.fetch']['schema']['required'], ['url'])
        self.assertEqual(caps['search.status']['schema']['properties'], {})
        modes = caps['search.fetch']['schema']['properties']['renderMode']['enum']
        self.assertEqual(modes, ['request', 'auto', 'browser'])

    def test_help_lists_all_three(self):
        routes = {(r['path'], r['method']) for r in tools.tool_help()['routes']}
        for path in ('/v1/search', '/v1/search/fetch', '/v1/search/status'):
            self.assertIn((path, 'GET'), routes)

    def test_service_slot_registered(self):
        # 守护 App 的服务卡与日志页都靠槽位登记：端口/进程名/健康路径必须齐
        slot = config.FIXED_SERVICES['websearch']
        self.assertEqual(slot['port'], config.WEBSEARCH_PORT)
        self.assertEqual(slot['process'], 'node')
        self.assertEqual(slot['health_path'], '/health')
        self.assertIn('websearch', config.MANAGED_SERVICES)
        self.assertIn('websearch', config.DETACHED_SERVICES,
                      '守护自身重启不该砍掉在途搜索')
        self.assertEqual(config.CONTROL_IDS['websearch'], 'websearch')


if __name__ == '__main__':
    unittest.main()
