"""文件浏览：列目录、读文本、改名、删除、压缩，供手机壳「文件」页使用。

边界：本模块不执行文件内容，除压缩外不新建文件——压缩只把选中的文件/目录打包成
<原名>.zip 放在源的同一目录。改名只在同一目录内换名，删除一律移到
macOS 废纸篓（~/.Trash），不做不可恢复的抹除。对外只通过控制面的 /api/v1/files* 接口
沟通（见 control.py）。隧道来源必须携带在允许清单内的设备标识，清单缺失时一律拒绝
（宁可不能用，不可被外人读走）；回环与局域网来源免校验。
"""
import errno
import hmac
import ipaddress
import os
import pathlib
import base64
import shutil
import time
import urllib.parse
import zipfile

from . import config
from . import docx
from . import tables
from .util import fail_payload, peer_via

# 快捷入口：手机页顶部一行按钮，避免从 / 一层层点
QUICK_ROOTS = (
    ('AI', '~/AI'),
    ('下载', '~/Downloads'),
    ('文稿', '~/Documents'),
    ('桌面', '~/Desktop'),
)
# 明确按文本读的后缀；不在表内的靠内容嗅探兜底
TEXT_SUFFIXES = frozenset({
    '.md', '.markdown', '.txt', '.text', '.json', '.jsonl', '.yaml', '.yml', '.toml',
    '.ini', '.cfg', '.conf', '.env', '.log', '.csv', '.tsv', '.py', '.js', '.mjs',
    '.ts', '.jsx', '.tsx', '.html', '.htm', '.css', '.scss', '.xml', '.sh', '.bash',
    '.zsh', '.gradle', '.kts', '.kt', '.java', '.sql', '.go', '.rs', '.rb', '.php',
    '.c', '.h', '.cpp', '.hpp', '.cs', '.swift', '.vue', '.svelte', '.properties',
})
HTML_SUFFIXES = frozenset({'.html', '.htm'})   # 文本，但客户端按网页渲染
# 表格后缀：读的时候不当纯文本念，交给 tables 解析成表头+行。
# 它们仍在 TEXT_SUFFIXES 里——写回（编辑器保存）、zip 内条目预览仍是文本口径，行为不变。
SHEET_SUFFIXES = frozenset({'.csv', '.tsv', '.xlsx'})
MAX_ENTRIES = 600          # 单次最多返回多少个条目，超出置 truncated
MAX_TEXT_BYTES = 400_000   # 单次最多返回多少字节正文
DEFAULT_LANDING = '~/AI'   # 手机文件页默认落点：AI 目录


def _fail(code, message, **extra):
    """控制面统一的失败形状（实现单点在 util.fail_payload）。"""
    return fail_payload(code, message, **extra)


def _classify_fs_error(exc, target, action):
    """区分 TCC 完整磁盘访问被拒（EPERM/errno 1）与普通权限错误（EACCES/errno 13）。

    关键区别：macOS 上"完整磁盘访问授权失效"报的是 EPERM（errno 1，Operation not
    permitted），它并不触发 PermissionError（那是 errno 13 的 EACCES）。所以这里把
    errno 1 这一个可诊断根因单独拎出来，接口在看到"真的读不了 ~/Documents"的当下
    就返回一条指向授权的明确错误，而不是笼统的 read-failed。
    """
    if getattr(exc, 'errno', None) == errno.EPERM:
        return _fail(
            'full-disk-access-denied',
            f'{action}被拒：系统提示 "Operation not permitted"。这是 macOS 「完整磁盘访问」'
            f'授权失效的典型症状。请在 系统设置 > 隐私与安全性 > 完整磁盘访问 中，'
            f'为 {config.PYTHON_BIN} 重新添加授权后重启守护进程。',
            path=str(target),
        )
    return None


