"""图表落盘（guard/diagrams.py）：产物必须是一张静态 SVG 图片。

2026-11-20 口径：交付物是**一张图**，不是带工具栏的查看器 HTML。archify 的 HTML
只落在隐藏的 `.src/` 里当渲染源与交付回执，对外只给 `<id>.svg`；浏览器原生看图、
手势放大，没有按钮、没有外壳。

这里钉死四条契约：render 之后根目录只有一张 SVG；SVG 没有脚本与查看器控件；
SVG 有自己的固有宽高并铺满视口居中；清单只列图片。任何回退到 HTML 外壳的
改动都会让这些测试失败。
"""
import pathlib
import tempfile
import unittest
from unittest import mock

from guard import config, diagrams

_HTML = ('<!DOCTYPE html><html><head><meta charset="utf-8">'
         '<meta name="viewport" content="width=device-width, initial-scale=1">'
         '<title>t</title><body><div id="btn-export">导出</div><svg></svg></body></html>')

# archify 导出口径：根上有 px 尺寸与 data-animation，节点带入场动画标记
_SVG = ('<?xml version="1.0" encoding="UTF-8"?>\n'
        '<svg viewBox="0 0 1130 518" role="img" data-animation="trace" '
        'style="--flow-cycle: 4.240s; width: 1130px; height: 518px; min-width: 0px;" '
        'width="1130" height="518" xmlns="http://www.w3.org/2000/svg" data-theme="light">'
        '<rect x="0" y="0" width="1130" height="518" fill="#f4f5f7"/>'
        '<g data-animate="node"><text>图</text></g></svg>')


class RenderProducesSvgTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = pathlib.Path(self._tmp.name)
        self.out_dir = self.base / 'diagrams'
        self.out_dir.mkdir()
        self.tmp_dir = self.base / '.tmp'
        self.tmp_dir.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def _render(self, slug='plain'):
        """假渲染器写 HTML、假导出器写 SVG，只验落盘形状与收尾处理。"""

        def fake_run(cmd, **kwargs):
            if 'finalize' in cmd:
                pathlib.Path(cmd[5]).write_text(_HTML, encoding='utf-8')
            else:
                pathlib.Path(cmd[3]).write_text(_SVG, encoding='utf-8')
            return mock.Mock(returncode=0, stdout='{}', stderr='')

        with mock.patch.object(diagrams, 'root', return_value=self.out_dir), \
             mock.patch.object(config, 'AI_ROOT', str(self.base)), \
             mock.patch.object(diagrams.subprocess, 'run', side_effect=fake_run):
            return diagrams.render('architecture', {'nodes': [], 'edges': []}, slug=slug)

    def test_root_has_only_one_svg(self):
        out = self._render()
        target = pathlib.Path(out['path'])
        self.assertEqual(target.suffix, '.svg')
        self.assertEqual(out['id'], 'plain')
        self.assertEqual(out['url'], '/api/v1/diagram/open?id=plain')
        files = sorted(p.name for p in self.out_dir.iterdir() if p.is_file())
        self.assertEqual(files, ['plain.svg'])
        self.assertTrue((self.out_dir / diagrams.SRC_DIRNAME).is_dir())

    def test_archify_html_kept_as_source_only(self):
        self._render()
        src = self.out_dir / diagrams.SRC_DIRNAME / 'plain.html'
        self.assertTrue(src.is_file())
        self.assertEqual(src.read_text(encoding='utf-8'), _HTML)
        # 渲染源不进清单：清单只看根目录
        with mock.patch.object(diagrams, 'root', return_value=self.out_dir):
            self.assertEqual([it['id'] for it in diagrams.items()], ['plain'])

    def test_svg_is_static_and_fits_screen(self):
        target = pathlib.Path(self._render()['path'])
        text = target.read_text(encoding='utf-8')
        self.assertIn('width="1130"', text)
        self.assertIn('height="518"', text)
        self.assertIn('width: 100%; height: 100%', text)
        self.assertNotIn('width: 1130px', text)
        self.assertNotIn('data-animation', text)
        self.assertNotIn('data-animate', text)

    def test_svg_has_no_script_or_viewer_controls(self):
        text = pathlib.Path(self._render()['path']).read_text(encoding='utf-8')
        for bad in ('<script', 'btn-export', 'export-menu', 'user-scalable=no',
                    'guard-viewer-chrome-fix'):
            self.assertNotIn(bad, text)

    def test_no_injection_hooks_left(self):
        for name in ('_fix_chrome', '_CHROME_FIX', '_VIEWPORT', '_sync_delivery'):
            self.assertFalse(hasattr(diagrams, name), f'{name} 应随后壳方案一起删掉')

    def test_rejects_unknown_type_before_render(self):
        with self.assertRaises(diagrams.RenderError) as ctx:
            diagrams.render('not-a-type', {'nodes': [], 'edges': []})
        self.assertEqual(ctx.exception.code, 'DRAW_UNSUPPORTED_TYPE')


class LibraryShapesTest(unittest.TestCase):
    def test_view_suffixes_and_content_types(self):
        self.assertEqual(diagrams.content_type(pathlib.Path('a.svg')), 'image/svg+xml')
        self.assertEqual(diagrams.content_type(pathlib.Path('a.png')), 'image/png')
        self.assertEqual(diagrams.content_type(pathlib.Path('a.txt')),
                         'application/octet-stream')

    def test_file_for_accepts_svg_id_and_rejects_escapes(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp).resolve()
            (base / 'x.svg').write_text('<svg/>', encoding='utf-8')
            with mock.patch.object(diagrams, 'root', return_value=base):
                self.assertEqual(diagrams.file_for('x'), base / 'x.svg')
                self.assertEqual(diagrams.file_for('x.svg'), base / 'x.svg')
                self.assertIsNone(diagrams.file_for('../x'))
                self.assertIsNone(diagrams.file_for('nope'))


class StoredArtifactsTest(unittest.TestCase):
    def test_existing_library_is_images_only(self):
        """存量库只许有图片：不许再躺着 HTML 查看器或靠外壳注入的产物。"""
        base = pathlib.Path(config.DIAGRAM_ROOT)
        if not base.is_dir():
            self.skipTest('没有图表目录')
        stray = [p.name for p in base.iterdir()
                 if p.is_file() and p.suffix.lower() not in ('.svg', '.png', '.jpg',
                                                             '.jpeg', '.webp', '.gif')]
        self.assertEqual(stray, [], f'这些文件不该出现在图表根目录：{stray}')

        for p in base.glob('*.svg'):
            text = p.read_text(encoding='utf-8', errors='replace')
            for bad in ('<script', 'btn-export', 'user-scalable=no',
                        'guard-viewer-chrome-fix'):
                self.assertNotIn(bad, text, f'{p.name} 还带着查看器外壳：{bad}')


if __name__ == '__main__':
    unittest.main()
