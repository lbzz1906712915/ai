"""dreams 模块测试：日期校验、写入/读取、清单倒序、指标解析与只读边界。"""
import pathlib
import tempfile
import unittest

from guard import dreams


class DreamsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_write_then_read(self):
        dreams.write('2026-11-20', '## 今夜无晋升\n\n本班处理 0 条会话。',
                     summary='今夜无晋升', metrics={'sessions': 0, 'merged': 0,
                                                   'health': 76, 'bogus': 1}, base=self.root)
        text = (self.root / '2026-11-20.md').read_text(encoding='utf-8')
        self.assertIn('date: 2026-11-20', text)
        self.assertIn('summary: 今夜无晋升', text)
        # 只写认识的指标键，陌生键不进 frontmatter
        self.assertIn('health: 76', text)
        self.assertNotIn('bogus', text)
        got = dreams.read('2026-11-20', base=self.root)
        self.assertEqual(got['date'], '2026-11-20')
        self.assertEqual(got['metrics']['health'], 76)
        self.assertIn('今夜无晋升', got['body'])

    def test_list_is_date_desc_and_skips_bad_names(self):
        for day in ('2026-11-19', '2026-11-20', '2026-11-18'):
            dreams.write(day, f'内容 {day}', summary=f'摘要 {day}', base=self.root)
        (self.root / 'note.md').write_text('不是报告', encoding='utf-8')
        (self.root / 'README.md').write_text('不是报告', encoding='utf-8')
        listing = dreams.list_reports(base=self.root)
        self.assertEqual([r['date'] for r in listing['items']],
                         ['2026-11-20', '2026-11-19', '2026-11-18'])
        self.assertEqual(listing['count'], 3)

    def test_summary_falls_back_to_first_body_line(self):
        dreams.write('2026-11-20', '# 标题\n\n正文第一句。', base=self.root)
        self.assertEqual(dreams.summary_of(*dreams._parse(
            (self.root / '2026-11-20.md').read_text(encoding='utf-8'))), '正文第一句。')

    def test_bad_dates_rejected(self):
        for bad in ('2026-13-01', '2026-1-1', '../2026-11-20', '2026-11-20/../x', ''):
            with self.assertRaises(ValueError):
                dreams.read(bad, base=self.root)
            with self.assertRaises(ValueError):
                dreams.write(bad, '正文', base=self.root)

    def test_missing_report_raises(self):
        with self.assertRaises(FileNotFoundError):
            dreams.read('2026-11-20', base=self.root)

    def test_write_is_atomic_leftovers_absent(self):
        dreams.write('2026-11-20', '正文', base=self.root)
        leftovers = [p.name for p in self.root.iterdir() if '.tmp-' in p.name]
        self.assertEqual(leftovers, [])


if __name__ == '__main__':
    unittest.main()
