---
name: guard-lan-exempt-device-id
description: 本机与局域网来源免设备ID校验，仅公网隧道来源需带X-Device-ID过白名单
aliases: 局域网免校验, 设备ID核验, LAN免设备头
type: feedback
scope: global
layer: active
created: 2026-12-18
updated: 2026-12-18
---

<!-- claim: id=C-9f5221 kind=rule since=2026-12-18 links=- -->
### 局域网与本机来源免设备 ID 校验
本机与局域网来源访问守护免设备 ID 校验；只有公网隧道来源必须带 X-Device-ID 并过白名单，文件、语音、工具面同一口径。

**Why:** 用户提出局域网访问不需要核验设备ID，同网设备不该再拦。

**How to apply:** 新增或修改鉴权时按来源通道判断：本机与局域网放行，隧道查设备白名单；别要求局域网来源也带设备头。

