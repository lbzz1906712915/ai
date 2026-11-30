"""轮次提醒音：一轮只响一声、打断不响、快照补发不响（2026-11-28）。

用户报的现象是"任务没完成却连响好几声完成音"。实测口径：
引擎一轮任务里自动重试会把 `execution.failed → idle → retry → busy` 走好几遍，
按事件逐条响时整轮连响 7 声（Basso/Glass 交替）。所以这里钉死的是**轮次粒度**，
不是事件粒度——改回逐条响就该红。
"""
import json
import pathlib
import tempfile
import time
import unittest
from unittest import mock

from guard import chat_contract as cc
from guard import opencode_bridge
from guard import turn_chime


def _engine(kind, sid='ses_t1', **props):
    """构造一条引擎原始事件（走桥的真实翻译口径）。"""
    return {'type': kind, 'properties': {'sessionID': sid, **props}}


class TurnChimeTest(unittest.TestCase):
    GRACE = 0.15

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._file = pathlib.Path(self._tmp.name) / 'turn-chime-last.json'
        for p in (mock.patch.object(turn_chime, '_DEBOUNCE_FILE', self._file),
                  mock.patch.object(turn_chime, '_GRACE_SEC', self.GRACE),
                  mock.patch.object(turn_chime, '_DEBOUNCE_SEC', self.GRACE)):
            p.start()
            self.addCleanup(p.stop)
        self.plays = []
        p = mock.patch.object(turn_chime.platform, 'play_audio', self._play)
        p.start()
        self.addCleanup(p.stop)
        turn_chime._pending.clear()
        turn_chime._rung.clear()
        turn_chime._fused.clear()
        turn_chime._last.clear()
        turn_chime._status.clear()
        opencode_bridge._clear_abort('ses_t1')
        self.state = cc.ChatState()

    def _play(self, path):
        self.plays.append(path.rsplit('/', 1)[-1])
        return None

    def feed(self, engine_event, wait=0.0):
        """一条引擎事件 → 桥翻译 → 聊天契约归一 → 提醒音判定（与线上同一条链路）。"""
        line = b'data: ' + json.dumps(engine_event, ensure_ascii=False).encode()
        for raw in opencode_bridge._sse_rekey_line(line):
            body = raw.decode('utf-8').strip()
            if not body.startswith('data:'):
                continue
            for ev in self.state.normalize(json.loads(body[5:])):
                turn_chime.chime(ev)
        if wait:
            time.sleep(wait)

    def settle(self):
        """等确认窗口走完（多给几轮巡查的时间）。"""
        time.sleep(self.GRACE * 4)

    # -- 正常路径 --

    def test_one_turn_rings_once(self):
        self.feed(_engine('session.execution.started'), 0.05)
        self.feed(_engine('session.execution.succeeded'))
        self.settle()
        self.assertEqual(self.plays, ['Glass.aiff'])

    def test_retries_in_one_turn_ring_once(self):
        """一轮里失败重试三次再成功：整轮只响一声（修复前是 7 声）。

        这一串事件必须连着投递、不在中间停：测试把确认期压到 0.15 秒，
        中间每停 0.05 秒累计下来会超过窗口，错误音就先落地了（HEAD 版本跑十次
        会偶发一次），那是测试自己造出来的假象，不是口径问题。
        """
        self.feed(_engine('session.execution.started'))
        for _ in range(3):
            self.feed(_engine('session.execution.failed',
                              error={'name': 'ProviderError', 'message': 'rate limited'}))
            self.feed(_engine('session.retry.scheduled'))
            self.feed(_engine('session.execution.started'))
        self.feed(_engine('session.execution.succeeded'))
        self.settle()
        self.assertEqual(self.plays, ['Glass.aiff'])

    def test_failure_rings_error_only(self):
        """失败收尾：只响 Basso，不追加一声"完成"。"""
        self.feed(_engine('session.execution.started'), 0.05)
        self.feed(_engine('session.execution.failed',
                          error={'name': 'ProviderError', 'message': 'boom'}))
        self.settle()
        self.assertEqual(self.plays, ['Basso.aiff'])

    # -- 不该响的情况 --

    def test_interrupted_is_silent(self):
        """用户按停止：任务没完成，不能响完成音。"""
        self.feed(_engine('session.execution.started'), 0.05)
        self.feed(_engine('session.execution.interrupted'))
        self.settle()
        self.assertEqual(self.plays, [])

    def test_snapshot_idle_is_silent(self):
        """快照校准补出来的终态不是真收尾（App 每次回前台都会取快照）。"""
        self.state.normalize({'type': 'bridge.status.snapshot',
                              'properties': {'active': ['ses_t1'], 'pending': []}})
        out = self.state.normalize({'type': 'bridge.status.snapshot',
                                    'properties': {'active': [], 'pending': []}})
        self.assertEqual([e['status'] for e in out], ['idle'])
        for ev in out:
            turn_chime.chime(ev)
        self.settle()
        self.assertEqual(self.plays, [])

    def test_repeated_idle_in_same_turn_rings_once(self):
        """同一轮次的收尾事件隔开再来一条（重连补发/双路事件）：整轮仍只一声。"""
        self.feed(_engine('session.execution.started'), 0.05)
        self.feed(_engine('session.execution.succeeded'))
        self.settle()
        self.feed(_engine('session.execution.succeeded'))
        self.settle()
        self.assertEqual(self.plays, ['Glass.aiff'])

    def test_busy_during_grace_cancels(self):
        """收尾后马上又被拉起（自动重试/新一轮跟进）：那一声作废，只按最后结局响。"""
        self.feed(_engine('session.execution.started'), 0.05)
        self.feed(_engine('session.execution.succeeded'), 0.02)
        self.feed(_engine('session.retry.scheduled'), 0.02)
        self.feed(_engine('session.execution.started'), 0.02)
        self.feed(_engine('session.execution.succeeded'))
        self.settle()
        self.assertEqual(self.plays, ['Glass.aiff'])

    def test_interrupted_turn_rings_nothing(self):
        """真按停止的整条事件序列走一遍：一声都不响（尤其不能响完成音）。"""
        self.feed({'type': 'session.execution.started',
                   'properties': {'sessionID': 'ses_t1'}}, 0.05)
        self.feed({'type': 'session.step.failed',
                   'properties': {'sessionID': 'ses_t1',
                                  'error': {'type': 'aborted',
                                            'message': 'Step interrupted'}}})
        self.feed({'type': 'session.status',
                   'properties': {'sessionID': 'ses_t1',
                                  'status': {'type': 'idle'}}})
        self.feed({'type': 'session.idle', 'properties': {'sessionID': 'ses_t1'}})
        self.settle()
        self.assertEqual(self.plays, [])

    def test_subagent_session_is_silent(self):
        """subagent 子会话收尾不响（2026-11-30 用户报"任务结束前就提醒"）。

        实测：父会话 27.2s 才真收尾，子会话 9.1s 先 idle——子会话那一收尾若出声，
        就是"任务还没跑完先响了一声"。父子关系来自 session.created 的 parentID。
        """
        self.feed(_engine('session.created', sid='ses_kid',
                          parentID='ses_t1'), 0.05)
        self.feed(_engine('session.execution.started', sid='ses_kid'), 0.05)
        self.feed(_engine('session.execution.succeeded', sid='ses_kid'))
        self.settle()
        self.assertEqual(self.plays, [])
        # 父会话随后真收尾：这一声照响
        self.feed(_engine('session.execution.started'), 0.05)
        self.feed(_engine('session.execution.succeeded'))
        self.settle()
        self.assertEqual(self.plays, ['Glass.aiff'])

    def test_subagent_question_is_silent(self):
        """子会话把提问抛回父流程时也不响：那不是用户在等的那个问题。"""
        self.feed(_engine('session.created', sid='ses_kid',
                          parentID='ses_t1'), 0.05)
        self.feed(_engine('form.created', sid='ses_kid', form={
            'id': 'f9', 'sessionID': 'ses_kid', 'metadata': {'kind': 'question'},
            'fields': [{'key': 'k', 'title': '子问题', 'description': '选哪个？'}]}))
        self.settle()
        self.assertEqual(self.plays, [])

    def test_fused_turn_is_silent(self):
        """撞过执行熔断的轮次收尾不响（用户 2026-11-30「熔断续跑不提醒」）。

        实测：熔断只拦一次调用，引擎不发 execution.failed，模型在同一轮里接着干
        （status 一路 busy），最后才 idle。这一轮里已经有"被刹停"的提示，
        再响完成音等于把"停下来等裁决"报成"任务完成"。
        """
        self.feed(_engine('session.execution.started'), 0.05)
        turn_chime.chime({'sessionId': 'ses_t1', 'turnId': 'ses_t1#1',
                          'type': 'fuse', 'reason': '同一调用 120 秒内已重复 5 次'})
        self.feed(_engine('session.execution.succeeded'))
        self.settle()
        self.assertEqual(self.plays, [])

    def test_fuse_does_not_mute_next_turn(self):
        """熔断只静音它自己那一轮；用户下一轮正常跑完照响。"""
        self.feed(_engine('session.execution.started'), 0.05)
        turn_chime.chime({'sessionId': 'ses_t1', 'turnId': 'ses_t1#1',
                          'type': 'fuse', 'reason': '拦一次'})
        self.feed(_engine('session.execution.succeeded'))
        self.settle()
        self.assertEqual(self.plays, [])
        self.feed(_engine('session.execution.started'), 0.05)
        self.feed(_engine('session.execution.succeeded'))
        self.settle()
        self.assertEqual(self.plays, ['Glass.aiff'])

    def test_fused_turn_error_still_rings(self):
        """熔断那轮真出错：仍响 Basso——异常必须报，静音的只是"完成"。"""
        self.feed(_engine('session.execution.started'), 0.05)
        turn_chime.chime({'sessionId': 'ses_t1', 'turnId': 'ses_t1#1',
                          'type': 'fuse', 'reason': '拦一次'})
        self.feed(_engine('session.execution.failed',
                          error={'name': 'ProviderError', 'message': 'boom'}))
        self.settle()
        self.assertEqual(self.plays, ['Basso.aiff'])

    # -- 待答提醒 --

    def test_question_rings_attention_once(self):
        self.feed(_engine('session.execution.started'), 0.05)
        self.feed(_engine('form.created', form={
            'id': 'f1', 'sessionID': 'ses_t1', 'metadata': {'kind': 'question'},
            'fields': [{'key': 'k', 'title': '选一个', 'description': '你要哪个？'}]}))
        self.feed(_engine('form.created', form={
            'id': 'f1', 'sessionID': 'ses_t1', 'metadata': {'kind': 'question'},
            'fields': [{'key': 'k', 'title': '选一个', 'description': '你要哪个？'}]}))
        self.settle()
        self.assertEqual(self.plays, ['Ping.aiff'])


