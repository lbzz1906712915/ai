---
name: service-manager-chat-bridge（已退役）
description: 聊天接口层用 CLI 无关名字 Bridge 承载，底层引擎 OpenCode；桥常驻 8897，serve 由桥认领与监督，配置与密钥真相
aliases: 聊天桥, bridge, opencode.json, 引擎无关
type: project
scope: global
status: archived
created: 2026-11-20
updated: 2026-11-20
---

> 2026-11-20 退役：这类开发经验属「代码里随时能查到」的实现细节，不进现行记忆；原文留档仅供取证，不作现行口径。



<!-- claim: id=C-704e9c kind=fact since=2026-11-06 links=- -->
### 两层结构
**两层结构**：聊天接口层用 CLI 无关名字 **Bridge** 承载，底层引擎是 OpenCode（`/Users/mac/AI/assets/runtime/opencode/2.3.2/bin/opencode`）。`guard/opencode_bridge.py` 是常驻桥，监听 8897，内部拉起并监督 `opencode serve` 于 4096（cwd=`~/AI/agents/opencode`），职责：拉起/监督 serve、旁路跟 `/event` 维护会话 busy/idle、设备白名单（回环免检，局域网须带 `X-Android-ID`）、`/provider` 脱敏（剥 apiKey）、`/config/providers` 直接 404。`guard/bridge.py` 是守护协议层，只做转发＋会话元数据：发消息＝转发 serve `prompt_async` 即刻回 `sessionId`，`GET /api/v1/bridge/events` 把 serve `/event` 原样转给 App（零加工，端上自己解析映射），会话历史/清单/模型/问答走普通代理。引擎差异全部收敛在桥层，不泄漏进协议层与 App。

<!-- claim: id=C-1f0fee kind=fact since=2026-11-06 links=- -->
### 接口与命名
**接口与命名**：守护对外统一 `/api/v1/bridge/*`，`/api/v1/pi/*` 恒 404；App 端点前缀已换，聊天页交互契约（抽屉、SSE 事件、状态色、会话 chip、空态占位）全部保留，只换端点。服务槽位名 `bridge`（"Bridge 聊天桥"，端口 8897，健康路径 `/health`），列 `DETACHED_SERVICES`——守护重启不杀桥、不打断进行中轮次。错误码 `PI_*`→`BRIDGE_*`；`repair._bridge_run` 走 `opencode run`；`_bridge_default_model` 读 `opencode.json` 顶层 `model`；两份 openapi.yaml 的 tag/路径/operationId 全换。

<!-- claim: id=C-088027 kind=rule since=2026-11-14 links=- -->
### 配置真相源与密钥
**配置真相源与密钥**：OpenCode 配置在 `~/AI/agents/opencode/opencode.json`（provider：bai / deepseek，apiKey 用 `{env:NAME}` 引用，顶层 `"model": "bai/deepseek-v4.1-flash"`；tokenhub provider 已于 2026-11-14 整块删除），`~/.config/opencode` 只是软链。密钥由 LaunchAgent `com.bridge.env` 注入（`TOKENHUB_API_KEY` / `META_API_KEY`，两家 provider 删掉后这两个变量已无人引用，作业照旧保留），该作业不可删只能改名。守护拉起 opencode 时 PATH 前补 `/opt/homebrew/bin`（launchd 无 homebrew node），收敛为 `bridge.launch_env()`。opencode serve **不 hot-reload** `opencode.json`：改密钥/模型必须杀掉 serve 进程、桥 `ensure()` 重拉走 `launch_env()` 注入新 vault 密钥；桥认领活 serve 时旧配置继续生效，会被误判为"改了没效果"。

<!-- claim: id=C-c4dab9 kind=fact since=2026-11-06 links=- -->
### 模型清单单一真相源
**模型清单单一真相源**：只认 `GET /api/v1/models`（守护合成），回包为「OpenCode 引擎分组在前、模型库四家在后」——OpenCode Go 连上时按上游实时清单（`https://opencode.ai/inference/go/v1/models`，需带 UA，10 分钟缓存，`canonical_id` 首段＝厂商）拆成 `opengo-<vendor>` 分组，`opencode` 内置免费目录作 `opencode-free` 分组，模型库条目 `source=library` 照旧（现只剩 bai 一家）。**未连接的来源整组不列**（Go 未连时连上游都不打，只在 `notes` 里说明"配好密钥后自动出现"）。守护 `config.bridge_provider_for()` 把 `opengo-*`→`opencode-go`、`opencode-free`→`opencode`、模型库条目用 `BRIDGE_PROVIDER_ALIAS` 翻译（现只剩 bai 一条）；端上不认引擎侧命名。模型页与聊天页都从这一份读。守护读清单只查引擎是否已活（`bridge._bridge.alive()`），不顺手拉起 serve——模型页不能把进程拉起来。新增供应商模型先确认上游真能调通（调一次真实请求）再放进清单。OpenCode 内置 deepseek 供应商只有 `deepseek-flash`/`deepseek-v4-pro`，`deepseek-v4-flash` 会 404，靠模块级 `_MODEL_ALIAS` 映射且只对 deepseek 供应商生效，不误伤模型库里同名条目。

