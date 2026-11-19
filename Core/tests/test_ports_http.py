"""出站 HTTP 端口的测试：全程脱网，靠替换 `_open` 与假时钟。

这一层是"唯一实现"，它错了所有抓取就一起错，所以超时/重试/编码/限流都得有用例盯着。
"""
import json
import os
import tempfile
import unittest
import urllib.error
from unittest import mock

from guard.ports import http


class _Resp:
    def __init__(self, raw, final=None):
        self.raw = raw
        self.final = final

    def read(self, size=-1):
        if size is None or size < 0:
            data, self.raw = self.raw, b''
            return data
        chunk, self.raw = self.raw[:size], self.raw[size:]
        return chunk

    def geturl(self):
        return self.final

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _Clock:
    """假时钟：sleep 只推进时间，不真的等。"""

    def __init__(self):
        self.now = 1000.0
        self.slept = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


class FetchTest(unittest.TestCase):
    def setUp(self):
        http.reset_throttle()
        self.clock = _Clock()
        patcher = mock.patch.multiple(http, _clock=self.clock, _sleep=self.clock.sleep)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _patch(self, *results):
        """按顺序返回结果：bytes/文本即响应体，异常则抛出。"""
        calls = []

        def fake_open(req, timeout):
            calls.append({'url': req.full_url, 'timeout': timeout, 'headers': dict(req.headers),
                          'data': req.data})
            item = results[min(len(calls) - 1, len(results) - 1)]
            if isinstance(item, Exception):
                raise item
            return _Resp(item)

        patcher = mock.patch.object(http, '_open', fake_open)
        patcher.start()
        self.addCleanup(patcher.stop)
        return calls

    def test_utf8_原样返回(self):
        self._patch('{"ok": true}'.encode())
        self.assertEqual(http.fetch('https://example.test/x', min_interval=0), '{"ok": true}')

    def test_gbk_自动降级(self):
        self._patch('贵州茅台'.encode('gbk'))
        self.assertEqual(http.fetch('https://example.test/x', min_interval=0), '贵州茅台')

    def test_带referer与桌面UA(self):
        calls = self._patch(b'ok')
        http.fetch('https://example.test/x', referer='https://quote.eastmoney.com/', min_interval=0)
        headers = {k.lower(): v for k, v in calls[0]['headers'].items()}
        self.assertEqual(headers['referer'], 'https://quote.eastmoney.com/')
        self.assertIn('Mozilla/5.0', headers['user-agent'])

    def test_post表单编码(self):
        calls = self._patch(b'ok')
        http.fetch('https://example.test/x', data={'a': 1, 'b': '中文'}, min_interval=0)
        self.assertEqual(calls[0]['data'], 'a=1&b=%E4%B8%AD%E6%96%87'.encode())
        headers = {k.lower(): v for k, v in calls[0]['headers'].items()}
        self.assertEqual(headers['content-type'], 'application/x-www-form-urlencoded')

    def test_空回复当成错误(self):
        self._patch(b'   ')
        with self.assertRaises(http.FetchError) as ctx:
            http.fetch('https://example.test/x', min_interval=0)
        self.assertEqual(ctx.exception.code, 'empty')

    def test_4xx不重试(self):
        err = urllib.error.HTTPError('https://example.test/x', 404, 'Not Found', {}, None)
        calls = self._patch(err)
        with self.assertRaises(http.FetchError) as ctx:
            http.fetch('https://example.test/x', min_interval=0)
        self.assertEqual(ctx.exception.code, 'http_status')
        self.assertEqual(len(calls), 1, '4xx 重试改不了结果，只会拖慢降级')

    def test_5xx重试一次后成功(self):
        err = urllib.error.HTTPError('https://example.test/x', 502, 'Bad Gateway', {}, None)
        calls = self._patch(err, b'ok')
        self.assertEqual(http.fetch('https://example.test/x', min_interval=0), 'ok')
        self.assertEqual(len(calls), 2)

    def test_网络错误重试后仍失败则报network(self):
        err = urllib.error.URLError('timed out')
        calls = self._patch(err, err)
        with self.assertRaises(http.FetchError) as ctx:
            http.fetch('https://example.test/x', min_interval=0)
        self.assertEqual(ctx.exception.code, 'network')
        self.assertEqual(len(calls), 2)

    def test_全局限流按最小间隔排队(self):
        self._patch(b'a', b'b')
        http.fetch('https://example.test/1', min_interval=1.2)
        http.fetch('https://example.test/2', min_interval=1.2)
        self.assertEqual(self.clock.slept, [1.2])

    def test_限流可关闭(self):
        self._patch(b'a', b'b')
        http.fetch('https://example.test/1', min_interval=0)
        http.fetch('https://example.test/2', min_interval=0)
        self.assertEqual(self.clock.slept, [])

    def test_json_解析失败报bad_payload(self):
        self._patch(b'<html>502</html>')
        with self.assertRaises(http.FetchError) as ctx:
            http.fetch_json('https://example.test/x', min_interval=0)
        self.assertEqual(ctx.exception.code, 'bad_payload')

    def test_json_正常解析(self):
        self._patch(json.dumps({'data': {'f43': 1}}).encode())
        got = http.fetch_json('https://example.test/x', min_interval=0)
        self.assertEqual(got['data']['f43'], 1)

    def test_jsonp_剥壳(self):
        self._patch(b'var _=([{"day":"2026-11-14","close":"10.1"}]);')
        got = http.fetch_jsonp('https://example.test/x', min_interval=0)
        self.assertEqual(got[0]['close'], '10.1')

    def test_jsonp_没壳报错(self):
        self._patch(b'{"day":"x"}')
        with self.assertRaises(http.FetchError) as ctx:
            http.fetch_jsonp('https://example.test/x', min_interval=0)
        self.assertEqual(ctx.exception.code, 'bad_payload')


