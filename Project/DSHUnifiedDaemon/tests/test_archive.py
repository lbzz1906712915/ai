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

    def test_add_validates_inputs(self):
        with self.assertRaises(ValueError):
            archive.ledger_add('bad id', ['a.md'])
        with self.assertRaises(ValueError):
            archive.ledger_add('session-aaaaaaaa-1', [])
        with self.assertRaises(ValueError):
            archive.ledger_add('session-aaaaaaaa-1', ['../escape.md'])
        with self.assertRaises(ValueError):
            archive.ledger_add('session-aaaaaaaa-1', ['a.json'])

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

    def _write_session(self, sid, lines, compress=True):
        d = self.root / 'ws-key' / sid
        d.mkdir(parents=True)
        raw = '\n'.join(json.dumps(o, ensure_ascii=False) for o in lines) + '\n'
        if compress:
            src = d / 'session.jsonl'
            src.write_text(raw, encoding='utf-8')
            packed = d / 'session.jsonl.zstd'
            with open(src, 'rb') as f_in:
                proc = subprocess.run([archive.config.ZSTD_BIN, '-f', '-q', '-o', str(packed)],
                                      stdin=f_in, check=True)
            src.unlink()
        else:
            (d / 'session.jsonl').write_text(raw, encoding='utf-8')
        return d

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
        """新编排：先 delete；仅当 delete 被拒才 cancel+重试；未挂载会话直接成功。"""
        calls = []

        def fake_archived():
            return [{'id': 'session-aaaaaaaa-1', 'headerFound': True, 'artifact': {'kind': 'zstd'}},
                    {'id': 'session-bbbbbbbb-2', 'headerFound': True, 'artifact': {'kind': 'zstd'}}]

        def fake_rpc(method, args):
            calls.append((method, args))
            return {'accepted': True}

        def fake_delete(path, body=None):
            calls.append(('delete', body))
            if body['sessionId'] == 'session-aaaaaaaa-1':
                return {'ok': False, 'error': 'session-live'}
            return {'ok': True, 'removedArtifact': True}

        with mock.patch.object(archive, '_archived_items', fake_archived), \
             mock.patch.object(archive, '_rpc', fake_rpc), \
             mock.patch.object(archive, '_dsh_better', fake_delete), \
             mock.patch.object(archive, '_spawn_restart_delete_worker') as spawn:
            spawn.return_value = False
            payload = archive.purge(['session-aaaaaaaa-1', 'session-bbbbbbbb-2',
                                     'session-notarchv-9'])
        self.assertEqual(payload['deletedCount'], 1)
        self.assertEqual(payload['results'][0]['cancelled'], True)
        self.assertEqual(payload['results'][1]['cancelled'], None)  # 一次就成，不 cancel
        self.assertEqual(payload['results'][2]['error'], 'not-archived')
        self.assertEqual([c[0] for c in calls],
                         ['delete', 'session/cancel', 'delete', 'delete'])

    def test_session_live_after_cancel_is_reported_not_raised(self):
        def fake_archived():
            return [{'id': 'session-cccccccc-3', 'headerFound': True, 'artifact': {}}]

        with mock.patch.object(archive, '_archived_items', fake_archived), \
             mock.patch.object(archive, '_rpc',
                               lambda m, a: (_ for _ in ()).throw(ValueError('x'))), \
             mock.patch.object(archive, '_dsh_better',
                               lambda p, b=None: {'ok': False, 'error': 'session-live'}), \
             mock.patch.object(archive, '_spawn_restart_delete_worker') as spawn:
            spawn.return_value = False
            payload = archive.purge(['session-cccccccc-3'])
        result = payload['results'][0]
        self.assertFalse(result['deleted'])
        self.assertEqual(result['error'], 'session-live')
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

        with mock.patch.object(archive, '_dsh_better',
                               lambda p, b=None: deletes.append(p) or {'ok': True}), \
             mock.patch.object(archive, '_restart_harness_and_wait', lambda: True), \
             mock.patch.object(archive.threading, 'Thread', FakeThread), \
             mock.patch.object(archive.time, 'sleep'):
            self.assertTrue(archive._spawn_restart_delete_worker(['s1', 's1', 's2']))
            self.assertFalse(archive._spawn_restart_delete_worker([]))
            targets[0]()
        self.assertEqual(deletes, ['delete', 'delete'])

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
            raise AssertionError('重启失败后不应调用 dsh-better')

        with mock.patch.object(archive, '_dsh_better', fail), \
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


if __name__ == '__main__':
    unittest.main()
