"""Bridge 消息层的契约（OpenCode 原生机制）。

2026-11-06 消息功能整体替换：发消息=受理后立刻回 sessionId；
输出与状态全走 serve /event（守护原样转发 /api/v1/bridge/events，端上自己解析），
守护不做二次流、不做记账、没有缓冲/续传/保险丝。这里的测试管两件事：
发送（建会话/忙拒绝/模型解析）与守护侧会话历史的回查格式。
"""
import json
import os
import threading
import tempfile
import unittest
import pathlib
from unittest import mock

from guard import bridge
from guard import opencode_bridge


class FakeBridge:
    """带脚本的假桥：health 可控（忙判定用）、_request 记录发出的 prompt 与会话级 model 选择。"""

    def __init__(self, active=None, session_exists=True):
        self.active = list(active or [])   # /health.activeSessions：忙判定依据
        self.session_exists = session_exists
        self.prompts = []
        self.prompt_files = []
        self.models = []
        self.created = False
        self.ops = []                      # 发送顺序：'model' 必须落在 'prompt' 前（2026-11-09 用户实测翻车）

    def ensure(self):
        pass

    def health(self, timeout=2):
        return {'alive': True, 'activeSessions': list(self.active)}

    def get(self, path, timeout=15):
        if path == '/session':
            return [{'id': 'sid-1', 'title': 't', 'time': {'updated': 1}}] if self.session_exists else []
        return None

    def _request(self, path, payload=None, timeout=15, method=None):
        if path == '/session':
            self.created = True
            return {'id': 'sid-1'}
        if path.startswith('/session/') and path.endswith('/prompt'):
            self.prompts.append(payload['text'])
            self.prompt_files.append(payload.get('files') or [])
            self.ops.append('prompt')
            # 引擎受理时回这条用户消息的 id（端上长按撤回按它定位）
            return {'id': 'msg-1'}
        # v2.2.6：模型选择独立成会话级端点（POST /session/{sid}/model，字段 model{id,providerID}）
        if path.startswith('/session/') and path.endswith('/model'):
            self.models.append(payload['model'])
            self.ops.append('model')
            return None
        raise bridge.BridgeChatError(f'假桥不认路径 {path}')


class SendPromptTest(unittest.TestCase):
    """send_prompt：建会话/校验 + prompt 立刻回 sessionId；模型经会话级 /model 端点设。"""

    def test_new_session_creates_and_prompts(self):
        fake = FakeBridge()
        with mock.patch.object(bridge, '_bridge', fake), \
                mock.patch.object(bridge, 'get_model_selection', lambda: None):
            out = bridge.send_prompt('', '第一条')
        self.assertEqual(out, {'sessionId': 'sid-1', 'messageId': 'msg-1'})
        self.assertTrue(fake.created)
        self.assertEqual(fake.prompts, ['第一条'])
        self.assertEqual(fake.models, [], '未指定模型就不设会话级模型')

    def test_existing_session_prompts_with_model(self):
        fake = FakeBridge()
        with mock.patch.object(bridge, '_bridge', fake), \
                mock.patch.object(bridge, 'get_model_selection', lambda: None), \
                mock.patch.object(bridge, 'config', mock.Mock(bridge_provider_for=lambda p: 'cmd')):
            out = bridge.send_prompt('sid-1', '追问', provider='cmd', model='deepseek/deepseek-v4.1-flash')
        self.assertEqual(out, {'sessionId': 'sid-1', 'messageId': 'msg-1'})
        self.assertEqual(fake.prompts, ['追问'])
        self.assertEqual(fake.models,
                         [{'providerID': 'cmd', 'id': 'deepseek/deepseek-v4.1-flash'}])
        self.assertEqual(fake.ops, ['model', 'prompt'],
                         '模型必须在 prompt 受理前落地，否则当轮还用旧模型跑（2026-11-09 翻车）')


    def test_missing_session_rejected(self):
        fake = FakeBridge(session_exists=False)
        with mock.patch.object(bridge, '_bridge', fake):
            with self.assertRaises(bridge.BridgeChatError) as ctx:
                bridge.send_prompt('sid-1', '追问')
        self.assertIn('会话不存在', str(ctx.exception))


