---
name: feedback-practice-shell-lan-reroute
description: practice 壳 APP 慢的根因：首开探测失败即锁死隧道兜底；修复为失败重探+回前台补测
type: feedback
scope: global
created: 2026-09-07
updated: 2026-09-07
---
practice 壳 APP"接口特别慢/感觉走到隧道"的根因：壳冷启动只探测一次路由，首开时局域网探测没过（超时短或 Wi-Fi 未就绪）就锁定公网隧道地址，之后整个会话不再切回，哪怕已回局域网。修复三板斧：探测超时 350→700ms、页面加载失败后按局域网优先重探全部路由、APP 回前台时若仍挂隧道主动补测一次。

**Why:** 实测局域网直连 2ms、走隧道 58ms 起；壳代码原逻辑"开屏选定后不再切换"且失败钩子只原样重载，永远回不了局域网。

**How to apply:** 再遇"APP 慢但服务端快"先查壳的路由锁定行为，而不是查服务本身；局域网/隧道双路场景必须保留"运行中重探"能力。另外注意 18883 工具端口已退役，构建一律走 8888 单监听的 /v1/android/build；守护里安卓工程路径已迁到 `~/Library/Application Support/DeepSeekHarness/ai/Project/`，构建报旧路径错时先核这份配置。
