---
name: guard-service-slots-and-monitoring（已退役）
description: 守护服务槽位与监控口径——FIXED_SERVICES 是唯一真相源、App 服务卡按 /status.servicesOrder 渲染不写
aliases: 服务槽位, FIXED_SERVICES, 监控, 端口, 服务卡
type: project
scope: global
status: archived
created: 2026-11-20
updated: 2026-11-20
---

> 2026-11-20 退役：这类开发经验属「代码里随时能查到」的实现细节，不进现行记忆；原文留档仅供取证，不作现行口径。



# 守护服务槽位与监控口径

<!-- claim: id=C-b5b547 kind=judgment since=2026-11-13 links=- -->
### 服务槽位唯一真相源是 `config.FIXED_SERVICES`
**服务槽位唯一真相源是 `config.FIXED_SERVICES`**（声明顺序即展示顺序），App 首页服务卡按 `/status` 回包的 `servicesOrder` 渲染，名称/端口/状态全取回包，**不再写死 id 与端口**（2026-11-13 用户定：守护加槽位或撤槽位不该逼 App 发版）。此前 `MainActivity` 里有一份 `listOf(Triple("bridge",…8897)…)` 的硬编码清单，已删；`tool-service` 的重复计数也一并去掉。

<!-- claim: id=C-7c1a0c kind=judgment since=2026-11-13 links=- -->
### 当前槽位（7 个）
**当前槽位（7 个）**：`practice-front`、`practice`、`tunnel`、`bridge`、`websearch`、`opencode-serve`、`mcp-hub`。

<!-- claim: id=C-ba3421 kind=rule since=2026-11-15 links=- -->
### opencode-serve`（4096）是 external 槽位
- **`opencode-serve`（4096）是 external 槽位**：它是 Bridge 的上游引擎，常以 `PPID=1` 的孤儿实例存在（桥重启时按端口认领）。守护只认领 + 探活，`external=True` 表示不 spawn、不 stop；它挂了桥表面仍健康、聊天直接 502，所以必须单独可见。
- **`mcp-hub`（MCP 中枢，AI 唯一入口）是 process_only 槽位**：stdio 型、没有监听端口，`cmd_match='scripts/mcp_hub.py'`（process 写 `python3`；2026-11-15 桥改 Python 实现后同步）按命令行认领，存活即健康；App 那格不显示假端口，标签写「进程」。
- **`tool-service` 撤槽位**：工具面与管理面是同一进程同一端口（单监听双面），列成服务等于把守护自己数两遍。`BUILTIN_SERVICES` 已清空。
- **指尖跟踪 18891 / 视线焦点 18892 整条退役**：算法已挪到手机本地插件（H5 里跑，未下载就不能用），Mac 侧 `guard/finger.py`、`guard/gaze.py`、8 条路由（`/api/v1/finger/{frame,algorithm,status}`、`/api/v1/gaze/{frame,algorithm,status,calibrate,stream}`）、`FINGER_*`/`GAZE_*` 常量、App 的 `FingerTrackActivity`/`FingertipOverlay`/`activity_finger_track.xml` 全部删除。VOG 的电脑端采集（launchd `com.lbzz.vog-controller`，127.0.0.1:18889）与本条无关，仍在用。

<!-- claim: id=C-875de8 kind=judgment since=2026-11-13 links=- -->
### 清理过的残留进程
**清理过的残留进程**（都绑了端口、无人调）：`8099`（h5/zombie 手工 `http.server`，绑全网卡）、`8790`（`~/.tmp/music-preview`，`--bind 0.0.0.0` 暴露局域网）、`19599`（`~/.tmp/practice-verify` 里与正式 Practice 19531 并存的第二个实例）。

**Why:** 用户问"是不是漏了 OpenCode 进程"，实测发现的不只是漏，而是两个方向都错：该监控的没槽位（opencode serve、mcp-hub），不该是服务的占了槽位（工具面、已迁走的算法）。服务卡写死端口让每次清单调整都要发版。

**How to apply:** 加/撤服务只改 `config.FIXED_SERVICES`，App 零改动；判定"该不该做成服务"看三条——有没有独立进程、端口是否独享、用户是否关心它的死活。纯接口能力（工具面、转发口 8898/8899）不进服务表。还未做的：`quota_relay` 与 `opengo_proxy` 端口号都是 8899（一个绑 `*`、一个绑回环），靠绑定地址侥幸共存，建议把 opengo 挪到独立端口。
