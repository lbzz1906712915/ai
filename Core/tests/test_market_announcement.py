"""A股公告：清单与旧实现逐字段一致，选择/降级规则不变。

基准来自改造前的 `announcement.py` + 录好的巨潮原始响应（`~/AI/.tmp/announcement-parity.py`），
落成 `expected_announcement_600519.json`。谁改了字段名、时间格式、哪条算沪深两市，这里会红。

要盯的两个坑：
- 巨潮的搜索接口给的是**内部公司标识**（`orgId`），不是股票代码，公告接口用它查；
- 请求体里的 `stock=代码,orgId` 逗号必须编码成 `%2C`，`seDate` 的波浪号保持原样——这两处
  一旦被 `urlencode` 重新编码，服务端会当成非法参数返回空列表，而空列表看着像"没有公告"。
"""
import importlib.util
import json
import pathlib
import unittest
from unittest import mock

from guard.ports import cninfo, http
from guard.services import announcements

FIX = pathlib.Path(__file__).resolve().parent / 'fixtures' / 'market'
SCRIPT = pathlib.Path(__file__).resolve().parents[1] / 'scripts' / 'market' / 'announcement.py'


def _text(name):
    return (FIX / name).read_text(encoding='utf-8')


def _fetch(url, **kw):
    if 'topSearch/query' in url:
        return _text('cninfo_topsearch_600519.json')
    if 'hisAnnouncement/query' in url:
        return _text('cninfo_announcements_600519.json')
    raise AssertionError(f'没录过这个地址：{url}')


class _Base(unittest.TestCase):
    def _patch(self, fetch=None):
        patcher = mock.patch.object(http, 'fetch', fetch or _fetch)
        patcher.start()
        self.addCleanup(patcher.stop)
        http.reset_throttle()


class ListParityTest(_Base):
    def test_清单与旧实现逐字段一致(self):
        self._patch()
        got = announcements.list_announcements('600519', count=20, today='2026-11-15')
        want = json.loads(_text('expected_announcement_600519.json'))
        self.assertEqual(got, want)

    def test_时间按月日到分钟且不带时区(self):
        self._patch()
        row = announcements.list_announcements('600519', count=20)['announcements'][0]
        self.assertRegex(row['time'], r'^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$')

    def test_since_拼成区间且波浪号不被转义(self):
        seen = {}

        def spy(url, **kw):
            seen['body'] = kw.get('data')
            return _fetch(url, **kw)

        self._patch(spy)
        announcements.list_announcements('600519', count=5, since='2026-01-01', today='2026-11-15')
        self.assertIn('seDate=2026-01-01~2026-11-15', seen['body'])

    def test_没给_since_时区间为空(self):
        seen = {}

        def spy(url, **kw):
            if 'hisAnnouncement' in url:
                seen['body'] = kw.get('data')
            return _fetch(url, **kw)

        self._patch(spy)
        announcements.list_announcements('600519')
        self.assertIn('seDate=&', seen['body'])

    def test_沪市深市走不同_column(self):
        seen = []

        def spy(url, **kw):
            if 'hisAnnouncement' in url:
                seen.append(kw.get('data'))
            return _fetch(url, **kw)

        self._patch(spy)
        announcements.list_announcements('600519')
        announcements.list_announcements('000001')
        self.assertIn('column=sse', seen[0])
        self.assertIn('column=szse', seen[1])

    def test_count_直接进_pageSize(self):
        seen = []

        def spy(url, **kw):
            if 'hisAnnouncement' in url:
                seen.append(kw.get('data'))
            return _fetch(url, **kw)

        self._patch(spy)
        announcements.list_announcements('600519', count=7)
        self.assertIn('pageSize=7', seen[-1])

    def test_搜不到公司时明确报错而不是空清单(self):
        self._patch(lambda url, **kw: '[]')
        with self.assertRaises(cninfo.CompanyNotFound):
            announcements.list_announcements('600519')

    def test_代码不完全匹配时退回第一条(self):
        """旧口径：搜索结果里没有同代码的就用第一条，不报错。"""
        self._patch(lambda url, **kw: '[{"code":"600520","orgId":"x1","zwjc":"别家"}]'
                    if 'topSearch' in url else
                    json.dumps({'totalAnnouncement': 0, 'announcements': []}))
        got = announcements.list_announcements('600519')
        self.assertEqual(got['name'], '别家')

    def test_空回复当错误不当空清单(self):
        def boom(url, **kw):
            raise http.FetchError('empty', '空回复')

        self._patch(boom)
        with self.assertRaises(http.FetchError):
            announcements.list_announcements('600519')


