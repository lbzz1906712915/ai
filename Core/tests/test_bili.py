"""B 站视频提取：字幕优先、音频回退、时间轴还原与错误码分类。

全部脱网：`guard.ports.bili` 的各接口在测试里换成录好的形状，转写端口用假实现。
真正跑 ffmpeg/mlx-whisper 的只有 `asr` 的平台闸门那一条，不下载模型。
"""
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from guard import config, tools
from guard.ports import asr, bili as bili_port, http
from guard.services import bili


def _view(code=0, bvid='BV1xx411c7mD', duration=600):
    return {'code': code, 'message': 'ok' if code == 0 else '稿件不可见',
            'data': {'bvid': bvid, 'aid': 170001, 'title': '一个视频', 'duration': duration,
                     'pubdate': 1700000000, 'tname': '财经',
                     'desc': '简介' * 10,
                     'owner': {'name': 'UP 主', 'mid': 123},
                     'pages': [{'cid': 456}],
                     'stat': {'view': 1, 'danmaku': 2, 'reply': 3, 'favorite': 4,
                              'coin': 5, 'share': 6, 'like': 7}}}


class TextHelpersTest(unittest.TestCase):
    def test_汉字之间去空格_英文保留(self):
        self.assertEqual(bili.collapse_cjk_spaces('这 是 A 股 的 事'), '这是 A 股的事')

    def test_中文正文直接拼接(self):
        segments = [{'text': '第一条。'}, {'text': '第二条。'}]
        self.assertEqual(bili.join_transcript(segments), '第一条。第二条。')

    def test_英文正文按空格拼接(self):
        segments = [{'text': 'hello'}, {'text': 'world'}]
        self.assertEqual(bili.join_transcript(segments), 'hello world')


class AudioUrlsTest(unittest.TestCase):
    def test_DASH取带宽最高一档(self):
        play = {'data': {'dash': {'audio': [
            {'id': 30280, 'bandwidth': 100000, 'baseUrl': 'low'},
            {'id': 30216, 'bandwidth': 300000, 'baseUrl': 'high'}]}}}
        self.assertEqual(bili.audio_urls(play), ['high'])

    def test_没有DASH时回退durl各段(self):
        play = {'data': {'durl': [{'url': 'a'}, {'backup_url': ['b']}]}}
        self.assertEqual(bili.audio_urls(play), ['a', 'b'])

    def test_没有任何音频流给空列表(self):
        self.assertEqual(bili.audio_urls({'data': {}}), [])


class ExtractTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.object(config, 'TMP_DIR', self.tmp.name)
        patcher.start()
        self.addCleanup(patcher.stop)
        http.reset_throttle()

    def _patch_ports(self, **overrides):
        defaults = {
            'resolve_bvid': lambda target, cookie='': 'BV1xx411c7mD',
            'view': lambda bvid, cookie='': _view(),
            'player': lambda bvid, cid, cookie='': {'data': {'subtitle': {'subtitles': []}}},
            'playurl': lambda bvid, cid, cookie='': {
                'data': {'dash': {'audio': [{'bandwidth': 1, 'baseUrl': 'https://cdn/audio'}]}}},
            'download': lambda url, path, cookie='': 20480,
            'subtitles': bili_port.subtitles,
            'subtitle_body': lambda url, cookie='': None,
        }
        defaults.update(overrides)
        for name, value in defaults.items():
            patcher = mock.patch.object(bili_port, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_有字幕时走CC不再转写(self):
        self._patch_ports(
            subtitles=lambda player_json: [{'lang': '中文（自动生成）', 'url': 'https://sub'}],
            subtitle_body=lambda url, cookie='': [
                {'from': 0, 'to': 2.5, 'content': '第一 句话'},
                {'from': 2.5, 'to': 5, 'content': '第二句'}])
        with mock.patch.object(asr, 'transcribe', side_effect=AssertionError('不该转写')):
            payload, warnings = bili.extract('BV1xx411c7mD')
        self.assertEqual(payload['transcript'], '第一句话第二句')
        self.assertEqual(payload['transcriptSource']['engine'], 'cc')
        self.assertEqual(payload['segmentCount'], 2)
        self.assertEqual(warnings, [])
        self.assertFalse(payload['truncated'])

    def test_没字幕时转写并按倍速还原时间轴(self):
        self._patch_ports(view=lambda bvid, cookie='': _view(duration=20))
        fake_segments = [{'from': 0.0, 'to': 10.0, 'text': '转写正文'}]
        with mock.patch.object(asr, 'to_wav', lambda src, dst, speed, work: dst), \
                mock.patch.object(asr, 'transcribe', lambda wav, work: fake_segments), \
                mock.patch.dict('os.environ', {'GUARD_BILI_ASR_SPEED': '2.0'}):
            payload, warnings = bili.extract('https://www.bilibili.com/video/BV1xx411c7mD')
        self.assertEqual(payload['transcript'], '转写正文')
        self.assertEqual(payload['segments'][0]['to'], 20.0)
        self.assertEqual(payload['transcriptSource']['speed'], 2.0)
        self.assertEqual(payload['transcriptSource']['engine'], 'mlx-whisper')
        self.assertGreaterEqual(payload['transcriptSource']['coverage'], 0)
        self.assertEqual(warnings, [])

    def test_试看片段覆盖不足时给警告(self):
        self._patch_ports(view=lambda bvid, cookie='': _view(duration=6000))
        with mock.patch.object(asr, 'to_wav', lambda src, dst, speed, work: dst), \
                mock.patch.object(asr, 'transcribe', lambda wav, work: [
                    {'from': 0.0, 'to': 60.0, 'text': '只有开头'}]), \
                mock.patch.dict('os.environ', {'GUARD_BILI_ASR_SPEED': '1.0'}):
            payload, warnings = bili.extract('BV1xx411c7mD')
        self.assertEqual(len(warnings), 1)
        self.assertIn('bili-audio-partial', warnings[0])
        self.assertEqual(payload['transcriptSource']['coverage'], 0.01)

    def test_稿件不可见报404不可重试(self):
        self._patch_ports(view=lambda bvid, cookie='': _view(code=-404))
        with self.assertRaises(bili.BiliError) as ctx:
            bili.extract('BV1xx411c7mD')
        self.assertEqual(ctx.exception.code, 'BILI_VIDEO_NOT_FOUND')
        self.assertEqual(ctx.exception.status, 404)
        self.assertFalse(ctx.exception.retryable)

    def test_短链404判定为目标无效(self):
        def boom(target, cookie=''):
            raise http.FetchError('http_status', 'HTTP 404', target)

        self._patch_ports(resolve_bvid=boom)
        with self.assertRaises(bili.BiliError) as ctx:
            bili.extract('https://b23.tv/xxxx')
        self.assertEqual(ctx.exception.code, 'INVALID_TARGET')
        self.assertEqual(ctx.exception.status, 400)

    def test_识别不出BV号直接拒绝(self):
        self._patch_ports(resolve_bvid=lambda target, cookie='': None)
        with self.assertRaises(bili.BiliError) as ctx:
            bili.extract('随便写的')
        self.assertEqual(ctx.exception.code, 'INVALID_TARGET')

    def test_转写失败区分超时与工具失败(self):
        self._patch_ports()
        with mock.patch.object(asr, 'to_wav', lambda src, dst, speed, work: dst), \
                mock.patch.object(asr, 'transcribe',
                                  side_effect=asr.AsrError('timeout', '转写超时')):
            with self.assertRaises(bili.BiliError) as ctx:
                bili.extract('BV1xx411c7mD')
        self.assertEqual(ctx.exception.code, 'UPSTREAM_TIMEOUT')
        self.assertTrue(ctx.exception.retryable)
        self.assertEqual(ctx.exception.status, 504)


class AsrGatewayTest(unittest.TestCase):
    def test_非苹果芯片直接报本机工具不可用(self):
        with mock.patch('platform.machine', return_value='x86_64'):
            with self.assertRaises(asr.AsrError) as ctx:
                asr.transcribe('x.wav', tempfile.gettempdir())
        self.assertEqual(ctx.exception.kind, 'failed')
        self.assertIn('Apple Silicon', ctx.exception.detail)

    def test_转码命令取config里的ffmpeg路径(self):
        with tempfile.TemporaryDirectory() as work:
            dst = pathlib.Path(work) / 'a.wav'
            with mock.patch('subprocess.run') as run, \
                    mock.patch.object(config, 'FFMPEG_BIN', '/fake/ffmpeg'):
                def fake_run(*a, **k):
                    dst.write_bytes(b'x' * 20480)
                    return mock.Mock(returncode=0)

                run.side_effect = fake_run
                asr.to_wav('a.m4s', dst, 1.5, work)
            argv = run.call_args[0][0]
        self.assertEqual(argv[0], '/fake/ffmpeg')
        self.assertIn('atempo=1.5', argv)


class ToolLayerTest(unittest.TestCase):
    def test_url必填(self):
        with self.assertRaises(tools.ToolError) as ctx:
            tools.bili_extract({})
        self.assertEqual(ctx.exception.code, 'INVALID_ARGUMENT')

    def test_服务层错误码原样透出(self):
        def boom(target):
            raise bili.BiliError('INVALID_TARGET', '认不出来', 400, False)

        with mock.patch.object(tools.bili_service, 'extract', boom):
            with self.assertRaises(tools.ToolError) as ctx:
                tools.bili_extract({'url': ['xx']})
        self.assertEqual(ctx.exception.code, 'INVALID_TARGET')
        self.assertEqual(ctx.exception.status, 400)

    def test_成功时warnings走独立通道(self):
        with mock.patch.object(tools.bili_service, 'extract',
                               lambda target: ({'video': {'bvid': target}}, ['w1', 2])):
            operation, payload, warnings = tools.bili_extract({'url': ['BV1xx411c7mD']})
        self.assertEqual(operation, 'bili.extract')
        self.assertEqual(payload['video']['bvid'], 'BV1xx411c7mD')
        self.assertEqual(warnings, ['w1'])


if __name__ == '__main__':
    unittest.main()