class AttachFilesTest(unittest.TestCase):
    """聊天附件（2026-11-10 加号上传）：file:// 校验透传 serve，家门口拦不存在的文件。"""

    @staticmethod
    def _tmp_file(dirpath, name, size=10):
        p = pathlib.Path(dirpath) / name
        p.write_bytes(b'x' * size)
        return p

    def test_files_forwarded_to_prompt(self):
        with tempfile.TemporaryDirectory() as d:
            pic = self._tmp_file(d, 'shot.png')
            fake = FakeBridge()
            with mock.patch.object(bridge, '_bridge', fake), \
                    mock.patch.object(bridge, 'get_model_selection', lambda: None):
                out = bridge.send_prompt('sid-1', '看图',
                                         files=[{'uri': f'file://{pic}', 'name': 'shot.png'}])
            self.assertEqual(out, {'sessionId': 'sid-1', 'messageId': 'msg-1'})
            self.assertEqual(fake.prompt_files,
                             [[{'uri': f'file://{pic}', 'name': 'shot.png'}]])
            self.assertEqual(fake.ops, ['prompt'])

    def test_empty_text_with_files_allowed(self):
        with tempfile.TemporaryDirectory() as d:
            pic = self._tmp_file(d, 'shot.png')
            fake = FakeBridge()
            with mock.patch.object(bridge, '_bridge', fake), \
                    mock.patch.object(bridge, 'get_model_selection', lambda: None):
                out = bridge.send_prompt('', ' ', files=[{'uri': f'file://{pic}'}])
            self.assertEqual(out, {'sessionId': 'sid-1', 'messageId': 'msg-1'})
            self.assertEqual(fake.prompts, [' '])

    def test_missing_file_rejected_before_serve(self):
        fake = FakeBridge()
        with mock.patch.object(bridge, '_bridge', fake):
            with self.assertRaises(bridge.BridgeChatError) as ctx:
                bridge.send_prompt('sid-1', '看', files=[{'uri': 'file:///no/such/empty.png'}])
        self.assertIn('不存在', str(ctx.exception))
        self.assertEqual(fake.prompts, [])

    def test_non_file_uri_rejected(self):
        fake = FakeBridge()
        with mock.patch.object(bridge, '_bridge', fake):
            with self.assertRaises(bridge.BridgeChatError) as ctx:
                bridge.send_prompt('sid-1', '看', files=[{'uri': 'https://example.com/a.png'}])
        self.assertIn('file://', str(ctx.exception))
        self.assertEqual(fake.prompts, [])

    def test_oversize_file_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            big = self._tmp_file(d, 'big.png', size=21 * 1024 * 1024)
            fake = FakeBridge()
            with mock.patch.object(bridge, '_bridge', fake):
                with self.assertRaises(bridge.BridgeChatError) as ctx:
                    bridge.send_prompt('sid-1', '看', files=[{'uri': f'file://{big}'}])
            self.assertIn('20 MiB', str(ctx.exception))
            self.assertEqual(fake.prompts, [])


class AbortSessionTest(unittest.TestCase):

    def test_abort_forwards_and_is_honest(self):
        calls = []

        class _B:
            def abort(self, sid):
                calls.append(sid)

        with mock.patch.object(bridge, '_bridge', _B()):
            out = bridge.abort_session('sid-9')
        self.assertEqual(out, {'aborted': True, 'sessionId': 'sid-9'})
        self.assertEqual(calls, ['sid-9'])
        self.assertRaises(bridge.BridgeChatError, bridge.abort_session, '')


