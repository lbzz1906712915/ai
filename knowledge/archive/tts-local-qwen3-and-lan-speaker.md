---
name: tts-local-qwen3-and-lan-speaker（已退役）
description: 语音合成用本地 Qwen3-TTS（豆包无免费途径）；音箱定时播放走局域网 DLNA 不用蓝牙；长任务别放 .tmp
aliases: Qwen3-TTS, 音箱, DLNA, 局域网播放
type: feedback
scope: global
status: archived
created: 2026-11-20
updated: 2026-11-20
---

> 2026-11-20 退役：这类开发经验属「代码里随时能查到」的实现细节，不进现行记忆；原文留档仅供取证，不作现行口径。



<!-- claim: id=C-5be178 kind=judgment since=2026-10-28 links=- -->
### 语音合成路线（2026-10-28 实测）
语音合成路线（2026-10-28 实测）：豆包语音只有火山引擎付费 API、需密钥，无干净免费方案；本机已部署开源 Qwen3-TTS，M1 离线可跑、9 种音色、语气可用指令调整，守护经 /api/v1/voice 系列接口供给。音箱定时播放不走蓝牙——小米音箱蓝牙模式需手动开启且存在省电休眠、自动退出等通病，定时可靠性不足；改走局域网 DLNA/HTTP 推送，联网即可、无需维持长连接，音箱断网自动回退 Mac 扬声器并记录。

<!-- claim: id=C-7d448d kind=judgment since=2026-10-29 links=- -->
### 逐句合成时，短句输入+收紧语气指令可解决拖尾音（2026-10-29 实测，37…
逐句合成时，短句输入+收紧语气指令可解决拖尾音（2026-10-29 实测，37 句逐句重合成拼整轨成功）。

<!-- claim: id=C-461443 kind=judgment since=2026-10-29 links=- -->
### 模型档位教训（2026-10-29 实测）
模型档位教训（2026-10-29 实测）：Qwen3-TTS 0.6B 4bit 量化小模型韵律不稳、易出怪音，用户实测判为不可用；换 1.7B 档后 8GB 内存机器稳定运行——峰值常驻约 1.5G，守护侧全局锁排队一次只合成一句，内存不叠加。换 TTS 模型只改守护侧模型名配置，不动 App、无需重装。

<!-- claim: id=C-ccbf41 kind=judgment since=2026-11-03 links=- -->
### 播完判定（2026-11-03 实测）
播完判定（2026-11-03 实测）：小爱音箱播完后长期仍报 `PLAYING`，靠 CurrentTransportState 轮询会一直挂到超时（实测 908 秒才回包，白占任务锁）。早听改成“推完就收工”：本地一次性 HTTP 服务把整轨写给音箱，SetAVTransportURI + Play 成功即返回（约 4 秒），音箱自己拉流；本地服务等文件被拉完由后台线程关掉，始终不轮询状态。要多播几遍就把内容重复进整轨文件（combined.mp3 曾为两遍 411 秒），而不是在代码里循环。

<!-- claim: id=C-e67978 kind=judgment since=2026-11-08 links=- -->
### 播完残留清理（2026-11-08 用户反馈，已落地）
播完残留清理（2026-11-08 用户反馈，已落地）：音箱播完后停在"暂停态"不自动退出；改由守护后台 daemon 线程按时长（`afinfo` 读出）加 120 秒余量补发一次 DLNA Stop，清掉残留会话，线程不占任务锁、仍不轮询。

<!-- claim: id=C-5327b3 kind=judgment since=2026-11-08 links=- -->
### 补 Stop 会被进程重启吃掉（2026-11-08 二次翻车）
补 Stop 会被进程重启吃掉（2026-11-08 二次翻车）：那条补 Stop 只是守护进程里的一个 daemon 线程，守护一重启线程就没了，音箱照旧挂着暂停态闪灯一整天（当天重启了二十多次）。修法：到点时刻写进 `state/morning-stop.json`，守护启动时读回来接着补（还没到点就按剩余时间等，已过点立刻发），Stop 真送达才销记录；过期超过一小时不再补，免得把用户正在听的别的播放掐掉。到点后音箱不在网上就每 60 秒重试，SSDP 异常也不让线程死掉。同一次播放前若又推了一轮，旧线程到点自动让位。手动「停止」送达时一并销记录。

