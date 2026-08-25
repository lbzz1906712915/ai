# BOOT.md — 网关启动清单

> ⚠️ **手机端专用**：本文件是手机 PRoot 环境的网关启动钩子（`boot-md` 探测到根目录 BOOT.md 即触发）。macOS 上仅存档、不生效，勿放回工作区根目录。

> 由 `boot-md` 内部钩子在每次网关启动时执行一次（探测到本文件即触发）。
> 目标：保证 Practice 后端「守护管家」在 OpenClaw 启动后立即常驻，
> 使备考 App 打开时能通过 127.0.0.1:19532 拉到后端（无 Termux 依赖）。

## 1. 确保 Practice 守护管家在线（幂等）

调用项目内统一启动入口。它先检查 `19532` 健康状态；失效时清理旧 PID，
用独立会话拉起管家，并等待健康检查通过：

```sh
sh ~/Documents/practice/practice-back/tools/ensure_supervisor.sh
```
