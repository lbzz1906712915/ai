---
name: feedback-content-driven-math-rendering
description: 公式渲染应检测实际内容，不盲信可能错误的格式元数据
type: feedback
scope: global
created: 2026-08-25
updated: 2026-08-25
---

公式是否渲染应根据内容中是否实际包含数学公式标记判断，而不能只依赖数据里的格式字段；这样可以兼容历史快照和格式标错的数据。

**Why:** 格式元数据可能缺失或错误，只依赖它会让真实包含公式的内容无法正确显示。

**How to apply:** 以内容检测作为兜底或主要判断，元数据仅作为辅助；修复机制而不只修正单条数据。

来源：历史记录 2026-08-13。
