---
name: guard-search-scoped-by-type
description: 检索一律带类型，不提供一次查全量的入口
aliases: Guard Search, 查询类型, 二级菜单
type: feedback
scope: global
layer: archive
created: 2026-11-22
updated: 2026-12-17
---

<!-- claim: id=C-4ebea0 kind=rule since=2026-11-22 links=- -->
### 检索必须带类型，禁止一股脑查全量
查询入口叫 Guard Search（不带 All），每次必须指定查询类型，不允许一次把全部东西查出来塞进上下文；接口呈现要按菜单分层，按需取指定那组，而不是遍历所有接口。

**Why:** 用户原话「把这个接口名字改一下就叫 Guard Search，后面不要带 All，查询的话也必须带上查询的类型，不能将所有东西一股脑地查出来，不然东西太多塞到上下文是负担」，并要求接口有二级菜单按需调用。

**How to apply:** 给 agent 的工具面先分组再暴露；新增查询能力必须声明它查哪一类。
