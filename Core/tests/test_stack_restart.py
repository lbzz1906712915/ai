"""每日进程换新（2026-11-16 用户定）：serve 换新之后逐个换掉跑着旧代码的常驻进程。

守的三条口径，任何一条破了这里都要红：
- 顺序固定：serve 先，bridge → websearch → guard 依次；
- 单步失败只回报，不抛异常、不拦后面的步骤；
- 守护自换新必须过两道闸：编译自检不通过不换、别的任务在跑不换。
"""
import unittest
from unittest import mock

from guard import config, schedule


class StackRestartTest(unittest.TestCase):
    def setUp(self):
        self.real_restart_managed = schedule._restart_managed
        self.patches = [
            mock.patch.object(schedule.opencode_bridge, 'restart_serve',
                              lambda **kw: {'ok': True, 'result': 'serve 已换新 pid=100'}),
            mock.patch.object(schedule, '_restart_managed',
                              lambda name, wait_sec=20: (True, f'{name} pid=200')),
            mock.patch.object(schedule, '_guard_restart_deferred',
                              lambda logger: (True, '守护 5s 后由 launchd 换新')),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def test_runs_serve_then_each_target_in_order(self):
        calls = []
        with mock.patch.object(schedule.opencode_bridge, 'restart_serve',
                               lambda **kw: calls.append(('serve', kw)) or {'ok': True, 'result': 'ok'}), \
             mock.patch.object(schedule, '_restart_managed',
                               lambda name, wait_sec=20: calls.append(name) or (True, name)), \
             mock.patch.object(schedule, '_guard_restart_deferred',
                               lambda logger: calls.append('guard') or (True, 'guard')), \
             mock.patch.object(config, 'STACK_RESTART_TARGETS', ('bridge', 'websearch', 'guard')):
            out = schedule._run_stack_restart(mock.Mock())
        # 定时换新必须带 skip_if_busy：有会话在跑就跳过这一晚，不腰斩对话
        self.assertEqual(calls[0], ('serve', {'skip_if_busy': True}))
        self.assertEqual([c for c in calls[1:]], ['bridge', 'websearch', 'guard'])
        self.assertTrue(out['ok'])

    def test_guard_can_be_left_to_chain_tail(self):
        """夜间链里守护自己留到最后：include_guard=False 时只换 serve/bridge/websearch。"""
        calls = []
        with mock.patch.object(schedule.opencode_bridge, 'restart_serve',
                               lambda **kw: {'ok': True, 'result': 'ok'}), \
             mock.patch.object(schedule, '_restart_managed',
                               lambda name, wait_sec=20: calls.append(name) or (True, name)), \
             mock.patch.object(schedule, '_guard_restart_deferred') as guard, \
             mock.patch.object(config, 'STACK_RESTART_TARGETS', ('bridge', 'websearch', 'guard')):
            out = schedule._run_stack_restart(mock.Mock(), include_guard=False)
        self.assertEqual(calls, ['bridge', 'websearch'])
        guard.assert_not_called()
        self.assertTrue(out['ok'])

    def test_serve_failure_is_reported_and_rest_continue(self):
        with mock.patch.object(schedule.opencode_bridge, 'restart_serve',
                               lambda **kw: {'ok': False, 'result': '桥请求失败'}), \
             mock.patch.object(config, 'STACK_RESTART_TARGETS', ('bridge',)):
            out = schedule._run_stack_restart(mock.Mock())
        self.assertFalse(out['ok'])
        self.assertIn('桥请求失败', out['result'])
        self.assertIn('bridge pid=200', out['result'])

    def test_managed_service_that_never_gets_healthy_is_failure(self):
        with mock.patch.object(schedule.proc, 'stop_proc', lambda n: None), \
             mock.patch.object(schedule.proc, 'spawn', lambda n: None), \
             mock.patch.object(schedule.time, 'sleep', lambda s: None), \
             mock.patch.object(schedule.snapshot, 'snapshot',
                               lambda: {'services': {'bridge': {'running': False}}}):
            ok, note = self.real_restart_managed('bridge', wait_sec=0)
        self.assertFalse(ok)
        self.assertIn('未就绪', note)

    def test_busy_sessions_defer_then_force_on_last_try(self):
        """有会话在跑：不阻塞、返回未交差让夜间链稍后补跑；够三轮后照换。"""
        calls = []

        def restart(**kw):
            calls.append(kw.get('skip_if_busy'))
            if kw.get('skip_if_busy'):
                return {'ok': True, 'skipped': True, 'result': '有会话在跑（1 个），本轮不换新'}
            return {'ok': True, 'servePid': 100, 'result': 'serve 已换新 pid=100'}

        tries = [0]
        with mock.patch.object(schedule.opencode_bridge, 'restart_serve', restart), \
             mock.patch.object(schedule, '_busy_jobs', lambda exclude=(): []), \
             mock.patch.object(schedule, '_restart_tries', lambda: tries[0]), \
             mock.patch.object(schedule, '_bump_restart_tries', lambda: tries.__setitem__(0, tries[0] + 1)), \
             mock.patch.object(config, 'STACK_RESTART_TARGETS', ()):
            outs = [schedule._run_stack_restart(mock.Mock()) for _ in range(3)]
        # 前两轮避让，第三轮不再避让
        self.assertEqual(calls, [True, True, False])
        self.assertFalse(outs[0]['ok'])
        self.assertIn('稍后重试', outs[0]['result'])
        self.assertTrue(outs[2]['ok'])
        self.assertIn('serve 已换新', outs[2]['result'])

    def test_busy_jobs_never_force_a_restart(self):
        """别的定时任务在跑：不换、也不阻塞，绝不腰斩一班任务。"""
        served = []
        with mock.patch.object(schedule.opencode_bridge, 'restart_serve',
                               lambda **kw: served.append(kw) or {'ok': True}), \
             mock.patch.object(schedule, '_busy_jobs', lambda exclude=(): ['opencode_distill']), \
             mock.patch.object(schedule.time, 'sleep', lambda s: self.fail('不许阻塞等待')):
            out = schedule._run_stack_restart(mock.Mock())
        self.assertEqual(served, [])
        self.assertFalse(out['ok'])
        self.assertIn('稍后重试', out['result'])

    def test_busy_jobs_clearing_lets_the_restart_through(self):
        """任务跑完就照常换新：延后不是取消。"""
        served = []
        with mock.patch.object(schedule.opencode_bridge, 'restart_serve',
                               lambda **kw: served.append(kw) or {'ok': True, 'servePid': 7}), \
             mock.patch.object(schedule, '_busy_jobs', lambda exclude=(): []), \
             mock.patch.object(config, 'STACK_RESTART_TARGETS', ()):
            out = schedule._run_stack_restart(mock.Mock())
        self.assertEqual(len(served), 1)
        self.assertTrue(out['ok'])


class GuardSelfRestartTest(unittest.TestCase):
    """守护自己换新是唯一有可能把守护换死的动作，闸门必须机械可判。"""

    def test_compile_failure_skips_restart(self):
        done = mock.Mock(returncode=1, stderr='SyntaxError: bad', stdout='')
        with mock.patch.object(schedule.subprocess, 'run', return_value=done), \
             mock.patch.object(schedule.subprocess, 'Popen') as popen:
            ok, note = schedule._guard_restart_deferred(mock.Mock())
        self.assertFalse(ok)
        self.assertIn('编译不过', note)
        popen.assert_not_called()

    def test_busy_task_skips_restart(self):
        ok_run = mock.Mock(returncode=0, stderr='', stdout='')
        with mock.patch.object(schedule.subprocess, 'run', return_value=ok_run), \
             mock.patch.object(schedule.subprocess, 'Popen') as popen:
            schedule._register('_t_busy', '测试占位', '测试', '仅供测试',
                               lambda logger: {'ok': True}, '03:30')
            with schedule.JOBS['_t_busy']['lock']:
                ok, note = schedule._guard_restart_deferred(mock.Mock())
            schedule.JOBS.pop('_t_busy', None)
            schedule._ORDER.remove('_t_busy')
        self.assertFalse(ok)
        self.assertIn('另有任务在跑', note)
        popen.assert_not_called()

    def test_schedules_detached_kickstart(self):
        ok_run = mock.Mock(returncode=0, stderr='', stdout='')
        with mock.patch.object(schedule.subprocess, 'run', return_value=ok_run), \
             mock.patch.object(schedule.host, 'restart_daemon',
                               return_value=(True, '守护 3s 后由 launchd 换新')) as restart:
            ok, note = schedule._guard_restart_deferred(mock.Mock())
        self.assertTrue(ok)
        self.assertIn('launchd', note)
        self.assertEqual(restart.call_args.args[0], int(config.STACK_RESTART_SELF_DELAY_SEC))


if __name__ == '__main__':
    unittest.main()
