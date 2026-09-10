---
name: feedback-installed-packages-read-only
description: 安装产物（node_modules、npm 插件包）只能读不能改；改行为只走配置层，用户自己写的插件除外
type: feedback
scope: global
created: 2026-09-09
updated: 2026-09-10
---

**Fact:** 所有改动不允许直接改插件代码；npm/pnpm 安装的产物（`node_modules` 含 `.pnpm` 内真实实例、`@deepseek-ai/dsh*` 各包、dsh 安装目录）一律**只读**。唯一例外：用户自己写的插件（`~/.dsh/plugins/` 本地源码包，如 `@local/engramory`）。"patch 脚本"（对安装文件的运行时篡改）同禁。

**Why:** 2026-09-09 web_search 排查中给 tool-web/client-ui-tool 打改名补丁，被用户当场否决并全部撤销；这类改动升级即覆盖、必然丢失，属叠在症状上的补丁。原则条文由用户本人口述，主文本落 `ai/skill/project-development/SKILL.md`「工作」节。

**How to apply:** 诊断阶段读安装代码定位根因是正确做法，但修复只落配置层（settings.yaml、Cordis 预设、环境变量）或换提供方/模型；行为定制进用户自己的插件；需要上游行为变化时按 配置项 → 换提供方 → 向上游反馈 的顺序选路径，没有配置面就接受现状并记录。
