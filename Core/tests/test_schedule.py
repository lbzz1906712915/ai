"""schedule 统一调度器：排班计算、开关/点分持久化、手动运行与重试（全部离线，不碰 ~/.guard）。"""
import datetime
import json
import pathlib
import tempfile
import time
import unittest
from unittest import mock

from guard import config, schedule


class ScheduleBase(unittest.TestCase):
    def setUp(self):
        self._tmp = pathlib.Path(tempfile.mkdtemp())
        self.state = self._tmp / 'schedule-state.json'
        patchers = [
            # 状态文件与签到记忆全部指到临时目录：测试既不改线上排班，也不被线上排班影响
            mock.patch.object(config, 'SCHEDULE_STATE_PATH', self.state),
            mock.patch.object(config, 'CHECKIN_STATE_FILE', self._tmp / 'checkin.json'),
            mock.patch('guard.schedule.log.get_logger', lambda: mock.Mock()),
        ]
        for p in patchers:
            p.start()
            self.addCleanup(p.stop)

    def _stored(self, job_id):
        if not self.state.exists():
            return {}
        jobs = json.loads(self.state.read_text(encoding='utf-8')).get('jobs', {})
        return jobs.get(job_id) or {}

    def _add_job(self, job_id, run, **kwargs):
        """临时登记一个测试任务；清单是代码登记的，测试用完即摘，不污染真实清单。"""
        schedule._register(job_id, '测试任务', '测试', '仅供测试', run, '03:30', **kwargs)

        def _drop():
            schedule.JOBS.pop(job_id, None)
            if job_id in schedule._ORDER:
                schedule._ORDER.remove(job_id)
        self.addCleanup(_drop)
        return schedule.JOBS[job_id]


class ScheduleLoopTest(ScheduleBase):
    """排班线程的到点判定：错过一次必须当天补回来，不能顺延成明天。"""

    def test_missed_slot_runs_today_not_next_day(self):
        """回归 2026-09-27：旧 _sleep_to_next 在内部重算"下一次"，到点醒来时今天这一班已过期，
        于是直接睡到明天——隧道签到整日不自动跑、App 显示"未签到"。"""
        calls = []
        self._add_job('_t_late', lambda logger: calls.append(1) or {'ok': True})
        schedule.set_time('_t_late', '00:01')      # 今天的计划时刻早就过了
        with mock.patch.object(schedule, '_wait', side_effect=[False, True]):
            schedule._job_loop('_t_late')
        self.assertEqual(calls, [1], '当天没交差就得立刻补跑一次')
        self.assertEqual(self._stored('_t_late').get('lastTrigger'), 'schedule')

    def test_sleep_to_next_hands_control_back_once(self):
        """_sleep_to_next 只睡一次并把控制权交回循环：绝不在里面重算下一次。"""
        self._add_job('_t_sleep', lambda logger: {'ok': True})
        with mock.patch.object(schedule, 'seconds_to_next', return_value=120), \
             mock.patch.object(schedule, '_wait', return_value=False) as w:
            self.assertFalse(schedule._sleep_to_next('_t_sleep'))
        self.assertEqual(w.call_count, 1)

    def test_done_less_task_counts_one_run_per_day(self):
        """没配 done 的任务（清理、抓取）按"今天跑过一次"交差：否则补跑判定会让它反复重跑。"""
        self._add_job('_t_day', lambda logger: {'ok': True})
        schedule.run_now('_t_day')
        self.assertTrue(schedule.is_done_today('_t_day'))
        schedule._update_state('_t_day', {'lastRunAt': int((time.time() - 86400) * 1000)})
        self.assertFalse(schedule.is_done_today('_t_day'))

    def test_unfinished_occurrence_waits_between_attempts(self):
        """跑了但没交差（面板拒绝）：两次尝试之间必须歇一下，不许贴着循环反复打上游。"""
        calls = []
        self._add_job('_t_stub', lambda logger: calls.append(1) or {'ok': False, 'result': '面板拒绝'},
                      done=lambda: False)
        schedule.set_time('_t_stub', '00:01')     # 今天的班次已过点

        waits = []

        def fake_wait(seconds):
            waits.append(seconds)
            return len(waits) >= 2               # 第二次等待当停机信号，让循环收尾

        with mock.patch.object(schedule, '_wait', side_effect=fake_wait):
            schedule._job_loop('_t_stub')
        self.assertEqual(len(calls), 2)
        self.assertEqual(waits, [60, 60], '每次未交差的尝试之间要等 retryIn/60 秒')


