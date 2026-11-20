---
name: model-gateway-upstream-quirks（已退役）
description: 模型网关与上游的硬规则——窗口/输出上限不手写走默认值、OpenRouter 模型 ID 与 :free 后缀、思考载荷按实测适配、Open
aliases: 模型网关, OpenRouter, 上游配额, 思考载荷, 模型 ID
type: reference
scope: global
status: archived
created: 2026-11-20
updated: 2026-11-20
---

> 2026-11-20 退役：这类开发经验属「代码里随时能查到」的实现细节，不进现行记忆；原文留档仅供取证，不作现行口径。



<!-- claim: id=C-eb9816 kind=judgment since=2026-11-07 links=- -->
### OpenCode v2.2.6 的桌面 API / 配置供给面变化（2026-11-07 实测，升级事故适配的依据）
**OpenCode v2.2.6 的桌面 API / 配置供给面变化（2026-11-07 实测，升级事故适配的依据）**：①serve 全部 API 挂 `/api/*` 前缀，老平铺路径回 SPA HTML；`/api/*` 强制 HTTP Basic（用户名 opencode，密码由 `OPENCODE_SERVER_PASSWORD` 注入，不设则每次随机生成且只打进日志，桥拿不到就 401 空转）。②供应商与模型的真相源换成 `GET /api/model`（全量模型行：providerID/modelID/name/cost/capabilities，settings.disabled 过滤网页端开关）＋ `GET /api/provider`（集成目录：id/name/activation/settings），`/config` 文档层里集成供应商不再带模型清单、不再回显 apiKey——老口径读 /config 拼快照会把 opencode-go 判成未连接，Go 分组与守护 App 的 Go 卡片随之消失。③问答改 form 三件套（`/api/form`、`/api/session/{id}/form/{fid}/reply` 请求体 `{"answer":{fieldKey:值}}`、`DELETE /form/{fid}`），权限应答改 `POST /api/session/{id}/permission/{perID}/reply`，请求体 `{"decision":"once|always|reject"}`（单数 permission），serve 回 204 空体、终态靠 permission.replied 事件；事件字段 permission→action、patterns→resources。④配置键 `permission`（宽松形状）改为 `permissions`（规则集数组 `[{action,resource,effect}]`，effect=allow|deny|ask），旧键仍被兼容执行（deprecated）。适配原则：守护桥的入站契约不变，引擎形状差异全部收敛在桥层翻译回旧形状。

<!-- claim: id=C-01d393 kind=judgment since=2026-10-23 links=- -->
### 窗口与输出上限不手写，走上游默认值
窗口与输出上限**不手写，走上游默认值**。上游 `GET /v1/models` 只返回模型 id、不公布窗口字段；聚合上游同一模型不同请求撞到的窗口本身就不一致，"取上游唯一配置"这条路不成立。更关键的是配错窗口会连坐自动压缩：配大了会话长了撞上游 400；配小了会把压缩预算（窗口 − 输出预留 − headroom）挤成负数，压缩插件每步抛错、只提示一次就静默跳过，表现成"从不主动压缩"，会话最后撞墙失败。反证（2026-10-23 实测）：原以为"先查上游再按实测值手写窗口"最稳，实际是先手写了一个偏小值导致自动压缩全程静默失败、两个会话因此上下文超限而死。

<!-- claim: id=C-3900b2 kind=judgment since=2026-09-07 links=- -->
### 聚合网关对 `max_tokens` 有独立硬上限，超过即回 400 `inva…
聚合网关对 `max_tokens` 有独立硬上限，超过即回 400 `invalid_request`，文案是统一的「当前请求参数无效，被官方返回 400 错误。请清理会话、调整客户端配置后重试」，和「会话脏了」无关。实测 TokenHub 的 `deepseek-v4-flash` 上限为 196608：196608 及以下 200，197000 起 400。字段名不可信，只能看真实载荷（如 `gen_ai.request.max_tokens`）判断。

<!-- claim: id=C-a15071 kind=fact since=2026-09-07 links=- -->
### OpenRouter 模型 ID 固定为「厂商名/模型名」（斜杠是 ID 的必要…
OpenRouter 模型 ID 固定为「厂商名/模型名」（斜杠是 ID 的必要组成部分），免费版是在对应付费 ID 后加 `:free` 后缀（如 `deepseek/deepseek-v4-flash:free`），Base URL 与 API Key 和付费版完全一致。缺 `:free` 后缀不会报错，而是静默路由到付费版产生扣费；配不存在的 ID（如 `deepseek-v4.1-flash-free`）直接失败。实时可用的免费模型清单以 `GET https://openrouter.ai/api/v1/models` 或官网 `max_price=0` 筛选页为准，不存在独立免费模型站点，也不臆测某模型是否免费。

