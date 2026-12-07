---
name: skill-store-directory-must-stay
description: 技能增删改查走本机 HTTP `/v1/skill/*`，但 assets/skill 目录必须留作唯一存储源
aliases: 技能目录, skill, 软链, 技能管理, 技能, 目录
type: project
scope: global
layer: active
created: 2026-10-31
updated: 2026-12-08
---

<!-- claim: id=C-511c1a kind=judgment since=2026-10-31 links=- -->
### 技能的增删改查统一走 `GET|POST /v1/skill/{name}`（含 `/delete`）、按技能名寻址（AG…
技能的增删改查统一走 `GET|POST /v1/skill/{name}`（含 `/delete`）并配套列表，按技能名寻址（AGENTS.md 已定；2026-11-22 起降级为普通 HTTP，不进 MCP 常驻清单），接口只操作 `~/AI/assets/skill/<技能名>/` 原文件，不复制内容到别处，避免两份真相源漂移。管理范围是整个技能目录，不只是 `SKILL.md` 这一个文件。

<!-- claim: id=C-f354e3 kind=judgment since=2026-10-31 links=- -->
### `assets/skill/` 目录不能因为「已经做成接口」就删除
**`assets/skill/` 目录不能因为「已经做成接口」就删除**：平台靠扫描技能目录发现并加载 `SKILL.md`，且不少技能的参考资料、脚本、图片、PDF 都在各自子目录里（如 `wenzhi/knowledge/` 的备考 PDF、`practice/references/` 的出题规范）；删目录就得另做一套加载机制并迁移这些配套文件。目录只能降级为「接口背后的唯一存储位置」。

<!-- claim: id=C-5ee986 kind=judgment since=2026-11-05 links=- -->
### 2026-11-05 入口收敛
2026-11-05 入口收敛：平台入口不逐技能建软链，而是整目录一条软链指向 `assets/skill`（现役只有 `~/.agents/skills`；`~/.trae-cn/skills` 随 TRAE 2026-11-15 退役一并消失），接口新建/删除技能即时对全部入口生效，零登记维护。新平台接入只需加一条目录级软链。

**Why:** 2026-10-30 用户提出「把技能做成接口方便增删改查」，第一反应是既然有接口就没必要保留 Skill 文件夹；查清加载机制后确认目录是平台发现与配套文件的载体，只能保留，用户同意。入口统一后存储布局变化不影响 AI 侧，也杜绝各工具绕过管理面直接改技能文件。

**How to apply:** 涉及技能落点、软链、目录搬迁时先守住这条：唯一实体在 `~/AI/assets/skill`，外部只有软链。接口新增能力沿用「按名寻址、不向 AI 暴露路径、CRUD 完整」的模式。
