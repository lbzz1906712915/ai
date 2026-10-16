"""静默播放（loop）模块测试：入参校验、状态聚合、启停与监督重拉的纯本地逻辑。

引擎子进程一律 mock（_spawn/_pid_alive），测试绝不真的拉起浏览器。
"""
import json
import pathlib
import tempfile
import unittest
from unittest import mock

from unified_daemon import config, loop


class LoopDirCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        self.loop_dir = self.root / 'netease-loop'
        self.logs = self.root / 'logs'
        self._patches = [
            mock.patch.object(config, 'LOOP_DIR', self.loop_dir),
            mock.patch.object(config, 'LOGS', self.logs),
            mock.patch.object(config, 'LOOP_ENGINE', self.root / 'loop.mjs'),
        ]
        for p in self._patches:
            p.start()
        (self.root / 'loop.mjs').write_text('// stub\n')

    def tearDown(self):
        for p in self._patches:
            p.stop()
        self._tmp.cleanup()


class LoopValidationTest(unittest.TestCase):
    def test_bad_song_id_rejected(self):
        ok, msg = loop.validate('', 650, 20)
        self.assertFalse(ok)
        ok, msg = loop.validate('abc', 650, 20)
        self.assertFalse(ok)
        ok, msg = loop.validate('3436855494', 650, 20)
        self.assertTrue(ok)

    def test_target_gap_bounds(self):
        self.assertFalse(loop.validate('12345', 0, 20)[0])
        self.assertFalse(loop.validate('12345', 99999, 20)[0])
        self.assertFalse(loop.validate('12345', 650, -1)[0])
        self.assertTrue(loop.validate('12345', 650, 0)[0])

    def test_playlist_required_and_shape(self):
        # 空列表 = 不合规
        self.assertFalse(loop.validate('', 650, 20, playlist=[])[0])
        # 列表里每项必须是 {id:数字字符串, name:...}
        ok, _ = loop.validate('', 650, 20, playlist=[{'id': '12345', 'name': 'a'}])
        self.assertTrue(ok)
        ok, _ = loop.validate('', 650, 20, playlist=[{'name': 'no id'}])
        self.assertFalse(ok)
        ok, _ = loop.validate('', 650, 20, playlist=[{'id': 'abc'}])
        self.assertFalse(ok)
        # 有 playlist 时 song 不传也能过
        ok, _ = loop.validate('', 650, 20, playlist=[{'id': '12345'}])
        self.assertTrue(ok)


class LoopResolveClassifyTest(unittest.TestCase):
    """resolve() 的输入分类是纯字符串拆解，不发网络，覆盖它就够了。"""

    def test_classify_pure_digit_is_song(self):
        kind, sid, _ = loop._classify_url('3436855494')
        self.assertEqual(kind, 'song')
        self.assertEqual(sid, '3436855494')

    def test_classify_playlist_url(self):
        kind, sid, _ = loop._classify_url('https://music.163.com/playlist?id=12345&userid=1')
        self.assertEqual(kind, 'playlist')
        self.assertEqual(sid, '12345')

    def test_classify_artist_url_with_hash(self):
        kind, sid, _ = loop._classify_url('https://music.163.com/#/artist?id=126282909')
        self.assertEqual(kind, 'artist')
        self.assertEqual(sid, '126282909')

    def test_classify_unknown_returns_none(self):
        self.assertEqual((None, None, None), loop._classify_url('https://example.com/x'))

    def test_resolve_short_link_unrecognized(self):
        # 不发网络：直接传一个不被识别为网易云的字符串
        with mock.patch.object(loop, '_short_to_long', return_value='https://example.com/x'):
            out = loop.resolve('https://example.com/x')
        self.assertFalse(out['ok'])
        self.assertEqual(out['error'], 'unrecognized')

    def test_extract_url_from_share_text(self):
        # 整段网易云分享文案（用户复制粘贴的形态）
        text = '分享歌手樱桃小牍子 https://163cn.tv/bh334ikI (来自@网易云音乐)'
        url = loop._extract_url(text)
        self.assertEqual(url, 'https://163cn.tv/bh334ikI')
        # 直链也能从文本里抠出来
        text2 = '分享歌单「跑步听」 http://music.163.com/playlist?id=12345 @网易云音乐'
        self.assertEqual(loop._extract_url(text2), 'http://music.163.com/playlist?id=12345')
        # 纯数字没 URL 时原样回
        self.assertEqual(loop._extract_url('3436855494'), '3436855494')
        # 文本里没有 URL 时也原样回
        self.assertEqual(loop._extract_url('没链接'), '没链接')

    def test_resolve_pasted_share_text(self):
        # 完整分享文案：resolve 应该抠出 163cn.tv → HEAD → artist → 2 首
        text = '分享歌手樱桃小牍子 https://163cn.tv/bh334ikI (来自@网易云音乐)'
        with mock.patch.object(loop, '_short_to_long', return_value='https://music.163.com/#/artist?id=126282909'):
            out = loop.resolve(text)
        self.assertTrue(out['ok'])
        self.assertEqual(out['kind'], 'artist')
        self.assertEqual(out['id'], '126282909')


