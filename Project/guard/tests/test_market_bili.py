"""B 站提取：接口解析、字幕优先、DASH/durl 回退、试看覆盖校验、失败信封、外壳参数。

全程脱网：接口用假 JSON，ffmpeg/whisper 用桩函数，音频文件由假下载写出。
唯一需要磁盘的东西是 whisper 模型文件的"存在性"，用一个空文件冒充。
"""
import importlib.util
import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

from guard.ports import asr, bili as bili_port, http
from guard.services import bili as bili_service

VIEW_OK = {
    'code': 0,
    'data': {
        'bvid': 'BV1xx411c7mD', 'aid': 170001, 'title': '测试视频',
        'owner': {'name': 'UP 主', 'mid': 42},
        'duration': 100, 'pubdate': 1700000000, 'tname': '科技', 'desc': 'd' * 600,
        'pages': [{'cid': 111}],
        'stat': {'view': 10, 'danmaku': 1, 'reply': 2, 'favorite': 3,
                 'coin': 4, 'share': 5, 'like': 6},
    },
}

SRT_OK = ('1\n00:00:00,000 --> 00:00:05,000\n你好 世界\n\n'
          '2\n00:00:05,000 --> 00:00:09,000\n第二句\n')


class PortTest(unittest.TestCase):
    def test_view_地址与_referer(self):
        calls = []

        def fake(url, **kw):
            calls.append((url, kw))
            return VIEW_OK

        with mock.patch.object(http, 'fetch_json', fake):
            self.assertEqual(bili_port.view('BV1xx411c7mD'), VIEW_OK)
        self.assertEqual(calls[0][0],
                         'https://api.bilibili.com/x/web-interface/view?bvid=BV1xx411c7mD')
        self.assertEqual(calls[0][1]['referer'], 'https://www.bilibili.com/')
        self.assertIsNone(calls[0][1]['headers'], '没配 Cookie 就不该发空 Cookie 头')

    def test_cookie_非空才带(self):
        calls = []

        def fake(url, **kw):
            calls.append(kw)
            return VIEW_OK

        with mock.patch.object(http, 'fetch_json', fake):
            bili_port.view('BV1xx411c7mD', 'SESSDATA=x')
        self.assertEqual(calls[0]['headers'], {'Cookie': 'SESSDATA=x'})

    def test_字幕列表补全协议并丢掉没地址的(self):
        player = {'data': {'subtitle': {'subtitles': [
            {'lan_doc': '中文', 'subtitle_url': '//i0.hdslb.com/a.json'},
            {'lan_doc': '英文'},
            {'lan': 'ai-zh', 'subtitle_url': 'https://i0.hdslb.com/b.json'},
        ]}}}
        self.assertEqual(bili_port.subtitles(player), [
            {'lang': '中文', 'url': 'https://i0.hdslb.com/a.json'},
            {'lang': 'ai-zh', 'url': 'https://i0.hdslb.com/b.json'},
        ])

    def test_没有字幕给空列表(self):
        self.assertEqual(bili_port.subtitles({'code': 0, 'data': {}}), [])

    def test_bv_号直接命中不联网(self):
        with mock.patch.object(http, 'final_url', side_effect=AssertionError('不该展开短链')):
            self.assertEqual(bili_port.resolve_bvid('看这个 BV1xx411c7mD 好看'), 'BV1xx411c7mD')

    def test_短链跟随跳转到_bv(self):
        with mock.patch.object(http, 'final_url',
                               return_value='https://www.bilibili.com/video/BV1xx411c7mD/?p=1'):
            self.assertEqual(bili_port.resolve_bvid('https://b23.tv/abcd'), 'BV1xx411c7mD')

    def test_跳到_av_页用_aid_换_bvid(self):
        with mock.patch.object(http, 'final_url',
                               return_value='https://www.bilibili.com/video/av170001'), \
                mock.patch.object(http, 'fetch_json',
                                  return_value={'code': 0, 'data': {'bvid': 'BV1xx411c7mD'}}) as fetch:
            self.assertEqual(bili_port.resolve_bvid('https://b23.tv/xyz'), 'BV1xx411c7mD')
        self.assertIn('aid=170001', fetch.call_args[0][0])

    def test_认不出来给_None(self):
        self.assertIsNone(bili_port.resolve_bvid('不是链接'))
        with mock.patch.object(http, 'final_url', return_value='https://example.test/x'):
            self.assertIsNone(bili_port.resolve_bvid('https://b23.tv/xyz'))

    def test_下载带上_referer与_cookie(self):
        with mock.patch.object(http, 'download', return_value=10) as dl:
            bili_port.download('https://cdn.test/a.m4s', '/tmp/a.m4s', 'SESSDATA=x')
        self.assertEqual(dl.call_args[0][:2], ('https://cdn.test/a.m4s', '/tmp/a.m4s'))
        self.assertEqual(dl.call_args[1]['referer'], 'https://www.bilibili.com/')
        self.assertEqual(dl.call_args[1]['headers'], {'Cookie': 'SESSDATA=x'})