class SessionHistoryTest(unittest.TestCase):
    """历史回放：思考与工具动态要还原成与直播同款的独立条目，纯工具轮不丢。"""

    def _fake(self, msgs):
        fake = mock.Mock()
        fake.get.side_effect = lambda path, timeout=15: (
            [{'id': 'sid-1', 'title': '会话', 'time': {'updated': 1}}] if path == '/session'
            else msgs if path.endswith('/message') else None)
        return fake

    def test_replay_includes_thought_and_tool_rows(self):
        msgs = [
            {'info': {'role': 'user', 'time': {'created': 1}},
             'parts': [{'type': 'text', 'text': '查一下'}]},
            {'info': {'role': 'assistant', 'time': {'created': 2}},
             'parts': [
                 {'type': 'reasoning', 'text': '先看目录'},
                 {'type': 'tool', 'tool': 'ls', 'state': {'status': 'completed', 'input': {'path': '/x'}}},
                 {'type': 'tool', 'tool': 'bash', 'state': {'status': 'error', 'input': {'command': 'echo hi'}}},
                 {'type': 'text', 'text': '结果如下'}]},
        ]
        with mock.patch.object(bridge, '_bridge', self._fake(msgs)):
            sess = bridge.get_session('sid-1')
        self.assertEqual(sess['session']['name'], '会话')
        self.assertEqual([m['role'] for m in sess['messages']],
                         ['user', 'thought', 'tool', 'assistant'])
        self.assertEqual(sess['messages'][1]['text'], '先看目录')
        self.assertIn('⚙ 列目录：/x · 完成', sess['messages'][2]['text'])
        self.assertIn('⚙ 执行命令：echo hi · 出错', sess['messages'][2]['text'])

    def test_all_messages_ignores_limit_and_rounds(self):
        """2026-11-20 用户定「APP 不再限制三轮，全部展示」：all_messages=True 时不分轮、不吃 limit。"""
        msgs = []
        for n in range(1, 4):
            msgs.append({'info': {'role': 'user', 'time': {'created': n * 10}},
                         'parts': [{'type': 'text', 'text': f'第{n}轮'}]})
            msgs.append({'info': {'role': 'assistant', 'time': {'created': n * 10 + 1}},
                         'parts': [{'type': 'text', 'text': f'答{n}'}]})
        with mock.patch.object(bridge, '_bridge', self._fake(msgs)):
            full = bridge.get_session('sid-1', limit=2, rounds=1, all_messages=True)
            sliced = bridge.get_session('sid-1', rounds=1)
        self.assertEqual([m['text'] for m in full['messages']], ['第1轮', '答1', '第2轮', '答2', '第3轮', '答3'])
        self.assertNotIn('olderMessages', full)
        self.assertEqual([m['text'] for m in sliced['messages']], ['第3轮', '答3'])
        self.assertEqual(sliced['olderMessages'], 4)

    def test_aborted_round_replays_as_abort_mark(self):
        """被打断的轮次不回放"中断了什么"的说明（2026-11-11 用户定）：
        按 role:'note' 回"—— 已打断 ——"标记行，与"已结束"同款形态、端上红字。"""
        msgs = [
            {'info': {'role': 'user', 'time': {'created': 1}},
             'parts': [{'type': 'text', 'text': '跑一个长任务'}]},
            {'info': {'role': 'assistant', 'time': {'created': 2},
                      'error': {'type': 'aborted', 'message': 'Step interrupted'}},
             'parts': []},
        ]
        with mock.patch.object(bridge, '_bridge', self._fake(msgs)):
            sess = bridge.get_session('sid-1')
        self.assertEqual([m['role'] for m in sess['messages']], ['user', 'note'])
        self.assertEqual(sess['messages'][1]['text'], '—— 已打断 ——')

    def test_assistant_without_text_still_shows_tool_row(self):
        msgs = [{'info': {'role': 'assistant', 'time': {'created': 2}},
                 'parts': [{'type': 'tool', 'tool': 'grep',
                            'state': {'status': 'completed', 'input': {'pattern': 'foo'}}}]}]
        with mock.patch.object(bridge, '_bridge', self._fake(msgs)):
            sess = bridge.get_session('sid-1')
        # 纯工具轮（没有正文）：不丢历史，工具行动态单独成条回放
        self.assertEqual(sess['messages'][-1]['role'], 'tool')
        self.assertIn('⚙ 搜索内容：foo · 完成', sess['messages'][-1]['text'])

    def test_execute_detail_names_called_guard_tools(self):
        """Code Mode 括号取式 tools["ns"].fn 也要提得出接口名（2026-11-08：
        旧正则只认 tools.fn，抽屉只剩"调用守护工具 · 完成"，看不出调了谁）。"""
        msgs = [{'info': {'role': 'assistant', 'time': {'created': 2}},
                 'parts': [{'type': 'tool', 'tool': 'execute',
                            'state': {'status': 'completed',
                                      'input': {'code': 'await tools["guard-hub"].guard_search({source:"memory", q:"按钮"})'}}}]}]
        with mock.patch.object(bridge, '_bridge', self._fake(msgs)):
            sess = bridge.get_session('sid-1')
        tool_row = next(m for m in sess['messages'] if m['role'] == 'tool')
        self.assertIn('⚙ 调用守护工具：检索内容 · 完成', tool_row['text'])

    def test_gateway_tool_row_shows_which_capability(self):
        """单一网关（2026-11-21）：工具名恒为 guard，点成中文要看 op 与首个目标参数，
        否则抽屉里每条都是同一行「调用守护能力」。"""
        msgs = [{'info': {'role': 'assistant', 'time': {'created': 2}},
                 'parts': [{'type': 'tool', 'tool': 'guard-hub_guard',
                            'state': {'status': 'completed',
                                      'input': {'op': 'search',
                                                'args': {'source': 'memory', 'q': '按钮'}}}}]}]
        with mock.patch.object(bridge, '_bridge', self._fake(msgs)):
            sess = bridge.get_session('sid-1')
        tool_row = next(m for m in sess['messages'] if m['role'] == 'tool')
        self.assertIn('检索内容：按钮', tool_row['text'])

    def test_codemode_gateway_call_shows_op_label(self):
        msgs = [{'info': {'role': 'assistant', 'time': {'created': 2}},
                 'parts': [{'type': 'tool', 'tool': 'execute',
                            'state': {'status': 'completed',
                                      'input': {'code': 'await tools["guard-hub"].guard({op:"memory.write", args:{file:"a.md"}})'}}}]}]
        with mock.patch.object(bridge, '_bridge', self._fake(msgs)):
            sess = bridge.get_session('sid-1')
        tool_row = next(m for m in sess['messages'] if m['role'] == 'tool')
        self.assertIn('写记忆', tool_row['text'])

    def test_skill_row_shows_which_skill(self):
        msgs = [{'info': {'role': 'assistant', 'time': {'created': 2}},
                 'parts': [{'type': 'tool', 'tool': 'skill',
                            'state': {'status': 'completed', 'input': {'id': 'stock-quote'}}}]}]
        with mock.patch.object(bridge, '_bridge', self._fake(msgs)):
            sess = bridge.get_session('sid-1')
        tool_row = next(m for m in sess['messages'] if m['role'] == 'tool')
        self.assertIn('⚙ 加载技能：stock-quote · 完成', tool_row['text'])

    def test_session_history_carries_pending_questions(self):
        """历史回包带该会话此刻的待答提问（2026-11-08 用户报"点进等回答的会话，
        弹窗过了很久才出"：提问不在消息历史里，端上只能等下一份快照 ticker）。"""
        msgs = [{'info': {'role': 'user', 'time': {'created': 1}},
                 'parts': [{'type': 'text', 'text': '继续'}]}]
        pend = [{'sessionID': 'sid-1', 'requestID': 'frm-1', 'questions': [{'question': '选哪个'}]},
                {'sessionID': 'sid-2', 'requestID': 'frm-9', 'questions': [{'question': '别的会话'}]}]
        with mock.patch.object(bridge, '_bridge', self._fake(msgs)):
            with mock.patch.object(bridge, '_pending_questions', lambda: pend):
                sess = bridge.get_session('sid-1')
        self.assertEqual([q['requestID'] for q in sess['pendingQuestions']], ['frm-1'])

    def test_pending_questions_keep_header_and_body(self):
        """待答清单必须同时给标题和正文：serve 的 form field 是 title(小标题)+description(正文)，
        只取 title 会让端上卡片只剩一个标题（2026-11-16 用户报"回答问题只显示了一个标题"）。"""
        fake = mock.Mock()
        fake.get.return_value = [{
            'id': 'frm-1', 'sessionID': 'sid-1', 'metadata': {'kind': 'question'},
            'fields': [
                {'key': 'q1', 'title': '现象确认', 'description': '具体是哪种异常？',
                 'multiple': False, 'options': [{'label': 'A'}, {'label': 'B'}]},
                {'key': 'q2', 'title': '实机取证', 'description': '要不要连设备？',
                 'multiple': False, 'options': [{'label': '允许'}]},
            ],
        }]
        with mock.patch.object(bridge, '_bridge', fake):
            pend = bridge._pending_questions()
        qs = pend[0]['questions']
        self.assertEqual([q['header'] for q in qs], ['现象确认', '实机取证'])
        self.assertEqual([q['question'] for q in qs], ['具体是哪种异常？', '要不要连设备？'])
        self.assertEqual(qs[0]['options'], ['A', 'B'])

    def test_session_history_omits_pending_when_unknown(self):
        """serve 拉不到待答清单＝未知：整个字段缺省，端上保持旧状态，不给"没有提问"的假答案。"""
        msgs = [{'info': {'role': 'user', 'time': {'created': 1}},
                 'parts': [{'type': 'text', 'text': '继续'}]}]
        with mock.patch.object(bridge, '_bridge', self._fake(msgs)):
            with mock.patch.object(bridge, '_pending_questions', lambda: None):
                sess = bridge.get_session('sid-1')
        self.assertNotIn('pendingQuestions', sess)

    def test_missing_session_returns_none(self):
        fake = mock.Mock()
        fake.get.return_value = []
        with mock.patch.object(bridge, '_bridge', fake):
            self.assertIsNone(bridge.get_session('nope'))

    def test_keep_running_keeps_completed_summary(self):
        """keep_running 只裁"真没跑完"的轮：尾部 assistant 已有完成标记就不删。

        2026-11-08 用户报"平板跑完一轮正常结束，手机端打开看不到最后的总结"：
        App 固定带 keepRunning=1，旧逻辑不管引擎侧完成标记，把刚跑完的总结
        当"未完成正文"吞掉。完成判据＝info 带 finish / error / time.completed。
        """
        done = [{'info': {'role': 'user', 'time': {'created': 1}},
                 'parts': [{'type': 'text', 'text': '提问'}]},
                {'info': {'role': 'assistant', 'time': {'created': 2, 'completed': 3}},
                 'parts': [{'type': 'reasoning', 'text': '想想'},
                           {'type': 'text', 'text': '总结正文'}]}]
        with mock.patch.object(bridge, '_bridge', self._fake(done)):
            sess = bridge.get_session('sid-1', keep_running=True)
        self.assertEqual([m['role'] for m in sess['messages']], ['user', 'thought', 'assistant'])
        self.assertEqual(sess['totalMessages'], 3)
        self.assertEqual(sess['messages'][-1]['text'], '总结正文')

    def test_keep_running_drops_only_unfinished_turn(self):
        """真在跑的轮（无 finish/completed/error）：正文删掉、thought/tool 过程保留。"""
        running = [{'info': {'role': 'user', 'time': {'created': 1}},
                    'parts': [{'type': 'text', 'text': '提问'}]},
                   {'info': {'role': 'assistant', 'time': {'created': 2}},
                    'parts': [{'type': 'reasoning', 'text': '想想'},
                              {'type': 'text', 'text': '流到一半的正文'}]}]
        with mock.patch.object(bridge, '_bridge', self._fake(running)):
            sess = bridge.get_session('sid-1', keep_running=True)
        self.assertEqual([m['role'] for m in sess['messages']], ['user', 'thought'])