<!-- claim: id=C-d7606f kind=rule since=2026-10-27 links=- -->
### 思考载荷按上游实测适配，不按字段名推断
思考载荷按上游实测适配，不按字段名推断：TokenHub 的 glm-5.3 不接受通用 `thinking:{type:"enabled"}`，用上游认可的 `reasoning_effort` 形式；把默认档错误映射成关闭思考会真实关闭 reasoning 并降低答案质量。TokenHub 的 GLM 分组已于 2026-10-27 到期、替换为 deepseek-v4-flash，该模型接受 `reasoning_effort:"off"`；新模型的思考载荷同样必须实测验证。**挡位不治思考爆炸（2026-11-07 实测）**：tokenhub/deepseek-v4-flash 同一 prompt 对比 `reasoning_effort`，reasoning 生成 token 默认档 97 / medium 174 / low 480——挡位行为不单调，默认反而最轻，low 更重；agent 会话里轮均上万字思考是重上下文催生的行为问题，不是挡位问题，压它靠行为熔断不靠 effort。熔断落在 `~/AI/agents/opencode/rules/execution-loop-fuses.md`（连续零写入轮上限 5、"开始实现"宣告后必须 write/edit、同文件最多读两遍、检测脚本落盘 `~/AI/.tmp/` 等 6 条），经该目录 `opencode.json` 的 `instructions` 注入到下方会话；AGENTS.md 不动、`~/.config/opencode` 只是软链。注意 `opencode serve` 不热加载 opencode.json 本体（模型/供应商等配置改动需在会话空闲时重启 serve）；但 instructions 注入的行为类规则文件是逐请求装载，规则文件写入后同一会话下一轮即生效，无需重启 serve（2026-11-07 两次实测）。与既有口径衔接：思考默认开、不因省钱省时关思考；agent 纪律档位默认 low 是当初 TRAE 侧的设定（该客户端已退役），OpenCode 侧维持默认挡。

<!-- claim: id=C-54b709 kind=rule since=2026-09-07 links=- -->
### OpenCode Go 推理网关（opencode.ai/inference）三…
OpenCode Go 推理网关（opencode.ai/inference）三条硬规则：①每次对话请求必须带 `x-opencode-session` 头（会话 id），缺失直接 400 MissingSessionID；②GPT/Claude/Gemini/Grok 线模型对中国地区直连返回 403 `unsupported_country_region_territory`，中国系模型（Qwen/GLM/Kimi/DeepSeek 直连可用）不受此限；③Console 余额归零后付费模型回 402 `Insufficient account funds`，`-free` 后缀模型只允许 OpenCode 自家客户端使用，第三方客户端鉴权能过但请求被 403 拒（不是 402）。这三个状态码是三种不同故障，分别对应"补头 / 换模型或代理 / 充值或换渠道"，判错时"地区拒绝"和"会话头缺失"要分开归因，别混成"网关不可用"。接入形态：没有自定义请求头配置位的客户端（TRAE 已退役，同类只有模型表单的客户端一样）要用 Go 只能走本地反向代理补头——守护里 bai_proxy 的内嵌线程回环转发口是现成骨架。

<!-- claim: id=C-17e512 kind=judgment since=2026-09-07 links=- -->
### OpenCode Go 的两个只读端点（上游已有、本地拿不到的事实，每次现取不手…
OpenCode Go 的两个只读端点（上游已有、本地拿不到的事实，每次现取不手抄）：用量 `GET https://opencode.ai/inference/go/v1/usage`，带 `Authorization: Bearer oc_sk_…` 回 `usage.rolling / usage.weekly / usage.monthly`，每档只有 `status`、`percent`（已用百分比）与 `resetsAt`（UTC ISO）——Go 是订阅制，没有"余额"这个数，页面要说"周额度/月额度已用多少%"，不许折算成金额冒充余额；定价 `GET https://opencode.ai/inference/go/v1/models` 无需鉴权即带每模型 `cost.text.input.price` / `cost.text.output.price`（USD/百万 token）与 `cost.text.input.cache.read/write`，部分模型另有 `cost.multipliers`（按 UTC 星期与时段生效的倍率，如工作日某两段 ×2），倍率的生效窗口在 `multipliers[].when` 里，展示层只说"高峰加倍"，别把倍率乘进基础价冒充现价。

