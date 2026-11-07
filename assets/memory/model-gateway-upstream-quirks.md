---
name: model-gateway-upstream-quirks
description: 模型网关与上游的硬规则——窗口/输出上限不手写走默认值、OpenRouter 模型 ID 与 :free 后缀、思考载荷按实测适配、OpenCode Go 的会话头/地区/计费三类错与两个只读端点
type: reference
scope: global
created: 2026-09-07
updated: 2026-11-07
---
窗口与输出上限**不手写，走上游默认值**。上游 `GET /v1/models` 只返回模型 id、不公布窗口字段；聚合上游同一模型不同请求撞到的窗口本身就不一致，"取上游唯一配置"这条路不成立。更关键的是配错窗口会连坐自动压缩：配大了会话长了撞上游 400；配小了会把压缩预算（窗口 − 输出预留 − headroom）挤成负数，压缩插件每步抛错、只提示一次就静默跳过，表现成"从不主动压缩"，会话最后撞墙失败。反证（2026-10-23 实测）：原以为"先查上游再按实测值手写窗口"最稳，实际是先手写了一个偏小值导致自动压缩全程静默失败、两个会话因此上下文超限而死。

聚合网关对 `max_tokens` 有独立硬上限，超过即回 400 `invalid_request`，文案是统一的「当前请求参数无效，被官方返回 400 错误。请清理会话、调整客户端配置后重试」，和「会话脏了」无关。实测 TokenHub 的 `deepseek-v4-flash` 上限为 196608：196608 及以下 200，197000 起 400。字段名不可信，只能看真实载荷（如 `gen_ai.request.max_tokens`）判断。

OpenRouter 模型 ID 固定为「厂商名/模型名」（斜杠是 ID 的必要组成部分），免费版是在对应付费 ID 后加 `:free` 后缀（如 `deepseek/deepseek-v4-flash:free`），Base URL 与 API Key 和付费版完全一致。缺 `:free` 后缀不会报错，而是静默路由到付费版产生扣费；配不存在的 ID（如 `deepseek-v4.1-flash-free`）直接失败。实时可用的免费模型清单以 `GET https://openrouter.ai/api/v1/models` 或官网 `max_price=0` 筛选页为准，不存在独立免费模型站点，也不臆测某模型是否免费。

思考载荷按上游实测适配，不按字段名推断：TokenHub 的 glm-5.3 不接受通用 `thinking:{type:"enabled"}`，用上游认可的 `reasoning_effort` 形式；把默认档错误映射成关闭思考会真实关闭 reasoning 并降低答案质量。TokenHub 的 GLM 分组已于 2026-10-27 到期、替换为 deepseek-v4-flash，该模型接受 `reasoning_effort:"off"`；新模型的思考载荷同样必须实测验证。

OpenCode Go 推理网关（opencode.ai/inference）三条硬规则：①每次对话请求必须带 `x-opencode-session` 头（会话 id），缺失直接 400 MissingSessionID；②GPT/Claude/Gemini/Grok 线模型对中国地区直连返回 403 `unsupported_country_region_territory`，中国系模型（Qwen/GLM/Kimi/DeepSeek 直连可用）不受此限；③Console 余额归零后付费模型回 402 `Insufficient account funds`，`-free` 后缀模型只允许 OpenCode 自家客户端使用，第三方客户端鉴权能过但请求被 403 拒（不是 402）。这三个状态码是三种不同故障，分别对应"补头 / 换模型或代理 / 充值或换渠道"，判错时"地区拒绝"和"会话头缺失"要分开归因，别混成"网关不可用"。接入形态：TRAE 的自定义模型不支持配置自定义请求头（官方确认），第三客户端要用 Go 只能走本地反向代理补头——守护里 bai_proxy 的内嵌线程回环转发口是现成骨架。

OpenCode Go 的两个只读端点（上游已有、本地拿不到的事实，每次现取不手抄）：用量 `GET https://opencode.ai/inference/go/v1/usage`，带 `Authorization: Bearer oc_sk_…` 回 `usage.rolling / usage.weekly / usage.monthly`，每档只有 `status`、`percent`（已用百分比）与 `resetsAt`（UTC ISO）——Go 是订阅制，没有"余额"这个数，页面要说"周额度/月额度已用多少%"，不许折算成金额冒充余额；定价 `GET https://opencode.ai/inference/go/v1/models` 无需鉴权即带每模型 `cost.text.input.price` / `cost.text.output.price`（USD/百万 token）与 `cost.text.input.cache.read/write`，部分模型另有 `cost.multipliers`（按 UTC 星期与时段生效的倍率，如工作日某两段 ×2），倍率的生效窗口在 `multipliers[].when` 里，展示层只说"高峰加倍"，别把倍率乘进基础价冒充现价。

配置改动面：整体更换某上游的模型（套餐到期换型号）时固定涉及四处——网页版配置、桌面版配置、守护模型库、密钥库模型清单；守护模型库变更后还需同步接入的 Agent 端配置并重启才生效，只改一处会留下其余链路仍指向旧模型。Bridge（OpenCode 引擎）的模型配置与守护的模型配置各自维护，不能互相投影或回写；Bridge 配置在 `~/AI/agents/opencode/opencode.json`（provider 段，apiKey 走 `{env:NAME}` 引用），密钥由 launchd 作业 com.bridge.env 提供，该作业不可删除。Goose 已于 2026-10-28 删除、PI 已于 2026-11-05 随聊天接口层改名退役，勿再找它们。

**Why:** 旧默认值和已下架模型会造成截断、请求失败或升级后反复复活；两端互相投影会覆盖用户修改。OpenRouter 漏后缀会静默扣费。OpenCode Go 三类错误在同一个对接周期内全部出现且极易互相误判，把 402 当 403、把缺头 400 当网关故障会各走错一条排障路。

**How to apply:** 先确认目标系统，再按该系统的正式设置入口修改；核对真实载荷和回包。窗口与输出上限一律用默认值，确需改动先确认压缩预算仍为正、重启后实测压缩真的触发过一次；其余参数按上游实测适配。遇到网关 400 且文案是兜底提示时先查日志真实载荷，再 curl 二分测出上限。配 OpenRouter 渠道先调 models 接口核对标准 ID 与 `:free` 后缀；404 或误扣费先查 ID 格式而不是密钥与 Base URL。任何第三方客户端初次接 Go 先用"带 session 头的 1-token 中国系模型请求"做连通性探针，再逐步试付费模型。
