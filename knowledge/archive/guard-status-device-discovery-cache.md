---
name: guard-status-device-discovery-cache（已退役）
description: 守护 /status 设备发现快慢路契约——发现走缓存快路永不等 mDNS 决策树、busy 每次现贴、构建安装决策路径仍现场发现；/sta
aliases: 状态接口, 设备发现, mDNS, 缓存, 快路
type: project
scope: global
status: archived
created: 2026-11-20
updated: 2026-11-20
---

> 2026-11-20 退役：这类开发经验属「代码里随时能查到」的实现细节，不进现行记忆；原文留档仅供取证，不作现行口径。



<!-- claim: id=C-f388a8 kind=judgment since=2026-11-11 links=- -->
### 事实：2026-11-11 用户报守护 App 工具页下拉刷新要加载很久
**事实**：2026-11-11 用户报守护 App 工具页下拉刷新要加载很久。排查定案：下拉一次拉五样——`/api/v1/tools`（宫格+核心坞）、`/api/v1/providers/credentials`（余额卡）、`/status`（服务卡+设备卡+debugTarget）、`/help`（词典）、`/api/v1/stocks/quotes`（行情轮询），前四样本机实测都在 30ms 内，唯独 `/status` 实测 35.3 秒。

<!-- claim: id=C-e42733 kind=judgment since=2026-11-11 links=- -->
### 根因：`/status` → `snapshot.snapshot()` → `…
**根因**：`/status` → `snapshot.snapshot()` → `tools.debug_targets()` → 每台设备 `connected_devices()`，`adb devices` 列表为空时现场跑一轮无线自动重连决策树（`adb mdns check` 15s 上限 → dns-sd 浏览/解析各 6s → `adb mdns connect` 20s → 直连 20s），最坏 35 秒全串在一次请求里；无线重连自带 45 秒冷却窗，所以"隔一会儿再下拉又是全价"。设备在线时这条路毫秒级——35 秒只在设备半掉线/不在 adb 列表时踩中。

<!-- claim: id=C-34f1b4 kind=rule since=2026-11-11 links=- -->
### 修法（快慢路拆分）
**修法（快慢路拆分）**：`tools.debug_targets` 拆成 `discover_cards()`（纯发现：key/name/serial/transport/discovered 五字段，慢路可缓存）＋繁忙态现贴（busy 只是一次快文件读，`debug_targets` 每次从文件读并现贴到缓存卡上）。`snapshot` 新增 `device_discovery_cached()`：有缓存立刻回（哪怕已过期，先回旧值再后台补算），TTL 20 秒，后台刷新单飞（上一轮没跑完不叠扫描），守护启动 `main()` 里 `warm=True` 预热，避免重启后第一个下拉吃冷缓存；从没算过才现场算一遍（只发生在启动后首个请求）。`/status` 从此永不等设备发现。

**Why:** 慢路（mDNS 决策树）与快文件读（busy）捆在一条同步请求线上，偶发的设备掉线会把整个首页刷新拖到 35 秒；而发现结果对展示面本来就是"上一拍的状态"，缓存不损失口径——busy 现贴保证设备卡开关即时生效，这是把"可缓存"与"必须新鲜"拆开的关键。

**How to apply:** 再动 `tools.debug_targets`/`snapshot.devices` 时守住三条边界：① `/status` 主路只吃 `device_discovery_cached()`，不许把发现挪回请求线；② 构建安装等**决策路径**的 `debug_targets()` 缺省仍现场发现（装错设备比慢更糟），不要顺手改成缓存；③ 发现卡缓存里没有 busy 字段，busy 匹配永远在 `debug_targets` 现贴，别把 busy 烧进缓存。改完跑 `tests/test_tools.py` 的 `DeviceDiscoveryCacheTest`（6 条锁死口径），守护代码更新走 `launchctl kickstart -k gui/$(id -u)/com.guard.daemon`。实测效果：`/status` 三连发 0.22–0.26 秒，设备卡/调试目标回包结构与判定口径不变。关联：[android-device-ops-and-verify](android-device-ops-and-verify.md)、[android-online-signals](android-online-signals.md)。
