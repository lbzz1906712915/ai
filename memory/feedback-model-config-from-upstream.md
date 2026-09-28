---
name: feedback-model-config-from-upstream
description: 模型参数以厂商上游实时口径为准且只走守护 upsert 写入口；手改 settings.yaml 会被"配置赢"吸收回旧值
type: feedback
scope: global
created: 2026-09-07
updated: 2026-09-25
---
配置或修改模型参数（maxTokens、contextWindow 等）时，一律以厂商/上游接口实时提供的信息为准，不沿用已配置中的旧默认值。

**Why:** 2026-09-07 排查子任务反复"达到上限被中断"：bai 提供方四个模型在配置里写着 maxTokens=8192，实测厂商接口回报 glm-5.3-flash 合法范围 [1,131072] 且 131072 实测通过——8192 只是当初配 b.ai 时写死的默认值，并非厂商口径，长期掐断长输出任务。用户明确定性："统一使用上游提供的信息，而非沿用已经配置的模型信息"。

**How to apply:** 动模型配置前先实测上游（列模型元数据 + 用目标参数发最小请求验证），以上游回报为准写入；已配置的旧值只当线索不当依据。改参数只有一个写入口：8888 `POST /api/v1/harness/models/upsert`（写库→投影 Harness `settings.yaml` 与 Goose），**不要手改 settings.yaml**——`harness_models._absorb` 的口径是"配置赢"，旧副本一出现就会被吸收回库并再投影出去，这正是"改过又退回旧值"的机制。守护密钥库归档（8888 /v1/secret/llm）是第三份快照，改完要一并刷新，否则它是下一次回退的种子。

**实测口径（2026-09-25 长文埋点回取，非厂商自述）：** b.ai `/models` 不回报窗口，只能实测。`qwen3.8-flash` 69.0 万 token 输入可通且开头暗号回取正确，70.0 万被拒（`Input token exceed the limit`）；`deepseek-v4.1-flash` 65.5 万可通；`glm-5.3-flash` 81.9 万可通；三家输出上限同为 131072。故 b.ai 三模型 contextWindow 由 128000（2026-08-29 抄 TokenHub 模板的旧值）改为 524288，留足余量又低于实测拒绝线。TokenHub 现在根本不带 contextWindow（回落 pi-ai 提供方默认 262144），128000 只剩 meta 还在用。

**边界（2026-09-22 用户定案）：** 这条只管"参数取什么值"，不管"清单里有哪些模型"。模型清单不再由上游 `/models` 目录决定——守护侧模型库（`~/.dsh/models.db`）是唯一真相源，首次从现有 Harness 配置整理入库，之后投影到 Harness 与 Goose；新增模型走 upsert 并带上游实测参数。别再把"去上游拉目录"加回读取路径，App 额度页同理（只给额度打加载态，模型与供应商名取自配置）。
