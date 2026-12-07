"""主张层（guard/claims.py）：切块解析、内容寻址 ID、主张级检索、边与断链、验证器。

主张层是记忆的新原子：文件降级为容器，一条主张＝一个可独立判断/失效的单位。
这些用例只碰临时目录，不读线上 knowledge/。
"""
import pathlib
import tempfile
import unittest
from unittest import mock

from guard import claims, memory

FM = ('---\nname: {name}\ndescription: {desc}\ntype: project\nscope: global\n'
      'aliases: {alias}\ncreated: 2026-10-01\nupdated: 2026-11-20\n---\n\n{body}\n')


def block(title, text, cid=None, kind='judgment', since='2026-10-01', links='-'):
    head = f'<!-- claim: id={cid or claims.claim_id(title)} kind={kind} since={since} links={links} -->'
    return f'{head}\n### {title}\n{text}\n'


class ClaimsBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        patcher = mock.patch.object(memory, 'ROOT', self.root)
        patcher.start()
        self.addCleanup(patcher.stop)

    def write(self, name, body, **kw):
        meta = {'name': name.split('.')[0], 'desc': 'x', 'alias': 'x'}
        meta.update(kw)
        (self.root / name).write_text(FM.format(body=body, **meta), encoding='utf-8')


class ParseTests(ClaimsBase):
    def test_id_is_content_addressed(self):
        self.assertEqual(claims.claim_id('缩量极致＝阶段底'), claims.claim_id('缩量极致 = 阶段底'))
        self.assertNotEqual(claims.claim_id('甲'), claims.claim_id('乙'))

    def test_parse_fields_and_text(self):
        body = block('甲主张', '正文一\n\n**Why:** 因为\n\n**How to apply:** 这样做',
                     kind='rule', since='2026-11-10', links='C-1,C-2')
        blocks = claims.parse_blocks(body)
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]['kind'], 'rule')
        self.assertEqual(blocks[0]['since'], '2026-11-10')
        self.assertEqual(blocks[0]['links'], ['C-1', 'C-2'])
        self.assertIn('**How to apply:**', blocks[0]['text'])

    def test_orphan_marker_ignored(self):
        """块头后面没跟标题＝迁移报废的残块，不能当成一条主张。"""
        body = '<!-- claim: id=C-x kind=fact since=2026-10-01 links=- -->\n没标题的散段'
        self.assertEqual(claims.parse_blocks(body), [])

    def test_block_stops_at_h2(self):
        body = block('甲', '甲正文') + '\n## 下一节\n乙正文\n'
        self.assertEqual(len(claims.parse_blocks(body)), 1)
        self.assertNotIn('乙正文', claims.parse_blocks(body)[0]['text'])

    def test_doc_without_claims_is_unmigrated(self):
        self.write('a.md', '纯搬运段落一。\n\n纯搬运段落二。')
        cov = claims.coverage(self.root)
        self.assertEqual(cov['migratedFiles'], 0)
        self.assertEqual(cov['unmigratedFiles'], ['a.md'])
        self.assertEqual(cov['claims'], 0)

    def test_coverage_counts_migrated_paragraphs(self):
        self.write('a.md', block('甲', '甲正文') + '\n' + block('乙', '乙正文'))
        cov = claims.coverage(self.root)
        self.assertEqual(cov['migratedFiles'], 1)
        self.assertEqual(cov['claims'], 2)
        self.assertEqual(cov['coveredParagraphs'], cov['paragraphs'])


