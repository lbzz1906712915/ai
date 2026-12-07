"""早听本机扬声器链路：配置形状与回退行为钉死（不真的出声）。"""
import pathlib
import unittest

from guard import config, morning_audio


class _Host:
    Unsupported = RuntimeError

    def __init__(self, fail_on_play=False, killed=0):
        self.played = []
        self.fail_on_play = fail_on_play
        self.killed = killed

    def play_audio(self, path):
        if self.fail_on_play:
            raise OSError('afplay 起不来')
        self.played.append(path)

    def stop_audio(self):
        return self.killed


class TestConfigShape(unittest.TestCase):
    def test_audio_file_stays_in_output(self):
        # 整轨落 ~/AI/output/（输出目录不被临时清理兜底清掉），文件固定名"时政早听.mp3"
        self.assertEqual(config.MORNING_AUDIO_FILE,
                         str(pathlib.Path.home() / 'AI' / 'output' / '时政早听.mp3'))

    def test_dlna_config_gone(self):
        # 2026-12-07 用户定：不用小爱音箱，改本机扬声器；DLNA 的 UDN 配置随链路一起删
        for gone in ('MORNING_AUDIO_DLNA_UDN', 'MORNING_AUDIO_BT_ADDR', 'MORNING_AUDIO_BT_DEVICE'):
            self.assertFalse(hasattr(config, gone), f'{gone} 应随音箱链路一起删除')


class TestPlayOnce(unittest.TestCase):
    def setUp(self):
        self._orig_file = config.MORNING_AUDIO_FILE
        self._orig_host = morning_audio.host
        self.addCleanup(setattr, config, 'MORNING_AUDIO_FILE', self._orig_file)
        self.addCleanup(setattr, morning_audio, 'host', self._orig_host)

    def test_plays_on_local_speaker(self):
        host = _Host()
        morning_audio.host = host
        r = morning_audio.play_once()
        self.assertTrue(r['ok'])
        self.assertIn('本机扬声器', r['result'])
        self.assertEqual(host.played, [config.MORNING_AUDIO_FILE])

    def test_missing_file_is_honest(self):
        import tempfile
        morning_audio.host = _Host()
        with tempfile.TemporaryDirectory() as d:
            config.MORNING_AUDIO_FILE = f'{d}/不存在.mp3'
            r = morning_audio.play_once()
        self.assertFalse(r['ok'])
        self.assertIn('不存在', r['result'])

    def test_player_failure_is_reported(self):
        morning_audio.host = _Host(fail_on_play=True)
        r = morning_audio.play_once()
        self.assertFalse(r['ok'])
        self.assertIn('播放失败', r['result'])


class TestStopPlayback(unittest.TestCase):
    def setUp(self):
        self._orig_host = morning_audio.host
        self.addCleanup(setattr, morning_audio, 'host', self._orig_host)

    def test_stop_kills_local_player(self):
        morning_audio.host = _Host(killed=1)
        r = morning_audio.stop_playback()
        self.assertTrue(r['ok'])
        self.assertIn('已终止', r['result'])

    def test_stop_is_idempotent(self):
        morning_audio.host = _Host(killed=0)
        r = morning_audio.stop_playback()
        self.assertTrue(r['ok'])
        self.assertIn('没有在播放', r['result'])


if __name__ == '__main__':
    unittest.main()
