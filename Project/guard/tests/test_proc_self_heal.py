"""托管服务自愈策略单测：异常断开按 5s→15s→45s… 递进重试，次数用尽才放弃（proc._supervise）。

口径见 config.SELF_HEAL_* 与 guard/proc.py 的 _supervise。
监督线程内部会调用 proc.spawn，所以"只尝试几次"按 proc.spawn 计数，
不打底层 _spawn_unlocked（那会绕过放弃标记的撤销逻辑，测不到真实路径）。
"""
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from guard import config, proc, runtime

NAME = 'practice'


class FakeClock:
    """假时钟：sleep 不真等，只把时间往前推；推够步数就让守护进入停机，结束监督线程。"""

    def __init__(self, max_sleeps=200):
        self.now = 1_000_000.0
        self.sleeps = []
        self.max_sleeps = max_sleeps

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds
        if len(self.sleeps) >= self.max_sleeps:
            runtime.STOPPING = True

    def strftime(self, fmt):
        """监督线程会格式化时间戳，假时钟也得能回答，否则测试里线程直接死掉。"""
        import time as real_time
        return real_time.strftime(fmt, real_time.localtime(self.now))


class DeadProc:
    """非 Popen 的假实例（ExistingProcess 形状）：到点即认为已退出。"""

    def __init__(self, clock, alive_for=0.0):
        self.clock = clock
        self.pid = 424242
        self.deadline = clock.time() + alive_for

    def poll(self):
        return None if self.clock.time() < self.deadline else 1

    def wait(self, timeout=None):
        return 1