class AnnotateTests(ClaimsBase):
    """写入路径与迁移脚本共用同一套切块：新记忆必须当场长出机器头。"""

    def test_annotate_splits_sections_and_paragraphs(self):
        body = '导语一句最重要的判断。\n\n### 小节甲\n甲正文。\n\n### 小节乙\n乙正文。'
        out = claims.annotate(body, since='2026-11-01')
        self.assertEqual(len(claims.parse_blocks(out)), 3)
        self.assertTrue(out.lstrip().startswith('<!-- claim:'))

    def test_annotate_keeps_every_original_line(self):
        body = ('格式：\n\n```markdown\n### D-001 · 模板\n- 理由：\n```\n\n'
                '### 真小节\n正文。\n\n**Why:** 因为要保住模板。')
        out = claims.annotate(body, since='2026-11-01')
        for line in body.splitlines():
            if line.strip():
                self.assertIn(line.strip(), out)

    def test_annotate_leaves_h1_as_document_title(self):
        out = claims.annotate('# 篇名\n\n正文。', since='2026-11-01')
        self.assertTrue(out.startswith('# 篇名'))
        self.assertEqual(out.count('<!-- claim:'), 1)

    def test_annotate_ignores_inline_claim_mention(self):
        """正文里讲格式时会内联写 `<!-- claim: … -->`，那不是已有主张头，不能因此跳过切块。"""
        body = '机器头长这样：`<!-- claim: id=C-abc kind=fact -->`。\n\n### 小节\n正文。'
        out = claims.annotate(body, since='2026-11-01')
        self.assertEqual(len(claims.parse_blocks(out)), 2)

    def test_annotate_is_idempotent(self):
        once = claims.annotate('正文甲。\n\n正文乙。', since='2026-11-01')
        self.assertEqual(claims.annotate(once), once)

    def test_annotate_dedupes_colliding_ids(self):
        same = block('同名', '正文甲') + block('同名', '正文乙')
        out = claims.annotate(same)
        parsed = claims.parse_blocks(out)
        self.assertEqual(len({b['id'] for b in parsed}), 2)


class SearchTests(ClaimsBase):
    def test_title_beats_body(self):
        """同一篇里两条都提到检索词，返回标题命中的那条（标题权重 3 高于正文）。"""
        self.write('a.md', block('隧道断开', '无关内容')
                   + block('别的事', '隧道断开这个词在正文里出现两次，隧道断开'))
        hits = claims.search('隧道断开', root=self.root)['hits']
        self.assertEqual(hits[0]['title'], '隧道断开')

    def test_one_claim_per_file(self):
        self.write('a.md', block('甲', '隧道断开') + block('乙', '隧道断开'))
        hits = claims.search('隧道断开', root=self.root)['hits']
        self.assertEqual([h['file'] for h in hits], ['a.md'])

    def test_hit_carries_provenance(self):
        self.write('a.md', block('甲', '内容'))
        hit = claims.search('甲', root=self.root)['hits'][0]
        for key in ('id', 'file', 'line', 'since', 'kind'):
            self.assertIn(key, hit)
        self.assertNotIn('status', hit, '生命周期状态已退役：不再回状态字段')

    def test_empty_query_rejected(self):
        with self.assertRaises(ValueError):
            claims.search('  ', root=self.root)

    def test_dispatch_kind_claims(self):
        self.write('a.md', block('隧道断开', '内容'))
        op, payload, warnings = memory.dispatch(
            {'kind': ['claims'], 'q': ['隧道断开']}, self.root)
        self.assertEqual(op, 'memory.claims')
        self.assertEqual(payload['hits'][0]['file'], 'a.md')
        self.assertEqual(warnings, [])

    def test_audit_reports_claim_coverage(self):
        self.write('a.md', block('甲', '内容') + block('乙', '内容'))
        out = memory.audit({}, root=self.root)
        self.assertEqual(out['claims']['claims'], 2)
        self.assertEqual(out['claims']['migratedFiles'], 1)


class LinkWriteTests(ClaimsBase):
    def test_set_links_rewrites_only_header(self):
        first = block('甲', '甲正文', cid='C-aaa')
        second = block('乙', '乙正文', cid='C-bbb')
        self.write('a.md', first + second)
        out = claims.set_links('a.md', {'C-aaa': ['C-bbb']}, root=self.root)
        self.assertEqual(out['added'], 1)
        text = (self.root / 'a.md').read_text(encoding='utf-8')
        self.assertIn('id=C-aaa kind=judgment since=2026-10-01 links=C-bbb', text)
        self.assertIn('甲正文', text)                 # 正文一字不动
        parsed = claims.parse_blocks(text)
        self.assertEqual(parsed[0]['links'], ['C-bbb'])

    def test_set_links_skips_missing_and_self(self):
        self.write('a.md', block('甲', '正文', cid='C-aaa'))
        out = claims.set_links('a.md', {'C-aaa': ['C-aaa'], 'C-zzz': ['C-aaa']}, root=self.root)
        self.assertEqual(out['added'], 0)
        self.assertEqual(out['missing'], ['C-zzz'])

    def test_set_links_is_idempotent(self):
        self.write('a.md', block('甲', '正文', cid='C-aaa'))
        claims.set_links('a.md', {'C-aaa': ['C-bbb']}, root=self.root)
        again = claims.set_links('a.md', {'C-aaa': ['C-bbb']}, root=self.root)
        self.assertEqual(again['added'], 0)