def allowed_device(header_value, query_value=''):
    """设备标识校验：清单缺失或为空时拒绝一切请求。"""
    raw = (header_value or query_value or '').strip().lower()
    if not raw:
        return False
    try:
        allowed = [line.strip().lower() for line in
                   config.DEVICE_ALLOWLIST.read_text(encoding='utf-8').splitlines() if line.strip()]
    except OSError:
        return False
    return any(hmac.compare_digest(raw, item) for item in allowed)


def peer_trusted(peer):
    """本机与局域网来源免设备标识，隧道（公网）来源要凭令牌过闸。

    隧道那一路是 frpc 拨本机局域网 IP 转入，来源地址落在私有网段里，光看 192.168
    分不出来；先按 peer_via 判通道，再确认确实来自私有/链路本地地址，
    免得把端口直通的公网来源也当成局域网。
    """
    via = peer_via(peer or '')
    if via == 'local':
        return True
    if via != 'lan':
        return False
    try:
        ip = ipaddress.ip_address(str(peer or '').strip('[]'))
    except ValueError:
        return False
    return ip.is_private or ip.is_link_local


def device_ok(peer, header_value='', query_value=''):
    """设备校验：可信来源放行，隧道来源必须命中允许清单。"""
    return peer_trusted(peer) or allowed_device(header_value, query_value)


def size_text(n):
    if n is None:
        return ''
    if n < 1024:
        return f'{n} B'
    value = float(n)
    for unit in ('KB', 'MB', 'GB', 'TB'):
        value /= 1024.0
        if value < 1024.0:
            return f'{value:.1f} {unit}' if value < 10 else f'{value:.0f} {unit}'
    return f'{value:.0f} PB'


def mtime_text(seconds):
    return time.strftime('%Y-%m-%d %H:%M', time.localtime(seconds))


def resolve(raw):
    """把请求里的路径变成绝对路径；空值落到默认起始目录。"""
    text = (raw or '').strip()
    if not text:
        text = DEFAULT_LANDING
    return pathlib.Path(os.path.abspath(os.path.expanduser(text)))


def quick_roots():
    home = os.path.expanduser('~')
    return [{'name': name, 'path': os.path.abspath(os.path.expanduser(path)),
             'insideHome': os.path.abspath(os.path.expanduser(path)).startswith(home)}
            for name, path in QUICK_ROOTS]


def list_dir(raw_path, show_hidden=False, limit=MAX_ENTRIES):
    target = resolve(raw_path)
    try:
        if not target.exists():
            return _fail('path-not-found', '这个位置不存在或已被删除', path=str(target))
        if not target.is_dir():
            return _fail('not-a-directory', '这是一个文件，不是目录', path=str(target))
        entries = os.scandir(target)
    except PermissionError:
        return _fail('permission-denied', '没有权限读取这个目录', path=str(target))
    except OSError as exc:
        fail = _classify_fs_error(exc, target, '读取目录')
        return fail or _fail('read-failed', f'读取目录失败：{exc.strerror or exc}', path=str(target))

    items, hidden_count, denied = [], 0, 0
    with entries:
        for entry in entries:
            try:
                is_dir = entry.is_dir(follow_symlinks=True)
                info = entry.stat(follow_symlinks=True)
                size = None if is_dir else info.st_size
            except OSError:
                denied += 1
                continue
            if entry.name.startswith('.'):
                hidden_count += 1
                if not show_hidden:
                    continue
            items.append({'name': entry.name,
                          'path': os.path.abspath(entry.path),
                          'dir': is_dir,
                          'size': size,
                          'sizeText': '' if is_dir else size_text(size),
                          'mtime': mtime_text(info.st_mtime),
                          'hidden': entry.name.startswith('.'),
                          'link': entry.is_symlink(),
                          'suffix': ('' if is_dir else os.path.splitext(entry.name)[1].lower())})
            if len(items) >= limit:
                break

    items.sort(key=lambda x: (not x['dir'], x['name'].casefold()))
    parent = str(target.parent)
    if parent == str(target):
        parent = None                      # 已经在 / 这一层，没有上级可言
    return {'ok': True, 'path': str(target), 'parent': parent, 'home': os.path.expanduser('~'),
            'roots': quick_roots(), 'entries': items, 'count': len(items),
            'hiddenCount': hidden_count, 'hiddenShown': bool(show_hidden),
            'truncated': len(items) >= limit, 'denied': denied}


