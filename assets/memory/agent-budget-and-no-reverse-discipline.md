---
name: agent-budget-and-no-reverse-discipline
description: 禁止逆向第三方库只查官方文档；思考档位默认 low；单轮超 40 次调用或 3 轮无结果停下汇报，上下文超 60K 主动交接
type: feedback
scope: global
created: 2026-11-05
updated: 2026-11-05
---
禁止逆向第三方库：不 javap 反编译、不解包 aar/jar 读字节码、不翻 gradle 缓存里的三方源码；要了解三方行为只查官方文档或直接读本项目代码。

预算与止损：思考档位默认 low，只有多方案权衡、复杂重构才升 medium，不许一上来长篇推理。单轮工具调用超过 40 次，或连续 3 轮改不出可运行结果，停下汇报，不许继续钻。上下文超过 60K 主动交接新会话，不靠压缩硬撑。修 bug 默认最小改动 + 一次构建验证，不做全量考古。

**Why:** 逆向产物不可维护且易误判版本行为；无预算的探索会跑飞（见 agent-runaway-loop-fuses）。

**How to apply:** 动手前估一下调用预算；触发任一止损线立即停下向用户汇报现状与卡点。
