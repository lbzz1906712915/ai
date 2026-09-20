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
AI_ROOT = Path.home() / 'Library' / 'Application Support' / 'DeepSeekHarness' / 'ai'
# 别名表只放"本机确实是独立 Git 仓库"的名字。GitHub 上当前只有 ai 这一个仓库
# （用户 2026-09-21 确认）：Project/practice 是它的子目录，不是仓库；旧的
# Secrets / crush / MobileClaw 本地目录已不存在。再要纳管新仓库就加一行别名，
# 或者调用时直接传绝对路径。
ALIASES = {
    'ai': AI_ROOT,
}
SECRET_PATTERNS = (
    re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY-----'),
    re.compile(r'\b(ghp|gho|ghs|github_pat)_[A-Za-z0-9_]{20,}\b'),
    re.compile(r'\bAKIA[0-9A-Z]{16}\b'),
    re.compile(r'\bxox[baprs]-[A-Za-z0-9-]{20,}\b'),
)
SCAN_LIMIT = 400_000  # 单个新增文件最多读 400KB
# 备份类改动一律不提交（技能约定：全量提交，仅排除备份）。判定必须偏保守：宁可放过一个
# 漏网的备份件，也不能把正式源码卡在本地——2026-09-21 就因"路径含 backup 整词"误退过
# practice-back/tests/test_backup_retention.py。所以源码类文件名一律不算备份。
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


def inspect(name: str, repo: Path, apply: bool, force: bool, message: str) -> dict:
    item: dict = {'repo': name, 'path': str(repo), 'status': 'failed', 'warnings': []}
    if not (repo / '.git').exists():
        item['reason'] = '不是 Git 仓库'
        return item

    branch = git(repo, 'branch', '--show-current').stdout.strip()
    item['branch'] = branch
    if not branch:
        item['reason'] = '当前不在可推送分支（游离 HEAD）'
        return item

    remote = git(repo, 'remote', 'get-url', 'origin').stdout.strip()
    item['remote'] = remote
    tail = f'{OWNER}/{name}.git'
    if not remote.rstrip('/').endswith(tail) and f'{OWNER}/' not in remote:
        item['status'] = 'blocked'
        item['reason'] = f'origin 不属于 {OWNER}，拒绝推送'
        return item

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
    item['changed'] = changed
    item['count'] = len(changed)

    counts = git(repo, 'rev-list', '--left-right', '--count', f'origin/{branch}...HEAD')
    if counts.returncode == 0:
        behind, ahead = (int(x) for x in counts.stdout.split())
        item.update(ahead=ahead, behind=behind)
    else:
        item['upstream'] = f'origin/{branch} 不存在，推送时以 -u 建立'

    if not apply:
        item['status'] = 'ready' if changed else 'clean'
        backups = [p for p in changed if is_backup(p)]
        if backups:
            item['excluded'] = backups
        return item

    if not changed:
        item['status'] = 'clean'
        item['reason'] = '无改动'
        return item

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


def main() -> int:
    parser = argparse.ArgumentParser(description='Git 资产盘点与推送（输出 JSON）')
    parser.add_argument('--repos', required=True, help='逗号分隔：仓库别名（ai）或绝对路径')
    parser.add_argument('--message', default='', help='提交信息；--apply 时必填')
    parser.add_argument('--apply', action='store_true', help='提交并推送（默认只盘点）')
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
        results.append(inspect(name, path, args.apply, args.force, args.message.strip()))

    tally: dict[str, int] = {}
    for r in results:
        tally[r['status']] = tally.get(r['status'], 0) + 1
    ok = all(r['status'] in {'ready', 'clean', 'pushed', 'skipped'} for r in results)
    print(json.dumps({'ok': ok, 'apply': args.apply, 'repos': results, 'summary': tally},
                     ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
