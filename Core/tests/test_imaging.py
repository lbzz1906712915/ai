"""SVG 预览位图（guard/imaging.py）：矢量图在守护侧先截成 PNG。

判据只有一件事：App 那边不该再有第二套看图逻辑。所以这里的契约是——
- 尺寸按 SVG 固有宽高比算，只由调用方给宽度，高自己推；
- 渲出来必须是真的 PNG（签名 + IHDR 里的宽高），不是"文件写了一坨字节"；
- 同一个源文件同一个宽度只渲一次（缓存键含 mtime/大小，改图自动失效）；
- 只吃 SVG，位图走 /api/v1/files/raw，别在这里转一道。
"""
import os
import pathlib
import struct
import tempfile
import unittest
from unittest import mock

from guard import config, imaging

_SVG = ('<?xml version="1.0" encoding="UTF-8"?>\n'
        '<svg xmlns="http://www.w3.org/2000/svg" width="600" height="300" viewBox="0 0 600 300">'
        '<rect x="0" y="0" width="600" height="300" fill="#f4f9fc"/>'
        '<rect x="40" y="40" width="200" height="120" rx="8" fill="#0789a1" stroke="#102638"/>'
        '<circle cx="420" cy="150" r="70" fill="#c65f27"/>'
        '<text x="300" y="260" font-size="24" text-anchor="middle">预览</text>'
        '</svg>\n')


def png_size(data):
    """从 IHDR 里读宽高；不是 PNG 就返回 None（不用 PIL，测试环境不装）。"""
    if not data.startswith(b'\x89PNG\r\n\x1a\n') or len(data) < 24:
        return None
    if data[12:16] != b'IHDR':
        return None
    return struct.unpack('>II', data[16:24])


class IntrinsicSizeTest(unittest.TestCase):
    def test_width_height_attrs(self):
        self.assertEqual(imaging.intrinsic_size('/nonexistent', _SVG), (600.0, 300.0))

    def test_px_suffix_and_title(self):
        head = ('<svg title="a" width="1020px" height="548px" '
                'xmlns="http://www.w3.org/2000/svg"><title>t</title></svg>')
        self.assertEqual(imaging.intrinsic_size('/nonexistent', head), (1020.0, 548.0))

    def test_viewbox_fallback(self):
        head = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 900"></svg>'
        self.assertEqual(imaging.intrinsic_size('/nonexistent', head), (1600.0, 900.0))

    def test_not_svg(self):
        self.assertIsNone(imaging.intrinsic_size('/nonexistent', '<html><body>x</body></html>'))


class PreviewSizeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.svg = pathlib.Path(self.tmp.name, 'demo.svg')
        self.svg.write_text(_SVG, encoding='utf-8')

    def test_keeps_aspect(self):
        self.assertEqual(imaging.preview_size(self.svg, 1200), (1200, 600))

    def test_clamps_width(self):
        width, height = imaging.preview_size(self.svg, 99999)
        self.assertEqual(width, imaging.MAX_WIDTH)
        self.assertAlmostEqual(height, imaging.MAX_WIDTH / 2, delta=2)

    def test_fallback_ratio(self):
        width, height = imaging.preview_size(pathlib.Path(self.tmp.name, 'nope.svg'), 1600)
        self.assertEqual((width, height), (1600, 900))


@unittest.skipUnless(config.CHROME_BIN, '本机没有可用的无头浏览器')
class RenderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.svg = pathlib.Path(self.tmp.name, 'demo.svg')
        self.svg.write_text(_SVG, encoding='utf-8')
        patcher = mock.patch.object(config, 'SVG_PREVIEW_DIR',
                                    str(pathlib.Path(self.tmp.name, 'preview')))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_renders_png_with_aspect(self):
        data = imaging.png_for(self.svg, 900)
        self.assertEqual(png_size(data), (900, 450))
        # 真画了东西才会这么大；空白页截出来只有几百字节
        self.assertGreater(len(data), 2000)

    def test_cache_hit_does_not_render_again(self):
        first = imaging.png_for(self.svg, 600)
        with mock.patch.object(imaging, '_render', side_effect=AssertionError('不该重渲')):
            second = imaging.png_for(self.svg, 600)
        self.assertEqual(first, second)

    def test_refresh_bypasses_cache(self):
        imaging.png_for(self.svg, 600)
        calls = []
        real = imaging._render
        with mock.patch.object(imaging, '_render', side_effect=lambda *a: calls.append(1) or real(*a)):
            imaging.png_for(self.svg, 600, refresh=True)
        self.assertEqual(len(calls), 1)

    def test_source_change_invalidates(self):
        imaging.png_for(self.svg, 600)
        self.svg.write_text(_SVG.replace('#0789a1', '#b9670b'), encoding='utf-8')
        st = self.svg.stat()
        os.utime(self.svg, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
        calls = []
        real = imaging._render
        with mock.patch.object(imaging, '_render',
                               side_effect=lambda *a: calls.append(1) or real(*a)):
            imaging.png_for(self.svg, 600)
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(list(pathlib.Path(config.SVG_PREVIEW_DIR).glob('*.png'))), 2)

    def test_rejects_non_svg(self):
        png = pathlib.Path(self.tmp.name, 'x.png')
        png.write_bytes(b'\x89PNG\r\n\x1a\n')
        with self.assertRaises(imaging.PreviewError) as ctx:
            imaging.png_for(png)
        self.assertEqual(ctx.exception.code, 'not-a-svg')

    def test_missing_file(self):
        with self.assertRaises(imaging.PreviewError) as ctx:
            imaging.png_for(pathlib.Path(self.tmp.name, 'nope.svg'))
        self.assertEqual(ctx.exception.code, 'not-found')


if __name__ == '__main__':
    unittest.main()
