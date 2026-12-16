"""自动遗忘（2026-12-16 用户定）：90 天转 archive、180 天自动 retire、软水位 LRU 补位。

判据全部机械：白名单（core / user / pinned）不动，30 天宽限不动，单夜有上限，重跑零动作。
"""
import json
import pathlib
import tempfile
import unittest

from guard import memory


def _doc(name, updated, type_='note', layer='active', related=None, body='正文。'):
    lines = [f'name: {name}', f'description: {name} 的摘要', f'type: {type_}',
             f'layer: {layer}']
    if related:
        lines.append('related: ' + ', '.join(related))
    lines += [f'created: {updated}', f'updated: {updated}']
    return '---\n' + '\n'.join(lines) + '\n---\n\n' + body + '\n'


class MemoryForgetTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        (self.root / 'README.md').write_text(
            '# 记忆索引\n\n## 执行纪律\n- [a](a.md) — 甲\n- [b](b.md) — 乙\n'
            '- [c](c.md) — 丙\n- [d](d.md) — 丁\n- [e](e.md) — 戊\n', encoding='utf-8')
        (self.root / 'a.md').write_text(_doc('a', '2026-09-01'), encoding='utf-8')
        (self.root / 'b.md').write_text(_doc('b', memory._today()), encoding='utf-8')
        (self.root / 'c.md').write_text(_doc('c', '2026-01-01', type_='user'), encoding='utf-8')
        (self.root / 'd.md').write_text(_doc('d', '2026-01-01', layer='core'), encoding='utf-8')
        (self.root / 'e.md').write_text(_doc('e', '2026-11-01'), encoding='utf-8')

    def tearDown(self):
        self._tmp.cleanup()

    def test_plan_skips_grace_and_whitelist(self):
        plan = memory.forget_plan(self.root)
        self.assertEqual([i['file'] for i in plan['archive']], ['a.md'])

    def test_soft_watermark_tops_up_by_lru(self):
        # 软水位压到 2 篇：a 已满 90 天，e 是被 LRU 补位扫进来的（不在 90 天名单里）
        plan = memory.forget_plan(self.root, soft_docs=2, soft_claims=99)
        self.assertEqual([i['file'] for i in plan['archive']], ['a.md', 'e.md'])
        self.assertEqual(plan['capacity']['docs'], 5, '只读：不改变容量')

    def test_single_night_cap(self):
        plan = memory.forget_plan(self.root, soft_docs=0, soft_claims=99, archive_max=1)
        self.assertEqual(len(plan['archive']), 1)

    def test_plan_is_deterministic(self):
        first = memory.forget_plan(self.root, soft_docs=0, soft_claims=99)
        second = memory.forget_plan(self.root, soft_docs=0, soft_claims=99)
        self.assertEqual(first, second)

    def test_auto_forget_archives_and_is_idempotent(self):
        out = memory.auto_forget(self.root, retire=False)
        self.assertEqual([i['file'] for i in out['archived']], ['a.md'])
        meta, _ = memory._parse_frontmatter((self.root / 'a.md').read_text(encoding='utf-8'))
        self.assertEqual(meta['layer'], 'archive', 'L1 只改 layer，正文不删')
        again = memory.auto_forget(self.root, retire=False)
        self.assertEqual(again['archived'], [], '收敛后重跑零动作')

    def test_archived_doc_retires_after_180_days(self):
        (self.root / 'a.md').write_text(
            _doc('a', '2025-01-01', layer='archive'), encoding='utf-8')
        plan = memory.forget_plan(self.root)
        self.assertEqual([i['file'] for i in plan['retire']], ['a.md'])
        out = memory.auto_forget(self.root)
        self.assertEqual([i['file'] for i in out['retired']], ['a.md'])
        self.assertFalse((self.root / 'a.md').exists(), '到期后正文删掉')
        readme = (self.root / 'README.md').read_text(encoding='utf-8')
        self.assertIn('a（已删，勿重建）', readme)

    def test_retire_prunes_usage_and_related(self):
        (self.root / 'b.md').write_text(
            _doc('b', memory._today(), related=['a.md']), encoding='utf-8')
        (self.root / '.memory-usage.json').write_text(
            json.dumps({'a.md': '2026-01-01', 'b.md': '2026-12-01'}), encoding='utf-8')
        (self.root / '.memory-usage.jsonl').write_text(
            '{"file": "a.md", "at": "2026-01-01"}\n{"file": "b.md", "at": "2026-12-01"}\n',
            encoding='utf-8')
        memory.write({'file': 'a.md', 'mode': 'retire'}, root=self.root)
        usage = json.loads((self.root / '.memory-usage.json').read_text(encoding='utf-8'))
        self.assertNotIn('a.md', usage, '命中记录不能留幽灵')
        self.assertIn('b.md', usage)
        jsonl = (self.root / '.memory-usage.jsonl').read_text(encoding='utf-8')
        self.assertNotIn('a.md', jsonl)
        self.assertIn('b.md', jsonl)
        related = memory._parse_frontmatter(
            (self.root / 'b.md').read_text(encoding='utf-8'))[0].get('related')
        self.assertFalse(related, '互指要一起摘掉，否则审计天天报断链')

    def test_capacity_exposes_soft_watermark(self):
        cap = memory.capacity(self.root)
        self.assertEqual(cap['softDocs'], memory.SOFT_MAX_DOCS)
        self.assertEqual(cap['softClaims'], memory.SOFT_MAX_CLAIMS)
        self.assertIn('overSoft', cap)


