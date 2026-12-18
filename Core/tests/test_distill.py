"""记忆精炼班次（guard/opencode_distill.py）：只提炼前一天及更早，原文超过两天才删。"""
import datetime
import unittest
from unittest import mock

from guard import opencode_distill as distill


def _sess(sid, day, messages=3):
    return {'id': sid, 'title': sid, 'layout': 'v2', 'messageCount': messages,
            'createdAt': f'{day}T10:00:00Z', 'updatedAt': f'{day}T11:00:00Z'}


def _days_ago(n):
    return (datetime.date.today() - datetime.timedelta(days=n)).isoformat()


class WindowTest(unittest.TestCase):
    def test_days_old_counts_calendar_days(self):
        self.assertEqual(distill._days_old(_days_ago(0)), 0)
        self.assertEqual(distill._days_old(_days_ago(1)), 1)
        self.assertEqual(distill._days_old(_days_ago(3)), 3)

    def test_missing_or_bad_day_is_treated_as_today(self):
        """拿不准就当最新：宁可晚一班，也不提前删掉今天的会话。"""
        self.assertEqual(distill._days_old(''), 0)
        self.assertEqual(distill._days_old('not-a-date'), 0)

    def test_session_day_prefers_updated(self):
        s = {'createdAt': '2026-12-01T10:00:00Z', 'updatedAt': '2026-12-03T09:00:00Z'}
        self.assertEqual(distill._session_day(s), '2026-12-03')

    def test_prompt_lists_session_ids_not_ledger_keys(self):
        """提示词只给会话 id，台账键/落账写法只由 SKILL.md 规定，避免两处口径冲突。"""
        prompt, _ = distill._build_prompt(
            [{'id': 'ses_abc123', 'ledgerKey': 'opencode-ses-abc123'}])
        self.assertIn('- ses_abc123', prompt)
        self.assertNotIn('opencode-ses-abc123', prompt)
        self.assertNotIn('台账键去掉 opencode- 前缀', prompt)

    def test_due_delete_only_after_two_days(self):
        """超过两天才删：今天、昨天都留着（侧栏归档窗口），昨天刚提炼的也不动。"""
        sessions = [_sess('s-today', _days_ago(0)), _sess('s-yday', _days_ago(1)),
                    _sess('s-two', _days_ago(2)), _sess('s-old', _days_ago(3))]
        ledger = {s['id']: {'at': 'x'} for s in sessions}
        due = distill._due_delete(sessions, ledger)
        self.assertEqual(sorted(due), ['s-old', 's-two'])

    def test_due_delete_requires_ledger_entry(self):
        """没提炼过的会话一条都不删：台账是唯一判据。"""
        sessions = [_sess('s-old', _days_ago(5))]
        self.assertEqual(distill._due_delete(sessions, {}), [])

    def test_ledger_older_than_session_is_not_covered(self):
        """提炼完又被续写：台账时间比最后更新时间早，就不算提炼完。"""
        s = _sess('s-yday', _days_ago(1))
        s['updatedAt'] = f'{_days_ago(1)}T20:00:00Z'
        stale = {'s-yday': {'at': f'{_days_ago(1)}T04:30:00Z'}}
        self.assertFalse(distill._covered(s, stale))
        self.assertEqual(distill._due_delete([s], stale), [])
        fresh = {'s-yday': {'at': f'{_days_ago(1)}T21:00:00Z'}}
        self.assertTrue(distill._covered(s, fresh))


