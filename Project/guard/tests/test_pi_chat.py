"""pi_chat 桥的对话轮契约：退出条件与工具事件映射。

2026-10-28 事故复盘：pi 的 prompt 响应秒回 disposition:started（只代表受理），
旧循环把"响应已回 + 5 秒无事件"当轮次结束，工具执行/模型思考的静默期会提前
发 done，App 显示"（本轮没有回复）"而 pi 还在跑。轮次结束的唯一权威信号是
agent_settled——本文件用假桥把这条钉死。
"""
import queue
import threading
import time
import unittest
from unittest import mock

from guard import pi_chat


class FakeBridge:
    """只喂脚本化事件的假桥：send_command 一律成功，prompt 秒回 started。

    events 支持两种形态：一维事件列表（一次 prompt 全喂完）；二维列表（每次 prompt
    喂一组，用来自动续跑场景——续跑时守护会再发一条 prompt）。
    """

    def __init__(self, events, idle_before_settled=0.3):
        self._prompt_lock = threading.Lock()
        self._q = queue.Queue()
        if events and isinstance(events[0], list):
            self._batches = [list(b) for b in events]
        else:
            self._batches = [list(events)]
        self.prompts = []          # 每次 prompt 的 message 原文，供断言续跑文本
        self._idle = idle_before_settled

    def _feed(self, batch):
        for ev in batch:
            if isinstance(ev, dict) and ev.get('type') == 'sleep':
                threading.Event().wait(self._idle)
                continue
            self._q.put(ev)

    def ensure(self):
        pass

    def send_command(self, obj, timeout):
        if obj.get('type') == 'prompt':
            self.prompts.append(obj.get('message'))
            batch = self._batches.pop(0) if self._batches else []
            threading.Thread(target=self._feed, args=(batch,), daemon=True).start()
            return {'disposition': 'started'}
        return {}

    def subscribe(self):
        return self._q

    def unsubscribe(self, q):
        pass


def _run_prompt(events, bridge=None):
    out = []
    bridge = bridge or FakeBridge(events)
    with mock.patch.object(pi_chat, '_bridge', bridge), \
            mock.patch.object(pi_chat, 'IDLE_PING', 0.05), \
            mock.patch.object(pi_chat, '_find_session_file',
                              lambda sid: __file__):
        for ev in pi_chat.prompt('sid-1', '你好'):
            out.append((ev[0], ev[1]))
            if ev[0] in ('done', 'error'):
                break
    return out


class PromptLoopTest(unittest.TestCase):
    def test_idle_gap_does_not_end_turn(self):
        """受理响应秒回后事件流静默（工具执行中）：不能提前 done，要等 agent_settled。"""
        events = [
            {'type': 'tool_execution_start', 'toolName': 'bash',
             'args': {'command': 'sleep 10'}},
            {'type': 'sleep'},  # 静默期：旧循环在这里就会提前发 done
            {'type': 'tool_execution_end', 'toolName': 'bash', 'isError': False},
            {'type': 'agent_settled'},
        ]
        out = _run_prompt(events)
        self.assertEqual(out[-1][0], 'done')
        self.assertEqual(out[-1][1].get('stopReason'), 'started')
        kinds = [k for k, _ in out]
        self.assertEqual(kinds.count('tool'), 2)
        self.assertNotIn('error', kinds)

    def test_error_response_fails_fast(self):
        """受理失败（send_command 抛错进 holder['error']）：立刻报错，不空等 600 秒。"""
        bridge = FakeBridge([])
        with mock.patch.object(bridge, 'send_command',
                               side_effect=pi_chat.PiChatError('prompt 被拒绝')):
            out = _run_prompt([], bridge=bridge)
        self.assertEqual(out[-1][0], 'error')
        self.assertIn('被拒绝', out[-1][1]['message'])

    def test_process_exit_raises(self):
        """订阅队列收到 None（进程退出哨兵）：转 error 事件。"""
        out = _run_prompt([None])
        self.assertEqual(out[-1][0], 'error')

    def test_length_stop_auto_continues(self):
        """输出触顶（stopReason='length'）自然收尾：自动续跑同一轮，不把半截活当完成。"""
        truncated = [
            {'type': 'message_end', 'message': {
                'role': 'assistant', 'stopReason': 'length',
                'content': [{'type': 'text', 'text': '半截'}]}},
            {'type': 'agent_settled'},
        ]
        finished = [
            {'type': 'message_end', 'message': {
                'role': 'assistant', 'stopReason': 'stop',
                'content': [{'type': 'text', 'text': '收尾'}]}},
            {'type': 'agent_settled'},
        ]
        bridge = FakeBridge([truncated, finished])
        out = _run_prompt([], bridge=bridge)
        self.assertEqual(out[-1][0], 'done')
        self.assertEqual(out[-1][1].get('stopReason'), 'started')  # 续跑后正常收尾
        self.assertEqual(len(bridge.prompts), 2)                   # 一条原文 + 一条续跑
        self.assertIn('自动续跑', bridge.prompts[-1])

    def test_length_exhausted_reports_length(self):
        """续跑次数用尽仍触顶：done 如实标 length，不谎报自然结束。"""
        truncated = [
            {'type': 'message_end', 'message': {
                'role': 'assistant', 'stopReason': 'length',
                'content': [{'type': 'text', 'text': '…'}]}},
            {'type': 'agent_settled'},
        ]
        bridge = FakeBridge([truncated] * (1 + pi_chat.CONTINUE_MAX))
        out = _run_prompt([], bridge=bridge)
        self.assertEqual(out[-1][0], 'done')
        self.assertEqual(out[-1][1].get('stopReason'), 'length')
        self.assertEqual(len(bridge.prompts), 1 + pi_chat.CONTINUE_MAX)


