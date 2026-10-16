"""文件浏览：列目录、读文本、改名、删除，供手机壳「文件」页使用。

边界：本模块不执行文件内容，也不新建文件；改名只在同一目录内换名，删除一律移到
macOS 废纸篓（~/.Trash），不做不可恢复的抹除。对外只通过控制面的 /api/v1/files* 接口
沟通（见 control.py）。访问必须携带在允许清单内的设备标识，清单缺失时一律拒绝
（宁可不能用，不可被外人读走）。
"""
import errno
import hmac
import os
import pathlib
import base64
import shutil
import time
import urllib.parse

from . import config

# 快捷入口：手机页顶部一行按钮，避免从 / 一层层点
QUICK_ROOTS = (
    ('AI', '~/Library/Application Support/DeepSeekHarness/ai'),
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
MAX_ENTRIES = 600          # 单次最多返回多少个条目，超出置 truncated
MAX_TEXT_BYTES = 400_000   # 单次最多返回多少字节正文
DEFAULT_LANDING = '~/Library/Application Support/DeepSeekHarness/ai'   # 手机文件页默认落点：AI 目录


def _fail(code, message, **extra):
    """控制面统一的失败形状：error 是机器码，message 是给人看的一句话。"""
    payload = {'ok': False, 'error': code, 'message': message}
    payload.update(extra)
    return payload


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


def read_file(raw_path, limit=MAX_TEXT_BYTES):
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


# 删除的落点：只搬进废纸篓，误删还能在电脑上捞回来；测试可改指到临时目录
TRASH_DIR = pathlib.Path(os.path.expanduser('~/.Trash'))


def _bad_name(name):
    return (not name or name.strip() == '' or name in ('.', '..')
            or '/' in name or os.sep in name)


def rename_entry(raw_path, new_name):
    """改名：只替换路径最后一段，目标同名就拒绝，不覆盖任何东西。"""
    target = resolve(raw_path)
    name = (new_name or '').strip()
    if not target.exists():
        return _fail('path-not-found', '这个位置不存在或已被删除', path=str(target))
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
    suffix = os.path.splitext(target.name)[1].lower()
    if suffix not in TEXT_SUFFIXES and suffix not in HTML_SUFFIXES:
        return _fail('not-editable', '这个文件不是可编辑的文本类型')
    if not isinstance(content, str):
        # content 缺失/非字符串曾直达 write_text 抛 TypeError，被顶层兜底成 500；
        # 输入校验应在功能层给出明确语义（2026-09-14 审计）。
        return _fail('bad-request', 'content 必须是一段 UTF-8 文本')
    try:
        # 原子覆盖：同目录临时文件写完再 replace，进程中断不会留下截断的正式文件
        tmp = target.with_name(f'.{target.name}.dsh-tmp-{os.getpid()}-{int(time.time() * 1000)}')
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


def int_param(params, name, default, low, high):
    """查询参数取整数，越界和乱填一律回落到默认值。"""
    try:
        value = int(params.get(name, [default])[0])
    except (TypeError, ValueError):
        return default
    return max(low, min(high, value))


# 失败码 → 状态码：调用方光看状态码就能分「没这个东西」和「没权限」
STATUS = {'path-not-found': 404, 'permission-denied': 403, 'device-not-allowed': 401,
          'name-taken': 409, 'already-in-trash': 409,
          'full-disk-access-denied': 403}


def status_for(error):
    return STATUS.get(error, 400)

