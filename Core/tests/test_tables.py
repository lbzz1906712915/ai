"""表格解析测试：CSV/TSV/XLSX 摊成表头+行、编码兜底、行列截断（全部离线，临时目录）。"""
import pathlib
import tempfile
import unittest
import zipfile

from guard import files, tables


def write_xlsx(path, rows, sheet_name='数据'):
    """手工拼一个最小 xlsx：workbook + rels + sharedStrings + 一张工作表。

    rows 里的字符串走 sharedStrings（t="s"），数字走裸 v（Excel 的真实写法），
    这样解析器的两条取值路径都能测到。
    """
    shared = []
    sheet_rows = []
    for r, row in enumerate(rows, start=1):
        cells = []
        for c, value in enumerate(row):
            ref = '%s%d' % (chr(ord('A') + c), r)
            if isinstance(value, (int, float)):
                cells.append('<c r="%s"><v>%s</v></c>' % (ref, value))
            else:
                shared.append(str(value))
                cells.append('<c r="%s" t="s"><v>%d</v></c>' % (ref, len(shared) - 1))
        sheet_rows.append('<row r="%d">%s</row>' % (r, ''.join(cells)))

    with zipfile.ZipFile(path, 'w') as pack:
        pack.writestr('xl/workbook.xml', (
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
            ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="%s" sheetId="1" r:id="rId1"/></sheets></workbook>'
        ) % sheet_name)
        pack.writestr('xl/_rels/workbook.xml.rels', (
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
            'relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>'
        ))
        pack.writestr('xl/sharedStrings.xml', (
            '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">%s</sst>'
        ) % ''.join('<si><t>%s</t></si>' % text for text in shared))
        pack.writestr('xl/worksheets/sheet1.xml', (
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<sheetData>%s</sheetData></worksheet>'
        ) % ''.join(sheet_rows))


class CsvTest(unittest.TestCase):
    def setUp(self):
        self.root = pathlib.Path(tempfile.mkdtemp(prefix='guard-tables-'))

    def tearDown(self):
        import shutil
        shutil.rmtree(self.root, ignore_errors=True)

    def test_csv_header_and_rows(self):
        path = self.root / 'a.csv'
        path.write_text('名称,数量\n苹果,3\n香蕉,5\n', encoding='utf-8')
        data = files.read_file(str(path))
        self.assertTrue(data['ok'])
        self.assertEqual(data['kind'], 'table')
        self.assertEqual(data['header'], ['名称', '数量'])
        self.assertEqual(data['rows'], [['苹果', '3'], ['香蕉', '5']])
        self.assertFalse(data['truncated'])
        self.assertEqual(data['totalRows'], 3)

    def test_gbk_csv_is_decoded(self):
        path = self.root / 'gbk.csv'
        path.write_bytes('城市,人口\n北京,2189\n'.encode('gb18030'))
        data = files.read_file(str(path))
        self.assertEqual(data['header'], ['城市', '人口'])
        self.assertEqual(data['rows'], [['北京', '2189']])

    def test_tsv_delimiter(self):
        path = self.root / 'a.tsv'
        path.write_text('a\tb\n1\t2\n', encoding='utf-8')
        self.assertEqual(files.read_file(str(path))['header'], ['a', 'b'])

    def test_csv_saved_with_tabs_is_sniffed(self):
        # 用户把制表符分隔的内容存成 .csv 很常见：首行实测胜过后缀
        path = self.root / 'tab.csv'
        path.write_text('x\ty\n1\t2\n', encoding='utf-8')
        self.assertEqual(files.read_file(str(path))['header'], ['x', 'y'])

    def test_bom_stripped(self):
        path = self.root / 'bom.csv'
        path.write_bytes('\ufeff列一,列二\n1,2\n'.encode('utf-8'))
        self.assertEqual(files.read_file(str(path))['header'], ['列一', '列二'])

    def test_rows_truncated(self):
        path = self.root / 'big.csv'
        total = tables.MAX_ROWS + 5
        lines = ['h'] + ['%d' % i for i in range(total)]
        path.write_text('\n'.join(lines), encoding='utf-8')
        data = files.read_file(str(path))
        self.assertTrue(data['truncated'])
        self.assertEqual(len(data['rows']), tables.MAX_ROWS)
        # 只裁前 300 行，但总行数要数准：不截断时 totalRows 就是真实总行数
        self.assertEqual(data['totalRows'], total + 1)
        self.assertEqual(data['droppedRows'], 5)

    def test_huge_csv_cut_by_bytes_is_honest(self):
        # 超过字节上限的文件只读前一段：不能把半行当数据，也不能报一个假的总行数
        path = self.root / 'huge.csv'
        line = 'a' * 200 + ',b\n'
        path.write_text('h1,h2\n' + line * ((tables.MAX_SHEET_BYTES // len(line)) + 50),
                        encoding='utf-8')
        data = files.read_file(str(path))
        self.assertTrue(data['truncated'])
        self.assertIsNone(data['totalRows'], '文件被截断时总行数数不准，宁可不报')
        self.assertTrue(any(row and set(row[0]) == {'a'} for row in data['rows']),
                        '读到的每一行都应是完整行，不能出现截断产生的半行')

    def test_columns_truncated(self):
        path = self.root / 'wide.csv'
        path.write_text(','.join('c%d' % i for i in range(tables.MAX_COLS + 3)), encoding='utf-8')
        data = files.read_file(str(path))
        self.assertTrue(data['truncated'])
        self.assertEqual(len(data['header']), tables.MAX_COLS)
        self.assertEqual(data['droppedCols'], 3)


class XlsxTest(unittest.TestCase):
    def setUp(self):
        self.root = pathlib.Path(tempfile.mkdtemp(prefix='guard-xlsx-'))

    def tearDown(self):
        import shutil
        shutil.rmtree(self.root, ignore_errors=True)

    def test_xlsx_header_and_rows(self):
        path = self.root / 'book.xlsx'
        write_xlsx(path, [['名称', '数量'], ['苹果', 3], ['香蕉', 5]])
        data = files.read_file(str(path))
        self.assertTrue(data['ok'])
        self.assertEqual(data['kind'], 'table')
        self.assertEqual(data['header'], ['名称', '数量'])
        self.assertEqual(data['rows'], [['苹果', '3'], ['香蕉', '5']])
        self.assertEqual(data['sheets'], ['数据'])
        self.assertEqual(data['sheet'], '数据')
        self.assertFalse(data['truncated'])

    def test_corrupt_xlsx_reports_reason(self):
        path = self.root / 'broken.xlsx'
        path.write_bytes(b'not a zip at all')
        data = files.read_file(str(path))
        self.assertFalse(data['ok'])
        self.assertEqual(data['error'], 'not-a-workbook')
        self.assertTrue(data['message'])

    def test_missing_sheet_reports_reason(self):
        path = self.root / 'book.xlsx'
        write_xlsx(path, [['a'], ['1']])
        data = files.read_file(str(path), sheet='不存在')
        self.assertFalse(data['ok'])
        self.assertEqual(data['error'], 'no-such-sheet')


if __name__ == '__main__':
    unittest.main()
