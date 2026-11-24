---
name: scan-stack-self-built
description: 扫描链路不买商业 SDK：DocAligner+MNN+手动旋转+原生 PDF，官方 SDK 已弃用
type: project
scope: global
created: 2026-11-25
updated: 2026-11-25
---

<!-- claim: id=C-560688 kind=judgment since=2026-11-25 links=C-1dee68 -->
### OCR 扫描链路：不买商业 SDK，走开源自研
扫描全能王官方 SDK 已弃用（按设备或调用量商务授权、只回成品图与 PDF、拿不到算法）。现行链路：CameraX 拍照 → DocAligner lcnet100（4.8MB）预测四角 → 透视变换加 2% 内缩 → 自动初值加四个旋转按钮定方向 → 增强／黑白 → 原生 PdfDocument 导出；更早的 Canny+OpenCV 与 iText 方案同样弃用。

**Why:** 用户听完报价与黑盒限制后直接说「那就弃用这条路线」，随后「不必限制于老技术 如果是有更好的技术 更新的技术 可以直接用上」，并指定做进 AI资产 App 的 OCR 入口。

**How to apply:** 扫描相关改造沿这条链路加能力，不再引入商业 SDK，也不回到 Canny+OpenCV 老方案；方向不做自动猜测，保留手动旋转入口。

