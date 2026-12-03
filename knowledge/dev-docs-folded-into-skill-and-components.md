---
name: dev-docs-folded-into-skill-and-components
description: 不再有独立开发文档：规则并入 dev-docs 技能，组件注意事项进组件库，文档接口与入口撤掉
aliases: 开发规范, 工程细则, 设计规范, 文档板块, dev-docs
type: project
scope: global
related: app-ui-component-library-only.md
created: 2026-12-04
updated: 2026-12-04
---

<!-- claim: id=C-eab973 kind=rule since=2026-12-04 links=- -->
### 开发类文档取消，规则进技能、细节进组件库
**独立的开发文档整体取消**：规则类内容并入 `dev-docs` 技能（按关键词取段），组件级设计注意事项写进组件库说明；`/v1/docs`、`/api/v1/documents` 与 App 文档入口整条撤掉。

**Why:** 用户指出「做成文件索引 AI 根本不会读」，要求「开发相关的东西直接写到技能里」「设计规范的内容落到组件库说明」；实测开发规范 0 次被读，13 节里只有两节有机器闸门。

**How to apply:** 想补开发约定先问能不能写成技能段落或组件库说明；规则类必须配闸门，否则不写；不要再新建文档页或文档接口。