class AlgorithmTest(unittest.TestCase):
    def test_srt_解析与时间轴(self):
        segs = bili_service.parse_srt(SRT_OK)
        self.assertEqual([s['text'] for s in segs], ['你好世界', '第二句'])
        self.assertEqual(segs[0]['from'], 0.0)
        self.assertEqual(segs[1]['to'], 9.0)

    def test_srt_时间戳坏了就跳过整块(self):
        text = '1\n00:00:aa,000 --> 00:00:05,000\n坏的\n\n2\n00:00:05,000 --> 00:00:06,000\n好的\n'
        self.assertEqual([s['text'] for s in bili_service.parse_srt(text)], ['好的'])

    def test_只在汉字之间去空格(self):
        self.assertEqual(bili_service.collapse_cjk_spaces('你好 世界'), '你好世界')
        self.assertEqual(bili_service.collapse_cjk_spaces('hello world 你好'), 'hello world 你好')

    def test_中文拼接不加空格_英文拼接加空格(self):
        self.assertEqual(bili_service.join_transcript(
            [{'text': '你好'}, {'text': '世界'}]), '你好世界')
        self.assertEqual(bili_service.join_transcript(
            [{'text': 'hello '}, {'text': 'world'}]), 'hello world')

    def test_dash_取带宽最高(self):
        play = {'data': {'dash': {'audio': [
            {'id': 30216, 'bandwidth': 100, 'baseUrl': 'https://cdn.test/low.m4s'},
            {'id': 30280, 'bandwidth': 900, 'baseUrl': 'https://cdn.test/high.m4s'},
        ]}}}
        self.assertEqual(bili_service.audio_urls(play), ['https://cdn.test/high.m4s'])

    def test_durl_回退取_url_与备用地址(self):
        play = {'data': {'durl': [
            {'url': 'https://cdn.test/1.m4s'},
            {'backup_url': ['https://cdn.test/2.m4s']},
            {},
        ]}}
        self.assertEqual(bili_service.audio_urls(play),
                         ['https://cdn.test/1.m4s', 'https://cdn.test/2.m4s'])

    def test_没有可下载流给空(self):
        self.assertEqual(bili_service.audio_urls({'data': {}}), [])


class ServiceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.model = os.path.join(self.tmp, 'ggml-small.bin')
        pathlib.Path(self.model).write_bytes(b'0')
        for patcher in (mock.patch.object(asr, 'MODEL', self.model),
                        mock.patch.object(bili_service, 'TMP_DIR', self.tmp)):
            patcher.start()
            self.addCleanup(patcher.stop)

    # ---- 工具 ----

    def _download(self, size=20000, fill=b'x'):
        seen = {}

        def fake(url, path, cookie='', timeout=None):
            seen['url'] = url
            pathlib.Path(path).write_bytes(fill * size)
            return size

        return fake, seen

    def _raiser(self, exc):
        def raise_it(*a, **kw):
            raise exc
        return raise_it

    def _extract(self, *, view=VIEW_OK, player=None, sub_body=None, play=None,
                 download=None, srt=SRT_OK, target='BV1xx411c7mD', to_wav=None):
        if player is None:
            player = {'code': 0, 'data': {'subtitle': {'subtitles': []}}}
        if play is None:
            play = {'code': 0, 'data': {'dash': {'audio': [
                {'bandwidth': 100, 'baseUrl': 'https://cdn.test/audio.m4s'}]}}}
        if download is None:
            download = self._download()[0]
        if sub_body is None:
            sub_body = lambda url, cookie='': None          # noqa: E731
        if isinstance(srt, Exception):
            asr_transcribe = self._raiser(srt)
        else:
            asr_transcribe = lambda *a, **kw: srt           # noqa: E731
        if to_wav is None:
            to_wav = lambda *a, **kw: None                  # noqa: E731
        view_kw = ({'side_effect': self._raiser(view)} if isinstance(view, Exception)
                   else {'return_value': view})
        with mock.patch.object(bili_port, 'view', **view_kw), \
                mock.patch.object(bili_port, 'player', return_value=player), \
                mock.patch.object(bili_port, 'subtitle_body', side_effect=sub_body), \
                mock.patch.object(bili_port, 'playurl', return_value=play), \
                mock.patch.object(bili_port, 'download', side_effect=download), \
                mock.patch.object(asr, 'to_wav', side_effect=to_wav), \
                mock.patch.object(asr, 'transcribe', side_effect=asr_transcribe):
            return bili_service.extract(target)

    # ---- 字幕 ----

    def test_有字幕就不碰音频与转写(self):
        player = {'code': 0, 'data': {'subtitle': {'subtitles': [
            {'lan_doc': '中文', 'subtitle_url': 'https://i0.hdslb.com/a.json'}]}}}
        body = [{'from': 0, 'to': 1.5, 'content': '你好 世界'}]
        with mock.patch.object(bili_port, 'playurl',
                               side_effect=AssertionError('有字幕不该下音频')):
            payload = self._extract(player=player, sub_body=lambda url, cookie='': body)
        self.assertTrue(payload['ok'])
        self.assertEqual(payload['transcriptSource'], {'engine': 'cc', 'model': '中文'})
        self.assertEqual(payload['transcript'], '你好世界')
        self.assertEqual(payload['segmentCount'], 1)
        self.assertEqual(payload['warnings'], [])
        self.assertEqual(payload['video']['desc'], 'd' * 500)

    def test_输出去掉新增字段_shape_与旧实现一致(self):
        player = {'code': 0, 'data': {'subtitle': {'subtitles': [
            {'lan_doc': '中文', 'subtitle_url': 'https://i0.hdslb.com/a.json'}]}}}
        payload = self._extract(player=player,
                                sub_body=lambda url, cookie='': [{'from': 0, 'to': 1, 'content': 'x'}])
        self.assertEqual(set(payload), {'ok', 'video', 'transcriptSource', 'segmentCount',
                                        'truncated', 'warnings', 'transcript', 'segments'})
        self.assertEqual(set(payload['video']), {
            'bvid', 'aid', 'title', 'owner', 'ownerMid', 'durationSec', 'pubdate',
            'tname', 'desc', 'pages', 'cid', 'stat', 'url'})

    def test_第一条字幕没正文就继续找下一条(self):
        player = {'code': 0, 'data': {'subtitle': {'subtitles': [
            {'lan_doc': '中文', 'subtitle_url': 'https://i0.hdslb.com/a.json'},
            {'lan_doc': 'ai-zh', 'subtitle_url': 'https://i0.hdslb.com/b.json'}]}}}
        bodies = {'a.json': [], 'b.json': [{'from': 0, 'to': 2, 'content': '第二条'}]}

        def fake(url, cookie=''):
            return bodies[url.rsplit('/', 1)[-1]]

        payload = self._extract(player=player, sub_body=fake)
        self.assertEqual(payload['transcriptSource']['model'], 'ai-zh')
        self.assertEqual(payload['transcript'], '第二条')

    # ---- 音频 ----

    def test_没字幕走_dash_取带宽最高那条(self):
        play = {'code': 0, 'data': {'dash': {'audio': [
            {'bandwidth': 100, 'baseUrl': 'https://cdn.test/low.m4s'},
            {'bandwidth': 900, 'baseUrl': 'https://cdn.test/high.m4s'}]}}}
        download, seen = self._download()
        payload = self._extract(play=play, download=download)
        self.assertEqual(seen['url'], 'https://cdn.test/high.m4s')
        self.assertEqual(payload['transcriptSource']['engine'], 'whisper.cpp')
        self.assertEqual(payload['transcript'], '你好世界第二句')

    def test_多段_durl_按顺序拼接(self):
        play = {'code': 0, 'data': {'durl': [{'url': 'https://cdn.test/1.m4s'},
                                            {'url': 'https://cdn.test/2.m4s'}]}}
        captured = {}

        def fake_download(url, path, cookie='', timeout=None):
            data = b'A' * 2048 if url.endswith('1.m4s') else b'B' * 4096
            pathlib.Path(path).write_bytes(data)
            return len(data)

        def fake_wav(src, dst, speed, work, timeout=None):
            captured['src'] = pathlib.Path(src).read_bytes()

        payload = self._extract(play=play, download=fake_download, to_wav=fake_wav)
        self.assertEqual(captured['src'], b'A' * 2048 + b'B' * 4096)
        self.assertEqual(payload['transcript'], '你好世界第二句')

    def test_音频太小判上游失败(self):
        payload = None
        download, _ = self._download(size=100)
        with self.assertRaises(bili_service.BiliError) as ctx:
            self._extract(download=download)
        self.assertEqual(ctx.exception.code, 'BILI_UPSTREAM')
        self.assertIn('字节', ctx.exception.message)

    def test_没有可下载流(self):
        with self.assertRaises(bili_service.BiliError) as ctx:
            self._extract(play={'code': 0, 'data': {}})
        self.assertEqual(ctx.exception.code, 'BILI_UPSTREAM')
        self.assertIn('没有可下载的音频流', ctx.exception.message)

    # ---- 转写结果 ----

    def test_试看片段在_warnings_标明覆盖比例(self):
        srt = '1\n00:00:00,000 --> 00:00:12,000\n只有开头\n'
        with mock.patch.dict(os.environ, {'GUARD_BILI_ASR_SPEED': '1'}):
            payload = self._extract(srt=srt)
        self.assertEqual(payload['transcriptSource']['coverage'], 0.12)
        self.assertTrue(payload['warnings'][0].startswith('bili-audio-partial'))
        self.assertIn('12%', payload['warnings'][0])
        self.assertIn('GUARD_BILI_COOKIE', payload['warnings'][0])

    def test_配了_cookie_就不提示补_cookie(self):
        srt = '1\n00:00:00,000 --> 00:00:12,000\n只有开头\n'
        with mock.patch.dict(os.environ, {'GUARD_BILI_COOKIE': 'SESSDATA=x',
                                          'GUARD_BILI_ASR_SPEED': '1'}):
            payload = self._extract(srt=srt)
        self.assertNotIn('GUARD_BILI_COOKIE', payload['warnings'][0])

    def test_覆盖足够就不报警告(self):
        srt = '1\n00:00:00,000 --> 00:00:95,000\n基本完整\n'
        with mock.patch.dict(os.environ, {'GUARD_BILI_ASR_SPEED': '1'}):
            payload = self._extract(srt=srt)
        self.assertEqual(payload['warnings'], [])
        self.assertEqual(payload['transcriptSource']['coverage'], 0.95)

    def test_变速后时间轴乘回去(self):
        srt = '1\n00:00:00,000 --> 00:00:04,000\n快进\n'
        with mock.patch.dict(os.environ, {'GUARD_BILI_ASR_SPEED': '2'}):
            payload = self._extract(srt=srt)
        self.assertEqual(payload['segments'][0]['to'], 8.0)
        self.assertEqual(payload['transcriptSource']['speed'], 2.0)

    def test_转写超时映射成_504(self):
        with self.assertRaises(bili_service.BiliError) as ctx:
            self._extract(srt=asr.AsrError('timeout', '语音转写超时（whisper 780s 上限）'))
        self.assertEqual((ctx.exception.code, ctx.exception.status,
                          ctx.exception.retryable), ('UPSTREAM_TIMEOUT', 504, True))

    def test_转写失败不可重试(self):
        with self.assertRaises(bili_service.BiliError) as ctx:
            self._extract(srt=asr.AsrError('failed', '语音转写失败: 爆了'))
        self.assertEqual((ctx.exception.code, ctx.exception.status,
                          ctx.exception.retryable), ('BILI_TRANSCRIBE_FAILED', 500, False))

    def test_转写没有内容算失败(self):
        with self.assertRaises(bili_service.BiliError) as ctx:
            self._extract(srt='\n\n')
        self.assertEqual(ctx.exception.code, 'BILI_TRANSCRIBE_FAILED')

    def test_模型文件缺失给本机配置错误(self):
        with mock.patch.object(asr, 'MODEL', os.path.join(self.tmp, 'missing.bin')):
            with self.assertRaises(bili_service.BiliError) as ctx:
                self._extract()
        self.assertEqual((ctx.exception.code, ctx.exception.status,
                          ctx.exception.retryable), ('BILI_TRANSCRIBE_FAILED', 500, False))
        self.assertIn('GUARD_WHISPER_MODEL', ctx.exception.message)

    # ---- 目标与元数据 ----

    def test_稿件不可见给_404_并带上游文案(self):
        view = {'code': -404, 'message': '啥都木有'}
        with self.assertRaises(bili_service.BiliError) as ctx:
            self._extract(view=view)
        self.assertEqual((ctx.exception.code, ctx.exception.status,
                          ctx.exception.retryable), ('BILI_VIDEO_NOT_FOUND', 404, False))
        self.assertIn('啥都木有', ctx.exception.message)

    def test_认不出的目标给_400(self):
        with self.assertRaises(bili_service.BiliError) as ctx:
            self._extract(target='随便一句话')
        self.assertEqual((ctx.exception.code, ctx.exception.status,
                          ctx.exception.retryable), ('INVALID_TARGET', 400, False))

    def test_短链_404_算目标无效(self):
        exc = http.FetchError('http_status', 'HTTP 404', 'https://b23.tv/x')
        with mock.patch.object(bili_port, 'resolve_bvid', side_effect=exc):
            with self.assertRaises(bili_service.BiliError) as ctx:
                self._extract(target='https://b23.tv/x')
        self.assertEqual(ctx.exception.code, 'INVALID_TARGET')

    def test_短链断网算上游不可用(self):
        exc = http.FetchError('network', 'timed out', 'https://b23.tv/x')
        with mock.patch.object(bili_port, 'resolve_bvid', side_effect=exc):
            with self.assertRaises(bili_service.BiliError) as ctx:
                self._extract(target='https://b23.tv/x')
        self.assertEqual((ctx.exception.code, ctx.exception.status),
                         ('BILI_UPSTREAM', 502))

    def test_接口传输失败给_BILI_UPSTREAM(self):
        with self.assertRaises(bili_service.BiliError) as ctx:
            self._extract(view=http.FetchError('network', '断连'))
        self.assertEqual(ctx.exception.code, 'BILI_UPSTREAM')
        self.assertIn('视频信息失败', ctx.exception.message)

    def test_没有_cid_就判缺播放信息(self):
        view = {'code': 0, 'data': dict(VIEW_OK['data'], pages=[])}
        with self.assertRaises(bili_service.BiliError) as ctx:
            self._extract(view=view)
        self.assertEqual(ctx.exception.code, 'BILI_UPSTREAM')
        self.assertIn('cid', ctx.exception.message)

    def test_超长转写标_truncated_并截断(self):
        srt = '1\n00:00:00,000 --> 00:00:95,000\n' + '字' * 130000 + '\n'
        payload = self._extract(srt=srt)
        self.assertTrue(payload['truncated'])
        self.assertEqual(len(payload['transcript']), 120000)


