"""archive 模块测试：台账/正文解析/查重信号/校验规则离线跑。

归档清单与批量删除曾走已卸载 macOS Harness 应用的本地 RPC，随该应用一起下线；
对应编排用例（cookie 自签、purge、workspaceRegistry）一并删除。
"""
import json
import pathlib
import subprocess
import tempfile
import unittest
from unittest import mock

from guard import archive, memory


def _zstd_available():
    try:
        return subprocess.run([archive.config.ZSTD_BIN, '--version'],
                              capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


class LedgerTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.ledger = pathlib.Path(self._tmp.name) / 'archive-ledger.json'
        self._patch = mock.patch.object(archive.config, 'ARCHIVE_LEDGER_FILE', self.ledger)
        self._patch.start()
        self.addCleanup(self._patch.stop)
        self.addCleanup(self._tmp.cleanup)

    def test_add_get_roundtrip_and_overwrite(self):
        empty = archive.ledger_get()
        self.assertEqual(empty['count'], 0)
        archive.ledger_add('session-aaaaaaaa-1')
        archive.ledger_add('session-bbbbbbbb-2')
        data = archive.ledger_get()
        self.assertEqual(data['count'], 2)
        self.assertEqual(set(data['entries']['session-aaaaaaaa-1']), {'at'})
        removed = archive.ledger_remove('session-aaaaaaaa-1')
        self.assertEqual(set(removed['removed']), {'at'})
        self.assertEqual(archive.ledger_get()['count'], 1)

    def test_old_entries_are_normalized_to_time_only(self):
        """旧版条目带 memoryFiles/note：读出来只留时间，映射不再外泄。"""
        self.ledger.write_text(json.dumps({'version': 1, 'entries': {
            'session-old-1': {'at': '2026-09-09T18:12:45Z',
                              'memoryFiles': ['a.md'], 'note': '旧口径'}}}),
            encoding='utf-8')
        entry = archive.ledger_get()['entries']['session-old-1']
        self.assertEqual(entry, {'at': '2026-09-09T18:12:45Z'})

    def test_ledger_key_forms_collapse_to_one_entry(self):
        """原始 id / opencode-ses_xxx / opencode-ses-xxx 是同一个会话，只许留一条。"""
        for form in ('ses_aaaa1111', 'opencode-ses-aaaa1111', 'opencode-ses_aaaa1111'):
            self.assertEqual(archive.ledger_add(form)['count'], 1, form)
        self.assertEqual(list(archive.ledger_get()['entries']), ['opencode-ses-aaaa1111'])
        self.assertEqual(archive.ledger_remove('ses_aaaa1111')['count'], 0)
        self.assertRaises(FileNotFoundError, archive.ledger_remove, 'opencode-ses-aaaa1111')

    def test_prune_keeps_alias_entries_of_live_sessions(self):
        """写进来的别名键也算活着：淘汰只按会话 id 判，不按字符串判。"""
        self.ledger.write_text(json.dumps({'version': 1, 'entries': {
            'opencode-ses_aaaa1111': {'at': '2026-09-09T18:12:45Z'}}}),
            encoding='utf-8')
        out = archive.ledger_prune(live_keys=['opencode-ses-aaaa1111'])
        self.assertEqual(out['pruned'], 0, out)

    def test_prune_drops_entries_for_deleted_sessions(self):
        """会话删掉后条目就是墓碑：按会话库现状淘汰，活着的条目一条不动。"""
        archive.ledger_add('opencode-ses-aaaa1111')
        archive.ledger_add('opencode-ses-bbbb2222')
        out = archive.ledger_prune(live_keys=['opencode-ses-aaaa1111'])
        self.assertEqual(out['pruned'], 1, out)
        self.assertEqual(archive.ledger_get()['count'], 1)
        self.assertIn('opencode-ses-aaaa1111', archive.ledger_get()['entries'])

    def test_prune_keeps_fresh_entries_for_retry(self):
        """提炼成功但没删掉的会话要留到下一班：刚落的条目不能按时间淘汰。"""
        archive.ledger_add('opencode-ses-cccc3333')
        out = archive.ledger_prune(live_keys=['opencode-ses-cccc3333'], max_age_days=1)
        self.assertEqual(out['pruned'], 0, '当天的条目必须留着，下一班还要补删')

    def test_prune_drops_stale_entries_by_date(self):
        """旧流水线留下的键反查不了，没有会话清单时就按日期兜底清掉。"""
        self.ledger.write_text(json.dumps({'version': 1, 'entries': {
            'trae-old-1': {'at': '2026-01-01T00:00:00Z'},
            'opencode-ses-live': {'at': '2026-01-01T00:00:00Z'}}}), encoding='utf-8')
        out = archive.ledger_prune(max_age_days=2)
        self.assertEqual(out['pruned'], 2, out)
        self.assertEqual(archive.ledger_get()['count'], 0)

    def test_prune_writes_nothing_when_all_entries_are_live(self):
        archive.ledger_add('opencode-ses-dddd4444')
        before = self.ledger.read_text(encoding='utf-8')
        out = archive.ledger_prune(live_keys=['opencode-ses-dddd4444'], max_age_days=1)
        self.assertEqual(out['pruned'], 0)
        self.assertEqual(self.ledger.read_text(encoding='utf-8'), before, '没东西可删就别落盘')

    def test_add_validates_session_id(self):
        with self.assertRaises(ValueError):
            archive.ledger_add('bad id')
        with self.assertRaises(ValueError):
            archive.ledger_add('')

    def test_remove_missing_raises_not_found(self):
        with self.assertRaises(FileNotFoundError):
            archive.ledger_remove('session-missing-9999')


class DigestTest(unittest.TestCase):
    LINES = [
        {'type': 'session', 'id': 'session-x'},
        {'type': 'user/message', 'data': {'content': [{'type': 'text', 'text': '第一句用户提问'}]}},
        {'type': 'agent/inbox/spliced', 'data': {'inserted': [{'content': [
            {'type': 'text', 'text': '第一句用户提问'}]}]}},
        {'type': 'user/message', 'data': {'content': [{'type': 'text',
         'text': 'Current runtime context. This snapshot supersedes earlier snapshots.'}]}},
        {'type': 'assistant/message', 'data': {'message': {'content': [
            {'type': 'reasoning', 'text': '不该出现的推理'},
            {'type': 'text', 'text': '这是助手回答正文'}]}}},
        {'type': 'tool/call', 'data': {}},
        {'type': 'user/message', 'data': {'content': [{'type': 'text',
         'text': '<compacted-summary>压缩摘要不该出现</compacted-summary>'}]}},
        {'type': 'assistant/message', 'data': {'message': {'content': [
            {'type': 'text', 'text': '第三条：收尾'}]}}},
    ]

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def _write_session(self, sid, lines, compress=True, packed_name='session.jsonl.zstd'):
        d = self.root / 'ws-key' / sid
        d.mkdir(parents=True)
        raw = '\n'.join(json.dumps(o, ensure_ascii=False) for o in lines) + '\n'
        if compress:
            src = d / 'session.jsonl'
            src.write_text(raw, encoding='utf-8')
            packed = d / packed_name
            with open(src, 'rb') as f_in:
                proc = subprocess.run([archive.config.ZSTD_BIN, '-f', '-q', '-o', str(packed)],
                                      stdin=f_in, check=True)
            src.unlink()
        else:
            (d / 'session.jsonl').write_text(raw, encoding='utf-8')
        return d

    @unittest.skipUnless(_zstd_available(), 'zstd 工具不可用')
    def test_session_file_prefers_highest_version(self):
        """旧版 0.2.0 正文叫 session.vN.jsonl.zstd：取版本号最大的，别只认无版本号。"""
        sid = 'session-22222222-2222-2222-2222-222222222222'
        real = [self.LINES[0], self.LINES[1], self.LINES[4]]
        d = self._write_session(sid, real, packed_name='session.v4.jsonl.zstd')
        # 同目录再放一份更低版本的 v3：必须仍然选 v4
        plain = d / 'session.jsonl'
        plain.write_text('\n'.join(json.dumps(o, ensure_ascii=False) for o in real) + '\n',
                         encoding='utf-8')
        with open(plain, 'rb') as f_in:
            subprocess.run([archive.config.ZSTD_BIN, '-f', '-q', '-o',
                            str(d / 'session.v3.jsonl.zstd')], stdin=f_in, check=True)
        plain.unlink()
        with mock.patch.object(archive.config, 'SESSIONS_ROOT', self.root):
            artifact, workspace = archive._session_file(sid)
            payload = archive.digest(sid)
        self.assertEqual(artifact.name, 'session.v4.jsonl.zstd')
        self.assertEqual(workspace, 'ws-key')
        self.assertEqual(payload['messageCount'], 2)

    @unittest.skipUnless(_zstd_available(), 'zstd 工具不可用')
    def test_session_file_falls_back_to_unversioned(self):
        sid = 'session-33333333-3333-3333-3333-333333333333'
        d = self._write_session(sid, self.LINES,
                                packed_name='session.jsonl.zstd')
        with mock.patch.object(archive.config, 'SESSIONS_ROOT', self.root):
            artifact, _ = archive._session_file(sid)
        self.assertEqual(artifact.name, 'session.jsonl.zstd')
        self.assertTrue((d / 'session.jsonl.zstd').is_file())

    @unittest.skipUnless(_zstd_available(), 'zstd 工具不可用')
    def test_digest_filters_and_dedupes(self):
        sid = 'session-11111111-1111-1111-1111-111111111111'
        self._write_session(sid, self.LINES)
        with mock.patch.object(archive.config, 'SESSIONS_ROOT', self.root):
            payload = archive.digest(sid)
        self.assertEqual(payload['sessionId'], sid)
        self.assertEqual(payload['workspace'], 'ws-key')
        texts = [m['text'] for m in payload['messages']]
        self.assertEqual(texts, ['第一句用户提问', '这是助手回答正文', '第三条：收尾'])
        self.assertEqual(payload['roleCounts'], {'user': 1, 'assistant': 2})
        self.assertEqual(payload['skippedInjected'], 2)
        self.assertEqual(payload['skippedDuplicate'], 0)
        self.assertEqual(payload['splicedCopies'], 1)  # spliced 是收件箱副本，单独计数
        self.assertFalse(payload['truncated'])

    def test_digest_plain_jsonl_without_zstd(self):
        sid = 'session-22222222-2222-2222-2222-222222222222'
        self._write_session(sid, self.LINES, compress=False)
        with mock.patch.object(archive.config, 'SESSIONS_ROOT', self.root):
            payload = archive.digest(sid)
        self.assertEqual(len(payload['messages']), 3)

    def test_digest_caps_and_truncation_flag(self):
        sid = 'session-33333333-3333-3333-3333-333333333333'
        lines = [{'type': 'user/message', 'data': {'content': [
            {'type': 'text', 'text': f'消息 {i} ' + '字' * 40}]}} for i in range(5)]
        self._write_session(sid, lines, compress=False)
        with mock.patch.object(archive.config, 'SESSIONS_ROOT', self.root):
            payload = archive.digest(sid, max_messages=2)
        self.assertEqual(len(payload['messages']), 2)
        self.assertTrue(payload['truncated'])

    def test_digest_missing_session_raises_not_found(self):
        with mock.patch.object(archive.config, 'SESSIONS_ROOT', self.root):
            with self.assertRaises(FileNotFoundError):
                archive.digest('session-nope-4444-4444-4444-444444444444')

    def test_digest_rejects_bad_ids(self):
        with self.assertRaises(ValueError):
            archive.digest('')
        with self.assertRaises(ValueError):
            archive.digest('../escape')


class MemoryDupcheckTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        (self.root / 'README.md').write_text(
            '# 记忆索引\n\n- [feedback-batch-small-chunks.md](feedback-batch-small-chunks.md)'
            ' — 大批量逐条任务分小批推进，防上游限流中断\n', encoding='utf-8')
        (self.root / 'feedback-batch-small-chunks.md').write_text(
            '---\nname: feedback-batch-small-chunks\ndescription: 大批量逐条任务分小批推进\n'
            'type: feedback\nupdated: 2026-09-09\n---\n\n'
            '**Fact:** 用户要求批量核题分批次选入一次只看5道题；大批量一次推进曾多次触发'
            '达到上限任务被强制中断。接口带宽不够时子任务走串行，最多同时两个。\n\n'
            '**Why:** 上游对单次输出和并发带宽有真实边界。\n\n'
            '**How to apply:** 大批量任务分小批（一次约5条）推进；子任务并发不超过2。\n',
            encoding='utf-8')
        self.addCleanup(self._tmp.cleanup)

    def test_new_fact_is_clean(self):
        hits = memory._hard_duplicates('手机充电到百分之八十就自动断开的设置方法', '充电保护', self.root)
        self.assertEqual(hits, [])

    def test_verbatim_paragraph_is_blocked(self):
        text = ('批量核题分批次选入一次只看5道题；大批量一次推进曾多次触发'
                '达到上限任务被强制中断。')
        hits = memory._hard_duplicates(text, '批量核题', self.root)
        self.assertEqual([h['file'] for h in hits], ['feedback-batch-small-chunks.md'])
        self.assertTrue(hits[0]['evidence'], '拦下必须带证据，否则调用方不知道该改哪一篇')


class MemoryVerifyTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.today = memory.time.strftime('%Y-%m-%d')

    def _write(self, name, body, index=True, updated=None):
        updated = updated or self.today
        (self.root / name).write_text(
            f'---\nname: {name[:-3]}\ndescription: 测试记忆文件\n'
            f'type: feedback\nupdated: {updated}\n---\n\n{body}', encoding='utf-8')
        if index:
            (self.root / 'README.md').write_text(
                f'# 记忆索引\n\n- [{name[:-3]}]({name}) — 测试\n', encoding='utf-8')

    def test_valid_file_passes(self):
        self._write('good.md', '**Fact:** 某事。\n\n**Why:** 原因。\n\n'
                               '**How to apply:** 做法。\n')
        payload = memory.verify({'files': ['good.md']}, self.root)
        self.assertTrue(payload['ok'])
        rules = {c['rule'] for c in payload['items'][0]['checks']}
        self.assertTrue(rules >= {'frontmatter-required', 'frontmatter-type',
                                  'updated-today', 'body-nonempty', 'indexed-in-memory'})
        self.assertTrue(all(c['ok'] for c in payload['items'][0]['checks']))

    def test_missing_why_how_and_index_fails(self):
        self._write('bad.md', '只有正文没有规则段。\n')
        (self.root / 'README.md').unlink()
        payload = memory.verify({'files': ['bad.md']}, self.root)
        self.assertFalse(payload['ok'])
        rules = {c['rule'] for c in payload['items'][0]['checks'] if not c['ok']}
        self.assertEqual(rules, {'why-how-required', 'indexed-in-memory'})

    def test_stale_updated_and_missing_file(self):
        self._write('stale.md', '**Fact:** 某事。\n\n**Why:** 原因。\n\n'
                                '**How to apply:** 做法。\n', updated='2026-09-01')
        payload = memory.verify({'files': ['stale.md', 'ghost.md']}, self.root)
        self.assertFalse(payload['ok'])
        by_file = {i['file']: i for i in payload['items']}
        self.assertIn('updated-today', {c['rule'] for c in by_file['stale.md']['checks']
                                        if not c['ok']})
        self.assertEqual(by_file['ghost.md']['checks'][0]['rule'], 'exists')

    def test_subdir_file_passes(self):
        sub = self.root / 'sub'
        sub.mkdir()
        (sub / '日志.md').write_text(
            f'---\nname: 日志\ndescription: 测试记忆文件\n'
            f'type: user\nupdated: {self.today}\n---\n\n正文。\n', encoding='utf-8')
        (self.root / 'README.md').write_text(
            '- [日志](sub/日志.md) — 测试\n', encoding='utf-8')
        payload = memory.verify({'files': ['sub/日志.md']}, self.root)
        self.assertTrue(payload['ok'])
        self.assertEqual(payload['items'][0]['file'], 'sub/日志.md')

    def test_subdir_file_without_index_fails(self):
        sub = self.root / 'sub'
        sub.mkdir()
        (sub / '孤儿.md').write_text(
            f'---\nname: 孤儿\ndescription: 测试\ntype: user\n'
            f'updated: {self.today}\n---\n\n正文。\n', encoding='utf-8')
        payload = memory.verify({'files': ['sub/孤儿.md']}, self.root)
        self.assertFalse(payload['ok'])
        self.assertIn('indexed-in-memory',
                      {c['rule'] for c in payload['items'][0]['checks'] if not c['ok']})

    def test_rejects_path_escape(self):
        with self.assertRaises(ValueError):
            memory.verify({'files': ['../outside.md']}, self.root)
        with self.assertRaises(ValueError):
            memory.verify({'files': ['/etc/passwd.md']}, self.root)
        with self.assertRaises(ValueError):
            memory.verify({'files': ['sub/../outside.md']}, self.root)


if __name__ == '__main__':
    unittest.main()
