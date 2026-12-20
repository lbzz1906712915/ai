#!/usr/bin/env python3
"""Git 资产同步：一次调用完成盘点 / 提交 / 推送 / 核对，输出单个 JSON。

默认只读盘点；`--apply` 才提交并推送（调用方须已获用户明确授权）。
安全边界全部是本地判定，不做任何网络探测：
- origin 必须属于 OWNER，否则 blocked；
- 只对**新增**文件做高置信密钥内容检查（私钥头、GitHub token、AWS key），命中即 blocked，`--force` 可越过；
- 已跟踪文件的改动不触发密钥检查（凭据仓库的日常更新不该被反复拦）。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

OWNER = 'lbzz1906712915'
AI_ROOT = Path.home() / 'AI'
# 别名表只放"本机确实是独立 Git 仓库"的名字。Project 下的独立工程各自有仓库，
# 不再作为 AI 仓库的子目录纳管；再要纳管新仓库就加一行别名，
# 或者调用时直接传绝对路径。
ALIASES = {
    'ai': AI_ROOT,
    'agent': AI_ROOT / 'Project' / 'agent',
}
SECRET_PATTERNS = (
    re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY-----'),
    re.compile(r'\b(ghp|gho|ghs|github_pat)_[A-Za-z0-9_]{20,}\b'),
    re.compile(r'\bAKIA[0-9A-Z]{16}\b'),
    re.compile(r'\bxox[baprs]-[A-Za-z0-9-]{20,}\b'),
)
SCAN_LIMIT = 400_000  # 单个新增文件最多读 400KB
# 每日自动推送（--daily）：按顶层目录分几条提交，注释机械生成，不调模型。
DAILY_MAX_FILE_BYTES = 100 * 1024 * 1024   # GitHub 单文件硬上限，超了推上去也会被拒
DAILY_LIST_MAX = 15                        # 注释正文最多列这么多文件名
GROUP_LABELS = {'__root__': '根目录'}
# 备份类改动一律不提交（技能约定：全量提交，仅排除备份）。判定必须偏保守：宁可放过一个
# 漏网的备份件，也不能把正式源码卡在本地——2026-09-21 就因"路径含 backup 整词"误退过
# 测试文件。所以源码类文件名一律不算备份。
BACKUP_SUFFIXES = ('.bak', '.backup', '.old', '.save', '.orig', '.rej', '~')
SOURCE_EXTS = ('.py', '.js', '.mjs', '.cjs', '.ts', '.tsx', '.jsx', '.css', '.scss', '.html',
               '.sh', '.md', '.txt', '.json', '.yaml', '.yml', '.toml', '.ini', '.kt', '.kts',
               '.java', '.swift', '.go', '.rs', '.rb', '.sql', '.pyi')


def is_backup(path: str) -> bool:
    lowered = path.lower()
    if lowered.endswith(BACKUP_SUFFIXES):
        return True
    parts = lowered.split('/')
    if any(seg in ('backup', 'backups') for seg in parts[:-1]):  # 备份目录里的一切
        return True
    leaf = Path(parts[-1])
    stem, ext = leaf.stem, leaf.suffix
    if ext in SOURCE_EXTS:
        return False
    return stem == 'backup' or stem.endswith('backup') or 'backup' in stem


def git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(['git', *args], cwd=str(repo), text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)


def resolve(spec: str) -> tuple[str, Path | None, str]:
    """返回 (名称, 路径, 错误)。别名表优先，其次接受绝对路径；目录不存在一律 skipped。"""
    if spec in ALIASES:
        path = ALIASES[spec]
        return spec, (path if path.is_dir() else None), ('' if path.is_dir() else '目录不存在')
    path = Path(os.path.expanduser(spec))
    if path.is_absolute() or spec.startswith('.'):
        return path.name, (path if path.is_dir() else None), ('' if path.is_dir() else '目录不存在')
    return spec, None, '未知仓库别名'


def scan_new_secrets(repo: Path, paths: list[str]) -> list[str]:
    hits = []
    for rel in paths:
        f = repo / rel
        try:
            if not f.is_file() or f.stat().st_size > SCAN_LIMIT:
                continue
            blob = f.read_bytes()
        except OSError:
            continue
        if b'\0' in blob[:4096]:
            continue
        text = blob.decode('utf-8', 'ignore')
        if any(p.search(text) for p in SECRET_PATTERNS):
            hits.append(rel)
    return hits


def _preflight(name: str, repo: Path, item: dict) -> str:
    """仓库闸门：目录、分支、origin 归属。通过返回 branch，不通过把原因写进 item 并返回 ''。"""
    if not (repo / '.git').exists():
        item['reason'] = '不是 Git 仓库'
        return ''
    branch = git(repo, 'branch', '--show-current').stdout.strip()
    item['branch'] = branch
    if not branch:
        item['reason'] = '当前不在可推送分支（游离 HEAD）'
        return ''
    remote = git(repo, 'remote', 'get-url', 'origin').stdout.strip()
    item['remote'] = remote
    tail = f'{OWNER}/{name}.git'
    if not remote.rstrip('/').endswith(tail) and f'{OWNER}/' not in remote:
        item['status'] = 'blocked'
        item['reason'] = f'origin 不属于 {OWNER}，拒绝推送'
        return ''
    return branch


def _changed_paths(repo: Path) -> tuple[list[str], list[str]]:
    """工作区改动（含未跟踪）与其中的新增文件。"""
    records = git(repo, 'status', '--porcelain=v1', '-z', '--untracked-files=all').stdout.split('\0')
    changed, added, index = [], [], 0
    while index < len(records):
        record = records[index]
        index += 1
        if not record:
            continue
        code, path = record[:2], record[3:]
        changed.append(path)
        if 'A' in code or '?' in code:
            added.append(path)
        if code[0] in {'R', 'C'}:  # 重命名/复制的后一条是原路径
            index += 1
    return changed, added


def group_of(rel: str) -> str:
    """提交分组：Project/<子项目> 各自一组，其余按顶层目录一组，根目录文件单独一组。"""
    parts = rel.split('/')
    if len(parts) == 1:
        return '__root__'
    if parts[0] == 'Project' and len(parts) > 2:
        return f'Project/{parts[1]}'
    return parts[0]


def commit_message(group: str, files: list[str], shortstat: str = '') -> str:
    """机械注释：目录 + 文件数 + 文件清单（超长只给"另有 N 个"）+ 改动统计。"""
    label = GROUP_LABELS.get(group, group)
    lines = [f'chore(auto): 同步 {label}（{len(files)} 个文件）', '']
    lines += [f'- {rel}' for rel in files[:DAILY_LIST_MAX]]
    if len(files) > DAILY_LIST_MAX:
        lines.append(f'- 另有 {len(files) - DAILY_LIST_MAX} 个文件')
    if shortstat:
        lines += ['', shortstat]
    return '\n'.join(lines)[:2000]


def _ahead(repo: Path, branch: str) -> int:
    counts = git(repo, 'rev-list', '--left-right', '--count', f'origin/{branch}...HEAD')
    if counts.returncode:
        return 0
    try:
        return int(counts.stdout.split()[1])
    except (IndexError, ValueError):
        return 0


def daily(name: str, repo: Path, force: bool = False) -> dict:
    """每日自动推送：按顶层目录分几条提交，最后一次推送；无改动但有未推提交时只补推送。"""
    item: dict = {'repo': name, 'path': str(repo), 'status': 'failed', 'warnings': []}
    branch = _preflight(name, repo, item)
    if not branch:
        return item

    changed, added = _changed_paths(repo)
    item['count'] = len(changed)
    ahead = _ahead(repo, branch)
    item['ahead'] = ahead

    if changed:
        big = [rel for rel in changed
               if (repo / rel).is_file() and (repo / rel).stat().st_size > DAILY_MAX_FILE_BYTES]
        if big:
            item['status'] = 'blocked'
            item['reason'] = '有文件超过 GitHub 单文件上限 100MB，先移出仓库再推'
            item['bigPaths'] = big
            return item
        if not force:
            hits = scan_new_secrets(repo, added)
            if hits:
                item['status'] = 'blocked'
                item['reason'] = '新增文件含高置信密钥特征'
                item['secretPaths'] = hits
                return item
        if not (git(repo, 'config', 'user.email').stdout.strip()):
            item['status'] = 'blocked'
            item['reason'] = '仓库未配置 user.email'
            return item

        # 先整体入暂存区再按路径提交：`git add -- 已删路径`（父目录都删掉了）会 pathspec
        # 报错，只有 `add -A` 全量入池才不怕删除；分组靠 `commit -- <paths>` 切。
        add = git(repo, 'add', '-A')
        if add.returncode:
            item['reason'] = f'add 失败：{(add.stderr or add.stdout).strip()[:300]}'
            return item
        backups = [rel for rel in changed if is_backup(rel)]
        if backups:
            git(repo, 'reset', '-q', '--', *backups)
            item['excluded'] = backups

        groups: dict[str, list[str]] = {}
        for rel in changed:
            if rel not in backups:
                groups.setdefault(group_of(rel), []).append(rel)
        # 每组只提交暂存区里的内容：按路径提交（`commit -- <paths>`）读的是工作区，
        # 已跟踪文件被新加的忽略规则盖住后又还在磁盘上时，git 认为这组"无改动可提交"，
        # 整条推送当场中断——而"把它们从仓库删掉"恰恰要靠这次提交落地。
        # 做法：先把其他组 reset 回 HEAD，只留本组在暂存区，提交完再把完整暂存区原样放回。
        index_path = repo / git(repo, 'rev-parse', '--git-path', 'index').stdout.strip()
        snapshot = index_path.read_bytes()
        commits = []
        for group in sorted(groups):
            paths = set(groups[group])
            others = [rel for rel in changed if rel not in paths]
            if others:
                git(repo, 'reset', '-q', '--', *others)
            staged = [rel for rel in git(repo, 'diff', '--cached', '--name-only', '-z').stdout.split('\0')
                      if rel]
            if not staged:
                index_path.write_bytes(snapshot)
                continue
            shortstat = git(repo, 'diff', '--cached', '--shortstat').stdout.strip()
            commit = git(repo, 'commit', '-m', commit_message(group, staged, shortstat))
            index_path.write_bytes(snapshot)  # 提交失败也要放回，别把别的组的暂存留在半路
            if commit.returncode:
                item['reason'] = f'commit 失败：{(commit.stderr or commit.stdout).strip()[:300]}'
                return item
            commits.append({'group': group,
                            'commit': git(repo, 'rev-parse', '--short', 'HEAD').stdout.strip(),
                            'files': len(staged)})
        if not commits:
            item['status'] = 'clean'
            item['reason'] = '无可提交改动（全部被忽略）'
            return item
        item['commits'] = commits

    if not changed and not ahead:
        item['status'] = 'clean'
        item['reason'] = '无改动'
        return item

    push = git(repo, 'push', '-u', 'origin', 'HEAD')
    if push.returncode:
        item['status'] = 'failed'
        item['stage'] = 'push'
        item['reason'] = (push.stderr or push.stdout).strip()[-400:]
        return item
    left = git(repo, 'rev-list', '--count', f'origin/{branch}..HEAD').stdout.strip()
    item['synced'] = left == '0'
    item['status'] = 'pushed' if item['synced'] else 'failed'
    if not item['synced']:
        item['reason'] = f'推送后仍有 {left} 个提交未同步'
    return item


def _push(repo: Path, branch: str, item: dict) -> dict:
    """推送当前 HEAD 并回读是否同步；已有未推提交或新仓库首推都走这里。"""
    push = git(repo, 'push', '-u', 'origin', 'HEAD')
    if push.returncode:
        item['status'] = 'failed'
        item['stage'] = 'push'
        item['reason'] = (push.stderr or push.stdout).strip()[-400:]
        return item
    left = git(repo, 'rev-list', '--count', f'origin/{branch}..HEAD').stdout.strip()
    item['synced'] = left == '0'
    item['status'] = 'pushed' if item['synced'] else 'failed'
    if not item['synced']:
        item['reason'] = f'推送后仍有 {left} 个提交未同步'
    return item


def inspect(name: str, repo: Path, apply: bool, force: bool, message: str) -> dict:
    item: dict = {'repo': name, 'path': str(repo), 'status': 'failed', 'warnings': []}
    branch = _preflight(name, repo, item)
    if not branch:
        return item

    changed, added = _changed_paths(repo)
    item['changed'] = changed
    item['count'] = len(changed)

    counts = git(repo, 'rev-list', '--left-right', '--count', f'origin/{branch}...HEAD')
    if counts.returncode == 0:
        behind, ahead = (int(x) for x in counts.stdout.split())
        item.update(ahead=ahead, behind=behind)
    else:
        # 新仓库还没有 origin/<branch>：本地提交全部算待推，否则空目录会误判 clean。
        ahead = int(git(repo, 'rev-list', '--count', 'HEAD').stdout.strip() or 0)
        item['ahead'] = ahead
        item['upstream'] = f'origin/{branch} 不存在，推送时以 -u 建立'

    if not apply:
        item['status'] = 'ready' if (changed or ahead) else 'clean'
        backups = [p for p in changed if is_backup(p)]
        if backups:
            item['excluded'] = backups
        return item

    if not changed:
        if not ahead:
            item['status'] = 'clean'
            item['reason'] = '无改动'
            return item
        return _push(repo, branch, item)

    if not force:
        hits = scan_new_secrets(repo, added)
        if hits:
            item['status'] = 'blocked'
            item['reason'] = '新增文件含高置信密钥特征'
            item['secretPaths'] = hits
            return item

    add = git(repo, 'add', '-A')
    if add.returncode:
        item['reason'] = f'add 失败：{add.stderr.strip()}'
        return item
    backups = [p for p in changed if is_backup(p)]
    if backups:
        git(repo, 'reset', '-q', '--', *backups)
        item['excluded'] = backups
    staged = [p for p in git(repo, 'diff', '--cached', '--name-only', '-z').stdout.split('\0') if p]
    if not staged:
        item['status'] = 'clean'
        item['reason'] = '无可提交改动（全部被忽略）'
        return item
    item['staged'] = len(staged)

    if not (git(repo, 'config', 'user.email').stdout.strip()):
        item['status'] = 'blocked'
        item['reason'] = '仓库未配置 user.email'
        return item
    commit = git(repo, 'commit', '-m', message)
    if commit.returncode:
        item['reason'] = f'commit 失败：{(commit.stderr or commit.stdout).strip()[:300]}'
        return item
    item['commit'] = git(repo, 'rev-parse', '--short', 'HEAD').stdout.strip()

    return _push(repo, branch, item)


def main() -> int:
    parser = argparse.ArgumentParser(description='Git 资产盘点与推送（输出 JSON）')
    parser.add_argument('--repos', required=True, help='逗号分隔：仓库别名（ai）或绝对路径')
    parser.add_argument('--message', default='', help='提交信息；--apply 时必填')
    parser.add_argument('--apply', action='store_true', help='提交并推送（默认只盘点）')
    parser.add_argument('--daily', action='store_true',
                        help='每日自动推送：按顶层目录分几条提交，注释机械生成，一次推送')
    parser.add_argument('--force', action='store_true', help='越过新增密钥检查')
    args = parser.parse_args()

    if args.apply and not args.message.strip():
        print(json.dumps({'ok': False, 'error': '--apply 需要 --message'}, ensure_ascii=False))
        return 2

    results = []
    for spec in [s.strip() for s in args.repos.split(',') if s.strip()]:
        name, path, err = resolve(spec)
        if path is None:
            results.append({'repo': name, 'status': 'skipped', 'reason': err})
            continue
        if args.daily:
            results.append(daily(name, path, args.force))
            continue
        results.append(inspect(name, path, args.apply, args.force, args.message.strip()))

    tally: dict[str, int] = {}
    for r in results:
        tally[r['status']] = tally.get(r['status'], 0) + 1
    ok = all(r['status'] in {'ready', 'clean', 'pushed', 'skipped'} for r in results)
    print(json.dumps({'ok': ok, 'apply': bool(args.apply or args.daily), 'daily': bool(args.daily),
                      'repos': results, 'summary': tally}, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
