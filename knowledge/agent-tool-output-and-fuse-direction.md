---
name: agent-tool-output-and-fuse-direction
description: 单次读取上限拍板 50KB/2000 行不取 64KB；熔断按改判据不按放宽次数，宽根搜索拦截保留
aliases: tool_output, 读取上限, 50KB, 熔断方向, 误判率
type: feedback
scope: global
layer: archive
created: 2026-12-06
updated: 2026-12-17
---

<!-- claim: id=C-e3b7a0 kind=judgment since=2026-12-05 links=C-b1f4c2,C-bd3f2e -->
### 读输出上限拍板 50KB/2000 行，不取 64KB
单次工具结果上限按 50KB/2000 行定（`opencode.json` 的 `tool_output`），不取 64KB：从 50 提到 64 只多省 5 次读取，单次结果却多 4k token，且上下文压缩会被更早触发。这个上限对所有工具生效，shell 输出跑飞也按 50KB 进上下文。

**Why:** 用户听完三档（只改判据 / 提上限 / 不动盲扫拦截）说「坐第二档吧」；按实测对比表 20KB→99 次读、50KB→48 次、64KB→43 次，用户口径是最少成本换最大收益。

**How to apply:** 再调读取上限先看读取次数与单次峰值 token 的兑换比，别按「越大越省」直觉往上加；改上限必须与熔断的 skipBytes 同步。

<!-- claim: id=C-bd3f2e kind=judgment since=2026-12-05 links=C-b1f4c2,C-5c3e18,C-e3b7a0 -->
### 熔断规则的方向：改判据不只调阈值，也不删机制
熔断是为让 AI 少陷入循环，用户要的是「改判据本身」而不是继续加规则或放宽次数；宽根搜索拦截保留（本机 BSD grep 不认 .ignore，那是有效拦截），解释器与本机回环不算材料。用户接受先按推荐改、几天后再统计误判率。

**Why:** 用户「我设置熔断规则是为了更好地让AI执行任务，避免它陷入循环」「先按照你的推荐来，我会在几天之后再对误判率进行统计」，并追问「现在我做的所有AI相关的改动，有对AI产生负面作用的吗」。

**How to apply:** 再动 loop-fuse 先分类 trip 日志看误判率，改口径（什么算同一份材料）优先于改阈值；不要为省事直接删掉拦截。
