"""memory 模块测试：临时目录做记忆根，验证索引/检索/取文/persona 与路径安全。"""
import pathlib
import tempfile
import unittest

from unified_daemon import memory


class MemoryTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        (self.root / 'MEMORY.md').write_text(
            '# 记忆索引\n\n- [股票方法论](liehuo-methodology.md) — 箱体低买高卖核心思路\n'
            '- [工程纪律](eng-discipline.md) — 只改相关内容\n', encoding='utf-8')
        (self.root / 'liehuo-methodology.md').write_text(
            '---\nname: liehuo-methodology\ndescription: 股票操作核心思路与理念：箱体低买高卖\ntype: reference\nscope: global\nupdated: 2026-09-05\n---\n\n'
            '# 箱体低买高卖\n\n只有约 30% 的区域值得做。箱体中下方买入、中上方卖出，股数只减不增。\n', encoding='utf-8')
        (self.root / 'eng-discipline.md').write_text(
            '---\nname: eng-discipline\ndescription: 工程纪律蒸馏\n---\n\n只改与当前任务直接相关的内容。\n', encoding='utf-8')
        persona = self.root / 'persona'
        persona.mkdir()
        (persona / '原则.md').write_text(
            '---\nname: 原则\n---\n\n决策先看记录：先容器后内容。\n', encoding='utf-8')

    def tearDown(self):
        self._tmp.cleanup()

    def test_index_lists_all_docs(self):
        payload = memory.index_docs(self.root)
        self.assertEqual(payload['count'], 4)
        files = {d['file'] for d in payload['docs']}
        self.assertIn('MEMORY.md', files)
        self.assertIn('persona/原则.md', files)

    def test_search_finds_methodology(self):
        payload = memory.search_docs('股票 核心思路', root=self.root)
        self.assertGreater(payload['count'], 0)
        self.assertEqual(payload['hits'][0]['file'], 'liehuo-methodology.md')
        self.assertIn('箱体', payload['hits'][0]['snippet'])
        self.assertGreater(payload['hits'][0]['score'], 0)

    def test_search_title_beats_body(self):
        payload = memory.search_docs('工程纪律', root=self.root)
        self.assertEqual(payload['hits'][0]['file'], 'eng-discipline.md')

    def test_search_empty_query_rejected(self):
        with self.assertRaises(ValueError):
            memory.search_docs('   ', root=self.root)

    def test_doc_read_and_tail(self):
        payload = memory.read_doc('liehuo-methodology.md', root=self.root)
        self.assertIn('股数只减不增', payload['content'])
        self.assertEqual(payload['name'], 'liehuo-methodology')
        tail = memory.read_doc('liehuo-methodology.md', tail=1, root=self.root)
        self.assertTrue(tail['truncated'])
        self.assertEqual(len(tail['content'].splitlines()), 1)

    def test_doc_path_traversal_rejected(self):
        for bad in ('../outside.md', '/etc/passwd.md', 'a/../../b.md', 'no-such.md', 'file.txt'):
            with self.assertRaises((ValueError, FileNotFoundError)):
                memory.read_doc(bad, root=self.root)

    def test_persona_reads_all(self):
        payload = memory.persona_docs(root=self.root)
        self.assertEqual(payload['count'], 1)
        self.assertEqual(payload['files'][0]['file'], 'persona/原则.md')
        self.assertIn('先容器后内容', payload['files'][0]['content'])

    def test_dispatch_kinds(self):
        op, payload, _ = memory.dispatch({'kind': ['index']})
        self.assertEqual(op, 'memory.index')
        op, payload, _ = memory.dispatch({'kind': ['search'], 'q': ['箱体'], 'limit': ['1']})
        self.assertEqual(op, 'memory.search')
        self.assertEqual(payload['count'], 1)
        op, payload, _ = memory.dispatch({'kind': ['doc'], 'file': ['eng-discipline.md']}, self.root)
        self.assertEqual(op, 'memory.doc')
        op, payload, _ = memory.dispatch({})
        self.assertEqual(op, 'memory.index')
        with self.assertRaises(ValueError):
            memory.dispatch({'kind': ['search']})
        with self.assertRaises(ValueError):
            memory.dispatch({'kind': ['bogus']})

class DupcheckChannelTest(unittest.TestCase):
    """dupcheck 的 index-line 通道回归：指针行曾被按字符迭代成死代码（2026-09-14 审计）。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        (self.root / 'MEMORY.md').write_text(
            '# 记忆索引\n\n- [Alpha](alpha.md) — 短描述\n'
            '- [Beta](beta.md) — 这条指针行足够长以便索引通道的规范化比对能够命中它\n',
            encoding='utf-8')
        (self.root / 'alpha.md').write_text(
            '---\nname: alpha\ndescription: 甲\n---\n\n正文与查重候选无关。\n', encoding='utf-8')
        (self.root / 'beta.md').write_text(
            '---\nname: beta\ndescription: 乙\n---\n\n正文同样与候选无关。\n', encoding='utf-8')

    def tearDown(self):
        self._tmp.cleanup()

    def test_index_line_channel_fires(self):
        payload = memory.dupcheck(
            {'facts': ['这条指针行足够长以便索引通道的规范化比对能够命中它']}, root=self.root)
        items = payload['items'][0]
        hits = [s for m in items['matches'] for s in m['signals']]
        self.assertTrue(any(s.startswith('index-line@') for s in hits),
                        f'index-line 通道未命中：{hits}')


if __name__ == '__main__':
    unittest.main()