class PickTest(unittest.TestCase):
    ROWS = [
        {'title': '关于分红的公告', 'adjunctUrl': 'finalpage/2026-11-03/1225.PDF'},
        {'title': '季度报告', 'adjunctUrl': 'finalpage/2026-10-31/1226.PDF'},
    ]

    def test_序号从_1_开始(self):
        self.assertEqual(announcements.pick(self.ROWS, '1')['title'], '关于分红的公告')
        self.assertEqual(announcements.pick(self.ROWS, '2')['title'], '季度报告')

    def test_越界与不匹配报同一个错(self):
        for selector in ('3', '查无此公告'):
            with self.assertRaises(announcements.AnnouncementNotFound):
                announcements.pick(self.ROWS, selector)

    def test_按标题片段和_PDF_地址都能选中(self):
        self.assertEqual(announcements.pick(self.ROWS, '季度')['title'], '季度报告')
        self.assertEqual(announcements.pick(self.ROWS, '2026-11-03')['title'], '关于分红的公告')


class ReadTest(_Base):
    def test_下载后返回正文与落盘路径(self):
        self._patch()
        written = {}

        def fake_download(url, dest):
            pathlib.Path(dest).write_bytes(b'%PDF-1.4 fake')
            written['url'] = url
            return str(dest)

        with mock.patch.object(cninfo, 'download', fake_download), \
                mock.patch.object(cninfo, 'pdf_text', lambda path: '正文内容'):
            got = announcements.read_announcement('600519', '1', out_dir=self._tmp())
        self.assertEqual(got['content'], '正文内容')
        self.assertEqual(got['title'], '贵州茅台关于召开2026年第三季度业绩说明会的公告')
        self.assertTrue(got['pdf'].endswith('.pdf'))
        self.assertEqual(written['url'], 'finalpage/2026-11-03/1225652625.PDF')

    def test_没装_pypdf_时给提示而不是报错(self):
        with mock.patch.dict('sys.modules', {'pypdf': None}):
            text = cninfo.pdf_text('/tmp/x.pdf')
        self.assertIn('pypdf', text)
        self.assertIn('/tmp/x.pdf', text)

    def _tmp(self):
        import tempfile
        folder = tempfile.mkdtemp(prefix='guard-ann-test-')
        self.addCleanup(lambda: __import__('shutil').rmtree(folder, ignore_errors=True))
        return folder


def _load_shell():
    spec = importlib.util.spec_from_file_location('announcement_shell', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ShellTest(_Base):
    def setUp(self):
        self.shell = _load_shell()

    def test_列表原样打印_json(self):
        self._patch()
        with mock.patch('builtins.print') as out:
            code = self.shell.main(['600519', '--count', '5'])
        self.assertEqual(code, 0)
        payload = json.loads(out.call_args[0][0])
        self.assertEqual(payload['code'], '600519')
        self.assertIn('announcements', payload)

    def test_没有参数时给用法并返回_1(self):
        with mock.patch('builtins.print') as out:
            code = self.shell.main([])
        self.assertEqual(code, 1)
        self.assertIn('用法', json.loads(out.call_args[0][0])['error'])

    def test_找不到公告时返回_1_且错误里没有_异常类名(self):
        self._patch()
        with mock.patch('builtins.print') as out:
            code = self.shell.main(['600519', '--read', '999'])
        self.assertEqual(code, 1)
        message = json.loads(out.call_args[0][0])['error']
        self.assertIn('未找到匹配的公告', message)
        self.assertNotIn('RuntimeError', message)

    def test_抓取失败返回_2_并带异常类型(self):
        def boom(url, **kw):
            raise http.FetchError('network', '超时')

        self._patch(boom)
        with mock.patch('builtins.print') as out:
            code = self.shell.main(['600519'])
        self.assertEqual(code, 2)
        self.assertIn('FetchError', json.loads(out.call_args[0][0])['error'])


if __name__ == '__main__':
    unittest.main()
