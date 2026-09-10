---
name: feedback-model-config-from-upstream
description: 配置模型时以厂商/上游接口实时回报为准，不沿用已配置里的旧默认值
type: feedback
scope: global
created: 2026-09-07
updated: 2026-09-10
---
配置或修改模型参数（maxTokens、contextWindow 等）时，一律以厂商/上游接口实时提供的信息为准，不沿用已配置中的旧默认值。

**Why:** 2026-09-07 排查子任务反复"达到上限被中断"：bai 提供方四个模型在配置里写着 maxTokens=8192，实测厂商接口回报 glm-5.3-flash 合法范围 [1,131072] 且 131072 实测通过——8192 只是当初配 b.ai 时写死的默认值，并非厂商口径，长期掐断长输出任务。用户明确定性："统一使用上游提供的信息，而非沿用已经配置的模型信息"。

**How to apply:** 动模型配置前先实测上游（列模型元数据 + 用目标参数发最小请求验证），以上游回报为准写入；已配置的旧值只当线索不当依据。 Harness 侧真正生效的配置在 `~/.dsh/settings.yaml`（llm-pi-ai.providers），守护密钥库归档（8888 /v1/secret/llm）是第二份，两处都要改到再回读核对。
