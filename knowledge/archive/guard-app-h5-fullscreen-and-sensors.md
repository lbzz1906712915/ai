---
name: guard-app-h5-fullscreen-and-sensors（已退役）
description: 守护 App H5 扩展容器的两个能力——页头右上角全屏开关（藏页头、返回手势优先退出）与原生倾斜桥（http 页面不是安全上下文拿不到 d
aliases: H5 全屏, 倾斜, 传感器, 横屏, deviceorientation
type: project
scope: global
status: archived
created: 2026-11-20
updated: 2026-11-20
---

> 2026-11-20 退役：这类开发经验属「代码里随时能查到」的实现细节，不进现行记忆；原文留档仅供取证，不作现行口径。



<!-- claim: id=C-049458 kind=rule since=2026-11-11 links=- -->
### 全屏开关（2026-11-11 用户定）
**全屏开关（2026-11-11 用户定）**：`openH5Page` 的页头从「返回钮 + 标题」扩成「返回钮 + 标题(weight=1) + 右上角全屏钮」。钮用 `ic_fullscreen` / `ic_fullscreen_exit`（Lucide maximize/minimize，只有描边不依赖美术），点击走 `h5SetFullscreen(on, bar, btn)`：只把本页 `bar.visibility` 设 GONE，WebView（`weight=1`）自动吃满整屏，**系统状态栏不藏**。退出两条路：右上角同一个钮、系统返回手势（全局 `OnBackPressedCallback` 里在 `chatOverStack` 之后、`overlays` 判断之前判 `h5Fullscreen && h5FullscreenExit != null` → 先退全屏再谈退页）。此开关是容器级，所有 h5 插件通用；`onLeave` 里必须把 `h5Fullscreen/h5FullscreenExit` 复位，否则下次进别的插件一进来就是全屏。

<!-- claim: id=C-a9072e kind=judgment since=2026-11-11 links=- -->
### 为什么网页拿不到方向感应（2026-08-实测结论）
**为什么网页拿不到方向感应（2026-08-实测结论）**：扩展页由守护以明文 http（局域网 `192.168.x.x:8888` 或隧道 `8.137.213.214:16178`）托管，**不是安全上下文**，Chromium 直接不派发 `deviceorientation` / `devicemotion`，页面再怎么监听都只能得到"这台设备不支持方向传感器"。localhost 或 https 会正常，所以本地无头验证会误判成"网页这条路是通的"。唯一可靠解是原生读传感器、把数据推进页面。

<!-- claim: id=C-9b5d5c kind=judgment since=2026-11-11 links=- -->
### 原生倾斜桥
**原生倾斜桥**：`H5Bridge` 加 `startTilt(): Boolean`（同步回"有没有加速度计"，绑定动作 `runOnUiThread { h5StartTilt() }`——桥线程没有主 Looper，不能就地 registerListener）、`stopTilt()`。监听 `TYPE_ACCELEROMETER`，`SENSOR_DELAY_GAME` 采、按 33ms 自限流约 30fps，`evaluateJavascript("window.onNativeTilt&&window.onNativeTilt(gx,gy)")` 推**设备坐标原值**（单位 g，口径同 `accelerationIncludingGravity`），屏幕旋转补偿留在页面那一段 JS，不在原生再转一次。`h5TiltWanted` 记住"页面要过"，`onPause` 只解绑（省电）、`onResume` 续绑，`onLeave` 才 `h5StopTilt()` 连意愿一起清。

<!-- claim: id=C-2ae0ae kind=rule since=2026-11-11 links=- -->
### 页面侧优先级
**页面侧优先级**：`tilt.js` 的 `createTilt()` 先在构造时探 `window.GuardNative.startTilt`，有就 `source='native'`（先挂 `window.onNativeTilt` 再 startTilt，等 1200ms 没数据才降级）；没有或没数据才退回网页事件（`source='web'`，等 600ms）。两条路共用同一段 `feed()` 校准/死区/平滑，所以「归零」钮、开局自动归零对原生同样生效。符号口径实测钉死：原生/网页 g 都是"右侧压低时 x 为负"，故 `feed(-gx*57.3, gy*57.3)`＝右倾右走、顶边下压上走，增加数据源时不要改这条。

**Why:** 安全上下文是浏览器硬门槛，不是设备缺传感器；把传感器搬进原生、只保留一条 JS 输入口，网页侧换插件不用重写，也避免两套坐标补偿互相打架。

**How to apply:** 新插件要体感/方向输入，页面只写 `window.onNativeTilt` 并调 `GuardNative.startTilt/stopTilt`，不要自己监听 `deviceorientation` 兜底当主路；改 h5 容器页头或返回逻辑时，注意全屏判定要排在覆盖页栈之前，且 `onLeave` 必须复位全屏与 tilt。改动后 App 需重新构建安装（`guard_android_build_install`），插件需在「扩展」列表点「更新」（内容指纹变了）。
