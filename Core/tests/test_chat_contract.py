"""聊天域事件契约：原始事件归类、轮次、续传与快照校准（2026-11-13）。

这一层的价值是"端上不再解析引擎形状"，所以测试直接锁契约字段，
而不是锁某段实现——字段改名就该红。
"""
import json
import pathlib
import queue
import tempfile
import time
import unittest
from unittest import mock

from guard import chat_contract as cc


def _status(sid, kind):
    return {'type': 'session.status', 'properties': {'sessionID': sid, 'status': {'type': kind}}}


def _tool(sid, part_id, name, state, **kwargs):
    part = {'id': part_id, 'type': 'tool', 'tool': name, 'state': {'status': state, **kwargs}}
    return {'type': 'message.part.updated', 'properties': {'sessionID': sid, 'part': part}}


class ChatStateTest(unittest.TestCase):
    def setUp(self):
        self.state = cc.ChatState()

    def test_status_opens_turn_once(self):
        out = self.state.normalize(_status('s1', 'busy'))
        self.assertEqual(out, [{'sessionId': 's1', 'turnId': 's1#1',
                                'type': 'status', 'status': 'busy'}])
        # 同一个 busy 重复到达（重连/多路事件）不新开轮次
        self.state.normalize(_status('s1', 'busy'))
        tool = self.state.normalize(_tool('s1', 'p1', 'bash', 'running', input={'command': 'ls'}))
        self.assertEqual(tool[0]['turnId'], 's1#1')
        idle = self.state.normalize({'type': 'session.idle', 'properties': {'sessionID': 's1'}})
        self.assertEqual(idle[0]['status'], 'idle')
        again = self.state.normalize(_status('s1', 'busy'))
        self.assertEqual(again[0]['turnId'], 's1#2')

    def test_tool_name_and_detail_are_human(self):
        out = self.state.normalize(_tool('s1', 'p1', 'bash', 'running', input={'command': 'ls -la'}))
        ev = out[0]
        self.assertEqual(ev['type'], 'tool')
        self.assertEqual(ev['name'], '执行命令')
        self.assertEqual(ev['raw'], 'bash')
        self.assertEqual(ev['detail'], 'ls -la')
        self.assertEqual(ev['state'], 'running')

    def test_tool_completion_maps_state(self):
        self.state.normalize(_tool('s1', 'p1', 'read', 'running'))
        done = self.state.normalize(_tool('s1', 'p1', 'read', 'completed'))
        self.assertEqual(done[0]['state'], 'done')
        failed = self.state.normalize(_tool('s1', 'p2', 'grep', 'error'))
        self.assertEqual(failed[0]['state'], 'error')
        # 完成的工具不再挂在快照的进行中清单里
        self.assertEqual(self.state.snapshot()['sessions'][0]['tools'], [])

    def test_message_delta_kind_and_text(self):
        ev = self.state.normalize({'type': 'message.part.delta',
                                   'properties': {'sessionID': 's1', 'partID': 'm1:reasoning',
                                                  'delta': '想一下'}})[0]
        self.assertEqual((ev['type'], ev['part'], ev['delta']), ('message', 'reasoning', '想一下'))
        ev = self.state.normalize({'type': 'message.part.delta',
                                   'properties': {'sessionID': 's1', 'partID': 'm1:text',
                                                  'delta': '答案'}})[0]
        self.assertEqual(ev['part'], 'text')
        # 空 delta 不产生事件（重连补发常见）
        self.assertEqual(self.state.normalize({'type': 'message.part.delta',
                                               'properties': {'sessionID': 's1', 'partID': 'm1:text',
                                                              'delta': ''}}), [])

    def test_question_lifecycle(self):
        asked = self.state.normalize({'type': 'question.asked',
                                      'properties': {'sessionID': 's1', 'id': 'que1',
                                                     'questions': [{'question': '选哪个'}]}})[0]
        self.assertEqual((asked['type'], asked['state'], asked['requestId']),
                         ('question', 'asked', 'que1'))
        self.assertEqual(self.state.snapshot()['pending'][0]['requestId'], 'que1')
        answered = self.state.normalize({'type': 'question.replied',
                                         'properties': {'sessionID': 's1', 'requestID': 'que1',
                                                        'answers': [['A']]}})[0]
        self.assertEqual(answered['state'], 'answered')
        self.assertEqual(answered['answers'], [['A']])
        self.assertEqual(self.state.snapshot()['pending'], [])

    def test_sub_session_is_marked_from_created_and_snapshot(self):
        """subagent 子会话：session.created 的 parentID 与快照 subs 两条路都要认出。

        端上挂标、提醒音静音都读这个 sub 字段（2026-11-30：子会话收尾会提前响完成音）。
        实测引擎 session.created 带 parentID；会话列表同行也是这个字段。
        """
        self.state.normalize({'type': 'session.created',
                              'properties': {'sessionID': 'kid', 'parentID': 'dad'}})
        self.state.normalize({'type': 'session.created',
                              'properties': {'sessionID': 'dad'}})
        self.state.normalize(_status('kid', 'busy'))
        idle = self.state.normalize(_status('kid', 'idle'))
        self.assertTrue(idle[0].get('sub'))
        self.assertNotIn('sub', self.state.normalize(_status('dad', 'idle'))[0])
        # 守护重启后没收到 created 的会话：靠快照的 subs 补齐
        self.state.normalize({'type': 'bridge.status.snapshot',
                              'properties': {'active': ['kid2'], 'subs': ['kid2']}})
        self.assertTrue(self.state.normalize(_status('kid2', 'idle'))[0].get('sub'))

    def test_session_deleted_drops_state(self):
        self.state.normalize(_status('s1', 'busy'))
        out = self.state.normalize({'type': 'session.deleted', 'properties': {'sessionID': 's1'}})
        self.assertEqual(out, [{'sessionId': 's1', 'turnId': None,
                                'type': 'session', 'action': 'deleted'}])
        self.assertEqual(self.state.snapshot()['sessions'], [])

    def test_snapshot_calibrates_only_on_change(self):
        # 订阅晚于轮次开始：快照把会话补成 busy，并补发没见过的提问
        props = {'active': ['s1'], 'pending': [{'sessionID': 's1', 'requestID': 'que1',
                                                'questions': [{'question': '选哪个'}]}]}
        out = self.state.normalize({'type': 'bridge.status.snapshot', 'properties': props})
        kinds = sorted((e['type'], e.get('status') or e.get('state')) for e in out)
        self.assertEqual(kinds, [('question', 'asked'), ('status', 'busy')])
        self.assertEqual(out[1]['reason'], 'snapshot')
        # 同一份快照再来一遍：没有变化就不发事件（15 秒周期不能刷屏）
        self.assertEqual(self.state.normalize({'type': 'bridge.status.snapshot',
                                               'properties': props}), [])
        # 会话不再活跃 / 提问已被答掉 → 补发终态
        out = self.state.normalize({'type': 'bridge.status.snapshot',
                                    'properties': {'active': [], 'pending': []}})
        kinds = sorted((e['type'], e.get('status') or e.get('state')) for e in out)
        self.assertEqual(kinds, [('question', 'answered'), ('status', 'idle')])

    def test_snapshot_unknown_pending_is_ignored(self):
        # pending 字段缺省＝serve 拉不到＝未知，不能据此清掉端上的等待标记
        self.state.normalize(_status('s1', 'busy'))
        self.state.normalize({'type': 'question.asked',
                              'properties': {'sessionID': 's1', 'id': 'que1',
                                             'questions': []}})
        out = self.state.normalize({'type': 'bridge.status.snapshot',
                                    'properties': {'active': ['s1']}})
        self.assertEqual(out, [])
        self.assertEqual(len(self.state.snapshot()['pending']), 1)


