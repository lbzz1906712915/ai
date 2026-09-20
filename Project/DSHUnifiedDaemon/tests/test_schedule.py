"""schedule 统一调度器：排班计算、开关/点分持久化、手动运行与重试（全部离线，不碰 ~/.dsh）。"""
import datetime
import json
import pathlib
import tempfile
import time
import unittest
from unittest import mock

from unified_daemon import config, schedule


class ScheduleBase(unittest.TestCase):
    def setUp(self):
        self._tmp = pathlib.Path(tempfile.mkdtemp())
        self.state = self._tmp / 'schedule-state.json'
        patchers = [
            # 状态文件与签到记忆全部指到临时目录：测试既不改线上排班，也不被线上排班影响
            mock.patch.object(config, 'SCHEDULE_STATE_PATH', self.state),
            mock.patch.object(config, 'CHECKIN_STATE_FILE', self._tmp / 'checkin.json'),
            mock.patch.object(config, 'LEARNER_STATE_FILE', self._tmp / 'learner.json'),
            mock.patch('unified_daemon.schedule.log.get_logger', lambda: mock.Mock()),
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


class RegistrationTest(ScheduleBase):
    def test_five_jobs_registered_in_display_order(self):
        self.assertEqual([t['id'] for t in schedule.tasks()],
                         ['learner', 'sentiment', 'cleanup', 'frp88_checkin', 'meta_checkin'])

    def test_payload_shape(self):
        payload = schedule.tasks_payload()
        self.assertTrue(payload['ok'])
        self.assertIsInstance(payload['serverTime'], int)
        self.assertTrue(payload['timeZone'])
        first = payload['tasks'][0]
        for key in ('id', 'name', 'tag', 'purpose', 'enabled', 'time', 'scheduleLabel',
                    'nextRunAt', 'lastRunAt', 'lastOk', 'lastResult', 'runOnStart',
                    'timeEditable', 'doneToday', 'removed'):
            self.assertIn(key, first)

    def test_list_never_touches_upstream(self):
        """定时任务页必须秒开：列表接口只读本地状态，任何上游调用都不许发生。"""
        with mock.patch('unified_daemon.schedule.frp88.tunnel_checkin') as a, \
             mock.patch('unified_daemon.schedule.snapshot.meta_checkin') as b, \
             mock.patch('unified_daemon.schedule.sentiment_job.snapshot_once') as c, \
             mock.patch('unified_daemon.schedule.learner.run_once') as d, \
             mock.patch('unified_daemon.schedule.cleanup.cleanup_tmp_once') as e:
            schedule.tasks_payload()
        for m in (a, b, c, d, e):
            m.assert_not_called()

    def test_done_today_only_when_local(self):
        # 隧道签到看本地文件；元衡签到要登录才查得到，列表里必须是 null 而不是网络探测
        config.CHECKIN_STATE_FILE.write_text(
            json.dumps({'date': time.strftime('%Y-%m-%d')}), encoding='utf-8')
        tasks = {t['id']: t for t in schedule.tasks()}
        self.assertTrue(tasks['frp88_checkin']['doneToday'])
        self.assertIsNone(tasks['meta_checkin']['doneToday'])
        self.assertIsNone(tasks['cleanup']['doneToday'])

    def test_schedule_labels(self):
        self.assertTrue(schedule.schedule_label('learner').startswith('每天 '))
        self.assertTrue(schedule.schedule_label('sentiment').startswith('工作日 '))


class NextRunTest(ScheduleBase):
    def test_disabled_task_has_no_next_run(self):
        schedule.set_enabled('learner', False)
        self.assertIsNone(schedule.next_run_at('learner'))
        self.assertIsNone(schedule.seconds_to_next('learner'))
        schedule.set_enabled('learner', True)
        self.assertIsNotNone(schedule.next_run_at('learner'))

    def test_workday_jobs_skip_weekend(self):
        # 2026-09-04 周五、09-05 周六；情绪面默认工作日 15:30（临时状态文件里没设过 → 用默认）
        fri_afternoon = datetime.datetime(2026, 9, 4, 14, 0)
        self.assertEqual(schedule.next_run_at('sentiment', fri_afternoon),
                         datetime.datetime(2026, 9, 4, 15, 30))
        fri_evening = datetime.datetime(2026, 9, 4, 16, 0)
        self.assertEqual(schedule.next_run_at('sentiment', fri_evening),
                         datetime.datetime(2026, 9, 7, 15, 30))     # 跳到下周一
        sat = datetime.datetime(2026, 9, 5, 10, 0)
        self.assertEqual(schedule.next_run_at('sentiment', sat),
                         datetime.datetime(2026, 9, 7, 15, 30))
        mon_at_time = datetime.datetime(2026, 9, 7, 15, 30)
        self.assertEqual(schedule.next_run_at('sentiment', mon_at_time),
                         datetime.datetime(2026, 9, 8, 15, 30))     # 整点算已过，顺延下一班

    def test_daily_job_crosses_month(self):
        now = datetime.datetime(2026, 9, 30, 4, 0)
        self.assertEqual(schedule.next_run_at('learner', now),
                         datetime.datetime(2026, 10, 1, 3, 30))


class WriteTest(ScheduleBase):
    def test_set_time_persists_and_reclaims_default(self):
        self.assertEqual(schedule.set_time('cleanup', '04:05')['time'], '04:05')
        self.assertEqual(self._stored('cleanup')['time'], '04:05')
        self.assertEqual(schedule.schedule_time('cleanup'), '04:05')
        self.assertIsNotNone(schedule.next_run_at('cleanup'))
        # 持久值优先于环境变量默认值：默认时刻只是"没改过时的回退"
        self.assertNotEqual(schedule.schedule_time('cleanup'),
                            '%02d:%02d' % schedule.parse_time(config.CLEANUP_TIME))

    def test_set_time_accepts_loose_input_and_normalizes(self):
        self.assertEqual(schedule.set_time('cleanup', '9:5')['time'], '09:05')

    def test_bad_time_rejected_without_touching_state(self):
        for bad in ('', 'abc', '25:00', '03:70', '03', None, '03.30'):
            with self.assertRaises(ValueError, msg=f'{bad!r} 不该被收下'):
                schedule.set_time('cleanup', bad)
        self.assertEqual(self._stored('cleanup'), {})

    def test_set_enabled_persists_bool(self):
        task = schedule.set_enabled('sentiment', False)
        self.assertFalse(task['enabled'])
        self.assertIs(self._stored('sentiment')['enabled'], False)
        self.assertTrue(schedule.set_enabled('sentiment', True)['enabled'])

    def test_learner_default_follows_env_flag(self):
        with mock.patch.object(config, 'LEARNER_ENABLED', False):
            self.assertFalse(schedule.is_enabled('learner'))
            # 用户在 App 里打开过（持久值）就不再看环境变量
            schedule.set_enabled('learner', True)
            self.assertTrue(schedule.is_enabled('learner'))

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
        schedule.set_time('sentiment', '04:40')
        schedule.set_enabled('sentiment', True)
        task = schedule.remove_task('sentiment')
        self.assertTrue(task['removed'])
        self.assertEqual(self._stored('sentiment'), {'removed': True})   # 时刻/开关/运行记录全清
        self.assertEqual(task['time'], schedule.JOBS['sentiment']['timeDefault'])
        self.assertIsNone(schedule.next_run_at('sentiment'))
        self.assertFalse(schedule.is_scheduled('sentiment'))
        # 仍在清单里（守护侧留档 + restore 靠它认得这条），App 侧不显示已删除的行
        self.assertIn('sentiment', [t['id'] for t in schedule.tasks()])

    def test_restore_returns_to_code_defaults(self):
        schedule.set_time('sentiment', '04:40')
        schedule.remove_task('sentiment')
        task = schedule.restore_task('sentiment')
        self.assertFalse(task['removed'])
        self.assertEqual(task['time'], schedule.JOBS['sentiment']['timeDefault'])
        self.assertIsInstance(schedule.next_run_at('sentiment'), datetime.datetime)
        self.assertTrue(schedule.is_scheduled('sentiment'))

    def test_restore_is_idempotent_on_live_task(self):
        before = schedule.task('cleanup')
        after = schedule.restore_task('cleanup')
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
        with mock.patch('unified_daemon.schedule._wait', return_value=True):
            schedule._job_loop('_t_park')
        self.assertEqual(calls, [])

    def test_disabled_but_not_removed_is_still_unscheduled(self):
        schedule.set_enabled('cleanup', False)
        self.assertFalse(schedule.is_removed('cleanup'))
        self.assertFalse(schedule.is_scheduled('cleanup'))   # 停用与删除都不排班，区别只在清单标记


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
        with mock.patch('unified_daemon.schedule._wait', return_value=False), \
             mock.patch('unified_daemon.schedule._invoke',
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
        with mock.patch('unified_daemon.schedule._wait', return_value=True):
            schedule._run_occurrence(schedule.JOBS['_t_forever'], 'schedule')
        self.assertEqual(len(calls), 1)      # 停机信号一来就收手，不死循环

    def test_checkin_jobs_retry_until_signed(self):
        # 签到类要一直补到成功（旧循环就是这个口径），抓取类必须封顶，免得夜里没完没了打上游
        self.assertIsNone(schedule.JOBS['frp88_checkin']['maxRetries'])
        self.assertIsNone(schedule.JOBS['meta_checkin']['maxRetries'])
        self.assertEqual(schedule.JOBS['sentiment']['maxRetries'], 2)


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
        with mock.patch('unified_daemon.schedule.frp88.tunnel_checkin',
                        return_value={'ok': True, 'signed': True, 'configured': True,
                                      'message': '今日已签到'}):
            out = schedule._normalize('frp88_checkin', schedule._run_frp88_checkin)
        self.assertTrue(out['ok'])
        self.assertIsNone(out['retryIn'])
        with mock.patch('unified_daemon.schedule.frp88.tunnel_checkin',
                        return_value={'ok': False, 'configured': False, 'message': '没配账号'}):
            out = schedule._normalize('frp88_checkin', schedule._run_frp88_checkin)
        self.assertFalse(out['ok'])
        self.assertEqual(out['retryIn'], 3600)

    def test_meta_disabled_counts_as_done(self):
        with mock.patch('unified_daemon.schedule.snapshot.meta_checkin',
                        return_value={'ok': True, 'signed': False, 'disabled': True,
                                      'message': '站点已关闭签到'}):
            out = schedule._normalize('meta_checkin', schedule._run_meta_checkin)
        self.assertTrue(out['ok'])

    def test_cleanup_reports_removed_count(self):
        with mock.patch('unified_daemon.schedule.cleanup.cleanup_tmp_once',
                        return_value={'removed': 3}):
            out = schedule._normalize('cleanup', schedule._run_cleanup)
        self.assertTrue(out['ok'])
        self.assertIn('3', out['result'])

    def test_non_dict_result_normalized(self):
        self.assertEqual(schedule._normalize('x', lambda logger: True)['ok'], True)
        self.assertEqual(schedule._normalize('x', lambda logger: None)['ok'], False)


if __name__ == '__main__':
    unittest.main()
