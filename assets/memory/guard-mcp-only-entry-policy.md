---
name: guard-mcp-only-entry-policy
description: 守护能力对 AI 只经 MCP 暴露，HTTP /v1 路由降级为桥内部传输，文档以 MCP 工具名为主语；技能禁 curl 直连
type: project
scope: global
created: 2026-11-05
updated: 2026-11-05
---
2026-11-05 用户拍板：守护工具能力今后对 AI 的唯一入口是 MCP（`guard_*` 工具）；HTTP `/v1/*` 路由保留但降级为 MCP 桥的内部传输通道（桥 server.mjs 按 `guard_` + 能力 id 规则转发，删路由=断桥，绝不能动），不再作为 agent 与技能的直接调用入口。契约与自述文档（tools.py capabilities() purpose、GET /help、openapi.yaml）已逐条标注路由↔MCP 工具名映射，capabilities() 带 `mcpTool` 字段。技能正文调守护一律写 MCP 工具名；技能脚本内部传输可用回环 HTTP，须注明"桥同层设施，不作为 agent 入口"。`/health` 无 MCP 对应，仅运维探针。

遗留已处置（2026-11-05）：`/v1/archive/sessions`、`/v1/archive/purge`、`/v1/archive/learner` 是 Harness 时代接口，随 Harness 退役已下线（守护代码零实现、回 404），不补桥。引用它们的 `archive-learner` 技能已删除：触发源（Harness 自动化）10-25 停摆、调度器无该任务、功能由 `pi-session-distill`（PI 会话，已随 PI 于 2026-11-05 删除）与 `trae-learner`（TRAE 会话）接管；落笔约定已内联进 AGENTS.md 归档流程条目，由 verify 机械规则兜底。

**Why:** 裸 HTTP 入口会让 agent 绕过 MCP 丢失调用方标识，且地址是实现细节会漂移；能力目录 capabilities() 是唯一真相源，文档主语换成 MCP 名后 agent 不再需要知道端口与路径。

**How to apply:** 新增守护能力只在 capabilities() 声明（mcpTool 自动生成），技能与 AGENTS.md 只引用 guard_* 工具名；发现技能里新出现的 curl 直连 /v1 即改 MCP 名；桥与路由不一致时以桥 toolName() 规则为准修文档。