class SessionScopeTest(unittest.TestCase):
    """会话按项目隔离：列表要把各 worktree 的会话合并，不能只看 serve cwd 那个项目。

    2026-11-05 用户报"OpenCode 里有的会话，APP 里没看到"——serve 的 GET /session
    默认只回它启动目录所属项目，别的目录开的会话要带 x-opencode-directory 才查得到。
    """

    class FakeProjects:
        def __init__(self, projects, by_dir):
            self.projects = projects
            self.by_dir = by_dir
            self.calls = []

        def get(self, path, timeout=15, directory=None):
            self.calls.append((path, directory))
            if path == '/project':
                return self.projects
            if path == '/session':
                return self.by_dir.get(directory, [])
            return None

    def test_merges_sessions_across_project_worktrees(self):
        fake = self.FakeProjects(
            [{'id': 'global', 'worktree': '/'},
             {'id': 'ai', 'worktree': '/Users/mac/AI'}],
            {'/': [{'id': 's-global', 'title': '全局项目', 'time': {'updated': 2}}],
             '/Users/mac/AI': [{'id': 's-ai', 'title': 'AI 项目', 'time': {'updated': 1}}]})
        with mock.patch.object(bridge, '_bridge', fake):
            infos = bridge._session_infos()
        self.assertEqual([s['id'] for s in infos], ['s-global', 's-ai'])
        self.assertIn(('/session', '/'), fake.calls)
        self.assertIn(('/session', '/Users/mac/AI'), fake.calls)

    def test_duplicate_session_listed_in_two_projects_kept_once(self):
        same = {'id': 's-1', 'title': '同一个', 'time': {'updated': 1}}
        fake = self.FakeProjects(
            [{'id': 'global', 'worktree': '/'}, {'id': 'ai', 'worktree': '/Users/mac/AI'}],
            {'/': [same], '/Users/mac/AI': [same]})
        with mock.patch.object(bridge, '_bridge', fake):
            infos = bridge._session_infos()
        self.assertEqual([s['id'] for s in infos], ['s-1'])

    def test_falls_back_to_default_project_without_project_list(self):
        fake = mock.Mock()
        fake.get.side_effect = lambda path, timeout=15, directory=None: (
            [{'id': 's-default'}] if path == '/session' else None)
        with mock.patch.object(bridge, '_bridge', fake):
            infos = bridge._session_infos()
        self.assertEqual([s['id'] for s in infos], ['s-default'])
        self.assertEqual(fake.get.call_args.args[0], '/session')