class MapEventTest(unittest.TestCase):
    def test_tool_start_maps_chinese_title_and_detail(self):
        evs = pi_chat._map_event({'type': 'tool_execution_start', 'toolName': 'read',
                                  'args': {'path': '/tmp/a.md'}})
        self.assertEqual(evs, [('tool', {'title': '读取文件', 'name': 'read',
                                         'detail': '/tmp/a.md', 'status': 'started'})])

    def test_tool_end_maps_status_only(self):
        evs = pi_chat._map_event({'type': 'tool_execution_end', 'toolName': 'edit',
                                  'result': {}, 'isError': True})
        self.assertEqual(evs[0][1]['title'], '修改文件')
        self.assertEqual(evs[0][1]['status'], 'error')

    def test_unknown_tool_keeps_raw_name(self):
        evs = pi_chat._map_event({'type': 'tool_execution_start', 'toolName': 'deploy',
                                  'args': {}})
        self.assertEqual(evs[0][1]['title'], 'deploy')
        self.assertEqual(evs[0][1]['detail'], '')

    def test_guard_hub_tool_translated(self):
        """守护中枢 MCP 工具：剥前缀译中文并保留接口原名，检索词从嵌套 search.q 里取。"""
        evs = pi_chat._map_event({'type': 'tool_execution_start',
                                  'toolName': 'mcp__guard_hub__guard_memory_search',
                                  'args': {'kind': 'search', 'search': {'q': '红线'}}})
        self.assertEqual(evs[0][1]['title'], '检索记忆（guard_memory_search）')
        self.assertEqual(evs[0][1]['detail'], '红线')
        self.assertEqual(pi_chat._tool_title('mcp__guard_hub__unknown_tool'), 'unknown_tool')


class SessionHistoryTest(unittest.TestCase):
    """历史回放：思考与工具调用必须随会话文件一起返回（行格式与流式一致）。"""

    def _write_session(self, entries):
        import json, os, tempfile
        fd, path = tempfile.mkstemp(suffix='_sid-1.jsonl')
        with os.fdopen(fd, 'w', encoding='utf-8') as fh:
            for e in entries:
                fh.write(json.dumps(e, ensure_ascii=False) + '\n')
        self.addCleanup(os.unlink, path)
        import pathlib
        with mock.patch.object(pi_chat, '_iter_session_files',
                               lambda: [pathlib.Path(path)]):
            return pi_chat.get_session('sid-1')

    def test_thought_and_tool_replayed_with_status(self):
        data = self._write_session([
            {'type': 'session', 'id': 'sid-1'},
            {'type': 'message', 'message': {'role': 'user', 'timestamp': 1,
             'content': [{'type': 'text', 'text': '查一下'}]}},
            {'type': 'message', 'message': {'role': 'assistant', 'timestamp': 2, 'content': [
                {'type': 'thinking', 'thinking': '先看目录'},
                {'type': 'toolCall', 'id': 'c1', 'name': 'ls', 'arguments': {'path': '/x'}},
                {'type': 'toolCall', 'id': 'c2', 'name': 'bash',
                 'arguments': {'command': 'echo hi'}},
                {'type': 'text', 'text': '结果如下'}]}},
            {'type': 'message', 'message': {'role': 'toolResult', 'toolCallId': 'c1',
             'isError': False, 'content': 'ok'}},
            {'type': 'message', 'message': {'role': 'toolResult', 'toolCallId': 'c2',
             'isError': True, 'content': 'boom'}},
        ])
        roles = [m['role'] for m in data['messages']]
        self.assertEqual(roles, ['user', 'thought', 'tool', 'assistant'])
        self.assertEqual(data['messages'][1]['text'], '先看目录')
        tool = data['messages'][2]['text']
        self.assertIn('⚙ 列目录：/x · 完成', tool)
        self.assertIn('⚙ 执行命令：echo hi · 出错', tool)

    def test_assistant_without_text_still_emits_records(self):
        data = self._write_session([
            {'type': 'session', 'id': 'sid-1'},
            {'type': 'message', 'message': {'role': 'assistant', 'timestamp': 2, 'content': [
                {'type': 'toolCall', 'id': 'c1', 'name': 'grep',
                 'arguments': {'pattern': 'foo'}}]}},
            {'type': 'message', 'message': {'role': 'toolResult', 'toolCallId': 'c1',
             'isError': False, 'content': 'hit'}},
        ])
        self.assertEqual([m['role'] for m in data['messages']], ['tool'])
        self.assertIn('⚙ 搜索内容：foo · 完成', data['messages'][0]['text'])


