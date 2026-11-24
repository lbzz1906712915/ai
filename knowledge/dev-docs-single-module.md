---
name: dev-docs-single-module
description: 「文档资料」独立菜单已删，所有 md 统一进「开发功能」按目录分组
type: feedback
scope: global
created: 2026-11-25
updated: 2026-11-25
---

<!-- claim: id=C-422970 kind=judgment since=2026-11-25 links=- -->
### 文档只留「开发功能」一个入口
App 侧边栏的「文档资料」独立页与 `资料/` 模块已删除，所有 md 统一放进「开发功能」按目录分组：根目录算通用，子目录名即分组名；服务端不再把「资料/文档资料」单独判成一个模块。

**Why:** 用户先要求文档按用途分模块，看到实际效果后改口「还是将文档资料这个菜单删掉吧」——两个入口看文档反而要多切一次页；分区方案已弃用。

**How to apply:** 新增文档直接放 `assets/Document/` 对应目录，不要再开第二个文档入口或恢复「资料」模块。