class SubSessionListTest(unittest.TestCase):
    """subagent 子会话（serve 会话行带 parentID，2026-11-11 用户定）：回包带 sub=true 并整体垫底。"""

    class FakeBridge:
        def __init__(self, sessions):
            self.sessions = sessions

        def get(self, path, timeout=30, directory=None):
            if path == '/session':
                return self.sessions
            return []   # /session/:id/message：空历史

    def test_sub_flag_and_sorted_last(self):
        fake = self.FakeBridge([
            {'id': 's-sub-old', 'title': '子会话旧', 'parentID': 's-main',
             'time': {'updated': 100}},
            {'id': 's-main-old', 'title': '主会话旧', 'time': {'updated': 200}},
            {'id': 's-main-new', 'title': '主会话新', 'time': {'updated': 900}},
            {'id': 's-sub-new', 'title': '子会话新', 'parentID': 's-main-new',
             'time': {'updated': 950}},
        ])
        with mock.patch.object(bridge, '_bridge', fake):
            out = bridge.list_sessions()
        self.assertEqual([r['id'] for r in out],
                         ['s-main-new', 's-main-old', 's-sub-new', 's-sub-old'],
                         '正常会话在前按更新时间倒序，子会话整体垫底（组内同样倒序）')
        self.assertTrue(out[2]['sub'] and out[3]['sub'])
        self.assertNotIn('sub', out[0])
        self.assertNotIn('sub', out[1], '字段缺省＝普通会话，端上不挂标')

    def test_missing_updated_time_does_not_crash_sort(self):
        fake = self.FakeBridge([
            {'id': 's-none', 'title': '没有时间', 'parentID': 'x'},
            {'id': 's-ok', 'title': '有时间', 'time': {'updated': 5}},
        ])
        with mock.patch.object(bridge, '_bridge', fake):
            out = bridge.list_sessions()
        self.assertEqual([r['id'] for r in out], ['s-ok', 's-none'])
        self.assertTrue(out[1]['sub'])