class ShellTest(unittest.TestCase):
    def _shell(self):
        script = pathlib.Path(__file__).resolve().parents[1] / 'scripts' / 'bili' / 'bili_extract.py'
        spec = importlib.util.spec_from_file_location('bili_shell', script)
        shell = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(shell)
        return shell

    def test_位置参数传给业务层并输出一行(self):
        shell = self._shell()
        with mock.patch.object(shell, 'extract', mock.Mock(return_value={'ok': True})) as spy, \
                mock.patch('builtins.print') as printed:
            self.assertEqual(shell.main(['BV1xx411c7mD']), 0)
        self.assertEqual(spy.call_args[0], ('BV1xx411c7mD',))
        self.assertEqual(json.loads(printed.call_args[0][0]), {'ok': True})

    def test_没有参数也走业务层判目标无效(self):
        shell = self._shell()
        with mock.patch.object(shell, 'extract', mock.Mock(return_value={'ok': True})) as spy, \
                mock.patch('builtins.print'):
            shell.main([])
        self.assertEqual(spy.call_args[0], ('',))

    def test_失败信封退出_0(self):
        shell = self._shell()
        err = bili_service.BiliError('INVALID_TARGET', '认不出', 400, False)
        with mock.patch.object(shell, 'extract', side_effect=err), \
                mock.patch('builtins.print') as printed:
            self.assertEqual(shell.main(['x']), 0)
        payload = json.loads(printed.call_args[0][0])
        self.assertEqual(payload, {'ok': False, 'errorCode': 'INVALID_TARGET',
                                   'message': '认不出', 'status': 400, 'retryable': False})


if __name__ == '__main__':
    unittest.main()
