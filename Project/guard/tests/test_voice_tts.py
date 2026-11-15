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

from guard import config, control, script_audio, voice_tts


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
        # 2026-11-15 补：2026-11-12 TTS 改纯 AI 配给后，整篇合成/任务查询/音频检测
        # 迁到工具面（/v1/tts/synthesize|job|analyze），文档页按同一分组呈现，共 16 条。
        self.assertEqual({r['path'] for r in voice['routes']},
                         {'/api/v1/voice/generate', '/api/v1/voice/audio',
                          '/api/v1/voice/stop',
                          '/api/v1/script-audio', '/api/v1/script-audio/file',
                          '/api/v1/script-audio/text', '/api/v1/script-audio/sentence',
                          '/api/v1/script-audio/generate-all', '/api/v1/script-audio/tone',
                          '/api/v1/script-audio/stop', '/api/v1/script-audio/insert',
                          '/api/v1/script-audio/delete', '/api/v1/script-audio/export',
                          '/v1/tts/synthesize', '/v1/tts/job', '/v1/tts/analyze'})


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


class TtsDirTest(unittest.TestCase):
    """2026-11-08 定案：TTS 产物目录住 ~/AI/output/TTS/，不被凌晨兜底清理当隔夜文件删掉。"""

    def test_lives_outside_cleanup_scope(self):
        self.assertEqual(script_audio.tts_dir(),
                         pathlib.Path.home() / 'AI' / 'output' / 'TTS')


class ExportOverwriteTest(unittest.TestCase):
    """2026-11-08 口径：导出即发布——整轨直接覆盖定时任务在播的固定文件，不再落 .tmp 时间戳副本。"""

    def test_export_targets_morning_audio_file(self):
        from guard import script_audio
        info = {'ok': True, 'path': '/x/时政早听.mp3', 'seconds': 1.0,
                'bytes': 2, 'missing': []}
        with mock.patch.object(config, 'MORNING_AUDIO_FILE', '/x/时政早听.mp3'), \
                mock.patch.object(script_audio, 'merge_to', return_value=info) as m:
            result = script_audio.export_audio()
        self.assertEqual(result, info)
        m.assert_called_once_with(pathlib.Path('/x/时政早听.mp3'))


class ResumeSkipTest(unittest.TestCase):
    """断点续跑判定：指纹没变、文件在 → 跳过；文案改了 → 重跑。"""

    def _doc(self):
        return {'title': 'x', 'tone': '平稳叙述',
                'defaults': {'voice': 'serena', 'instruct': '干脆利落',
                             'speed': 1.0, 'lang_code': 'zh'},
                'sentences': [], 'updated_at': 1}

    def _sentence(self):
        return {'id': 1, 'text': '测试一句', 'status': 'ready', 'audio': 's001.wav',
                'instruct': '干脆利落', 'speed': None, 'voice': None,
                'lang_code': None, 'seconds': 1.0, 'error': None}

    def test_unchanged_ready_sentence_skipped(self):
        import tempfile
        from guard import script_audio as sa
        tmp = tempfile.mkdtemp()
        with mock.patch.dict('os.environ', {'GUARD_TTS_DIR': tmp}), \
                mock.patch.object(sa, '_load', return_value=self._doc()):
            doc, s = self._doc(), self._sentence()
            params, _ = sa._params_for(doc, s, {})
            s['sig'] = sa._synth_sig(params)
            d = sa.audio_dir()
            d.mkdir(parents=True, exist_ok=True)
            (d / 's001.wav').write_bytes(b'x')
            self.assertTrue(sa._skip_on_resume(s, 1))

    def test_changed_text_reruns(self):
        import tempfile
        from guard import script_audio as sa
        tmp = tempfile.mkdtemp()
        with mock.patch.dict('os.environ', {'GUARD_TTS_DIR': tmp}), \
                mock.patch.object(sa, '_load', return_value=self._doc()):
            doc, s = self._doc(), self._sentence()
            params, _ = sa._params_for(doc, s, {})
            s['sig'] = sa._synth_sig(params)
            s['text'] = '文案已经改掉'
            d = sa.audio_dir()
            d.mkdir(parents=True, exist_ok=True)
            (d / 's001.wav').write_bytes(b'x')
            self.assertFalse(sa._skip_on_resume(s, 1))


if __name__ == '__main__':
    unittest.main()
