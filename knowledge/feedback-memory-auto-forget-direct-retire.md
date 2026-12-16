---
name: feedback-memory-auto-forget-direct-retire
description: 记忆删除直接走 retire，不设待删除/防误删层；自动遗忘两级转归档与到期删
aliases: 自动遗忘, 记忆删除, retire, 待删除, 防误删, archive, 归档
type: feedback
scope: global
layer: active
created: 2026-12-17
updated: 2026-12-17
---

<!-- claim: id=C-15a2ab kind=judgment since=2026-12-17 links=C-69a28c -->
### 记忆删除不设待删除与防误删层
用户否决「App 里只标记待删除、等定时任务精炼时统一处理」与额外防误删确认层，删除直接包 memory.retire 接口，可逆保存交给 archive 层。

**Why:** 用户先问只标记待删除再让定时任务处理行不行，确认不要防误删层后接受直接调 retire；待删除状态不摘检索会召回已弃内容，摘了又与 archive 重复。

**How to apply:** 设计删除入口时直接调用 retire，不引入待删除状态；要可逆就转 archive，别加防误删新层。

<!-- claim: id=C-69a28c kind=judgment since=2026-12-17 links=C-15a2ab -->
### 自动遗忘按两级归档与到期删除
用户拍板自动遗忘未使用的记忆：90 天未命中转 archive（可逆，被读到会取回），archive 满 180 天自动 retire，软水位 96 篇/320 条主张，单夜上限 10/5，宽限期由 30 天改为 7 天；删除同步清 usage 与 related。

**Why:** 用户要求自动将未使用的记忆遗忘，省去手动删又不破坏结构，并要求先定详细方案再实现；宽限期按用户要求由 30 天改成 7 天。

**How to apply:** 调整遗忘参数按这组值；别恢复手删依赖，也别留绕过上限与白名单的旧归档路径。

