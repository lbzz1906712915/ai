---
name: skills-root-is-symlink-to-repo
description: 技能运行时根 ~/.dsh/skills 已是指向 ai/skill 的软链，真相源即运行时，不再维护副本
type: project
scope: global
created: 2026-09-02
updated: 2026-09-02
---

`~/.dsh/skills` 不是实体目录，是指向 `/Users/mac/Library/Application Support/DeepSeekHarness/ai/skill` 的软链：改真相源就是改运行时，不需要再往全局复制一份。所有技能（含原先挂在项目里的 practice）一律只放 `/Users/mac/Library/Application Support/DeepSeekHarness/ai/skill/<名称>/`。

**Why:** 之前每个技能存两份（真相源 + 全局副本），靠人工同步，已经出现过技能只存在于项目 `.dsh/skills` 里、既没真相源也没全局副本的情况；DSH 的技能发现明确跟随软链（`dsh-skill-filesystem` 的 `nodeEntryKind` 对 symlink 做 `stat` 判定为 directory），所以软链是零成本的。

**How to apply:** 新增技能直接在 `ai/skill/` 建目录写 `SKILL.md`，当场生效，不要复制、不要在项目里建 `.dsh/skills`、不要把技能目录做成单个软链以外的形态。Web profile 的 `~/.dsh/profiles/web/cordis.patch.yml` 里 `customSkillDirs` 只保留 `/Users/mac/.dsh/skills` 一条，`includeDefaultRoots: false`。副作用：`ai/skill/README.md` 落在技能根内会被发现流程当成候选并忽略一次，无害。
