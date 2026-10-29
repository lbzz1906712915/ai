---
name: feedback-adb-wireless-pairing
description: HyperOS 无线调试配对窗口期与开关要求；配对被拒先查 Mac 侧 adb 密钥，配对成功后自动重连
type: feedback
scope: global
created: 2026-10-25
updated: 2026-10-29
---
HyperOS 无线调试配对要求：开发者选项里开启「USB 调试（安全设置）」；配对码只在配对对话框开启的几十秒内有效，页面刷新会换端口，屏幕锁屏或切后台即作废。同一配对码、同一端口直连被拒时，根因常在 Mac 侧 adb 密钥损坏而非配对码，与手机侧授权无关。换密钥并完成一次配对后，两端留存密钥，后续端口变化可自动重连，无需重复配对；仅密钥文件被删改或手机清除授权记录时才需重新配对。无线调试重启后连接端口必然变化，属固有行为。

2026-10-28 补充：端口变化后 Mac 的 Bonjour 缓存可能永远停在死端口（新广播到不了 Mac，AP 挡组播、单播直查设备也不应答），dns-sd 与 adb mdns 都只回旧记录，"重连失败"的根因是缓存死记录而非设备离线。守护 android.reconnect 已硬化为三级：mDNS → 持久化 last-good 端口（~/.guard/state/android-endpoints.json）→ force 时限时全端口扫描（实测 4 秒命中并自动记忆）；排查时先重连一次看 stage 与 mdnsStale 字段，别再手工猜端口。

2026-10-29 补充：HyperOS 无线调试子页实测无任何直达入口——它是设置内部 fragment（WirelessDebuggingFragment），SubSettings 组件、开发者选项 action 带 `:android:show_fragment` 参数、设置搜索页带 query extra、settings://jumpwireless URI 全部被吞或落回列表页。守护 APP 的开关跳转最终方案：ACTION_SEARCH 打开设置搜索页（可用）+ 把「无线」预写剪贴板，用户粘贴即出结果、第一条就是无线调试。别再试上述四条死路。

2026-10-29 补充二：守护全端口扫描"实测 4 秒命中"是假象——launchd 起的守护 RLIMIT_NOFILE 软限只有 256，500 路并发 socket 直接开不出来，异常被当"端口关闭"吞掉，平板明明开放 45207 却连报两轮"开放端口 0"。已修：扫描前抬句柄软限、EMFILE 单独记账串行补探、并发降到 250/超时 0.6s、两段式先扫 30000+（adb 端口实测落点全在 3.5 万以上）命中即停；端到端实测守护自主扫回平板（约 55s）。守护 APP 设备卡开关口径（用户定）：只反映繁忙保护位、与无线调试/连接无关，可直接点按切换（POST /v1/android/busy）；未连接时点卡片触发守护重连。

**Why:** 曾按"手机没授权"反复重试配对码多轮无果，实为 Mac 侧密钥损坏；换密钥后一次成功。误判方向浪费了整段排查。平板断连复发时又被 mDNS 死记录误导，直查设备无应答才确认广播根本到不了 Mac。

**How to apply:** 配对失败先核对「USB 调试（安全设置）」开关与屏幕常亮，再验证 Mac 侧密钥；密钥由守护程序备份托管，丢失走恢复而不是重新配对。设备掉线先调守护 android.reconnect（force），它会自己走 last-good→扫描链路；只有扫描也失败才怀疑平板侧开关或授权被清。