class SessionTitleFallbackTest(unittest.TestCase):
    """标题由 serve 的标题代理在首轮结束后生成；生成前（或生成失败）用首条用户消息兜底。

    2026-11-25 起因：建会话带了我们写的 title，serve 就不生成，列表里全是用户原话。
    """

    def test_first_user_text_collapses_and_truncates(self):
        msgs = [{'info': {'role': 'assistant'},
                 'parts': [{'type': 'text', 'text': '嗨'}]},
                {'info': {'role': 'user'},
                 'parts': [{'type': 'text', 'text': '  第一行\n第二行 '},
                           {'type': 'tool'}]}]
        self.assertEqual(bridge._first_user_text(msgs), '第一行 第二行')
        self.assertEqual(bridge._first_user_text([]), '')
        self.assertEqual(bridge._first_user_text(None), '')
        long = [{'info': {'role': 'user'},
                 'parts': [{'type': 'text', 'text': '啊' * 100}]}]
        self.assertEqual(len(bridge._first_user_text(long)), bridge.TITLE_MAX)

    class FakeBridge:
        def __init__(self, sessions, messages):
            self.sessions = sessions
            self.messages = messages

        def get(self, path, timeout=30, directory=None):
            if path == '/session':
                return self.sessions
            return self.messages

    def test_list_sessions_falls_back_to_first_user_text(self):
        fake = self.FakeBridge(
            [{'id': 's-1', 'time': {'updated': 5}}],   # serve 还没写标题
            [{'info': {'role': 'user'},
              'parts': [{'type': 'text', 'text': '给侧栏加宽到 70%'}]}])
        with mock.patch.object(bridge, '_bridge', fake):
            out = bridge.list_sessions()
        self.assertEqual(out[0]['name'], '给侧栏加宽到 70%')

    def test_list_sessions_prefers_generated_title(self):
        fake = self.FakeBridge(
            [{'id': 's-1', 'title': '侧栏加宽', 'time': {'updated': 5}}],
            [{'info': {'role': 'user'},
              'parts': [{'type': 'text', 'text': '给侧栏加宽到 70%'}]}])
        with mock.patch.object(bridge, '_bridge', fake):
            out = bridge.list_sessions()
        self.assertEqual(out[0]['name'], '侧栏加宽', 'serve 有标题就用标题，不覆盖成首句')


class QuestionApiTest(unittest.TestCase):
    """回答/拒绝请求：透传 serve 的 /question/{requestID}/reply|reject。"""

    def test_reply_passthrough(self):
        calls = []

        class _B:
            def _request(self, path, payload=None, timeout=15, method=None):
                calls.append((path, payload, method))
                return True

        with mock.patch.object(bridge, '_bridge', _B()):
            out = bridge.question_reply('que-1', [['A 目录', '补充内容'], ['B']])
        self.assertEqual(out, {'requestID': 'que-1', 'replied': True})
        self.assertEqual(calls, [('/question/que-1/reply', {'answers': [['A 目录', '补充内容'], ['B']]}, None)])

    def test_reject_passthrough_and_id_checks(self):
        calls = []

        class _B:
            def _request(self, path, payload=None, timeout=15, method=None):
                calls.append((path, payload, method))
                return True

        with mock.patch.object(bridge, '_bridge', _B()):
            out = bridge.question_reject('que-1')
        self.assertEqual(out, {'requestID': 'que-1', 'rejected': True})
        self.assertEqual(calls, [('/question/que-1/reject', None, None)])
        self.assertRaises(bridge.BridgeChatError, bridge.question_reply, ' ', [])
        self.assertRaises(bridge.BridgeChatError, bridge.question_reject, '')


