---
name: api-semantics-single-source
description: 一个功能点只许在一个文件描述、索引入口只准一个；接口语义唯一源为 OpenAPI 规格
aliases: 功能点唯一描述, 重复文件清理, 索引入口唯一, 接口语义唯一源
type: feedback
scope: global
created: 2026-11-28
updated: 2026-11-28
---

<!-- claim: id=C-1af325 kind=rule since=2026-11-28 links=- -->
### 一个功能点只在一个文件描述，索引入口只准一个
用户定：同一功能点只允许在一个文件描述，重复描述与过度引用一律清理；索引入口多个就是结构不到位，必须合并成一个。现行链路：接口语义唯一源为 OpenAPI 规格，路由表只留机械身份，/help 现场投影；purpose 字段与 README 的接口章已弃用合并进 spec。

**Why:** 用户原话「特别清理一下重复描述文件、过度引用文件…功能点都只允许在一个文件来描述」，随后「不允许有重复的地方…索引入口应该只能有一个…就应该合并成一个」，并认可规格作唯一源。

**How to apply:** 写接口说明先确认落点就是 spec 的 description；同一功能点两处都有描述，先合并再改，不留两份事实源。

