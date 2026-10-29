---
name: harness-tokenhub-glm-thinking-effort
description: TokenHub glm-5.3 的思考能力必须按上游载荷实测适配，不能用通用 thinking 对象猜
type: feedback
scope: global
created: 2026-10-05
updated: 2026-10-28
---
TokenHub 的 glm-5.3 不接受通用 `thinking:{type:"enabled"}` 载荷；它使用上游认可的 `reasoning_effort` 形式。把默认档错误映射成关闭思考会真实关闭 reasoning，并可能降低答案质量。

状态更新（2026-10-27 实测）：TokenHub 的 GLM 分组已到期，替换为 deepseek-v4-flash，上游仅剩该模型可用；glm-5.3 的载荷结论仅在重新引入 GLM 时适用，新模型的思考载荷同样必须实测验证、不能按字段名推断。

状态更新（2026-10-28 实测）：deepseek-v4-flash 接受 `reasoning_effort:"off"`，与 Goose 的 `GOOSE_THINKING_EFFORT: off` 兼容，不构成请求失败原因；它的失败原因是输出上限，见 feedback-goose-output-token-cap.md。

**Why:** 同一道算术题的实测中，关闭思考的载荷答错，而 reasoning effort 载荷正常；模型“支持思考”不能只看配置字段名。

**How to apply:** 改该模型配置前先对照当前上游实测载荷；默认档不要偷偷关闭思考，任何参数映射变化都要用真实请求验证。
