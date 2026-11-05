---
name: user-state-persist-via-api
description: 有后端的应用里用户状态一律走接口持久化，不用 localStorage
type: user
scope: global
created: 2026-10-22
updated: 2026-10-22
---
有后端的服务端应用（Practice 及同类前端）中，用户状态——答题进度、已读/回顾标记、草稿——必须通过后端接口读写持久化，禁止改用 localStorage。用户原话：「这些东西都是需要存到接口里面的 不要使用Local Storage」「要注意 所有的数据 都是走的接口 包括标记信息」。

**Why:** 错题回忆的进度与草稿曾先用 localStorage 实现，被用户两次当场纠正；localStorage 只存在本机浏览器，换端即丢且绕开后端统一口径。

**How to apply:** 新增任何"记住位置/标记/草稿"类状态时直接建后端接口（表 + 路由 + 前端 api 调用），不走浏览器本地存储；页面卸载时的保存用 `keepalive` 保证送达，不要 fire-and-forget 后立刻跳页。