class SelfHealTest(unittest.TestCase):
    def setUp(self):
        self.saved = {
            'PROCS': dict(runtime.PROCS), 'LOG_HANDLES': dict(runtime.LOG_HANDLES),
            'MANUAL_STOP': set(runtime.MANUAL_STOP), 'AUTO_RELAUNCH': runtime.AUTO_RELAUNCH,
            'GIVEUP': set(runtime.SELF_HEAL_GIVEUP), 'INFO': dict(runtime.SELF_HEAL_INFO),
            'STOPPING': runtime.STOPPING,
        }
        runtime.PROCS.clear()
        runtime.LOG_HANDLES.clear()
        runtime.MANUAL_STOP.clear()
        runtime.SELF_HEAL_GIVEUP.clear()
        runtime.SELF_HEAL_INFO.clear()
        runtime.STOPPING = False
        runtime.AUTO_RELAUNCH = True
        self.clock = FakeClock()
        self.tmp = TemporaryDirectory()

    def tearDown(self):
        runtime.STOPPING = True
        if getattr(self, 'thread', None) is not None:
            self.thread.join(timeout=5)
        runtime.PROCS.clear()
        runtime.PROCS.update(self.saved['PROCS'])
        runtime.LOG_HANDLES.clear()
        runtime.LOG_HANDLES.update(self.saved['LOG_HANDLES'])
        runtime.MANUAL_STOP.clear()
        runtime.MANUAL_STOP.update(self.saved['MANUAL_STOP'])
        runtime.AUTO_RELAUNCH = self.saved['AUTO_RELAUNCH']
        runtime.STOPPING = self.saved['STOPPING']
        runtime.SELF_HEAL_GIVEUP.clear()
        runtime.SELF_HEAL_GIVEUP.update(self.saved['GIVEUP'])
        runtime.SELF_HEAL_INFO.clear()
        runtime.SELF_HEAL_INFO.update(self.saved['INFO'])
        self.tmp.cleanup()

    def _run_supervisor(self, spawn_impl):
        """在监督线程里跑一轮策略；spawn_impl 记录每次拉起尝试，假时钟自动收尾。"""
        calls = []
        with mock.patch.object(proc, 'time', self.clock), \
                mock.patch.object(proc, 'spawn', side_effect=spawn_impl(calls)):
            self.thread = threading.Thread(target=proc._supervise, args=(NAME,))
            self.thread.start()
            self.thread.join(timeout=10)
        self.assertFalse(self.thread.is_alive(), '监督线程应在停机后退出')
        return calls

    def test_abnormal_exit_backs_off_until_attempts_exhausted(self):
        """异常断开：5s→15s→45s→135s→300s 递进重试，第 5 次仍立刻退出才放弃。"""
        def impl(calls):
            def spawn(name):
                calls.append(name)
                runtime.PROCS[name] = DeadProc(self.clock)  # 拉起来就死
            return spawn

        calls = self._run_supervisor(impl)
        expected = 1 + config.SELF_HEAL_MAX_ATTEMPTS      # 首次拉起 + 5 次重试
        self.assertEqual(len(calls), expected, '次数用尽后不该再自动拉起')
        self.assertEqual(self.clock.sleeps[:config.SELF_HEAL_MAX_ATTEMPTS],
                         [5, 15, 45, 135, 300], '等待间隔要逐次递增到上限')
        self.assertIn(NAME, runtime.SELF_HEAL_GIVEUP)
        self.assertIn('都没能稳住', runtime.SELF_HEAL_INFO[NAME]['reason'])
        self.assertEqual(runtime.SELF_HEAL_INFO[NAME]['attempt'], config.SELF_HEAL_MAX_ATTEMPTS)

    def test_spawn_error_also_backs_off(self):
        """启动就抛错＝拉不起：同样按递进间隔重试，次数用尽才放弃。"""
        def impl(calls):
            def spawn(name):
                calls.append(name)
                raise OSError('executable not found')
            return spawn

        calls = self._run_supervisor(impl)
        self.assertEqual(len(calls), 1 + config.SELF_HEAL_MAX_ATTEMPTS)
        self.assertIn(NAME, runtime.SELF_HEAL_GIVEUP)
        self.assertIn('均启动失败', runtime.SELF_HEAL_INFO[NAME]['reason'])

    def test_stable_after_retry_earns_a_fresh_round(self):
        """重试后稳定跑过 SELF_HEAL_STABLE_SEC 再断，算新一轮故障，档位归零重新递进。"""
        def impl(calls):
            def spawn(name):
                calls.append(name)
                alive = config.SELF_HEAL_STABLE_SEC + 10 if len(calls) == 2 else 0
                runtime.PROCS[name] = DeadProc(self.clock, alive_for=alive)
            return spawn

        calls = self._run_supervisor(impl)
        self.assertEqual(len(calls), 2 + config.SELF_HEAL_MAX_ATTEMPTS,
                         '稳定后的第二次故障要重新给满一轮重试')
        self.assertIn(NAME, runtime.SELF_HEAL_GIVEUP)

    def test_self_heal_events_visible_in_daemon_log(self):
        """自愈动态要落进 8888 接口日志：App 的守护日志页才能看见「第几次、隔多久」。"""
        logs = Path(self.tmp.name) / 'api-logs'
        logs.mkdir()

        def impl(calls):
            def spawn(name):
                calls.append(name)
                runtime.PROCS[name] = DeadProc(self.clock)
            return spawn

        with mock.patch.object(config, 'API_LOGS', logs):
            self._run_supervisor(impl)
        body = (logs / f'{config.CONTROL_PORT}.log').read_text(encoding='utf-8')
        self.assertIn('[守护程序]', body)
        self.assertIn('第 1 次拉起', body)
        self.assertIn('300 秒', body)
        self.assertIn('放弃自动拉起', body)

    def test_delay_sequence_is_capped(self):
        """递进间隔：5/15/45/135/300，超过上限一律 300。"""
        self.assertEqual([proc._self_heal_delay(n) for n in range(1, 8)],
                         [5, 15, 45, 135, 300, 300, 300])

    def test_give_up_parks_without_touching_spawn(self):
        """放弃后监督线程只挂起：不再打 spawn，也不抹掉放弃标记。"""
        self.clock.max_sleeps = 20
        runtime.SELF_HEAL_GIVEUP.add(NAME)

        def impl(calls):
            def spawn(name):
                calls.append(name)
            return spawn

        calls = self._run_supervisor(impl)
        self.assertEqual(calls, [])
        self.assertIn(NAME, runtime.SELF_HEAL_GIVEUP)

    def test_manual_stop_and_switch_off_are_not_failures(self):
        """手动停止/关总开关期间的退出不是故障：不立放弃标记，监督线程只挂起等待启动指令。"""
        runtime.MANUAL_STOP.add(NAME)

        def impl(calls):
            def spawn(name):
                calls.append(name)
                runtime.PROCS[name] = DeadProc(self.clock)
            return spawn

        calls = self._run_supervisor(impl)
        self.assertNotIn(NAME, runtime.SELF_HEAL_GIVEUP)
        self.assertEqual(runtime.SELF_HEAL_INFO, {})
        # keep_down 分支会先立 MANUAL_STOP 再挂起等待，挂起循环只睡不拉，故一次都没 spawn
        self.assertEqual(calls, [])

    def test_explicit_start_and_relaunch_toggle_clear_give_up(self):
        """撤销放弃只有两条显式路：start/restart（spawn）与重开自动拉起总开关。"""
        runtime.SELF_HEAL_GIVEUP.add(NAME)
        runtime.SELF_HEAL_INFO[NAME] = {'reason': 'x', 'at': 'y'}
        with mock.patch.object(proc, '_spawn_unlocked', return_value=None):
            proc.spawn(NAME)
        self.assertNotIn(NAME, runtime.SELF_HEAL_GIVEUP)
        self.assertNotIn(NAME, runtime.SELF_HEAL_INFO)

        runtime.SELF_HEAL_GIVEUP.add(NAME)
        runtime.SELF_HEAL_INFO[NAME] = {'reason': 'x', 'at': 'y'}
        with mock.patch.object(proc, '_spawn_unlocked', return_value=None), \
                mock.patch.object(proc, 'AUTO_RELAUNCH_FILE', Path(self.tmp.name) / 'auto-relaunch.json'):
            self.assertTrue(proc.set_auto_relaunch(True))
        self.assertNotIn(NAME, runtime.SELF_HEAL_GIVEUP)
        self.assertNotIn(NAME, runtime.SELF_HEAL_INFO)


if __name__ == '__main__':
    unittest.main()
