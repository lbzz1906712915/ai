---
name: manju-follow-openhongguo-thirdparty
description: 红果漫剧追更走第三方 openhongguo，SDK 常驻守护、手机只放 H5，点更新跳哔哩派按季搜
aliases: 红果追更, 漫剧, openhongguo, 哔哩派, bilipai
type: project
scope: global
related: no-reverse-engineering-commercial-apps.md
created: 2026-12-04
updated: 2026-12-04
---

<!-- claim: id=C-92fe11 kind=judgment since=2026-12-04 links=- -->
### 漫剧追更走第三方 openhongguo，取数只在守护
**红果漫剧追更没有官方接口，用户拍板改用社区逆向的 openhongguo**：Node SDK 常驻守护进程、手机端只放 H5 页面；点有更新的剧跳 `bilipai://search?keyword=`，关键词是剧名＋当前季。追更按「季」计，不按集数——哔哩派没有集数概念。

**Why:** 用户先问官方接口是否更稳，核实只有社区逆向项目后说「那就用这个第三方的接口吧」；SDK 放手机端要每台设备重新注册匿名设备、还多带 5MB wasm，放守护只付一次加载开销，接口失效时也只改这一处。

**How to apply:** 再动追更先守住链路：外部取数在守护、手机只渲染；更新判定看季号与集数变化，跳转关键词带季号，不要改成集数。

