---
name: dsh-harness-retire-and-pi-framework
description: Harness 壳与 Cordis 预设退役后的能力落点：记忆走 MCP 中枢，工具走守护 /v1，App 走原生
type: project
scope: global
created: 2026-10-29
updated: 2026-10-29
---

DeepSeekHarness（`~/Library/Application Support/DeepSeekHarness`）与其安卓壳工程 `Project/Harness`、Cordis 预设 `agents/agent-presets/` 于 2026-10-29 整体退役：运行时目录已不存在，预设脚本 import 的 `@deepseek-ai/dsh-tools` 路径随之失效，守护侧也没有 `/v1/dsh`（更新流水线）与 `/v1/plugins/persist`（预设写回）这两个接口了。

原 Harness 壳承担的能力，落点如下：

| 旧壳能力 | 现落点 |
| --- | --- |
| WebView 包 AI 前端、网关自发现、自动登录注入 | 守护 App 改原生页（工具宫格、服务、日志、文件、额度、API 自述、Pi 聊天）；Practice 仍是 WebView 壳，登录改走回环免校验 + X-Android-ID 白名单，不再注入 token |
| 打开文件、外链交系统浏览器 | Practice 壳保留 `ACTION_VIEW`；守护 App 的文件管理走原生接口 |
| 输入法组合态处理 | 结论保留在 `android-ime-compose-text-snapshot.md`；Harness 壳已删，Practice 壳未实现，再遇输入丢失按该记忆补 |
| 记忆检索 | MCP 中枢 `guard_memory_search`（PI 会话、守护 App 内的 Pi 桥、任何 MCP 客户端同一入口）；非 MCP 进程调 `http://127.0.0.1:8888/v1/memory` |
| 工具服务 | 守护 `/v1/*` 19 个接口，MCP 桥 `Project/guard/mcp-hub/server.mjs` 自动跟随能力目录 |
| Agent 预设（狗蛋 / Cordis） | 删除；改由 PI 配置 `agents/pi/` 承担，别再重建 `~/.dsh/.agent-presets/` 那套 |

**Why:** 退役的是壳和运行时，不是方法论；记忆检索、工具调用、构建纪律这些"以接口参与 AI 进程"的做法要留在 MCP + 守护工具面这条线上，不能因为删了一个壳就断掉。

**How to apply:** 新增 AI 进程接入时，优先按 `agents/mcp/guard-hub.json` 的写法把守护中枢挂成 MCP server；需要别的形态就调守护 `/v1/*`，不要再写一次性胶水脚本或重建 Harness 目录。