<!-- claim: id=C-8d77aa kind=judgment since=2026-11-10 links=- -->
### Go 额度没有模型维度（2026-11-10 实测）
**Go 额度没有模型维度（2026-11-10 实测）**：`GET /inference/go/v1/usage` 那三段就是账号级唯一读数——`?model=gpt-6-luna&period=monthly` 回包与不带参数一字不变，`/v1/usage/<model>` 直接 404；`GET /v1/models` 每条只有 `limit.context` / `limit.output`（token 上限），官方文档里的"各模型月度美元额度"在接口里没有对应字段。响应体 `usage.opencode` 的 `allowance` 与 `list_cost` 相等，含义是**本次按 token 单价折算出的美元扣减量**（实测 glm-5.3-flash 一次 19 in / 3 out 回 `0.00000435` = 19×0.15/1e6 + 3×0.5/1e6），没有任何字段说"某模型还剩多少"。Go 计费时 OpenCode 本地 `~/.local/share/opencode/opencode.db` 的 `session_v2.cost` 记 0，但 `event` 表消息级 `info.cost` 仍写 list cost，可按 `info.modelID` 累计**本机**用量（实测本周期 glm-5.3-flash 147 条消息合计 $0.3623，同期账号月额度显示 68%，以文档那档 $60 上限折算约 $40.8）：本机量与账号读数差一个量级，说明大头用量来自其他设备与客户端。

<!-- claim: id=C-d16ba7 kind=judgment since=2026-11-13 links=- -->
### 第三方 OpenAI 兼容订阅（Command Code 一类）接成自定义 pr…
**第三方 OpenAI 兼容订阅（Command Code 一类）接成自定义 provider 的三项实损（2026-11-13 实测对比）**：模型与价格和 OpenCode Go 一样，差别全在链路上——①**缓存路由**：Go 通路带 `x-opencode-session` 会话头，上游按它优化缓存；换成自定义 provider 这个头不一定发得出去，缓存命中率掉下来就是多花钱。②**思考档位不透传**：Go 的 DeepSeek 有 low/high/max 三档推理强度，自定义 provider 默认只原样转发标准参数，thinking 档位可能就用不上。③**用量统计为零**：自定义 provider 在 OpenCode 里显示的成本是 0，`/usage` 看不到真实花费。tool call 修复层在 OpenCode 客户端侧做，接哪家都照常生效，不必为这一条换供应商。结论口径：**要稳定运行仍用 OpenCode Go**，接第三方订阅主要是为了多一份能叠加的额度；第三方单价、额度档位、抵扣系数属时点价格结论，不写进记忆，用时现查。

<!-- claim: id=C-553dda kind=rule since=2026-10-28 links=- -->
### 配置改动面
配置改动面：整体更换某上游的模型（套餐到期换型号）时固定涉及四处——网页版配置、桌面版配置、守护模型库、密钥库模型清单；守护模型库变更后还需同步接入的 Agent 端配置并重启才生效，只改一处会留下其余链路仍指向旧模型。Bridge（OpenCode 引擎）的模型配置与守护的模型配置各自维护，不能互相投影或回写；Bridge 配置在 `~/AI/agents/opencode/opencode.json`（provider 段，apiKey 走 `{env:NAME}` 引用），密钥由 launchd 作业 com.bridge.env 提供，该作业不可删除。Goose 已于 2026-10-28 删除、PI 已于 2026-11-05 随聊天接口层改名退役，勿再找它们。

**Why:** 旧默认值和已下架模型会造成截断、请求失败或升级后反复复活；两端互相投影会覆盖用户修改。OpenRouter 漏后缀会静默扣费。OpenCode Go 三类错误在同一个对接周期内全部出现且极易互相误判，把 402 当 403、把缺头 400 当网关故障会各走错一条排障路。

**How to apply:** 先确认目标系统，再按该系统的正式设置入口修改；核对真实载荷和回包。窗口与输出上限一律用默认值，确需改动先确认压缩预算仍为正、重启后实测压缩真的触发过一次；其余参数按上游实测适配。遇到网关 400 且文案是兜底提示时先查日志真实载荷，再 curl 二分测出上限。配 OpenRouter 渠道先调 models 接口核对标准 ID 与 `:free` 后缀；404 或误扣费先查 ID 格式而不是密钥与 Base URL。任何第三方客户端初次接 Go 先用"带 session 头的 1-token 中国系模型请求"做连通性探针，再逐步试付费模型。
