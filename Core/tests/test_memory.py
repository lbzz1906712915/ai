"""memory 模块测试：临时目录做记忆根，验证索引/检索/取文/persona 与路径安全。"""
import datetime
import json
import pathlib
import tempfile
import unittest
from unittest import mock

from guard import claims, memory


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
        self.assertEqual(payload['count'], 2)
        files = {d['file'] for d in payload['docs']}
        self.assertNotIn('README.md', files, '登记簿不是记忆本体')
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

class DupcheckTest(unittest.TestCase):
    """写入前查重的硬判据：实质重复拦下，弱信号（撞词、撞名）不拦。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        (self.root / 'README.md').write_text(
            '# 记忆索引\n\n- [Alpha](alpha.md) — 短描述\n'
            '- [Beta](beta.md) — 这条指针行足够长以便索引通道的规范化比对能够命中它\n',
            encoding='utf-8')
        (self.root / 'alpha.md').write_text(
            '---\nname: alpha\ndescription: 甲\n---\n\n'
            '守护重启后必须先等 serve 就绪再抓端口，实测 15 秒内没起来就标记失败。\n', encoding='utf-8')
        (self.root / 'beta.md').write_text(
            '---\nname: beta\ndescription: 乙\n---\n\n正文同样与候选无关。\n', encoding='utf-8')

    def tearDown(self):
        self._tmp.cleanup()

    def test_verbatim_line_is_caught(self):
        body = '守护重启后必须先等 serve 就绪再抓端口，实测 15 秒内没起来就标记失败。'
        hits = memory._hard_duplicates(body, '甲', self.root, exclude='beta.md')
        self.assertEqual([h['file'] for h in hits], ['alpha.md'])
        self.assertIn('逐字同段', hits[0]['evidence'][0])

    def test_only_shared_keywords_are_not_duplicates(self):
        """撞词不拦：『大秦铁路』『决策』这类词全库共用，拿它当禁令会让写入永远报错。"""
        body = '决策日志要按日期分文件，一次只写一条结论，别铺开成过程。'
        self.assertEqual(memory._hard_duplicates(body, '决策日志', self.root, exclude='beta.md'), [])

    def test_name_collision_alone_is_not_duplicate(self):
        self.assertEqual(memory._hard_duplicates('另一条完全不相干的事实描述。', 'alpha', self.root), [])

    def test_self_is_excluded(self):
        body = (self.root / 'alpha.md').read_text(encoding='utf-8').split('---\n\n', 1)[1]
        self.assertEqual(memory._hard_duplicates(body, '甲', self.root, exclude='alpha.md'), [])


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

    def test_write_blocks_duplicates_of_existing_files(self):
        """写入自带查重：库里已有同文就拦下（MEMORY_DUPLICATE），指出去改原文件。"""
        body = '用户要求把长期记忆整理成一句话一条，别再按关键字铺开成解释或考据过程。'
        memory.write({'file': 'first.md', 'description': '记忆一句话原则', 'body': body}, root=self.root)
        with self.assertRaises(memory.DuplicateMemory) as caught:
            memory.write({'file': 'second.md', 'description': '记忆一句话原则', 'body': body},
                         root=self.root)
        files = [item['file'] for item in caught.exception.duplicates]
        self.assertIn('first.md', files)
        self.assertNotIn('second.md', files, '自己这一篇不该算重复')
        self.assertFalse((self.root / 'second.md').exists(), '被拦下就不得落盘')

    def test_allow_duplicate_escapes(self):
        """确属不同主题却撞了措辞：显式 allowDuplicate=true 才放行，且指自己不算重复。"""
        body = '用户要求把长期记忆整理成一句话一条，别再按关键字铺开成解释或考据过程。'
        memory.write({'file': 'first.md', 'description': '记忆一句话原则', 'body': body}, root=self.root)
        payload = memory.write({'file': 'second.md', 'description': '记忆一句话原则', 'body': body,
                                'allowDuplicate': True}, root=self.root)
        self.assertTrue(payload['ok'])
        self.assertTrue((self.root / 'second.md').is_file())

    def test_section_inserted_into_group(self):
        memory.write({'file': 'gamma.md', 'description': '丙', 'body': '正文', 'section': '其他'}, root=self.root)
        lines = (self.root / 'README.md').read_text(encoding='utf-8').splitlines()
        self.assertEqual(lines.index('- [gamma](gamma.md) — 丙'), lines.index('- [beta](beta.md) — 乙') + 1)

    def test_unsectioned_write_lands_in_misc_group(self):
        """没给 section 就落文末「未分组」：不能硬塞进最后一个分组。"""
        memory.write({'file': 'gamma.md', 'description': '丙', 'body': '正文'}, root=self.root)
        text = (self.root / 'README.md').read_text(encoding='utf-8')
        self.assertIn('## 未分组', text)
        self.assertGreater(text.index('## 未分组'), text.index('## 其他'))
        self.assertIn('- [gamma](gamma.md) — 丙', text)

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

    def test_fat_claim_rejected(self):
        """用户只给几个关键字，落笔铺成几千字：一律退回，别让记忆长成检索墙。"""
        long_body = '## 一个关键字\n' + '铺开的解释。' * 200
        with self.assertRaises(ValueError) as ctx:
            memory.write({'file': 'fat.md', 'description': '胖条目', 'body': long_body}, root=self.root)
        self.assertIn('一句话', str(ctx.exception))
        self.assertFalse((self.root / 'fat.md').exists())

    def test_short_claims_pass(self):
        body = '## 结论一\n用户要结论，不要过程。\n\n## 结论二\n开发经验不进记忆。'
        self.assertTrue(memory.write({'file': 'thin.md', 'description': '两句结论', 'body': body},
                                     root=self.root)['ok'])

    def test_lenient_skips_claim_gate_for_merge(self):
        """合并存量长条目时不能因为字数把整簇卡死：lenient 只给合并/迁移用。"""
        body = '## 长原文\n' + '历史原文。' * 300
        self.assertTrue(memory.write({'file': 'merged.md', 'description': '合并件', 'body': body,
                                      'lenient': True}, root=self.root)['ok'])

    def test_long_description_rejected(self):
        with self.assertRaises(ValueError) as ctx:
            memory.write({'file': 'verbose.md', 'description': '说' * 81, 'body': '正文'}, root=self.root)
        self.assertIn('description', str(ctx.exception))

    def test_fat_claims_lists_oversized(self):
        body = '## 短\n一句。\n\n## 长\n' + '铺开。' * 300
        fat = memory.fat_claims(body, limit=100)
        self.assertEqual(len(fat), 1)
        self.assertTrue(fat[0][0].startswith('长'))
        self.assertGreater(fat[0][1], 100)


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


class MemoryAuditTest(unittest.TestCase):
    """全库审计只读：聚类、超长、过期、未登记、断链，且不得改动任何文件。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        (self.root / 'README.md').write_text(
            '# 记忆索引\n\n## 执行纪律\n- [alpha](alpha.md) — 甲\n- [beta](beta.md) — 乙\n',
            encoding='utf-8')
        shared = '守护定时任务每天凌晨把会话提炼成长期记忆写入记忆库并按台账删除会话，' \
                 '这条链路只做机械动作判断题交给模型，出错时保留原文等下一班。'
        (self.root / 'alpha.md').write_text(
            '---\nname: alpha\ndescription: 提炼链路甲\ntype: reference\n'
            f'updated: {memory._today()}\n---\n\n**链路**\n\n{shared}\n', encoding='utf-8')
        (self.root / 'beta.md').write_text(
            '---\nname: beta\ndescription: 提炼链路乙\ntype: reference\n'
            f'updated: {memory._today()}\n---\n\n**链路**\n\n{shared}补充一句。\n', encoding='utf-8')
        (self.root / 'gamma.md').write_text(
            '---\nname: gamma\ndescription: 过期且超长\ntype: reference\nupdated: 2020-01-01\n---\n\n'
            + '这是一段没有任何重复的长文。' * 120 + '\n', encoding='utf-8')
        (self.root / 'old.md').write_text(
            '---\nname: old\ndescription: 已失效\ntype: reference\n'
            'related: missing.md\nupdated: 2020-01-01\n---\n\n旧结论。\n', encoding='utf-8')

    def tearDown(self):
        self._tmp.cleanup()

    def test_clusters_near_duplicates(self):
        payload = memory.audit(root=self.root)
        clusters = {tuple(c['files']): c for c in payload['clusters']}
        self.assertIn(('alpha.md', 'beta.md'), clusters)
        self.assertEqual(clusters[('alpha.md', 'beta.md')]['action'], 'merge')
        self.assertTrue(clusters[('alpha.md', 'beta.md')]['shared'])

    def test_flags_oversized_stale_unregistered(self):
        payload = memory.audit(root=self.root)
        self.assertIn('gamma.md', [d['file'] for d in payload['oversized']])
        self.assertIn('gamma.md', [d['file'] for d in payload['stale']])
        self.assertIn('gamma.md', payload['unregistered'])
        self.assertGreater(payload['counts']['stale'], 0)

    def test_flags_broken_link(self):
        payload = memory.audit(root=self.root)
        self.assertNotIn('disputed', payload)
        self.assertIn({'file': 'old.md', 'target': 'missing.md'}, payload['brokenLinks'])

    def test_audit_is_read_only(self):
        before = {p.name: (p.stat().st_mtime_ns, p.read_bytes())
                  for p in self.root.glob('*.md')}
        memory.audit(root=self.root)
        after = {p.name: (p.stat().st_mtime_ns, p.read_bytes())
                 for p in self.root.glob('*.md')}
        self.assertEqual(before, after)

    def test_health_score_in_range(self):
        payload = memory.audit(root=self.root)
        self.assertGreaterEqual(payload['health']['score'], 0)
        self.assertLessEqual(payload['health']['score'], 100)


