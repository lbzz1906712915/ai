---
name: device-id-header-unified
description: 设备标识头统一为 X-Device-ID、参数 device_id，不保留 X-Android-ID 兼容
aliases: X-Device-ID, X-Android-ID, 设备标识头, 请求头改名
type: feedback
scope: global
layer: active
created: 2026-12-18
updated: 2026-12-18
---

<!-- claim: id=C-9496ad kind=judgment since=2026-12-18 links=- -->
### 设备标识统一叫 X-Device-ID，不兼容 X-Android-ID
设备标识请求头统一为 `X-Device-ID`（查询参数 `device_id`），所有端一起改名，不再保留 `X-Android-ID` 兼容；更新检查、`/dl`、`/h5`、`/s` 这类公共或安装包资源接口不带请求头。

**Why:** 用户指出电脑也是设备，Android ID 的叫法不对，要求所有端统一且无需兼容安卓这个名称；并补充检查更新等接口不需要请求头。

**How to apply:** 端侧与守护鉴权都用 `X-Device-ID`/`device_id`，别加回旧名回落或兼容；公共资源与更新检查保持免头。