def _looks_textual(head):
    if b'\x00' in head:
        return False
    try:
        head.decode('utf-8')
    except UnicodeDecodeError:
        return False
    return True


def read_file(raw_path, limit=MAX_TEXT_BYTES, sheet=None):
    target = resolve(raw_path)
    try:
        if not target.exists():
            return _fail('path-not-found', '这个文件不存在或已被删除', path=str(target))
        if target.is_dir():
            return _fail('not-a-file', '这是一个目录', path=str(target))
        size = target.stat().st_size
    except OSError as exc:
        fail = _classify_fs_error(exc, target, '读取文件')
        return fail or _fail('read-failed', f'读取失败：{exc.strerror or exc}', path=str(target))

    suffix = os.path.splitext(target.name)[1].lower()
    if suffix in docx.SUFFIXES:
        # Word 文档交给 docx 摊成 HTML：端上只有「文本 / 网页 / 表格 / PDF」四条腿，
        # 网页那条现成可渲染，就不用为它再加一套原生排版。
        try:
            parsed = docx.read(target)
        except docx.DocxError as exc:
            return _fail(exc.code, exc.message, path=str(target), size=size)
        payload = {'ok': True, 'path': str(target), 'name': target.name, 'kind': 'docx',
                   'size': size, 'sizeText': size_text(size), 'markdown': False}
        payload.update(parsed)
        return payload
    if suffix == '.doc':
        return {'ok': True, 'path': str(target), 'name': target.name, 'kind': 'doc',
                'size': size, 'sizeText': size_text(size), 'text': None,
                'message': '旧版 .doc 是老二进制格式，暂不支持预览；请在 Word 里另存为 .docx'}
    if suffix == '.pdf':
        # 预览只需把受控文件内容交给 Android 的内置 PDF 渲染器；限制大小避免占满守护内存。
        preview_limit = 32 * 1024 * 1024
        if size > preview_limit:
            return {'ok': True, 'path': str(target), 'name': target.name, 'kind': 'pdf',
                    'size': size, 'sizeText': size_text(size), 'data': None,
                    'message': 'PDF 超过 32 MB，暂不支持预览'}
        try:
            with target.open('rb') as handle:
                return {'ok': True, 'path': str(target), 'name': target.name, 'kind': 'pdf',
                        'size': size, 'sizeText': size_text(size),
                        'data': base64.b64encode(handle.read()).decode('ascii')}
        except OSError as exc:
            fail = _classify_fs_error(exc, target, '读取文件')
            return fail or _fail('read-failed', f'读取失败：{exc.strerror or exc}', path=str(target))
    kind = 'html' if suffix in HTML_SUFFIXES else ('text' if suffix in TEXT_SUFFIXES else 'unknown')
    if suffix in SHEET_SUFFIXES:
        # 表格交给 tables 解析成表头+行：端上按真表格画，不再把 CSV 当等宽纯文本念、
        # 把 xlsx 说成"不是文本"。解析失败也要如实回一句能看懂的原因。
        try:
            parsed = tables.read_table(target, sheet=sheet)
        except tables.TableError as exc:
            return _fail(exc.code, exc.message, path=str(target), size=size)
        payload = {'ok': True, 'path': str(target), 'name': target.name, 'kind': 'table',
                   'size': size, 'sizeText': size_text(size), 'sheet': parsed['sheet'],
                   'sheets': parsed['sheets']}
        payload.update({k: parsed[k] for k in
                        ('header', 'rows', 'totalRows', 'totalCols', 'droppedRows',
                         'droppedCols', 'truncated')})
        return payload
    try:
        with target.open('rb') as handle:
            head = handle.read(65536)
            if kind == 'unknown':
                kind = 'text' if _looks_textual(head) else 'binary'
            if kind not in ('text', 'html'):
                return {'ok': True, 'path': str(target), 'name': target.name, 'kind': kind,
                        'size': size, 'sizeText': size_text(size), 'text': None,
                        'message': '这个文件不是文本，暂不显示内容'}
            handle.seek(0)
            want = max(1, min(int(limit), MAX_TEXT_BYTES))
            chunk = handle.read(want)
    except UnicodeDecodeError:
        return _fail('not-utf8', '文件不是 UTF-8 文本，暂不显示内容', path=str(target), size=size)
    except OSError as exc:
        fail = _classify_fs_error(exc, target, '读取文件')
        return fail or _fail('read-failed', f'读取失败：{exc.strerror or exc}', path=str(target))

    text = chunk.decode('utf-8', errors='replace')
    return {'ok': True, 'path': str(target), 'name': target.name, 'kind': kind,
            'markdown': suffix in ('.md', '.markdown'), 'size': size,
            'sizeText': size_text(size), 'text': text,
            'truncated': size > len(chunk),
            'shownBytes': len(chunk), 'limit': want}


