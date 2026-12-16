"""夜间巩固班次（guard/dream.py）：合并/归档/加关联、反思节拍与班次小结，全部离线。"""
import json
import pathlib
import tempfile
import unittest
from unittest import mock

from guard import config, dream, memory

FM = ('---\nname: {name}\ndescription: {desc}\ntype: reference\nscope: global\n'
      'aliases: {alias}\ncreated: 2026-11-01\nupdated: {updated}\n---\n\n{body}\n')


class DreamBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name) / 'knowledge'
        self.root.mkdir()
        self.state = pathlib.Path(self._tmp.name) / 'dream-state.json'
        self.ledger = pathlib.Path(self._tmp.name) / 'ledger.json'
        self.ledger.write_text(json.dumps({'version': 1, 'entries': {}}), encoding='utf-8')
        (self.root / 'README.md').write_text(
            '# 记忆索引\n\n## 工程项目\n\n- [甲](a.md) — 甲口径\n- [乙](b.md) — 乙口径\n',
            encoding='utf-8')
        patchers = [
            mock.patch.object(memory, 'ROOT', self.root),
            mock.patch.object(config, 'DREAM_STATE_PATH', self.state),
            mock.patch.object(config, 'ARCHIVE_LEDGER_FILE', self.ledger),
            mock.patch('guard.dream.bridge.send_prompt', side_effect=AssertionError('不许起会话')),
        ]
        for p in patchers:
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        self._tmp.cleanup()

    def _write(self, name, desc, body, alias=''):
        (self.root / name).write_text(
            FM.format(name=name, desc=desc, alias=alias, body=body,
                      updated=memory._today()), encoding='utf-8')

    def _readme(self):
        return (self.root / 'README.md').read_text(encoding='utf-8')

    def _audit(self, clusters, **counts):
        base = {'docs': 2, 'clusters': len(clusters), 'oversized': 0, 'stale': 0}
        base.update(counts)
        return {'counts': base, 'health': {'score': 90}, 'clusters': clusters,
                'oversized': [], 'stale': [], 'brokenLinks': []}


class MergeTest(DreamBase):
    def test_merge_deletes_source_after_merging(self):
        self._write('a.md', '甲口径', '**甲**：同一条事实的甲写法。' * 12, alias='甲, 甲口径')
        self._write('b.md', '乙口径', '**乙**：同一条事实的乙写法。' * 12, alias='乙, 乙口径')
        out = dream.run_once(mock.Mock())
        self.assertTrue(out['ok'], out)
        # 源文件已删，目标文件带上两份正文；不建备份目录
        files = {p.name for p in self.root.glob('*.md')}
        self.assertEqual(len([f for f in files if f in ('a.md', 'b.md')]), 1, files)
        merged = next(self.root / f for f in ('a.md', 'b.md') if (self.root / f).exists())
        self.assertIn('合并自', merged.read_text(encoding='utf-8'))
        self.assertFalse((self.root / 'archive').exists(), '不留备份')
        gone = 'b.md' if merged.name == 'a.md' else 'a.md'
        self.assertFalse((self.root / gone).exists(), '源文件必须删掉')
        # 源文件的旧登记行必须摘掉，否则 README 里留死链
        self.assertNotIn(f']({gone})', self._readme())
        # 小结与指标照旧产出，只是不再落报告文件
        self.assertEqual(out['metrics']['merged'], 1)
        # 这一夜没有退役候选：转归档 0 篇（归档只动 layer，不删文件）
        self.assertEqual(out['metrics']['autoArchived'], 0)
        self.assertIn('合并', out['result'])

    def test_oversized_merge_is_skipped_not_truncated(self):
        big = '**甲**：很长的一条事实。' * 3000
        self._write('a.md', '甲口径', big)
        self._write('b.md', '乙口径', big)
        cons = dream._consolidate(self._audit([
            {'files': ['a.md', 'b.md'], 'maxSimilarity': 0.9, 'action': 'merge',
             'shared': []}]), self.root, mock.Mock())
        self.assertEqual(cons['merged'], [])
        self.assertEqual(len(cons['skipped']), 1)
        self.assertTrue((self.root / 'a.md').exists() and (self.root / 'b.md').exists(),
                        '暂缓即原文一份都不动')