<!-- claim: id=C-47de82 kind=rule since=2026-11-08 links=- -->
### 退出投播不等于发 Stop（2026-11-08 实测，型号 S12）
退出投播不等于发 Stop（2026-11-08 实测，型号 S12）：Stop 回 200 也只是暂停——推过去的文件还挂在"正在播放"上、灯继续闪；真退出要 `Stop → SetAVTransportURI（空 CurrentURI 顶掉当前项）→ Stop` 三发。这台音箱读不到状态：`GetTransportInfo`/`GetMediaInfo`/`GetPositionInfo` 一律 HTTP 412，所以"播完没播完"永远别指望轮询。它额外暴露 Queue/Playlist/QPlay/Favorites 服务：`Queue.RemoveAll` 能调通、`QPlay.GetTracksCount` 是少数读得通的状态（残留实测不在队列里，NrTracks 已经 0，就挂在 AVTransport 的当前项上）。注意音箱对并不实现的动作也回 200，"送达"不等于"生效"，这类改动只能拿音箱本身当验收。

<!-- claim: id=C-4ac5e0 kind=judgment since=2026-11-08 links=- -->
### 导出即发布（2026-11-08 用户明确要求，2026-11-12 起入口退役…
导出即发布（2026-11-08 用户明确要求，2026-11-12 起入口退役）：当时的做法是 TTS 逐句页点「导出」现场合并、**直接覆盖定时任务在播的 `~/AI/output/时政早听.mp3`**（固定文件名）。“导出即发布”这条口径仍然成立，但入口换成 AI 侧接口 `guard_tts_synthesize`（out 默认就是同一个文件），逐句页已从 App 摘掉，见 [tts-ai-interface-whole-track](tts-ai-interface-whole-track.md)。

<!-- claim: id=C-735d1e kind=rule since=2026-11-08 links=- -->
### TTS 产物目录（2026-11-08 实测翻车）
TTS 产物目录（2026-11-08 实测翻车）：逐句音频和文案原本住 `~/AI/.tmp/TTS/`，凌晨兜底清理把隔夜未动的 24 句 wav 整个删掉（状态文件标 ready、文件全 404）。已整体搬到 `~/AI/output/TTS/`——output 目录不被临时清理碰；逐句链路 2026-11-12 已退役，这批老产物（含 `旧版时政早听-2026-11-08.mp3`）只当存档留。

**Why:** 蓝牙链路实测连不上且稳定性差，局域网方案验证可正常播放与停止；豆包免费路线排查后确认不存在，重查一次浪费一整轮选型。

**How to apply:** 再需要合成整篇朗读直接走 MCP `guard_tts_synthesize`（App 的逐句页 2026-11-12 已退役），不再搜豆包免费方案；音箱播放一律用局域网链路，前提音箱与 Mac 同 Wi-Fi。出片即覆盖 `~/AI/output/时政早听.mp3`，不需要手工搬文件；给「导出/播放」这类要长期存在的成品找落点时选 `~/AI/output/`，别放 `~/AI/.tmp`（凌晨清理杀隔夜文件与正在运行的后台任务）。守护音色接口有 120 秒超时，整篇长文本合成走后台 CLI。

<!-- claim: id=C-0dd521 kind=judgment since=2026-11-16 links=- -->
### 队列写入实测不可用（2026-11-16，S12 在 192.168.1.14
队列写入实测不可用（2026-11-16，S12 在 192.168.1.14:9999）：设备确实暴露 xiaomi `Queue`（AddURI/RemoveAll/Reorder）、`Playlist`（Create/AddURI/SaveQueue…）、tencent `QPlay`（InsertTracks/RemoveTracks/GetTracksInfo/GetMaxTracks）三套服务，但用本机局域网 mp3 和公网 mp3 分别调 `Queue.AddURI`，回包都是 200 且 `NumTracksAdded=0`，`QPlay.GetTracksCount` 始终 0；`Playlist.Create` 直接 501 Not Implemented。所以早听音频没法进音箱自己的播放列表，只能挂 AVTransport 当前项——这是设备限制，不是实现没写。真要让音频出现在列表里，代价是给 Mac 常驻一个固定端口的 HTTP 服务（临时端口地址一旦失效就成了点不动的僵尸条目），而队列是持久状态、每天一条还会越攒越多，清理要靠 RemoveAll 连带清掉用户自己加的条目，不值得。想留着回放，就把 mp3 当共享文件放 Mac 上，别指望塞进音箱列表。
