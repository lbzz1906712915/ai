"""Word 文档（.docx）预览：把正文摊成 HTML，供手机与桌面按网页渲染。

边界：只读，不改原文件；只解析 OOXML 包里的 document.xml / styles.xml / rels，
不启动 Word、不装 LibreOffice（守护要能在一台没装 Office 的 Mac 上照样预览）。
只用标准库（zipfile / xml.etree），理由同 tables.py：为看一个文件引第三方解析器不值当。

保真度取舍：段落、标题层级、粗斜体、对齐、超链接、表格（含合并单元格的 gridSpan）、
内嵌图片（转 data URI 内联）都还原；分栏、页眉页脚、脚注、域代码、编号样式只按
「有项目符号」处理——这些要靠排版引擎才算得准，猜出来的版式比不排更误导。
"""
import base64
import html
import os
import re
import zipfile
import xml.etree.ElementTree as ET

W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
R = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
A = '{http://schemas.openxmlformats.org/drawingml/2006/main}'
V = '{urn:schemas-microsoft-com:vml}'

SUFFIXES = frozenset({'.docx', '.docm'})

# 上限：手机内存和 WebView 都吃不下整本书，超了就截断并如实置 truncated。
MAX_PACKAGE_BYTES = 48 * 1024 * 1024     # 压缩包本身
MAX_HTML_CHARS = 900_000                 # 摊开后的 HTML，只算文字：图片走下面的字节上限
MAX_TEXT_CHARS = 200_000                 # 纯文本（复制/检索用）
MAX_IMAGE_COUNT = 24
MAX_IMAGE_BYTES = 2 * 1024 * 1024        # 单张
MAX_INLINE_BYTES = 8 * 1024 * 1024       # 全部内联图片合计

IMAGE_MIME = {
    '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
    '.gif': 'image/gif', '.bmp': 'image/bmp', '.webp': 'image/webp',
    '.tif': 'image/tiff', '.tiff': 'image/tiff', '.emf': 'image/emf',
    '.wmf': 'image/wmf', '.svg': 'image/svg+xml',
}

# 一张手机照片内联成 data URI 就上百万字符，按整段 HTML 计长度会把带图的文档误判成超长；
# 图片的体积由 MAX_INLINE_BYTES 单独管，这里只量文字。
_DATA_URI = re.compile(r'data:image/[a-z0-9.+-]+;base64,[^"\']*', re.I)


def _text_chars(fragment):
    return len(fragment) - sum(len(m) for m in _DATA_URI.findall(fragment))

CSS = """
body{margin:0;padding:14px 16px 48px;font-family:"Songti SC","Noto Serif CJK SC",serif;
font-size:15px;line-height:1.75;color:#1f1f1f;word-wrap:break-word;}
h1,h2,h3,h4,h5,h6{font-family:"Heiti SC","Noto Sans CJK SC",sans-serif;line-height:1.4;
margin:1.1em 0 .5em;}
h1{font-size:20px;text-align:center;}
h2{font-size:17px;}
h3{font-size:16px;}
h4,h5,h6{font-size:15px;}
p{margin:.45em 0;}
p.center{text-align:center;}
p.right{text-align:right;}
p.title{font-size:20px;font-weight:600;text-align:center;
font-family:"Heiti SC","Noto Sans CJK SC",sans-serif;}
p.list{margin-left:1.2em;}
a{color:#0a66c2;}
table{border-collapse:collapse;width:100%;margin:.8em 0;font-size:13px;}
td,th{border:1px solid #999;padding:4px 6px;vertical-align:top;}
td p{margin:0;}
img{max-width:100%;height:auto;}
.hint{color:#888;font-size:12px;}
"""


class DocxError(Exception):
    """Word 文档读不了（不是 docx、加密、结构损坏）：文件层据此回明确错误码。"""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def _local(tag):
    return tag.rsplit('}', 1)[-1]


