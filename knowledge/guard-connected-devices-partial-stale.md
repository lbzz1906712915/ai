---
name: 装机漏装单台的根因：重连判据是列表为空而不是点名清单缺哪台
description: connected_devices 只在设备列表全空时才重连，掉一台会让装机静默漏装那一台
aliases: 手机没装, 只装上一台, connected_devices, 重连判据, 漏装
type: feedback
scope: global
layer: active
created: 2026-11-23
updated: 2026-12-16
---

<!-- claim: id=C-01effc kind=fact since=2026-11-23 links=C-0e45dc -->
### 结论： `guard/tools.py::connected_devices` …
**结论：** `guard/tools.py::connected_devices` 原来只在 adb 列表**完全为空**时才触发无线重连；平板还在线、只掉手机时列表非空，重连被跳过，`POST /v1/android/build` 的 `installedDeviceIds` 就只有平板一台，且 `ok:true`、没有任何警告。

<!-- claim: id=C-0e45dc kind=judgment since=2026-11-23 links=C-01effc,C-89fc28 -->
### 用户口述
**用户口述：** 「手机一直处于连接状态呀，按照接口的设定只要连接的设备都应该安装，接口出问题了吧」——接口确实出问题，不是手机的问题。

<!-- claim: id=C-89fc28 kind=judgment since=2026-11-23 links=C-0e45dc,C-4f1acb -->
### 根因（2026-11-23 实测）
**根因（2026-11-23 实测）：** adb 里两台都在时手动 `adb disconnect` 手机 → `connected_devices(None)` 返回只有平板，且调用前后 adb 列表都没变（一分钟内不重连）。判据写成 `if not transports:`，对「部分掉线」完全不生效。

<!-- claim: id=C-4f1acb kind=judgment since=2026-11-23 links=C-89fc28,C-cd526e -->
### 修法： 判据改成「点名清单 `config.ANDROID_KEEPALIVE_…
**修法：** 判据改成「点名清单 `config.ANDROID_KEEPALIVE_DEVICES` 里缺哪台」——只点名了 `deviceSerial` 时仍按单台语义不动；未点名时只要清单里有序列号不在 `by_serial` 就触发重连（先冷窗口 `force=False`，仍缺再 `force=True` 扫一次），最多两级。抽了 `_index_transports()` 复用。

**Why:** 装机是物理机维度的事，「列表非空」不等于「该装的都在」，静默漏装比报错更难发现——用户是在设备上看不到新版本才发现的。

**How to apply:** 以后任何「遍历全部已知设备」的逻辑都不能用「列表非空」当完成判据，要用点名清单逐台核对；装机后核对 `installedDeviceIds` 与 `ANDROID_KEEPALIVE_DEVICES` 的台数是否一致。

<!-- claim: id=C-cd526e kind=judgment since=2026-12-16 links=C-4f1acb -->
### 设备保活里手机离线不算任务失败
定时保活一轮结束，手机离线只记录「离线，已连续 N 次，X 分钟后再试」，任务状态照常算成功；只有端口可达但证书被拒（需在设备上重新配对）才标失败，隧道按自己的结果单独判定。

**Why:** 用户「方寸app定时任务设备保活，有手机离线是正常情况，不算任务失败」。

**How to apply:** 新加设备轮询/巡检沿用这套判定；别把「设备不在线」写成失败，也别让离线把整班任务标红。