class FriendlyErrorTest(unittest.TestCase):
    """friendly_error：原始报错翻成大白话；被打断的轮次不能甩英文原文（2026-11-07 用户报）。"""

    def test_aborted_turn_gets_chinese(self):
        out = bridge.friendly_error('Step interrupted')
        self.assertIn('中断', out)
        self.assertNotIn('Step interrupted', out)

    def test_aborted_error_object_gets_chinese(self):
        out = bridge.friendly_error('{"type":"aborted","message":"Step interrupted"}')
        self.assertIn('中断', out)

    def test_other_errors_keep_semantics(self):
        self.assertIn('额度', bridge.friendly_error(
            '{"code":"model_forbidden","message":"套餐周额度已用尽"}'))
        self.assertIn('超时', bridge.friendly_error('timeout'))


class PermissionReplyTest(unittest.TestCase):
    """应答权限确认框：POST /session/{sid}/permission/{perID}/reply（v2.2.6 单数形 + decision）。"""

    def test_reply_passthrough_and_choices(self):
        calls = []

        class _B:
            def _request(self, path, payload=None, timeout=15, method=None):
                calls.append((path, payload, method))
                return True

        with mock.patch.object(bridge, '_bridge', _B()):
            out = bridge.permission_reply('sid-1', 'per-1', 'always')
            out2 = bridge.permission_reply('sid-1', 'per-2', 'reject')
            out3 = bridge.permission_reply('sid-1', 'per-3')  # 缺省=once
        self.assertEqual(out, {'sessionID': 'sid-1', 'permissionID': 'per-1', 'replied': True})
        self.assertEqual(calls, [
            ('/session/sid-1/permission/per-1/reply', {'decision': 'always'}, None),
            ('/session/sid-1/permission/per-2/reply', {'decision': 'reject'}, None),
            ('/session/sid-1/permission/per-3/reply', {'decision': 'once'}, None),
        ])
        # 非法应答值与缺会话/缺框 id 都要被拦下，不许打到 serve
        self.assertRaises(bridge.BridgeChatError, bridge.permission_reply, 'sid-1', 'per-4', 'ok')
        self.assertRaises(bridge.BridgeChatError, bridge.permission_reply, '', 'per-5')
        self.assertRaises(bridge.BridgeChatError, bridge.permission_reply, 'sid-1', ' ')


class MessagesWindowTest(unittest.TestCase):
    """历史取数口径：_serve_path 对 /session/{id}/message 注 limit=200（上限 200 条）。

    2026-11-08 实测回归：v2.2.6 适配加 /api 前缀后 seg[0] 变 'api'，旧判断
    seg[0]=='session' 恒不成立，limit 再也没注入、历史只剩最新 50 条（更早
    的轮次、"调了哪些工具"的细节全回放不出来）。
    """

    def test_injects_limit_under_api_prefix(self):
        from guard import opencode_bridge as ob
        self.assertEqual(ob._serve_path('/session/sid-x/message'),
                         '/api/session/sid-x/message?limit=200')
        # 调用方已定口径的不改
        self.assertEqual(ob._serve_path('/session/sid-x/message?limit=50'),
                         '/api/session/sid-x/message?limit=50')
        # 列表等别的路径不搭车
        self.assertEqual(ob._serve_path('/session'), '/api/session')


class SnapshotPendingTest(unittest.TestCase):
    """快照 pending 口径（2026-11-08「等待」标记）：拉到就带，空数组＝确认没有；
    只有 serve 拉不到才整个字段缺省＝未知——端上要拿它清"等待"黄标，
    旧口径 `if pending:` 把空清单当没有直接省略，标记永远清不掉。"""

    def test_empty_pending_is_still_carried(self):
        with mock.patch.object(bridge, '_bridge') as fake:
            fake.health.return_value = {'activeSessions': []}
            with mock.patch.object(bridge, '_pending_questions', lambda: []):
                props = bridge._make_snapshot()['properties']
        self.assertEqual(props['pending'], [])

    def test_unknown_pending_omits_field(self):
        with mock.patch.object(bridge, '_bridge') as fake:
            fake.health.return_value = {'activeSessions': []}
            with mock.patch.object(bridge, '_pending_questions', lambda: None):
                props = bridge._make_snapshot()['properties']
        self.assertNotIn('pending', props)


