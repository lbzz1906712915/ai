---
name: launchd-sh-documents-tcc-denial
description: 文稿目录里的程序由 launchd 用 /bin/sh 启动会被 macOS 隐私保护静默拒绝；Harness 本体已迁出文稿
type: project
scope: global
created: 2026-09-19
updated: 2026-09-19
---

macOS 的"文稿文件夹"隐私保护（TCC `kTCCServiceSystemPolicyDocumentsFolder`）拒绝由 launchd 直接拉起的 `/bin/sh`、`/bin/ls`、`/bin/cat` 访问 `~/Documents` 下任何路径，后台任务不允许弹窗，只留退出码 126 和 `Operation not permitted`；同环境下 CommandLineTools Python 和 homebrew node 作为作业入口则能访问（授权沿进程链传给子进程）。

**Why:** 2026-09-19 Harness（3080）打不开即此因：`com.dsh.harness` 以 `/bin/sh` 起步、本体在 `~/Documents/dsh`，作业崩溃重启 4300 余次，`~/.dsh/harness.err.log` 被同一句 EPERM 刷到 13 MB；守护 `GET /status` 只报 `harness.running=false`，必须看 `launchctl print` 的 `last exit code = 126` 才看得见真因。

**根治（已做）：** 本体迁到 `~/Library/Application Support/DeepSeekHarness/dsh`（`mv` 同分区，606M、2475 个软链原样保留），自启入口改回原来的 `/bin/sh`，不再依赖授权解释器包装。引用同步改了：两个自启任务的 `WorkingDirectory`、`~/.dsh/deepseek-daemon.sh` 与本体里的回退脚本（路径含空格，必须加引号，否则 shell 拆词报 No such file）、`~/.dsh/unified-daemon.json` 的 harness 登记、`update-dsh.js`/`dsh-updater.js` 的默认 ROOT、守护 `config.DSH_INSTALL_DIR`（`goose`/`tunnel-relay` 的 cwd 用它，不能再走 `BASE/'dsh'`）、两份 README。

**How to apply:** 路径含空格时改完脚本必须 `sh -n` 验语法并实际重启一次任务复验；守护 Python 进程改了自身代码要 `launchctl kickstart -k` 重启守护才生效，`POST /api/restart` 只重启被管服务、不换代码。诊断同类故障：先看 `last exit code`，再用一个临时 LaunchAgent 分别用 `/bin/sh` 和 Python 读目标目录做对照，别猜。启停仍走 `POST /api/v1/services/harness/{operation}`，真相源启动脚本是 `~/.dsh/deepseek-daemon.sh`。
