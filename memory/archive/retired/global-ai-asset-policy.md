---
name: global-ai-asset-policy
description: AI 资产库的长期维护方式和重复文件处理原则
type: project
scope: global
created: 2026-08-25
updated: 2026-08-25
---

# AI 资产库长期维护原则

**Why:** AI 资产、技能脚本和说明资料需要长期复用，重复保存会造成入口不一致。

**How to apply:** 新增或迁移资产时只保留一个正式入口，并同步更新相邻说明文档。

- 可复用技能统一放在 `skill/`，技能专用脚本放在对应技能目录。
- `tools/` 只保存不属于某个技能的通用脚本。
- 当前长期记忆放在 `memory/` 根目录；历史过程放在 `memory/archive/`。
- 根目录 `memory/MEMORY.md` 只做短索引，不写详细事实、日期日志或任务过程。
- 密码、令牌、私钥、Cookie 和设备密钥不进入仓库。
