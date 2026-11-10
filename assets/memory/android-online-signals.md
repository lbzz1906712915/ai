---
name: android-online-signals
description: 设备上线信号三路互补自动补连——App 前台/回前台主动信号、Mac 侧 mDNS 事件监听、1.5 小时兜底巡检（2026-11-10 用户从 6 小时收紧），都汇到同一个保活任务共锁不双跑
type: project
scope: global
created: 2026-11-08
updated: 2026-11-10
---
2026-11-08 定案（替代旧「每 2 分钟无线保活」形态，旧任务当年因太勤被删）：无线调试三类动作源自动补连，每源独立兜到、最终都触发同一个任务：

- **设备 App 主动信号**：守护 App（`NetAnnouncer`，平板与手机都装）通过 `NetworkCallback onAvailable`（Wi-Fi 传输）与 `onResume`（回前台）POST `/api/v1/schedule/tasks/android_keepalive/run`；30 秒去抖、发送失败静默、下次网络事件再试。单播 HTTP 可靠，专补平板 mDNS 新广播到不了 Mac 的硬伤；App 进程被 HyperOS 冻结时发不出。
- **Mac 侧 mDNS 事件监听**（`guard/android_mdns_listen.py`）：长驻 `dns-sd -B _adb-tls-connect._tcp local.` 订阅 Add 事件（组播推送、应用层零轮询），只认清单内序列号（平板 c43806ba、手机 7PZHLB6DQKXWYDJN，见 `config.ANDROID_KEEPALIVE_DEVICES`）；启动回放前 5 秒不计事件、同实例 60 秒去抖；覆盖没装 App 的设备。
- **兜底巡检**：每 1.5 小时一班（2026-11-10 用户定从每 6 小时收紧：`ANDROID_KEEPALIVE_INTERVAL=5400`；曾论证"实测半天不动不断"，用户仍要更勤）。防前两路双哑（广播被挡 + App 冻结）静默失联。调度页的巡检标签按半点读成"每 1.5 小时巡检"（`schedule_label` 对 1800s 整倍数用小时小数式）。
- 三路都走 `schedule.run_now('android_keepalive')`：与定时一班共用任务锁绝不双跑；任务本体逐台核对（缺哪台只补哪台，先 mDNS→last-good，不中再升级限时扫描），都在线时只读一次 adb 设备列表，毫秒级。排班页被删除的任务 run_now 会抛 ValueError，各触发源要接住如实记日志。

**Why:** 轮询保活太勤曾被删除，纯 mDNS 事件又被本 Wi-Fi 挡平板广播实测打脸（新广播到不了 Mac，单播直查也不应答）；App 信号单机可靠但没装 App 的设备无人管。三路叠加后每路的死区都有另一路接住，代价是零轮询——在线时全部动作源只做一次设备列表读取。

**How to apply:** 排查"设备该连没连"时先问哪个信号源哑了：看 `guard.log` 的 `mDNS 收到设备上线事件` 行、App 运行流水（lastTrigger=manual 来自 App/监听触发）与兜底班的记录；改间隔只动 `ANDROID_KEEPALIVE_INTERVAL`（改完 launchctl kickstart 重启守护才加载）；App 侧排查看 `NetAnnouncer` 的 logcat（`NetAnnouncer` tag）。
