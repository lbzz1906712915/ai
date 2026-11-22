"""技能库 CRUD（真相源：AI 资产仓库的技能目录，config.SKILL_ROOT）。

定案（2026-11-05）：技能管理走守护工具面（`/v1/skill/*` 普通 HTTP 路由），按技能名寻址；
2026-11-22 起不再进 MCP 清单，AI 需要时直接调本机回环。
返回一律不暴露存储位置与绝对路径。

- list/get 只读；set 新建或整篇覆盖 SKILL.md；delete 连同技能目录一并删除。
- 路径安全：技能名必须匹配 ^[a-z0-9][a-z0-9_-]{0,63}$，解析后仍须在技能根内，穿越拒绝。
- 内容契约：SKILL.md 必须以 --- frontmatter 开头，含 name 与 description，
  且 frontmatter name 与寻址技能名一致（防止名实分离）。
- 写入安全：tmp + os.replace 原子写；目录级操作共用一把锁串行；删除要求 confirm 逐字等于技能名。
- 异常约定：参数/内容非法抛 ValueError，技能不存在抛 FileNotFoundError（值为技能名），
  由 tools.py 归一为工具错误码；错误消息只含技能名，不含路径。
"""
import os
import pathlib
import re
import shutil
import threading
import time

from . import config

ROOT = config.SKILL_ROOT
MAX_SKILL_BYTES = 256 * 1024
NAME_RE = re.compile(r'^[a-z0-9][a-z0-9_-]{0,63}$')
_LOCK = threading.Lock()


def _root(root=None):
    return pathlib.Path(root) if root else ROOT


def _check_name(name):
    name = str(name or '').strip()
    if not NAME_RE.match(name):
        raise ValueError('技能名只能是小写字母开头的 1-64 位小写字母/数字/连字符/下划线')
    return name


def _skill_dir(name, root):
    """技能目录（已校验不越根）。"""
    base = _root(root).resolve()
    path = (base / name).resolve()
    try:
        path.relative_to(base)
    except ValueError:
        raise ValueError('技能名越出技能根') from None
    return path


def _parse_frontmatter(text):
    meta = {}
    if text.startswith('---'):
        parts = text.split('\n---', 2)
        if len(parts) >= 2:
            for line in parts[0][3:].strip('\r\n').splitlines():
                m = re.match(r'([A-Za-z][A-Za-z0-9_-]*)\s*:\s*(.*)', line.strip())
                if m and m.group(2).strip():
                    meta[m.group(1)] = m.group(2).strip().strip('"\'')
    return meta


def _read(path):
    return path.read_text(encoding='utf-8', errors='replace')


def list_skills(root=None):
    """列出全部技能：名称 + 描述 + 大小 + 更新时间；不含任何路径。"""
    base = _root(root)
    skills = []
    if not base.is_dir():
        return {'count': 0, 'skills': []}
    for d in sorted(base.iterdir()):
        if not d.is_dir() or d.name.startswith(('.', '_')):
            continue
        entry = d / 'SKILL.md'
        if not entry.is_file():
            continue
        stat = entry.stat()
        meta = _parse_frontmatter(_read(entry))
        skills.append({'name': d.name,
                       'description': meta.get('description', ''),
                       'bytes': stat.st_size,
                       'updated': time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(stat.st_mtime))})
    return {'count': len(skills), 'skills': skills}


def get_skill(name, root=None):
    """读某个技能：SKILL.md 全文 + 附属文件相对清单（仅文件名层级，不暴露绝对路径）。"""
    name = _check_name(name)
    path = _skill_dir(name, root)
    entry = path / 'SKILL.md'
    if not entry.is_file():
        raise FileNotFoundError(name)
    text = _read(entry)
    meta = _parse_frontmatter(text)
    extras = sorted(str(p.relative_to(path)) for p in path.rglob('*')
                    if p.is_file() and p.name != 'SKILL.md')[:100]
    return {'exists': True, 'name': name,
            'description': meta.get('description', ''),
            'bytes': len(text.encode('utf-8')),
            'content': text[:MAX_SKILL_BYTES],
            'files': extras}


_HEADING = re.compile(r'^(#{1,6})\s+(.+)$')


def _body(name, root):
    """SKILL.md 去掉 frontmatter 的正文 + 元数据。"""
    name = _check_name(name)
    entry = _skill_dir(name, root) / 'SKILL.md'
    if not entry.is_file():
        raise FileNotFoundError(name)
    text = _read(entry)
    body = text
    if text.startswith('---'):
        parts = text.split('\n---', 1)
        body = parts[1] if len(parts) > 1 else ''
    return name, _parse_frontmatter(text), body


