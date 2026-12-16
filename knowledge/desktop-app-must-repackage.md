---
name: desktop-app-must-repackage
description: 桌面 App 改完必须重新打包并覆盖安装位置才算交付，前端 dist 不算
aliases: 方寸桌面端, tauri, 重新打包, .app, 构建, 看不到效果
type: feedback
scope: global
layer: archive
created: 2026-11-23
updated: 2026-12-17
---

<!-- claim: id=C-dcaed2 kind=judgment since=2026-11-23 links=- -->
### 桌面端改动要重新打包才叫交付
桌面 App（Tauri 那类）改完源码不算完：前端产物要重新打进安装包并覆盖应用目录，旧进程也要换掉，用户才会看到效果；只更新前端 dist、不重打包会被当成没做。

**Why:** 两次实证——用户问「我怎么没看到复制按钮」「是不是还没构建」，原因都是打开的是旧安装包，源码与 dist 都读不到；用户只认装机后的那个 app。

**How to apply:** 桌面端改完先重打包、覆盖安装位置、确认运行进程晚于替换时间，再交验收；不要拿源码改动或前端构建当交付证据。
