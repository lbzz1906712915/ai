---
name: feedback-trial-models-rollback
description: 带 expires 尾缀的限时内测模型只试用不长期用，试用完回退正式版
type: feedback
scope: global
created: 2026-09-10
updated: 2026-09-10
---

**Fact:** DeepSeek 的限时内测中间版本模型（如 `deepseek-v4.1-flash-expires-on-0910`）不进官网新闻、也不在 `/models` 列表里，但用完整模型 id 直接调用可用；计费通常与正式版相同。用户的政策：这类限时版只做临时试用，不作为长期配置，试用完必须回退正式稳定版（当次即从 v4.1-flash 回退 `deepseek-v4-flash`）。

**Why:** 2026-09-09 用户听说有 v4.1 Flash 中间版要求切换，查证后配好；随后用户明确"我以为是能长期用的，换回来吧"——限时版到期即失效，不能当日常模型。
**How to apply:** 切换模型前先看 id 有没有 `expires-on-` 之类尾缀，有就向用户说明是限时版；配置只作临时验证用，验证完主动回退，不留在 profile 默认配置里。查证顺序：官网/更新日志 → `/models` → 完整 id 实测调用。
