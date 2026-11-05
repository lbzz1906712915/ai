---
name: feedback-macos-spctl-confirmation
description: macOS 用 spctl 关闭安全评估后必须在系统设置二次确认才生效，确认弹窗可能不出现
type: feedback
scope: global
created: 2026-10-25
updated: 2026-10-25
---
`sudo spctl --global-disable` 等命令执行成功只代表命令本身通过，「任意来源」等选项要生效必须在「系统设置 → 隐私与安全性」完成二次确认；系统可能不弹确认框，导致最后一步卡住。状态一律用 `spctl --status` 实测验证，不凭命令退出码断言生效；恢复用 `sudo spctl --global-enable`。

**Why:** 曾按命令成功就判定配置完成，实际卡在系统设置确认一步，且弹窗未出现、反复执行命令无效，浪费排查时间。

**How to apply:** 涉及 spctl/Gatekeeper 类设置时，命令执行后明确告知用户需到系统设置点确认，并用 `spctl --status` 回读；读不到生效状态就报未完成，不谎报成功。