class LoopStatusTest(LoopDirCase):
    def test_status_without_any_file_is_idle(self):
        st = loop.status()
        self.assertTrue(st['ok'])
        self.assertEqual(st['state'], 'idle')
        self.assertEqual(st['count'], 0)
        self.assertFalse(st['active'])
        self.assertFalse(st['engineAlive'])

    def test_status_merges_state_and_meta(self):
        self.loop_dir.mkdir(parents=True, exist_ok=True)
        (self.loop_dir / 'state.json').write_text(json.dumps(
            {'state': 'running', 'songId': '123456', 'count': 42, 'target': 650, 'message': 'ok'}))
        (self.loop_dir / 'meta.json').write_text(json.dumps({'active': True, 'enginePid': 999}))
        with mock.patch.object(loop, '_engine_alive', return_value=True):
            st = loop.status()
        self.assertTrue(st['active'])
        self.assertEqual(st['count'], 42)
        self.assertEqual(st['songId'], '123456')


class LoopStartStopTest(LoopDirCase):
    def test_start_rejects_bad_song_without_spawning(self):
        with mock.patch.object(loop, '_spawn') as spawn:
            out = loop.start('nope')
        self.assertFalse(out['ok'])
        self.assertEqual(out['error'], 'bad-request')
        spawn.assert_not_called()

    def test_start_writes_meta_and_state(self):
        with mock.patch.object(loop, '_spawn', return_value=4321):
            out = loop.start('3436855494', 650, 20)
        self.assertTrue(out['ok'])
        meta = json.loads((self.loop_dir / 'meta.json').read_text())
        self.assertTrue(meta['active'])
        self.assertEqual(meta['enginePid'], 4321)
        self.assertEqual(meta['songId'], '3436855494')
        state = json.loads((self.loop_dir / 'state.json').read_text())
        self.assertEqual(state['state'], 'starting')

    def test_start_conflicts_when_engine_alive(self):
        with mock.patch.object(loop, '_spawn', return_value=1):
            loop.start('123456')
        with mock.patch.object(loop, '_engine_alive', return_value=True), \
                mock.patch.object(loop, '_spawn') as spawn:
            out = loop.start('123456')
        self.assertFalse(out['ok'])
        self.assertEqual(out['error'], 'already-running')
        spawn.assert_not_called()

    def test_stop_keeps_count(self):
        with mock.patch.object(loop, '_spawn', return_value=7):
            loop.start('123456', 650, 20)
        (self.loop_dir / 'state.json').write_text(json.dumps(
            {'state': 'running', 'songId': '123456', 'count': 13}))
        with mock.patch.object(loop, '_pid_alive', return_value=False), \
                mock.patch.object(loop.os, 'killpg'):
            out = loop.stop()
        self.assertTrue(out['ok'])
        self.assertEqual(out['count'], 13)
        meta = json.loads((self.loop_dir / 'meta.json').read_text())
        self.assertFalse(meta['active'])


class LoopSupervisorTest(LoopDirCase):
    def _seed(self, state, meta):
        self.loop_dir.mkdir(parents=True, exist_ok=True)
        (self.loop_dir / 'state.json').write_text(json.dumps(state))
        (self.loop_dir / 'meta.json').write_text(json.dumps(meta))

    def test_respawns_running_engine_that_died(self):
        self._seed({'state': 'running', 'songId': '123456', 'count': 5},
                   {'active': True, 'enginePid': 111, 'target': 650, 'gap': 20})
        with mock.patch.object(loop, '_engine_alive', return_value=False), \
                mock.patch.object(loop, '_spawn', return_value=222) as spawn:
            loop.supervisor_once()
        spawn.assert_called_once()
        meta = json.loads((self.loop_dir / 'meta.json').read_text())
        self.assertEqual(meta['enginePid'], 222)

    def test_terminal_states_clear_active_without_respawn(self):
        self._seed({'state': 'login-required'}, {'active': True, 'enginePid': 111})
        with mock.patch.object(loop, '_engine_alive', return_value=False), \
                mock.patch.object(loop, '_spawn') as spawn:
            loop.supervisor_once()
        spawn.assert_not_called()
        meta = json.loads((self.loop_dir / 'meta.json').read_text())
        self.assertFalse(meta['active'])

    def test_restart_rate_limit_stops_respawning(self):
        self._seed({'state': 'running', 'songId': '123456'}, {'active': True, 'enginePid': 111})
        loop._restart_times.clear()
        import time as _t
        now = _t.time()
        for _ in range(loop.RESTART_MAX):
            loop._restart_times.append(now)
        with mock.patch.object(loop, '_engine_alive', return_value=False), \
                mock.patch.object(loop, '_spawn') as spawn:
            loop.supervisor_once()
        spawn.assert_not_called()
        state = json.loads((self.loop_dir / 'state.json').read_text())
        self.assertEqual(state['state'], 'error')


