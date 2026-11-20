---
name: project-guard-mcp-hub-contract（已退役）
description: 守护 MCP 桥契约：能力目录是唯一真相源、按声明类型转发、MCP 是对 AI 的唯一入口、回包默认摘要全文要 full=true（删路由=
aliases: MCP 回包, full=true, 摘要回包, 构建失败摘要
type: project
scope: global
status: archived
created: 2026-11-20
updated: 2026-11-20
---

> 2026-11-20 退役：这类开发经验属「代码里随时能查到」的实现细节，不进现行记忆；原文留档仅供取证，不作现行口径。



<!-- claim: id=C-b4c655 kind=judgment since=2026-10-29 links=- -->
### 守护网关的能力目录（`Core/guard/tools.py` 的 `capab…
守护网关的能力目录（`Core/guard/tools.py` 的 `capabilities()`）是 MCP 桥的唯一真相源：每个能力带一份 JSON Schema（参数类型、必填、枚举），桥据此生成工具签名并按声明类型转发实参——boolean 归一为真布尔（`'true'`/`'false'` 字符串也认），array/object 才解析 JSON，string 原样透传，path 里的 `{name}` 是路径参数（替换并 URL 编码，不进 query/body）。同一份目录还要与 `toolplane/openapi.yaml` 字段级对齐：`tests/test_capability_catalog.py` 比对目录与契约，`scripts/validate-contract.py` 比对契约↔实现↔`/help` 三方。客户端按 `inputSchema` 生成工具签名并校验入参，类型写错在客户端就被拒（如 `files: must be string`），根本到不了网关。

<!-- claim: id=C-e22a2c kind=rule since=2026-11-05 links=- -->
### 入口分层（2026-11-05 定案）
入口分层（2026-11-05 定案）：对 AI 的唯一入口是 MCP `guard_*` 工具，HTTP `/v1/*` 路由保留但降级为桥的内部传输通道——桥按清单里的 `mcpTool`（`guard_` + 能力 id 归一）转发，**删路由等于断桥，绝不能动**；技能正文调守护一律写 MCP 工具名，技能脚本内部传输可用回环 HTTP 但须注明「桥同层设施，不作为 agent 入口」。`/health` 无 MCP 对应，仅运维探针。契约与自述文档（`capabilities()` 的 purpose、`GET /help`、openapi.yaml）逐条标注路由↔MCP 工具名映射，`capabilities()` 带 `mcpTool` 字段，新增能力只在目录里声明、MCP 名自动生成。

<!-- claim: id=C-05317b kind=rule since=2026-11-15 links=- -->
### 桥本体自 2026-11-15（P3.5）起是 Python
桥本体自 2026-11-15（P3.5）起是 Python：`Core/guard/mcp_hub.py` + 启动壳 `scripts/mcp_hub.py`，宿主配置写 `python3 scripts/mcp_hub.py` 启动，零依赖标准库；Node 版 `mcp-hub/server.mjs` 已删除，"守护不在线就加载空清单、只能重启桥恢复"这条旧缺陷（2026-11-04 断连事故实测）随实现一起消失。现在清单两级来源：先问运行中的守护 `GET /v1/catalog?kind=capabilities`（最新），问不到就 import 本地 `guard.tools.capabilities()`；清单 5 分钟刷一次，刷新失败沿用上次、不清空。工具名直接取清单里的 `mcpTool` 字段，桥不再自己按规则重算。排查"MCP 工具整体消失 / tool not found"先看桥日志（stderr）报的是 `来源 daemon` 还是 `来源 local`，再核对宿主配置指向的启动壳路径，别把它当代码问题重查。

**Why:** 桥曾把参数一律当字符串、再靠"值长得像 JSON 就 parse"猜类型，这一个猜测动作同时造出三类错：布尔被当字符串（`busy:"false"` 被网关拒；`git.sync` 的 `apply:"true"` 静默只盘点不提交）；路径模板不替换（请求落到 `/v1/secret/%7Bcategory%7D`）；自由文本被误解析（`note`/`message` 内容像 JSON 就被改写成对象）。根因是"类型靠猜"，不是某一处转发写错。

**How to apply:** 加能力或改参数时，先在 `capabilities()` 里写 schema，再同步 OpenAPI，两边跑测试对齐；自由文本字段声明成 string 就不会被解析，别再在桥里加"看起来像 JSON 就 parse"的通用兜底；改完守护用 `launchctl kickstart -k gui/$(id -u)/com.guard.daemon` 重启，改完桥要重启对应桥进程（每个平台一个独立桥实例，互不影响；客户端缓存旧 schema，需重连或新会话才加载新的类型）。

<!-- claim: id=C-789009 kind=rule since=2026-10-29 links=- -->
### 能力取舍边界
能力取舍边界：评估外部 vendor 远程 MCP（如通达信官方 MCP 这类第三方行情数据源）时，不整体替换自建 guard 数据链——单 kind 工具（如 guard 股票链的那个行情查询 kind）是清单契约声明的唯一入口，h5 股票页、stock-quote 技能、桥聊天层都押在整条链上，换链等于全部断线重接；外部远程 MCP 的接入常要求 Bearer token，这类凭证只留在其宿主工具内部，不得复制进其他工具配置（违反 ~/AI 唯一真相源）。数据缺口的一致做法是收编进 Guard toolplane：自建数据源能力够就落成新 kind（如财务三大报表走东财 datacenter 与既有 quote/fundamental 同源），而非引入外部凭证依赖。

<!-- claim: id=C-566432 kind=judgment since=2026-11-20 links=- -->
### MCP 回包只送重要信息，全文要显式 full=true（2026-11-20 用户定）
MCP 回包只送结论与定位信息：调用方不传 `full` 时，桥把 600 字以上的字符串截断、长列表只留前 20 项、去掉信封里与顶层重复的 `data` 副本，截断处写「要全文传 full=true」；传 `full=true` 才原样透出。失败回执单独一档（6000 字 / 50 项），排障证据不能被摘要吃掉。构建/安装失败的 `summary` 取编译器定位行（`e: file:…`）、`> Task … FAILED` 或 Gradle `* What went wrong:` 首段，三档都没有就照实写「输出里没有可定位的错误行，要原文传 full=true」，绝不拿 `59 actionable tasks…` 这类统计行冒充结论；构建成功回执不再附 `buildStdout`/`buildStderr`。

**Why:** 实测单会话 94 次 MCP 调用回 24.6 万字符，其中 android 构建 14 次占 8.8 万，大半是 60–80 行 UP-TO-DATE 清单与重复信封；5 次构建失败的 message 只回任务统计行，真正的 `e: file:///…kt:14:43` 埋在 details 里，白多一轮取证。

**How to apply:** 压缩只在桥（`guard/mcp_hub.py` 的 `_condense`/`_text_result`）做，网关 `/v1/*` 与 App 仍回全量，要全量的调用方显式传 `full=true`；新增能力别把大字段顺手塞进回执，失败详情靠 `_process_failure_details` 的 summary 定位、要原始输出再传 full=true；回包口径的测试在 `tests/test_mcp_hub.py` 与 `tests/test_tools.py` 的 FailureSummaryTest/InstallRetryTest。