# 删除的落点：只搬进废纸篓，误删还能在电脑上捞回来；测试可改指到临时目录。
# Windows 的系统回收站没有目录等价物（要 Shell API 才能放进去），这里退到用户主目录下的
# .guard-trash：仍然是"可捞回"，只是不在资源管理器回收站里。
TRASH_DIR = pathlib.Path(os.path.expanduser('~/.Trash' if os.name != 'nt' else '~/.guard-trash'))


def _bad_name(name):
    return (not name or name.strip() == '' or name in ('.', '..')
            or '/' in name or os.sep in name)


# 手机分享来的文件统一落这个目录（不进任何知识库，只是待处理的临时区）
SHARE_TMP_DIR = pathlib.Path(os.path.abspath(os.path.expanduser('~/AI/.tmp')))
MAX_UPLOAD_BYTES = 128 * 1024 * 1024   # 单文件上限 128 MB：截图/文档绰绰有余，防止误传整片目录打包


def store_upload(name, source):
    """把手机分享来的文件落到 ~/AI/.tmp/，重名自动加时分秒后缀，不覆盖。

    source 是一个二进制 file-like 对象（控制面已按 Content-Length 流式读好的一段），
    这里只负责：目录存在、唯一命名、原子落盘。返回 envelope 与其他 files* 一致。
    """
    name = (name or '').strip()
    if _bad_name(name) or name.startswith('.'):
        return _fail('bad-name', '文件名不能为空，也不能带路径或以点开头')
    SHARE_TMP_DIR.mkdir(parents=True, exist_ok=True)
    target = SHARE_TMP_DIR / name
    if target.exists():
        stem = target.stem
        suffix = target.suffix
        target = SHARE_TMP_DIR / f'{stem}-{time.strftime("%H%M%S")}{suffix}'
    tmp = target.with_name(f'.{target.name}.guard-tmp-{os.getpid()}-{int(time.time() * 1000)}')
    try:
        with open(tmp, 'wb') as fh:
            shutil.copyfileobj(source, fh)
        os.replace(tmp, target)
    except OSError as exc:
        try:
            tmp.unlink()
        except OSError:
            pass
        hint = '存储空间不足' if getattr(exc, 'errno', None) in (errno.ENOSPC, 28) else (exc.strerror or str(exc))
        return _fail('save-failed', f'文件落盘失败：{hint}', path=str(target))
    st = target.stat()
    return {'ok': True, 'path': str(target), 'name': target.name,
            'size': st.st_size, 'sizeText': size_text(st.st_size),
            'mtimeText': mtime_text(st.st_mtime)}


def _memory_blocked(target, action):
    """记忆根里的文件不许从文件编辑器改：唯一写入口是 memory.write / memory.retire。

    走编辑器整篇覆盖会跳过查重、frontmatter 校验与 README 登记，记忆索引随后就对不上
    （2026-12-07 查出：7 条写入路径里只有 MCP/HTTP memory.write 有校验）。
    """
    try:
        root = pathlib.Path(config.MEMORY_ROOT).resolve()
        if target.resolve() == root or root in target.resolve().parents:
            return _fail('memory-readonly',
                         f'记忆文件不能从文件编辑器{action}：请走 memory.write（新增/追加）或 memory.retire（退役）',
                         path=str(target))
    except OSError:
        return None
    return None


