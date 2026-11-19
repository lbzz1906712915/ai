"""接口文档静态正文（2026-11-15）：六段顺序、覆盖全部已登记接口、可变量不进文件。

口径：正文由 `api_doc_md.sync()` 生成的 `assets/api-docs/<模块>.md` 提供（2026-11-15 起不再放
`Document/`，那里只放规范类静态资源），App 只渲染；
改内容不需要重装 App。所以「每条已登记接口都有正文」是硬约束——漏一条，App 里那条就是空白页。
调用热度、累计次数会随调用变化，写进文件等于每次调用都要改磁盘，必须由 App 另取接口数据。
"""
import tempfile
import unittest
from unittest import mock

from guard import api_doc_md, config, control

SECTIONS = ['### 调用地址', '### 入参', '### 出参', '### 调用示例', '### 说明']


class ApiDocMarkdownTest(unittest.TestCase):
    def setUp(self):
        _tmp = tempfile.TemporaryDirectory()
        self.addCleanup(_tmp.cleanup)
        self._root = mock.patch.object(config, 'API_DOC_ROOT', _tmp.name)
        self._root.start()
        self.addCleanup(self._root.stop)
        api_doc_md.sync()

    def test_every_registered_route_has_markdown(self):
        payload = control._api_docs_payload()
        rows = [r for m in payload['modules'] for r in m['routes']]
        self.assertGreater(len(rows), 100)
        missing = [(r['method'], r['path']) for r in rows
                   if api_doc_md.route_md(r['method'], r['path']) is None]
        self.assertEqual(missing, [], '文档生成漏了接口，App 里这些会是空白页')

    def test_sections_in_user_order(self):
        block = api_doc_md.route_md('POST', '/v1/memory/verify')['markdown']
        marks = [block.index(s) for s in SECTIONS]
        self.assertEqual(marks, sorted(marks), '六段顺序是用户定的：地址/入参/出参/示例/说明')
        # 第六段「调用情况」不该在文件里：热度与累计次数由 App 取 /api/v1/api-docs 拼
        self.assertNotIn('### 调用情况', block)

    def test_route_body_has_no_volatile_usage(self):
        """调用热度/累计次数由 App 取接口数据拼，一条都不许进静态文件（否则每次调用都要改磁盘）。"""
        for name in api_doc_md.module_names():
            text = api_doc_md.module_md(name)
            for marker in ('### 调用情况', '### 调用热度', '### 调用统计'):
                self.assertNotIn(marker, text, f'{name}.md 带了会变的数据段：{marker}')

    def test_module_names_survive_spaces(self):
        names = api_doc_md.module_names()
        self.assertIn('Bridge 聊天', names)
        self.assertIsNotNone(api_doc_md.module_md('Bridge 聊天'))

    def test_unknown_route_and_module_return_none(self):
        self.assertIsNone(api_doc_md.route_md('GET', '/api/v1/not-a-route'))
        self.assertIsNone(api_doc_md.module_md('不存在的模块'))

    def test_second_sync_writes_nothing(self):
        self.assertEqual(api_doc_md.sync(), [], '内容没变就不该重写文件')


if __name__ == '__main__':
    unittest.main()