class MemoryRetireTest(unittest.TestCase):
    """弃用即删：mode=retire 删正文、README 留一行墓碑、摘检索标签；无状态、无墓碑正文。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        (self.root / 'README.md').write_text('# 记忆索引\n\n- [a](a.md) — 甲\n', encoding='utf-8')
        (self.root / 'a.md').write_text(
            '---\nname: a\ndescription: 甲\ntype: reference\ncreated: 2026-01-01\n'
            'updated: 2026-01-01\n---\n\n正文。\n',
            encoding='utf-8')

    def tearDown(self):
        self._tmp.cleanup()

    def test_retire_deletes_body_keeps_one_tombstone(self):
        out = memory.write({'file': 'a.md', 'mode': 'retire'}, root=self.root)
        self.assertTrue(out['ok'], out)
        self.assertFalse((self.root / 'a.md').exists(), '正文应删掉')
        readme = (self.root / 'README.md').read_text(encoding='utf-8')
        self.assertNotIn('(a.md)', readme, '登记行要摘掉')
        self.assertIn('a（已删，勿重建）', readme)
        self.assertIn('## 已退役', readme)
        # 已删的文件再审一次直接报「不存在」：弃用不留状态，重跑不产生第二行墓碑
        with self.assertRaises(ValueError):
            memory.write({'file': 'a.md', 'mode': 'retire'}, root=self.root)
        self.assertEqual(
            (self.root / 'README.md').read_text(encoding='utf-8').count('a（已删，勿重建）'), 1)

    def test_write_adds_claim_headers(self):
        """写入即切块：新记忆不能是「整篇搬运」，否则主张检索第二天就不准。"""
        memory.write({'file': 'gamma.md', 'description': '丙',
                      'body': '## 事实\n丙的第一条。\n\n## 判断\n- 丙的第二条。', 'type': 'note'},
                     root=self.root)
        _, body = memory._parse_frontmatter((self.root / 'gamma.md').read_text(encoding='utf-8'))
        blocks = claims.parse_blocks(body)
        self.assertEqual(len(blocks), 2)
        self.assertTrue(all(b['kind'] in claims.KINDS for b in blocks))
        self.assertEqual(claims.coverage(self.root)['claims'], 2)

    def test_append_annotates_old_plain_body_and_keeps_type(self):
        memory.write({'file': 'a.md', 'description': '甲', 'body': '追加一条。', 'mode': 'append'},
                     root=self.root)
        meta, body = memory._parse_frontmatter((self.root / 'a.md').read_text(encoding='utf-8'))
        self.assertEqual(meta['type'], 'reference', 'append 不该把 type 冲回 note')
        self.assertEqual(len(claims.parse_blocks(body)), 2, '旧正文与追加段都要有机器头')

    def test_plain_write_keeps_frontmatter_shape(self):
        # 没给可选字段就不写；生命周期字段已整体退役，任何写入都不该再冒出这些键
        memory.write({'file': 'a.md', 'description': '甲改', 'body': '新正文。',
                      'status': 'superseded', 'confidence': 0.5},
                     root=self.root)
        text = (self.root / 'a.md').read_text(encoding='utf-8')
        for key in ('status:', 'confidence:', 'superseded_by:', 'last_hit:', 'related:', 'pinned:'):
            self.assertNotIn(key, text)


class MemoryTierTest(unittest.TestCase):
    """分层取数（2026-11-20 用户定）：L1 路由句 / L2 摘要 / L3 按段取。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        (self.root / 'README.md').write_text(
            '# 记忆索引\n\n## 执行纪律\n- [工程纪律](eng-discipline.md)\n'
            '\n## 投资决策\n- [股票方法论](liehuo-methodology.md)\n', encoding='utf-8')
        (self.root / 'eng-discipline.md').write_text(
            '---\nname: eng-discipline\ndescription: 工程纪律蒸馏——只改相关内容\n---\n\n'
            '# 工程纪律\n\n## 改动范围\n\n只改与任务直接相关的代码。\n\n'
            '## 提交流程\n\n先跑单测再提交。\n', encoding='utf-8')
        (self.root / 'liehuo-methodology.md').write_text(
            '---\nname: liehuo-methodology\ndescription: 股票操作核心思路与理念：箱体低买高卖\n---\n\n'
            '# 箱体低买高卖\n\n只有约 30% 的区域值得做。\n', encoding='utf-8')

    def tearDown(self):
        self._tmp.cleanup()

    def test_index_lean_只回路由句与分组计数(self):
        payload = memory.index_docs(self.root, lean=True)
        self.assertIn('counts', payload)
        self.assertEqual(payload['counts'].get('执行纪律'), 1)
        doc = next(d for d in payload['docs'] if d['file'] == 'eng-discipline.md')
        self.assertEqual(doc['route'], '工程纪律蒸馏')
        self.assertNotIn('description', doc)
        self.assertNotIn('bytes', doc)
        self.assertLess(len(json.dumps(payload, ensure_ascii=False)), 2048)

    def test_index_lean_可按分组收窄(self):
        payload = memory.index_docs(self.root, group='投资决策', lean=True)
        self.assertEqual([d['file'] for d in payload['docs']], ['liehuo-methodology.md'])

    def test_index_默认档仍是完整元数据(self):
        payload = memory.index_docs(self.root)
        doc = next(d for d in payload['docs'] if d['file'] == 'eng-discipline.md')
        self.assertIn('description', doc)
        self.assertIn('bytes', doc)

    def test_index_lean_计数与目录一致(self):
        payload = memory.index_docs(self.root, lean=True)
        self.assertEqual(payload['total'], len(payload['docs']))
        self.assertEqual(sum(payload['counts'].values()), payload['total'])

    def test_search_lean_只回摘要与_ref(self):
        payload = memory.search_docs('工程纪律', 1, self.root, lean=True)
        hit = payload['hits'][0]
        self.assertEqual(hit['file'], 'eng-discipline.md')
        self.assertIn('snippet', hit)
        self.assertIn('ref', hit)
        self.assertNotIn('description', hit)

    def test_doc_lean_默认首段加标题树(self):
        payload = memory.read_doc('eng-discipline.md', root=self.root, lean=True)
        # 第一条标题（H1 书名）会把全篇包进来：精简档从第一条子标题起给
        self.assertEqual(payload['section'], '改动范围')
        self.assertIn('outline', payload)
        self.assertIn('只改与任务直接相关的代码', payload['content'])
        self.assertNotIn('先跑单测', payload['content'])

    def test_doc_按段或按行取(self):
        seg = memory.read_doc('eng-discipline.md', root=self.root, section='提交流程')
        self.assertIn('先跑单测', seg['content'])
        self.assertEqual(seg['line'], 9)
        rows = memory.read_doc('eng-discipline.md', root=self.root, lines=(5, 7))
        self.assertIn('改动范围', rows['content'])
        self.assertNotIn('先跑单测', rows['content'])

    def test_doc_取不到段时列出可选(self):
        with self.assertRaises(ValueError) as ctx:
            memory.read_doc('eng-discipline.md', root=self.root, section='不存在')
        self.assertIn('可选', str(ctx.exception))

    def test_dispatch_只给_q_就走检索(self):
        op, payload, _ = memory.dispatch({'q': ['箱体']}, self.root)
        self.assertEqual(op, 'memory.search')
        self.assertEqual(payload['hits'][0]['file'], 'liehuo-methodology.md')


