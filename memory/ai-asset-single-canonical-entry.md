---
name: ai-asset-single-canonical-entry
description: AI 资产按 skill、tools、memory 和 archive 分工，只保留正式入口
type: project
scope: global
created: 2026-08-25
updated: 2026-08-25
---

AI 资产只保留一个正式入口：可复用技能放在 `skill/`，技能专用脚本放在对应技能目录，通用脚本放在 `tools/`；长期记忆放在 `memory/`，历史过程放在 `memory/archive/`，索引文件只保留指针。

**Why:** 单一正式入口能避免技能、脚本和记忆重复维护、互相矛盾或被遗漏。

**How to apply:** 新增或迁移资产时先查现有入口，优先更新正式位置；不要创建平行副本或把历史日志写入索引。

来源：已退休的 AI 资产策略说明。
