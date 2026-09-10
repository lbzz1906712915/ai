"""learner 模块测试：触发时刻计算/投递编排/专用会话复用与重建，全部离线 mock RPC。"""
import datetime
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from unified_daemon import learner


class LearnerBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.state_file = Path(self._tmp.name) / 'learner-state.json'
        patcher = mock.patch.object(learner.config, 'LEARNER_STATE_FILE', str(self.state_file))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.logger = mock.Mock()
        self.rpc = mock.Mock()
        patcher = mock.patch.object(learner.archive, '_rpc', self.rpc)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _state(self):
        return json.loads(self.state_file.read_text(encoding='utf-8'))


class ScheduleTimeTest(unittest.TestCase):
    def test_parse_time_valid_and_fallback(self):
        self.assertEqual(learner._parse_time('05:10'), (5, 10))
        self.assertEqual(learner._parse_time('bad'), (3, 30))
        self.assertEqual(learner._parse_time('25:00'), (3, 30))

    def test_next_run_at_same_day_when_future(self):
        now = datetime.datetime(2026, 9, 10, 1, 0)
        with mock.patch.object(learner.config, 'LEARNER_TIME', '03:30'):
            nxt = learner.next_run_at(now)
        self.assertEqual(nxt, datetime.datetime(2026, 9, 10, 3, 30))

    def test_next_run_at_next_day_when_past(self):
        now = datetime.datetime(2026, 9, 10, 4, 0)
        with mock.patch.object(learner.config, 'LEARNER_TIME', '03:30'):
            nxt = learner.next_run_at(now)
        self.assertEqual(nxt, datetime.datetime(2026, 9, 11, 3, 30))

    def test_next_run_at_includes_weekends(self):
        now = datetime.datetime(2026, 9, 11, 4, 0)  # 周五 04:00 → 周六 03:30
        with mock.patch.object(learner.config, 'LEARNER_TIME', '03:30'):
            nxt = learner.next_run_at(now)
        self.assertEqual(nxt.weekday(), 5)


class RunOnceTest(LearnerBase):
    def test_creates_scratch_and_prompts(self):
        self.rpc.side_effect = [{'sessionId': 'session-new', 'agentPreset': 'ai-agent'},
                                {'accepted': True}]
        status = learner.run_once(self.logger)
        methods = [call.args[0] for call in self.rpc.call_args_list]
        self.assertEqual(methods, ['session/create', 'session/prompt'])
        args = self.rpc.call_args_list[1].args[1]['request']
        self.assertEqual(args['sessionId'], 'session-new')
        self.assertEqual(args['mode'], 'queue')
        self.assertIn('archive-learner', args['content'][0]['text'])
        self.assertEqual(self._state()['scratchSessionId'], 'session-new')
        self.assertTrue(status['lastResult'].startswith('prompt accepted'))

    def test_reuses_existing_scratch(self):
        self.state_file.write_text(json.dumps({'scratchSessionId': 'session-keep'}))
        self.rpc.return_value = {'accepted': True}
        learner.run_once(self.logger)
        methods = [call.args[0] for call in self.rpc.call_args_list]
        self.assertEqual(methods, ['session/prompt'])
        self.assertEqual(self.rpc.call_args_list[0].args[1]['request']['sessionId'], 'session-keep')
        self.assertEqual(self._state()['scratchSessionId'], 'session-keep')

    def test_prompt_failure_rebuilds_scratch(self):
        self.state_file.write_text(json.dumps({'scratchSessionId': 'session-dead'}))
        self.rpc.side_effect = [ValueError('RPC session/prompt 失败: not-found'),
                                {'sessionId': 'session-fresh'},
                                {'accepted': True}]
        learner.run_once(self.logger)
        methods = [call.args[0] for call in self.rpc.call_args_list]
        self.assertEqual(methods, ['session/prompt', 'session/create', 'session/prompt'])
        self.assertEqual(self._state()['scratchSessionId'], 'session-fresh')

    def test_prompt_rejected_records_error(self):
        self.rpc.side_effect = [{'sessionId': 'session-x'}, {'accepted': False}]
        with self.assertRaises(learner.archive.HarnessUnavailable):
            learner.run_once(self.logger)
        state = self._state()
        self.assertEqual(state['scratchSessionId'], 'session-x')


class StatusTest(LearnerBase):
    def test_status_fields(self):
        self.state_file.write_text(json.dumps(
            {'scratchSessionId': 'session-s', 'lastRunAt': 123, 'lastResult': 'ok'}))
        with mock.patch.object(learner.config, 'LEARNER_ENABLED', True), \
             mock.patch.object(learner.config, 'LEARNER_TIME', '03:30'):
            status = learner.learner_status()
        self.assertTrue(status['enabled'])
        self.assertEqual(status['scheduleTime'], '03:30')
        self.assertEqual(status['scratchSessionId'], 'session-s')
        self.assertEqual(status['lastRunAt'], 123)
        self.assertGreater(status['nextRunAt'], 0)

    def test_status_empty_state(self):
        status = learner.learner_status()
        self.assertIsNone(status['scratchSessionId'])
        self.assertIsNone(status['lastRunAt'])


if __name__ == '__main__':
    unittest.main()