class AbortMarkTest(unittest.TestCase):
    """用户按停止：引擎发 step.failed{error.type=aborted} + 原生 idle，不发 execution.interrupted。

    实测口径（2026-11-28 真按停止抓的事件流），桥据此给随后的收尾打 reason=interrupted，
    提醒音才不会把"自己停掉的一轮"播成"任务完成"。
    """

    SID = 'ses_abort1'

    def setUp(self):
        opencode_bridge._clear_abort(self.SID)
        self.addCleanup(opencode_bridge._clear_abort, self.SID)

    def translate(self, ev):
        out = []
        for raw in opencode_bridge._sse_rekey_line(
                b'data: ' + json.dumps(ev, ensure_ascii=False).encode()):
            body = raw.decode('utf-8').strip()
            if body.startswith('data:'):
                out.append(json.loads(body[5:]))
        return out

    def _abort_step(self):
        self.translate({'type': 'session.step.failed', 'properties': {
            'sessionID': self.SID,
            'error': {'type': 'aborted', 'message': 'Step interrupted'}}})

    def test_aborted_step_marks_idle_as_interrupted(self):
        self._abort_step()
        for ev in ({'type': 'session.status', 'properties': {
                        'sessionID': self.SID, 'status': {'type': 'idle'}}},
                   {'type': 'session.idle', 'properties': {'sessionID': self.SID}}):
            out = self.translate(ev)
            self.assertEqual(out[0]['properties'].get('reason'), 'interrupted')

    def test_real_failure_is_not_marked_interrupted(self):
        self.translate({'type': 'session.step.failed', 'properties': {
            'sessionID': self.SID,
            'error': {'type': 'provider', 'message': 'rate limited'}}})
        out = self.translate({'type': 'session.idle',
                              'properties': {'sessionID': self.SID}})
        self.assertNotEqual(out[0]['properties'].get('reason'), 'interrupted')

    def test_next_busy_clears_abort_mark(self):
        """下一轮正常跑完后不能被上一轮的打断标记污染。"""
        self._abort_step()
        self.translate({'type': 'session.execution.started',
                        'properties': {'sessionID': self.SID}})
        out = self.translate({'type': 'session.idle',
                              'properties': {'sessionID': self.SID}})
        self.assertNotEqual(out[0]['properties'].get('reason'), 'interrupted')

    def test_busy_event_itself_not_marked(self):
        """打断标记只作用于 idle 收尾，busy 原样。"""
        self._abort_step()
        out = self.translate({'type': 'session.status', 'properties': {
            'sessionID': self.SID, 'status': {'type': 'busy'}}})
        self.assertNotIn('reason', out[0]['properties'])


if __name__ == '__main__':
    unittest.main()
