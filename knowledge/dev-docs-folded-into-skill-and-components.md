---
name: dev-docs-folded-into-skill-and-components
description: 不再有独立开发文档：规则只留有闸门的那几条（闸门是唯一有效载体），组件注意事项进组件库登记表，文档接口与入口撤掉
aliases: 开发规范, 工程细则, 设计规范, 文档板块, dev-docs, 四层结构
type: project
scope: global
related: app-ui-component-library-only.md, ai-behavior-rules-must-be-mechanically-decidable.md
created: 2026-12-04
updated: 2026-12-09
---

<!-- claim: id=C-eab973 kind=rule since=2026-12-04 links=- -->
### 开发类文档取消，规则进技能、细节进组件库
**独立的开发文档整体取消**：规则类内容并入 `dev-docs` 技能（按关键词取段），组件级设计注意事项写进组件库说明；`/v1/docs`、`/api/v1/documents` 与 App 文档入口整条撤掉。

**Why:** 用户指出「做成文件索引 AI 根本不会读」，要求「开发相关的东西直接写到技能里」「设计规范的内容落到组件库说明」；实测开发规范 0 次被读，13 节里只有两节有机器闸门。

**How to apply:** 想补开发约定先问能不能写成技能段落或组件库说明；规则类必须配闸门，否则不写；不要再新建文档页或文档接口。

<!-- claim: id=C-4d1a90 kind=rule since=2026-12-09 links=C-eab973 -->
### 开发规范定成四层：入口 / 技能 / 组件库 / 闸门，历史进知识库
**规范只按「谁在什么时候读」分层**：入口 `AGENTS.md`（常驻、纯文本、只放每轮可自数的硬纪律，不引用文件）；技能 `dev-docs`（关键词触发，只放装机/依赖/WebView 这类事实）；组件库 `FathomCatalog.kt` + `component-lookup.py`（按组件名查用途/参数/禁忌）；闸门 `check-design-rules.py`、`gates.json`、`loop-fuse`（每次都在，是规则唯一有效的载体）。历史决策与原因进 `knowledge/`，不参与执行。

**Why:** 2026-12-09 用户说「我是按人的思维设计的，很多内容不适合 AI 阅读」，并选了「不守规矩 / 流程不可控 / 规范本身读不懂」三项症状。诊断结果是规则散在技能、闸门脚本、README 三处且互相声明对方是权威；这次我先按自己的建议新建了一份 `设计规范.md`，核对用户已有记忆后发现那正是他 2026-12-04 否掉的做法（独立文档、靠「先读它」的自觉），随即撤销。

**How to apply:** 任何新规则先问「能不能机械判」——能就进闸门（判不了的规矩不写进文档）；组件级的写进登记项 notes；只是「为什么」的写进知识库。`dev-docs` 技能里不再引用任何文档文件。验证方式：两周后看闸门拦截次数、技能与知识被检索命中次数、`AGENTS.md` 行数；某条规则既没被拦过也没被检索命中过就删。

<!-- claim: id=C-6f2c31 kind=judgment since=2026-12-09 links=C-4d1a90 -->
### 闸门扩容先实测存量，债多的先冻结白名单
**新闸门开闸前先量存量**：2026-12-09 实测三条候选——`ui/**` 公开 @Composable 未登记 33 处、dp/sp 字面量 103 处、`spring/tween` 数字 7 处。结论：R8（页面不自造组件）用「登记表 + 页面入口后缀 + 冻结白名单」落地，存量 19 条写进 `tools/design-gate-allowlist.txt`，只拦新增；dp/sp 与动效数字两条债太多，暂不开闸。

**Why:** 直接开闸会让三个 App 的构建全红，要么逼着一次整改 110 处（改动观感与手感，需真机验收），要么把闸门写成摆设。白名单把「例外」显式化，仍然机械可判。

**How to apply:** 白名单只许减不许增；dp/sp 与动效两条等整改完再开闸，别用「先记着」代替闸门。
