---
name: engramory-skill-body-custom-patch
description: engramory 技能正文是本地定制（写入门槛 + AGENTS 纪律两段），dsh 更新会覆盖 node_modules 需重打
type: project
scope: global
created: 2026-08-30
updated: 2026-08-30
---

engramory 技能正文由 npm 包 `~/.dsh/profiles/web/node_modules/dsh-engramory/index.js` 的 `builtinSkillBody()` 生成（经 cordis patch 注入，不在 ai/skill 真相源里）。2026-08-30 按用户要求加入了写入门槛（工具属性内容不进记忆，走工具服务接口）和 Agent 指令文件纪律（AGENTS.md 只写大局观普适约束）两段定制。

**Why:** `dsh_update`（npm install latest）会覆盖该包文件，定制内容随之丢失且无任何报错。

**How to apply:** dsh 更新后重新加载 engramory 技能，若正文缺少 "Gate every write" 和 "Agent instruction files" 两段，向 `builtinSkillBody()` 重新打补丁并重启 harness。
