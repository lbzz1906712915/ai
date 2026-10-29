"""音色试听（voice_tts）测试：清单登记、参数校验、合成落位与回播定位。

合成 CLI 一律 mock（测试不打真引擎、不等 10-30 秒），只验守护侧的契约：
清单里出现该工具、参数按枚举/区间/必填拒绝、产物按时间戳落 tts 目录、
回播只认合法文件名。
"""
import pathlib
import tempfile
import unittest
import wave
from unittest import mock

from guard import config, control, voice_tts


def _make_wav(path, seconds=0.5, rate=8000):
    with wave.open(str(path), 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b'\x00\x00' * int(rate * seconds))


class ManifestTest(unittest.TestCase):
    """工具页清单：/help 自述与接口文档模块都必须能发现音色试听。"""

    def test_help_lists_voice_routes(self):
        routes = {r['path']: r for r in control.control_help()['routes']}
        self.assertIn('/api/v1/voice/generate', routes)
        self.assertIn('/api/v1/voice/audio', routes)
        gen = routes['/api/v1/voice/generate']
        self.assertEqual(gen['method'], 'POST')
        # 参数声明必须让 APP 直接渲染：下拉枚举、滑条区间、默认值都写在 params 里
        body = gen['params']['body']
        for token in ('serena', 'dylan', '0.5-2.0', 'zh|en', '默认 serena'):
            self.assertIn(token, body)

    def test_api_docs_groups_voice(self):
        payload = control._api_docs_payload()
        mods = {m['name'] for m in payload['modules']}
        self.assertIn('音色试听', mods)
        voice = next(m for m in payload['modules'] if m['name'] == '音色试听')
        # 音色试听模块除了试听三路由，还挂着 App「TTS」页的逐句音频整包一族。
        self.assertEqual({r['path'] for r in voice['routes']},
                         {'/api/v1/voice/generate', '/api/v1/voice/audio',
                          '/api/v1/voice/stop',
                          '/api/v1/script-audio', '/api/v1/script-audio/file',
                          '/api/v1/script-audio/text', '/api/v1/script-audio/sentence',
                          '/api/v1/script-audio/generate-all', '/api/v1/script-audio/tone',
                          '/api/v1/script-audio/stop', '/api/v1/script-audio/insert',
                          '/api/v1/script-audio/delete', '/api/v1/script-audio/export'})


class ValidateTest(unittest.TestCase):
    def test_defaults_filled(self):
        p = voice_tts.validate({'text': '测试'})
        self.assertEqual(p['voice'], 'serena')
        self.assertEqual(p['speed'], 1.0)
        self.assertEqual(p['lang_code'], 'zh')
        self.assertEqual(p['instruct'], voice_tts.DEFAULT_INSTRUCT)

    def test_empty_text_rejected(self):
        for body in ({}, {'text': ''}, {'text': '   '}, {'text': 123}):
            with self.assertRaises(ValueError):
                voice_tts.validate(body)

    def test_bad_voice_rejected(self):
        with self.assertRaises(ValueError):
            voice_tts.validate({'text': 'x', 'voice': 'vocoder'})

    def test_speed_range_enforced(self):
        for bad in (0.4, 2.1, 'fast'):
            with self.assertRaises(ValueError):
                voice_tts.validate({'text': 'x', 'speed': bad})

    def test_bad_lang_rejected(self):
        with self.assertRaises(ValueError):
            voice_tts.validate({'text': 'x', 'lang_code': 'fr'})

    def test_overlong_text_rejected(self):
        with self.assertRaises(ValueError):
            voice_tts.validate({'text': '字' * (voice_tts.TEXT_MAX + 1)})


