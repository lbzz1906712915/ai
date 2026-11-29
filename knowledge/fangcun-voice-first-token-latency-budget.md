---
name: 语音通话的首字延迟预算：DeepSeek Flash 达不到对话门槛
description: 语音通话要求首字 300–500ms 才像对话，DeepSeek Flash 各档实测 1.4–3.2 秒段
aliases: 首字延迟, 语音延迟, flash, ultrafast, 对话门槛
type: note
scope: global
related: fangcun-voice-call-pipeline-choice.md
created: 2026-11-30
updated: 2026-11-30
---

<!-- claim: id=C-6d8e51 kind=judgment since=2026-11-29 links=C-41a7c2 -->
### 语音通话的首字预算 300–500ms，DeepSeek Flash 不在这个区间
用户想用 DeepSeek Flash 跑语音。实测它的三个速度档首字延迟都在秒级，最少也要一秒多，加判停、识别、TTS 首帧后总延迟到三秒以上，做不出能插话的对话；要用语音就得换端到端语音模型或首字 300–500ms 的模型。

**Why:** 用户连续两轮问「Deepseek官方有没有提供对话功能？如果自己完善这一套配置，延迟能有多高」「Command Code…可以支持切换模型吗？使用Deepseek Flash」——关注点是能不能用便宜模型跑语音、而不是延迟原理。

**How to apply:** 被问「XX 模型能不能做语音通话」时，先给首字延迟量级与总链路预算再给结论，别只答功能有/没有；具体数值现测现报，不引用本条。
