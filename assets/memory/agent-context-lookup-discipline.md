---
name: agent-context-lookup-discipline
description: Agent 上下文只放硬约束；清单、目录、接口、状态一律走接口查，AGENTS.md 不写平台专属与路径，调守护接口前先读自述不猜路径
type: feedback
scope: global
created: 2026-10-30
updated: 2026-11-05
---
Agent 的规则文件（如 `~/AI/AGENTS.md`）只放每条会话都必须知道的硬约束。任何清单、目录、接口清单、实时状态都不写进上下文，改为提供接口按需查：记忆目录走 `guard_memory_search(kind=index)`，守护接口清单走 `GET http://127.0.0.1:8888/help` 与 `GET /v1/catalog?kind=capabilities`（MCP 侧 `guard_system_help` / `guard_system_catalog`）。`~/AI/AGENTS.md` 是管所有 AI 的最高决策文件：只放每条会话都要知道的硬约束和接口入口，不放平台专属描述（PI/TRAE/ Goose 这类差异不写进去），也不写具体文件路径——连记忆根 `README.md` 的路径都不写，只说"记忆通过守护接口查询"。记忆管理约定在 AGENTS.md；记忆根 `README.md` 自 2026-11-05 起降级为人工目录与登记簿（原名 MEMORY.md，因与记忆本体易混淆而改名），平台流程与定时安排留在各自任务和技能里，AGENTS.md 不重复。AGENTS.md 对记忆只暴露接口（检索 `guard_memory_search`，修改走 dupcheck→按技能落笔→verify），连记忆根路径都不写——2026-11-05 用户指出：给出路径等于给了接口之外的第二条路，AI 会绕过接口直接改文件，破坏 frontmatter、登记与查重保障。

定时任务排班走 `GET /v1/schedule/tasks`（MCP `guard_schedule_tasks_list` / `guard_schedule_tasks_detail`）。

**Why:** 2026-10-30 实测：AGENTS.md 里内嵌了 70 行记忆标题索引并由 launchd 脚本自动同步，文件膨胀到 121 行；同期 agent 调守护接口时连续猜了三个路径全 404，因为上下文里从没有过自述入口（自述实际在 `GET /help`，别名 `/api/v1/help`）。根因是"上下文当数据库用"：内容既占位置又必然落后于真相源，而真相源本来就有接口可查。用户明确要求：MD 文件只放特别重要的东西，其余做成接口查询。

**How to apply:** 想往上下文里加东西前先问一句"这条每条会话都要用吗"——不是就写成接口或技能。写 AGENTS.md 时再问一句"这是所有 AI 通用的硬约束吗"——不是就挪到对应平台的任务、技能或记忆文件里。新接口的真相源在 `Project/guard/guard/tools.py` 的 `capabilities()`，改完同步 `toolplane/openapi.yaml` 并跑 `scripts/validate-contract.py`；桥会自动跟随，重启守护生效服务端、新会话生效 Agent 侧工具列表。守护接口自述要写在上下文里，让 agent 知道"先查再调"。
