---
name: android-build-via-plain-http
description: 安卓构建安装/配对/重连只走普通 HTTP 接口，不进 MCP 工具上下文
aliases: 安卓接口, android build, 安装包构建, adb 接口, MCP 精简
type: note
scope: global
created: 2026-11-21
updated: 2026-11-21
---

<!-- claim: id=C-62c00f kind=judgment since=2026-11-20 links=- -->
### 安卓类接口不进 MCP
**安卓类接口不进 MCP**：构建安装、配对、重连这类安卓能力按普通 HTTP 接口交付，不默认加载到 MCP 工具表里占上下文；已废弃的安卓能力（如 busy 清单）直接删除，不做兼容保留。

**Why:** 2026-11-20 用户明确要求"安卓 Install 也应该走普通接口直接安装 不要默认加载到 MCP 里面 还有一系列的安卓接口 这些都要做成普通的 HTTP"，理由是 MCP 工具表全量进上下文、用不到的安卓能力只会白白占位。

**How to apply:** 新增或整理工具面时，安卓能力只登记普通接口；MCP 只留每次会话都要用的写入与检索口，能收进普通接口的只读能力优先移出。