class LinkTest(DreamBase):
    def test_low_similarity_cluster_only_cross_links(self):
        self._write('a.md', '甲口径', '**甲**：只同主题，不是同一条事实。')
        self._write('b.md', '乙口径', '**乙**：也是同主题的另一条事实。')
        # 直接给 link 动作的簇：这条路径只加 related 互指，不动文件位置
        out = dream._link_cluster({'files': ['a.md', 'b.md'], 'maxSimilarity': 0.18,
                                   'action': 'link', 'shared': []}, self.root, mock.Mock())
        self.assertEqual(out['linked'], 2)
        for rel, other in (('a.md', 'b.md'), ('b.md', 'a.md')):
            text = (self.root / rel).read_text(encoding='utf-8')
            self.assertIn(f'related: {other}', text, '两篇必须互指')
        self.assertFalse((self.root / 'archive').exists(), '加关联不动文件位置')

    def test_link_is_idempotent(self):
        self._write('a.md', '甲口径', '**甲**：一条事实。')
        self._write('b.md', '乙口径', '**乙**：另一条事实。')
        cluster = {'files': ['a.md', 'b.md'], 'maxSimilarity': 0.18, 'action': 'link'}
        dream._link_cluster(cluster, self.root, mock.Mock())
        again = dream._link_cluster(cluster, self.root, mock.Mock())
        self.assertIsNone(again, '已经连好就不要再写一遍（每次都改 updated 会污染过期判定）')


class ClaimLinkTest(DreamBase):
    """主张级补边：跨篇同一事实互加 links，同篇重复只登记不合并。"""

    def _claim(self, name, body, cid):
        self._write(name, name, f'<!-- claim: id={cid} kind=fact since=2026-11-01 links=- -->\n'
                                f'## {name} 的口径\n{body}')

    def test_cross_file_near_duplicate_gets_edge(self):
        body = ('守护重启后必须先等 serve 就绪再抓端口，实测 15 秒内没起来就要标记失败，'
                '不能直接读旧端口文件，否则会连到上一个进程留下的死端口上。')
        self._claim('a.md', body, 'C-aaa')
        self._claim('b.md', body + '这条是另一种写法。', 'C-bbb')
        out = dream._link_claims(self.root, mock.Mock())
        self.assertGreaterEqual(out['edges'], 1, out)
        self.assertIn('links=C-', (self.root / 'a.md').read_text(encoding='utf-8'))
        self.assertEqual(out['duplicates'], [])

    def test_same_file_duplicate_is_reported_not_linked(self):
        body = ('这条判断在文件里出现了两遍，内容几乎一字不差，应当报出来等人合并，'
                '而不是自动连成自环边。如果自动连边，图里就会出现自己指向自己的边，'
                '审计时会被算成一个孤点加一条假边，长期看反而更难清理。')
        self._write('a.md', 'a.md',
                    f'<!-- claim: id=C-aaa kind=fact since=2026-11-01 links=- -->\n## 甲\n{body}\n\n'
                    f'<!-- claim: id=C-bbb kind=fact since=2026-11-01 links=- -->\n## 乙\n{body}')
        out = dream._link_claims(self.root, mock.Mock())
        self.assertEqual(out['edges'], 0)
        self.assertEqual(len(out['duplicates']), 1)
        self.assertNotIn('links=C-', (self.root / 'a.md').read_text(encoding='utf-8'))

    def test_short_claims_are_ignored(self):
        self._claim('a.md', '很短。', 'C-aaa')
        self._claim('b.md', '很短。', 'C-bbb')
        out = dream._link_claims(self.root, mock.Mock())
        self.assertEqual(out['pairs'], [])

    def test_shared_rare_terms_link_related_claims(self):
        """不是同一句话，但讲的是同一个系统：靠稀有词共现连边，类型标 related。"""
        self._claim('a.md', ('守护重启后先等 serve 就绪，隧道走 FRP 端口转发，'
                             '端口探活失败就整班重试，不要直接读旧端口文件，'
                             '否则会连到上一个进程留下的死端口上，排查起来更费时间。'), 'C-aaa')
        self._claim('b.md', ('隧道断开时先看 FRP 的端口转发表，serve 没就绪就重启守护；'
                             '探活用的是另一个端口，重启整班比修单点更快，'
                             '旧端口文件只能当线索，不能当事实依据。'), 'C-bbb')
        out = dream._link_claims(self.root, mock.Mock())
        kinds = {pair['kind'] for pair in out['pairs']}
        self.assertIn('related', kinds, out)
        self.assertTrue(all(p['shared'] >= dream.CLAIM_RARE_SHARED for p in out['pairs']
                            if p['kind'] == 'related'))


