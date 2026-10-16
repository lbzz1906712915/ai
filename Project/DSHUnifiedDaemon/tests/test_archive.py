"""archive 模块测试：台账/正文解析/查重信号/校验规则离线跑；Harness 相关只测编排逻辑。"""
import base64
import hashlib
import hmac
import json
import pathlib
import subprocess
import tempfile
import unittest
from unittest import mock

from unified_daemon import archive, memory


def _zstd_available():
    try:
        return subprocess.run([archive.config.ZSTD_BIN, '--version'],
                              capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


class HarnessCookieTest(unittest.TestCase):
    def test_cookie_matches_independent_hmac(self):
        """自签 cookie 必须与独立复算的 HMAC 一致（key=解码后32字节，签名对象=body段）。"""
        secret = base64.urlsafe_b64encode(b'k' * 32).decode().rstrip('=')
        with tempfile.TemporaryDirectory() as td:
            cred = pathlib.Path(td) / 'cred.yaml'
            cred.write_text(f'records:\n  client-connection/browser-session:\n'
                            f'    payload:\n      secret: {secret}\n', encoding='utf-8')
            archive._TOKEN_CACHE.update({'authority': None, 'cookie': None, 'expires_at': 0})
            with mock.patch.object(archive.config, 'HARNESS_LOCAL_PORT', 3080):
                cookie, _ = archive.harness_cookie(credentials_file=cred)
            archive._TOKEN_CACHE.update({'authority': None, 'cookie': None, 'expires_at': 0})
        name, _, token = cookie.partition('=')
        self.assertTrue(name.startswith('dsh-auth-'))
        parts = token.split('.')
        self.assertEqual(len(parts), 3)
        self.assertEqual(parts[0], 'v1')
        body = parts[1]
        payload = json.loads(base64.urlsafe_b64decode(body + '=' * (-len(body) % 4)))
        self.assertEqual(payload['version'], 1)
        self.assertEqual(payload['authority'], '127.0.0.1:3080')
        key = base64.urlsafe_b64decode(secret + '=' * (-len(secret) % 4))
        expect = base64.urlsafe_b64encode(
            hmac.new(key, body.encode(), hashlib.sha256).digest()).decode().rstrip('=')
        self.assertEqual(parts[2], expect)

    def test_cached_key_is_refreshed_after_credentials_rotation(self):
        """凭据轮换后，即使签名仍在有效期内，也必须使用当前 secret。"""
        old = base64.urlsafe_b64encode(b'a' * 32).decode().rstrip('=')
        new = base64.urlsafe_b64encode(b'b' * 32).decode().rstrip('=')
        with tempfile.TemporaryDirectory() as td:
            cred = pathlib.Path(td) / 'cred.yaml'
            with mock.patch.object(archive.config, 'HARNESS_LOCAL_PORT', 3080):
                archive._TOKEN_CACHE.update({'authority': None, 'cookie': None, 'expires_at': 0,
                                             'secret_key': None})
                cred.write_text(f'records:\n  client-connection/browser-session:\n'
                                f'    payload:\n      secret: {old}\n', encoding='utf-8')
                old_cookie, _ = archive.harness_cookie(credentials_file=cred)
                cred.write_text(f'records:\n  client-connection/browser-session:\n'
                                f'    payload:\n      secret: {new}\n', encoding='utf-8')
                new_cookie, _ = archive.harness_cookie(credentials_file=cred)
                archive._TOKEN_CACHE.update({'authority': None, 'cookie': None, 'expires_at': 0,
                                             'secret_key': None})
        self.assertNotEqual(old_cookie, new_cookie)

    def test_missing_record_raises_harness_unavailable(self):
        with tempfile.TemporaryDirectory() as td:
            cred = pathlib.Path(td) / 'cred.yaml'
            cred.write_text('records: {}\n', encoding='utf-8')
            with self.assertRaises(archive.HarnessUnavailable):
                archive._browser_secret_key(cred)


class LedgerTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.ledger = pathlib.Path(self._tmp.name) / 'archive-ledger.json'
        self._patch = mock.patch.object(archive.config, 'ARCHIVE_LEDGER_FILE', self.ledger)
        self._patch.start()
        self.addCleanup(self._patch.stop)
        # ledger_add 只接受"当前归档清单里的 id（或台账中已有的 id）"作为新条目
        self._arch = mock.patch.object(archive, '_archived_items', return_value=[
            {'id': 'session-aaaaaaaa-1', 'createdAt': 1},
            {'id': 'session-bbbbbbbb-2', 'createdAt': 1},
            {'id': 'session-novalue-1', 'createdAt': 1}])
        self._arch.start()
        self.addCleanup(self._arch.stop)
        self.addCleanup(self._tmp.cleanup)

    def test_add_get_roundtrip_and_overwrite(self):
        empty = archive.ledger_get()
        self.assertEqual(empty['count'], 0)
        archive.ledger_add('session-aaaaaaaa-1', ['m-a.md'], '第一个')
        archive.ledger_add('session-aaaaaaaa-1', ['m-a.md', 'm-b.md'], '覆盖')
        archive.ledger_add('session-bbbbbbbb-2', ['m-c.md'])
        data = archive.ledger_get()
        self.assertEqual(data['count'], 2)
        self.assertEqual(data['entries']['session-aaaaaaaa-1']['memoryFiles'], ['m-a.md', 'm-b.md'])
        self.assertEqual(data['entries']['session-aaaaaaaa-1']['note'], '覆盖')
        removed = archive.ledger_remove('session-aaaaaaaa-1')
        self.assertEqual(removed['removed']['memoryFiles'], ['m-a.md', 'm-b.md'])
        self.assertEqual(archive.ledger_get()['count'], 1)

    def test_add_records_no_value_verdict_with_empty_files(self):
        """0 条记忆 = 判定"无长期价值"：必须带 note，才和"漏做"区分得开。"""
        archive.ledger_add('session-novalue-1', [], '无长期价值：一次性调试过程，无复用面')
        entry = archive.ledger_get()['entries']['session-novalue-1']
        self.assertEqual(entry['memoryFiles'], [])
        self.assertIn('无长期价值', entry['note'])

    def test_add_validates_inputs(self):
        with self.assertRaises(ValueError):
            archive.ledger_add('bad id', ['a.md'])
        with self.assertRaises(ValueError):
            archive.ledger_add('session-aaaaaaaa-1', [])  # 空列表必须给 note
        with self.assertRaises(ValueError):
            archive.ledger_add('session-aaaaaaaa-1', [], '   ')
        with self.assertRaises(ValueError):
            archive.ledger_add('session-aaaaaaaa-1', [f'm-{i}.md' for i in range(21)])
        with self.assertRaises(ValueError):
            archive.ledger_add('session-aaaaaaaa-1', ['../escape.md'])
        with self.assertRaises(ValueError):
            archive.ledger_add('session-aaaaaaaa-1', ['a.json'])

    def test_add_rejects_id_not_in_archive_list(self):
        """写错 id 会把记忆记到别的会话上，之后无法自证：新条目必须命中归档清单。"""
        with self.assertRaises(ValueError) as ctx:
            archive.ledger_add('session-zzzzzzzz-9', ['m-a.md'], '记错会话')
        self.assertIn('归档清单', str(ctx.exception))

    def test_add_allows_update_of_existing_entry_after_session_deleted(self):
        """已删除会话的台账条目仍可更新/纠错：只在首次落账时校验归档清单。"""
        archive.ledger_add('session-aaaaaaaa-1', ['m-a.md'])
        with mock.patch.object(archive, '_archived_items', return_value=[]):
            archive.ledger_add('session-aaaaaaaa-1', ['m-a.md', 'm-b.md'], '补记')
        self.assertEqual(archive.ledger_get()['entries']['session-aaaaaaaa-1']['memoryFiles'],
                         ['m-a.md', 'm-b.md'])

    def test_add_fails_open_when_archive_list_unavailable(self):
        """harness 不可用时不能因为校验而丢掉台账记录。"""
        with mock.patch.object(archive, '_archived_items',
                               side_effect=archive.HarnessUnavailable('rpc down')):
            entry = archive.ledger_add('session-cccccccc-3', [], '无长期价值：会话为空')['entry']
        self.assertEqual(entry['memoryFiles'], [])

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
        """DSH 0.2.0 正文叫 session.vN.jsonl.zstd：取版本号最大的，别只认无版本号。"""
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
        (self.root / 'MEMORY.md').write_text(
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
        payload = memory.dupcheck({'facts': ['手机充电到百分之八十就自动断开的设置方法']}, self.root)
        item = payload['items'][0]
        self.assertFalse(item['duplicate'])
        self.assertEqual(item['matches'], [])

    def test_duplicate_fact_hits_multiple_channels(self):
        text = ('批量核题的时候要分批次选入一次只看5道题，'
                '大批量一次推进曾多次触发达到上限任务被强制中断。')
        payload = memory.dupcheck({'facts': [text]}, self.root)
        item = payload['items'][0]
        self.assertTrue(item['duplicate'])
        channels = {s.split(':', 1)[0] for m in item['matches'] for s in m['signals']}
        self.assertTrue(channels & {'keyword', 'phrase', 'index-line'}, channels)

    def test_fact_validation(self):
        with self.assertRaises(ValueError):
            memory.dupcheck({'facts': []}, self.root)
        with self.assertRaises(ValueError):
            memory.dupcheck({'facts': ['短']}, self.root)
        with self.assertRaises(ValueError):
            memory.dupcheck({}, self.root)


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
            (self.root / 'MEMORY.md').write_text(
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
        (self.root / 'MEMORY.md').unlink()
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

    def test_rejects_path_escape(self):
        with self.assertRaises(ValueError):
            memory.verify({'files': ['../outside.md']}, self.root)
        with self.assertRaises(ValueError):
            memory.verify({'files': ['sub/dir.md']}, self.root)


class PurgeOrchestrationTest(unittest.TestCase):
    """purge 编排逻辑：不真连 Harness，全靠替身。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.ledger = pathlib.Path(self._tmp.name) / 'ledger.json'
        patch = mock.patch.object(archive.config, 'ARCHIVE_LEDGER_FILE', self.ledger)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self._tmp.cleanup)

    def test_delete_first_cancel_only_when_refused(self):
        """新编排：先批量 delete；仅对被拒会话 cancel+重试一次；未挂载会话直接成功。"""
        calls = []

        def fake_archived():
            return [{'id': 'session-aaaaaaaa-1'}, {'id': 'session-bbbbbbbb-2'}]

        def fake_rpc(method, args):
            calls.append((method, {'sessionId': args['request']['sessionId']}))
            return {'accepted': True}

        def fake_delete(ids):
            ids = list(ids)
            calls.append(('delete', list(ids)))
            if 'session-aaaaaaaa-1' in ids:
                return {'deleted': {i for i in ids if i != 'session-aaaaaaaa-1'},
                        'skipped': set(),
                        'failures': {'session-aaaaaaaa-1': 'session is live'}}
            return {'deleted': set(ids), 'skipped': set(), 'failures': {}}

        with mock.patch.object(archive, '_archived_items', fake_archived), \
             mock.patch.object(archive, '_rpc', fake_rpc), \
             mock.patch.object(archive, '_delete_archived', fake_delete), \
             mock.patch.object(archive, '_spawn_restart_delete_worker') as spawn:
            spawn.return_value = False
            payload = archive.purge(['session-aaaaaaaa-1', 'session-bbbbbbbb-2',
                                     'session-notarchv-9'])
        self.assertEqual(payload['deletedCount'], 1)
        self.assertEqual(payload['results'][0]['cancelled'], True)
        self.assertTrue(payload['results'][0]['willRetryAfterRestart'])
        self.assertTrue(payload['results'][1]['deleted'])
        self.assertIsNone(payload['results'][1]['cancelled'])  # 一次就成，不 cancel
        self.assertEqual(payload['results'][2]['error'], 'not-archived')
        self.assertEqual([c[0] for c in calls],
                         ['delete', 'session/cancel', 'delete'])
        spawn.assert_called_once_with(['session-aaaaaaaa-1'])

    def test_session_live_after_cancel_is_reported_not_raised(self):
        def fake_archived():
            return [{'id': 'session-cccccccc-3'}]

        with mock.patch.object(archive, '_archived_items', fake_archived), \
             mock.patch.object(archive, '_rpc',
                               lambda m, a: (_ for _ in ()).throw(ValueError('x'))), \
             mock.patch.object(archive, '_delete_archived',
                               lambda ids: {'deleted': set(), 'skipped': set(),
                                            'failures': {i: 'session is live' for i in ids}}), \
             mock.patch.object(archive, '_spawn_restart_delete_worker') as spawn:
            spawn.return_value = False
            payload = archive.purge(['session-cccccccc-3'])
        result = payload['results'][0]
        self.assertFalse(result['deleted'])
        self.assertEqual(result['error'], 'session is live')
        self.assertTrue(result['willRetryAfterRestart'])
        self.assertIn('重启', result['hint'])
        spawn.assert_called_once_with(['session-cccccccc-3'])

    def test_session_live_worker_restarts_then_retries(self):
        """排定 worker：去重后逐个补删；重启失败时不发 delete；空列表不起线程。"""
        deletes = []
        targets = []

        class FakeThread:
            def __init__(self, target=None, name=None, daemon=None):
                targets.append(target)
            def start(self):
                pass

        def fake_delete(ids):
            deletes.append(list(ids))
            return {'deleted': set(ids), 'skipped': set(), 'failures': {}}

        with mock.patch.object(archive, '_delete_archived', fake_delete), \
             mock.patch.object(archive, '_restart_harness_and_wait', lambda: True), \
             mock.patch.object(archive.threading, 'Thread', FakeThread), \
             mock.patch.object(archive.time, 'sleep'):
            self.assertTrue(archive._spawn_restart_delete_worker(['s1', 's1', 's2']))
            self.assertFalse(archive._spawn_restart_delete_worker([]))
            targets[0]()
        self.assertEqual(deletes, [['s1'], ['s2']])

    def test_session_live_worker_aborts_when_restart_fails(self):
        targets = []
        calls = []

        class FakeThread:
            def __init__(self, target=None, name=None, daemon=None):
                targets.append(target)
            def start(self):
                pass

        def fail(*_a, **_k):
            calls.append(True)
            raise AssertionError('重启失败后不应调用官方删除')

        with mock.patch.object(archive, '_delete_archived', fail), \
             mock.patch.object(archive, '_restart_harness_and_wait', lambda: False), \
             mock.patch.object(archive.threading, 'Thread', FakeThread), \
             mock.patch.object(archive.time, 'sleep'):
            self.assertTrue(archive._spawn_restart_delete_worker(['s1']))
            targets[0]()
        self.assertEqual(calls, [])

    def test_purge_validates_batch(self):
        with self.assertRaises(ValueError):
            archive.purge([])
        with self.assertRaises(ValueError):
            archive.purge(['bad id!'])
        with self.assertRaises(ValueError):
            archive.purge(['session-ok-1'] * 51)

    def test_sessions_merges_ledger_marks(self):
        ledger_data = {'version': 1, 'entries': {
            'session-aaaaaaaa-1': {'memoryFiles': ['m.md'], 'at': 'T', 'note': ''}}}
        with mock.patch.object(archive, '_archived_items',
                               lambda: [{'id': 'session-aaaaaaaa-1', 'headerFound': True,
                                         'artifact': {'kind': 'zstd'}}]), \
             mock.patch.object(archive, '_ledger_read', lambda: dict(ledger_data)):
            payload = archive.sessions()
        self.assertEqual(payload['count'], 1)
        item = payload['items'][0]
        self.assertTrue(item['extracted'])
        self.assertEqual(item['memoryFiles'], ['m.md'])


class OfficialArchiveRpcTest(unittest.TestCase):
    """官方 workspaceRegistry RPC 封装：清单映射、批量删除结果解析、清单标记来源。

    2026-10-02 起归档/删除走 Harness 官方 workspaceRegistry（dsh-better 路由已下线），
    这些用例锁住请求形状，防止退回插件私有路由。
    """

    def test_archived_items_maps_official_metadata(self):
        def fake_rpc(method, args):
            self.assertEqual(method, 'workspaceRegistry/archivedSessionMetadata')
            return {'items': [{'sessionId': 'session-a', 'createdAt': 123},
                              {'sessionId': 'session-b', 'createdAt': 456},
                              {'createdAt': 789}, 'junk']}

        with mock.patch.object(archive, '_rpc', fake_rpc):
            items = archive._archived_items()
        self.assertEqual([it['id'] for it in items], ['session-a', 'session-b'])
        self.assertEqual(items[0]['createdAt'], 123)

    def test_archived_items_requires_items(self):
        with mock.patch.object(archive, '_rpc', lambda m, a: {'nope': 1}):
            with self.assertRaises(archive.HarnessUnavailable):
                archive._archived_items()

    def test_delete_archived_parses_official_result(self):
        seen = {}

        def fake_rpc(method, args):
            seen['method'] = method
            seen['args'] = args
            return {'requestedSessionIds': ['session-a', 'session-b'],
                    'deletedSessionIds': ['session-a'],
                    'skippedSessionIds': ['session-b'],
                    'failures': [{'sessionId': 'session-c', 'message': 'live'}]}

        with mock.patch.object(archive, '_rpc', fake_rpc):
            out = archive._delete_archived(['session-a', 'session-b', 'session-c'])
        self.assertEqual(seen['method'], 'workspaceRegistry/deleteArchivedSessions')
        self.assertEqual(seen['args'], {'target': {'scope': 'sessions',
                                                   'sessionIds': ['session-a',
                                                                  'session-b',
                                                                  'session-c']}})
        self.assertEqual(out['deleted'], {'session-a'})
        self.assertEqual(out['skipped'], {'session-b'})
        self.assertEqual(out['failures'], {'session-c': 'live'})

    def test_sessions_marks_header_found_from_session_file(self):
        with mock.patch.object(archive, '_archived_items',
                               lambda: [{'id': 'session-a', 'createdAt': 11}]), \
             mock.patch.object(archive, '_session_file',
                               lambda sid: (pathlib.Path('/tmp/ws/session-a/session.jsonl.zstd'),
                                            'ws')), \
             mock.patch.object(archive, '_ledger_read', lambda: {'entries': {}}):
            item = archive.sessions()['items'][0]
        self.assertTrue(item['headerFound'])
        self.assertEqual(item['artifact'], '/tmp/ws/session-a/session.jsonl.zstd')
        self.assertFalse(item['extracted'])
        self.assertEqual(item['createdAt'], 11)


if __name__ == '__main__':
    unittest.main()