def _rel_targets(zf):
    """关系表：rId → (类型尾名, 目标)。图片与超链接都靠它把 id 换成真地址。"""
    try:
        raw = zf.read('word/_rels/document.xml.rels')
    except KeyError:
        return {}
    out = {}
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return {}
    for rel in root:
        rid = rel.get('Id')
        if not rid:
            continue
        out[rid] = (rel.get('Type', '').rsplit('/', 1)[-1], rel.get('Target', ''))
    return out


def _styles(zf):
    """样式表：返回 (styleId → (标题层级, 是否标题), styleId → 样式名)。

    标题层级决定 h1–h6，样式名用来认「标题」页眉和「列表」项目符号——
    Word 里 List Bullet 这类项目符号挂在样式上，段落本身没有 numPr。
    """
    try:
        raw = zf.read('word/styles.xml')
    except KeyError:
        return {}, {}
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return {}, {}
    heads = {}
    names = {}
    for style in root.findall(W + 'style'):
        sid = style.get(W + 'styleId')
        if not sid:
            continue
        name_el = style.find(W + 'name')
        name = (name_el.get(W + 'val') if name_el is not None else '') or ''
        names[sid] = name
        low = name.lower().replace(' ', '')
        level = None
        for i in range(1, 7):
            if low in (f'heading{i}', f'标题{i}'):
                level = i
                break
        title_like = low in ('title', '标题', '大标题')
        if level is None and title_like:
            level = 1
        if level is None:
            outline = style.find(W + 'pPr/' + W + 'outlineLvl')
            if outline is not None:
                try:
                    level = int(outline.get(W + 'val')) + 1
                except (TypeError, ValueError):
                    level = None
        if level is not None and 0 < level <= 6:
            heads[sid] = (level, title_like)
    return heads, names


def _run_html(run, ctx):
    """一个 run 的 HTML：文字、图片、粗斜体都在这里定；一段 run 里可能图文混排。"""
    parts = []
    for node in run:
        tag = _local(node.tag)
        if tag == 't':
            text = node.text or ''
            if text:
                ctx['plain'].append(text)
                parts.append(html.escape(text).replace('\n', '<br>'))
        elif tag == 'tab':
            ctx['plain'].append('\u3000')
            parts.append('\u3000')
        elif tag in ('br', 'cr'):
            ctx['plain'].append('\n')
            parts.append('<br>')
        elif tag == 'noBreakHyphen':
            ctx['plain'].append('-')
            parts.append('-')
        elif tag == 'drawing':
            for blip in node.iter(A + 'blip'):
                rid = blip.get(R + 'embed') or blip.get(R + 'link')
                if rid:
                    parts.append(_image_html(rid, ctx))
        elif tag == 'pict':
            for img in node.iter(V + 'imagedata'):
                rid = img.get(R + 'id')
                if rid:
                    parts.append(_image_html(rid, ctx))
    if not parts:
        return ''
    body = ''.join(parts)

    rPr = run.find(W + 'rPr')
    bold = italic = sub = sup = False
    if rPr is not None:
        b = rPr.find(W + 'b')
        if b is not None and b.get(W + 'val') in (None, '1', 'true', 'on'):
            bold = True
        i = rPr.find(W + 'i')
        if i is not None and i.get(W + 'val') in (None, '1', 'true', 'on'):
            italic = True
        va = rPr.find(W + 'vertAlign')
        value = (va.get(W + 'val') if va is not None else '') or ''
        sub = value == 'subscript'
        sup = value == 'superscript'

    if bold:
        body = f'<strong>{body}</strong>'
    if italic:
        body = f'<em>{body}</em>'
    if sub:
        body = f'<sub>{body}</sub>'
    if sup:
        body = f'<sup>{body}</sup>'
    return body


