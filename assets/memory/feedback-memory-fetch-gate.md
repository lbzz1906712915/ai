---
name: feedback-memory-fetch-gate
description: 任务动手前先主动检索相关领域长期记忆再看代码；标题级索引不等于记忆全貌，全量目录用 guard_memory_search(kind=index)
type: feedback
scope: global
created: 2026-10-27
updated: 2026-11-05
---

用户指令到达后、动代码或定口径前，第一步先用 guard_memory_search 检索相关领域，或直接 Read 记忆原文；不能只看标题就开工。记忆全量目录用 `guard_memory_search(kind=index)` 查（2026-10-30 起 AGENTS.md 不再内嵌标题索引，原注入块与同步脚本已退役）。检索统一走守护 MCP 中枢，不要用 PI 自带的 `memory_search`——它依赖本机没装的 qmd，只会报 "requires qmd" 报错（2026-11-04 用户就此问过口径）。

**Why:** 2026-10-27 恒力评级任务全程直奔代码搜索，唯一一次调检索接口还是被工具前置条件逼的被动合规。结果设计五档评级时没读 persona/原则.md 的 P-08（不追高）和 P-09（估值看十年），产出"评级无估值层、短期暴涨也可能打买入"的方向性缺陷。索引每行只有十几个字的标题，凡是"标题看不出与任务相关"的细节必然漏掉——这是链路设计问题，不是运气问题。旧规则「guard_memory_search 只作语义兜底，不作为前置门槛」由此作废。

**How to apply:** 任务涉及口径、评级、决策输出、用户偏好、历史项目约定时，先检索记忆原文再动手；检索命中相关条目就把原文读掉，别只看摘要。纯机械改动（错别字、路径迁移、格式调整）可豁免。用户口令"记一下"走 persona 流程，不受本条约束。
