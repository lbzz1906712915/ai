"""扩展工具（H5 插件）的资源清点与离线打包，供手机壳「扩展工具」页显示体积并下载。

边界：本模块只读 H5_ROOT 下的文件，服务器侧不写任何东西——打包在内存里生成 zip。
共享算法库（h5 根下以 `_` 开头的目录，如 _ort/_mp）被多个插件共同引用，单独清点，
手机端按"一份共享库 + 各插件本体"存，不按插件各复制一份。
插件名单的唯一真相源仍是 tool_manifest 登记表（带 h5 字段的条目），这里不硬编码目录名。
对外只通过控制面 /api/v1/h5/tools 与 /api/v1/h5/pull?plugin= 沟通（见 control.py）。
"""
import io
import pathlib
import re
import zipfile

from . import config, tool_manifest

# 打进去没意义的噪声文件：macOS 访达元数据
SKIP_NAMES = {'.DS_Store'}
# 只在这些文本文件里扫共享库引用（二进制里匹配 _xx/ 是噪声）
SCAN_SUFFIXES = {'.html', '.htm', '.js', '.mjs', '.css', '.json'}
# 引用写法：../_mp/vision_bundle.mjs 或 /_ort/ort.min.js
_DEP_RE = re.compile(r'(?:\.\./|/)(_[A-Za-z0-9_\-]+)/')


def _root() -> pathlib.Path:
    return pathlib.Path(config.H5_ROOT).resolve()


def _skip(p: pathlib.Path) -> bool:
    return p.name in SKIP_NAMES or p.name.startswith('._')


def shared_dirs():
    """h5 根下以 _ 开头的目录即共享算法库（新增 _xxx 自动纳入，不改代码）。"""
    root = _root()
    if not root.is_dir():
        return []
    return sorted(d.name for d in root.iterdir() if d.is_dir() and d.name.startswith('_'))


def plugin_names():
    """登记表里带 h5 字段的条目就是扩展工具插件目录名。

    2026-11-09 起只有真正需要往手机下发算法资源的插件才带 h5 字段：
    TTS 已改成 App 原生页（清单 core 条目）；股票不做 App 入口（接口只给 AI 用），也不登记 h5。
    """
    return [t['h5'] for t in tool_manifest.tools() if t.get('h5')]


def _dir_stats(d: pathlib.Path):
    files, total = 0, 0
    if not d.is_dir():
        return files, total
    for p in d.rglob('*'):
        if not p.is_file() or _skip(p):
            continue
        files += 1
        total += p.stat().st_size
    return files, total


def _deps(name, all_shared):
    """扫插件正文里的路径引用，找出它用到哪些共享库（只认确实存在的目录）。"""
    d = _root() / name
    used = set()
    if d.is_dir():
        for p in d.rglob('*'):
            if not p.is_file() or _skip(p) or p.suffix.lower() not in SCAN_SUFFIXES:
                continue
            try:
                text = p.read_text(encoding='utf-8', errors='ignore')
            except OSError:
                continue
            for m in _DEP_RE.findall(text):
                if m in all_shared:
                    used.add(m)
    return sorted(used)


def _dir_version(d: pathlib.Path):
    """插件本体的内容指纹：排序路径逐个喂 relpath+NUL+文件内容，SHA-256 十六进制。

    App 端对本机副本跑同一条算法（MainActivity.h5LocalVersion），指纹对不上
    ＝电脑端有新版本，扩展列表给「更新」按钮。只算插件本体，共享库不掺和——
    共享库被多个插件共用，它变了不该逼所有插件都显示更新。"""
    import hashlib
    h = hashlib.sha256()
    if not d.is_dir():
        return ''
    for p in sorted(d.rglob('*'), key=lambda p: p.relative_to(d).as_posix()):
        if not p.is_file() or _skip(p):
            continue
        h.update(p.relative_to(d).as_posix().encode('utf-8'))
        h.update(b'\0')
        try:
            h.update(p.read_bytes())
        except OSError:
            return ''
    return h.hexdigest()


def manifest():
    """每个插件的体积 + 内容指纹 + 它依赖的共享库，外加共享库被谁共用（同一份统计口径给 App 和自述用）。"""
    all_shared = shared_dirs()
    stats_shared = {s: _dir_stats(_root() / s) for s in all_shared}
    used_by = {s: [] for s in all_shared}
    items = []
    for t in tool_manifest.tools():
        name = t.get('h5')
        if not name:
            continue
        files, size = _dir_stats(_root() / name)
        deps = _deps(name, all_shared)
        for s in deps:
            used_by[s].append(name)
        shared_bytes = sum(stats_shared[s][1] for s in deps)
        items.append({'plugin': name, 'id': t['id'], 'name': t['name'],
                      'description': t.get('description', ''), 'icon': t.get('icon', ''),
                      'files': files, 'bytes': size, 'shared': deps,
                      'sharedBytes': shared_bytes, 'totalBytes': size + shared_bytes,
                      'version': _dir_version(_root() / name)})
    shared = [{'name': s, 'files': stats_shared[s][0], 'bytes': stats_shared[s][1],
               'usedBy': used_by[s]} for s in all_shared]
    return {'items': items, 'shared': shared}


def bundle(name):
    """把插件本体与它用到的共享库打成一个 zip。

    条目路径与 /h5/ 的 URL 路径完全一致（`finger/index.html`、`_mp/wasm/…`），
    手机端按路径原样落盘即可离线加载，不需要额外映射表。
    返回 (zip 字节, 文件数)；目录不存在返回 (None, 0)。
    """
    all_shared = shared_dirs()
    root = _root()
    target = root / name
    if not name or '/' in name or '..' in name or not target.is_dir():
        return None, 0
    buf = io.BytesIO()
    count = 0
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        for rel in [name] + _deps(name, all_shared):
            d = root / rel
            if not d.is_dir():
                continue
            for f in sorted(d.rglob('*')):
                if not f.is_file() or _skip(f):
                    continue
                z.write(f, f.relative_to(root).as_posix())
                count += 1
    return buf.getvalue(), count
