"""代码检索源的单元测试：定位到文件与行号、禁扫区不进索引、缓存按 mtime 复用。"""
import pathlib
import tempfile
import time
import unittest
from unittest import mock

from guard import code_index, config


class CodeIndexTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = pathlib.Path(self.tmp.name)
        (self.base / 'Core' / 'guard').mkdir(parents=True)
        (self.base / 'Project' / 'app').mkdir(parents=True)
        (self.base / 'Core' / 'guard' / 'mcp_hub.py').write_text(
            'def build_gateway(caps):\n'
            '    """组装 MCP 网关。"""\n'
            '    return caps\n', encoding='utf-8')
        (self.base / 'Project' / 'app' / 'Main.kt').write_text(
            'class ControlLink {\n    fun ping() {}\n}\n', encoding='utf-8')
        # 禁扫区里的同名符号：不该进索引
        noise = self.base / 'Core' / 'state'
        noise.mkdir(parents=True)
        (noise / 'build_gateway.py').write_text('build_gateway = 1\n', encoding='utf-8')
        deps = self.base / 'agents' / 'node_modules' / 'pkg'
        deps.mkdir(parents=True)
        (deps / 'ping.js').write_text('ControlLink ping\n', encoding='utf-8')
        code_index.clear_cache()
        self.patch = mock.patch.object(config, 'AI_ROOT', self.base)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        code_index.clear_cache()
        self.tmp.cleanup()

    def test_locates_file_and_line_number(self):
        hits = code_index.search(['build_gateway'])
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]['path'], 'Core/guard/mcp_hub.py')
        self.assertEqual(hits[0]['lines'], [1])
        self.assertIn('def build_gateway', hits[0]['body'])

    def test_skips_deny_dirs(self):
        """禁扫区（state、node_modules）不进索引：同名符号只回源码那一条。"""
        self.assertEqual([h['path'] for h in code_index.search(['build_gateway'])],
                         ['Core/guard/mcp_hub.py'])
        self.assertEqual([h['path'] for h in code_index.search(['ControlLink', 'ping'])],
                         ['Project/app/Main.kt'])

    def test_all_terms_must_appear(self):
        self.assertEqual(code_index.search(['build_gateway', '不存在的词']), [])

    def test_empty_terms_returns_nothing(self):
        self.assertEqual(code_index.search([]), [])
        self.assertEqual(code_index.search(['  ']), [])

    def test_cache_picks_up_edited_file(self):
        """按 mtime 复用：改了文件下一次检索就该看到新内容，不能一直吃旧缓存。"""
        self.assertEqual(code_index.search(['brand_new_symbol']), [])
        path = self.base / 'Core' / 'guard' / 'mcp_hub.py'
        path.write_text(path.read_text(encoding='utf-8') + 'brand_new_symbol = 2\n',
                        encoding='utf-8')
        future = time.time() + 5
        import os
        os.utime(path, (future, future))
        hits = code_index.search(['brand_new_symbol'])
        self.assertEqual([h['path'] for h in hits], ['Core/guard/mcp_hub.py'])

    def test_path_match_ranks_above_body_only(self):
        (self.base / 'Project' / 'app' / 'market_query.py').write_text('x = 1\n', encoding='utf-8')
        (self.base / 'Project' / 'app' / 'other.py').write_text(
            'market\nquery\n', encoding='utf-8')
        hits = code_index.search(['market', 'query'])
        self.assertEqual(hits[0]['path'], 'Project/app/market_query.py')

    def test_definition_beats_mention_and_tests_do_not_win(self):
        """搜符号名时，实现里的 `def x` 要压过测试里引用它，但测试不能消失。"""
        tests = self.base / 'Core' / 'tests'
        tests.mkdir(parents=True)
        (tests / 'test_hub.py').write_text(
            'from guard.mcp_hub import build_gateway\n'
            "build_gateway(caps)\n", encoding='utf-8')
        (self.base / 'Core' / 'guard' / 'mcp_hub.py').write_text(
            'import x\n\ndef build_gateway(caps):\n    return caps\n', encoding='utf-8')
        hits = code_index.search(['build_gateway'])
        self.assertEqual(hits[0]['path'], 'Core/guard/mcp_hub.py')
        self.assertIn('Core/tests/test_hub.py', [h['path'] for h in hits])


class SearchAllCodeSourceTest(unittest.TestCase):
    """统一检索里的 code 源：source 认得 code，命中带 ref 与行号。"""

    def test_code_in_sources_and_aliases(self):
        from guard import search_all
        self.assertIn('code', search_all.SOURCES)
        self.assertEqual(search_all.parse_sources('code'), ('code',))
        self.assertEqual(search_all.parse_sources('源码'), ('code',))
        self.assertEqual(search_all.parse_sources('src'), ('code',))

    def test_code_hits_carry_line_numbers(self):
        from guard import search_all
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            (base / 'Core').mkdir()
            (base / 'Core' / 'hub.py').write_text(
                'def unique_probe_name():\n    pass\n', encoding='utf-8')
            code_index.clear_cache()
            with mock.patch.object(config, 'AI_ROOT', base):
                got = search_all.search('unique_probe_name', sources='code')
            code_index.clear_cache()
        self.assertEqual(got['searched'], ['code'])
        hit = got['groups'][0]['hits'][0]
        self.assertEqual(hit['source'], 'code')
        self.assertEqual(hit['subtitle'], '行 1')
        self.assertIn('1: def unique_probe_name', hit['body'])
        self.assertIn('Core/hub.py', hit['ref'])


if __name__ == '__main__':
    unittest.main()