class FormQuestionEventTest(unittest.TestCase):
    """form.created(kind=question) 译成 question.asked 时必须保留题目正文。"""

    def test_form_created_question_keeps_header_and_body(self):
        ev = {'type': 'form.created', 'properties': {'form': {
            'id': 'frm-1', 'sessionID': 'sid-1', 'metadata': {'kind': 'question'},
            'fields': [{'key': 'q1', 'title': '现象确认', 'description': '具体是哪种异常？',
                        'multiple': False, 'options': [{'label': 'A'}, {'label': 'B'}]}],
        }}}
        lines = opencode_bridge._sse_rekey_line(
            b'data: ' + json.dumps(ev, ensure_ascii=False).encode('utf-8'))
        out = json.loads(lines[0][5:].decode('utf-8'))
        self.assertEqual(out['type'], 'question.asked')
        q = out['properties']['questions'][0]
        self.assertEqual(q['header'], '现象确认')
        self.assertEqual(q['question'], '具体是哪种异常？')
        self.assertEqual(q['options'], ['A', 'B'])


class InterruptedEventTest(unittest.TestCase):
    """用户按停止：interrupted 只翻成 status(idle)+idle，不掺任何熔断提示。

    执行熔断不再打断整轮（拦的是单次调用），提示改由聊天域事件 type=fuse 下发，
    到这里只剩"轮次正常收尾"这一条语义。
    """

    def test_interrupted_is_plain_idle(self):
        line = b'data: ' + json.dumps({
            'type': 'session.execution.interrupted',
            'properties': {'sessionID': 'ses_stop-1'},
        }).encode()
        events = [json.loads(l[5:].decode('utf-8'))
                  for l in opencode_bridge._sse_rekey_line(line)]
        self.assertEqual([e['type'] for e in events], ['session.status', 'session.idle'])
        self.assertNotIn('error', events[0]['properties'])


class LongHistoryDbReplayTest(unittest.TestCase):
    """serve 的 /message 只回 200 条：长会话必须从库里补齐全量（2026-12-03 用户报记录缺失）。"""

    def _db(self):
        import sqlite3
        from guard import opencode_sessions as osessions
        tmp = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        tmp.close()
        conn = sqlite3.connect(tmp.name)
        conn.execute('create table session_v2 (id text primary key, title text)')
        conn.execute('create table session_message '
                     '(id text, session_id text, type text, seq integer, data text)')
        conn.execute("insert into session_v2 (id, title) values ('sid-1', '会话')")
        for n in range(300):
            conn.execute('insert into session_message values (?,?,?,?,?)',
                         (f'msg_{n}u', 'sid-1', 'user', n * 10,
                          json.dumps({'text': f'第{n}问', 'time': {'created': n * 10}})))
            conn.execute('insert into session_message values (?,?,?,?,?)',
                         (f'msg_{n}a', 'sid-1', 'assistant', n * 10 + 1,
                          json.dumps({'content': [{'type': 'text', 'text': f'第{n}答'}],
                                      'time': {'created': n * 10 + 1},
                                      'finish': 'stop'})))
        conn.commit()
        conn.close()
        self.addCleanup(os.remove, tmp.name)
        return mock.patch.object(osessions, 'DB_FILE', tmp.name)

    def test_full_history_when_serve_truncated(self):
        # serve 只回最后两条（模拟 200 条上限造成的截断）
        tail = [
            {'info': {'id': 'msg_299u', 'role': 'user', 'time': {'created': 2990}},
             'parts': [{'type': 'text', 'text': '第299问'}]},
            {'info': {'id': 'msg_299a', 'role': 'assistant', 'time': {'created': 2991},
                      'finish': 'stop'},
             'parts': [{'type': 'text', 'text': '第299答'}]},
        ]
        fake = mock.Mock()
        fake.get.side_effect = lambda path, timeout=15: (
            [{'id': 'sid-1', 'title': '会话', 'time': {'updated': 1}}] if path == '/session'
            else tail if path.endswith('/message') else None)
        with self._db(), mock.patch.object(bridge, '_bridge', fake):
            sess = bridge.get_session('sid-1', all_messages=True)
        self.assertEqual(sess['totalMessages'], 600)
        self.assertEqual(sess['messages'][0]['text'], '第0问')
        self.assertEqual(sess['messages'][-1]['text'], '第299答')

    def test_message_count_not_capped(self):
        from guard import opencode_sessions as osessions
        with self._db():
            counts = osessions.message_counts()
        self.assertEqual(counts['sid-1'], 600)


if __name__ == '__main__':
    unittest.main()
