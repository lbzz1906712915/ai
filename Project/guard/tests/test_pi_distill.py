"""PI 会话自动提炼任务：桥上有会话在跑时不抢会话；空闲时开专用会话并等它收尾。"""
import unittest
from unittest import mock

from guard import pi_distill


class BusySkipTest(unittest.TestCase):
    def test_skips_when_a_session_is_running(self):
        with mock.patch.object(pi_distill.pi_chat, 'working_sessions',
                               return_value={'sid-1': 'turn-1'}):
            out = pi_distill.run_once()
        self.assertFalse(out['ok'])
        self.assertIn('不抢会话', out['result'])


class RunTest(unittest.TestCase):
    def _fake_prompt(self, sid, text):
        yield ('session', {'sessionId': 'abc-123'})
        yield ('delta', {'text': '已处理 2 条会话'})
        yield ('done', {'stopReason': 'settled'})

    def test_opens_dedicated_session_and_reports(self):
        with mock.patch.object(pi_distill.pi_chat, 'working_sessions', return_value={}), \
                mock.patch.object(pi_distill.pi_chat, 'prompt', side_effect=self._fake_prompt), \
                mock.patch.object(pi_distill.archive, 'ledger_get',
                                  return_value={'entries': {}}):
            out = pi_distill.run_once()
        self.assertTrue(out['ok'])
        self.assertIn('abc-123', out['result'])

    def test_reports_failure_when_the_turn_errors(self):
        def failing(sid, text):
            yield ('session', {'sessionId': 'abc-123'})
            yield ('error', {'message': '模型调用失败'})

        with mock.patch.object(pi_distill.pi_chat, 'working_sessions', return_value={}), \
                mock.patch.object(pi_distill.pi_chat, 'prompt', side_effect=failing), \
                mock.patch.object(pi_distill.archive, 'ledger_get',
                                  return_value={'entries': {}}):
            out = pi_distill.run_once()
        self.assertFalse(out['ok'])
        self.assertIn('模型调用失败', out['result'])

    def test_self_deleted_session_counts_success_via_ledger(self):
        """专用会话把自己删了导致回包中断：台账记了本班条目就判成功。"""
        def failing(sid, text):
            yield ('session', {'sessionId': 'abc-123'})
            yield ('error', {'message': '会话不存在'})

        entry = {'memoryFiles': [], 'note': '本班刚记的', 'at': '2099-01-01T00:00:00Z'}
        with mock.patch.object(pi_distill.pi_chat, 'working_sessions', return_value={}), \
                mock.patch.object(pi_distill.pi_chat, 'prompt', side_effect=failing), \
                mock.patch.object(pi_distill.archive, 'ledger_get',
                                  return_value={'entries': {'sid-x': entry}}):
            out = pi_distill.run_once()
        self.assertTrue(out['ok'])
        self.assertIn('判提炼成功', out['result'])

    def test_old_ledger_entries_do_not_count(self):
        """台账里的旧条目不能替本班背书：断流且无新条目仍是失败。"""
        def failing(sid, text):
            yield ('session', {'sessionId': 'abc-123'})
            yield ('error', {'message': '模型调用失败'})

        entry = {'memoryFiles': [], 'note': '上一班的', 'at': '2020-01-01T00:00:00Z'}
        with mock.patch.object(pi_distill.pi_chat, 'working_sessions', return_value={}), \
                mock.patch.object(pi_distill.pi_chat, 'prompt', side_effect=failing), \
                mock.patch.object(pi_distill.archive, 'ledger_get',
                                  return_value={'entries': {'sid-old': entry}}):
            out = pi_distill.run_once()
        self.assertFalse(out['ok'])


if __name__ == '__main__':
    unittest.main()
