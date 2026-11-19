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


if __name__ == '__main__':
    unittest.main()
