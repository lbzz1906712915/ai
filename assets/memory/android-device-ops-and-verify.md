---
name: android-device-ops-and-verify
description: Android 设备操作与实测纪律——构建安装只走守护工具、设备状态以实时发现为准、无线调试配对与重连三级、实测前先核对装机包版本
type: feedback
scope: global
created: 2026-08-29
updated: 2026-11-07
---
构建与安装：Android 构建、安装和校验只调用守护工具（`guard_android_build_install`），不在工具外运行 Gradle/Java/SDK/ADB，不自行改写目标设备，不自动启动 App。设备安装和调试以守护端实时发现、设备卡授权、`debugTarget` 和物理序列号为准，不凭旧地址、别名、缓存、安装回执或 `adb devices` 猜目标。安装不得改动用户系统设置；若厂商安装器改变横竖屏开关，只能恢复安装前原值。界面由用户手动验证，构建前先清理残留。

设备操作读法：优先用 ADB UIAutomator 读取 text、content-desc、resource-id、bounds，动作后再读一次控件树验证；只有控件树缺失或表达不了纯图标、自绘界面、颜色、视觉布局与实际渲染时才截图，并尽量缩小范围。定位用户指定的 App 要先核对显示名，不凭包名关键词猜。设备指标必须来自真实系统数据，读不到就显示读取中、不可用或原因。

只读安装产物：不得直接修改 `node_modules`、安装包或第三方插件源码，也不使用运行时篡改安装文件的补丁。行为变化优先走正式配置，再走用户自己的外围插件或适配层，最后向上游反馈；用户自己编写的插件源码除外。诊断可读安装代码，修复必须落在可持久化配置、正式源码或用户插件中。

无线调试配对：HyperOS 要求开发者选项里开启「USB 调试（安全设置）」；配对码只在配对对话框开启的几十秒内有效，页面刷新会换端口，屏幕锁屏或切后台即作废。同一配对码、同一端口直连被拒时根因常在 Mac 侧 adb 密钥损坏而非配对码，与手机侧授权无关。换密钥并完成一次配对后两端留存密钥，后续端口变化可自动重连，无需重复配对；仅密钥文件被删改或手机清除授权记录时才需重新配对。无线调试重启后连接端口必然变化，属固有行为。

重连三级（2026-10-28 硬化）：mDNS → 持久化 last-good 端口（`~/.guard/state/android-endpoints.json`）→ force 限时全端口扫描。端口变化后 Mac 的 Bonjour 缓存可能永远停在死端口（新广播到不了 Mac，AP 挡组播、单播直查设备也不应答），dns-sd 与 adb mdns 都只回旧记录——"重连失败"的根因是缓存死记录而非设备离线，排查时先重连一次看 stage 与 mdnsStale 字段。全端口扫描"实测 4 秒命中"曾是假象：launchd 起的守护 RLIMIT_NOFILE 软限只有 256，500 路并发 socket 开不出来、异常被当"端口关闭"吞掉，平板开放 45207 却报"开放端口 0"；已修为扫描前抬句柄软限、EMFILE 单独记账串行补探、并发降到 250/超时 0.6s、两段式先扫 30000+（adb 端口实测落点全在 3.5 万以上）命中即停，端到端实测守护自主扫回平板约 55s。HyperOS 无线调试子页无任何直达入口（内部 fragment `WirelessDebuggingFragment`，SubSettings 组件、开发者选项 action 带 `:android:show_fragment`、设置搜索页 query extra、`settings://jumpwireless` URI 全部被吞或落回列表页）；守护 APP 的最终方案是 ACTION_SEARCH 打开设置搜索页并把「无线」预写剪贴板，用户粘贴即出结果、第一条就是无线调试，别再试那四条死路。守护 APP 设备卡开关只反映繁忙保护位、与无线调试/连接无关，可直接点按切换（`POST /v1/android/busy`）；未连接时点卡片触发守护重连。

实测前核对版本：平板（192.168.1.64）DSHServiceManager 聊天报「连接失败：流已结束但未收到完成事件」时，serve 侧轮次实际完整跑完、守护事件泵也正常，真因是平板装的还是前一天 23:59 的旧包，而聊天链路的新逻辑只在当天本地未提交源码/新构建里；装新包后连续 3 轮消息全部正常。平板实测前先做两步核对——`adb shell dumpsys package com.lbzz.servicemanager | grep lastUpdateTime` 对比本地 `app/build/outputs/apk/debug` 产物时间与 git 工作区状态（核心文件有未提交改动时默认装机落后），不一致就先走 `guard_android_build_install`（project=service-manager，device=tablet）再测。

**Why:** 曾按"手机没授权"反复重试配对码多轮无果，实为 Mac 侧密钥损坏；平板断连被 mDNS 死记录误导；误装忙设备、抢占用户前台、安装器改变旋转开关、包名误认和假指标都造成过真实问题；旧包上对 UI 状态取证会把新代码里的显示路径当假想敌。安装产物会被升级覆盖，补丁只叠症状且难以复现。

**How to apply:** 先读守护的实时状态和 `debugTarget`，不可用就停下；只认可工具返回的构建、安装和校验事实。配对失败先核对「USB 调试（安全设置）」开关与屏幕常亮，再验证 Mac 侧密钥；密钥由守护程序备份托管，丢失走恢复而不是重新配对。设备掉线先调守护 android.reconnect（force），它会自己走 last-good→扫描链路；只有扫描也失败才怀疑平板侧开关或授权被清。排查 App 界面先取控件树，截图是降级手段不是默认路径。