class ReportTest(DreamBase):
    def test_quiet_night_summary_without_report_file(self):
        self._write('a.md', '甲口径', '**甲**：一条独立事实。')
        out = dream.run_once(mock.Mock())
        self.assertTrue(out['ok'])
        self.assertIn('今夜无晋升', out['result'])
        self.assertIn('# 夜班小结', out['body'])
        self.assertIn('没有反思', out['body'])
        self.assertEqual(out['metrics']['merged'], 0)

    def test_ledger_counts_todays_distilled_sessions(self):
        today = memory._today()
        self.ledger.write_text(json.dumps({'version': 1, 'entries': {
            'opencode-ses-aaa': {'at': f'{today}T03:10:00Z'},
            'opencode-ses-bbb': {'at': f'{today}T03:12:00Z'},
            'opencode-ses-old': {'at': '2026-01-01T03:10:00Z'},
        }}), encoding='utf-8')
        self.assertEqual(dream._ledger_today(), 2)

    def test_today_memory_files_come_from_updated_field(self):
        """落档篇数以记忆文件的 updated 为准，不看台账（台账已不记产出）。"""
        self._write('a.md', '甲口径', '**甲**：一条事实。')
        self._write('b.md', '乙口径', '**乙**：另一条事实。')
        (self.root / 'c.md').write_text(
            FM.format(name='c', desc='丙', alias='丙', body='**丙**：旧事实。',
                      updated='2026-01-01'), encoding='utf-8')
        self.assertEqual(memory.updated_on(root=self.root), ['a.md', 'b.md'])

    def test_same_day_rerun_keeps_earlier_results_and_reflection(self):
        """同一天重跑是把当天报告补全，不是新的一天：战果累计、反思不能被冲掉。"""
        self._write('a.md', '甲口径', '**甲**：只同主题，不是同一条事实。')
        self._write('b.md', '乙口径', '**乙**：也是同主题的另一条事实。')
        cluster = {'files': ['a.md', 'b.md'], 'maxSimilarity': 0.18, 'action': 'link'}
        audit = self._audit([cluster])
        with mock.patch.object(memory, 'audit', return_value=audit), \
                mock.patch('guard.dream.bridge.send_prompt',
                           return_value={'sessionId': 'ses_rerun'}), \
                mock.patch('guard.dream._wait_session', return_value=(True, 'session.idle')), \
                mock.patch('guard.dream._reflection_text', return_value='观察：第一夜。'), \
                mock.patch('guard.dream.osessions.delete_session',
                           return_value={'deleted': True}):
            self.assertTrue(dream.run_once(mock.Mock())['ok'])
            # 第二班：簇已连好（link 幂等返回 None），反思节拍也没到 7 天
            out = dream.run_once(mock.Mock())
        self.assertTrue(out['ok'], out)
        self.assertIn('加关联 1 簇', out['result'])
        self.assertEqual(out['metrics']['merged'], 0, '链接不该被算成合并')
        self.assertIn('观察：第一夜', out['body'])
        self.assertIn('a.md ↔ b.md', out['body'])