def _split(body):
    rows, cur, buf, no = [], None, [], 0
    for no, line in enumerate(body.splitlines(), start=1):
        match = _HEADING.match(line.strip())
        if match:
            if cur is not None:
                rows.append((cur[0], cur[1], cur[2], '\n'.join(buf).strip('\n')))
            cur = (match.group(2).strip(), len(match.group(1)), no)
            buf = []
        elif cur is not None:
            buf.append(line)
    if cur is not None:
        rows.append((cur[0], cur[1], cur[2], '\n'.join(buf).strip('\n')))
    return rows


def outline_skill(name, root=None):
    """技能目录树：先看有哪几段，再决定取哪段（技能很长时省一次整篇往返）。"""
    name, meta, body = _body(name, root)
    rows = _split(body)
    return {'exists': True, 'name': name, 'description': meta.get('description', ''),
            'outline': [{'level': level, 'heading': head, 'line': no}
                        for head, level, no, _text in rows[:60]],
            'outlineTotal': len(rows), 'totalLines': body.count('\n') + 1}


def section_skill(name, heading, root=None):
    """取技能正文里标题对应的一段。"""
    name, meta, body = _body(name, root)
    rows = _split(body)
    low = (heading or '').strip().lower()
    picked = None
    for match in (lambda h: h == low, lambda h: h.startswith(low), lambda h: low in h):
        for index, row in enumerate(rows):
            if low and match(row[0].lower()):
                picked = (index, row)
                break
        if picked:
            break
    if not picked:
        names = '、'.join(row[0] for row in rows[:10]) or '（无标题）'
        raise ValueError('没有这个段：' + names)
    index, (head, _level, no, text) = picked
    nxt = rows[index + 1][0] if index + 1 < len(rows) else ''
    return {'exists': True, 'name': name, 'heading': head, 'line': no,
            'content': text[:20000], 'truncated': len(text) > 20000,
            'nextHeading': nxt, 'description': meta.get('description', '')}


def set_skill(name, content, root=None):
    """新建或整篇覆盖某技能的 SKILL.md。frontmatter 必备 name/description 且名实一致。"""
    name = _check_name(name)
    if not isinstance(content, str) or not content.strip():
        raise ValueError('content 必填：完整 SKILL.md 文本')
    size = len(content.encode('utf-8'))
    if size > MAX_SKILL_BYTES:
        raise ValueError('SKILL.md 超过 256KB 上限')
    if not content.startswith('---'):
        raise ValueError('SKILL.md 必须以 --- frontmatter 开头（含 name 与 description）')
    meta = _parse_frontmatter(content)
    missing = [k for k in ('name', 'description') if not str(meta.get(k) or '').strip()]
    if missing:
        raise ValueError('frontmatter 缺少字段: ' + ','.join(missing))
    if meta['name'] != name:
        raise ValueError(f'frontmatter name={meta["name"]!r} 与寻址技能名 {name!r} 不一致')
    path = _skill_dir(name, root)
    with _LOCK:
        base = _root(root)
        base.mkdir(parents=True, exist_ok=True)
        created = not (path / 'SKILL.md').is_file()
        path.mkdir(parents=True, exist_ok=True)
        tmp = path / f'.SKILL.md.tmp-{os.getpid()}-{int(time.time() * 1000)}'
        try:
            tmp.write_text(content, encoding='utf-8')
            os.replace(tmp, path / 'SKILL.md')
        except OSError:
            try:
                tmp.unlink()
            except OSError:
                pass
            raise
    return {'name': name, 'created': created, 'bytes': size,
            'description': meta['description']}


def delete_skill(name, confirm=None, root=None):
    """删除整个技能目录。confirm 必须逐字等于技能名，防误删。"""
    name = _check_name(name)
    if str(confirm or '').strip() != name:
        raise ValueError('confirm 必须逐字等于技能名（防误删）')
    path = _skill_dir(name, root)
    entry = path / 'SKILL.md'
    if not entry.is_file():
        raise FileNotFoundError(name)
    meta = _parse_frontmatter(_read(entry))
    with _LOCK:
        files = sum(1 for p in path.rglob('*') if p.is_file())
        shutil.rmtree(path)
    return {'name': name, 'deleted': True, 'files': files,
            'description': meta.get('description', '')}
