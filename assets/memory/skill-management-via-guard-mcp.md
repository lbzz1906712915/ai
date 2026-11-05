---
name: skill-management-via-guard-mcp
description: 技能管理统一收进守护 MCP 四件套 guard_skill_*：按技能名寻址、增删改查全支持，不向 AI 暴露接口与存储位置
type: project
created: 2026-11-05
updated: 2026-11-05
---

技能管理统一收进守护 MCP：`guard_skill_list` / `guard_skill_get` / `guard_skill_set` / `guard_skill_delete` 四件套，按技能名寻址。AI 侧不需要、也不应知道技能文件的接口路径与存储位置——工具描述与返回一律不暴露绝对路径。增删改查必须完整：set 新建或整篇覆盖 SKILL.md（frontmatter 必备 name+description，且 name 与寻址技能名一致），delete 连同技能目录删除（confirm 须逐字等于技能名，防误删）。技能真相源仍是 `~/AI/assets/skill` 唯一目录，各平台入口用目录级软链整条回指，MCP 写入自动对全部入口生效。

**Why:** 用户定案（2026-11-05）：不需要把接口或文档位置暴露给 AI，只提供 MCP，增删改查功能都要支持好。入口统一后，存储布局变化不影响 AI 侧，也杜绝各工具绕过管理面直接改技能文件。

**How to apply:** AI 需要查看、创建、修改、删除技能时，一律走对应 guard_skill_* 工具，不直接读写技能文件、也不向用户罗列技能路径；新增技能相关能力时沿用"按名寻址、不暴露位置、CRUD 完整"的模式。