class FinalUrlTest(unittest.TestCase):
    def setUp(self):
        http.reset_throttle()
        self.tmp = tempfile.mkdtemp()

    def _patch(self, *results):
        calls = []

        def fake_open(req, timeout):
            calls.append(req.full_url)
            item = results[min(len(calls) - 1, len(results) - 1)]
            if isinstance(item, Exception):
                raise item
            return item

        patcher = mock.patch.object(http, '_open', fake_open)
        patcher.start()
        self.addCleanup(patcher.stop)
        return calls

    def test_跟随跳转取最终地址(self):
        self._patch(_Resp(b'<html>', final='https://www.bilibili.com/video/BV1xx411c7mD'))
        got = http.final_url('https://b23.tv/abc', min_interval=0)
        self.assertEqual(got, 'https://www.bilibili.com/video/BV1xx411c7mD')

    def test_下载流式落盘且不留_part(self):
        payload = b'x' * 600_000          # 跨多个 256 KB chunk
        self._patch(_Resp(payload))
        path = os.path.join(self.tmp, 'audio.m4s')
        self.assertEqual(http.download('https://cdn.test/a.m4s', path, min_interval=0),
                         len(payload))
        with open(path, 'rb') as fh:
            self.assertEqual(fh.read(), payload)
        self.assertEqual(sorted(os.listdir(self.tmp)), ['audio.m4s'])

    def test_空响应不落半截文件(self):
        self._patch(_Resp(b''))
        path = os.path.join(self.tmp, 'audio.m4s')
        with self.assertRaises(http.FetchError) as ctx:
            http.download('https://cdn.test/a.m4s', path, min_interval=0)
        self.assertEqual(ctx.exception.code, 'empty')
        self.assertEqual(os.listdir(self.tmp), [])

    def test_网络错误重试一次后报错且清掉_part(self):
        err = urllib.error.URLError('timed out')
        calls = self._patch(err, err)
        path = os.path.join(self.tmp, 'audio.m4s')
        with self.assertRaises(http.FetchError) as ctx:
            http.download('https://cdn.test/a.m4s', path, min_interval=0)
        self.assertEqual(ctx.exception.code, 'network')
        self.assertEqual(len(calls), 2)
        self.assertEqual(os.listdir(self.tmp), [])


if __name__ == '__main__':
    unittest.main()
