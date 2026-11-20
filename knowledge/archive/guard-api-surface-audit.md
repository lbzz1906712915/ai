---
name: guard-api-surface-audit（已退役）
description: 守护接口面审计口径——管理面/工具面同功能成对是分工不是重复、删前按 api-usage 取证、2026-11-16 删掉的 4 条与替代口
aliases: 接口审计, 接口面, 删接口, api-usage, 管理面工具面
type: project
scope: global
status: archived
created: 2026-11-20
updated: 2026-11-20
---

> 2026-11-20 退役：这类开发经验属「代码里随时能查到」的实现细节，不进现行记忆；原文留档仅供取证，不作现行口径。



<!-- claim: id=C-624c46 kind=judgment since=2026-11-16 links=- -->
## 接口面审计口径（2026-11-16 定）
**两面分工不算重复**：管理面 `/api/v1/*` 走设备白名单、回裸 JSON；工具面 `/v1/*` 只绑回环、回统一信封。同一功能两面各有一条是设计，不是冗余——合并等于把 AI 与设备塞进同一套鉴权与回包形状。只有"同一面内部功能重合、或某面彻底没有消费方"才算重复。

**删前取证**：看 `~/.guard/api-usage.json`（`/api/v1/api-docs` 的 total/recent7/lastUsed/recent[].src）再查客户端源码；两端都有调用点的先找替代口，替代口就位才删。

**2026-11-16 已删 4 条**：`/api/v1/documents/search`、`/api/v1/websearch/search`、`/api/v1/websearch/fetch`、`/api/v1/api/top`。替代分别是 `/v1/docs/search`+`/api/v1/search/all`、`/v1/search`、`/v1/search/fetch`、`/api/v1/api-docs`（heat/recent7）。

**接口页报文**：`/api/v1/api-docs` 默认不发 `spec`（App 正文走静态 md，只读热度），要规格显式 `?spec=1`；模块分组归 `control.grouped_routes()` 单份实现，`api_doc_md` 与清单都读它。

**Why:** 反复出现"这个接口是不是重复"的判断，标准若每次重推，容易把两面分工误删或把真冗余留下。

**How to apply:** 先问"哪一面、有没有客户端调用点"，再看 usage 取证；动路由时同步 help 自述、`_API_MODULES`、`openapi.yaml`、golden 与测试，最后 `validate-contract.py` + `pytest` + `launchctl kickstart`。
