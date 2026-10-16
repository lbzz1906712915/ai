---
name: feedback-installed-packages-read-only
description: 安装产物和第三方插件只读，行为改动走配置、适配层或上游
type: feedback
scope: global
created: 2026-09-09
updated: 2026-10-10
---
不得直接修改 `node_modules`、安装包或第三方插件源码，也不使用运行时篡改安装文件的补丁。行为变化优先走正式配置，再走用户自己的外围插件或适配层，最后向上游反馈；用户自己编写的插件源码除外。

**Why:** 安装产物会被升级覆盖，补丁只叠症状且难以复现。

**How to apply:** 诊断可读安装代码，修复必须落在可持久化配置、正式源码或用户插件中。
