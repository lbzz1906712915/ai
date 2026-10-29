"""早听局域网链路：纯解析函数与配置形状钉死（不碰网络）。"""
import unittest

from guard import config, morning_audio


class TestParseSearchResponse(unittest.TestCase):
    def test_extracts_location(self):
        data = (b'HTTP/1.1 200 OK\r\nCACHE-CONTROL: max-age=1800\r\n'
                b'LOCATION: http://192.168.1.14:9999/uuid.xml\r\nST: xxx\r\n\r\n')
        self.assertEqual(morning_audio.parse_search_response(data),
                         'http://192.168.1.14:9999/uuid.xml')

    def test_case_insensitive_and_missing(self):
        data = b'HTTP/1.1 200 OK\r\nlocation: http://a/b.xml\r\n\r\n'
        self.assertEqual(morning_audio.parse_search_response(data), 'http://a/b.xml')
        self.assertEqual(morning_audio.parse_search_response(b'HTTP/1.1 200 OK\r\n\r\n'), '')


class TestConfigShape(unittest.TestCase):
    def test_lan_dlna_replaced_bluetooth(self):
        self.assertTrue(config.MORNING_AUDIO_FILE.endswith('时政纪念日早间记忆-川腔.mp3'))
        self.assertEqual(config.MORNING_AUDIO_DLNA_UDN,
                         '2f7027b9-2ba7-406c-add2-a11fbb47cc32')
        for gone in ('MORNING_AUDIO_BT_ADDR', 'MORNING_AUDIO_BT_DEVICE', 'BLUEUTIL_BIN'):
            self.assertFalse(hasattr(config, gone), f'{gone} 应随蓝牙链路一起删除')

    def test_play_once_missing_file_is_honest(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            orig = config.MORNING_AUDIO_FILE
            try:
                config.MORNING_AUDIO_FILE = f'{d}/不存在.mp3'
                r = morning_audio.play_once()
            finally:
                config.MORNING_AUDIO_FILE = orig
        self.assertFalse(r['ok'])
        self.assertIn('不存在', r['result'])


if __name__ == '__main__':
    unittest.main()
