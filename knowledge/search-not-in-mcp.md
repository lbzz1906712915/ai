---
name: search-not-in-mcp
description: 检索接口不进 MCP：AI 定位内容用 grep 与 README 索引，/v1/search/all 只留给 App
aliases: 检索接口, search, MCP 常驻, 分类检索, AND 检索, 定位内容
type: note
scope: global
layer: archive
created: 2026-11-22
updated: 2026-12-16
---

<!-- claim: id=C-697d90 kind=fact since=2026-11-22 links=- -->
### 检索接口不进 MCP
**AI 侧定位本地内容只用 grep 与 knowledge/README.md 索引**，不再调检索接口；`GET /v1/search/all` 与 `/v1/memory` 保留给 App 搜索页与人工排查，都走普通 HTTP。

<!-- claim: id=C-f0de3c kind=judgment since=2026-11-22 links=- -->
### 判据：有平价替代就不进 MCP
**常驻 MCP 加能力前先问这句有没有平价替代**，有就不进每轮清单。2026-11-22 摘检索，依据是实测：AI 真实调用 170 次命中率 58%，查记忆 86 次仅 48%；根因是要求所有词同篇共现（AND），问「组件库 不许自造」0 命中而 grep 命中 14 个文件（正文写的是"不许从零搭建"）。记忆库 40 篇 16 万字，grep 全语料 10 毫秒；一次有命中的检索回包约 776 token，比读 README 索引还贵，还要来回试口径。