class RegistrationTest(ScheduleBase):
    def test_jobs_registered_in_display_order(self):
        # 无线设备保活是挂在定时任务里的运维脚本（2026-11-19 用户定），回到任务页展示
        self.assertEqual([t['id'] for t in schedule.tasks()],
                         ['nightly', 'opencode_distill',
                          'android_keepalive', 'morning_audio'])
        self.assertIn('android_keepalive', schedule.JOBS, '任务本体仍要注册，排班与手动触发都靠它')
        self.assertIsNotNone(schedule.task('android_keepalive'), '按 id 仍可查详情')

    def test_night_chain_runs_in_fixed_order(self):
        """夜间一条链：精炼（03:00，可能跑到 04:00 后）之后才清理/换新/巩固/推送；推送必须垫底。

        合并只是把五班串成一条，先后关系不能变：清理放最前先把隔夜临时文件丢掉；
        serve 换新会腰斩在跑的对话，巩固会合并记忆文件，推送得在巩固之后才能把当晚落档的记忆一起带走。
        """
        self.assertEqual(schedule.JOBS['nightly']['timeDefault'], '04:00')
        self.assertLess(schedule.parse_time(schedule.JOBS['opencode_distill']['timeDefault']),
                        schedule.parse_time(schedule.JOBS['nightly']['timeDefault']))
        self.assertEqual([step[0] for step in schedule.NIGHTLY_STEPS],
                         ['cleanup', 'serve_restart', 'frp88_checkin',
                          'memory_dream', 'git_daily'])

    def test_stack_restart_skips_while_another_task_is_running(self):
        """记忆精炼还在跑时不许换新：restart_serve 会直接把对话轮次中断。

        不阻塞等待——本步返回未交差，夜间链按 retry_in 稍后补跑（阻塞会把整条链拖后）。
        """
        lock = schedule.JOBS['opencode_distill']['lock']
        lock.acquire()
        try:
            with mock.patch('guard.schedule.opencode_bridge.restart_serve') as restart:
                out = schedule._run_stack_restart(mock.Mock())
        finally:
            lock.release()
        restart.assert_not_called()
        self.assertFalse(out['ok'])
        self.assertIn('稍后重试', out['result'])

    def test_keepalive_does_not_block_night_push(self):
        """保活是几秒级的隐藏任务，不该让 05:00 的推送白跳一轮。"""
        lock = schedule.JOBS['android_keepalive']['lock']
        lock.acquire()
        try:
            with mock.patch('guard.schedule.git_daily.run_once') as run:
                run.return_value = {'ok': True, 'result': '无改动'}
                out = schedule._run_git_daily(mock.Mock())
        finally:
            lock.release()
        run.assert_called_once()
        self.assertTrue(out['ok'])

    def test_git_daily_skips_while_another_task_is_running(self):
        lock = schedule.JOBS['opencode_distill']['lock']
        lock.acquire()
        try:
            with mock.patch('guard.schedule.git_daily.run_once') as run:
                out = schedule._run_git_daily(mock.Mock())
        finally:
            lock.release()
        run.assert_not_called()
        self.assertFalse(out['ok'])
        self.assertEqual(out['retryIn'], 900)

    def test_memory_dream_yields_while_another_task_is_running(self):
        """巩固会改记忆文件：提炼还在跑就顺延，别在半路改它刚落的文件。"""
        lock = schedule.JOBS['opencode_distill']['lock']
        lock.acquire()
        try:
            with mock.patch('guard.schedule.dream.run_once') as run:
                out = schedule._run_memory_dream(mock.Mock())
        finally:
            lock.release()
        run.assert_not_called()
        self.assertFalse(out['ok'])
        self.assertEqual(out['retryIn'], 600)

    def test_pi_distill_is_not_scheduled_here(self):
        """PI 已退役（2026-11-05）：排班表里不许再出现 pi_distill。"""
        self.assertNotIn('pi_distill', [t['id'] for t in schedule.tasks()])
        self.assertIsNone(schedule.task('pi_distill'))

    def test_daily_learner_is_not_scheduled_here(self):
        """learner 模块已随 Harness 下线：排班表里不许再出现它，误接指令必须 KeyError。"""
        self.assertNotIn('learner', [t['id'] for t in schedule.tasks()])
        self.assertIsNone(schedule.task('learner'))
        for call in (lambda: schedule.set_time('learner', '03:30'),
                     lambda: schedule.run_now('learner'),
                     lambda: schedule.remove_task('learner')):
            with self.assertRaises(KeyError):
                call()

    def test_payload_shape(self):
        payload = schedule.tasks_payload()
        self.assertTrue(payload['ok'])
        self.assertIsInstance(payload['serverTime'], int)
        self.assertTrue(payload['timeZone'])
        first = payload['tasks'][0]
        for key in ('id', 'name', 'tag', 'purpose', 'enabled', 'time', 'scheduleLabel',
                    'everySeconds', 'nextRunAt', 'lastRunAt', 'lastOk', 'lastResult',
                    'runOnStart', 'timeEditable', 'doneToday', 'removed'):
            self.assertIn(key, first)

    def test_interval_task_reports_period_and_no_time_editing(self):
        """巡检任务是「每 N 小时」，不是每天点分：周期显式下发，改时刻入口不成立。"""
        keep = schedule.task('android_keepalive')
        self.assertGreater(keep['everySeconds'], 0)
        self.assertIn('每', keep['scheduleLabel'])
        self.assertFalse(keep['timeEditable'])
        daily = schedule.task('nightly')
        self.assertIsNone(daily['everySeconds'])
        self.assertTrue(daily['timeEditable'])

    def test_list_never_touches_upstream(self):
        """定时任务页必须秒开：列表接口只读本地状态，任何上游调用都不许发生。"""
        with mock.patch('guard.schedule.frp88.tunnel_checkin') as a, \
             mock.patch('guard.schedule.cleanup.cleanup_tmp_once') as e:
            schedule.tasks_payload()
        for m in (a, e):
            m.assert_not_called()

    def test_done_today_only_when_local(self):
        # 看本地完成标记的任务（如签到）返回 true；其它任务列表里必须是 null 而不是网络探测
        config.CHECKIN_STATE_FILE.write_text(
            json.dumps({'date': time.strftime('%Y-%m-%d')}), encoding='utf-8')
        self._add_job('_t_done', lambda logger: {'ok': True},
                      done=schedule.frp88.checkin_done_today, done_local=True)
        tasks = {t['id']: t for t in schedule.tasks()}
        self.assertTrue(tasks['_t_done']['doneToday'])
        self.assertIsNone(tasks['nightly']['doneToday'])

    def test_schedule_labels(self):
        self.assertTrue(schedule.schedule_label('nightly').startswith('每天 '))


