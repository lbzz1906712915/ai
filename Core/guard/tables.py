"""表格文件解析：CSV / TSV / XLSX → 表头 + 行，供手机阅读页按真表格渲染。

边界：只读，不改文件；只用标准库（csv / zipfile / xml.etree），不引第三方依赖
（守护的 venv 里没有 openpyxl/pandas，装一个只为了看表格不值当）。
端上不解析表格：解析全在 Mac 侧，端上只拿到 header/rows 去画。

XLSX 只读第一张工作表（或调用方指定的那张），读出的是单元格**存储值**：
日期是 Excel 的序列号、百分比是小数——不做格式还原，那需要读 styles.xml 里的
numFmt，容易猜错。要精确格式请在电脑上打开。
"""
import csv
import io
import os
import time
import xml.etree.ElementTree as ET
import zipfile

# 行列上限：手机屏幕上再多也看不完，反而把守护内存和端上布局撑爆。
# 超出的行/列如实置 truncated，页面自己写"仅显示前 N 行"。
MAX_ROWS = 300
MAX_COLS = 40
# 文本表格（CSV/TSV）最多读这么多字节再解析：够 300 行宽表用，超大文件不占满内存。
# xlsx 按解压后体积判断，上限取它的 8 倍（工作表 XML 比裸文本啰嗦得多）。
MAX_SHEET_BYTES = 1_500_000

SUFFIXES = frozenset({'.csv', '.tsv', '.xlsx'})


class TableError(Exception):
    """表格读不了（不是表格、加密、结构损坏）：文件层据此回明确错误码。"""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def _local(tag):
    """XML 标签去命名空间：xlsx 里每份 XML 都带同一套前缀，比较时只关心本地名。"""
    return tag.rsplit('}', 1)[-1]


def _decode(raw):
    """哪国人做的表都可能遇到：UTF-8（含 BOM）优先，GB18030 兜底（Windows 上的老中文表）。"""
    for encoding in ('utf-8-sig', 'gb18030'):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode('utf-8', errors='replace')


def _clip(text):
    # 单元格里偶尔塞着整段文章：截断并留省略号，表格不该被一个格子撑成一列长条
    text = text.strip()
    return text if len(text) <= 400 else text[:400] + '…'


def _trim(row):
    """去掉行尾的空格：CSV 常见尾部一串分隔符，否则表格右边会多出一片空格子。"""
    last = len(row)
    while last and not str(row[last - 1]).strip():
        last -= 1
    return [str(cell) for cell in row[:last]]


def _decode_number(cell):
    """XLSX 数字单元格：去掉 `1.0` 这种尾巴，整数原样给；其它保持 JSON 里的文本。"""
    try:
        value = float(cell)
    except (TypeError, ValueError):
        return cell
    if value == int(value) and abs(value) < 1e15:
        return str(int(value))
    return repr(value).rstrip('0').rstrip('.') if '.' in repr(value) else repr(value)


def _read_delimited(text, suffix):
    """CSV/TSV：先按后缀定分隔符，但用户常把 .csv 存成制表符分隔，用首行实测纠正一次。

    只保留表头 + MAX_ROWS 行，但会把剩下的行**数完**（文本已按字节封顶，数行很便宜）：
    底部写"另有 N 行未显示"才是真数，不是"1 行"这种糊弄。
    """
    first = text.split('\n', 1)[0]
    delimiter = '\t' if suffix == '.tsv' else ','
    if suffix != '.tsv' and first.count('\t') > first.count(','):
        delimiter = '\t'
    rows = []
    extra = 0
    for row in csv.reader(io.StringIO(text), delimiter=delimiter):
        trimmed = _trim(row)
        if not trimmed:
            continue
        if len(rows) <= MAX_ROWS:   # 表头 + MAX_ROWS 行
            rows.append(trimmed)
        else:
            extra += 1
    return rows, delimiter, extra


def _workbook_sheets(pack):
    """读 workbook.xml + 它的 rels：返回 [(工作表名, zip 内路径)]，按工作簿顺序。"""
    try:
        root = ET.fromstring(pack.read('xl/workbook.xml'))
        rels = ET.fromstring(pack.read('xl/_rels/workbook.xml.rels'))
    except KeyError:
        raise TableError('not-a-workbook', '这个 xlsx 缺工作簿描述，可能不是真正的 Excel 文件')
    except ET.ParseError:
        raise TableError('bad-workbook', 'xlsx 的工作簿描述解析失败，文件可能已损坏')

    targets = {}
    for node in rels:
        if _local(node.tag) != 'Relationship':
            continue
        rel_id = node.get('Id')
        target = node.get('Target') or ''
        if not rel_id or not target:
            continue
        # Target 可能是相对 xl/ 的 "worksheets/sheet1.xml"，也可能带前导斜杠
        target = target.lstrip('/')
        if not target.startswith('xl/'):
            target = 'xl/' + target
        targets[rel_id] = target

    sheets = []
    for node in root.iter():
        if _local(node.tag) != 'sheet':
            continue
        rid = node.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')
        target = targets.get(rid or '')
        if target:
            sheets.append((node.get('name') or 'Sheet', target))
    if not sheets:
        raise TableError('no-sheet', '这个 xlsx 里没有工作表')
    return sheets


def _shared_strings(pack):
    """sharedStrings.xml：一份表里所有字符串单元格的字典，si 里可能是富文本多段 t。"""
    try:
        root = ET.fromstring(pack.read('xl/sharedStrings.xml'))
    except KeyError:
        return []
    except ET.ParseError:
        return []
    strings = []
    for node in root:
        if _local(node.tag) != 'si':
            continue
        strings.append(''.join(t.text or '' for t in node.iter() if _local(t.tag) == 't'))
    return strings


