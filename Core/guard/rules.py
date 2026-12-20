"""规则清单：把 AI 根目录的 AGENTS.md 拆成一条条规则（只在内存里解析）。

口径（2026-12-03 用户定）：
- 只看 AI 资产根目录那一份 AGENTS.md，不下探子项目；
- 文件是纯文本、一条规则一段：空行分段，一段就是一条（段内换行属于同一条）；
- `#`/`##` 标题只当分组标签，不当规则；代码块里的空行不断段，整块属于那一段；
- 文件本体一个字节都不改写：解析只产出视图数据，编辑/删除只替换命中的那一块，
  其余行原样保留（不重排、不动标点、不统一缩进）。

为什么单独一个模块：写回 AGENTS.md 等于改 AI 自己的行为约定，必须"只改点中的那一条、
改之前确认文件没被别人动过"。这套定点改写的校验放在这里，路由层只负责收参数。
"""
import hashlib
import os
import pathlib
import re
import time

from . import config
from .util import fail_payload

RULE_FILE_NAME = 'AGENTS.md'
MAX_RULE_TEXT = 4000

_HEAD = re.compile(r'^(#{1,6})\s+(.*)$')
_FENCE = re.compile(r'^\s*(```|~~~)')


def _fail(code, message, **extra):
    return fail_payload(code, message, **extra)


def _digest(raw):
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()[:16]


def _candidate_files():
    """只看 AI 根目录那一份 AGENTS.md（2026-12-03 用户定，不再下探子项目）。

    规则页是改 AI 行为约定的地方，口径只认根目录这一份；子项目各带一份 AGENTS.md
    会混进来，读的人分不清哪条对当前会话生效。
    """
    path = pathlib.Path(config.AI_ROOT) / RULE_FILE_NAME
    try:
        return [path] if path.is_file() else []
    except OSError:
        return []


def _label(root, path):
    """文件在列表里的短标签：AI 根写「AI 根」，其余写相对 AI 根的路径。"""
    try:
        rel = path.resolve().relative_to(pathlib.Path(root).resolve()).as_posix()
    except (OSError, ValueError):
        rel = path.name
    return 'AI 根' if rel == RULE_FILE_NAME else rel


def _parse(text):
    """按空行切段；返回 (lines, blocks)，块的行号是 1 基、[line, endLine) 左闭右开。

    `text` 就是给人看/编辑的正文，段内每一行与文件一致，未改动的段落回去仍然逐字节相同。
    正文是纯文本，不再有 `- ` 列表前缀要多剥一层。
    """
    lines = text.split('\n')
    blocks = []
    section = ''
    fence = False
    current = []
    start = 0

    def flush(end):
        nonlocal current
        if not current:
            return
        raw = '\n'.join(lines[start:end])
        blocks.append({
            'line': start + 1,
            'endLine': end,
            'section': section,
            'text': '\n'.join(part.rstrip() for part in current),
            'raw': raw,
            'hash': _digest(raw),
        })
        current = []

    index = 0
    while index < len(lines):
        line = lines[index]
        if _FENCE.match(line):
            if not current:
                start = index
            fence = not fence
            current.append(line)
            index += 1
            continue
        if fence:
            # 代码块整块属于当前这一段，里面的空行和标题都不打断它。
            current.append(line)
            index += 1
            continue
        head = _HEAD.match(line)
        if head:
            flush(index)
            section = head.group(2).strip()
            index += 1
            continue
        if line.strip() == '':
            flush(index)
            index += 1
            continue
        if not current:
            start = index
        current.append(line)
        index += 1
    flush(len(lines))
    return lines, blocks


def _file_payload(root, path):
    try:
        text = path.read_text(encoding='utf-8', errors='replace')
    except OSError:
        return None
    _lines, blocks = _parse(text)
    label = _label(root, path)
    items = []
    for block in blocks:
        items.append({
            'id': f'{path}:{block["line"]}',
            'file': str(path),
            'fileLabel': label,
            'section': block['section'],
            'line': block['line'],
            'endLine': block['endLine'],
            'text': block['text'],
            'hash': block['hash'],
        })
    return {
        'file': str(path),
        'fileLabel': label,
        'name': path.name,
        'count': len(items),
        'items': items,
    }


def listing():
    """全量清单：每个文件一组，规则一条一条；App 直接按这个顺序画。"""
    root = config.AI_ROOT
    groups = []
    rules = []
    for path in _candidate_files():
        payload = _file_payload(root, path)
        if payload is None:
            continue
        groups.append({k: payload[k] for k in ('file', 'fileLabel', 'name', 'count')})
        rules.extend(payload['items'])
    return {'ok': True, 'count': len(rules), 'files': groups, 'rules': rules}