class NightlyChainTest(ScheduleBase):
    """夜间固定链：六步串成一条，失败不拦后面、重试只补没交差的、守护换新垫底。"""

    def _steps(self, results):
        calls = []

        def runner(step_id):
            def run(logger):
                calls.append(step_id)
                return results[step_id]
            return run
        return tuple((sid, label, runner(sid))
                     for sid, label, _orig in schedule.NIGHTLY_STEPS), calls

    def test_all_ok_runs_in_order_then_guard_restart(self):
        results = {sid: {'ok': True, 'result': f'{sid} ok'}
                   for sid, _label, _fn in schedule.NIGHTLY_STEPS}
        steps, calls = self._steps(results)
        with mock.patch.object(schedule, 'NIGHTLY_STEPS', steps), \
             mock.patch.object(schedule, '_run_guard_restart',
                               lambda logger: calls.append('guard_restart')
                               or {'ok': True, 'result': '5s 后由 launchd 换新'}):
            out = schedule._run_nightly(mock.Mock())
        self.assertTrue(out['ok'])
        self.assertEqual(calls, ['cleanup', 'serve_restart', 'frp88_checkin',
                                 'memory_dream', 'git_daily', 'guard_restart'])
        self.assertIn('launchd 换新', out['result'])

    def test_failure_does_not_block_later_steps_or_start_guard_restart(self):
        results = {sid: {'ok': True} for sid, _label, _fn in schedule.NIGHTLY_STEPS}
        results['frp88_checkin'] = {'ok': False, 'result': '通道不通'}
        steps, calls = self._steps(results)
        with mock.patch.object(schedule, 'NIGHTLY_STEPS', steps), \
             mock.patch.object(schedule, '_run_guard_restart') as guard:
            out = schedule._run_nightly(mock.Mock())
        self.assertFalse(out['ok'])
        self.assertEqual(calls, ['cleanup', 'serve_restart', 'frp88_checkin',
                                 'memory_dream', 'git_daily'])
        guard.assert_not_called()
        self.assertEqual(out['retryIn'], 900)
        self.assertIn('前序步骤未全成', out['result'])

    def test_retry_only_runs_unfinished_steps(self):
        results = {sid: {'ok': True} for sid, _label, _fn in schedule.NIGHTLY_STEPS}
        results['frp88_checkin'] = {'ok': False, 'result': '通道不通'}
        steps, calls = self._steps(results)
        with mock.patch.object(schedule, 'NIGHTLY_STEPS', steps), \
             mock.patch.object(schedule, '_run_guard_restart',
                               lambda logger: {'ok': True, 'result': '已排上'}):
            schedule._run_nightly(mock.Mock())
            calls.clear()
            results['frp88_checkin'] = {'ok': True, 'result': '通道恢复'}
            out = schedule._run_nightly(mock.Mock())
        self.assertTrue(out['ok'])
        self.assertEqual(calls, ['frp88_checkin'], '换新/巩固/推送上一轮已交差，不再重跑')


class NextRunTest(ScheduleBase):
    def test_disabled_task_has_no_next_run(self):
        schedule.set_enabled('nightly', False)
        self.assertIsNone(schedule.next_run_at('nightly'))
        self.assertIsNone(schedule.seconds_to_next('nightly'))
        schedule.set_enabled('nightly', True)
        self.assertIsNotNone(schedule.next_run_at('nightly'))

    def test_due_today_after_scheduled_time(self):
        now = datetime.datetime(2026, 9, 24, 8, 14)
        self.assertTrue(schedule._due_today('nightly', now))
        self.assertFalse(schedule._due_today('nightly', datetime.datetime(2026, 9, 24, 0, 4)))

    def test_workday_jobs_skip_weekend(self):
        # 2026-09-04 周五、09-05 周六；临时任务设成工作日 15:30
        self._add_job('_t_workday', lambda logger: {'ok': True},
                      weekdays=schedule.WORKDAYS)
        schedule.set_time('_t_workday', '15:30')
        fri_afternoon = datetime.datetime(2026, 9, 4, 14, 0)
        self.assertEqual(schedule.next_run_at('_t_workday', fri_afternoon),
                         datetime.datetime(2026, 9, 4, 15, 30))
        fri_evening = datetime.datetime(2026, 9, 4, 16, 0)
        self.assertEqual(schedule.next_run_at('_t_workday', fri_evening),
                         datetime.datetime(2026, 9, 7, 15, 30))     # 跳到下周一
        sat = datetime.datetime(2026, 9, 5, 10, 0)
        self.assertEqual(schedule.next_run_at('_t_workday', sat),
                         datetime.datetime(2026, 9, 7, 15, 30))
        mon_at_time = datetime.datetime(2026, 9, 7, 15, 30)
        self.assertEqual(schedule.next_run_at('_t_workday', mon_at_time),
                         datetime.datetime(2026, 9, 8, 15, 30))     # 整点算已过，顺延下一班

    def test_daily_job_crosses_month(self):
        now = datetime.datetime(2026, 9, 30, 4, 0)
        self.assertEqual(schedule.next_run_at('nightly', now),
                         datetime.datetime(2026, 10, 1, 4, 0))


