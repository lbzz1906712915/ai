---
name: feedback-goose-output-token-cap
description: Goose 请求的 max_tokens 由 models.dev 目录决定，聚合网关有独立硬上限，超限回 400 invalid_request；用 GOOSE_MAX_TOKENS 覆盖
type: feedback
scope: global
created: 2026-10-28
updated: 2026-10-29
---
状态更新（2026-10-29）：Goose 已于 2026-10-28 从本机彻底删除并由 Pi 替代，GOOSE_MAX_TOKENS 修法不再适用；"聚合网关对 max_tokens 有独立硬上限、超限回统一 400 兜底文案、字段名不可信只能看真实载荷"这些事实对任何客户端仍成立。
Goose 发给 OpenAI 兼容网关的 `max_tokens` 不是由自定义 provider 的模型条目决定，而是由 models.dev 模型目录中同名条目的 `limit.output` 决定；实测同一模型在不同 provider 下目录值不同，Goose 取到的可能是任何一个。自定义 provider JSON 里的 `max_tokens` 字段不生效（日志里仍是目录值），写它等于没写。

聚合网关对 `max_tokens` 有独立硬上限，超过即回 400 `invalid_request`，文案是统一的「当前请求参数无效，被官方返回 400 错误。请清理会话、调整客户端配置后重试」，和「会话脏了」无关。2026-10-28 实测 TokenHub 的 `deepseek-v4-flash` 上限为 196608：196608 及以下 200，197000 起 400。

有效修法：在 Goose 配置里设 `GOOSE_MAX_TOKENS`（配置项或环境变量），日志中 `gen_ai.request.max_tokens` 与 `model_config.max_tokens` 会变成设定值，请求随即成功。自定义 provider 里手写 `max_tokens` 是无效路径，别再试。

**Why:** 报错文案指向「清理会话」，容易误判为会话状态问题，反复新建会话无效；而真实差异只有一个数字（目录 384000 > 网关 196608）。字段名不可信，只能靠日志里的真实载荷判断。

**How to apply:** 遇到 Goose 400 且文案是网关兜底提示时，先查 `state/logs/cli/*/*.log` 的 `gen_ai.request.max_tokens`，再用 curl 二分测出网关上限，然后设 `GOOSE_MAX_TOKENS` 到上限内并重启 Goose 复测；改动前先确认该系统的压缩预算（窗口 − 输出预留 − headroom）仍为正。
