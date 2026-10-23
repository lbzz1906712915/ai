"""learner 模块测试：投递编排/专用会话复用与重建/启动对账/状态回读，全部离线 mock RPC。

排班真相在 Harness 侧（那条每天 03:00 的「每日归档提炼」提醒），本模块只负责
"专用会话还在不在、提醒还在不在、状态回读成什么样"。守护自己的调度器已不排这一班，
相关用例见 tests/test_schedule.py。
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
            mock.patch.object(config, 'LEARNER_ENABLED', True),
            mock.patch.object(config, 'LEARNER_AGENT_PRESET', 'standard'),
            # 工作区台账默认"读不到"→ 建会话不点名 workspaceId（旧行为）；
            # 点名工作区的用例自己把这份台账写出来。
            mock.patch.object(learner.config, 'WORKSPACES_FILE',
                              str(Path(self._tmp.name) / 'workspaces.json')),
        ]
        for p in patchers:
            p.start()
            self.addCleanup(p.stop)
        self.logger = mock.Mock()
        self.rpc = mock.Mock()
        patcher = mock.patch.object(learner.archive, '_rpc', self.rpc)
        patcher.start()
        self.addCleanup(patcher.stop)
        # 归档清单默认空：只有专门测归档自愈的用例才让它命中
        patcher = mock.patch.object(learner.archive, '_archived_items', lambda: [])
        patcher.start()
        self.addCleanup(patcher.stop)
        # 专用会话正文默认"在"（多数用例只关心投递/对账，不碰真实磁盘）。
        # 测"会话被永久删除"的用例自己把它改成 FileNotFoundError。
        patcher = mock.patch.object(
            learner.archive, '_session_file',
            lambda sid: (Path('/tmp/session.v4.jsonl.zstd'), 'ws'))
        patcher.start()
        self.addCleanup(patcher.stop)

    def _state(self):
        return json.loads(self.state_file.read_text(encoding='utf-8'))

    @staticmethod
    def _catalog_row(session_id='session-s', **record_over):
        """Harness schedule/catalog 的一行：拍平记录 + 会话/状态/最近投递。"""
        record = {'id': 'schedule-task-1', 'kind': 'daily', 'title': learner.TASK_TITLE,
                  'prompt': learner.learner_prompt(), 'time': '03:00:00',
                  'timeZone': 'Asia/Shanghai', 'scheduledAt': '2026-10-05T03:00:00+08:00'}
        record.update(record_over)
        return {'sessionId': session_id, 'status': 'active', 'record': record,
                'lastDelivery': {'scheduledAt': '2026-10-04T03:00:00+08:00',
                                 'deliveredAt': '2026-10-04T03:00:01+08:00',
                                 'messageId': 'msg-1'}}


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

    def test_archived_scratch_is_unarchived_before_prompt(self):
        """专用会话若被归档，先按官方接口恢复，否则模型步进会被 archived-session-gate 拒。"""
        self.state_file.write_text(json.dumps({'scratchSessionId': 'session-keep'}))
        self.rpc.side_effect = [{'archivedSessionIds': []}, {'accepted': True}]
        with mock.patch.object(learner.archive, '_archived_items',
                               lambda: [{'id': 'session-keep'}, {'id': 'session-other'}]):
            out = learner.run_once(self.logger)
        methods = [call.args[0] for call in self.rpc.call_args_list]
        self.assertEqual(methods, ['workspaceRegistry/unarchiveSession', 'session/prompt'])
        self.assertEqual(self.rpc.call_args_list[0].args[1], {'sessionId': 'session-keep'})
        self.assertEqual(out['delivered'], 'reused')
        self.assertTrue(self.logger.info.called)

    def test_unarchived_scratch_skips_extra_rpc(self):
        self.state_file.write_text(json.dumps({'scratchSessionId': 'session-keep'}))
        self.rpc.return_value = {'accepted': True}
        with mock.patch.object(learner.archive, '_archived_items', lambda: [{'id': 'session-x'}]):
            learner.run_once(self.logger)
        methods = [call.args[0] for call in self.rpc.call_args_list]
        self.assertEqual(methods, ['session/prompt'])

    def test_unarchive_failure_does_not_block_delivery(self):
        """自愈是尽力而为：归档清单查不动也不能把本班投递直接掐死。"""
        self.state_file.write_text(json.dumps({'scratchSessionId': 'session-keep'}))
        self.rpc.side_effect = [{'accepted': True}]
        with mock.patch.object(learner.archive, '_archived_items',
                               mock.Mock(side_effect=learner.archive.HarnessUnavailable('boom'))):
            out = learner.run_once(self.logger)
        self.assertEqual([c.args[0] for c in self.rpc.call_args_list], ['session/prompt'])
        self.assertEqual(out['delivered'], 'reused')
        self.assertTrue(self.logger.warning.called)

    def test_prompt_points_at_skill_instead_of_copying_its_rules(self):
        """规则只有 SKILL.md 一处：提示词不复述接口清单，否则技能改了这里会漂。"""
        text = learner.learner_prompt()
        self.assertIn('archive-learner', text)
        for route in ('/v1/archive/sessions', '/v1/archive/digest', '/v1/archive/purge',
                      '/v1/archive/ledger'):
            self.assertNotIn(route, text)

    def test_run_once_records_no_run_history_of_its_own(self):
        """运行记录只由 Harness 侧的提醒落一处：本模块的状态文件里不许再有 lastRun*。"""
        self.rpc.side_effect = [{'sessionId': 'session-new'}, {'accepted': True}]
        learner.run_once(self.logger)
        self.assertEqual(sorted(self._state()), ['agentPreset', 'scratchSessionId'])

    def test_creates_scratch_with_configured_preset(self):
        """建专用会话必须点名预设：不点名就跟着"当时的部署默认"漂。"""
        self.rpc.side_effect = [{'sessionId': 'session-new', 'agentPreset': 'standard'},
                                {'accepted': True}]
        learner.run_once(self.logger)
        create_args = self.rpc.call_args_list[0].args[1]
        self.assertEqual(create_args, {'request': {'agentPreset': 'standard'}})
        self.assertEqual(self._state(), {'scratchSessionId': 'session-new',
                                         'agentPreset': 'standard'})

    def test_creates_scratch_attached_to_default_workspace(self):
        """建专用会话点名默认工作区：不点名时 cwd 落 Harness 安装目录、不挂任何工作区，
        侧边栏每次重建都多一条「未分组」（2026-10-22 用户反馈）；目录不存在的工作区跳过。"""
        ws_dir = Path(self._tmp.name) / 'proj'
        ws_dir.mkdir()
        Path(learner.config.WORKSPACES_FILE).write_text(json.dumps({
            'tables': {'workspaces': {
                'ws-gone': {'path': '/nonexistent/dir'},
                'ws-live': {'path': str(ws_dir), 'title': 'Proj'},
            }}}), encoding='utf-8')
        self.rpc.side_effect = [{'sessionId': 'session-new'}, {'accepted': True}]
        learner.run_once(self.logger)
        create_args = self.rpc.call_args_list[0].args[1]['request']
        self.assertEqual(create_args.get('workspaceId'), 'ws-live')
        self.assertEqual(create_args.get('agentPreset'), 'standard')

    def test_missing_workspaces_ledger_keeps_old_behaviour(self):
        """台账缺失/无可用工作区：退回不点名 workspaceId，投递不能因此被拦。"""
        self.rpc.side_effect = [{'sessionId': 'session-new'}, {'accepted': True}]
        learner.run_once(self.logger)
        self.assertNotIn('workspaceId', self.rpc.call_args_list[0].args[1]['request'])

    def test_blank_preset_lets_deployment_decide(self):
        """配置留空=不点名，交回部署默认（老 deployment 的行为，保留可用）。"""
        self.rpc.side_effect = [{'sessionId': 'session-new'}, {'accepted': True}]
        with mock.patch.object(config, 'LEARNER_AGENT_PRESET', ''):
            learner.run_once(self.logger)
        self.assertEqual(self.rpc.call_args_list[0].args[1], {'request': {}})
        self.assertEqual(self._state()['agentPreset'], '')

    def test_stale_preset_rebuilds_scratch_instead_of_delivering(self):
        """记过预设且与配置不符：那个会话的组合已被锁死，换会话，别往废会话里投。"""
        self.state_file.write_text(json.dumps({'scratchSessionId': 'session-old',
                                              'agentPreset': 'ptc',
                                              # 老版本遗留键：换会话时要顺手清掉
                                              'lastRunAt': 1, 'lastResult': 'old'}))
        self.rpc.side_effect = [{'sessionId': 'session-new'}, {'accepted': True}]
        out = learner.run_once(self.logger)
        methods = [call.args[0] for call in self.rpc.call_args_list]
        self.assertEqual(methods, ['session/create', 'session/prompt'])
        self.assertEqual(self.rpc.call_args_list[1].args[1]['request']['sessionId'], 'session-new')
        self.assertEqual(out, {'scratchSessionId': 'session-new', 'delivered': 'new'})
        self.assertEqual(self._state(), {'scratchSessionId': 'session-new',
                                         'agentPreset': 'standard'})
        self.assertTrue(self.logger.warning.called)

    def test_unknown_preset_is_not_rotated(self):
        """没记过预设（引入本字段之前建的会话）不猜、不强换：升级不该拆掉还能用的会话。"""
        self.state_file.write_text(json.dumps({'scratchSessionId': 'session-keep'}))
        self.rpc.return_value = {'accepted': True}
        out = learner.run_once(self.logger)
        self.assertEqual([c.args[0] for c in self.rpc.call_args_list], ['session/prompt'])
        self.assertEqual(out['delivered'], 'reused')
        self.assertEqual(self._state(), {'scratchSessionId': 'session-keep'})

    def test_reuses_existing_scratch(self):
        self.state_file.write_text(json.dumps({'scratchSessionId': 'session-keep'}))
        self.rpc.return_value = {'accepted': True}
        out = learner.run_once(self.logger)
        methods = [call.args[0] for call in self.rpc.call_args_list]
        self.assertEqual(methods, ['session/prompt'])
        self.assertEqual(self.rpc.call_args_list[0].args[1]['request']['sessionId'], 'session-keep')
        self.assertEqual(self._state()['scratchSessionId'], 'session-keep')
        self.assertEqual(out['delivered'], 'reused')

    def test_deleted_scratch_is_replaced_before_prompt(self):
        """专用会话被永久删除（正文不在）：别再往死会话投递，直接换新会话。"""
        self.state_file.write_text(json.dumps({'scratchSessionId': 'session-gone',
                                              'agentPreset': 'standard'}))
        self.rpc.side_effect = [{'sessionId': 'session-new'}, {'accepted': True}]
        with mock.patch.object(learner.archive, '_session_file',
                               side_effect=FileNotFoundError('会话正文不存在')):
            out = learner.run_once(self.logger)
        methods = [call.args[0] for call in self.rpc.call_args_list]
        self.assertEqual(methods, ['session/create', 'session/prompt'])
        self.assertEqual(self.rpc.call_args_list[1].args[1]['request']['sessionId'], 'session-new')
        self.assertEqual(out, {'scratchSessionId': 'session-new', 'delivered': 'new'})
        self.assertEqual(self._state(), {'scratchSessionId': 'session-new',
                                        'agentPreset': 'standard'})
        self.assertTrue(self.logger.warning.called)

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
    def test_status_reports_scratch_preset_and_staleness(self):
        """专用会话跑哪个预设、这个预设是不是已经过期，状态里必须看得见。"""
        self.state_file.write_text(json.dumps({'scratchSessionId': 'session-s',
                                              'agentPreset': 'ptc'}))
        self.rpc.return_value = [self._catalog_row()]
        status = learner.learner_status()
        self.assertEqual(status['agentPreset'], 'ptc')
        self.assertTrue(status['presetStale'])

    def test_status_preset_not_stale_without_record(self):
        """没记过预设的旧状态不算过期（否则升级首发就把会话拆了）。"""
        self.rpc.return_value = []
        status = learner.learner_status()
        self.assertIsNone(status['agentPreset'])
        self.assertFalse(status['presetStale'])

    def test_status_reports_missing_scratch(self):
        """专用会话被删了必须看得见：否则状态显示 enabled=true，实际每天空投。"""
        self.state_file.write_text(json.dumps({'scratchSessionId': 'session-gone',
                                              'agentPreset': 'standard'}))
        self.rpc.return_value = [self._catalog_row(session_id='session-gone')]
        with mock.patch.object(learner.archive, '_session_file',
                               side_effect=FileNotFoundError('会话正文不存在')):
            status = learner.learner_status()
        self.assertTrue(status['scratchMissing'])

    def test_status_scratch_not_missing_while_transcript_exists(self):
        self.state_file.write_text(json.dumps({'scratchSessionId': 'session-keep'}))
        self.rpc.return_value = [self._catalog_row(session_id='session-keep')]
        status = learner.learner_status()
        self.assertFalse(status['scratchMissing'])

    def test_status_reads_real_reminder_from_harness(self):
        """排班字段只认 Harness 那条真提醒——守护调度器里已经没有这一班了。"""
        self.state_file.write_text(json.dumps({'scratchSessionId': 'session-s'}))
        self.rpc.return_value = [self._catalog_row()]
        status = learner.learner_status()
        self.assertTrue(status['enabled'])
        self.assertEqual(status['source'], 'harness-schedule')
        self.assertEqual(status['scheduleTime'], '03:00')
        self.assertEqual(status['timeZone'], 'Asia/Shanghai')
        self.assertEqual(status['kind'], 'daily')
        self.assertEqual(status['taskId'], 'schedule-task-1')
        self.assertEqual(status['taskSessionId'], 'session-s')
        self.assertTrue(status['sessionMatches'])
        self.assertTrue(status['promptMatches'])
        self.assertEqual(status['scratchSessionId'], 'session-s')
        self.assertIsNone(status['error'])
        self.assertGreater(status['nextRunAt'], 0)

    def test_status_reports_delivery_as_run_record(self):
        """最近一次投递由 Harness 记录，本接口只转述，不自己记一份。"""
        self.state_file.write_text(json.dumps({'scratchSessionId': 'session-s'}))
        self.rpc.return_value = [self._catalog_row()]
        status = learner.learner_status()
        self.assertGreater(status['lastRunAt'], 0)
        self.assertTrue(status['lastOk'])
        self.assertEqual(status['lastTrigger'], 'scheduled')
        self.assertIn('Harness 已投递', status['lastResult'])

    def test_status_without_reminder_says_where_to_look(self):
        self.state_file.write_text(json.dumps({'scratchSessionId': 'session-s'}))
        self.rpc.return_value = []
        status = learner.learner_status()
        self.assertFalse(status['enabled'])
        self.assertIsNone(status['scheduleTime'])
        self.assertIn('自动化任务', status['error'])

    def test_status_when_harness_unreachable_does_not_raise(self):
        self.state_file.write_text(json.dumps({'scratchSessionId': 'session-s'}))
        self.rpc.side_effect = learner.archive.HarnessUnavailable('Harness HTTP 000: 连不上')
        status = learner.learner_status()
        self.assertFalse(status['enabled'])
        self.assertIn('Harness HTTP 000', status['error'])

    def test_status_ignores_reminder_bound_to_other_session(self):
        """同名提醒绑在别的会话上是条死任务：不能认领成"已启用"。"""
        self.state_file.write_text(json.dumps({'scratchSessionId': 'session-s'}))
        self.rpc.return_value = [self._catalog_row(session_id='session-other')]
        status = learner.learner_status()
        self.assertFalse(status['enabled'])
        self.assertEqual(status['scratchSessionId'], 'session-s')

    def test_status_accepts_flat_catalog_rows(self):
        """目录行既可能是包了 record 的存储行，也可能是拍平的记录。"""
        self.state_file.write_text(json.dumps({'scratchSessionId': 'session-s'}))
        flat = self._catalog_row()['record']
        flat.update({'sessionId': 'session-s', 'status': 'active'})
        self.rpc.return_value = [flat]
        status = learner.learner_status()
        self.assertTrue(status['enabled'])
        self.assertEqual(status['scheduleTime'], '03:00')

    def test_status_empty_state(self):
        """状态文件空、Harness 侧也没提醒：如实报缺，不编造时刻。"""
        self.rpc.return_value = []
        status = learner.learner_status()
        self.assertIsNone(status['scratchSessionId'])
        self.assertIsNone(status['lastRunAt'])
        self.assertFalse(status['enabled'])

    def test_status_without_local_state_still_shows_reminder(self):
        """状态文件丢了（本地身份没了）但 Harness 提醒还在：仍要如实回显，别谎报"没排班"。"""
        self.rpc.return_value = [self._catalog_row(session_id='session-s')]
        status = learner.learner_status()
        self.assertTrue(status['enabled'])
        self.assertIsNone(status['scratchSessionId'])
        self.assertEqual(status['taskSessionId'], 'session-s')


class EnsureDailyTaskTest(LearnerBase):
    def _rpc(self, catalog_rows, calls=None):
        """schedule/catalog 走 catalog_rows（可为列表或抛错），其余方法一律接受。"""
        def call(method, args):
            if calls is not None:
                calls.append((method, args))
            if method == 'schedule/catalog':
                if isinstance(catalog_rows, Exception):
                    raise catalog_rows
                return catalog_rows
            if method == 'session/prompt':
                return {'accepted': True}
            return {}
        return call

    def test_existing_reminder_needs_no_setup_prompt(self):
        self.state_file.write_text(json.dumps({'scratchSessionId': 'session-s'}))
        calls = []
        self.rpc.side_effect = self._rpc([self._catalog_row()], calls)
        out = learner.ensure_daily_task(self.logger)
        self.assertTrue(out['ok'])
        self.assertFalse(out['created'])
        self.assertEqual(out['taskId'], 'schedule-task-1')
        self.assertNotIn('session/prompt', [m for m, _ in calls])

    def test_missing_reminder_is_created_through_scratch_session(self):
        """没有 create RPC，唯一通道是往专用会话发一条建任务的配置提示词，再回读确认。"""
        self.state_file.write_text(json.dumps({'scratchSessionId': 'session-s'}))
        state = {'rows': []}
        calls = []

        def call(method, args):
            calls.append((method, args))
            if method == 'schedule/catalog':
                return state['rows']
            if method == 'session/prompt':
                state['rows'] = [self._catalog_row()]   # 会话执行完就有了
                return {'accepted': True}
            return {}

        self.rpc.side_effect = call
        with mock.patch.object(learner, '_CREATE_POLL', 0.0):
            out = learner.ensure_daily_task(self.logger)
        self.assertTrue(out['ok'])
        self.assertTrue(out['created'])
        text = [a for m, a in calls if m == 'session/prompt'][0]['request']['content'][0]['text']
        self.assertIn(learner.TASK_TITLE, text)
        self.assertIn('schedule_create', text)
        self.assertIn(learner.TASK_TIME_ZONE, text)

    def test_setup_prompt_creates_daily_task_not_at_task(self):
        """必须建每天 03:00 的 daily 任务：at/once 跑完就从侧边栏消失了。"""
        text = learner.setup_prompt()
        self.assertIn('daily:', text)
        self.assertIn(f'"{config.LEARNER_TIME}:00"', text)
        self.assertIn(learner.TASK_TIME_ZONE, text)
        self.assertNotIn('after_seconds', text)

    def test_no_confirmation_is_pending_not_retried(self):
        """回读不到只报 pending：重发会把同一件事在侧边栏排两遍。"""
        self.state_file.write_text(json.dumps({'scratchSessionId': 'session-s'}))
        self.rpc.side_effect = self._rpc([])
        with mock.patch.object(learner, '_CREATE_TIMEOUT', 0.0):
            out = learner.ensure_daily_task(self.logger)
        self.assertFalse(out['ok'])
        self.assertTrue(out['pending'])
        self.assertEqual([c.args[0] for c in self.rpc.call_args_list].count('session/prompt'), 1)

    def test_disabled_flag_reports_instead_of_creating(self):
        self.state_file.write_text(json.dumps({'scratchSessionId': 'session-s'}))
        self.rpc.side_effect = self._rpc([])
        with mock.patch.object(config, 'LEARNER_ENABLED', False):
            out = learner.ensure_daily_task(self.logger)
        self.assertFalse(out['ok'])
        self.assertIn('DSH_LEARNER_ENABLED', out['error'])
        self.assertNotIn('session/prompt', [c.args[0] for c in self.rpc.call_args_list])

    def test_harness_down_reports_error_without_creating_scratch_twice(self):
        self.state_file.write_text(json.dumps({'scratchSessionId': 'session-s'}))
        self.rpc.side_effect = self._rpc(learner.archive.HarnessUnavailable('Harness HTTP 000'))
        out = learner.ensure_daily_task(self.logger)
        self.assertFalse(out['ok'])
        self.assertEqual(out['scratchSessionId'], 'session-s')
        self.assertIn('Harness HTTP 000', out['error'])

    def test_preset_change_rebinds_reminder_to_new_session(self):
        """预设换了 → 换会话；旧会话上那条提醒删掉、由新会话重建，不留死任务。"""
        self.state_file.write_text(json.dumps({'scratchSessionId': 'session-old',
                                              'agentPreset': 'ptc'}))
        rows = [self._catalog_row(session_id='session-old')]
        calls = []

        def call(method, args):
            calls.append((method, args))
            if method == 'schedule/catalog':
                return list(rows)
            if method == 'session/create':
                return {'sessionId': 'session-new', 'agentPreset': 'standard'}
            if method == 'session/prompt':
                rows.append(self._catalog_row(session_id='session-new'))
                return {'accepted': True}
            return {}

        self.rpc.side_effect = call
        with mock.patch.object(learner, '_CREATE_POLL', 0.0):
            out = learner.ensure_daily_task(self.logger)
        self.assertTrue(out['ok'])
        self.assertTrue(out['created'])
        self.assertEqual(out['scratchSessionId'], 'session-new')
        self.assertEqual(out['taskId'], 'schedule-task-1')
        self.assertEqual([a for m, a in calls if m == 'schedule/delete'],
                         [{'request': {'sessionId': 'session-old', 'id': 'schedule-task-1'}}])
        prompts = [a for m, a in calls if m == 'session/prompt']
        self.assertEqual([p['request']['sessionId'] for p in prompts], ['session-new'])
        self.assertEqual(self._state(), {'scratchSessionId': 'session-new',
                                         'agentPreset': 'standard'})

    def test_deleted_scratch_rebuilds_and_rebinds_reminder(self):
        """专用会话被永久删除 → 重建会话、删掉绑在死会话上的提醒，再由新会话重建。

        不换的话，侧边栏里那条提醒会一直绑在不存在的会话上：每天 03:00 投递落空，
        而 /v1/archive/learner 还回显 enabled=true。
        """
        self.state_file.write_text(json.dumps({'scratchSessionId': 'session-gone',
                                              'agentPreset': 'standard'}))
        rows = [self._catalog_row(session_id='session-gone')]
        calls = []

        def call(method, args):
            calls.append((method, args))
            if method == 'schedule/catalog':
                return list(rows)
            if method == 'session/create':
                return {'sessionId': 'session-new', 'agentPreset': 'standard'}
            if method == 'session/prompt':
                rows.append(self._catalog_row(session_id='session-new'))
                return {'accepted': True}
            return {}

        self.rpc.side_effect = call
        with mock.patch.object(learner.archive, '_session_file',
                               side_effect=FileNotFoundError('会话正文不存在')), \
                mock.patch.object(learner, '_CREATE_POLL', 0.0):
            out = learner.ensure_daily_task(self.logger)
        self.assertTrue(out['ok'])
        self.assertTrue(out['created'])
        self.assertEqual(out['scratchSessionId'], 'session-new')
        self.assertEqual(out['taskId'], 'schedule-task-1')
        self.assertEqual([a for m, a in calls if m == 'schedule/delete'],
                         [{'request': {'sessionId': 'session-gone',
                                       'id': 'schedule-task-1'}}])
        self.assertEqual([a['request']['sessionId'] for m, a in calls if m == 'session/prompt'],
                         ['session-new'])
        self.assertEqual(self._state(), {'scratchSessionId': 'session-new',
                                         'agentPreset': 'standard'})

    def test_stale_reminder_on_old_session_is_removed(self):
        """专用会话重建过：旧会话上那条同名提醒留着就是侧边栏里的一条死任务。"""
        self.state_file.write_text(json.dumps({'scratchSessionId': 'session-new'}))
        rows = [self._catalog_row(session_id='session-old')]
        calls = []

        def call(method, args):
            calls.append((method, args))
            if method == 'schedule/catalog':
                return list(rows)
            if method == 'session/prompt':
                rows.append(self._catalog_row(session_id='session-new'))
                return {'accepted': True}
            return {}

        self.rpc.side_effect = call
        with mock.patch.object(learner, '_CREATE_POLL', 0.0):
            out = learner.ensure_daily_task(self.logger)
        self.assertTrue(out['ok'])
        self.assertEqual([m for m, _ in calls if m == 'schedule/delete'], ['schedule/delete'])
        args = [a for m, a in calls if m == 'schedule/delete'][0]
        self.assertEqual(args['request'], {'sessionId': 'session-old', 'id': 'schedule-task-1'})


class ScratchMissingTest(LearnerBase):
    """"专用会话还在不在"的判定：只认正文缺席，别把读不到的偶发错误当成被删。"""

    def test_file_not_found_means_deleted(self):
        with mock.patch.object(learner.archive, '_session_file',
                               side_effect=FileNotFoundError('会话正文不存在')):
            self.assertTrue(learner._scratch_missing('session-gone'))

    def test_other_oserror_is_treated_as_alive(self):
        with mock.patch.object(learner.archive, '_session_file',
                               side_effect=OSError('磁盘暂时读不到')):
            self.assertFalse(learner._scratch_missing('session-keep'))

    def test_blank_or_existing_id_is_not_missing(self):
        self.assertFalse(learner._scratch_missing(None))
        self.assertFalse(learner._scratch_missing('session-keep'))


class RunNowTest(LearnerBase):
    def test_run_now_delivers_and_reports_delivery(self):
        """手动触发不依赖 enabled：用户点了就该投递。"""
        self.rpc.side_effect = [{'sessionId': 'session-x'}, {'accepted': True},
                                [self._catalog_row(session_id='session-x')]]
        status = learner.learner_run_now()
        self.assertTrue(status['ok'])
        self.assertEqual(status['delivered'], 'new')
        self.assertIn('已投递', status['lastResult'])
        self.assertTrue(status['enabled'])


if __name__ == '__main__':
    unittest.main()