class WriteTest(ScheduleBase):
    def test_set_time_persists_and_reclaims_default(self):
        self.assertEqual(schedule.set_time('nightly', '04:05')['time'], '04:05')
        self.assertEqual(self._stored('nightly')['time'], '04:05')
        self.assertEqual(schedule.schedule_time('nightly'), '04:05')
        self.assertIsNotNone(schedule.next_run_at('nightly'))
        # 持久值优先于环境变量默认值：默认时刻只是"没改过时的回退"
        self.assertNotEqual(schedule.schedule_time('nightly'),
                            '%02d:%02d' % schedule.parse_time(config.NIGHTLY_TIME))

    def test_set_time_accepts_loose_input_and_normalizes(self):
        self.assertEqual(schedule.set_time('nightly', '9:5')['time'], '09:05')

    def test_bad_time_rejected_without_touching_state(self):
        for bad in ('', 'abc', '25:00', '03:70', '03', None, '03.30'):
            with self.assertRaises(ValueError, msg=f'{bad!r} 不该被收下'):
                schedule.set_time('nightly', bad)
        self.assertEqual(self._stored('nightly'), {})

    def test_set_enabled_persists_bool(self):
        task = schedule.set_enabled('android_keepalive', False)
        self.assertFalse(task['enabled'])
        self.assertIs(self._stored('android_keepalive')['enabled'], False)
        self.assertTrue(schedule.set_enabled('android_keepalive', True)['enabled'])

    def test_every_registered_job_defaults_enabled(self):
        """清单里不再有"出厂开关看环境变量"的特例：登记的任务出厂即启用。"""
        self.assertEqual([t['id'] for t in schedule.tasks() if not t['enabled']], [])
        for job_id in schedule.JOBS:
            self.assertTrue(schedule.is_enabled(job_id), job_id)

    def test_unknown_job_rejected_everywhere(self):
        for call in (lambda: schedule.set_enabled('nope', True),
                     lambda: schedule.set_time('nope', '03:30'),
                     lambda: schedule.run_now('nope'),
                     lambda: schedule.remove_task('nope'),
                     lambda: schedule.restore_task('nope')):
            with self.assertRaises(KeyError):
                call()
        self.assertIsNone(schedule.task('nope'))
        self.assertIsNone(schedule.next_run_at('nope'))


class RemoveTaskTest(ScheduleBase):
    """删除/恢复：任务定义在代码里删不掉，删的是这台守护的这条排班。"""

    def test_remove_wipes_personalization_and_stops_scheduling(self):
        schedule.set_time('android_keepalive', '04:40')
        schedule.set_enabled('android_keepalive', True)
        task = schedule.remove_task('android_keepalive')
        self.assertTrue(task['removed'])
        # 排班表里不再留它的行：删除凭据只在状态文件的 deleted 清单里记一个 id
        self.assertEqual(self._stored('android_keepalive'), {})
        self.assertIn('android_keepalive', schedule.deleted_ids())
        self.assertEqual(task['time'], schedule.JOBS['android_keepalive']['timeDefault'])
        self.assertIsNone(schedule.next_run_at('android_keepalive'))
        self.assertFalse(schedule.is_scheduled('android_keepalive'))
        # 清单接口与排班完全同步：删掉的任务不出现在 tasks[] 里
        self.assertNotIn('android_keepalive', [t['id'] for t in schedule.tasks()])
        self.assertNotIn('android_keepalive', [t['id'] for t in schedule.tasks_payload()['tasks']])

    def test_deleted_task_still_readable_and_restorable_by_id(self):
        """不在清单里，不等于查不到：详情接口按 id 点名仍可看，restore 也走 id。"""
        schedule.remove_task('android_keepalive')
        detail = schedule.task_detail('android_keepalive')
        self.assertTrue(detail['ok'])
        self.assertTrue(detail['task']['removed'])
        task = schedule.restore_task('android_keepalive')
        self.assertFalse(task['removed'])
        self.assertNotIn('android_keepalive', schedule.deleted_ids())
        self.assertIn('android_keepalive', [t['id'] for t in schedule.tasks()])

    def test_legacy_removed_stub_migrates_into_deleted_list(self):
        """老状态文件把删除写成 jobs 里的 {'removed': true} 存根：读时要挪进 deleted，别继续在排班表占一行。"""
        self.state.write_text(json.dumps({'version': 1, 'jobs': {
            'sentiment': {'removed': True},
            'nightly': {'time': '02:20', 'enabled': True, 'removed': False},
        }}), encoding='utf-8')
        self.assertTrue(schedule.is_removed('sentiment'))
        self.assertIn('sentiment', schedule.deleted_ids())
        self.assertNotIn('sentiment', [t['id'] for t in schedule.tasks()])
        self.assertFalse(schedule.is_removed('nightly'))
        self.assertEqual(schedule.schedule_time('nightly'), '02:20')      # 活行的配置照常留着
        self.assertNotIn('removed', schedule._load_doc()[0]['nightly'])   # 活行里不留半截删除标记
        # 下一次写盘就收敛：老存根消失、版本升到 2、deleted 落档
        schedule.set_time('nightly', '02:25')
        doc = json.loads(self.state.read_text(encoding='utf-8'))
        self.assertEqual(doc['version'], 2)
        self.assertEqual(doc['deleted'], ['sentiment'])
        self.assertNotIn('removed', doc['jobs']['nightly'])
        self.assertEqual(doc['jobs']['nightly']['time'], '02:25')
        self.assertNotIn('sentiment', doc['jobs'])

    def test_restore_returns_to_code_defaults(self):
        schedule.set_time('android_keepalive', '04:40')
        schedule.remove_task('android_keepalive')
        task = schedule.restore_task('android_keepalive')
        self.assertFalse(task['removed'])
        self.assertEqual(task['time'], schedule.JOBS['android_keepalive']['timeDefault'])
        self.assertIsInstance(schedule.next_run_at('android_keepalive'), datetime.datetime)
        self.assertTrue(schedule.is_scheduled('android_keepalive'))

    def test_restore_is_idempotent_on_live_task(self):
        before = schedule.task('nightly')
        after = schedule.restore_task('nightly')
        self.assertFalse(after['removed'])
        self.assertEqual(before['time'], after['time'])   # 没删过的任务恢复不该丢配置

    def test_removed_task_refuses_all_writes(self):
        self._add_job('_t_gone', lambda logger: {'ok': True})
        schedule.remove_task('_t_gone')
        for call in (lambda: schedule.set_enabled('_t_gone', True),
                     lambda: schedule.set_time('_t_gone', '05:00'),
                     lambda: schedule.run_now('_t_gone')):
            with self.assertRaises(ValueError):
                call()
        self.assertIsNone(self._stored('_t_gone').get('lastRunAt'))   # 拒绝的写操作没留下运行记录

    def test_removed_task_parks_its_schedule_thread(self):
        """已删除的任务线程只待命：既不跑启动补跑，也不跑计划班。"""
        calls = []
        self._add_job('_t_park', lambda logger: calls.append(1) or {'ok': True},
                      run_on_start=True)
        schedule.remove_task('_t_park')
        with mock.patch('guard.schedule._wait', return_value=True):
            schedule._job_loop('_t_park')
        self.assertEqual(calls, [])

    def test_disabled_but_not_removed_is_still_unscheduled(self):
        schedule.set_enabled('nightly', False)
        self.assertFalse(schedule.is_removed('nightly'))
        self.assertFalse(schedule.is_scheduled('nightly'))   # 停用与删除都不排班，区别只在清单标记


