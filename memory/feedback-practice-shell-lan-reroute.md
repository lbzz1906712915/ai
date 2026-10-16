---
name: feedback-practice-shell-lan-reroute
description: Practice 壳必须局域网优先、隧道兜底，并能在运行中重新探测恢复局域网
type: feedback
scope: global
created: 2026-09-07
updated: 2026-10-10
---
Practice 壳不能因冷启动一次探测失败就永久锁定隧道。局域网候选必须带设备身份通过发现接口，局域网不可用时才退到隧道；运行中恢复网络、页面失败或回到前台时要重新探测并切回局域网。

**Why:** 局域网直连和隧道延迟差异明显，首开超时或发现请求缺设备身份都曾让壳只剩隧道，之后再也切不回来。

**How to apply:** 排查“APP 慢”先确认候选路由、发现授权和运行中重探，再判断服务本身；不要只调大请求超时。