class RunOnceTest(unittest.TestCase):
    """归档窗口：今天不动、昨天提炼后留着、超过两天的补删。"""

    def _run(self, sessions, ledger, after=None):
        logger = mock.Mock()
        ledger_map = dict(ledger)
        second = dict(after if after is not None else ledger_map)
        with mock.patch.object(distill.osessions, 'list_sessions', return_value=sessions), \
                mock.patch.object(distill, '_ledger_map', side_effect=[ledger_map, second]), \
                mock.patch.object(distill, '_busy_sessions', return_value=set()), \
                mock.patch.object(distill, '_delete_done',
                                  side_effect=lambda ids: (list(ids), [], [])) as deleter, \
                mock.patch.object(distill, '_build_prompt', return_value=('p', 1)), \
                mock.patch.object(distill, '_open_dedicated_session', return_value='ses_dedicated'), \
                mock.patch.object(distill, '_wait_turn', return_value=(True, 'idle')), \
                mock.patch.object(distill.osessions, 'delete_session',
                                  return_value={'deleted': True}), \
                mock.patch.object(distill.archive, 'ledger_prune', return_value={'pruned': 0}), \
                mock.patch.object(distill.memory, 'updated_on', return_value=['a.md']):
            out = distill.run_once(logger)
        return out, deleter, logger

    def test_today_is_never_distilled(self):
        today = _sess('s-today', _days_ago(0))
        out, deleter, _ = self._run([today], {})
        self.assertEqual(out['result'].count('今天的会话留到明晚'), 1)
        self.assertIn('落档 0 条记忆', out['result'])
        deleter.assert_not_called()

    def test_yesterday_is_distilled_but_kept_one_more_day(self):
        """昨天提炼完进归档，不当场删；超过两天那一班才删。"""
        yday = _sess('s-yday', _days_ago(1))
        # 模型这一班落了账
        out, deleter, _ = self._run([yday], {}, after={'s-yday': {'at': _days_ago(0)}})
        deleter.assert_not_called()
        self.assertIn('落档 1 条记忆', out['result'])
        self.assertIn('原文明晚进归档', out['result'])
        self.assertTrue(out['ok'], out)

    def test_leftover_from_last_night_is_cleaned_even_without_new_work(self):
        old = _sess('s-old', _days_ago(3))
        out, deleter, _ = self._run([old], {'s-old': {'at': _days_ago(1)}})
        deleter.assert_called_once_with(['s-old'])
        self.assertIn('1 条会话已删除', out['result'])
        self.assertTrue(out['ok'], out)

    def test_pending_session_keeps_source(self):
        yday = _sess('s-yday', _days_ago(1))
        out, deleter, _ = self._run([yday], {})
        deleter.assert_not_called()
        self.assertFalse(out['ok'], '没提炼完要让班次报不齐')
        self.assertIn('还没提炼完', out['result'])


class DedicatedSessionModelTest(unittest.TestCase):
    """专用会话的模型由候选链显式传入，不落到聊天页的当前选择。"""

    def test_passes_model_through(self):
        with mock.patch.object(distill.bridge, 'send_prompt',
                               return_value={'sessionId': 'ses_x'}) as sender:
            sid = distill._open_dedicated_session('hi', 'opencode-go', 'deepseek-v4.1-flash')
        self.assertEqual(sid, 'ses_x')
        kwargs = sender.call_args.kwargs
        self.assertEqual((kwargs['provider'], kwargs['model']),
                         ('opencode-go', 'deepseek-v4.1-flash'))


class FallbackModelTest(unittest.TestCase):
    """模型不可用就换下一档；已经提炼出东西了就不再往下换。"""

    def _run(self, models, turns, landed_after=None):
        yday = _sess('s-yday', _days_ago(1))
        logger = mock.Mock()
        used = []
        ledger = {}

        def fake_open(prompt, provider, model):
            used.append(f'{provider}/{model}')
            return f'ses_{len(used)}'

        def fake_wait(sid):
            idx = len(used) - 1
            if landed_after is not None and idx == landed_after:
                ledger['s-yday'] = {'at': _days_ago(0)}
            return turns[idx]

        with mock.patch.object(distill.config, 'OPENCODE_DISTILL_MODELS', models), \
                mock.patch.object(distill.osessions, 'list_sessions', return_value=[yday]), \
                mock.patch.object(distill, '_ledger_map', side_effect=lambda: dict(ledger)), \
                mock.patch.object(distill, '_busy_sessions', return_value=set()), \
                mock.patch.object(distill, '_build_prompt', return_value=('p', 1)), \
                mock.patch.object(distill, '_open_dedicated_session', side_effect=fake_open), \
                mock.patch.object(distill, '_wait_turn', side_effect=fake_wait), \
                mock.patch.object(distill.osessions, 'delete_session',
                                  return_value={'deleted': True}), \
                mock.patch.object(distill.archive, 'ledger_prune', return_value={'pruned': 0}), \
                mock.patch.object(distill.memory, 'updated_on', return_value=[]):
            out = distill.run_once(logger)
        return out, used

    def test_falls_back_when_model_unusable(self):
        out, used = self._run(('a/x', 'b/y'),
                              [(False, 'session.error'), (True, 'session.idle')],
                              landed_after=1)
        self.assertEqual(used, ['a/x', 'b/y'])
        self.assertTrue(out['ok'], out)
        self.assertIn('用 b/y', out['result'])

    def test_stops_switching_after_progress(self):
        """第一档其实能用，只是跑到一半断了：不换档，免得把已提炼的重做一遍。"""
        out, used = self._run(('a/x', 'b/y'), [(False, 'session.error')], landed_after=0)
        self.assertEqual(used, ['a/x'])
        self.assertFalse(out['ok'], out)


if __name__ == '__main__':
    unittest.main()
