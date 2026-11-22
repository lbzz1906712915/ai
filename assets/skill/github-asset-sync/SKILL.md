---
name: "github-asset-sync"
description: "按用户明确要求盘点、提交、推送、同步指定 Git 仓库到 GitHub；一次 HTTP 调用完成 add→commit→push→回读，默认全量推送普通改动，仅退回备份，不复制密钥。"
---

# Git 资产同步

本机 HTTP 接口（不进 MCP 常驻清单，需要时直接调）：

```bash
curl -X POST "http://127.0.0.1:8888/v1/git/sync" \
  -H "Content-Type: application/json" \
  -d '{"repos": ["ai"], "apply": true, "message": "..."}'
```

body `{repos, apply, message, force}`，一次调用完成 add → 退回备份 → commit → push → 回读；每个仓库返回 `ready` / `clean` / `pushed` / `blocked` / `failed` / `skipped`。契约见 `Core/toolplane/README.md`。

## 怎么用

1. 只在用户点名仓库并要求「推送 / 同步 / 备份到 GitHub」时用；说了推送即授权，不再追问。
2. 直接 `apply=true` 推点名的仓库；只有不清楚哪些仓库有改动时才先做一次只读盘点。
3. 同仓库其他未提交改动（含与本任务无关的遗留改动）由服务端 `add -A` 收进同一个 commit：不挑选、不拆分、不再问一轮。不想推的先收拾干净再发起。
4. 按 status 报告：`pushed` 给 commit 号；`blocked` / `failed` 原样转述 reason；`clean` / `skipped` 说明没东西可推。

## 边界

- 不重复工具已做的事：不探测仓库是否私有、不打 api.github.com、不自己 grep 密钥、不手工排除 `.bak` 或 `backup/`、不手工核对推送结果（`synced: true` 即已对齐）。命中高置信密钥特征会返回 `blocked` + `secretPaths`。
- 仓库必须用户点名（别名只有 `ai`，其余传绝对路径），不自行扩大范围；`Secrets` 仓库只提交它已跟踪的改动。
- 正式数据库文件（`*.sqlite3`、`*.db`）属于要提交的内容而不是备份，仓库 `.gitignore` 优先。
- `blocked` 时不擅自 `force=true`，把 reason 交用户判断；每个仓库独立报告。
