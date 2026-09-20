"""learner 模块测试：投递编排/专用会话复用与重建/状态回显，全部离线 mock RPC。

排班（触发时刻、下次运行、开关）已统一进 schedule.py，其测试见 tests/test_schedule.py。
"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from unified_daemon import config, learner


class LearnerBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.state_file = Path(self._tmp.name) / 'learner-state.json'
        patchers = [
            mock.patch.object(learner.config, 'LEARNER_STATE_FILE', str(self.state_file)),
            # learner_status 的排班字段取自调度器：状态文件也指到临时目录，
            # 否则测试会读到（甚至改掉）线上 ~/.dsh/schedule-state.json
            mock.patch.object(config, 'SCHEDULE_STATE_PATH',
                              Path(self._tmp.name) / 'schedule-state.json'),
            mock.patch.object(config, 'LEARNER_ENABLED', True),
            mock.patch('unified_daemon.schedule.log.get_logger', lambda: mock.Mock()),
        ]
        for p in patchers:
            p.start()
            self.addCleanup(p.stop)
        self.logger = mock.Mock()
        self.rpc = mock.Mock()
        patcher = mock.patch.object(learner.archive, '_rpc', self.rpc)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _state(self):
        return json.loads(self.state_file.read_text(encoding='utf-8'))


class RunOnceTest(LearnerBase):
    def test_creates_scratch_and_prompts(self):
        self.rpc.side_effect = [{'sessionId': 'session-new', 'agentPreset': 'ai-agent'},
                                {'accepted': True}]
        out = learner.run_once(self.logger)
        methods = [call.args[0] for call in self.rpc.call_args_list]
        self.assertEqual(methods, ['session/create', 'session/prompt'])
        args = self.rpc.call_args_list[1].args[1]['request']
        self.assertEqual(args['sessionId'], 'session-new')
        self.assertEqual(args['mode'], 'queue')
        self.assertIn('archive-learner', args['content'][0]['text'])
        self.assertEqual(out, {'scratchSessionId': 'session-new', 'delivered': 'new'})

    def test_prompt_points_at_skill_instead_of_copying_its_rules(self):
        """规则只有 SKILL.md 一处：提示词不复述接口清单，否则技能改了这里会漂。"""
        text = learner.learner_prompt()
        self.assertIn('archive-learner', text)
        for route in ('/v1/archive/sessions', '/v1/archive/digest', '/v1/archive/purge',
                      '/v1/archive/ledger'):
            self.assertNotIn(route, text)

    def test_run_once_records_no_run_history_of_its_own(self):
        """运行记录只由调度器落一处：本模块的状态文件里不许再有 lastRun*。"""
        self.rpc.side_effect = [{'sessionId': 'session-new'}, {'accepted': True}]
        learner.run_once(self.logger)
        self.assertEqual(sorted(self._state()), ['scratchSessionId'])

    def test_reuses_existing_scratch(self):
        self.state_file.write_text(json.dumps({'scratchSessionId': 'session-keep'}))
        self.rpc.return_value = {'accepted': True}
        out = learner.run_once(self.logger)
        methods = [call.args[0] for call in self.rpc.call_args_list]
        self.assertEqual(methods, ['session/prompt'])
        self.assertEqual(self.rpc.call_args_list[0].args[1]['request']['sessionId'], 'session-keep')
        self.assertEqual(self._state()['scratchSessionId'], 'session-keep')
        self.assertEqual(out['delivered'], 'reused')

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
        self.assertGreater(status['nextRunAt'], 0)
        # 状态文件里那对陈旧字段不再被采信：没跑过就是 null
        self.assertIsNone(status['lastRunAt'])
        self.assertIsNone(status['lastResult'])

    def test_status_reads_run_from_scheduler(self):
        """调度器记的班要能在本接口看到（唯一真相，换个入口也一样）。"""
        from unified_daemon import schedule
        self.state_file.write_text(json.dumps({'scratchSessionId': 'session-s'}))
        schedule._record_run('learner', 'manual', {'ok': True, 'seconds': 0.4, 'result': '已投递'})
        status = learner.learner_status()
        self.assertEqual(status['lastResult'], '已投递')
        self.assertEqual(status['lastTrigger'], 'manual')
        self.assertTrue(status['lastOk'])

    def test_status_empty_state(self):
        status = learner.learner_status()
        self.assertIsNone(status['scratchSessionId'])
        self.assertIsNone(status['lastRunAt'])


if __name__ == '__main__':
    unittest.main()
