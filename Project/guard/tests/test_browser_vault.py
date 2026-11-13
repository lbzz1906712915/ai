"""内置浏览器（书签/代下）与密钥平铺条目的服务端契约测试。

覆盖三条硬约束：
1. 书签是跨设备共用的单档，写操作原子替换，坏 URL 直接拒；
2. 代下接口是 SSRF 面，私网/回环/非 80-443 端口一律拒（绝不能借守护读本机管理面）；
3. 密钥清单不回值、取值要令牌、令牌绑设备。
"""
import json
import pathlib
import tempfile
import unittest
from unittest import mock

from guard import browser, config, tools


class BrowserBookmarkTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.file = pathlib.Path(self.tmp.name) / 'browser-bookmarks.json'
        patcher = mock.patch.object(browser, 'BOOKMARK_FILE', self.file)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_save_list_update_delete(self):
        saved = browser.bookmark_save({'url': 'https://example.com/a', 'title': '示例'})
        self.assertTrue(saved['ok'])
        bid = saved['item']['id']
        self.assertEqual(browser.bookmarks()['items'][0]['title'], '示例')
        # 不带 title 时退回域名
        other = browser.bookmark_save({'url': 'https://news.ycombinator.com/'})
        self.assertEqual(other['item']['title'], 'news.ycombinator.com')
        updated = browser.bookmark_save({'id': bid, 'url': 'https://example.com/b', 'title': '改过'})
        self.assertEqual(updated['item']['title'], '改过')
        self.assertEqual(len(browser.bookmarks()['items']), 2)
        browser.bookmark_delete({'id': bid})
        self.assertEqual([i['id'] for i in browser.bookmarks()['items']], [other['item']['id']])
        # 重复删要明确 404，不能静默成功（多设备同时删的场景）
        with self.assertRaises(browser.BrowserError) as ctx:
            browser.bookmark_delete({'id': bid})
        self.assertEqual(ctx.exception.status, 404)

    def test_rejects_non_http(self):
        for bad in ('file:///etc/passwd', 'javascript:alert(1)', '', 'example.com'):
            with self.assertRaises(browser.BrowserError):
                browser.bookmark_save({'url': bad})

    def test_list_sorted_by_order(self):
        a = browser.bookmark_save({'url': 'https://a.com', 'title': 'a'})['item']
        b = browser.bookmark_save({'url': 'https://b.com', 'title': 'b'})['item']
        self.assertLess(a['order'], b['order'])
        self.assertEqual([i['id'] for i in browser.bookmarks()['items']], [a['id'], b['id']])


class BrowserDownloadGuardTest(unittest.TestCase):
    """第一条校验必须发生在发请求之前：这些 URL 一个字节都不该出网。"""

    def _blocked(self, url):
        with self.assertRaises(browser.BrowserError) as ctx:
            browser.download({'url': url})
        return ctx.exception

    def test_loopback_and_private_hosts_blocked(self):
        self.assertEqual(self._blocked('http://127.0.0.1/help').code, 'download-blocked-host')
        self.assertEqual(self._blocked('http://192.168.1.65:8888/help').code, 'download-bad-port')
        self.assertEqual(self._blocked('http://10.0.0.5/file.zip').code, 'download-blocked-host')
        self.assertEqual(self._blocked('http://[::1]/x').code, 'download-blocked-host')
        self.assertEqual(self._blocked('http://169.254.169.254/latest/meta-data').code,
                         'download-blocked-host')

    def test_other_schemes_and_ports_blocked(self):
        self.assertEqual(self._blocked('file:///etc/passwd').code, 'download-bad-url')
        self.assertEqual(self._blocked('ftp://example.com/a').code, 'download-bad-url')
        self.assertEqual(self._blocked('http://example.com:22/a').code, 'download-bad-port')


class VaultItemsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.file = pathlib.Path(self.tmp.name) / 'vault.json'
        self.file.write_text(json.dumps({
            'version': 1,
            'categories': {
                'ssh': {'updatedAt': '2026-09-01T00:00:00', 'data': {'key': '-----BEGIN-----\nabc'}},
                'llm': {'updatedAt': '2026-09-01T00:00:00', 'data': {'providers': [{'name': 'x'}]}},
            },
        }), encoding='utf-8')
        patcher = mock.patch.object(tools, 'VAULT_FILE', self.file)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _token(self, device='dev-1'):
        return tools.vault_token(device)['token']

    def test_list_never_leaks_secret(self):
        token = self._token()
        tools.vault_item_save({'token': token, 'device': 'dev-1', 'name': 'GitHub',
                               'kind': 'github', 'secret': 'ghp_secret',
                               'account': 'me@example.com'})
        listing = tools.vault_items()
        self.assertEqual(listing['count'], 1)
        blob = json.dumps(listing, ensure_ascii=False)
        self.assertNotIn('ghp_secret', blob)
        self.assertNotIn('me@example.com', blob)   # account 也不在清单口径里

    def test_get_requires_token_and_device(self):
        token = self._token()
        item = tools.vault_item_save({'token': token, 'device': 'dev-1', 'name': 'SSH',
                                      'kind': 'ssh', 'secret': 'PEM'})['item']
        with self.assertRaises(tools.ToolError) as ctx:
            tools.vault_item_get({'id': item['id']})
        self.assertEqual(ctx.exception.status, 401)
        # 换了设备拿同一个令牌必须拒（令牌绑设备）
        with self.assertRaises(tools.ToolError) as ctx:
            tools.vault_item_get({'id': item['id'], 'token': token, 'device': 'dev-2'})
        self.assertEqual(ctx.exception.status, 403)
        got = tools.vault_item_get({'id': item['id'], 'token': token, 'device': 'dev-1'})
        self.assertEqual(got['item']['secret'], 'PEM')

    def test_save_requires_name_and_caps_length(self):
        token = self._token()
        with self.assertRaises(tools.ToolError):
            tools.vault_item_save({'token': token, 'device': 'dev-1', 'secret': 'x'})
        long_secret = 'x' * (tools.VAULT_ITEM_SECRET_MAX + 1)
        with self.assertRaises(tools.ToolError):
            tools.vault_item_save({'token': token, 'device': 'dev-1', 'name': 'n',
                                   'secret': long_secret})

    def test_import_flattens_manual_keys_only(self):
        token = self._token()
        out = tools.vault_import({'token': token, 'device': 'dev-1'})
        self.assertIn('ssh', out['imported'])
        self.assertIn('llm', out['skipped'])          # 程序读的结构化配置不平铺
        # 幂等：再跑一次不再重复导入
        again = tools.vault_import({'token': token, 'device': 'dev-1'})
        self.assertEqual(again['imported'], [])
        self.assertEqual(tools.vault_items()['count'], 1)

    def test_categories_still_readable(self):
        """平铺不动 categories：Practice 读 doc['llm'] 的路径必须原样可用。"""
        self.assertTrue(tools.secret_get('llm')['exists'])
        self.assertTrue(tools.secret_get('ssh')['exists'])


if __name__ == '__main__':
    unittest.main()
