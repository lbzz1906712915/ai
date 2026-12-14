---
name: 方寸语音输入：整条链路在 Mac 端，只留 Qwen3-ASR 一档
description: 方寸语音链路在 Mac 端，只留 Qwen3-ASR-1.7B；热词靠 logits 偏置，准确率收益在提示词不在更大权重
aliases: 语音识别, ASR, Qwen3-ASR, Fun-ASR, GLM-ASR, 热词, 离线语音, whisper, logits 偏置
type: project
scope: global
layer: active
created: 2026-12-02
updated: 2026-12-10
---

<!-- claim: id=C-b6d910 kind=judgment since=2026-12-02 links=- -->
### 方寸语音链路在 Mac 端，热词偏置不做事后纠错
手机只录音，16k PCM 交守护，Mac 常驻离线模型出字，手机不存模型。已弃用端上两遍离线模型（英语差、占 310MB）与事后大模型纠错（云端版已删，本地 4B 改错多于改对）。热词存 Mac 的 state/hotwords.json，手机只编辑，上限 100 条。

**Why:** 用户「将这一整条链路都放在麦克端吧，手机上面就不保留本地识别了」「热词应该就在麦克端处理」「先将云端的词语纠错给删掉」。

**How to apply:** 再改语音链路按 Mac 端常驻与热词偏置走，不加回端上模型或事后纠错；换模型先比热词命中，别只看通用准确率。

<!-- claim: id=C-97343d kind=judgment since=2026-12-10 links=C-b6d910 -->
### 只留 Qwen3-ASR 一档，设置页不再选引擎
2026-12-10 用户定：Fun-ASR 档已删，识别固定 Qwen3-ASR-1.7B-8bit；设置页「语音识别引擎」卡片与 `/api/v1/asr/engines`、`/api/v1/asr/engine` 一并撤掉，状态只回 ready/starting/error。热词仍存 `state/hotwords.json`，手机只编辑。

**Why:** 用户「现在不需要语音引擎选择了」。此前代码默认 Fun-ASR 与用户实际长期用的 Qwen3 分裂。

**How to apply:** 别再恢复双档或引擎切换接口；换权重只改 `dictation.ENGINE`，改完重启守护。

<!-- claim: id=C-4c1e77 kind=judgment since=2026-12-05 links=C-97343d,C-4d6159 -->
### 准确率靠提示词，换更大权重没用
同批 18 句里更大权重全不如 Fun-ASR-Nano-4bit：Whisper-large-v3 5.9/8.1/17.1%、Qwen3-1.7B 2.2/3.1/2.4%、FireRedASR2 2.2/8.5/2.4%，耗时还 1.3~6 倍。准确率在提示词：官方模板「如果没有相关信息，我们会留空」会让模型省掉句尾，热词块前置会顺着热词编。删句、后置热词、补「发音相同也按这个写法」，CER 从 6~9% 降到 0.5/1.9/0.0%。束搜索未采用。

**Why:** 用户「可以接受转录速度慢一点，提高识别的准确度以及我的那些热词要用上」，后又问「推荐一个识别比较准的，就算大一点也没关系」；实测证明更大更慢不等于更准。

**How to apply:** 再嫌不准先改提示词，别先换权重；必须用同批音频量 CER 与热词命中，阿拉伯数字先归一。

<!-- claim: id=C-4d6159 kind=judgment since=2026-12-05 links=C-4c1e77,C-8b2e14 -->
### 语音识别必须外网可用：内网不通自动切公网隧道
语音识别走与聊天同一条线路：先试家里局域网，连不上自动换公网隧道，白名单允许隧道来源；出门切隧道后限频探一下家里，通了就切回来。

**Why:** 用户「语音识别能不能在外网使用？也就是内网无法连接的时候，主动切换为外网」。

**How to apply:** 再动语音链路先保住「局域网优先、失败切隧道、回家自动切回」；后台预热也走同样地址回退。

<!-- claim: id=C-8b2e14 kind=judgment since=2026-12-06 links=C-97343d,C-4d6159 -->
### Qwen3-ASR 的热词只能靠 logits 偏置
热词写进 system_prompt 对 Qwen3-ASR 只是软提示，「会话」仍被压成「绘画」，换六种写法与 few-shot 都不动。改成自管采样（`stream_generate` + `make_sampler(0.0)`），给热词整词 token 加偏置。三道闸门缺一不可：偏置 +8；更长 token 本来就高分时不加；每个词只加一次。51 句 CER 0.00%，单句 0.7~0.9 秒。

**Why:** 用户「准确性优先，更大更慢一点都无所谓」，要求「会话」不再被识别成「绘画」。

**How to apply:** 热词不生效先看是不是只写了提示词；先量「单独偏置 / 偏置 + 回声抑制」两组；合成语音只验机制，别当真实准确率。
