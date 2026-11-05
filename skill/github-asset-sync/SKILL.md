---
name: "github-asset-sync"
description: "按用户明确要求盘点、提交和推送指定 Git 仓库；一次工具调用完成，默认全量推送普通改动，仅排除备份，不复制密钥。"
---

# Git 资产同步

推送的机械步骤全部在工具面，调用入口为 MCP 工具 `guard_git_sync`（body `{repos, apply, message, force}`；HTTP 路由 `POST /v1/git/sync` 仅供桥内部传输，agent 不得 curl 直连）。一次调用完成 add → 退回备份 → commit → push → 回读核对，每个仓库返回一个 status：`ready` / `clean` / `pushed` / `blocked` / `failed` / `skipped`。契约与细节见 `ai/Project/guard/toolplane/README.md`。

## 流程

1. 只在用户明确点名仓库并要求"推送 / 同步 / 备份到 GitHub"时用；用户说了"推送"即视为授权，不再重复追问。
2. 直接 `apply=true` 推点名的仓库，一次调用出结果。只有范围不明（不知道哪些仓库有改动）时，才先不带 apply 做一次只读盘点。同仓库里其他未提交的改动（包括与本次任务无关的遗留改动）由服务端 `add -A` 一并收进同一个 commit 推送：不挑选、不拆分、不为"这算不算要推的"再问一轮；不想推的遗留改动应先收拾干净再发起推送。
3. 按 status 报告：`pushed` 给 commit 号；`blocked` / `failed` 原样转述 reason；`clean` / `skipped` 说明没东西可推。

## 不要再做（工具已负责，重复做只是把流程拖长）

- 不探测仓库是不是私有、不打 api.github.com：本机这几个仓库默认私有，origin 归属由服务端本地字符串判定。
- 不自己 grep 密钥：服务端只对**新增**文件做高置信密钥特征检查，命中就返回 `blocked` + `secretPaths`。
- 不挑文件、不拆 commit：`add -A` 把同仓库全部未提交改动（含遗留改动）收进一个提交，只有备份类路径被退回。
- 不手工排除备份：`.bak` 等备份后缀、`backup/` 目录、非源码文件名含 backup 的改动由工具退回并列入 `excluded`；源码类文件（`.py`/`.js`/`.md` 等）名字里带 backup 不算备份，例如 `test_backup_retention.py` 必须提交。
- 不手工核对推送结果：`synced: true` 表示 origin 分支已无落后提交。

## 边界

- 仓库必须是用户点名的（别名当前只有 `ai`，其余一律传绝对路径），不自行扩大范围；本机已不存在的旧仓库名不要再猜。
- 禁止读取、复制或上传 SSH 私钥、Secrets、凭据、令牌、设备身份；`Secrets` 仓库只提交它已跟踪的改动。
- 正式数据库文件（`*.sqlite3`、`*.db` 及实际运行数据库）不属于备份，必须包含，不得仅因格式是数据库就排除；仓库 `.gitignore` 的决定优先。
- 返回 `blocked` 时不擅自 `force=true`，把 reason 交给用户判断。
- 每个仓库独立报告，不把多仓结果混成一句"成功了"。