class FuseMarkTest(unittest.TestCase):
    """执行熔断只插一条 type=fuse，轮次照常继续（不再打断整轮）。

    插件拦下一次调用时落标记；聊天域读到标记就补一条提示事件，然后把标记消费掉。
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._dir = pathlib.Path(self._tmp.name)
        patch = mock.patch.object(cc, 'FUSE_DIR', self._dir)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self._tmp.cleanup)
        self.state = cc.ChatState()
        self.sid = 'ses_fuse-1'

    def _mark(self, at_ms=None, reason='同一调用 120 秒内已重复 4 次：bash'):
        (self._dir / f'{self.sid}.json').write_text(
            json.dumps({'at': at_ms if at_ms is not None else int(time.time() * 1000),
                        'reason': reason}), 'utf-8')

    def test_mark_adds_fuse_event_without_ending_turn(self):
        self.state.normalize(_status(self.sid, 'busy'))
        self._mark()
        out = self.state.normalize(_tool(self.sid, 'p1', 'bash', 'error'))
        self.assertEqual([e['type'] for e in out], ['fuse', 'tool'])
        self.assertEqual(out[0]['reason'], '同一调用 120 秒内已重复 4 次：bash')
        self.assertEqual(out[0]['turnId'], f'{self.sid}#1')
        # 轮次没结束：仍然是 busy，端上会继续收后续正文
        self.assertEqual(self.state.snapshot()['sessions'][0]['status'], 'busy')
        # 读一次即删，不会在同一条流里反复补
        self.assertFalse((self._dir / f'{self.sid}.json').exists())
        again = self.state.normalize(_tool(self.sid, 'p2', 'bash', 'running'))
        self.assertEqual([e['type'] for e in again], ['tool'])

    def test_no_mark_is_plain_tool_event(self):
        out = self.state.normalize(_tool(self.sid, 'p1', 'bash', 'error'))
        self.assertEqual([e['type'] for e in out], ['tool'])

    def test_delta_does_not_consume_mark(self):
        self._mark()
        delta = {'type': 'message.part.delta',
                 'properties': {'sessionID': self.sid, 'partID': 'm1:text', 'delta': '继续'}}
        self.assertEqual([e['type'] for e in self.state.normalize(delta)], ['message'])
        self.assertTrue((self._dir / f'{self.sid}.json').exists())
        idle = self.state.normalize({'type': 'session.idle',
                                     'properties': {'sessionID': self.sid}})
        self.assertEqual([e['type'] for e in idle], ['fuse', 'status'])
        self.assertFalse((self._dir / f'{self.sid}.json').exists())

    def test_expired_mark_is_ignored_and_cleared(self):
        self._mark(int((time.time() - cc.FUSE_TTL - 5) * 1000))
        out = self.state.normalize(_tool(self.sid, 'p1', 'bash', 'error'))
        self.assertEqual([e['type'] for e in out], ['tool'])
        self.assertFalse((self._dir / f'{self.sid}.json').exists())

    def test_deleted_session_does_not_revive_for_mark(self):
        self._mark()
        out = self.state.normalize({'type': 'session.deleted',
                                    'properties': {'sessionID': self.sid}})
        self.assertEqual([e['type'] for e in out], ['session'])
        self.assertEqual(self.state.snapshot()['sessions'], [])


class HubTest(unittest.TestCase):
    """Hub 的缓冲/续传/溢出。上游连接用 start() 的补丁挡掉，不让单测去连桥。"""

    def setUp(self):
        patcher = mock.patch.object(cc.Hub, 'start', lambda self: None)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.hub = cc.Hub()

    def test_seq_is_continuous_and_replay_works(self):
        self.hub._publish_raw(_status('s1', 'busy'))
        self.hub._publish_raw(_status('s1', 'idle'))
        first = self.hub.snapshot()['seq']
        self.assertEqual(first, 2)
        sub, replay, resync = self.hub.subscribe(since=1)
        self.addCleanup(self.hub.unsubscribe, sub)
        self.assertFalse(resync)
        self.assertEqual([e['seq'] for e in replay], [2])
        self.hub._publish_raw(_status('s2', 'busy'))
        nxt = sub.get(timeout=1)
        self.assertEqual(nxt['seq'], 3)
        self.assertEqual(nxt['sessionId'], 's2')
        self.assertEqual(nxt['contractVersion'], cc.CONTRACT_VERSION)

    def test_since_too_old_asks_resync(self):
        with mock.patch.object(cc.Hub, 'BUFFER_SIZE', 2):
            hub = cc.Hub()
            for i in range(4):
                hub._publish({'type': 'status', 'sessionId': f's{i}',
                              'turnId': f's{i}#1', 'status': 'busy'})
            sub, replay, resync = hub.subscribe(since=1)
            self.addCleanup(hub.unsubscribe, sub)
            self.assertTrue(resync)
            self.assertEqual(replay, [])

    def test_since_ahead_of_seq_asks_resync(self):
        """守护重启后 seq 从 1 重来，端上还揣着上一进程的大序号：必须回 resync，
        否则续传条件 seq>since 永远不成立，连接握手成功、心跳照跳，却一条事件都不发。"""
        self.hub._publish_raw(_status('s1', 'busy'))
        self.assertEqual(self.hub.snapshot()['seq'], 1)
        sub, replay, resync = self.hub.subscribe(since=1606)
        self.addCleanup(self.hub.unsubscribe, sub)
        self.assertEqual(resync, 'since-ahead')
        self.assertEqual(replay, [])

    def test_subscriber_overflow_turns_into_resync(self):
        sub = cc._Sub()
        for _ in range(cc._Sub.MAX + 10):
            sub.put({'seq': 1})
        self.assertTrue(sub.dropped)
        self.assertEqual(sub.get(timeout=1)['type'], 'resync')

    def test_snapshot_carries_state_and_seq(self):
        self.hub._publish_raw(_status('s1', 'busy'))
        snap = self.hub.snapshot()
        self.assertEqual(snap['contractVersion'], cc.CONTRACT_VERSION)
        self.assertEqual(snap['seq'], 1)
        self.assertEqual(snap['sessions'][0]['status'], 'busy')


class StreamRouteTest(unittest.TestCase):
    """路由挂载：两条只读接口在自述里，且 /help 的 routes 计数同步（防漏登记）。"""

    def test_routes_registered(self):
        from guard import control
        routes = {r['path']: r for r in control.control_help()['routes']}
        self.assertIn('/api/v1/chat/events', routes)
        self.assertIn('/api/v1/chat/snapshot', routes)
        # 参数说明唯一来源是规格，路由表只登记 method/path。
        params = {r['path']: r['params']
                  for _, items in control.grouped_routes(with_spec=False) for r in items}
        self.assertIn('since', params['/api/v1/chat/events'])


if __name__ == '__main__':
    unittest.main()