class LayerAndCapacityTest(unittest.TestCase):
    """分层、容量闸与真实命中记录（2026-12-08）：治记忆膨胀的机械刹车。

    背景：只收一层「激活记忆」时，三周写了 93 篇，库只增不减。
    分三层（core/active/archive）+ active 硬上限 + 按真实命中点名退役候选。
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        (self.root / 'README.md').write_text('# 记忆索引\n', encoding='utf-8')

    def _write(self, name, body='一句话结论。', **extra):
        payload = {'file': name, 'name': name[:-3], 'description': '什么时候该看这条',
                   'type': 'note', 'body': body}
        payload.update(extra)
        return memory.write(payload, root=self.root)

    def test_default_layer_active_and_pinned_core(self):
        self._write('a.md')
        self._write('b.md', pinned='true')
        layers = {d['file']: d['layer'] for d in memory._index(self.root) if d['file'] != 'README.md'}
        self.assertEqual(layers['a.md'], 'active')
        self.assertEqual(layers['b.md'], 'core')

    def test_bad_layer_rejected(self):
        with self.assertRaises(ValueError):
            self._write('a.md', layer='warm')

    def test_archive_leaves_search_but_stays_readable(self):
        self._write('live.md', body='恒力石化估值口径一句话。')
        self._write('old.md', body='恒力石化估值口径旧流水。', layer='archive')
        files = [h['file'] for h in memory.search_docs('恒力石化 估值', root=self.root)['hits']]
        self.assertIn('live.md', files)
        self.assertNotIn('old.md', files)
        self.assertIn('旧流水', memory.read_doc('old.md', root=self.root)['content'])

    def test_capacity_gate_blocks_new_doc_but_not_edits_or_archive(self):
        with mock.patch.object(memory, 'ACTIVE_MAX_DOCS', 2):
            self._write('a.md')
            self._write('b.md')
            with self.assertRaises(memory.MemoryFull) as ctx:
                self._write('c.md')
            self.assertIn('已到上限', str(ctx.exception))
            self.assertFalse((self.root / 'c.md').exists())
            self._write('a.md', body='换一句结论。')          # 改已有篇不算净增
            self._write('d.md', layer='archive')              # 归档层不占额度

    def test_usage_recorded_on_search_and_read(self):
        self._write('a.md', body='恒力石化估值口径。')
        memory.search_docs('恒力石化', root=self.root)
        self.assertEqual(memory.usage_map(self.root).get('a.md'), memory._today())

    def test_audit_reports_capacity_and_archive_candidates(self):
        self._write('a.md', body='旧口径一句话。')
        old = (datetime.date.today() - datetime.timedelta(days=200)).isoformat()
        path = self.root / 'a.md'
        path.write_text(path.read_text(encoding='utf-8')
                        .replace(f'updated: {memory._today()}', f'updated: {old}'), encoding='utf-8')
        report = memory.audit({}, root=self.root)
        self.assertEqual(report['capacity']['docs'], 1)
        self.assertEqual(report['capacity']['maxDocs'], memory.ACTIVE_MAX_DOCS)
        self.assertIn('a.md', [c['file'] for c in report['autoArchiveCandidates']])
        self.assertNotIn('retireCandidates', report, '同一批篇不留两套口径')

    def test_core_brief_lists_only_core_and_writes_file(self):
        self._write('core.md', body='硬口径一句话。', layer='core')
        self._write('live.md', body='现行口径一句话。')
        brief = memory.core_brief(self.root)
        self.assertEqual(brief['files'], ['core.md'])
        self.assertIn('core.md', brief['text'])
        self.assertNotIn('live.md', brief['text'])
        self.assertIn('硬口径', pathlib.Path(brief['path']).read_text(encoding='utf-8'))
        # 写入 core 篇后注入块跟着刷新：插件读的是这份文件
        self._write('core2.md', body='第二条硬口径。', layer='core')
        self.assertIn('core2.md', pathlib.Path(brief['path']).read_text(encoding='utf-8'))

    def test_core_brief_drops_over_budget_rows_and_reports(self):
        with mock.patch.object(memory, 'CORE_BRIEF_CHARS', 150):
            for i in range(6):
                self._write(f'c{i}.md', body=f'第 {i} 条硬口径。', layer='core')
            brief = memory.core_brief(self.root)
        self.assertGreater(brief['dropped'], 0)
        self.assertIn('超预算', brief['text'])
        self.assertLessEqual(brief['chars'], 150 + 60)

    def test_dispatch_kind_core(self):
        self._write('core.md', body='硬口径一句话。', layer='core')
        op, payload, _ = memory.dispatch({'kind': ['core']}, self.root)
        self.assertEqual(op, 'memory.core')
        self.assertEqual(payload['files'], ['core.md'])

    def test_hidden_files_are_not_memories(self):
        (self.root / '.memory-core.md').write_text('# 注入块\n', encoding='utf-8')
        self._write('a.md')
        files = [d['file'] for d in memory._index(self.root)]
        self.assertNotIn('.memory-core.md', files)


if __name__ == '__main__':
    unittest.main()
