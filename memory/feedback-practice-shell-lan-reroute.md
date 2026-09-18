---
name: feedback-practice-shell-lan-reroute
description: practice 壳 APP 局域网仍走隧道的两个根因：探测失败锁死兜底；发现接口漏带设备号被 401 抹掉局域网候选
type: feedback
scope: global
created: 2026-09-07
updated: 2026-09-14
---
practice 壳 APP"接口特别慢/感觉走到隧道"的根因：壳冷启动只探测一次路由，首开时局域网探测没过（超时短或 Wi-Fi 未就绪）就锁定公网隧道地址，之后整个会话不再切回，哪怕已回局域网。修复三板斧：探测超时 350→700ms、页面加载失败后按局域网优先重探全部路由、APP 回前台时若仍挂隧道主动补测一次。

**Why:** 实测局域网直连 2ms、走隧道 58ms 起；壳代码原逻辑"开屏选定后不再切换"且失败钩子只原样重载，永远回不了局域网。

**第二个根因（2026-09-14 复现并修好）：** 守护程序给管理面加了设备白名单后，`/.well-known/dsh.json?service=practice` 对不带 `X-Android-ID` 的请求一律 401；而壳里 `PracticeBootstrap.fetchRoutes()` 恰好以 `deviceId=null` 请求发现接口（同类的 `/status`、`start` 都带了号，只有发现没带），于是两个发现入口全 401 → 候选表退化成「只剩公网隧道」→ 隧道探活一成功就锁死，`onResume` 的"补测 routes.get(0)"补的也是隧道本身，所以 09-07 那一轮超时调参完全没机会生效。修法：① `fetchRoutes(Context)` 带上 `getDeviceId(context)`；② 候选表缺局域网地址时用 `routes.add(0, bizBaseUrl())` 补到队首（隧道仍垫底），保证一次 401 不会再抹掉局域网候选。局域网地址排序靠"补到队首"而不是 `List.sort`，因为壳 `minSdk=23`（`List.sort` 要 API 24）。

**怎么确认走的是哪条路（服务端单边可测，不用看手机）：** `lsof -nP -iTCP:19531` 反复采样看 `:19531->IP` 的对端：局域网直连显示手机 IP（如 192.168.1.60），走 frp 隧道显示 127.0.0.1。另：`curl -H "X-Android-ID: <清单内id>"` 对比不带号，能直接复现 401→只剩隧道。设备白名单文件 `~/.dsh/practice-device-allowlist`。

**How to apply:** 再遇"APP 慢但服务端快"先查壳的路由锁定行为，而不是查服务本身；局域网/隧道双路场景必须保留"运行中重探"能力。另外注意 18883 工具端口已退役，构建一律走 8888 单监听的 /v1/android/build；守护里安卓工程路径已迁到 `~/Library/Application Support/DeepSeekHarness/ai/Project/`，构建报旧路径错时先核这份配置。
