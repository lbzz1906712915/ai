---
name: 方寸语音输入：整条链路在 Mac 端，端上离线模型已弃用
description: 方寸语音识别整条链路在 Mac 端（Qwen3-ASR），手机只录音；端上离线模型与事后大模型纠错均已弃用
aliases: 语音识别, ASR, Qwen3-ASR, 热词, 离线语音, whisper
type: project
scope: global
created: 2026-12-02
updated: 2026-12-03
---

<!-- claim: id=C-b6d910 kind=judgment since=2026-12-02 links=- -->
### 方寸语音输入：整条链路已搬到 Mac 端，端上离线模型弃用
手机只录音，16k PCM 交守护；Mac 常驻 Qwen3-ASR-1.7B-4bit 出字（中英混说、标点自带），手机不再存模型，设置里「离线语音」整组删除。已弃用：端上两遍离线模型（流式＋整句，英语差、占 310MB）。事后大模型纠错也弃用（云端版已删，本地 4B 实测改错多于改对），改用热词偏置：热词存 Mac 的 state/hotwords.json，手机只编辑，上限 100 条，靠前缀 KV 缓存使条数不影响耗时。

**Why:** 用户「将这一整条链路都放在麦克端吧，手机上面就不保留本地识别了」「热词应该就在麦克端处理」「先将云端的词语纠错给删掉」；Qwen3-ASR 每句 0.7 秒、静音不瞎编。

**How to apply:** 再改方寸语音按 Mac 端常驻与热词偏置走，不加回端上模型或事后纠错；热词走 /api/v1/asr/hotwords。