def rename_entry(raw_path, new_name):
    """改名：只替换路径最后一段，目标同名就拒绝，不覆盖任何东西。"""
    target = resolve(raw_path)
    name = (new_name or '').strip()
    if not target.exists():
        return _fail('path-not-found', '这个位置不存在或已被删除', path=str(target))
    blocked = _memory_blocked(target, '改名')
    if blocked:
        return blocked
    if _bad_name(name):
        return _fail('bad-name', '新名字不能为空，也不能带路径')
    destination = target.parent / name
    if destination.exists():
        return _fail('name-taken', '这个目录里已经有同名项', path=str(destination))
    try:
        target.rename(destination)
    except OSError as exc:
        return _fail('rename-failed', '重命名失败：%s' % (exc.strerror or exc), path=str(target))
    return {'ok': True, 'path': str(destination), 'name': name}


def delete_entry(raw_path):
    """删除：移到废纸篓并带上时间后缀避免撞名；废纸篓里没有真删除。"""
    target = resolve(raw_path)
    if not target.exists():
        return _fail('path-not-found', '这个位置不存在或已被删除', path=str(target))
    blocked = _memory_blocked(target, '删除')
    if blocked:
        return blocked
    if TRASH_DIR in target.parents:
        return _fail('already-in-trash', '这个文件已经在废纸篓里了', path=str(target))
    destination = TRASH_DIR / target.name
    try:
        TRASH_DIR.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            destination = TRASH_DIR / ('%s-%s%s' % (target.stem, time.strftime('%H%M%S'), target.suffix))
        shutil.move(str(target), str(destination))
    except OSError as exc:
        return _fail('delete-failed', '删除失败：%s' % (exc.strerror or exc), path=str(target))
    return {'ok': True, 'path': str(destination), 'name': target.name, 'trashed': True}


def write_file(raw_path, content):
    """把手机壳编辑器提交的正文整篇覆盖回原文件。

    只接受已存在的文本类文件（和 read_file 同一张后缀表），不新建文件：
    手机端只能编辑它读出来的内容，保存就是覆盖回去。正文用 UTF-8 整篇重写。
    """
    target = resolve(raw_path)
    if not target.exists() or target.is_dir():
        return _fail('path-not-found', '这个文件不存在或已被删除', path=str(target))
    blocked = _memory_blocked(target, '保存')
    if blocked:
        return blocked
    suffix = os.path.splitext(target.name)[1].lower()
    if suffix not in TEXT_SUFFIXES and suffix not in HTML_SUFFIXES:
        return _fail('not-editable', '这个文件不是可编辑的文本类型')
    if not isinstance(content, str):
        # content 缺失/非字符串曾直达 write_text 抛 TypeError，被顶层兜底成 500；
        # 输入校验应在功能层给出明确语义（2026-09-14 审计）。
        return _fail('bad-request', 'content 必须是一段 UTF-8 文本')
    try:
        # 原子覆盖：同目录临时文件写完再 replace，进程中断不会留下截断的正式文件
        tmp = target.with_name(f'.{target.name}.guard-tmp-{os.getpid()}-{int(time.time() * 1000)}')
        try:
            tmp.write_text(content, encoding='utf-8')
            os.replace(tmp, target)
        finally:
            try:
                tmp.unlink()
            except OSError:
                pass
    except OSError as exc:
        fail = _classify_fs_error(exc, target, '保存文件')
        return fail or _fail('write-failed', '保存失败：%s' % (exc.strerror or exc), path=str(target))
    try:
        size = target.stat().st_size
    except OSError:
        size = len(content.encode('utf-8'))
    return {'ok': True, 'path': str(target), 'name': target.name, 'size': size, 'sizeText': size_text(size)}


