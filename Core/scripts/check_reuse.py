#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""复用与分层的机械闸门（README「复用与封装（硬规则）」的落地检查）。

只做四件可机械判定的事，不做代码风格评审：

1. 重复实现：跨文件比对函数体指纹。指纹分两级——
   - exact：去掉 docstring 后的 AST 完全一致；
   - shape：常量与标识符全部归一后一致（抓"复制过去改了 UA/地址/变量名"的副本）。
   shape 级只在函数体语句数 ≥ SHAPE_MIN_STMTS 时报告，避免把三行小函数全判成重复。
2. 层级越界：services/ 只做业务，不许 import subprocess / fastapi / http.server；ports/ 不许 import fastapi。
3. 输出纪律：guard/ 里禁止 print(（调试入口白名单例外）。
4. 字面量：guard/ 里禁止硬编码 IPv4 与端口（config.py 允诺承载默认值）。

历史遗留用基线文件吸收：首次运行或 --update-baseline 时把当前问题写成基线，
之后只有"新增"的问题才报红退出。这样重构期间不会因为旧账无法提交。

用法：
    python3 scripts/check_reuse.py                 # 只报新增问题
    python3 scripts/check_reuse.py --update-baseline
    python3 scripts/check_reuse.py --all           # 连基线一起打印
"""
import argparse
import ast
import hashlib
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
PKG = ROOT / 'guard'
BASELINE = ROOT / 'scripts' / 'reuse-baseline.txt'

SHAPE_MIN_STMTS = 6
PRINT_WHITELIST = {'opencode_bridge.py'}
LITERAL_WHITELIST = {'config.py'}
LAYER_RULES = {
    'services': (('subprocess', 'fastapi', 'http.server'), 'services/ 只做业务：外部世界走 ports/'),
    'ports': (('fastapi', 'http.server'), 'ports/ 是出站适配器，不承载 HTTP 框架'),
}
# 排除「字母/数字.数字」这种版本号：UA 里的 Chrome/120.0.0.0 是版本号，不是地址；
# 但 http://127.0.0.1 这类 URL 里的地址必须照报，所以只看斜杠前是不是字母
IPV4_RE = re.compile(r'(?<![A-Za-z]/)(?<![\w.-])(?:\d{1,3}\.){3}\d{1,3}(?![\w.-])')
PORT_RE = re.compile(r'["\'](?:127\.0\.0\.1|0\.0\.0\.0|localhost):(\d{2,5})["\']|\bport\s*=\s*(\d{4,5})\b')


class _Normalize(ast.NodeTransformer):
    """常量与标识符归一：只保留结构，用来抓"换了字面量的副本"。"""

    def visit_Constant(self, node):
        return ast.copy_location(ast.Constant(value='_'), node)

    def visit_Str(self, node):  # py3.9 兼容分支（3.8+ 已并入 Constant，留作兜底）
        return ast.copy_location(ast.Constant(value='_'), node)

    def visit_Name(self, node):
        return ast.copy_location(ast.Name(id='_', ctx=node.ctx), node)

    def visit_arg(self, node):
        node.arg = '_'
        node.annotation = None
        return node


def _strip_docstring(node):
    body = list(node.body)
    if body and isinstance(body[0], ast.Expr):
        first = body[0].value
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            body = body[1:]
    return body


def _fingerprint(fn, normalize):
    clone = ast.parse(ast.unparse(fn)).body[0]
    clone.body = _strip_docstring(clone)
    if normalize:
        clone = _Normalize().visit(clone)
        clone = ast.fix_missing_locations(clone)
    return hashlib.sha1(ast.dump(clone, annotate_fields=False).encode()).hexdigest()[:16], len(clone.body)


def _iter_functions(tree):
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield node


def scan_duplicates():
    exact, shape = {}, {}
    for path in sorted(PKG.rglob('*.py')):
        if path.name == '__init__.py':
            continue
        try:
            tree = ast.parse(path.read_text(encoding='utf-8'))
        except SyntaxError as exc:
            yield ('syntax', f'{path.relative_to(ROOT)}:{exc.lineno} 语法错误: {exc.msg}')
            continue
        for fn in _iter_functions(tree):
            if len(_strip_docstring(fn)) < 3:
                continue  # 太短的函数不参与（属性访问器、一行包装）
            f_e, _ = _fingerprint(fn, normalize=False)
            f_s, stmts = _fingerprint(fn, normalize=True)
            rel = path.relative_to(ROOT)
            exact.setdefault(f_e, []).append(f'{rel}:{fn.lineno} {fn.name}')
            if stmts >= SHAPE_MIN_STMTS:
                shape.setdefault(f_s, []).append(f'{rel}:{fn.lineno} {fn.name}')

    for group in exact.values():
        if len(group) > 1:
            yield ('dup-exact', f'完全相同的实现 {len(group)} 份：' + ' | '.join(group))
    for group in shape.values():
        if len(group) > 1:
            yield ('dup-shape', f'同一结构复制 {len(group)} 份（仅字面量/变量名不同）：' + ' | '.join(group))


def scan_layers():
    for layer, (banned, reason) in LAYER_RULES.items():
        base = PKG / layer
        if not base.exists():
            continue
        for path in sorted(base.rglob('*.py')):
            text = path.read_text(encoding='utf-8')
            for mod in banned:
                if re.search(rf'^\s*(?:import|from)\s+{re.escape(mod)}\b', text, re.M):
                    yield ('layer', f'{path.relative_to(ROOT)} 引用了 {mod} —— {reason}')


def scan_prints():
    for path in sorted(PKG.rglob('*.py')):
        rel = path.relative_to(ROOT)
        if path.name in PRINT_WHITELIST or path.name == '__init__.py':
            continue
        for lineno, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
            if re.match(r'\s*print\(', line):
                yield ('print', f'{rel}:{lineno} guard/ 内禁止 print，返回结构化结果由 api/ 层输出')


def scan_literals():
    for path in sorted(PKG.rglob('*.py')):
        rel = path.relative_to(ROOT)
        if path.name in LITERAL_WHITELIST:
            continue
        text = path.read_text(encoding='utf-8')
        # 注释、docstring 不算：按行剔除 # 之后的部分，只查代码行
        for lineno, line in enumerate(text.splitlines(), 1):
            code = line.split('#', 1)[0]
            for match in IPV4_RE.finditer(code):
                yield ('literal-ip', f'{rel}:{lineno} 硬编码地址 {match.group(0)}，提到 config')
            if PORT_RE.search(code):
                yield ('literal-port', f'{rel}:{lineno} 硬编码端口，提到 config')


def collect():
    issues = []
    for item in list(scan_duplicates()) + list(scan_layers()) + list(scan_prints()) + list(scan_literals()):
        issues.append(f'{item[0]}\t{item[1]}')
    return sorted(set(issues))


def load_baseline():
    if not BASELINE.exists():
        return set()
    return {line.strip() for line in BASELINE.read_text(encoding='utf-8').splitlines() if line.strip()}


def main(argv=None):
    parser = argparse.ArgumentParser(description='复用与分层闸门')
    parser.add_argument('--update-baseline', action='store_true', help='把当前问题写成基线')
    parser.add_argument('--all', action='store_true', help='连基线一起打印')
    args = parser.parse_args(argv)

    issues = collect()
    if args.update_baseline or not BASELINE.exists():
        BASELINE.write_text('\n'.join(issues) + ('\n' if issues else ''), encoding='utf-8')
        print(f'已写入基线 {BASELINE.relative_to(ROOT)}：{len(issues)} 条历史问题')
        return 0

    baseline = load_baseline()
    new = [i for i in issues if i not in baseline]
    stale = [i for i in baseline if i not in issues]
    if args.all:
        for item in issues:
            print(('  ' if item in baseline else '! ') + item)
    if stale:
        print(f'基线里 {len(stale)} 条已修好，跑 --update-baseline 清账（不阻塞）')
    if new:
        print(f'\n新增问题 {len(new)} 条（必须修）：')
        for item in new:
            print(f'  ! {item}')
        return 1
    print(f'复用闸门通过：{len(issues)} 条历史问题在基线内，无新增')
    return 0


if __name__ == '__main__':
    sys.exit(main())
