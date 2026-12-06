---
name: 方寸语音生成（火山方舟 Seed-Audio）
description: 生成音频直连火山方舟同步接口，不建模块；Key 存配置库 voice.ark，按分钟计费
aliases: 语音生成, 音频生成, 火山方舟, ark, seed-audio, 豆包语音, 时政早听配音
type: project
scope: global
created: 2026-12-06
updated: 2026-12-06
---

# 方寸语音生成（火山方舟 Seed-Audio）

<!-- claim: id=C-ark1 kind=judgment since=2026-12-06 links=- -->
### 2026-12-06 用户定：直连接口，不建模块
Key `36e002ea-…` 只对火山方舟有效，存进配置库 `voice.ark`（`GET /v1/secret/voice` 取），不落代码。

<!-- claim: id=C-ark2 kind=fact since=2026-12-06 links=- -->
### 接口与计费口径
`POST https://ark.cn-beijing.volces.com/api/v3/contents/generations`，模型 `doubao-seed-audio-1-5-261128`；回包 `content.audios[0].url` 只活 24 小时、限 100 次下载，必须当场下载。`usage.duration_ms` 是计费依据，单次输出上限 360 秒；口播稿定在五分钟以内（2026-12-06 用户定），一片直接出，不拆块、不做块间基频对齐。

**Why:** 语音是低频动作，为它常驻路由与模块不划算；URL 短时效决定了必须先下载再谈别的。

**How to apply:** 要出音频就一条 POST 拿 URL 立刻下载到 `/Users/mac/AI/output/`；平时不调，额度宝贵。

<!-- claim: id=C-ark3 kind=judgment since=2026-12-06 links=- -->
### 2026-12-06 用户定：固定音色 `zh_male_liufei_uranus_bigtts`
早听与所有口播一律用这个音色（`voice/speech_rate` 不额外设，走默认）。听了 9 个试听件后拍板，不再逐个试。换音色要用户重新拍板，模型自己别换。
