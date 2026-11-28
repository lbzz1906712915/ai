---
name: scan-stack-self-built
description: 扫描链路不买商业 SDK：DocAligner+手动旋转+原生 PDF；OCR 入口已从 AI资产 整体移除
type: project
scope: global
created: 2026-11-27
updated: 2026-11-27
---

<!-- claim: id=C-560688 kind=judgment since=2026-11-27 links=- -->
### OCR 扫描链路：不买商业 SDK，走开源自研
扫描全能王官方 SDK 已弃用（商务授权、只回成品图）。链路：CameraX 拍照 → DocAligner 定四角 → 透视加内缩 → 手动旋转定方向 → 增强 → 原生 PdfDocument 导出；Canny+OpenCV 与 iText 同样弃用。

**Why:** 用户听完报价与黑盒限制后说「那就弃用这条路线」，也说过新技术可直接上，一度指定做进 AI资产 OCR 入口。改判：该入口随后被整体撤掉——「移除AI资产OCR以及相关功能」，侧栏、页面、ONNX 模型、相机与推理依赖一起删，理由是调试很久仍不如扫描全能王，尤其字迹补充。现行做法是扫描不再做 App 独立入口，改在会话里用开源模型离线验证。

**How to apply:** 扫描/OCR 需求先确认还要不要做成 App 入口，别默认往 AI资产 加 OCR 页；算法验证在会话里出对比图。

**2026-11-27 已被取代（主路径换掉）**：不要再按「自研算法」推进扫描出图。现行主路径是直接跑
扫描全能王 APK 自身的代码（`app_process` + `DexClassLoader` 反射调 `ImageProgressClient`），
结论与验收口径见 `camscanner-scan-chain-adapted.md`。本文保留的只是「不买商业 SDK」这一条判断，
以及本机算法作为无设备时的回退（回包 `engine=local` 如实标出）。