def _image_html(rid, ctx):
    """内嵌图片转 data URI：手机端拿到的是一整段自洽的 HTML，不用再回守护取附件。"""
    info = ctx['rels'].get(rid)
    if not info:
        return ''
    if ctx['images'] >= MAX_IMAGE_COUNT or ctx['image_bytes'] >= MAX_INLINE_BYTES:
        return '<span class="hint">[图片]</span>'
    target = info[1]
    if target.startswith('/'):
        member = target.lstrip('/')
    elif target.startswith('../'):
        member = target[3:]
    else:
        member = 'word/' + target
    try:
        blob = ctx['zip'].read(member)
    except KeyError:
        return ''
    if len(blob) > MAX_IMAGE_BYTES:
        return '<span class="hint">[图片过大]</span>'
    mime = IMAGE_MIME.get(os.path.splitext(member)[1].lower())
    if not mime:
        return ''
    ctx['images'] += 1
    ctx['image_bytes'] += len(blob)
    ctx['plain'].append('[图片]')
    return ('<img alt="" src="data:%s;base64,%s">'
            % (mime, base64.b64encode(blob).decode('ascii')))


def _paragraph_html(p, ctx):
    pPr = p.find(W + 'pPr')
    style_id = None
    align = ''
    bullet = False
    if pPr is not None:
        ps = pPr.find(W + 'pStyle')
        style_id = ps.get(W + 'val') if ps is not None else None
        jc = pPr.find(W + 'jc')
        value = (jc.get(W + 'val') if jc is not None else '') or ''
        if value == 'center':
            align = 'center'
        elif value in ('right', 'end'):
            align = 'right'
        bullet = pPr.find(W + 'numPr') is not None
    # 项目符号也可能挂在样式上（List Bullet / 列表段落），段落本身没有 numPr
    if not bullet and style_id:
        style_name = (ctx.get('style_names', {}).get(style_id) or '').lower().replace(' ', '')
        bullet = any(k in style_name for k in ('list', '列表', '项目符号'))

    pieces = []
    for child in p:
        tag = _local(child.tag)
        if tag == 'r':
            pieces.append(_run_html(child, ctx))
        elif tag == 'hyperlink':
            inner = ''.join(_run_html(r, ctx) for r in child.findall(W + 'r'))
            if not inner:
                continue
            rid = child.get(R + 'id')
            info = ctx['rels'].get(rid) if rid else None
            url = info[1] if info and info[0] == 'hyperlink' else ''
            pieces.append(f'<a href="{html.escape(url)}">{inner}</a>' if url else inner)
        elif tag in ('smartTag', 'ins', 'sdt', 'sdtContent'):
            for r in child.iter(W + 'r'):
                pieces.append(_run_html(r, ctx))
    body = ''.join(pieces)
    ctx['plain'].append('\n')

    if not body.strip():
        return ''
    head = ctx['heads'].get(style_id or '')
    level, title_like = head if head else (None, False)
    if level and title_like:
        return f'<p class="title">{body}</p>'
    if level:
        attr = f' class="{align}"' if align else ''
        return f'<h{level}{attr}>{body}</h{level}>'
    classes = []
    if bullet:
        classes.append('list')
        body = '· ' + body
    if align:
        classes.append(align)
    attr = f' class="{" ".join(classes)}"' if classes else ''
    return f'<p{attr}>{body}</p>'


def _table_html(tbl, ctx):
    rows = []
    for tr in tbl.findall(W + 'tr'):
        cells = []
        for tc in tr.findall(W + 'tc'):
            tcPr = tc.find(W + 'tcPr')
            colspan = 1
            skip = False
            if tcPr is not None:
                gs = tcPr.find(W + 'gridSpan')
                if gs is not None:
                    try:
                        colspan = max(1, int(gs.get(W + 'val')))
                    except (TypeError, ValueError):
                        colspan = 1
                vm = tcPr.find(W + 'vMerge')
                # 纵向合并的后续格在 HTML 里不再出格：内容已经在起始格里
                if vm is not None and (vm.get(W + 'val') in (None, 'continue')):
                    skip = True
            if skip:
                continue
            inner = []
            for child in tc:
                if child.tag == W + 'p':
                    inner.append(_paragraph_html(child, ctx))
                elif child.tag == W + 'tbl':
                    inner.append(_table_html(child, ctx))
            cells.append('<td%s>%s</td>'
                         % (f' colspan="{colspan}"' if colspan > 1 else '', ''.join(inner)))
        if cells:
            rows.append('<tr>' + ''.join(cells) + '</tr>')
    if not rows:
        return ''
    ctx['tables'] += 1
    return '<table>' + ''.join(rows) + '</table>'


