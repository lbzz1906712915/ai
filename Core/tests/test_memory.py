"""memory 模块测试：临时目录做记忆根，验证索引/检索/取文/persona 与路径安全。"""
import pathlib
import tempfile
import unittest

from guard import memory


class MemoryTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        (self.root / 'README.md').write_text(
            '# 记忆索引\n\n- [股票方法论](liehuo-methodology.md) — 箱体低买高卖核心思路\n'
            '- [工程纪律](eng-discipline.md) — 只改相关内容\n', encoding='utf-8')
        (self.root / 'liehuo-methodology.md').write_text(
            '---\nname: liehuo-methodology\ndescription: 股票操作核心思路与理念：箱体低买高卖\ntype: reference\nscope: global\nupdated: 2026-09-05\n---\n\n'
            '# 箱体低买高卖\n\n只有约 30% 的区域值得做。箱体中下方买入、中上方卖出，股数只减不增。\n', encoding='utf-8')
        (self.root / 'eng-discipline.md').write_text(
            '---\nname: eng-discipline\ndescription: 工程纪律蒸馏\n---\n\n只改与当前任务直接相关的内容。\n', encoding='utf-8')

    def tearDown(self):
        self._tmp.cleanup()

    def test_index_lists_all_docs(self):
        payload = memory.index_docs(self.root)
        self.assertEqual(payload['count'], 3)
        files = {d['file'] for d in payload['docs']}
        self.assertIn('README.md', files)
        self.assertIn('eng-discipline.md', files)

    def test_index_groups_follow_readme_sections(self):
        # 大分类只认 README.md 的 ## 分组：登记簿是唯一真相源，未登记的文件归空分类
        (self.root / 'README.md').write_text(
            '# 记忆索引\n\n## 执行纪律\n\n- [工程纪律](eng-discipline.md) — 只改相关内容\n\n'
            '## 投资决策\n\n- [股票方法论](liehuo-methodology.md) — 箱体低买高卖核心思路\n',
            encoding='utf-8')
        payload = memory.index_docs(self.root)
        self.assertEqual(payload['groups'], ['执行纪律', '投资决策'])
        by_file = {d['file']: d['group'] for d in payload['docs']}
        self.assertEqual(by_file['eng-discipline.md'], '执行纪律')
        self.assertEqual(by_file['liehuo-methodology.md'], '投资决策')
        self.assertEqual(by_file['README.md'], '')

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
        with self.assertRaises(ValueError):
            memory.dispatch({'kind': ['persona']})

