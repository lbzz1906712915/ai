# 项目统一在 AI/Project 下管理

2026-08-30 起的所有约定：所有 AI/开发项目统一放在 `~/Documents/AI/Project/` 下管理，文稿根目录不再散放项目目录。

- 已迁入：DSHUnifiedDaemon（守护程序+服务管理器 App）、DSHToolService、Harness
- Practice（`~/Documents/practice`）为独立运行中服务，暂缓迁移；后续如迁移需先停服务再挪
- 新项目一律直接建在 `AI/Project/` 下，并同步更新 `AI/README.md` 的结构说明
- 可构建 App 项目的构建入口在 tool-service 的 PROJECTS 表（运行副本 `~/Documents/dsh/tool-service.js` 与仓库副本需保持一致，改动后重启 tool-service）
