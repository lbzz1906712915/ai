---
name: project-trae-integration-boundaries
description: TRAE 接入 AI 资产的边界：技能软链、规则软链、记忆私有格式走守护、MCP schema 新会话生效
type: project
scope: global
created: 2026-10-25
updated: 2026-10-25
---
TRAE 只加载自身 `~/.trae-cn/skills/` 下的技能，SKILL.md 格式与用户资产仓库完全兼容，软链即可接入；Agent 硬约束经 `~/.trae-cn/user_rules/agents.md` 软链注入，软链断裂则规则静默失效。TRAE 自有记忆体系（`~/.trae-cn/memory`）为私有格式、不可直接写入，跨工具长期记忆一律放 `~/AI/memory` 并由守护 MCP 提供检索/查重/自检，守护没有记忆写入接口、写文件走本地直写。中枢 MCP 桥接的 schema 修改必须新开 TRAE 会话才生效，当前会话保留旧桥进程。

**Why:** 资产迁移与接入 TRAE 时逐项实测得出；软链断裂曾导致规则静默不注入、schema 改完在当前会话反复"不生效"被误判为桥接故障。

**How to apply:** 接入或排查 TRAE 资产时先核对三处软链与守护健康；改 MCP 清单后提醒需新会话验证，不在旧会话里反复重试。
