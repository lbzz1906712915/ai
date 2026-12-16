---
name: 方寸/OpenClaw 语音通话：只闲聊走端到端，要查资料工具就走分段
description: 语音通话方向仍未拍板：端到端只支持 OpenAI 且不能用工具，分段模式任意模型可用
aliases: 语音通话, 端到端, 分段模式, stt-tts, 插话, 首字延迟
type: project
scope: global
related: fangcun-voice-first-token-latency-budget.md
created: 2026-11-30
updated: 2026-11-30
---

<!-- claim: id=C-b2f0ae kind=judgment since=2026-11-29 links=C-41a7c2 -->
### 语音通话分两条路，用户还在选哪条
端到端实时语音模型延迟低但只绑 OpenAI（OpenClaw 里即 `talk.realtime.provider`），且不能查资料、跑工具；分段模式（`talk.realtime.mode: "stt-tts"`）任意模型都可用，代价是延迟高、插话体验弱。用户在方寸和 OpenClaw 上都问了这条路，尚未拍板用哪一条。

<!-- claim: id=C-41a7c2 kind=rule since=2026-11-29 links=C-6d8e51,C-b2f0ae -->
### 讨论语音方案先看插话与首字延迟，不看 TTS
语音对话的关键指标是「用户说完到第一个音节」的时间和能否随时打断；先做整段生成再朗读那条路是错的。用户自己的猜测「先满足文字转语音」已被纠正过，后续按「麦克风→判停→流式识别→流式生成→按句 TTS」这条流水线谈。

**Why:** 用户原话「语音通话应该是要先满足文字转语音吧 再以最快的思考速度 最简洁的回答方式来进行语音沟通 对吗」，随后连着追问 OpenClaw 能不能接别的模型、DeepSeek 有没有对话、Command Code 能不能切模型。他关心的是能不能换个便宜模型跑语音，不是要一段科普。

**How to apply:** 再谈语音先给两条链路的取舍（能否用工具 vs 延迟），并明确要求首字延迟压到 500ms 以内才谈得上对话；不要默认复述三段式流程或推销 TTS 供应商。