# 压缩的护栏：守护是同步处理请求的，先统计源的大小和条目数，超限直接拒绝，
# 避免一个巨型目录把请求卡死；宁可让用户分批压，不可让接口长时间挂起。
MAX_COMPRESS_BYTES = 512 * 1024 * 1024
MAX_COMPRESS_ENTRIES = 20_000


def _measure_source(target):
    """统计要打包的字节数与文件数；目录跳过符号链接（防环），隐藏文件照算。"""
    total, count = 0, 0
    if target.is_file():
        return target.stat().st_size, 1
    for dir_path, _dirs, names in os.walk(target):
        for name in names:
            entry = pathlib.Path(dir_path) / name
            try:
                if entry.is_symlink():
                    continue
                total += entry.stat().st_size
            except OSError:
                continue
            count += 1
    return total, count


def compress_entry(raw_path):
    """压缩：把文件或目录打包成 <原名>.zip，放在源的同一目录。

    目录压完解压出来带顶层文件夹；同名 zip 已存在就拒绝，绝不覆盖。
    先写同目录临时文件、成功后原子替换，中途失败不留半截 zip。
    """
    target = resolve(raw_path)
    try:
        if not target.exists():
            return _fail('path-not-found', '这个位置不存在或已被删除', path=str(target))
        total, count = _measure_source(target)
    except OSError as exc:
        fail = _classify_fs_error(exc, target, '压缩文件')
        return fail or _fail('read-failed', f'读取失败：{exc.strerror or exc}', path=str(target))
    if count == 0:
        return _fail('nothing-to-compress', '这个目录里没有可压缩的文件', path=str(target))
    if total > MAX_COMPRESS_BYTES or count > MAX_COMPRESS_ENTRIES:
        return _fail('too-large', '要压缩的内容太多（超过 512 MB 或 2 万个文件），'
                                  '请分目录逐段压缩', path=str(target),
                     sourceSize=total, sourceEntries=count)
    destination = target.parent / (target.name + '.zip')
    if destination.exists():
        return _fail('name-taken', '这里已经有同名 zip，先改名或删掉旧的再压',
                     path=str(destination))
    tmp = target.parent / ('.%s.guard-zip-%s-%s.zip' % (
        target.name[:40], os.getpid(), int(time.time() * 1000)))
    written = 0
    try:
        with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as pack:
            if target.is_file():
                pack.write(target, arcname=target.name)
                written = 1
            else:
                for dir_path, dirs, names in os.walk(target):
                    dirs.sort()
                    base = pathlib.Path(dir_path)
                    if not dirs and not names:
                        # 空子目录也留个占位条目，解压后目录结构完整
                        pack.writestr(str(base.relative_to(target.parent)) + '/', '')
                    for name in sorted(names):
                        entry = base / name
                        if entry.is_symlink():
                            continue
                        pack.write(entry, arcname=str(entry.relative_to(target.parent)))
                        written += 1
        os.replace(tmp, destination)
    except (OSError, zipfile.BadZipFile) as exc:
        fail = _classify_fs_error(exc, target, '压缩文件')
        payload = fail or _fail('compress-failed', '压缩失败：%s' % (getattr(exc, 'strerror', None) or exc),
                                path=str(target))
        try:
            tmp.unlink()
        except OSError:
            pass
        return payload
    try:
        tmp.unlink()
    except OSError:
        pass
    size = destination.stat().st_size
    return {'ok': True, 'path': str(destination), 'name': destination.name,
            'entries': written, 'sourceSize': total, 'sourceSizeText': size_text(total),
            'size': size, 'sizeText': size_text(size)}


# zip 预览的条目数上限：列表只回前这么多条，超出置 truncated
MAX_ZIP_ENTRIES = 2000