class RetireTest(ScheduleBase):
    """自毁型排班（早听只播到 12 号）：最后一天这一个班次跑完就摘掉，不留到明天空转。"""

    def test_retire_date_shows_in_task_and_label(self):
        task = schedule.task('morning_audio')
        self.assertEqual(task['retireDate'], config.MORNING_AUDIO_RETIRES_ON)
        self.assertIn('播完自毁', task['scheduleLabel'])

    def test_other_jobs_have_no_retire_date(self):
        self.assertIsNone(schedule.task('nightly')['retireDate'])
        self.assertNotIn('播完自毁', schedule.schedule_label('nightly'))

    def test_before_retire_day_nothing_happens(self):
        self._add_job('_t_retire', lambda logger: {'ok': True}, retires_on='2026-12-20')
        self.assertFalse(schedule._retire_if_due(
            '_t_retire', datetime.datetime(2026, 12, 11, 9, 30)))
        self.assertTrue(schedule.is_scheduled('_t_retire'))

    def test_retires_right_after_that_day_plays(self):
        """最后一天那一班跑完 → 下一轮判定即摘掉排班（不等第二天）。"""
        self._add_job('_t_retire2', lambda logger: {'ok': True}, retires_on='2026-12-12')
        with mock.patch.object(schedule, 'is_done_today', return_value=True):
            self.assertTrue(schedule._retire_if_due(
                '_t_retire2', datetime.datetime(2026, 12, 12, 9, 5)))
        self.assertTrue(schedule.is_removed('_t_retire2'))
        self.assertIsNone(schedule.next_run_at('_t_retire2'))

    def test_late_update_is_skipped_outside_window(self):
        """定点播报错过就不再补：过了 30 分钟窗口，_due_today 不成立。"""
        self._add_job('_t_late', lambda logger: {'ok': True}, retires_on='2099-01-01',
                      late_minutes=30)
        schedule.set_time('_t_late', '09:00')
        self.assertFalse(schedule._due_today(
            '_t_late', datetime.datetime(2026, 12, 6, 9, 40)))
        self.assertTrue(schedule._due_today(
            '_t_late', datetime.datetime(2026, 12, 6, 9, 20)))

    def test_past_retire_day_is_removed_even_if_never_ran(self):
        self._add_job('_t_retire3', lambda logger: {'ok': True}, retires_on='2026-12-05',
                      late_minutes=30)
        self.assertTrue(schedule._retire_if_due(
            '_t_retire3', datetime.datetime(2026, 12, 6, 9, 0)))
        self.assertTrue(schedule.is_removed('_t_retire3'))