class GenerateTest(unittest.TestCase):
    def setUp(self):
        self._tmp = pathlib.Path(tempfile.mkdtemp())
        self._patcher = mock.patch.object(config, 'TMP_DIR', self._tmp)
        self._patcher.start()
        self.addCleanup(self._patcher.stop)

    def _fake_cli(self, cwd, fail=False):
        """冒充 CLI：在 cwd 里写出 audio_000.wav（与真 CLI 行为一致）。"""
        def run(args, **kw):
            if not fail:
                _make_wav(pathlib.Path(kw['cwd']) / 'audio_000.wav')

            class Proc:
                returncode = 1 if fail else 0
                stdout = b''
                stderr = b'boom' if fail else b''
            return Proc()
        return run

    def test_success_lands_in_tts_dir_with_timestamp(self):
        params = voice_tts.validate({'text': '八月一日'})
        with mock.patch.object(voice_tts, 'CLI_BIN', '/bin/echo'), \
                mock.patch('guard.voice_tts.subprocess.run', side_effect=self._fake_cli(None)):
            result = voice_tts.generate(params)
        self.assertTrue(result['ok'], result)
        self.assertRegex(result['name'], r'^tts-\d{8}-\d{6}-serena\.wav$')
        self.assertEqual(result['seconds'], 0.5)
        self.assertTrue((self._tmp / 'tts' / result['name']).is_file())
        self.assertEqual(result['url'], '/api/v1/voice/audio?name=' + result['name'])
        # 临时工作目录用完即清，产物只留 tts 目录
        self.assertEqual(sorted(p.name for p in self._tmp.iterdir()), ['tts'])

    def test_cli_failure_maps_502_shape(self):
        params = voice_tts.validate({'text': 'x'})
        with mock.patch.object(voice_tts, 'CLI_BIN', '/bin/echo'), \
                mock.patch('guard.voice_tts.subprocess.run', side_effect=self._fake_cli(None, fail=True)):
            result = voice_tts.generate(params)
        self.assertFalse(result['ok'])
        self.assertEqual(result['error'], 'tts-failed')

    def test_busy_when_lock_held(self):
        voice_tts._LOCK.acquire()
        self.addCleanup(voice_tts._LOCK.release)
        result = voice_tts.generate({'text': 'x', 'voice': 'serena', 'instruct': '',
                                     'speed': 1.0, 'lang_code': 'zh'})
        self.assertFalse(result['ok'])
        self.assertEqual(result['error'], 'busy')

    def test_missing_engine_unavailable(self):
        with mock.patch.object(voice_tts, 'CLI_BIN', '/nonexistent/tts'):
            result = voice_tts.generate({'text': 'x', 'voice': 'serena', 'instruct': '',
                                         'speed': 1.0, 'lang_code': 'zh'})
        self.assertFalse(result['ok'])
        self.assertEqual(result['error'], 'tts-unavailable')


class AudioPathTest(unittest.TestCase):
    def setUp(self):
        self._tmp = pathlib.Path(tempfile.mkdtemp())
        self._dir = self._tmp / 'tts'
        self._dir.mkdir()
        self._patcher = mock.patch.object(config, 'TMP_DIR', self._tmp)
        self._patcher.start()
        self.addCleanup(self._patcher.stop)

    def test_traversal_and_bad_shape_rejected(self):
        for bad in ('../etc/passwd', 'tts-9999.wav', '', 'notes.wav',
                    'tts-20261028-223000-serena.wav/../../x', None, 123):
            self.assertIsNone(voice_tts.audio_path(bad))

    def test_existing_file_resolves(self):
        name = 'tts-20261028-223000-serena.wav'
        _make_wav(self._dir / name)
        self.assertEqual(voice_tts.audio_path(name), self._dir / name)

    def test_missing_file_returns_none(self):
        self.assertIsNone(voice_tts.audio_path('tts-20261028-223000-vivian.wav'))


class HandlerRouteTest(unittest.TestCase):
    """路由薄接线：非法 voice 在管理面就回 400，绝不落到 CLI。"""

    class Fake:
        def __init__(self):
            self.sent = []

        def send_json(self, payload, code=200):
            self.sent.append((payload, code))

    def test_generate_bad_voice_400(self):
        fake = self.Fake()
        with mock.patch.object(voice_tts, 'generate') as gen:
            control.Handler._handle_voice_generate(fake, {'text': 'x', 'voice': 'nope'})
            gen.assert_not_called()
        self.assertEqual(fake.sent[0][1], 400)
        self.assertEqual(fake.sent[0][0]['error'], 'bad-request')

    def test_generate_busy_maps_409(self):
        fake = self.Fake()
        with mock.patch.object(voice_tts, 'generate',
                               return_value={'ok': False, 'error': 'busy', 'message': '在跑'}):
            control.Handler._handle_voice_generate(fake, {'text': 'x'})
        self.assertEqual(fake.sent[0][1], 409)

    def test_generate_failure_maps_502(self):
        fake = self.Fake()
        with mock.patch.object(voice_tts, 'generate',
                               return_value={'ok': False, 'error': 'tts-failed', 'message': '炸了'}):
            control.Handler._handle_voice_generate(fake, {'text': 'x'})
        self.assertEqual(fake.sent[0][1], 502)


if __name__ == '__main__':
    unittest.main()