class LoopPlaylistStartTest(LoopDirCase):
    """playlist 启动路径：写 playlist.json、meta/state 多 playlistSize/Index/Round 字段。"""

    def test_start_with_playlist_writes_file_and_state(self):
        songs = [{'id': '123456', 'name': 'A'}, {'id': '789012', 'name': 'B'}]
        # _spawn mock 掉：不真拉引擎；只关心落盘内容与 cmd 是否带 --playlist
        with mock.patch.object(loop, '_spawn', return_value=555) as spawn:
            out = loop.start('', 650, 20, playlist=songs, name='测试', kind='playlist')
        self.assertTrue(out['ok'])
        self.assertEqual(out['kind'], 'playlist')
        self.assertEqual(out['playlistSize'], 2)
        # _spawn 接受了 playlist_path（不为空、且指向 playlist.json）
        spawn.assert_called_once()
        playlist_path = str(spawn.call_args.args[4])
        self.assertTrue(playlist_path.endswith('playlist.json'),
                        f'_spawn 收到的 playlist_path 应指向 playlist.json，实际：{playlist_path}')
        # playlist.json 写了出来
        pl = json.loads((self.loop_dir / 'playlist.json').read_text())
        self.assertEqual([s['id'] for s in pl['songs']], ['123456', '789012'])
        meta = json.loads((self.loop_dir / 'meta.json').read_text())
        self.assertEqual(meta['kind'], 'playlist')
        self.assertEqual(meta['name'], '测试')
        self.assertEqual(meta['playlistSize'], 2)
        self.assertEqual(meta['songId'], '123456')  # 首首
        state = json.loads((self.loop_dir / 'state.json').read_text())
        self.assertEqual(state['playlistSize'], 2)
        self.assertEqual(state['playlistIndex'], 0)
        self.assertEqual(state['playlistRound'], 0)

    def test_engine_cmd_includes_playlist_flag(self):
        """_engine_cmd 拼 cmd 时确实把 --playlist <path> 加进去。"""
        from unified_daemon import loop as L
        cmd = L._engine_cmd('run', '', 650, 20, '/tmp/playlist.json')
        self.assertIn('--playlist', cmd)
        self.assertIn('/tmp/playlist.json', cmd)
        # 单曲旧入口依然能走
        cmd2 = L._engine_cmd('run', '3436855494', 650, 20, '')
        self.assertIn('--song', cmd2)
        self.assertNotIn('--playlist', cmd2)

    def test_status_includes_playlist_songs(self):
        self.loop_dir.mkdir(parents=True, exist_ok=True)
        (self.loop_dir / 'state.json').write_text(json.dumps(
            {'state': 'running', 'songId': '123456', 'kind': 'playlist', 'name': '测试',
             'playlistSize': 2, 'playlistIndex': 1, 'playlistRound': 3, 'count': 3, 'target': 650}))
        (self.loop_dir / 'meta.json').write_text(json.dumps({'active': True, 'enginePid': 999}))
        (self.loop_dir / 'playlist.json').write_text(json.dumps(
            {'songs': [{'id': '123456', 'name': 'A'}, {'id': '789012', 'name': 'B'}]}))
        with mock.patch.object(loop, '_engine_alive', return_value=True):
            st = loop.status()
        self.assertEqual(st['kind'], 'playlist')
        self.assertEqual(st['playlistSize'], 2)
        self.assertEqual(st['playlistIndex'], 1)
        self.assertEqual(st['playlistRound'], 3)
        self.assertEqual(st['name'], '测试')
        self.assertEqual([s['id'] for s in st['songs']], ['123456', '789012'])


if __name__ == '__main__':
    unittest.main()
