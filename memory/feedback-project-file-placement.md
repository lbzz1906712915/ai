---
name: feedback-project-file-placement
description: 新建的工具与代码项目落在 AI 资产仓库 Project/ 下，不放 Documents 等文稿目录
type: feedback
scope: global
created: 2026-10-22
updated: 2026-10-22
---

用户原话：「不要把工具放在 Document 里面 去看一下我的 AI 资产目录在哪 或者系统推荐应该放在哪 优先放在我的资产目录里面 并且记住我的偏好」

规则：新建的工具、代码项目一律落在 AI 资产仓库 `~/Library/Application Support/DeepSeekHarness/ai/Project/<项目名>/`。该仓库是 AI 资产唯一正式入口，`ai/README.md` 明确「所有项目统一在 Project/ 下管理，文稿根目录不再散放项目」。不要在 `~/Documents`、`~/Desktop` 或其他文稿目录建项目目录；只有一次性临时产物才放 `ai/.tmp/`。

Why: 用户把 AI 资产集中在单一 Git 仓库里统一管理、备份和检索，文稿目录只放文稿。

How to apply: 动手前先读 `ai/README.md` 并 `ls ai/Project/` 对齐命名与归属；发现文稿目录已有项目目录时迁移到 `Project/` 并**重建 venv**（venv 内是绝对路径，直接移动会失效）；完成后明确告知最终落位路径。
