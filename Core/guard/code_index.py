"""代码检索：按关键词在仓库源码里定位到「哪个文件、哪几行」（`search` 的 code 源）。

存在的理由：agent 侧的定位规则是「先按关键词检索到具体文件，再读那一个文件」。
没有代码检索时这条规则做不到——只能靠人维护一份逐文件索引，索引一过时就误导人。
索引由本模块从文件系统现算：扫一遍约 10 MB 源码，首次 100~300 ms，之后按 mtime 增量复用。

边界：
- 只读，不改文件；只认文本类源码后缀，二进制与超大文件跳过。
- 禁扫区（运行时、状态、编译产物、依赖、其他会话库）一律不进索引。
- 词与词之间是 AND：所有词都要在该文件里出现（路径或正文任一处）才算命中，文件级去重。
- 一个文件只回一条命中，附命中的行号，让调用方直接读那一段而不是整份文件。
"""
import os
import pathlib
import re

from . import config

# 扫哪些顶层目录（相对 AI_ROOT）；产品源码、agent 配置与脚本技能都在这里
ROOTS = ('Core', 'agents', 'Project', 'assets/skill')
# 禁扫区与噪声目录：编译产物、依赖、缓存、运行时、状态、其他会话库
SKIP_DIRS = frozenset({
    'node_modules', 'build', 'dist', 'target', '.venv', '.venv314s', '__pycache__',
    '.pytest_cache', '.gradle', '.git', '.tmp', 'runtime', 'state', 'dl', 'logs',
    '_ort', 'storages', 'profiles', 'api-logs', 'env-cache', 'site-packages',
})
SUFFIXES = frozenset({
    '.py', '.kt', '.kts', '.java', '.ts', '.tsx', '.js', '.jsx', '.mjs', '.vue', '.svelte',
    '.go', '.rs', '.swift', '.c', '.h', '.cpp', '.hpp', '.cs', '.rb', '.php', '.sh',
    '.yaml', '.yml', '.json', '.toml', '.gradle', '.sql', '.css', '.scss', '.html',
})
MAX_FILE_BYTES = 400_000     # 单文件上限：再大就是数据文件，不是源码
MAX_LINES_PER_FILE = 6       # 一个文件最多报几处命中
LINE_MAX = 200               # 单行回多长（压缩过的产物一行几万字，截断免得挤掉别的）

# 定义行：搜符号名时，`def build_gateway(` 比测试里那句 `code_index.search(['build_gateway'])`
# 更该排前面。只认常见的定义写法，判不出来就按普通命中算。
_DEFINITION = re.compile(
    r'^\s*(?:'
    r'def|class|async\s+def'                                  # Python
    r'|fun|func|function|interface|object|struct|enum|impl|type'  # Kotlin/TS/Go/Rust…
    r'|(?:public|private|protected|internal|static|final|override|suspend|export|const|let|var)\s'
    r'|@'                                                     # 注解
    r')')
# 测试与自测脚本：命名里带这些的一般是断言别人，不是被找的实现
_TEST_PATH = re.compile(r'(^|/)(tests?|__tests__)/|(^|/)test_[^/]*\.py$|_test\.\w+$|\.test\.\w+$'
                        r'|\.spec\.\w+$|selftest', re.I)

# path -> (mtime_ns, size, text or None)；None 表示读不了，本进程内不再重试
_CACHE = {}


def _roots():
    base = pathlib.Path(config.AI_ROOT)
    return [base / name for name in ROOTS]


def _iter_files():
    for root in _roots():
        if not root.is_dir():
            continue
        for dir_path, dirs, names in os.walk(root):
            dirs[:] = sorted(d for d in dirs
                             if d not in SKIP_DIRS and not d.startswith('.'))
            for name in sorted(names):
                path = pathlib.Path(dir_path) / name
                if path.suffix.lower() not in SUFFIXES:
                    continue
                try:
                    if path.stat().st_size > MAX_FILE_BYTES:
                        continue
                except OSError:
                    continue
                yield path


def _relative(path):
    base = pathlib.Path(config.AI_ROOT)
    try:
        return path.relative_to(base).as_posix()
    except ValueError:
        return path.as_posix()


def _load(path):
    """读正文；按 (mtime, size) 缓存，改过的文件下次检索自动重读。"""
    rel = _relative(path)
    try:
        stat = path.stat()
    except OSError:
        return None
    key = (stat.st_mtime_ns, stat.st_size)
    cached = _CACHE.get(rel)
    if cached and cached[0] == key:
        return cached[1]
    try:
        text = path.read_text(encoding='utf-8')
    except (OSError, UnicodeDecodeError):
        _CACHE[rel] = (key, None)
        return None
    _CACHE[rel] = (key, text)
    return text


def search(terms, limit=20):
    """按词定位文件：返回 `[{path, subtitle, snippet, body, lines, score}]`。

    每个词都要出现（路径或正文任一处，AND）；文件名带词的文件排前面，
    其次按命中行数。`body` 是带行号的那几行，够判断这段代码是不是要找的。
    """
    terms = [term.lower() for term in terms or () if term.strip()]
    if not terms:
        return []
    out = []
    for path in _iter_files():
        text = _load(path)
        if text is None:
            continue
        rel = _relative(path)
        low_rel = rel.lower()
        if not all(term in low_rel or term in text.lower() for term in terms):
            continue
        # 命中行：先一次性小写化整个文件，免得对每行重复 str.lower
        found = []
        for number, line in enumerate(text.splitlines(), start=1):
            low = line.lower()
            if any(term in low for term in terms):
                found.append((number, line.strip()[:LINE_MAX]))
                if len(found) >= MAX_LINES_PER_FILE:
                    break
        path_hits = sum(1 for term in terms if term in low_rel)
        # 分三档：路径就带词（最可能是要找的模块）> 有定义行 > 只在正文里被提到
        defined = sum(1 for _, line in found if _DEFINITION.match(line))
        score = 40 * path_hits + 12 * min(defined, 3) + min(len(found), 10)
        if _TEST_PATH.search(rel):
            # 降权但不判死：要找的有时就是测试，只是不该压过实现
            score = max(score - 15, 1)
        if not found and not path_hits:
            continue
        out.append({
            'path': rel,
            'snippet': found[0][1] if found else '',
            'lines': [number for number, _ in found],
            'subtitle': ('行 ' + '、'.join(str(number) for number, _ in found)
                         if found else '仅路径命中'),
            'body': '\n'.join(f'{number}: {line}' for number, line in found),
            'score': score,
        })
    out.sort(key=lambda item: (-item['score'], item['path']))
    return out[:max(1, limit)]


def clear_cache():
    _CACHE.clear()
