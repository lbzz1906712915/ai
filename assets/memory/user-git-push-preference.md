---
name: user-git-push-preference
description: 用户明确要求推送时，默认全量提交并推送指定仓库所有改动，备份文件除外
type: user
scope: global
created: 2026-08-25
updated: 2026-10-29
---
用户说「推送」或明确要求提交并推送时，默认把指定仓库当前所有改动全量提交并推送；正式数据库文件（`*.sqlite3`、`*.db` 等实际运行库）不是备份，必须包含。只有文件名或路径明确标注为备份（`.bak`、`backup` 目录、`-backup`/`.backup` 后缀）时才排除，不得仅因是数据库格式就排除。除非发现凭据、密钥、令牌、隐私文件等风险，不要再问是否全量推送。

**Why:** 反复确认推送范围会打断节奏；备份文件混进仓库才是真正要防的。

**How to apply:** 走守护工具 `guard_git_sync`（repos 指定、apply=true、message 必填），提交前用它做一次 apply=false 盘点。
