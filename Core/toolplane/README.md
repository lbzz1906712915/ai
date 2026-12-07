# Guard 工具面契约（guard @8888 /v1/*，仅本机回环）

本目录承载 Guard **工具面**的接口契约：`openapi.yaml` + `schemas/envelope.schema.json`。
实现在上一级 `guard/tools.py`；行情抓取脚本在 `../scripts/`（只剩命令行外壳）——
**算法与口径在 `guard/services/`，上游渠道适配在 `guard/ports/`**，分层规则与运维说明见 `Core/README.md`。网关是一个 Python 进程、一个监听面（2026-09-06 端口统一）：
8888 同时承载管理路由（局域网，Android 管理器）与工具路由（本文件所述，仅本机回环来源可调，
非回环来源访问 /v1/* 一律 403）。

## 面定位

| 面 | 默认地址 | 消费方 | 职责 |
|---|---|---|---|
| 工具路由 | `http://127.0.0.1:8888/v1/*`（仅回环来源） | 中枢 MCP（`guard/mcp_hub.py`，各类 Agent 经它接入） | 工具 API、行情、构建安装、Git 资产同步 |
| 管理路由 | `http://127.0.0.1:8888`（/status /api/*） | Android 管理器、人工 | practice / tunnel / finger 启停与状态、日志、隧道额度；tool-service 内嵌于守护进程 |

正式 API 契约以 `openapi.yaml` 为准。工具面响应统一使用 `schemas/envelope.schema.json` 定义的 Envelope（service=guard）。

## 中枢 MCP（mcp-hub）：工具面到 Agent 的唯一桥

`guard/mcp_hub.py`（启动壳 `scripts/mcp_hub.py`）是 stdio MCP server，宿主配置里写一行
`python3 scripts/mcp_hub.py` 即接入（标准写法见 `~/AI/agents/mcp/guard-hub.json`，server 名 `guard-hub`）。
它优先问运行中的守护 `GET /v1/catalog?kind=capabilities` 拉接口清单，**守护不在线时退回
直接 import `guard.tools.capabilities()` 读本地清单**——旧 Node 桥在守护断连时以 0 个工具
启动、只能重启桥恢复，这条缺陷随实现一起消失。清单每 5 分钟刷一次，拉失败沿用上次。
对外暴露**一个**工具 `guard(op="能力 id", args={...})`（2026-11-21 起，原来 22 个具名
`guard_*` 定义共 2.1 万字符、每轮请求都要重发，合并后约 1.3 千字符）：GET 能力拼 query、
POST 能力转 body，响应原样透出。`op` 直接取清单里的 `id`，桥不重算规则；旧工具名
（`guard_search` 等）仍能在 `tools/call` 里按名字调用，但不在清单里、模型看不见。
参数说明看 `GET /v1/catalog?kind=capabilities` 每个能力的 `schema`（字段级 description），别猜字段；
`/help` 只服务 App 与运维，不必为查字段去调它。
2026-11-22 用户定：常驻清单只放每轮都可能用上的通用能力，**其余接口不再进能力目录**——
行情、B 站、构建装机、安卓配对/重连、梦境、OpenCode 会话、定时任务、Git、密钥、
文档/组件/接口文档/技能读取都只是普通 HTTP 路由（同一份 Envelope、同一台守护），
需要时直接调本机回环。桥与 `/v1/catalog` 仍然按 `capabilities()` 走，清单里只有一条，
模型每轮固定开销压到最小。

**接口管理只有一处真相源**：增删改 `guard/tools.py` 的 `capabilities()` 清单即可——
重启守护生效服务端，重启宿主会话生效 Agent 侧工具列表，桥本身永远不用改。
上一代 Node 手写转发桥已废弃删除（依赖包同步移除）；
Node 版 `mcp-hub/server.mjs` 已于 2026-11-15（P3.5）由 Python 实现取代并删除。

Agent 侧常驻能力只有一条（参数见 `GET /v1/catalog?kind=capabilities`）：

- `op="memory.write"`：记忆写入唯一入口，查重与校验内置（实质重复回 409 `MEMORY_DUPLICATE`）

判断标准只有一条：这条动作是不是每轮对话都可能用上、且没有平价替代。分类检索
（`GET /v1/search/all`）2026-11-22 摘出 MCP——记忆库只有 40 篇 16 万字，按关键词定位一遍 10 毫秒，
而检索要求每个词同篇共现（AND），口语问法命中率只有一半；
路由保留给 App 搜索页与人工排查。构建装机（`POST /v1/android/build`）、
安卓配对/重连、行情、B 站、梦境、OpenCode 会话、定时任务、Git、密钥、文档/技能读取
都是业务动作——用到才调，不为它们每轮付上下文成本。

其余业务接口都是普通 HTTP 路由，需要时直接 curl 本机回环；**有哪些路由、要传什么参数**：
`GET /help` 拿一级菜单 → `GET /help?module=某组` 拿那组路由与参数 → 正文（入参/出参/语义）
在 `assets/api-docs/<模块>.md`，也经 `GET /v1/api-doc/{module}` 读。同一句话不再另抄一份。

## 接口语义写在哪（2026-11-27 用户定）

**一条接口的全部语义只有一个家：`openapi.yaml` 那条操作的 `summary` + `description`。**
口径、`data` 各字段含义、边界与陷阱都写在 `description` 里，`guard/api_doc_md.py` 原样渲染进
`assets/api-docs/<模块>.md` 的「说明」段（App 文档页与 `GET /v1/api-doc/{module}` 读的就是它）。
本文件因此**不再逐接口叙述**——以前那 12 章手写叙述和规格讲的是同一件事，正文一改就两边漂移。

- 改接口语义：改 `openapi.yaml`，重启守护即重新生成 md（不重装 App）。
- AI 侧怎么用（口径、陷阱、与用户原则的关系）：看 `assets/skill/*/SKILL.md`。
- 有哪些路由：`GET /help`（不写在任何文档里，避免第三份清单）。

## 工具服务通用约定

- 工具路由随 8888 单监听运行，仅本机回环来源可调（非回环 403；例外：允许清单设备可读 `GET /v1/market`）。端口只有 `GUARD_CONTROL_PORT` 一个旋钮——`GUARD_TOOL_SERVICE_PORT` 是双监听时代遗留，已删除。
- 可传 `X-Request-Id`，服务会在响应 Envelope 和响应头中回传。
- 成功响应 HTTP 200；错误响应仍返回 Envelope，`ok=false`，具体原因在 `error.code`、`error.message` 和可选 `error.details`。
- CORS 不再通配：只回显自有来源（本机/局域网/隧道地址）的 Origin，带外部 Origin 的浏览器跨站请求一律 403；原生 App、curl 等不发 Origin 的请求不受影响。
- 更新、构建安装有副作用；行情和状态查询为只读。

## 错误码清单

`error.code` 全集如下（HTTP 状态即 `ToolError` 的 status；`retryable=true` 表示同类请求稍后重试有意义）。
本表由 `guard/tools.py` 的抛出点维护，`scripts/validate-contract.py` 会校验代码里的码是否都在此表内。

| code | HTTP | retryable | 含义 |
|---|---|---|---|
| `INVALID_ARGUMENT` | 400 | 否 | 字段格式不合法（按 label 指明是哪个字段） |
| `INVALID_BOOLEAN` | 400 | 否 | 布尔参数不是 true/false |
| `INVALID_DATE` | 400 | 否 | since 不是 YYYY-MM-DD |
| `INVALID_INTEGER` | 400 | 否 | 整数参数不是纯数字 |
| `INVALID_JSON` | 400 | 否 | 请求体不是合法 JSON |
| `INVALID_MESSAGE` | 400 | 否 | Git 同步 apply=true 但未给提交信息 |
| `INVALID_REPOS` | 400 | 否 | repos 不是 1-10 个仓库别名/路径，或含非法字符 |
| `INVALID_REQUEST_ID` | 400 | 否 | X-Request-Id 长度不在 1..200 |
| `INVALID_SYMBOL` | 400 | 否 | symbol 不是 6 位 A 股代码（可带 sh/sz/bj 前缀） |
| `OUT_OF_RANGE` | 400 | 否 | 数值参数越出允许区间 |
| `NOT_FOUND` | 404 | 否 | 接口路径不存在 |
| `PROJECT_NOT_FOUND` | 404 | 否 | project 不在可构建目录里 |
| `PLATFORM_UNSUPPORTED` | 501 | 否 | 构建入口是 .sh 而当前平台没有 zsh（Windows）时如实拒绝，不假装构建过 |
| `MEMORY_UNAVAILABLE` | 503 | 是 | 记忆目录不可读（/v1/memory） |
| `MEMORY_DUPLICATE` | 409 | 否 | 写入的记忆与现有文件实质重复（error.details.duplicates 列出冲突文件与证据）：改原文件，别新建第二份 |
| `MEMORY_FULL` | 409 | 否 | 现行记忆已到容量上限（error.details.capacity 给占用、上限与最久没被命中的几篇）：先合并或退役；确该留长就标 layer=archive |
| `DIGEST_UNAVAILABLE` | 503 | 是 | 会话正文解析失败（zstd 解压失败/正文不可读，非"文件不存在"） |
| `ARCHIVE_LEDGER_IO` | 503 | 是 | 提炼台账读写失败（权限/磁盘/内容损坏） |
| `LOOPBACK_ONLY` | 403 | 否 | 工具路由（/v1/*）仅本机回环来源可调，非回环来源拒绝（例外：允许清单设备可读 GET /v1/market） |
| `CROSS_ORIGIN_FORBIDDEN` | 403 | 否 | 浏览器带外部站点 Origin 的跨站请求被拒绝；原生 App/curl 无 Origin 不受影响 |
| `DEVICE_NOT_FOUND` | 409 | 是 | 指定设备未连接或未授权 |
| `BODY_TOO_LARGE` | 413 | 否 | 请求体超过上限 |
| `MESSAGE_TOO_LARGE` | 413 | 否 | 提交信息超过长度上限 |
| `ARTIFACT_NOT_FOUND` | 500 | 否 | 构建成功但 APK 产物不存在 |
| `BUILD_FAILED` | 500 | 否 | Gradle 构建退出码非 0 |
| `INSTALL_FAILED` | 500 | 否 | adb install 失败 |
| `INSTALL_VERIFY_FAILED` | 500 | 否 | 安装后 pm path 校验未通过 |
| `INTERNAL_ERROR` | 500 | 否 | 未分类异常兜底 |
| `INTERNAL` | 500 | 否 | 服务端自身状态不完整（如组件索引还没生成），不是调用方参数问题 |
| `VAULT_WRITE_FAILED` | 500 | 否 | 密钥库写入失败（权限/磁盘） |
| `VAULT_ITEM_LIMIT` | 400 | 否 | 密钥条目达到上限（先删几条再新增） |
| `VAULT_ITEM_NOT_FOUND` | 404 | 否 | 条目不存在（可能已被删掉，重新拉一次列表） |
| `VAULT_TOKEN_INVALID` | 401 | 否 | 密钥页令牌无效，重新进一次密钥页换取新令牌 |
| `VAULT_TOKEN_EXPIRED` | 401 | 是 | 密钥页令牌已过期，重新进一次密钥页换取新令牌 |
| `VAULT_TOKEN_DEVICE` | 403 | 否 | 令牌不是当前设备签发的（换设备或重装 App 后重新取令牌） |
| `VAULT_ITEM_NOT_FOUND` | 404 | 否 | 指定 id 的密钥条目不存在（可能已被删掉） |
| `VAULT_ITEM_LIMIT` | 400 | 否 | 密钥条目达到上限，先删几条再加 |
| `VAULT_TOKEN_INVALID` | 401 | 是 | 密钥页令牌无效（未签发或已从内存清除），重新进一次密钥页再试 |
| `VAULT_TOKEN_EXPIRED` | 401 | 是 | 密钥页令牌已过期（短时令牌），重新进一次密钥页再试 |
| `VAULT_TOKEN_DEVICE` | 403 | 否 | 令牌不是这台设备签发的，换回签发设备或重新签发 |
| `SCRIPT_MISSING` | 500 | 否 | 项目内脚本缺失（Git 同步脚本未随实现部署） |
| `GIT_SYNC_EMPTY` | 502 | 是 | Git 同步脚本未返回数据 |
| `GIT_SYNC_INVALID_JSON` | 502 | 是 | Git 同步脚本输出不是合法 JSON |
| `SEARCH_UNAVAILABLE` | 503 | 是 | 联网搜索上游没起或不可达（懒拉起 6s 内没就绪也算）；`details.upstreamCode=browser_unavailable` 时不可重试（本机未装 Playwright） |
| `SEARCH_UPSTREAM` | 502 | 是 | 联网搜索上游回了业务错误（站点拒绝、解析失败等），原因在 `details.upstreamCode` |
| `ANALYSIS_FAILED` | 502 | 是 | 低吸量能分析脚本返回 ok=false（QUOTE_FAILED/INCOMPLETE_DATA 等透传） |
| `CHAIN_SPREAD_FAILED` | 502 | 是 | 石化链价差脚本返回 ok=false（期货腿日K不可用/无共同交易日） |
| `HENGLI_FAILED` | 502 | 是 | 恒力石化综合分析脚本返回 ok=false 且未带具体错误码（兜底） |
| `MUYUAN_FAILED` | 502 | 是 | 牧原股份综合分析脚本返回 ok=false 且未带具体错误码（兜底） |
| `DIANTOU_FAILED` | 502 | 是 | 电投能源综合分析脚本返回 ok=false 且未带具体错误码（兜底） |
| `PAIR_FAILED` | 409 | 是 | 无线调试配对失败（手机端配对码过期或端口已变） |
| `CONNECT_FAILED` | 409 | 是 | 无线调试连接失败（配对成功但 connect 不通） |
| `UPSTREAM_EMPTY` | 502 | 是 | 上游脚本未返回数据 |
| `UPSTREAM_INVALID_JSON` | 502 | 是 | 上游脚本输出不是合法 JSON |
| `ADB_UNAVAILABLE` | 503 | 是 | 读不到 adb devices 输出 |
| `BUILD_TIMEOUT` | 504 | 是 | Gradle 构建超时 |
| `GIT_SYNC_TIMEOUT` | 504 | 是 | Git 同步（含 push）执行超时 |
| `INSTALL_TIMEOUT` | 504 | 是 | adb install 超时 |
| `UPSTREAM_TIMEOUT` | 504 | 是 | 上游脚本执行超时 |
| `FINANCIAL_FAILED` | 502 | 是 | 财报三大报表脚本回 ok=false 且未带错误码时的兜底码 |
| `SKILL_IO` | 503 | 是 | 技能库读写失败（./agents/skills 目录权限/磁盘 IO） |

兼容告警（不算错误，`ok=true` 时出现在 `warnings[]`，条目恒为 `{code, message}` 对象）：

| code | 出现接口 | 含义 |
|---|---|---|

## 接口校验

```bash
python3 scripts/validate-contract.py
```

该校验会检查 OpenAPI 路径、Envelope Schema 以及工具服务实现路由是否同步，并核对 `error.code` 与
`warnings[].code` 全集是否与本文件的错误码清单一致。行情/目录都是「一个资源 + `kind` 参数」，
具体 kind 取值与字段语义以 `openapi.yaml` 为准。