class MemoryArchiveGateTest(unittest.TestCase):
    """归档层的边界：白名单不能被删、归档后真读过能取回、目录与登记簿口径一致。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        (self.root / 'README.md').write_text('# 记忆索引\n', encoding='utf-8')
        for name in ('a', 'b', 'c'):
            (self.root / f'{name}.md').write_text(
                _doc(name, memory._today()), encoding='utf-8')

    def tearDown(self):
        self._tmp.cleanup()

    def test_retire_skips_whitelisted(self):
        # 手工把用户偏好标成 archive，也不能被自动删：白名单要管到删这一步
        (self.root / 'c.md').write_text(
            _doc('c', '2025-01-01', type_='user', layer='archive'), encoding='utf-8')
        self.assertEqual(memory.forget_plan(self.root)['retire'], [])
        self.assertEqual(memory.auto_forget(self.root)['retired'], [])
        self.assertTrue((self.root / 'c.md').exists())

    def test_archived_doc_returns_after_real_hit(self):
        (self.root / 'a.md').write_text(
            _doc('a', '2025-01-01', layer='archive'), encoding='utf-8')
        (self.root / '.memory-usage.json').write_text(
            json.dumps({'a.md': memory._today()}), encoding='utf-8')
        self.assertEqual([i['file'] for i in memory.forget_plan(self.root)['promote']], ['a.md'])
        out = memory.auto_forget(self.root)
        self.assertEqual([i['file'] for i in out['promoted']], ['a.md'])
        meta, _ = memory._parse_frontmatter((self.root / 'a.md').read_text(encoding='utf-8'))
        self.assertEqual(meta['layer'], 'active', '归档是缓存不是坟墓：真读过就放回来')
        self.assertEqual(memory.auto_forget(self.root)['promoted'], [], '取回后重跑零动作')

    def test_archive_itself_does_not_count_as_hit(self):
        # 归档动作会刷 updated；用 updated 判定取回会变成「夜里删、天亮取回」的死循环
        (self.root / 'a.md').write_text(
            _doc('a', '2025-01-01', layer='archive'), encoding='utf-8')
        self.assertEqual(memory.forget_plan(self.root)['promote'], [])

    def test_claims_over_soft_evicts_fattest_first(self):
        body = ''.join(f'<!-- claim: -->\n## 第{i}条\n一句话。\n' for i in range(3))
        # 两篇都不到 90 天、都在宽限期外：只由「主张超软水位」触发，考的是挑谁
        (self.root / 'a.md').write_text(_doc('a', '2026-11-26', body=body), encoding='utf-8')
        (self.root / 'b.md').write_text(_doc('b', '2026-12-06', body='一句。'), encoding='utf-8')
        plan = memory.forget_plan(self.root, soft_docs=9, soft_claims=1)
        self.assertEqual([i['file'] for i in plan['archive']], ['a.md'])
        self.assertEqual(plan['capacity']['claims'], 3, '只读：不改容量')

    def test_index_hides_registry_and_archive(self):
        (self.root / 'c.md').write_text(
            _doc('c', '2026-01-01', layer='archive'), encoding='utf-8')
        payload = memory.index_docs(self.root)
        files = [d['file'] for d in payload['docs']]
        self.assertNotIn('README.md', files, '登记簿不是记忆本体')
        self.assertNotIn('c.md', files, 'archive 退出检索')
        self.assertEqual(payload['total'], len(files))
        full = memory.index_docs(self.root, include_archived=True)
        self.assertIn('c.md', [d['file'] for d in full['docs']])

    def test_repair_registry_registers_drift(self):
        self.assertNotIn('(a.md)', (self.root / 'README.md').read_text(encoding='utf-8'))
        out = memory.repair_registry(self.root)
        self.assertEqual(out['added'], ['a.md', 'b.md', 'c.md'])
        self.assertIn('(a.md)', (self.root / 'README.md').read_text(encoding='utf-8'))
        self.assertEqual(memory.repair_registry(self.root)['added'], [], '重跑零动作')


if __name__ == '__main__':
    unittest.main()
