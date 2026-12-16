---
name: android-build-via-plain-http
description: 安卓构建安装/配对/重连只走普通 HTTP，不进 MCP；op=help 已删，参数查 /help 与功能模块
aliases: 安卓接口, android build, 安装包构建, adb 接口, MCP 精简
type: note
scope: global
layer: archive
created: 2026-11-21
updated: 2026-12-16
---

<!-- claim: id=C-62c00f kind=judgment since=2026-11-20 links=C-43cec9 -->
### 安卓类接口不进 MCP
**安卓类接口不进 MCP**：构建安装、配对、重连这类安卓能力按普通 HTTP 接口交付，不默认加载到 MCP 工具表里占上下文；已废弃的安卓能力（如 busy 清单）直接删除，不做兼容保留。

**Why:** 2026-11-20 用户明确要求"安卓 Install 也应该走普通接口直接安装 不要默认加载到 MCP 里面 还有一系列的安卓接口 这些都要做成普通的 HTTP"，理由是 MCP 工具表全量进上下文、用不到的安卓能力只会白白占位。

**How to apply:** 新增或整理工具面时，安卓能力只登记普通接口；MCP 只留每次会话都要用的写入与检索口，能收进普通接口的只读能力优先移出。

<!-- claim: id=C-43cec9 kind=fact since=2026-11-22 links=C-0cb1ec,C-62c00f -->
### 2026-11-22 落地
**2026-11-22 落地**：`android.build-install` 已从常驻 MCP 摘除，构建装机统一走 `POST /v1/android/build`。`op="help"` 一并删除，AI 侧查能力与参数走 `GET /help?module=某组`，正文取 App「功能模块」（`GET /v1/api-doc/{module}`），不为查字段来回调接口。同日把检索也摘掉，常驻只剩 `memory.write` 一条（判据见另一条记忆）。
