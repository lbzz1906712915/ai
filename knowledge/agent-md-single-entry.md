---
name: agent-md-single-entry
description: Agent MD 是唯一入口：不引用其他文件，其余信息一律按需检索
aliases: Agent 唯一入口, README 废弃, 不引用其他文件
type: feedback
scope: global
layer: archive
created: 2026-11-22
updated: 2026-12-17
---

<!-- claim: id=C-7c7347 kind=rule since=2026-11-22 links=- -->
### Agent MD 是唯一入口，正文不引用其他文件
README 不再是入口也不承载工程细节：Agent MD 是唯一入口，不引用任何其他文件；需要的信息一律按需检索（guard_search 带类型）拿到，不预先把工程细节塞进上下文。

**Why:** 用户原话「README 文件已经失去了它的意义，Agent 才是唯一入口」，起因是 MD 里既让读 README 又让走检索，职责重复且浪费 Token；此前试过「把 README 和 Agent 合并、缩减 README 内容归到可索引文档」被用户否掉。

**How to apply:** 要补规则先问「这条信息是不是该由检索供给」；不要在 MD 里新增对其他文件的引用或整段工程细节。