def read(target):
    """把一份 .docx 摊成 {'html','text','paragraphs','tables','images','truncated'}。"""
    try:
        size = os.path.getsize(target)
    except OSError as exc:
        raise DocxError('read-failed', f'读取失败：{exc.strerror or exc}') from exc
    if size > MAX_PACKAGE_BYTES:
        raise DocxError('too-large', f'Word 文档超过 {MAX_PACKAGE_BYTES // (1024 * 1024)} MB，暂不支持预览')

    try:
        with zipfile.ZipFile(target) as zf:
            names = set(zf.namelist())
            if 'word/document.xml' not in names:
                # 加密的 docx 也是一个 zip，但没有明文 document.xml
                raise DocxError('not-docx', '这个文件不是 Word 文档，或已被加密（无法读取正文）')
            try:
                raw = zf.read('word/document.xml')
            except (KeyError, zipfile.BadZipFile) as exc:
                raise DocxError('bad-docx', 'Word 文档结构损坏，读不出正文') from exc
            try:
                root = ET.fromstring(raw)
            except ET.ParseError as exc:
                raise DocxError('bad-docx', 'Word 文档正文解析失败') from exc

            heads, names = _styles(zf)
            ctx = {
                'zip': zf,
                'rels': _rel_targets(zf),
                'heads': heads,
                'style_names': names,
                'plain': [],
                'images': 0,
                'image_bytes': 0,
                'tables': 0,
                'paragraphs': 0,
                'truncated': False,
            }
            body = root.find(W + 'body')
            blocks = []
            length = 0
            if body is not None:
                for child in body:
                    tag = _local(child.tag)
                    piece = ''
                    if tag == 'p':
                        ctx['paragraphs'] += 1
                        piece = _paragraph_html(child, ctx)
                    elif tag == 'tbl':
                        piece = _table_html(child, ctx)
                    elif tag in ('sdt', 'sdtContent'):
                        for inner in child.iter():
                            if inner.tag == W + 'p':
                                ctx['paragraphs'] += 1
                                piece += _paragraph_html(inner, ctx)
                    blocks.append(piece)
                    length += _text_chars(piece)
                    if length > MAX_HTML_CHARS:
                        ctx['truncated'] = True
                        break
    except zipfile.BadZipFile as exc:
        raise DocxError('not-docx', '这个文件不是 Word 文档（压缩包已损坏，或其实是 .doc）') from exc

    content = ''.join(blocks)
    # 单个块自己就超长（整本大表格）时上面拦不住，这里按块截到上限内
    if _text_chars(content) > MAX_HTML_CHARS:
        kept, used = [], 0
        for piece in blocks:
            used += _text_chars(piece)
            if kept and used > MAX_HTML_CHARS:
                break
            kept.append(piece)
        blocks = kept
        content = ''.join(blocks)
        ctx['truncated'] = True
    text = ''.join(ctx['plain'])
    if len(text) > MAX_TEXT_CHARS:
        text = text[:MAX_TEXT_CHARS]

    return {
        'html': ('<!DOCTYPE html><html><head><meta charset="utf-8">'
                 '<meta name="viewport" content="width=device-width,initial-scale=1">'
                 f'<style>{CSS}</style></head><body>{content}'
                 + ('<p class="hint">文档过长，仅显示前面一部分，完整内容请在电脑上打开。</p>'
                    if ctx['truncated'] else '')
                 + '</body></html>'),
        'text': text,
        'paragraphs': ctx['paragraphs'],
        'tables': ctx['tables'],
        'images': ctx['images'],
        'truncated': ctx['truncated'],
    }