def _column_index(ref):
    """A1/C12 → 0 起的列号；ref 缺失（-1）的行跳过。"""
    total = 0
    for ch in ref:
        if ch.isdigit():
            break
        total = total * 26 + (ord(ch.upper()) - ord('A') + 1)
    return total - 1


def _read_sheet_xml(pack, path, shared):
    """工作表 XML：逐行逐格取值，字符串查 sharedStrings，布尔转 TRUE/FALSE，其余原样。"""
    try:
        info = pack.getinfo(path)
    except KeyError:
        raise TableError('bad-sheet', '这个 xlsx 缺工作表内容，文件可能已损坏')
    # 解压后先看大小：几十万行的表整份读进内存能把守护撑爆，超限直接说清而不是硬扛
    if info.file_size > MAX_SHEET_BYTES * 8:
        raise TableError('sheet-too-large',
                         '这张工作表太大（解压后 %.1f MB），暂不预览' % (info.file_size / 1048576))
    try:
        root = ET.fromstring(pack.read(path))
    except ET.ParseError:
        raise TableError('bad-sheet', 'xlsx 的工作表内容解析失败，文件可能已损坏')

    rows = []
    columns_seen = 0
    extra = 0
    for row in root.iter():
        if _local(row.tag) != 'row':
            continue
        cells = {}
        for node in row:
            if _local(node.tag) != 'c':
                continue
            index = _column_index(node.get('r') or '')
            if index < 0 or index >= MAX_COLS:
                columns_seen = max(columns_seen, index + 1)
                continue
            kind = node.get('t')
            value = None
            for child in node:
                local = _local(child.tag)
                if local == 'v':
                    value = child.text
                elif local == 'is':
                    value = ''.join(t.text or '' for t in child.iter() if _local(t.tag) == 't')
            if value is None:
                continue
            if kind == 's':
                try:
                    value = shared[int(value)]
                except (ValueError, IndexError):
                    value = ''
            elif kind == 'b':
                value = 'TRUE' if value == '1' else 'FALSE'
            elif kind in (None, 'n'):
                value = _decode_number(value)
            cells[index] = _clip(str(value))
            columns_seen = max(columns_seen, index + 1)
        if cells:
            if len(rows) > MAX_ROWS:   # 表头 + MAX_ROWS 行已满，后面的只数不存
                extra += 1
                continue
            width = max(cells) + 1
            rows.append([cells.get(i, '') for i in range(width)])
    return rows, columns_seen, extra


def _read_xlsx(target, sheet=None):
    try:
        pack = zipfile.ZipFile(target)
    except zipfile.BadZipFile:
        raise TableError('not-a-workbook', '这个 .xlsx 不是有效的 Excel 包（zip 结构损坏）')
    with pack:
        sheets = _workbook_sheets(pack)
        names = [name for name, _ in sheets]
        picked = 0
        if sheet:
            picked = next((i for i, name in enumerate(names) if name == sheet), -1)
            if picked < 0:
                raise TableError('no-such-sheet', '这个 xlsx 里没有名为 %s 的工作表' % sheet)
        path = sheets[picked][1]
        rows, columns_seen, extra = _read_sheet_xml(pack, path, _shared_strings(pack))
        return rows, columns_seen, extra, names, names[picked]


def read_table(target, sheet=None):
    """把表格文件读成 {header, rows, sheets, sheet, totalRows, totalCols, truncated}。

    第一行当表头（CSV/TSV 的通行做法，xlsx 也按第一行显示）；行列超限如实置 truncated。
    """
    target = str(target)
    suffix = os.path.splitext(target)[1].lower()
    if suffix not in SUFFIXES:
        raise TableError('not-a-sheet', '这个文件不是表格类型')

    columns_seen = 0
    extra = 0
    byte_cut = False
    if suffix == '.xlsx':
        rows, columns_seen, extra, names, active = _read_xlsx(target, sheet=sheet)
        delimiter = None
    else:
        try:
            with open(target, 'rb') as handle:
                raw = handle.read(MAX_SHEET_BYTES)
                # 读满了上限、文件还有余量 → 后面还有内容没读到，别当成完整表
                byte_cut = handle.read(1) != b''
        except OSError as exc:
            raise TableError('read-failed', '读取失败：%s' % (exc.strerror or exc))
        if byte_cut:
            # 截在字节中间会把半行读成乱码：退到最后一个换行，只留完整的行
            last_break = raw.rfind(b'\n')
            raw = raw[:last_break] if last_break > 0 else b''
        rows, delimiter, extra = _read_delimited(_decode(raw), suffix)
        names, active = [], ''

    header = rows[0] if rows else []
    body = rows[1:]
    columns = max(len(header), max((len(row) for row in body), default=0), columns_seen)
    # 超限的行/列先记下来再裁：truncated 要如实反映"还有没显示的内容"
    dropped_rows = extra
    dropped_cols = max(0, columns - MAX_COLS)
    body = body[:MAX_ROWS]
    # 列对齐到同一宽度：端上按列宽画格，缺的格子补空，别让每行参差不齐
    shown_cols = min(columns, MAX_COLS)
    header = (header + [''] * shown_cols)[:shown_cols]
    body = [(row + [''] * shown_cols)[:shown_cols] for row in body]
    truncated = bool(dropped_rows or dropped_cols or byte_cut)
    return {
        'header': header,
        'rows': body,
        'sheets': names,
        'sheet': active,
        # 截断时真实行数没数到底（只读了前一段字节），别把"读到的"冒充"总共的"
        'totalRows': None if byte_cut else len(body) + (1 if header else 0) + dropped_rows,
        'totalCols': columns,
        'droppedRows': dropped_rows,
        'droppedCols': dropped_cols,
        'truncated': truncated,
        'delimiter': delimiter,
        'parsedAt': int(time.time()),
    }
