---
name: 时政早听走本机扬声器，不用小爱音箱
description: 早听音频由 Mac 本机扬声器播放；弃用小爱音箱 DLNA 投播，因为音箱回 200 不代表真出声
aliases: 早听, 时政早听, 小爱音箱, DLNA, morning_audio
type: feedback
scope: global
layer: archive
created: 2026-12-07
updated: 2026-12-19
---

# 时政早听走本机扬声器，不用小爱音箱

<!-- claim: id=C-morn01 kind=judgment since=2026-12-07 links=- -->
### 2026-12-07 用户定：早听直接本机扬声器播放
早听音频只用 Mac 本机扬声器（afplay）播放，排班仍是每天 09:00；小爱音箱 DLNA 投播整条链路（SSDP 发现、SOAP 推流、播完补 Stop、state/morning-stop.json）全部删除，`/api/v1/voice/stop` 只负责杀本机播放进程。

**Why:** 用户「时政早听这个电视节目不需要用小爱音箱来播放，直接通过麦克扬声器播放。今天没播放成功」。12-07 09:00 与 09:03 两次推送都回「已推送」，09:00 那次补 Stop 到点还成功退出投播，但人没听到声音——这台音箱对每个 SOAP 动作都回 200，送达≠出声，守护只能拿到"送达"当成功。

**How to apply:** 再改早听只走 `morning_audio.play_once` 的本机播放分支；要恢复音箱投播得用户重新拍板，别自己加回 DLNA。
