---
name: app-hot-update-rejected
description: 三条热更新方案都弃用：守护下发字符串表、页面改 H5 扩展、引入 Tinker；改动仍走构建发版
type: feedback
scope: global
layer: active
created: 2026-12-19
updated: 2026-12-19
---

<!-- claim: id=C-aa5458 kind=judgment since=2026-12-19 links=- -->
### 不做热更新：字符串表、H5 扩展、Tinker 三条都弃用
三种热更新方案用户都否掉了：守护下发 JSON 字符串表（内容不多，不值得单独整理）、把常改页面做成 H5 扩展（效果打折且卡顿）、引入 Tinker 类原生热更新（改动大、维护成本高）。现行链路是改文案或逻辑照常构建并发布到更新通道，不做运行时下发。

**Why:** 用户原话「这三种方案目前都不太有落地需求：1 确认字符串：现在内容并没有太多，没必要单独整理 2 做成 H5：原先的一些效果会大打折扣，并且有卡顿的风险」。

**How to apply:** 再提热更新先说明这三条已被否；要省发布成本就把小改动合并发版，不要重建字符串表或 H5 壳。

