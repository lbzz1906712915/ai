"""Word 文档预览测试：docx 摊成 HTML（标题、粗体、表格跨列、内嵌图片、加密包）——全部离线。"""
import base64
import pathlib
import shutil
import tempfile
import unittest
import zipfile

from guard import docx, files

# 1×1 透明 PNG：只用来验证图片会内联成 data URI，不关心画面
TINY_PNG = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII='
)

NAMESPACES = (
    'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    ' xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
)


def write_docx(path, body, styles='', rels=''):
    """手工拼一个最小 docx：document.xml + styles.xml + rels（同 tables 测试的写法）。"""
    with zipfile.ZipFile(path, 'w') as pack:
        pack.writestr('word/document.xml',
                      f'<w:document {NAMESPACES}><w:body>{body}</w:body></w:document>')
        if styles:
            pack.writestr('word/styles.xml', f'<w:styles {NAMESPACES}>{styles}</w:styles>')
        if rels:
            pack.writestr('word/_rels/document.xml.rels', (
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                f'{rels}</Relationships>'
            ))


BODY = '''
<w:p><w:pPr><w:pStyle w:val="2"/></w:pPr><w:r><w:t>二、采购明细</w:t></w:r></w:p>
<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>加粗</w:t></w:r><w:r><w:t>与正文</w:t></w:r></w:p>
<w:p><w:pPr><w:jc w:val="center"/></w:pPr><w:r><w:t>居中一行</w:t></w:r></w:p>
<w:p><w:r><w:drawing><a:blip r:embed="rId9"/></w:drawing></w:r></w:p>
<w:tbl>
  <w:tr><w:tc><w:tcPr><w:gridSpan w:val="2"/></w:tcPr>
    <w:p><w:r><w:t>跨两列</w:t></w:r></w:p></w:tc></w:tr>
  <w:tr><w:tc><w:p><w:r><w:t>甲</w:t></w:r></w:p></w:tc>
    <w:tc><w:p><w:r><w:t>乙</w:t></w:r></w:p></w:tc></w:tr>
</w:tbl>
'''

STYLES = '<w:style w:type="paragraph" w:styleId="2"><w:name w:val="heading 2"/></w:style>'
RELS = ('<Relationship Id="rId9" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
        'relationships/image" Target="media/image1.png"/>')


class DocxPreviewTest(unittest.TestCase):
    def setUp(self):
        self.root = pathlib.Path(tempfile.mkdtemp(prefix='guard-docx-test-'))
        self.path = self.root / 'sample.docx'
        write_docx(self.path, BODY, styles=STYLES, rels=RELS)
        with zipfile.ZipFile(self.path, 'a') as pack:
            pack.writestr('word/media/image1.png', TINY_PNG)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_html_structure(self):
        data = docx.read(self.path)
        self.assertIn('<h2>二、采购明细</h2>', data['html'])
        self.assertIn('<strong>加粗</strong>', data['html'])
        self.assertIn('<p class="center">居中一行</p>', data['html'])
        self.assertIn('colspan="2"', data['html'])
        self.assertIn('data:image/png;base64,', data['html'])
        self.assertTrue(data['html'].startswith('<!DOCTYPE html>'))

    def test_plain_text_and_counts(self):
        data = docx.read(self.path)
        self.assertIn('采购明细', data['text'])
        self.assertIn('甲', data['text'])
        self.assertEqual(data['tables'], 1)
        self.assertEqual(data['images'], 1)
        self.assertFalse(data['truncated'])

    def test_missing_document_xml_is_rejected(self):
        bad = self.root / 'fake.docx'
        with zipfile.ZipFile(bad, 'w') as pack:
            pack.writestr('random.txt', 'not a docx')
        with self.assertRaises(docx.DocxError) as ctx:
            docx.read(bad)
        self.assertEqual(ctx.exception.code, 'not-docx')

    def test_not_a_zip_is_rejected(self):
        bad = self.root / 'plain.docx'
        bad.write_bytes(b'legacy .doc binary')
        with self.assertRaises(docx.DocxError) as ctx:
            docx.read(bad)
        self.assertEqual(ctx.exception.code, 'not-docx')

    def test_files_layer_returns_docx_kind(self):
        data = files.read_file(str(self.path))
        self.assertTrue(data['ok'])
        self.assertEqual(data['kind'], 'docx')
        self.assertIn('<h2>', data['html'])
        self.assertEqual(data['name'], 'sample.docx')

    def test_files_layer_reports_broken_docx(self):
        bad = self.root / 'broken.docx'
        bad.write_bytes(b'PK not really a zip')
        data = files.read_file(str(bad))
        self.assertFalse(data['ok'])
        self.assertEqual(data['error'], 'not-docx')

    def test_photos_do_not_count_as_text(self):
        """带图文档不该被误判超长：图片按字节上限管，文字长度只量文字。"""
        pictured = self.root / 'photos.docx'
        paragraphs = ''.join(
            f'<w:p><w:r><w:drawing><a:blip r:embed="rId{i}"/></w:drawing></w:r></w:p>'
            for i in range(4)
        )
        rels = ''.join(
            f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/'
            f'2006/relationships/image" Target="media/p{i}.jpg"/>'
            for i in range(4)
        )
        write_docx(pictured, paragraphs, rels=rels)
        with zipfile.ZipFile(pictured, 'a') as pack:
            for i in range(4):
                pack.writestr(f'word/media/p{i}.jpg', b'\xff\xd8\xff\xe0' + b'0' * (300 * 1024))
        data = docx.read(pictured)
        self.assertFalse(data['truncated'])
        self.assertEqual(data['images'], 4)
        self.assertEqual(data['html'].count('<img'), 4)

    def test_long_text_is_truncated(self):
        long_doc = self.root / 'long.docx'
        body = ''.join(f'<w:p><w:r><w:t>{"字" * 400}</w:t></w:r></w:p>' for _ in range(2600))
        write_docx(long_doc, body)
        data = docx.read(long_doc)
        self.assertTrue(data['truncated'])
        self.assertIn('文档过长', data['html'])


if __name__ == '__main__':
    unittest.main()