class GraphTests(ClaimsBase):
    def test_broken_link_reported(self):
        self.write('a.md', block('甲', '内容', cid='C-aaa', links='C-bbb'))
        g = claims.graph(self.root)
        self.assertEqual(g['edges'], 1)
        self.assertEqual(g['broken'][0]['to'], 'C-bbb')

    def test_mutual_link_not_broken_and_not_isolated(self):
        self.write('a.md', block('甲', '内容', cid='C-aaa', links='C-bbb')
                   + block('乙', '内容', cid='C-bbb', links='C-aaa'))
        g = claims.graph(self.root)
        self.assertEqual(g['broken'], [])
        self.assertEqual(g['isolatedCount'], 0)


class AdjacentLinkTests(ClaimsBase):
    """同篇相邻主张互连（2026-12-08）：跨篇信号一晚只连十几对，同篇相邻是白送的边。"""

    def _raw(self, name, body, layer=''):
        head = ('---\nname: x\ndescription: 一句话摘要\ntype: note\nscope: global\n'
                f'created: 2026-10-01\nupdated: 2026-11-20\nlayer: {layer}\n---\n\n')
        (self.root / name).write_text(head + body, encoding='utf-8')

    def test_adjacent_claims_linked_both_ways(self):
        self._raw('a.md', block('甲', '内容一') + block('乙', '内容二') + block('丙', '内容三'))
        out = claims.link_adjacent(self.root)
        self.assertEqual(out['pairs'], 2)
        blocks = claims.parse_blocks((self.root / 'a.md').read_text(encoding='utf-8').split('---', 2)[2])
        self.assertIn(blocks[1]['id'], blocks[0]['links'])
        self.assertIn(blocks[0]['id'], blocks[1]['links'])
        # 再跑一次不重复加边
        self.assertEqual(claims.link_adjacent(self.root)['pairs'], 0)

    def test_archive_layer_is_skipped(self):
        self._raw('a.md', block('甲', '内容一') + block('乙', '内容二'), layer='archive')
        self.assertEqual(claims.link_adjacent(self.root)['pairs'], 0)


class SplitFatTests(ClaimsBase):
    """超长主张拆条：只拆多段落的，正文一字不改，第一条保住原 ID 与边。"""

    def _raw(self, name, body):
        head = ('---\nname: x\ndescription: 一句话摘要\ntype: note\nscope: global\n'
                'created: 2026-10-01\nupdated: 2026-11-20\n---\n\n')
        (self.root / name).write_text(head + body, encoding='utf-8')

    def _fat(self):
        para = '这是一段足够长的正文，用来把主张撑过四百字的上限。' * 6
        return block('长主张', f'{para}\n\n{para}\n\n{para}', cid='C-fat1', kind='rule',
                     since='2026-10-01', links='C-other')

    def test_multi_paragraph_claim_is_split(self):
        self._raw('a.md', self._fat())
        report = claims.split_fat_claims(self.root)
        self.assertEqual(len(report), 1, report)
        self.assertEqual(report[0]['split'][0]['into'], 3)
        blocks = claims.parse_blocks((self.root / 'a.md').read_text(encoding='utf-8').split('---', 2)[2])
        self.assertEqual(len(blocks), 3)
        self.assertEqual(blocks[0]['id'], 'C-fat1', '第一条沿用原 ID，指向它的边不断')
        self.assertEqual(blocks[0]['links'], ['C-other'])
        self.assertEqual(blocks[0]['kind'], 'rule')

    def test_single_paragraph_and_fenced_claims_are_left_alone(self):
        one = '这是一段没有空行的超长正文，机械拆不开，只能靠人重写。' * 20
        self._raw('a.md', block('单段', one) + block('围栏', '前\n\n```\ncode\n```\n\n后' + one))
        self.assertEqual(claims.split_fat_claims(self.root), [])

    def test_short_claims_untouched(self):
        self._raw('a.md', block('短', '一句话。'))
        before = (self.root / 'a.md').read_text(encoding='utf-8')
        self.assertEqual(claims.split_fat_claims(self.root), [])
        self.assertEqual((self.root / 'a.md').read_text(encoding='utf-8'), before)


if __name__ == '__main__':
    unittest.main()