class RunNowTest(ScheduleBase):
    def test_records_result_and_seconds(self):
        self._add_job('_t_ok', lambda logger: {'ok': True, 'result': '干完了'})
        out = schedule.run_now('_t_ok')
        self.assertTrue(out['ok'])
        self.assertEqual(out['result'], '干完了')
        self.assertIn('seconds', out)
        stored = self._stored('_t_ok')
        self.assertTrue(stored['lastOk'])
        self.assertEqual(stored['lastTrigger'], 'manual')
        self.assertEqual(stored['lastResult'], '干完了')
        self.assertLessEqual(abs(stored['lastRunAt'] - time.time() * 1000), 5000)

    def test_manual_run_ignores_disabled_switch(self):
        self._add_job('_t_off', lambda logger: {'ok': True})
        schedule.set_enabled('_t_off', False)
        self.assertTrue(schedule.run_now('_t_off')['ok'])
        self.assertIsNone(schedule.next_run_at('_t_off'))   # 停用依旧不会自动跑

    def test_manual_run_shares_lock_with_scheduled_run(self):
        """手动与定时共用一把任务锁：跑的时候锁必须已被持有，绝不双跑。"""
        box = {}

        def run(logger):
            job = schedule.JOBS['_t_lock']
            free = job['lock'].acquire(blocking=False)
            box['held'] = not free
            if free:
                job['lock'].release()
            return {'ok': True}

        self._add_job('_t_lock', run)
        schedule.run_now('_t_lock')
        self.assertTrue(box['held'])

    def test_exception_becomes_failed_run(self):
        def boom(logger):
            raise RuntimeError('炸了')
        self._add_job('_t_boom', boom)
        out = schedule.run_now('_t_boom')
        self.assertFalse(out['ok'])
        self.assertIn('炸了', out['result'])
        self.assertFalse(self._stored('_t_boom')['lastOk'])
        self.assertIn('炸了', schedule.task('_t_boom')['lastResult'])

    def test_retry_capped_by_max_retries(self):
        calls = []

        def always_fail(logger):
            calls.append(1)
            return {'ok': False, 'result': '抓取失败', 'retryIn': 1}

        self._add_job('_t_retry', always_fail, retry_in=99, max_retries=2)
        with mock.patch('guard.schedule._wait', return_value=False), \
             mock.patch('guard.schedule._invoke',
                        wraps=schedule._invoke) as inv:
            schedule._run_occurrence(schedule.JOBS['_t_retry'], 'schedule')
        self.assertEqual(len(calls), 3)      # 首跑 + 2 次重试
        self.assertEqual([c.args[1] for c in inv.call_args_list],
                         ['schedule', 'retry', 'retry'])

    def test_unbounded_retry_stops_on_shutdown_signal(self):
        calls = []

        def always_fail(logger):
            calls.append(1)
            return {'ok': False, 'retryIn': 1}

        self._add_job('_t_forever', always_fail, retry_in=600, max_retries=None)
        with mock.patch('guard.schedule._wait', return_value=True):
            schedule._run_occurrence(schedule.JOBS['_t_forever'], 'schedule')
        self.assertEqual(len(calls), 1)      # 停机信号一来就收手，不死循环

    def test_daily_jobs_cap_retries(self):
        # 签到已并入夜间链，跟链一起最多补 2 次；抓取类同样封顶，夜里不会没完没了打上游
        self.assertNotIn('frp88_checkin', schedule.JOBS)
        self.assertEqual(schedule.JOBS['nightly']['maxRetries'], 2)
        self.assertTrue(all(job['maxRetries'] is not None for job in schedule.JOBS.values()),
                        '排班任务都要封顶重试，夜里不能没完没了打上游')


class RunHistoryTest(ScheduleBase):
    """运行流水：给守护 App「点进任务看执行情况」用，只留最近若干条。"""

    def test_every_run_is_kept_newest_first(self):
        job = self._add_job('_t_hist', lambda logger: {'ok': True, 'result': '第 %d 次' % len(schedule.runs('_t_hist'))})
        for _ in range(3):
            schedule.run_now('_t_hist')
        history = schedule.runs('_t_hist')
        self.assertEqual([r['result'] for r in history], ['第 2 次', '第 1 次', '第 0 次'])
        self.assertTrue(all(r['ok'] and r['trigger'] == 'manual' for r in history))
        self.assertGreaterEqual(history[0]['at'], history[-1]['at'])   # 新→旧
        # 列表只给最后一次，详情才给全部
        self.assertEqual(schedule.task('_t_hist')['lastResult'], '第 2 次')
        detail = schedule.task_detail('_t_hist')
        self.assertEqual(detail['runStats'], {'kept': 3, 'ok': 3, 'fail': 0})

    def test_failures_are_recorded_too(self):
        self._add_job('_t_bad', lambda logger: {'ok': False, 'result': '上游 500 错误'})
        schedule.run_now('_t_bad')
        one = schedule.runs('_t_bad')[0]
        self.assertFalse(one['ok'])
        self.assertEqual(one['result'], '上游 500 错误')
        self.assertEqual(schedule.task_detail('_t_bad')['runStats'], {'kept': 1, 'ok': 0, 'fail': 1})

    def test_history_is_capped(self):
        self._add_job('_t_many', lambda logger: {'ok': True, 'result': 'x'})
        for _ in range(schedule.RUN_HISTORY_KEEP + 7):
            schedule.run_now('_t_many')
        history = schedule.runs('_t_many')
        self.assertEqual(len(history), schedule.RUN_HISTORY_KEEP)      # 不无限膨胀
        self.assertEqual(len(self._stored('_t_many')['runs']), schedule.RUN_HISTORY_KEEP)

    def test_long_result_is_trimmed(self):
        self._add_job('_t_long', lambda logger: {'ok': True, 'result': '长' * 500})
        schedule.run_now('_t_long')
        self.assertLessEqual(len(schedule.runs('_t_long')[0]['result']), 200)

    def test_detail_of_unknown_job_is_none(self):
        self.assertIsNone(schedule.task_detail('nope'))


