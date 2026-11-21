---
name: agent-scan-isolation-system-hook
description: 跨项目/跨系统乱读靠系统级集中拦截器拦，不靠 Agent MD
aliases: 项目隔离, 禁扫, 集中拦截器
type: feedback
scope: global
created: 2026-11-22
updated: 2026-11-22
---

<!-- claim: id=C-466dd5 kind=judgment since=2026-11-22 links=- -->
### 乱读用系统级拦截，不写进 Agent MD
Agent 不许乱读：改系统相关设置时不读项目，改项目时不读系统或其他项目（读写都拦），数据库探查也禁。这类限制统一由一个集中的系统级拦截器执行，不在 Agent MD 里写规则——文档拦不住。

**Why:** 用户实测「一个很简单的问题搞几个小时、执行几百条命令」，先设想用 MD 限制，随后否掉：「既然 MD 拦不住就不用 MD 来拦，也没必要在文档里写相关的东西，通过系统级拦截」。

**How to apply:** 新增隔离需求就加到同一个拦截器里，并保留热载/重启后验证；不要靠提示词劝。

