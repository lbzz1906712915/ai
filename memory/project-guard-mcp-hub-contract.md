---
name: project-guard-mcp-hub-contract
description: 守护 MCP 桥的参数契约：能力目录是唯一真相源，按声明类型转发，自由文本不解析
type: project
scope: global
created: 2026-10-29
updated: 2026-11-05
---
守护网关的能力目录（`Project/guard/guard/tools.py` 的 `capabilities()`）是 MCP 桥的唯一真相源：每个能力带一份 JSON Schema（参数类型、必填、枚举），桥据此生成工具签名并按声明类型转发实参——boolean 归一为真布尔（`'true'`/`'false'` 字符串也认），array/object 才解析 JSON，string 原样透传，path 里的 `{name}` 是路径参数（替换并 URL 编码，不进 query/body）。同一份目录还要与 `toolplane/openapi.yaml` 字段级对齐：`tests/test_capability_catalog.py` 比对目录与契约，`scripts/validate-contract.py` 比对契约↔实现↔`/help` 三方。Pi 侧 codemode 按 `inputSchema` 生成 TypeScript 签名，并且**客户端会用 schema 校验入参**：类型写错在客户端就被拒（如 `files: must be string`），根本到不了网关。

桥进程启动无重试机制：mcp-hub 启动时守护不在线，会加载到空能力清单并一直空着。排查"MCP 工具整体消失 / tool not found"先核对桥进程启动时守护是否健康，守护恢复后重启桥即可，不当作代码问题重查（2026-11-04 守护断连事故实测）。

**Why:** 桥曾把参数一律当字符串、再靠"值长得像 JSON 就 parse"猜类型，这一个猜测动作同时造出三类错：布尔被当字符串（`busy:"false"` 被网关拒；`git.sync` 的 `apply:"true"` 静默只盘点不提交）；路径模板不替换（请求落到 `/v1/secret/%7Bcategory%7D`）；自由文本被误解析（`note`/`message` 内容像 JSON 就被改写成对象）。根因是"类型靠猜"，不是某一处转发写错。

**How to apply:** 加能力或改参数时，先在 `capabilities()` 里写 schema，再同步 OpenAPI，两边跑测试对齐；自由文本字段声明成 string 就不会被解析，别再在桥里加"看起来像 JSON 就 parse"的通用兜底；改完守护用 `launchctl kickstart -k gui/$(id -u)/com.guard.daemon` 重启，改完桥要重启对应桥进程（Pi 与 TRAE 各一个独立实例，互不影响；客户端缓存旧 schema，需重连或新会话才加载新的类型）。