class AdapterTest(ScheduleBase):
    """任务本体的归一化口径：签到幂等、失败可重试、异常不带走线程。"""

    def test_frp88_signed_is_done_unconfigured_waits_longer(self):
        with mock.patch('guard.schedule.frp88.tunnel_checkin',
                        return_value={'ok': True, 'signed': True, 'configured': True,
                                      'message': '今日已签到'}):
            out = schedule._normalize('frp88_checkin', schedule._run_frp88_checkin)
        self.assertTrue(out['ok'])
        self.assertIsNone(out['retryIn'])
        with mock.patch('guard.schedule.frp88.tunnel_checkin',
                        return_value={'ok': False, 'configured': False, 'message': '没配账号'}):
            out = schedule._normalize('frp88_checkin', schedule._run_frp88_checkin)
        self.assertFalse(out['ok'])
        self.assertEqual(out['retryIn'], 3600)

    def test_cleanup_reports_removed_count(self):
        with mock.patch('guard.schedule.cleanup.cleanup_tmp_once',
                        return_value={'removed': 3}):
            out = schedule._normalize('cleanup', schedule._run_cleanup)
        self.assertTrue(out['ok'])
        self.assertIn('3', out['result'])

    def test_non_dict_result_normalized(self):
        self.assertEqual(schedule._normalize('x', lambda logger: True)['ok'], True)
        self.assertEqual(schedule._normalize('x', lambda logger: None)['ok'], False)


class KeepaliveFallbackTest(ScheduleBase):
    """保活：设备在 adb 列表里假在线/干脆不见时，按配置 IP 走端口池直连。"""

    def _run(self, devices_after_connect=(), devices_start=(), probe_ok=True):
        state = {'devices': list(devices_start)}

        class FakeClient:
            @staticmethod
            def port_probe(host, port, timeout=1):
                return port == 38063 or probe_ok

            def autoconnect(self, force=False):
                return {'connected': [], 'results': [], 'scanned': 0}

            def connect_host(self, host, allow_scan=False):
                if allow_scan:
                    return {'connected': False}
                state['devices'] = [(host, 38063)]
                return {'connected': True, 'stage': 'port-pool', 'endpoint': f'{host}:38063'}

        class FakeTools:
            def run(self, binary, args, cwd, env, timeout):
                if args[:1] == ['disconnect']:
                    state['devices'] = []
                    return {'ok': True, 'stdout': ''}
                lines = ['List of devices attached'] + [
                    f'{host}:{port}\tdevice' for host, port in state['devices']]
                return {'ok': True, 'stdout': '\n'.join(lines) + '\n'}

            def _parse_adb_transports(self, stdout):
                return [line.split('\t')[0] for line in stdout.splitlines()[1:] if '\t' in line]

            def _wireless_autoconnect(self):
                return FakeClient()

        with mock.patch.object(config, 'ANDROID_KEEPALIVE_DEVICES',
                               (('平板', 'c43806ba', '192.168.1.64'),)), \
             mock.patch.object(schedule, '_lazy_tools', lambda: FakeTools()), \
             mock.patch.object(schedule, '_adb_key_vault', lambda logger: ''):
            return schedule._run_android_keepalive(mock.Mock())

    def test_host_fallback_when_device_missing(self):
        out = self._run(devices_start=())
        self.assertTrue(out['ok'])
        self.assertIn('平板', out['result'])

    def test_fake_online_transport_is_reconnected(self):
        # adb 列表里挂着传输但端口已死：先退旧连接，再按 IP 直连回来
        out = self._run(devices_start=[('192.168.1.64', 41467)], probe_ok=False)
        self.assertTrue(out['ok'])
        self.assertIn('平板', out['result'])


class KeepaliveOfflineTest(ScheduleBase):
    """手机离线是正常情况（2026-12-15 用户定）：重连尽力后仍不在线也不标红，只写离线说明。"""

    def tearDown(self):
        schedule._KEEPALIVE.clear()
        super().tearDown()

    def _run(self):
        class FakeClient:
            port_probe = staticmethod(lambda host, port, timeout=1: False)

            def autoconnect(self, force=False):
                return {'connected': [], 'results': [], 'scanned': 0}

            def connect_host(self, host, allow_scan=False):
                return {'connected': False, 'stage': 'port-pool'}

        class FakeTools:
            def run(self, binary, args, cwd, env, timeout):
                return {'ok': True, 'stdout': 'List of devices attached\n'}

            def _parse_adb_transports(self, stdout):
                return []

            def _wireless_autoconnect(self):
                return FakeClient()

        with mock.patch.object(config, 'ANDROID_KEEPALIVE_DEVICES',
                               (('手机', 'abc123', '192.168.1.65'),)), \
             mock.patch.object(schedule, '_lazy_tools', lambda: FakeTools()), \
             mock.patch.object(schedule, '_adb_key_vault', lambda logger: ''):
            return schedule._run_android_keepalive(mock.Mock())

    def test_offline_counts_as_success(self):
        out = self._run()
        self.assertTrue(out['ok'])
        self.assertIn('手机 离线', out['result'])

    def test_offline_does_not_redden_tunnel_task(self):
        with mock.patch.object(schedule, '_run_android_keepalive',
                               lambda logger: {'ok': True, 'result': '手机 离线'}), \
             mock.patch.object(schedule, '_run_tunnel_check',
                               lambda logger: {'ok': True, 'result': '隧道通畅'}):
            out = schedule._run_keepalive_tunnel(mock.Mock())
        self.assertTrue(out['ok'])
        self.assertEqual(out['result'], '手机 离线 · 隧道通畅')


