---
name: dev-api-tunnel-switch-server-side
description: 接口外网开关在服务端：/api/v1/tunnel/route 写 tunnel-routes.json，开着还要过设备白名单，关着 403
type: project
scope: global
layer: active
created: 2026-12-16
updated: 2026-12-16
---

<!-- claim: id=C-ec99f2 kind=judgment since=2026-12-16 links=- -->
### 接口外网开关是服务端状态
开关调 POST /api/v1/tunnel/route，整表写 Core/state/tunnel-routes.json；网关对非回环来源按 METHOD + 路径模板查表，开着还要过 X-Android-ID 白名单，关着回 403 TUNNEL_ROUTE_DENIED。默认值按客户端真实请求校准：扫 App 的 Kotlin 与 h5/ 页面里发出的 api/v1 路径，命中的才默认开（现状 83 条，含 GET /api/v1/bridge/sessions 与会话历史、文件、听写、漫剧）；安装包、运行时修复、重启、分享、模型增删、联网搜索抓取这类只在电脑上用的默认关，POST /v1/memory/write 也默认关。ALWAYS_ON 固定开着：discovery、api-docs、api-docs/md、tunnel/route。

**Why:** 端上逐接口开关删掉后，用户 2026-12-16 指出它本意就是「服务端哪些接口可外网访问」，并按真实需求复核：会话列表这类防串 APP 的必须开，只给 AI/运维的别暴露；跨机写记忆也否掉了——别人家的 AI 直接写会破坏记忆结构与查重，改成它把上下文总结回来、由本机守护写。

**How to apply:** 新接口默认不开；要外网先打开开关，再用真实隧道地址验 403 → 可达；改默认值只改 tunnel_access.DEFAULT_ON 并同步 state 文件；端上不存第二份清单，别为暴露某条接口放宽 /v1/* 回环闸。跨机来的只收总结（结论/为什么/以后怎么做/文件路径），落记忆由本机按 memory.write 口径写。