class DupcheckChannelTest(unittest.TestCase):
    """dupcheck 的 index-line 通道回归：指针行曾被按字符迭代成死代码（2026-09-14 审计）。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        (self.root / 'README.md').write_text(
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


class MemoryWriteTest(unittest.TestCase):
    """写入唯一入口：frontmatter 由字段拼、README 自动登记、写完自校验、失败回滚。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        (self.root / 'README.md').write_text(
            '# 记忆索引\n\n## 通用执行纪律\n- [alpha](alpha.md) — 甲\n\n## 其他\n- [beta](beta.md) — 乙\n',
            encoding='utf-8')
        (self.root / 'alpha.md').write_text(
            '---\nname: alpha\ndescription: 甲\ntype: reference\ncreated: 2026-01-02\nupdated: 2026-01-02\n---\n\n旧正文。\n',
            encoding='utf-8')

    def tearDown(self):
        self._tmp.cleanup()

    def test_create_writes_frontmatter_and_registers(self):
        payload = memory.write({'file': 'gamma.md', 'description': '丙的摘要',
                                'body': '丙的正文。', 'type': 'note'}, root=self.root)
        self.assertTrue(payload['ok'])
        text = (self.root / 'gamma.md').read_text(encoding='utf-8')
        self.assertTrue(text.startswith('---\nname: gamma\ndescription: 丙的摘要\n'))
        self.assertIn(f'updated: {memory._today()}', text)
        self.assertIn('](gamma.md)', (self.root / 'README.md').read_text(encoding='utf-8'))
        self.assertTrue(payload['readmeRegistered'])

    def test_update_keeps_created(self):
        memory.write({'file': 'alpha.md', 'description': '甲改', 'body': '新正文。'}, root=self.root)
        meta, body = memory._parse_frontmatter((self.root / 'alpha.md').read_text(encoding='utf-8'))
        self.assertEqual(meta['created'], '2026-01-02')
        self.assertEqual(meta['updated'], memory._today())
        self.assertIn('新正文', body)
        self.assertNotIn('旧正文', body)

    def test_append_keeps_old_body(self):
        memory.write({'file': 'alpha.md', 'description': '甲', 'body': '追加一行。', 'mode': 'append'}, root=self.root)
        _, body = memory._parse_frontmatter((self.root / 'alpha.md').read_text(encoding='utf-8'))
        self.assertIn('旧正文', body)
        self.assertIn('追加一行', body)
        self.assertLess(body.index('旧正文'), body.index('追加一行'))

    def test_section_inserted_into_group(self):
        memory.write({'file': 'gamma.md', 'description': '丙', 'body': '正文', 'section': '其他'}, root=self.root)
        lines = (self.root / 'README.md').read_text(encoding='utf-8').splitlines()
        self.assertEqual(lines.index('- [gamma](gamma.md) — 丙'), lines.index('- [beta](beta.md) — 乙') + 1)

    def test_why_how_required_for_feedback(self):
        with self.assertRaises(ValueError):
            memory.write({'file': 'fb.md', 'description': '反馈', 'body': '没有 Why。', 'type': 'feedback'},
                         root=self.root)
        self.assertFalse((self.root / 'fb.md').exists())

    def test_bad_paths_rejected(self):
        for bad in ('../x.md', '/etc/x.md', 'README.md', 'x.txt', 'a/../../b.md'):
            with self.assertRaises(ValueError):
                memory.write({'file': bad, 'description': 'x', 'body': '正文'}, root=self.root)

    def test_rollback_when_verify_fails(self):
        # section 不存在 -> README 登记失败，文件不得落盘（先写后回滚也不留残件）
        with self.assertRaises(ValueError):
            memory.write({'file': 'gamma.md', 'description': '丙', 'body': '正文', 'section': '不存在的分组'},
                         root=self.root)
        self.assertFalse((self.root / 'gamma.md').exists())
        self.assertNotIn('gamma.md', (self.root / 'README.md').read_text(encoding='utf-8'))

    def test_meta_mode_only_touches_frontmatter(self):
        # 补 aliases 不该要求把整篇正文重新粘一遍：正文必须原样保留
        before = (self.root / 'alpha.md').read_text(encoding='utf-8')
        memory.write({'file': 'alpha.md', 'description': '甲', 'aliases': '别名甲, 甲代号',
                      'mode': 'meta'}, root=self.root)
        after = (self.root / 'alpha.md').read_text(encoding='utf-8')
        meta, body = memory._parse_frontmatter(after)
        self.assertEqual(body.strip(), '旧正文。')
        self.assertEqual(memory.parse_aliases(meta['aliases']), ['别名甲', '甲代号'])
        self.assertEqual(before.split('\n---', 1)[1], after.split('\n---', 1)[1])

    def test_meta_mode_requires_existing_file(self):
        with self.assertRaises(ValueError):
            memory.write({'file': 'nope.md', 'description': 'x', 'mode': 'meta'}, root=self.root)

    def test_alias_limits_enforced(self):
        with self.assertRaises(ValueError):
            memory.write({'file': 'alpha.md', 'description': '甲', 'aliases': ','.join(f'a{i}' for i in range(13)),
                          'mode': 'meta'}, root=self.root)
        with self.assertRaises(ValueError):
            memory.write({'file': 'alpha.md', 'description': '甲', 'aliases': 'x' * 31,
                          'mode': 'meta'}, root=self.root)

    def test_meta_mode_keeps_existing_aliases_when_omitted(self):
        memory.write({'file': 'alpha.md', 'description': '甲', 'aliases': '甲别名', 'mode': 'meta'}, root=self.root)
        memory.write({'file': 'alpha.md', 'description': '甲改（摘要更新）', 'mode': 'meta'}, root=self.root)
        meta, _ = memory._parse_frontmatter((self.root / 'alpha.md').read_text(encoding='utf-8'))
        self.assertEqual(meta['description'], '甲改（摘要更新）')
        self.assertEqual(memory.parse_aliases(meta['aliases']), ['甲别名'])


class MemoryAliasSearchTest(unittest.TestCase):
    """别名通道：用户换种说法（口语别称、代号）也要能命中，且权重压在正式名之下。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        (self.root / 'README.md').write_text(
            '# 记忆索引\n\n- [恒力石化量能特性](hengli-volume.md) — 缩量极致\n'
            '- [别的条目](other.md) — 无关摘要\n', encoding='utf-8')
        (self.root / 'hengli-volume.md').write_text(
            '---\nname: 恒力石化量能特性\ndescription: 缩量极致即底部区\naliases: 恒力, 600346, 情绪盘\n'
            'type: reference\n---\n\n放量区贴箱上沿改用箱体开关。\n', encoding='utf-8')
        (self.root / 'other.md').write_text(
            f'---\nname: 别的条目\ndescription: 无关摘要\ntype: note\n'
            f'updated: {memory._today()}\n---\n\n正文随便写点什么。\n',
            encoding='utf-8')

    def tearDown(self):
        self._tmp.cleanup()

    def test_alias_query_hits(self):
        payload = memory.search_docs('恒力', root=self.root)
        self.assertEqual(payload['hits'][0]['file'], 'hengli-volume.md')
        self.assertEqual(payload['hits'][0]['aliases'], ['恒力', '600346', '情绪盘'])

    def test_alias_ranks_below_name(self):
        name_score = memory.search_docs('恒力石化量能特性', root=self.root)['hits'][0]['score']
        alias_score = memory.search_docs('情绪盘', root=self.root)['hits'][0]['score']
        self.assertGreater(name_score, alias_score)

    def test_index_exposes_aliases(self):
        docs = {d['file']: d for d in memory.index_docs(self.root)['docs']}
        self.assertEqual(docs['hengli-volume.md']['aliases'], ['恒力', '600346', '情绪盘'])
        self.assertNotIn('aliases', docs['other.md'])

    def test_verify_hints_missing_aliases(self):
        result = memory.verify({'files': ['other.md', 'hengli-volume.md']}, root=self.root)
        by_file = {item['file']: item for item in result['items']}
        self.assertTrue(by_file['other.md']['ok'])
        self.assertTrue(by_file['other.md']['hints'])
        self.assertNotIn('hints', by_file['hengli-volume.md'])


if __name__ == '__main__':
    unittest.main()
