---
name: DeepSeek Harness 接方寸：没有 OpenCode 那种 HTTP 服务，只有 stdio SDK 和插件
description: DSH 对外三条口子（Python SDK stdio JSON-RPC、Cordis 插件、acp profile），都不出 token 级流，方寸接入要自己搭一层
aliases: DSH 接入, deepseek-harness 对接, 方寸接 DSH, dsh serve
type: project
scope: global
created: 2026-12-15
updated: 2026-12-15
---

<!-- claim: id=C-9c41de kind=judgment since=2026-12-15 links=- -->
### DSH 没有对标 `opencode serve` 的公开 HTTP API
OpenCode 给方寸的是一条 REST + SSE（守护 `/api/v1/bridge/*`、`/api/v1/chat/*` 原样转发）。DSH 的 Web 端走内部 typed Remote/gateway（`api/gateway`、`api/session-controller`、`api/remote-access`），协议只服务自家的 owner/Peer，没有 OpenAPI、没有对外文档，逆向接进来不稳。

<!-- claim: id=C-2f7b31 kind=rule since=2026-12-15 links=C-9c41de -->
### 要在方寸里跑 DSH，只有三条路，按成本从低到高
1. **Python SDK**（`pip install deepseek-harness-sdk`）：newline-delimited JSON-RPC over **stdio**，`dsh --profile sdk` 子进程。守护本身是 Python，`DeepSeekHarness(...)` 直接可用，`run()` 拿最终回复，`on_notification` 收 `session.event`/`session.status`，还能接 `on_user_question` 与审批。缺 token 级增量：只推 durable 事实（`assistant/message` 整条），`agent/assistant-stream` 的 chunk 是进程内事件，官方只给 Web follow 适配器消费。
2. **Cordis 插件**（TypeScript，`export function apply(ctx)`）：能注册工具、命令、模型适配、监听 `agent/*`、`session/event`、`ctx.webhookRuntime`。想在 DSH 里开 HTTP+SSE、把逐 token 和工具过程直接推给守护，只能走这条，代价是写 TS 并维护 profile 的 `cordis.yml`/patch。
3. **`acp` profile**：标准 Agent Client Protocol，同样是 stdio，适合编辑器/通用客户端，方寸要自己实现 ACP 客户端。

**Why:** 用户 2026-12-15 问「DeepSeek Harness CLI 有没有像 OpenCode 那样方便扩展聊天、直接接入方寸」，此前一直在 OPENCODE/Command Code 之间选订阅，需要判断 DSH 是不是也能当第二个后端。

**How to apply:** 先答「没有 HTTP API」，再按上表给取舍；方寸 UI 不动的最省事做法是在守护里跑 SDK 并把通知翻成现有 `/api/v1/chat/*` 增量契约，不要试图直连 Web 的 gateway。
