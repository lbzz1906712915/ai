---
name: engramory-skill-body-custom-patch
description: engramory 已 fork 为 @local/engramory 本地源码包（~/.dsh/plugins/engramory-package），与 npm 上游断开，dsh/pnpm 更新不再覆盖；正文含写入门槛 + AGENTS 纪律 + 部署路径
type: project
scope: global
created: 2026-08-30
updated: 2026-09-06
---

engramory 插件原为 profile 依赖 `dsh-engramory@^0.2.3`（npm，tinqiao-oss/engramory），正文由其 `builtinSkillBody()` 生成。2026-08-30 打入写入门槛（工具属性内容不进记忆）与 AGENTS 纪律两段定制；2026-09-06 删 §Recall 旧召回段，同日整体 fork 断开上游：源码包迁至 `~/.dsh/plugins/engramory-package`（name `@local/engramory`），profile node_modules 挂 `@local/engramory` 软链，从 profile package.json 的 dependencies 与 bundles 移除，注册行落 profile cordis.patch.yml（与 @local/memory-recall 同机制），guard 增加 indexPath 钉死 `ai/memory/MEMORY.md`（其他目录同名文件不再被误拦）。AGENTS.md 的记忆纪律三段（唯一入口路径/受控写入/200 行上限）同步下沉进技能正文，goose 共用真相源行删除，persona「记一下」口令留 AGENTS.md（随时触发，不能等技能加载）。

**Why:** dsh_update / pnpm install 会覆盖 node_modules 重取 npm 包，本地定制随之丢失且无报错；fork 后依赖列表已无此包，上游更新永不触及。

**How to apply:** 改插件正文直接编辑 `~/.dsh/plugins/engramory-package/index.js` 的 `builtinSkillBody()` 后重启 harness。若某次 pnpm install 剪掉软链，重建：`ln -s ~/.dsh/plugins/engramory-package ~/.dsh/profiles/web/node_modules/@local/engramory`。