class ReflectionTest(DreamBase):
    def test_due_after_seven_days(self):
        self.assertTrue(dream._reflection_due({}))
        self.assertFalse(dream._reflection_due({'lastReflectDate': memory._today()}))
        self.assertTrue(dream._reflection_due({'lastReflectDate': '2020-01-01'}))
        self.assertTrue(dream._reflection_due({'lastReflectDate': '不是日期'}))

    def test_reflection_written_into_summary_and_stamp_advanced(self):
        self._write('a.md', '甲口径', '**甲**：一条独立事实。')
        with mock.patch('guard.dream.bridge.send_prompt',
                        return_value={'sessionId': 'ses_test_dream'}), \
                mock.patch('guard.dream._wait_session', return_value=(True, 'session.idle')), \
                mock.patch('guard.dream._reflection_text',
                           return_value='观察：库还很薄。\n风险：无。\n建议：先攒样本。'), \
                mock.patch('guard.dream.osessions.delete_session',
                           return_value={'deleted': True}):
            out = dream.run_once(mock.Mock())
        self.assertTrue(out['ok'], out)
        self.assertIn('观察：库还很薄', out['body'])
        self.assertIn('已写反思', out['result'])
        state = json.loads(self.state.read_text(encoding='utf-8'))
        self.assertEqual(state['lastReflectDate'], memory._today())

    def test_failed_reflection_skips_and_keeps_old_stamp(self):
        self._write('a.md', '甲口径', '**甲**：一条独立事实。')
        self.state.write_text(json.dumps({'lastReflectDate': '2020-01-01'}), encoding='utf-8')
        with mock.patch('guard.dream.bridge.send_prompt',
                        return_value={'sessionId': 'ses_test_dream2'}), \
                mock.patch('guard.dream._wait_session', return_value=(False, '等待超时')), \
                mock.patch('guard.dream.osessions.delete_session',
                           return_value={'deleted': True}):
            out = dream.run_once(mock.Mock())
        self.assertTrue(out['ok'], '反思失败不影响班次收尾')
        self.assertIn('等待超时', out['body'])
        state = json.loads(self.state.read_text(encoding='utf-8'))
        self.assertEqual(state['lastReflectDate'], '2020-01-01', '失败不推进节拍')


class RetireToArchiveTest(DreamBase):
    """退役候选转归档（2026-12-08）：只改 layer，文件与正文一个字不删。"""

    def setUp(self):
        super().setUp()
        # 同进程里前面的用例读过 a.md/b.md，命中记录会落在共享的 usage 文件里，
        # 把「200 天没用过」冲成「今天刚用过」。这里给本类一份干净的。
        usage = pathlib.Path(self._tmp.name) / 'usage.json'
        patcher = mock.patch.object(memory, 'USAGE_PATH', usage)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _stale(self, name, desc='旧口径', days=200):
        self._write(name, desc, '**旧**：一条很久没人用的口径。')
        path = self.root / name
        old = (__import__('datetime').date.today()
               - __import__('datetime').timedelta(days=days)).isoformat()
        path.write_text(path.read_text(encoding='utf-8')
                        .replace(f'updated: {memory._today()}', f'updated: {old}'),
                        encoding='utf-8')

    def test_stale_doc_moves_to_archive_and_stays_readable(self):
        self._stale('a.md')
        self._write('b.md', '现行口径', '**新**：今天还在用的口径。')
        out = dream.run_once(mock.Mock())
        self.assertEqual(out['metrics']['autoArchived'], 1, out['result'])
        self.assertIn('自动归档 1 篇', out['result'])
        self.assertTrue((self.root / 'a.md').exists(), '归档不删文件')
        self.assertIn('layer: archive', (self.root / 'a.md').read_text(encoding='utf-8'))
        # 归档后退出检索，但点名读得到
        hits = [h['file'] for h in memory.search_docs('口径', root=self.root)['hits']]
        self.assertNotIn('a.md', hits)
        self.assertIn('很久没人用', memory.read_doc('a.md', root=self.root)['content'])

    def test_make_room_reports_capacity_without_touching_when_roomy(self):
        self._write('a.md', '甲口径', '**甲**：一条事实。')
        out = dream.make_room(mock.Mock())
        self.assertTrue(out['ok'])
        self.assertEqual(out['archived'], [])
        self.assertIn('未过软水位', out['result'])
