---
name: guard-tools-assist-not-replace
description: 守护工具只辅助 AI 不替代其能力：去重/截断/精简/能力隐藏一律移除，清单只留一份 MD
aliases: 辅助AI, 工具面精简, 删除检索模块, help删除, 能力隐藏, 过度限制
type: feedback
scope: global
layer: archive
created: 2026-11-23
updated: 2026-12-16
---

<!-- claim: id=C-32be21 kind=rule since=2026-11-22 links=- -->
### 工具只辅助、不替代 AI 的能力
守护侧工具凡是"逼 AI 多调一次"或"替 AI 做决定"的机制一律不保留：只读回包去重、超长截断、精简档（只给目录或首段）、能力隐藏与未列出名单全部移除；AI 自带工具（grep、websearch、git）能做得更快更好的就不自造一条。

**Why:** 2026-11-22 用户原话「GAR 的工具它是辅助 AI 不是将 AI 的能力给替代掉，像检索功能需要让 AI 有充足的自由空间」「去重 截断 精简 能力隐藏 都是限制 AI 的，整个移除」。实测守护代码检索单次 65–92ms 且只回行号、还要再 read 一次；自带 rg 5–60ms 一次带上下文。

**How to apply:** 加工具能力前先问"是不是替 AI 做了它自己能做的事、会不会逼它再调一次"；判据不是调用次数，而是有没有比 AI 原生手段更快更全。

<!-- claim: id=C-0cb1ec kind=judgment since=2026-11-23 links=C-43cec9 -->
### 能力清单只留一份 MD 当唯一入口
能力 id、参数、路径写在一份 Markdown 里，守护启动按现场重写；不保留 help、catalog 与 list/详情/自述这类接口让 AI 一问一答。安装类只暴露 Install，重连这类"装的时候发现没设备"的动作由工具层内部做，不暴露给 AI。

**Why:** 用户原话「Help 接口的调用频率太高了，AI 动不动就会去 Help」「Catalog 直接删掉吧」「Reconnect 是安装里面的一个自动执行脚本，不必给 AI」。

<!-- claim: id=C-c5e193 kind=judgment since=2026-11-23 links=- -->
### Agent 规则里不提守护工具、不教 AI 用自带工具
写 Agent 规则时不提守护自己的工具名，也不专门教它「用你自带的 grep/websearch」——不写它也会用；规则只写「不许全仓扫描、禁扫的地方不扫」这类边界。

**Why:** 用户原话「Agent 这样改就不要提及 Guard 了，AI 会默认使用自带工具」「不需要在 Agent 里面让 AI 用自带的工具，你不告诉它它也会用」。
