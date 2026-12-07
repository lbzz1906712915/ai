---
name: user-prefers-newest-tech
description: 选技术不迁就老方案，有更新更好的直接用上
type: user
scope: global
pinned: true
layer: core
created: 2026-11-25
updated: 2026-12-08
---

<!-- claim: id=C-1dee68 kind=judgment since=2026-11-25 links=C-560688 -->
### 技术选型：有更好更新的就直接换
用户明确「不必限制于老技术 如果是有更好的技术 更新的技术 可以直接用上」：既有实现只当参考，不为兼容旧代码迁就老方案，能显著变好就换掉重写。

**Why:** 扫描功能最初按 2015 年的传统 CV 方案（Canny+OpenCV）规划，这句话之后检测环节换成端上 ONNX 模型，增量体积从约 20MB 降到约 8MB。

**How to apply:** 给方案时把新技术路线作为默认选项并说明代价（体积、依赖、许可），新技术确实无收益时才留旧方案；不要以"沿用现成代码"为由回避更换。
