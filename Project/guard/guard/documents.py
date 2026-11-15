"""「文档」页的数据源：~/AI/assets/Document 下的 Markdown 即板块（2026-11-13 用户定）。

边界：本模块只读该目录，不写、不缓存、不解析 Markdown——App 拿到原文自己渲染。
接口清单不是文件板块，仍由 /api/v1/api-docs 提供；这里只负责"有哪些文件板块、各是什么"。
新增板块只需往目录里丢一个 .md（第一行 `# 标题` 决定 App 显示的板块名），
不需要改代码、也不需要重装 App。
"""
import pathlib
import re
import time

from . import config

MAX_BYTES = 512 * 1024   # 单份文档上限：手机上整篇塞进内存渲染，超了就是写错了
_ID = re.compile(r'^[0-9A-Za-z\u4e00-\u9fa5][0-9A-Za-z\u4e00-\u9fa5 ._\-]*$')


def root() -> pathlib.Path:
    return pathlib.Path(config.DOCUMENT_ROOT)


def _title(text: str, fallback: str) -> str:
    for line in text.splitlines():
        line = line.strip()
        if line.startswith('# '):
            return line[2:].strip() or fallback
    return fallback


def _iso(mtime: float) -> str:
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(mtime))


def sections():
    """目录里的文档板块清单（按文件名排序，`_` 开头视为草稿不列出）。"""
    folder = root()
    items = []
    if folder.is_dir():
        for path in sorted(folder.glob('*.md')):
            name = path.name
            if name.startswith('_') or name.startswith('.'):
                continue
            try:
                text = path.read_text(encoding='utf-8', errors='replace')
                stat = path.stat()
            except OSError:
                continue
            items.append({'id': path.stem, 'title': _title(text, path.stem),
                          'bytes': stat.st_size, 'updatedAt': _iso(stat.st_mtime)})
    return {'ok': True, 'root': str(folder), 'sections': items}


def read(doc_id):
    """读一份文档板块的 Markdown 原文；id 只允许目录内文件名，拒绝任何路径穿越。"""
    doc_id = (doc_id or '').strip()
    if not doc_id or doc_id.startswith('_') or not _ID.match(doc_id):
        raise ValueError('bad-id')
    folder = root().resolve()
    path = (folder / f'{doc_id}.md').resolve()
    if path.parent != folder or not path.is_file():
        raise ValueError('not-found')
    if path.stat().st_size > MAX_BYTES:
        raise ValueError('too-large')
    text = path.read_text(encoding='utf-8', errors='replace')
    return {'ok': True, 'id': doc_id, 'title': _title(text, doc_id), 'markdown': text,
            'bytes': len(text.encode('utf-8'))}
