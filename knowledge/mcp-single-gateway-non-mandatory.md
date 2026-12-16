---
name: mcp-single-gateway-non-mandatory
description: MCP 只保留单一网关且非强制调用
aliases: MCP 非强制, 单一网关, guard-hub
type: feedback
scope: global
layer: archive
created: 2026-11-22
updated: 2026-12-17
---

<!-- claim: id=C-b94a3c kind=rule since=2026-11-22 links=- -->
### MCP 收敛为单一网关，调用非强制
MCP 只留一个网关（guard-hub），且 MCP 调用不强制：agent 可以按需直接走能力，不必每次先过一遍 MCP。

**Why:** 用户实测「没有 MCP 桥 AI 效率高很多，只用几次执行就完成」，并明确「就用单一网关吧，而且让 MCP 非强制调用，Agent 里面限制太死了」；MCP 工具本身拖慢速度、降低质量还容易陷入循环。

**How to apply:** 新增能力先并入同一网关；不要用「必须先调某接口」的方式在 Agent 规则里加限制。
