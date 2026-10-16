---
name: harness-tokenhub-glm-thinking-effort
description: TokenHub glm-5.3 的思考能力必须按上游载荷实测适配，不能用通用 thinking 对象猜
type: feedback
scope: global
created: 2026-10-05
updated: 2026-10-10
---
TokenHub 的 glm-5.3 不接受通用 `thinking:{type:"enabled"}` 载荷；它使用上游认可的 `reasoning_effort` 形式。把默认档错误映射成关闭思考会真实关闭 reasoning，并可能降低答案质量。

**Why:** 同一道算术题的实测中，关闭思考的载荷答错，而 reasoning effort 载荷正常；模型“支持思考”不能只看配置字段名。

**How to apply:** 改该模型配置前先对照当前上游实测载荷；默认档不要偷偷关闭思考，任何参数映射变化都要用真实请求验证。