class KeepalivePairingTest(ScheduleBase):
    """设备在线但证书被拒（2026-11-26 平板实录）：报"需要重新配对"，不再报"仍离线"、也不再扫端口。"""

    def tearDown(self):
        schedule._KEEPALIVE.clear()
        super().tearDown()

    def test_cert_refused_reports_pairing_and_skips_scan(self):
        scan_calls = []

        class FakeClient:
            port_probe = staticmethod(lambda host, port, timeout=1: True)

            def autoconnect(self, force=False):
                return {'connected': [], 'results': [], 'scanned': 0, 'needsPairing': False}

            def connect_host(self, host, allow_scan=False):
                if allow_scan:
                    scan_calls.append(host)
                return {'connected': False, 'stage': 'auth', 'needsPairing': True,
                        'reason': f'{host}:38063 端口可达但 adb 拒绝本机证书'}

        class FakeTools:
            def run(self, binary, args, cwd, env, timeout):
                return {'ok': True, 'stdout': 'List of devices attached\n'}

            def _parse_adb_transports(self, stdout):
                return []

            def _wireless_autoconnect(self):
                return FakeClient()

        with mock.patch.object(config, 'ANDROID_KEEPALIVE_DEVICES',
                               (('平板', 'c43806ba', '192.168.1.64'),)), \
             mock.patch.object(schedule, '_lazy_tools', lambda: FakeTools()), \
             mock.patch.object(schedule, '_adb_key_vault', lambda logger: ''):
            out = schedule._run_android_keepalive(mock.Mock())
        self.assertFalse(out['ok'])
        self.assertIn('平板 需要重新配对', out['result'])
        self.assertNotIn('仍离线', out['result'])
        self.assertEqual(scan_calls, [], '端口可达被拒证时全端口扫描没有意义')


class KeepaliveBackoffTest(ScheduleBase):
    """失败退避与自动信号闸门（2026-11-13 用户报"报警太多"后的收紧）。"""

    def tearDown(self):
        schedule._KEEPALIVE.clear()
        super().tearDown()

    def test_backoff_doubles_and_caps(self):
        f = schedule._keepalive_backoff_seconds
        self.assertEqual([f(n) for n in (1, 2, 3, 4, 5, 9)],
                         [900, 1800, 3600, 7200, 7200, 7200])

    def _gate(self, devices_online, cooling_until=0, probe_ok=True):
        class FakeClient:
            port_probe = staticmethod(lambda host, port, timeout=1: probe_ok)

        class FakeTools:
            def run(self, binary, args, cwd, env, timeout):
                lines = ['List of devices attached'] + (
                    ['192.168.1.64:33917\tdevice'] if devices_online else [])
                return {'ok': True, 'stdout': '\n'.join(lines) + '\n'}

            def _parse_adb_transports(self, stdout):
                return [l.split('\t')[0] for l in stdout.splitlines()[1:] if '\t' in l]

            def _wireless_autoconnect(self):
                return FakeClient()

        schedule._keepalive_note('192.168.1.64', nextRetryAt=cooling_until)
        with mock.patch.object(config, 'ANDROID_KEEPALIVE_DEVICES',
                               (('平板', 'c43806ba', '192.168.1.64'),)), \
             mock.patch.object(schedule, '_lazy_tools', lambda: FakeTools()):
            return schedule.keepalive_gate()

    def test_gate_skips_when_all_online(self):
        need, why = self._gate(devices_online=True)
        self.assertFalse(need)
        self.assertIn('都在线', why)

    def test_gate_skips_while_cooling(self):
        need, why = self._gate(devices_online=False, cooling_until=time.time() + 600)
        self.assertFalse(need)
        self.assertIn('冷却', why)

    def test_gate_allows_when_offline_and_not_cooling(self):
        need, _ = self._gate(devices_online=False, cooling_until=0)
        self.assertTrue(need)

    def test_gate_probes_stale_transport_instead_of_trusting_list(self):
        """闸门必须探端口：列表里挂着旧传输但端口已死（无线调试重开后换端口）时，
        只信列表就会一路回"设备都在线"，上线信号被吞、设备再也连不回来。"""
        need, why = self._gate(devices_online=True, probe_ok=False)
        self.assertTrue(need, '假在线要判成需要跑')
        self.assertEqual(why, '')

    def test_ai_flag_exposed_for_model_tasks(self):
        """AI 角标只给真要模型参与的班次（App 据此画「AI」标）。

        夜间链里只有记忆巩固每 7 天开一次只读会话，不天天用模型，所以整条链不打 AI 标
        （口径写在任务说明里）。
        """
        ai_ids = [t['id'] for t in schedule.tasks() if t.get('ai')]
        self.assertEqual(ai_ids, ['opencode_distill'])


if __name__ == '__main__':
    unittest.main()
