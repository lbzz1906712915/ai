---
name: 短剧 App 不再自研：播放源跟着上游签名，一被封就白做
description: 自研短剧 App「果子」已整工程删除；红果接口与自实现签名随时被服务端换代封掉，不自研播放链路
aliases: 果子, 短剧, 红果, hongguoTV, 聚合源, drama
type: project
scope: global
created: 2026-12-03
updated: 2026-12-03
---

<!-- claim: id=C-909bb8 kind=judgment since=2026-12-03 links=- -->
### 短剧 App 不再自研，工程已清空
自研「果子」（Kotlin/Compose＋组件库）已放弃并整工程删除。原因：红果官方匿名接口与 hongguoTV 那套自实现签名都随时被服务端换代封掉，维持可用等于替上游持续跟签名；聚合源（m3u8）无 DRM 但片库不同、缺剧。现在不自己开发，直接用能播的第三方成品。

**Why:** 用户拍板「那就不自己开发APP了。幻叶上又被封掉了，我就白开发了。将 project 台里面的这个项目删掉，清理干净」，工程与服务端接口、文档全部删除。

**How to apply:** 再提短剧/影视 App 先确认片源可持续；默认不自研播放链路，也不搬 hongguoTV 那类跟签名方案。

