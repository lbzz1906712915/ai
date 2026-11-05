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
        self.assertTrue(config.MORNING_AUDIO_FILE.endswith('combined.mp3'))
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


class TestSingleFileHandler(unittest.TestCase):
    """本地服务把整份文件写给音箱，写完后置位 served（后台据此关服务）。"""

    def test_serves_whole_file_and_marks_served(self):
        import http.server, os, tempfile, threading, urllib.request
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'a.mp3')
            with open(path, 'wb') as f:
                f.write(b'x' * 5000)
            morning_audio._SingleFileHandler.file_path = path
            morning_audio._SingleFileHandler.served = threading.Event()
            srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0),
                                                  morning_audio._SingleFileHandler)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                port = srv.server_address[1]
                body = urllib.request.urlopen(
                    f'http://127.0.0.1:{port}/morning.mp3', timeout=5).read()
            finally:
                srv.shutdown()
        self.assertEqual(len(body), 5000)
        self.assertTrue(morning_audio._SingleFileHandler.served.is_set())


class TestPlayOncePush(unittest.TestCase):
    def _patch(self, push_ok=True, ip='192.168.1.65'):
        import tempfile
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = f'{tmp.name}/a.mp3'
        open(path, 'wb').write(b'x')
        orig = (config.MORNING_AUDIO_FILE, morning_audio._lan_ip,
                morning_audio._push_to_speaker, morning_audio.subprocess)
        pushed = []

        def fake_push(audio, lan_ip, logger):
            pushed.append((audio, lan_ip))
            return push_ok

        def fake_popen(*a, **kw):
            pushed.append('afplay')

        class _Sub:
            Popen = staticmethod(fake_popen)
            DEVNULL = None

        config.MORNING_AUDIO_FILE = path
        morning_audio._lan_ip = lambda: ip
        morning_audio._push_to_speaker = fake_push
        morning_audio.subprocess = _Sub
        self.addCleanup(lambda: setattr(config, 'MORNING_AUDIO_FILE', orig[0]))
        self.addCleanup(lambda: setattr(morning_audio, '_lan_ip', orig[1]))
        self.addCleanup(lambda: setattr(morning_audio, '_push_to_speaker', orig[2]))
        self.addCleanup(lambda: setattr(morning_audio, 'subprocess', orig[3]))
        return pushed

    def test_push_only_no_local_playback(self):
        pushed = self._patch()
        r = morning_audio.play_once()
        self.assertTrue(r['ok'])
        self.assertIn('音箱自行播完停止', r['result'])
        self.assertEqual(len(pushed), 1)
        self.assertNotIn('afplay', pushed[0])

    def test_falls_back_to_mac_speaker_when_push_fails(self):
        pushed = self._patch(push_ok=False)
        r = morning_audio.play_once()
        self.assertTrue(r['ok'])
        self.assertIn('Mac 扬声器', r['result'])
        self.assertIn('afplay', pushed)

    def test_no_lan_ip_goes_straight_to_speaker(self):
        pushed = self._patch(ip='')
        r = morning_audio.play_once()
        self.assertTrue(r['ok'])
        self.assertIn('afplay', pushed)


if __name__ == '__main__':
    unittest.main()