class TurnBufferTest(unittest.TestCase):
    """轮次缓冲（断线续传的地基）：start_turn 后台落缓冲、tail_turn 按 seq 重放并等新事件。"""

    def test_replay_after_seq_skips_ping(self):
        """缓冲重放 after 语义：seq 从 1 连续注入 data；ping 不入缓冲不占号；after 之前不重放。"""
        events = [('session', {'sessionId': 'sid-1'}),
                  ('delta', {'text': 'a'}),
                  ('ping', {}),  # 心跳不该进缓冲
                  ('delta', {'text': 'b'}),
                  ('done', {'stopReason': 'started', 'sessionId': 'sid-1'})]

        def fake_prompt(session_id, text, provider=None, model=None):
            yield from events

        with mock.patch.object(pi_chat, 'prompt', fake_prompt):
            tid = pi_chat.start_turn('sid-1', '你好')
            turn = pi_chat.get_turn(tid)
            deadline = time.monotonic() + 5
            while not turn.finished and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertTrue(turn.finished, '轮次应在超时前进入终态')
            full = list(pi_chat.tail_turn(tid, 0))
            self.assertEqual([e[0] for e in full], ['session', 'delta', 'delta', 'done'])
            self.assertEqual([e[1]['seq'] for e in full], [1, 2, 3, 4])
            tail = list(pi_chat.tail_turn(tid, 2))  # after=2：只重放 seq>2
            self.assertEqual([e[0] for e in tail], ['delta', 'done'])
            self.assertEqual([e[1]['seq'] for e in tail], [3, 4])

    def test_generator_exception_appends_error(self):
        """生成器抛异常：终态 error 事件（带 message 与 seq）入缓冲，tail 能取到并退出。"""
        def bad_prompt(session_id, text, provider=None, model=None):
            yield ('delta', {'text': '半句'})
            raise RuntimeError('桥炸了')

        with mock.patch.object(pi_chat, 'prompt', bad_prompt):
            tid = pi_chat.start_turn('sid-1', '你好')
            out = list(pi_chat.tail_turn(tid, 0))
        self.assertEqual([e[0] for e in out], ['delta', 'error'])
        self.assertEqual(out[-1][1]['seq'], 2)
        self.assertIn('桥炸了', out[-1][1]['message'])

    def test_tail_blocks_until_terminal_then_exits(self):
        """tail 挂在轮次未完时：等新事件，收到终态即退出（生成器耗尽，不悬挂）。"""
        release = threading.Event()

        def slow_prompt(session_id, text, provider=None, model=None):
            yield ('session', {'sessionId': 'sid-1'})
            release.wait(timeout=5)
            yield ('done', {'stopReason': 'settled', 'sessionId': 'sid-1'})

        with mock.patch.object(pi_chat, 'prompt', slow_prompt):
            tid = pi_chat.start_turn('sid-1', '你好')
            it = pi_chat.tail_turn(tid, 0)
            out = []
            for ev in it:
                out.append(ev)
                if ev[0] == 'session':
                    release.set()
                if ev[0] in ('done', 'error'):
                    break
            kinds = [e[0] for e in out if e[0] != 'ping']
            self.assertEqual(kinds, ['session', 'done'])
            self.assertIsNone(next(it, None))  # 终态后 tail 立即结束
        # 未知 id：直接 gone
        self.assertEqual(list(pi_chat.tail_turn('no-such-turn', 0)), [('gone', {})])


class WorkingSessionsTest(unittest.TestCase):
    """"工作中"真相源：未终态轮次按 sessionId 登记，终态后消失。"""

    def test_working_sessions_tracks_unfinished_turns(self):
        release = threading.Event()

        def slow_prompt(session_id, text, provider=None, model=None):
            yield ('session', {'sessionId': 'sid-9'})
            release.wait(timeout=5)
            yield ('done', {'stopReason': 'settled', 'sessionId': 'sid-9'})

        with mock.patch.object(pi_chat, 'prompt', slow_prompt):
            tid = pi_chat.start_turn('', '你好')  # 新会话：sid 靠 session 事件回填
            deadline = time.monotonic() + 5
            while 'sid-9' not in pi_chat.working_sessions() and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertEqual(pi_chat.working_sessions().get('sid-9'), tid)
            release.set()
            out = list(pi_chat.tail_turn(tid, 0))
            self.assertEqual(out[-1][0], 'done')
            # 终态后不再是"工作中"
            self.assertNotIn('sid-9', pi_chat.working_sessions())


if __name__ == '__main__':
    unittest.main()
