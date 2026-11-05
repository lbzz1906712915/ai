---
name: feedback-openrouter-model-id-format
description: OpenRouter 模型 ID 必须为厂商名/模型名格式，免费版加 :free 后缀；漏后缀会静默转付费扣费
type: feedback
scope: global
created: 2026-11-05
updated: 2026-11-05
---
OpenRouter 模型 ID 固定为「厂商名/模型名」格式（斜杠是 ID 的必要组成部分），免费版是在对应付费 ID 后加 `:free` 后缀（如 deepseek/deepseek-v4-flash:free），Base URL 与 API Key 和付费版完全一致。缺 `:free` 后缀不会报错，而是静默路由到付费版产生扣费。实时可用的免费模型清单以 `GET https://openrouter.ai/api/v1/models` 或官网 `max_price=0` 筛选页为准，不存在独立免费模型站点，也不臆测某个模型是否免费。

**Why:** 实测踩坑：配置 deepseek-v4.1-flash-free 这类不存在的 ID 直接失败，漏写 :free 后缀则无提示转为付费调用造成意外扣费。

**How to apply:** 在任意工具里配置 OpenRouter 渠道时，先调 models 接口核对标准 ID 与 :free 后缀；404 或误扣费先查 ID 格式而不是密钥与 Base URL。