def zip_list(raw_path):
    """zip 预览·列表：回 zip 内条目的名字、大小、目录标记，不解压到磁盘。"""
    target = resolve(raw_path)
    try:
        if not target.is_file():
            return _fail('path-not-found', '这个 zip 不存在或不是文件', path=str(target))
        pack = zipfile.ZipFile(target)
    except zipfile.BadZipFile:
        return _fail('not-a-zip', '这个文件不是有效的 zip', path=str(target))
    except OSError as exc:
        fail = _classify_fs_error(exc, target, '读取 zip')
        return fail or _fail('read-failed', f'读取失败：{exc.strerror or exc}', path=str(target))
    with pack:
        infos = pack.infolist()
        items = [{'name': i.filename, 'dir': i.is_dir(), 'size': i.file_size,
                  'sizeText': size_text(i.file_size)} for i in infos[:MAX_ZIP_ENTRIES]]
        return {'ok': True, 'path': str(target), 'name': target.name,
                'entries': items, 'count': len(infos),
                'truncated': len(infos) > MAX_ZIP_ENTRIES}


def zip_read_entry(raw_path, entry_name, limit=MAX_TEXT_BYTES):
    """zip 预览·正文：只读 zip 内指定条目的文本，判型规则与 read_file 一致，不落盘。"""
    target = resolve(raw_path)
    name = (entry_name or '').strip()
    if not name:
        return _fail('bad-request', '条目名不能为空')
    try:
        pack = zipfile.ZipFile(target)
    except FileNotFoundError:
        return _fail('path-not-found', '这个 zip 不存在或已被删除', path=str(target))
    except zipfile.BadZipFile:
        return _fail('not-a-zip', '这个文件不是有效的 zip', path=str(target))
    except OSError as exc:
        fail = _classify_fs_error(exc, target, '读取 zip')
        return fail or _fail('read-failed', f'读取失败：{exc.strerror or exc}', path=str(target))
    with pack:
        try:
            info = pack.getinfo(name)
        except KeyError:
            return _fail('entry-not-found', '这个 zip 里没有该条目', path=str(target), entry=name)
        if info.is_dir():
            return _fail('not-a-file', '这是 zip 里的目录条目', path=str(target), entry=name)
        suffix = os.path.splitext(name)[1].lower()
        kind = 'html' if suffix in HTML_SUFFIXES else ('text' if suffix in TEXT_SUFFIXES else 'unknown')
        want = max(1, min(int(limit), MAX_TEXT_BYTES))
        try:
            with pack.open(info) as handle:
                chunk = handle.read(want)
        except (OSError, RuntimeError, zipfile.BadZipFile) as exc:
            return _fail('read-failed', f'读取条目失败：{getattr(exc, "strerror", None) or exc}',
                         path=str(target), entry=name)
        if kind == 'unknown':
            kind = 'text' if _looks_textual(chunk[:65536]) else 'binary'
        if kind not in ('text', 'html'):
            return {'ok': True, 'path': str(target), 'entry': name, 'kind': kind,
                    'size': info.file_size, 'sizeText': size_text(info.file_size),
                    'text': None, 'message': '这个文件不是文本，暂不显示内容'}
        text = chunk.decode('utf-8', errors='replace')
        return {'ok': True, 'path': str(target), 'entry': name, 'kind': kind,
                'markdown': suffix in ('.md', '.markdown'), 'size': info.file_size,
                'sizeText': size_text(info.file_size), 'text': text,
                'truncated': info.file_size > len(chunk),
                'shownBytes': len(chunk), 'limit': want}


def int_param(params, name, default, low, high):
    """查询参数取整数，越界和乱填一律回落到默认值。"""
    try:
        value = int(params.get(name, [default])[0])
    except (TypeError, ValueError):
        return default
    return max(low, min(high, value))


# 失败码 → 状态码：调用方光看状态码就能分「没这个东西」和「没权限」
STATUS = {'path-not-found': 404, 'permission-denied': 403, 'device-not-allowed': 401,
          'name-taken': 409, 'already-in-trash': 409, 'entry-not-found': 404,
          'full-disk-access-denied': 403, 'too-large': 413, 'save-failed': 502}


def status_for(error):
    return STATUS.get(error, 400)

