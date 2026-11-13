---
name: android-online-signals
description: 设备上线信号三路互补自动补连——App 前台/回前台主动信号、Mac 侧 mDNS 事件监听、1.5 小时兜底巡检（2026-11-10 用户从 6 小时收紧），都汇到同一个保活任务共锁不双跑
type: project
scope: global
created: 2026-11-08
updated: 2026-11-13
---
2026-11-08 定案（替代旧「每 2 分钟无线保活」形态，旧任务当年因太勤被删）：无线调试三类动作源自动补连，每源独立兜到、最终都触发同一个任务：

- **设备 App 主动信号**：守护 App（`NetAnnouncer`，平板与手机都装）通过 `NetworkCallback onAvailable`（Wi-Fi 传输）与 `onResume`（回前台）POST `/api/v1/schedule/tasks/android_keepalive/run`；30 秒去抖、发送失败静默、下次网络事件再试。单播 HTTP 可靠，专补平板 mDNS 新广播到不了 Mac 的硬伤；App 进程被 HyperOS 冻结时发不出。
- **Mac 侧 mDNS 事件监听**（`guard/android_mdns_listen.py`）：长驻 `dns-sd -B _adb-tls-connect._tcp local.` 订阅 Add 事件（组播推送、应用层零轮询），只认清单内序列号（平板 c43806ba、手机 7PZHLB6DQKXWYDJN，见 `config.ANDROID_KEEPALIVE_DEVICES`）；启动回放前 5 秒不计事件、同实例 60 秒去抖；覆盖没装 App 的设备。
- **兜底巡检**：每 1.5 小时一班（2026-11-10 用户定从每 6 小时收紧：`ANDROID_KEEPALIVE_INTERVAL=5400`；曾论证"实测半天不动不断"，用户仍要更勤）。防前两路双哑（广播被挡 + App 冻结）静默失联。调度页的巡检标签按半点读成"每 1.5 小时巡检"（`schedule_label` 对 1800s 整倍数用小时小数式）。
- 三路都走 `schedule.run_now('android_keepalive')`：与定时一班共用任务锁绝不双跑；任务本体逐台核对（缺哪台只补哪台，先 mDNS→端口池，不中再升级限时扫描），都在线时只读一次 adb 设备列表，毫秒级。排班页被删除的任务 run_now 会抛 ValueError，各触发源要接住如实记日志。

**Why:** 轮询保活太勤曾被删除，纯 mDNS 事件又被本 Wi-Fi 挡平板广播实测打脸（新广播到不了 Mac，单播直查也不应答）；App 信号单机可靠但没装 App 的设备无人管。三路叠加后每路的死区都有另一路接住，代价是零轮询——在线时全部动作源只做一次设备列表读取。

**How to apply:** 排查"设备该连没连"时先问哪个信号源哑了：看 `guard.log` 的 `mDNS 收到设备上线事件` 行、App 运行流水（lastTrigger=manual 来自 App/监听触发）与兜底班的记录；改间隔只动 `ANDROID_KEEPALIVE_INTERVAL`（改完 launchctl kickstart 重启守护才加载）；App 侧排查看 `NetAnnouncer` 的 logcat（`NetAnnouncer` tag）。

2026-11-13 重连侧加固（`guard/wireless_adb.py` + `guard/schedule.py`），起因是平板 03:21 掉线后到 11:30 都没自己回来：

- **端口池**：`android-endpoints.json` 每台设备存最近 5 个成功端口（`recent`，新的在前；另记 `ip:<host>` 键），重连顺序 mDNS → 池内端口 → 限时扫描，命中都写回池子。只记一个 last-good 时每次换端口都得重扫 8 万个端口（实测 86 秒）。
- **广播脱节如实记账**：平板 mDNS 广播 39809、实际监听 38063（`ss -ltnp` 验过），广播没跟着端口变。连上后按实际端口记录，结果里带 `mdnsMismatch`，日志写"端口已按实际值同步"。
- **假在线探活**：巡检对 adb 列表里的无线传输做一次 TCP 探活，端口已死的先 `adb disconnect` 再重连——否则旧传输挂着 `device`，巡检一直报"全部在线"。
- **无广告按 IP 直连**：设备连 Bonjour 广告都没了（平板实录）时，`connect_host(ip)` 走端口池 → 扫描，不依赖广播。

**Why:** 2026-11-13 03:20 Mac 拿到新 DHCP 租约（`ipconfig getsummary en0` 的 LeaseStartTime），40 秒后两台同时掉线；手机 07:05 靠原端口广播回来，平板端口已变、广告还是旧值，且掉线后广告消失，按服务名重连的设备根本不会被尝试——这才是"掉一次回不来"的真因，不是休眠设置（平板 `wifi_sleep_policy=2` 本来就保持 Wi-Fi）。

**How to apply:** 再看这条故障，先查 `state/android-endpoints.json` 有没有 `recent`/`ip:` 键与 `guard.log` 的"端口已按实际值同步"；判断广播是否撒谎用 `dns-sd -L <实例名> _adb-tls-connect._tcp local`（广播端口）对比设备上 `ss -ltnp | grep adbd`（实际监听）。别再建议用户关休眠或常插电。

2026-11-13 触发侧收紧（用户报"保活报警太多"，实测昨天 470 次运行、其中定时班只占 17 次）：

- **自动信号闸门** `schedule.keepalive_gate()`：设备都在线、或离线设备还在失败退避里，就直接跳过——不跑任务、不写运行记录。mDNS 监听与设备 App 信号（`NetAnnouncer` 发 `{"auto": true}`，`control.py` 认这个标记）都先过闸；用户手点「立即运行」不带 auto，永远真跑。
- **失败退避**：同一台连续失败按 15/30/60/120 分钟翻倍冷却，冷却截止写进进程内表；恢复后清零。失败文案带"已连续 N 次，N 分钟后再试"。
- **扫描限流**：同一台设备全端口扫描 30 分钟内最多一次，冷却期内只走端口池（毫秒级），不再为一条事件付 86 秒。

**Why:** 三路信号源没有闸门时，设备离线期间每来一条事件就完整跑一轮并升级到全端口扫描；用户看到的就是成片相同失败。闸门把"设备都在线"这类无意义触发压成零记录，把"真掉线"压成退避节奏，同时保留手动与定时班两条真跑通道。

**How to apply:** 再遇到"某个巡检任务刷屏"，先分触发源统计（日志 `[manual]` vs `[schedule]`），再看闸门是不是被绕过；调节奏只动 `KEEPALIVE_BACKOFF_*` 与 `KEEPALIVE_SCAN_INTERVAL`，别改 App 侧去抖。