<!-- claim: id=C-4a5826 kind=rule since=2026-11-06 links=C-02cf3d -->
### 对外可达
**对外可达**：新增对外监听端口一律"全网卡监听＋设备白名单"，不做裸奔；frps 端口先问面板再改客户端，别在客户端硬凑代理名或端口。88FRP 的 frps 由面板统一管理，客户端侧新增代理会被拒（"未找到代理 … 的活跃隧道"），隧道端口必须用户在面板预分配。

<!-- claim: id=C-3a00ec kind=judgment since=2026-11-06 links=- -->
### b.ai 出口
**b.ai 出口**：b.ai 只能经本机 Clash 出口——系统 DNS 与国内 DoH 都把 api.b.ai 解析到 Twitter 段假 IP，旧 GeoIP 库还会把污染 IP 标成 CN 误直连。正解是用 DOMAIN-SUFFIX 域名规则钉住走代理（域名规则优先级高于 IP 规则），规则写进 Clash 规则增强独立文件以免订阅更新丢失；守护为此在回环开窄转发口 `guard/bai_proxy.py`（127.0.0.1:8898，明文 HTTP 进、HTTPS 出，Host 改写成 api.b.ai，响应按块回传保流式），OpenCode 的 bai provider baseUrl 指这里。不给引擎设全局 HTTP_PROXY——那是全局开关，Clash 一挂全部模型调用跟着挂。

<!-- claim: id=C-ef8be3 kind=rule since=2026-11-09 links=- -->
### 发消息先落模型再受理（2026-11-09 用户实测翻车）
**发消息先落模型再受理（2026-11-09 用户实测翻车）**：`send_prompt` 里会话级模型端点（`POST /session/:id/model`）必须设在 `prompt_async` 之前——prompt 一受理 serve 就用会话当时的模型起跑，先发后设的结果是当轮还走旧模型、第二发才换上新模型；设模型失败显式报错，不降级成悄悄用旧模型跑。顺序由 `tests/test_bridge.py` 的 `ops=['model','prompt']` 断言钉死。

<!-- claim: id=C-72df28 kind=judgment since=2026-11-06 links=- -->
### MCP 参数坑
**MCP 参数坑**：给引擎用的 MCP 桥参数如需数组/对象，桥侧在 POST 前把以 `[`/`{` 开头的字符串参数 `JSON.parse` 还原，工具描述注明"以 JSON 数组字符串传入"；对参数不做类型校验的客户端无感，只在严格 schema 校验的客户端暴露。

<!-- claim: id=C-a133d4 kind=rule since=2026-11-11 links=- -->
### 上下文成本开关（2026-11-11 实测官方 config schema 后定…
**上下文成本开关（2026-11-11 实测官方 config schema 后定的，全在 `opencode.json`，改完需重启 serve 生效）**：`compaction.buffer`＝留给新工作的空量百分比，默认 `"15%"`（即 85% 用量才自动压缩），现设 `"45%"`＝用量到 55% 就压；`compaction.keep.tokens` 默认 15000（摘要旁逐字保留的近况）；`tool_output.max_lines` 默认 2000、`max_bytes` 默认 51200，超线引擎自己把工具输出截断并落盘、只回头尾＋文件路径——这是引擎原生能力，不是我们写的钩子（v2.2.6 二进制实测没有任何 tool.execute.before/after 类插件钩子，别按老文档的钩子名设计守护侧工具）。现设 800 行 / 20480 字节。**省钱的真口径**：缓存读 ≈ 每轮上下文体量 × 剩余轮次，一段 20k 的输出躺在上下文里、会话还剩 100 轮就是 2M 缓存读；落盘＋按需读段只付确需的那几轮。水位罐显示按 55% 压缩点拉满（`WaveFillDrawable.waterLevelPct`），菜单与 toast 的百分比仍是实际用量，两侧别混。

**Why:** 名字绑死具体 CLI 后每换一次引擎都要全链路改名，成本随范围放大；用户明确要求"以后接别的 CLI 不用改名字"，所以接口名抽象为 Bridge、引擎差异收敛到桥层。模型清单一度两页不一致，端上就没有单一真相源。

**How to apply:** 涉及守护聊天接口一律说 Bridge、用 `/api/v1/bridge/*`，不出现 PI 字样；App 查日志认 `BRIDGE_*` 错误码。改引擎行为（供应商、模型、密钥）只动 `opencode.json` 与 `com.bridge.env`，不改 App 或协议层；改 `opencode_bridge.py` 后重启守护服务槽位 `bridge`。以后换引擎只替换 `opencode_bridge.py` 这一层适配。流式转发与幂等坑见 service-manager-chat-stream，端上交互契约见 guard-app-interaction-contract。
