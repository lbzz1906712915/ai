---
name: ui-parallel-not-serial
description: 同类检查/批处理默认并行，不做串行
aliases: 并行, 全部检查, 串行改并行
type: feedback
scope: global
layer: archive
created: 2026-11-22
updated: 2026-12-17
---

<!-- claim: id=C-858a6b kind=judgment since=2026-11-22 links=- -->
### 检查类操作默认并行
同一批检查或批量操作要并行跑，不做串行；页面上的「全部检查」是为一次性并行触发。

**Why:** 用户在环境检查页连着两次纠正「检查应该是所有的环境检测并行，相当是搞了串行的」「所有的检查做成并行，现在是串行」。

**How to apply:** 写批量触发逻辑前先确认是否并行；串行只用于有真实前后依赖的步骤。
