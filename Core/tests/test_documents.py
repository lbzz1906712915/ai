"""「文档」页文件板块：目录扫描、标题、路径安全与大小上限（2026-11-13）。"""
import pathlib
import tempfile
import unittest
from unittest import mock

from guard import config, documents


class DocumentsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        self.patch = mock.patch.object(config, 'DOCUMENT_ROOT', str(self.root))
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_sections_skip_drafts_and_use_first_heading(self):
        (self.root / '部署.md').write_text('# 部署手册\n\n正文', encoding='utf-8')
        (self.root / 'plain.md').write_text('没有标题的正文', encoding='utf-8')
        (self.root / '_草稿.md').write_text('# 草稿', encoding='utf-8')
        (self.root / '.hidden.md').write_text('# 隐藏', encoding='utf-8')
        got = documents.sections()
        self.assertTrue(got['ok'])
        self.assertEqual([s['id'] for s in got['sections']], ['plain', '部署'])
        by_id = {s['id']: s for s in got['sections']}
        self.assertEqual(by_id['部署']['title'], '部署手册')
        self.assertEqual(by_id['plain']['title'], 'plain')

    def test_read_returns_markdown_and_rejects_escape(self):
        (self.root / 'guide.md').write_text('# 指南\n\n内容', encoding='utf-8')
        self.assertEqual(documents.read('guide')['markdown'], '# 指南\n\n内容')
        for bad in ('../guide', 'guide/../x', '_草稿', '', 'a/b'):
            with self.assertRaises(ValueError):
                documents.read(bad)

    def test_read_enforces_size_cap(self):
        (self.root / 'big.md').write_text('x' * (documents.MAX_BYTES + 1), encoding='utf-8')
        with self.assertRaises(ValueError) as ctx:
            documents.read('big')
        self.assertEqual(str(ctx.exception), 'too-large')

    def test_subdir_is_its_own_group_and_readable(self):
        (self.root / '开发规范.md').write_text('# 开发规范\n\n正文', encoding='utf-8')
        (self.root / '资料').mkdir()
        (self.root / '资料' / '出行.md').write_text('# 出行\n\n正文', encoding='utf-8')
        (self.root / '资料' / '_草稿.md').write_text('# 草稿', encoding='utf-8')
        got = {s['id']: s for s in documents.sections()['sections']}
        self.assertEqual(got['开发规范']['group'], documents.GROUP_DEV)
        # 没有「文档资料」模块后，子目录名就是分组名
        self.assertEqual(got['出行']['group'], '资料')
        self.assertNotIn('_草稿', got)
        self.assertEqual(documents.read('出行')['title'], '出行')
        self.assertEqual(len(documents.search('正文')['hits']), 2)


if __name__ == '__main__':
    unittest.main()
