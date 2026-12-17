---
name: ocr-tuning-in-chat-before-app
description: 图像算法调参期在会话里直接出对比图，定稿后才改 App 装机
type: feedback
scope: global
layer: archive
created: 2026-11-25
updated: 2026-12-18
---

<!-- claim: id=C-052834 kind=judgment since=2026-11-25 links=- -->
### 算法调参先在会话里出图，定稿再动 App
图像处理、OCR 这类算法迭代阶段，用户要求直接在会话里出处理结果做对比，不走 App 装机验证；算法调到最终版再回写 App。

**Why:** 用户原话「你直接在这个聊天里面把处理好的结果给我看 不用走APP了 调试到了最终版再去改APP」——每轮都构建装机再让用户拿手机复扫，反馈链太长，而他手里已有原图。

**How to apply:** 调参类任务先用会话内三联图（原图／当前结果／对方基准）收口，用户认可后再改产品代码并装机。
