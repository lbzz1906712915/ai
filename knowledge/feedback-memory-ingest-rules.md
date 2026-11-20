---
name: feedback-memory-ingest-rules
description: 记忆准入门槛与冲突裁决口径
aliases: 记忆边界, 记忆准入, 记忆冲突, 冲突裁决, 该不该写记忆
type: feedback
scope: global
created: 2026-11-20
updated: 2026-11-20
---

<!-- claim: id=C-dbe4b5 kind=rule since=2026-11-20 links=C-9c7ad4 -->
### 记忆准入边界
记忆只收四类：用户的选择偏好、行为习惯、自己归纳的知识、拍板红线与禁令；开发经验与踩坑、代码文档能查到的事实、过程与状态、环境快照、一次性结论、AI 推断、评价情绪、可再生成内容、公共常识一律不写，判不准按禁入算。

**Why:** 这些内容下个会话用不上，还会把 AI 的猜测固化成教条。

**How to apply:** 写入前按九类禁入过一遍，命中即弃；细则见 opencode-session-distill 技能。

<!-- claim: id=C-ff8e5c kind=judgment since=2026-11-20 links=- -->
### 记忆冲突裁决
记忆冲突不问用户：能分出更优的即以更优为准、改判原文件并在 Why 写反证；判不出就两边标 disputed、related 互指、描述写明争议点，不并存两套现行口径。

**Why:** 用户不想被反复询问，也不接受悄悄留下错的。

**How to apply:** 先查同类再判关系（重复/细化/冲突）；裁决顺序：用户更晚表态 > 实测证据 > 条件更具体 > 新的。

