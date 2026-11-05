---
name: skills-managed-via-guard-api
description: 技能的增删改查统一走守护接口，assets/skill 目录保留为唯一存储源，平台入口目录级软链回指，不复制内容
type: project
scope: global
created: 2026-10-31
updated: 2026-11-05
---
技能管理走守护接口做增删改查（`guard_skill_*` 四件套已实现，详见 `skill-management-via-guard-mcp`），但 `~/AI/assets/skill/` 目录必须保留——它是接口背后的唯一存储位置，不是要被删掉的中间层。理由是平台（TRAE 的 Skill 工具）靠扫描技能目录发现并加载 `SKILL.md`，且不少技能的参考资料、脚本、图片、PDF 都在各自子目录里（如 `wenzhi/knowledge/` 的备考 PDF、`practice/references/` 的出题规范）；删目录就得另做一套加载机制并迁移这些配套文件。

2026-11-05 入口收敛：平台入口不再逐技能建软链，而是整目录一条软链指向 `assets/skill`（`~/.trae-cn/skills`、`~/.agents/skills`、`~/.guard/skills`），接口新建/删除技能即时对平台生效，零登记维护。

接口只操作这些文件本身，不复制内容到别处，避免两份真相源漂移；管理范围是整个技能目录，不只是 `SKILL.md`。

**Why:** 2026-10-30 用户提出"把技能做成接口方便增删改查"，第一反应是既然做成接口就没必要保留 Skill 文件夹；查清加载机制后确认目录是发现与配套文件的载体，只能降级为存储位置而不能删除，用户同意保留。2026-11-05 进一步定案：入口合并为目录级单软链，多余工具入口删除。

**How to apply:** 接口读写 `~/AI/assets/skill/<技能名>/` 原文件，不新建副本目录；配套资料与脚本一并纳入；新平台接入只需加一条目录级软链，不再逐技能登记。技能内容真相源与 `ai-asset-single-source` 一致：只有 `~/AI` 一份。