def _target(raw_path):
    """只允许改 AI 资产根目录那一份 AGENTS.md。"""
    text = (raw_path or '').strip()
    if not text:
        return None
    path = pathlib.Path(os.path.abspath(os.path.expanduser(text)))
    if path.name != RULE_FILE_NAME:
        return None
    try:
        if path.resolve() != (pathlib.Path(config.AI_ROOT) / RULE_FILE_NAME).resolve():
            return None
    except OSError:
        return None
    return path


def _locate(path, line, digest):
    """按起始行号找块，并核对块内容的哈希：文件被别人改过就判过期，不给撕裂的中间态。"""
    try:
        text = path.read_text(encoding='utf-8', errors='replace')
    except OSError:
        return None, None, _fail('not-found', '这个规则文件读不到了', path=str(path))
    lines, blocks = _parse(text)
    for block in blocks:
        if block['line'] != line:
            continue
        if digest and block['hash'] != digest:
            return None, None, _fail('stale', '这条规则已经被改过，刷新一下再编辑', path=str(path))
        return lines, block, None
    return None, None, _fail('stale', '这条规则已经不在了，刷新一下再看', path=str(path))


def _write_atomic(path, text):
    # 根目录 AGENTS.md 可能是指向 Agent 仓库的软链：必须替换真实文件，
    # 否则 os.replace 会把软链本身换掉，Agent 仓库里的正文就不再更新。
    target = path.resolve() if path.is_symlink() else path
    tmp = target.with_name(f'.{target.name}.guard-tmp-{os.getpid()}-{int(time.time() * 1000)}')
    try:
        tmp.write_text(text, encoding='utf-8')
        os.replace(tmp, target)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


def _format_block(text):
    """把编辑框里的正文还原成段落：去掉首尾空行、行尾空白，段内换行原样保留。"""
    raw_lines = [part.rstrip() for part in str(text or '').replace('\r\n', '\n').split('\n')]
    while raw_lines and raw_lines[0].strip() == '':
        raw_lines.pop(0)
    while raw_lines and raw_lines[-1].strip() == '':
        raw_lines.pop()
    return raw_lines


def edit(raw_path, line, digest, text):
    path = _target(raw_path)
    if path is None or not path.is_file():
        return _fail('not-allowed', '只能改 AI 资产根目录的 AGENTS.md', path=str(raw_path or ''))
    try:
        line = int(line)
    except (TypeError, ValueError):
        return _fail('bad-request', '缺少这条规则的行号')
    body = str(text or '').strip()
    if not body:
        return _fail('bad-request', '规则内容不能为空；要删掉这条请用删除')
    if len(body) > MAX_RULE_TEXT:
        return _fail('bad-request', f'这条太长了（上限 {MAX_RULE_TEXT} 字）')
    lines, block, error = _locate(path, line, digest)
    if error:
        return error
    replacement = _format_block(body)
    next_lines = lines[:block['line'] - 1] + replacement + lines[block['endLine']:]
    try:
        _write_atomic(path, '\n'.join(next_lines))
    except OSError as exc:
        return _fail('write-failed', '写回失败：%s' % (exc.strerror or exc), path=str(path))
    return {'ok': True, 'file': str(path), 'line': block['line'],
            'text': '\n'.join(replacement)}


def remove(raw_path, line, digest):
    path = _target(raw_path)
    if path is None or not path.is_file():
        return _fail('not-allowed', '只能改 AI 资产根目录的 AGENTS.md', path=str(raw_path or ''))
    try:
        line = int(line)
    except (TypeError, ValueError):
        return _fail('bad-request', '缺少这条规则的行号')
    lines, block, error = _locate(path, line, digest)
    if error:
        return error
    start, end = block['line'] - 1, block['endLine']
    # 段与段之间靠一个空行分隔：删掉中间那段后，别再留下两个连着的空行。
    if end < len(lines) and lines[end].strip() == '' and start > 0 and lines[start - 1].strip() == '':
        end += 1
    next_lines = lines[:start] + lines[end:]
    try:
        _write_atomic(path, '\n'.join(next_lines))
    except OSError as exc:
        return _fail('write-failed', '写回失败：%s' % (exc.strerror or exc), path=str(path))
    return {'ok': True, 'file': str(path), 'line': block['line'], 'removed': block['text']}
