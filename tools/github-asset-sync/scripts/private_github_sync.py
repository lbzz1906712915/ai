#!/usr/bin/env python3
"""私有 GitHub 资产同步：默认只读；--apply 需本轮已有用户明确授权。"""
from __future__ import annotations
import argparse, json, os, shutil, subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

OWNER = "lbzz1906712915"
PROJECTS = (
    # macOS：仓库统一在 ~/Documents/；手机端 practice 曾用分离 git 元数据（/root/practice-git-real）
    ("MobileClaw", Path.home() / "Documents" / "MobileClaw", None),
    ("Secrets", Path.home() / "Documents" / "Secrets", None),
    ("practice", Path.home() / "Documents" / "practice", None),
    ("crush", Path.home() / "Documents" / "crush", None),
)
SECRET_SOURCES = ((Path.home() / ".ssh" / "id_ed25519", Path("ssh/id_ed25519")),)

@dataclass(frozen=True)
class Project:
    name: str
    path: Path
    git_dir: Path | None = None

def git(project: Project, *args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    # macOS 无 /root/.gitconfig 改写问题；GIT_SSH_COMMAND 显式指定账号级私钥
    env["GIT_SSH_COMMAND"] = (
        f"ssh -i {Path.home() / '.ssh' / 'id_ed25519'} "
        "-o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new"
    )
    cmd = ["git"]
    if project.git_dir:
        cmd += [f"--git-dir={project.git_dir}", f"--work-tree={project.path}"]
    cmd += args
    return subprocess.run(cmd, cwd=project.path, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)

def changed_paths(project: Project, cached: bool = False) -> list[str]:
    args = ("diff", "--cached", "--name-only", "-z") if cached else ("status", "--porcelain=v1", "-z")
    result = git(project, *args)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "Git 检查失败")
    if cached:
        return [path for path in result.stdout.split("\0") if path]
    paths, records, index = [], result.stdout.split("\0"), 0
    while index < len(records):
        record = records[index]
        index += 1
        if not record:
            continue
        code, path = record[:2], record[3:]
        paths.append(path)
        if code[:1] in {"R", "C"}:
            index += 1
    return paths

def remote_ok(name: str, remote: str) -> bool:
    remote = remote.rstrip("/")
    return remote.endswith(f"/{OWNER}/{name}.git") or remote.endswith(f":{OWNER}/{name}.git")

def inspect(project: Project) -> dict[str, Any]:
    item: dict[str, Any] = {"repo": project.name, "path": str(project.path)}
    if not project.path.is_dir():
        item.update(status="skipped", reason="目录不存在")
        return item
    if project.git_dir:
        if not project.git_dir.is_dir():
            item.update(status="failed", reason="Git 元数据目录不存在")
            return item
    elif not (project.path / ".git").exists():
        item.update(status="failed", reason="不是 Git 仓库")
        return item
    try:
        paths = changed_paths(project)
    except RuntimeError as error:
        item.update(status="failed", reason=str(error))
        return item
    item["changed_paths"] = paths
    branch = git(project, "branch", "--show-current").stdout.strip()
    item["branch"] = branch
    if not branch:
        item.update(status="blocked", reason="当前不在可推送分支")
        return item
    remote_result = git(project, "remote", "get-url", "origin")
    remote = remote_result.stdout.strip() if remote_result.returncode == 0 else ""
    item["remote"] = remote
    if not remote_ok(project.name, remote):
        item.update(status="blocked", reason="origin 不是预期 GitHub 私有仓库")
        return item
    item["status"] = "ready" if paths else "skipped"
    item.setdefault("reason", "无改动")
    return item

def sync_registered_secrets(project: Project) -> list[str]:
    copied = []
    for source, relative in SECRET_SOURCES:
        if source.is_file():
            target = project.path / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            copied.append(str(relative))
    return copied

def apply(project: Project, message: str) -> dict[str, Any]:
    extra: dict[str, Any] = {}
    if project.name == "Secrets":
        extra["registered_secret_paths"] = sync_registered_secrets(project)
    result = git(project, "add", "-A")
    if result.returncode:
        return {**extra, "status": "failed", "stage": "add", "reason": result.stderr.strip()}
    try:
        staged = changed_paths(project, cached=True)
    except RuntimeError as error:
        return {**extra, "status": "failed", "stage": "check-staged", "reason": str(error)}
    if not staged:
        return {**extra, "status": "skipped", "reason": "无可提交改动"}
    result = git(project, "-c", f"user.name={OWNER}", "-c", f"user.email={OWNER}@users.noreply.github.com", "commit", "-m", message)
    if result.returncode:
        return {**extra, "status": "failed", "stage": "commit", "reason": result.stderr.strip()}
    commit = git(project, "rev-parse", "--short", "HEAD").stdout.strip()
    result = git(project, "push", "origin", "HEAD")
    if result.returncode:
        return {**extra, "status": "failed", "stage": "push", "commit": commit, "reason": result.stderr.strip()}
    return {**extra, "status": "pushed", "commit": commit, "message": message}

def main() -> int:
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--report", action="store_true")
    mode.add_argument("--apply", action="store_true")
    parser.add_argument("--messages-json")
    args = parser.parse_args()
    messages = json.loads(args.messages_json) if args.messages_json else {}
    if args.apply and not isinstance(messages, dict):
        parser.error("--messages-json 必须是 JSON 对象")
    results = []
    for name, path, git_dir in PROJECTS:
        project = Project(name, path, git_dir)
        item = inspect(project)
        if args.apply and item["status"] in {"ready", "skipped"} and name in messages:
            item.update(apply(project, messages[name]))
        elif args.apply and item["status"] == "ready":
            item.update(status="blocked", reason="缺少该仓库独立提交说明")
        results.append(item)
    print(json.dumps({"ok": True, "mode": "apply" if args.apply else "report", "projects": results}, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
