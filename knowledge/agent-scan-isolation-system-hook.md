---
name: agent-scan-isolation-system-hook
description: 跨项目/跨系统乱读靠系统级集中拦截器拦，不靠 Agent MD；禁扫清单在 gates.json
aliases: 项目隔离, 禁扫, 集中拦截器, 禁扫目录, node_modules
type: feedback
scope: global
related: agent-context-budget.md
layer: archive
created: 2026-11-22
updated: 2026-12-17
---

<!-- claim: id=C-73f5da kind=judgment since=2026-11-22 links=C-4bb1f1 -->
### 乱读用系统级拦截，不写进 Agent MD
Agent 不许乱读：改系统相关设置时不读项目，改项目时不读系统或其他项目（读写都拦），数据库探查也禁。这类限制统一由一个集中的系统级拦截器执行，不在 Agent MD 里写规则——文档拦不住。

<!-- claim: id=C-4bb1f1 kind=judgment since=2026-11-22 links=C-4fbcc8,C-73f5da,C-84cb57 -->
### 禁扫按目录性质判，不按体积
禁扫只拦「扫」，不拦点名读：要哪个文件直接点名读。判据是**目录有没有价值**，不是大不大——
- 禁：第三方依赖源码（`node_modules`、`site-packages`、`.venv*`、`.cargo`、`.gradle` 这类，会随上游版本变，要它的信息看 package.json 版本与官方文档，不分析源码）、运行时安装包（`assets/runtime`、`Core/dl`）、编译产物与缓存（`build`、`dist`、`target`、`DerivedData`、`Caches`）、运行状态（`Core/state`、`runtime`、日志/库）、成品区（`output`、`.tmp`）、仓库历史（`.git`）。
- 放：自己的源码（`Project/**`、`Core/guard`）、配置、模型信息、技能、记忆（`knowledge/`、`agents/`、`assets/skill`）。

<!-- claim: id=C-84cb57 kind=judgment since=2026-11-22 links=C-4fbcc8,C-4bb1f1 -->
### 清单在 `agents/opencode/gates.json` 的 `scan…
清单在 `agents/opencode/gates.json` 的 `scan.denyDirs`，`.ignore` 是镜像。除了「根落进禁扫目录」，「根太宽、往下会钻进禁扫目录」也拦（往下探 5 层，命中即停），提示按命令给排除写法。

**Why:** 用户观察改个小问题跑几百条命令、8 次压缩，根因之一是全仓扫灌进依赖与运行时。第一版按体量判，把自家的 `Project/`、`assets/skill` 也一起拦了，方向错了。

**How to apply:** 隔离需求加到 `scan.denyDirs` 并同步 `.ignore`，跑 `plugins/loop-fuse/selftest.mjs` 验，不靠提示词劝。
