"""梦境报告（/api/v1/dreams）：每晚巩固班次写给用户看的那一页，独立于记忆根。

为什么单独一个目录：报告是叙述与指标，不是可检索的事实。放进 ~/AI/knowledge 会同时
污染检索、被 verify 当成记忆正文校验、还要在登记簿里占一行；放到 ~/AI/output/dreams
就只是文件，记忆检索看不见它，凌晨清理也不碰 output。

文件形态：`<日期>.md`，frontmatter 放当天指标（机器读），正文是给人读的叙述。
没有活干的日子也写一条「今夜无晋升」，时间线才连续。

边界：
- 写入只由提炼/巩固班次调用（本模块），AI 侧没有手改入口；
- 读取给管理面 App 与工具面 MCP（guard_dreams_*）各一条，只读；
- 日期一律 YYYY-MM-DD，路径不接受任何其它形状（目录穿越在入口就拒）。
"""
import datetime
import os
import pathlib
import re

from . import config

_DATE_RE = re.compile(r'^\d{4}-\d{2}-\d{2}$')
# frontmatter 里这几个键是数字指标，读时转成 int；其余一律按字符串
_METRIC_KEYS = ('sessions', 'memoryFiles', 'promoted', 'merged', 'superseded',
                'archived', 'disputed', 'clusters', 'health', 'elapsedSec')
MAX_BYTES = 512 * 1024


def root(base=None) -> pathlib.Path:
    return pathlib.Path(base or config.DREAM_ROOT)


def _valid_date(raw) -> str:
    text = str(raw or '').strip()
    if not _DATE_RE.match(text):
        raise ValueError('date 必须是 YYYY-MM-DD')
    try:
        datetime.date.fromisoformat(text)
    except ValueError:
        raise ValueError(f'date 不是合法日期: {text}') from None
    return text


def _parse(text):
    """frontmatter → (meta, body)。与记忆的解析同口径，但不 import memory（两边独立演化）。"""
    meta, body = {}, text
    if text.startswith('---'):
        parts = text.split('\n---', 2)
        if len(parts) >= 2:
            body = '\n---'.join(parts[1:]) if len(parts) > 2 else parts[1]
            for line in parts[0][3:].strip('\r\n').splitlines():
                m = re.match(r'([A-Za-z][A-Za-z0-9_-]*)\s*:\s*(.*)', line.strip())
                if m and m.group(2).strip():
                    meta[m.group(1)] = m.group(2).strip().strip('"\'')
    return meta, body.lstrip('\n')


def _metrics(meta):
    out = {}
    for key in _METRIC_KEYS:
        value = meta.get(key)
        if value in (None, ''):
            continue
        try:
            out[key] = int(value)
        except (TypeError, ValueError):
            out[key] = value
    return out


def summary_of(meta, body=''):
    """一行摘要：优先用 frontmatter 的 summary，其次正文首个非标题行，最后回指标组合。"""
    text = str(meta.get('summary') or '').strip()
    if text:
        return text
    for line in body.splitlines():
        line = line.strip().lstrip('>').strip()
        if line and not line.startswith('#') and not line.startswith('---'):
            return line[:120]
    parts = [f'{k}={v}' for k, v in _metrics(meta).items() if k in ('promoted', 'merged', 'archived')]
    return '，'.join(parts) or '无摘要'


def list_reports(limit=60, base=None):
    """按日期倒序的清单（不含正文）：date、summary、指标、字节数、更新时间。"""
    folder = root(base)
    rows = []
    if folder.is_dir():
        for path in folder.glob('*.md'):
            if not path.is_file() or not _DATE_RE.match(path.stem):
                continue
            try:
                stat = path.stat()
                if stat.st_size > MAX_BYTES:
                    continue
                text = path.read_text(encoding='utf-8', errors='replace')
            except OSError:
                continue
            meta, body = _parse(text)
            rows.append({'date': path.stem, 'summary': summary_of(meta, body),
                         'metrics': _metrics(meta), 'bytes': stat.st_size,
                         'updatedAt': datetime.datetime.fromtimestamp(stat.st_mtime)
                         .strftime('%Y-%m-%dT%H:%M:%S')})
    rows.sort(key=lambda r: r['date'], reverse=True)
    limit = max(1, min(int(limit or 60), 400))
    return {'ok': True, 'root': str(folder), 'count': len(rows), 'items': rows[:limit]}


def read(date, base=None):
    """某一天的整篇报告：frontmatter 指标拆出来，正文原样给 App 渲染。"""
    day = _valid_date(date)
    folder = root(base).resolve()
    path = (folder / f'{day}.md').resolve()
    try:
        path.relative_to(folder)
    except ValueError:
        raise ValueError('date 越出梦境根') from None
    if not path.is_file():
        raise FileNotFoundError(f'没有这一天（{day}）的梦境报告')
    text = path.read_text(encoding='utf-8', errors='replace')
    meta, body = _parse(text)
    return {'ok': True, 'date': day, 'summary': summary_of(meta, body),
            'metrics': _metrics(meta), 'markdown': text, 'body': body,
            'bytes': len(text.encode('utf-8'))}


def write(date, body, summary='', metrics=None, base=None):
    """写一份报告（同日期覆盖）；供提炼/巩固班次调用，AI 侧没有手改入口。

    报告里的指标是机械动作的产物，手写就等于把事实源搬到了别处，所以只由班次写。
    """
    day = _valid_date(date)
    folder = root(base)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f'{day}.md'
    metrics = {k: v for k, v in (metrics or {}).items() if k in _METRIC_KEYS and v is not None}
    lines = ['---', f'date: {day}']
    text = str(summary or '').replace('\n', ' ').strip()
    if text:
        lines.append(f'summary: {text[:200]}')
    for key in _METRIC_KEYS:
        if key in metrics:
            lines.append(f'{key}: {metrics[key]}')
    lines.append(f'updated: {datetime.date.today().isoformat()}')
    lines.append('---')
    content = '\n'.join(lines) + '\n\n' + str(body or '').strip() + '\n'
    # 先写临时文件再原子替换：班次中途被打断时读者不会看到半个文件
    tmp = path.with_suffix(f'.tmp-{os.getpid()}')
    tmp.write_text(content, encoding='utf-8')
    tmp.replace(path)
    return {'ok': True, 'date': day, 'file': str(path), 'bytes': len(content.encode('utf-8'))}
