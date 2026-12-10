---
name: scan-stack-self-built
description: 扫描链路不买商业 SDK：DocAligner+手动旋转+原生 PDF；OCR 入口已从 AI资产 整体移除
type: project
scope: global
layer: active
created: 2026-11-27
updated: 2026-12-11
---

<!-- claim: id=C-560688 kind=judgment since=2026-11-27 check= links=C-7d20b4,C-9f31a2 -->
### OCR 扫描链路：不买商业 SDK，走开源自研
扫描全能王官方 SDK 已弃用（商务授权、只回成品图）。链路：CameraX 拍照 → DocAligner 定四角 → 透视加内缩 → 手动旋转定方向 → 增强 → 原生 PdfDocument 导出；Canny+OpenCV 与 iText 同样弃用。

**Why:** 用户听完报价与黑盒限制后说「那就弃用这条路线」，也说过新技术可直接上，一度指定做进 AI资产 OCR 入口。改判：该入口随后被整体撤掉——「移除AI资产OCR以及相关功能」，侧栏、页面、ONNX 模型、相机与推理依赖一起删，理由是调试很久仍不如扫描全能王，尤其字迹补充。现行做法是扫描不再做 App 独立入口，改在会话里用开源模型离线验证。

**How to apply:** 扫描/OCR 需求先确认还要不要做成 App 入口，别默认往 AI资产 加 OCR 页；算法验证在会话里出对比图。

<!-- claim: id=C-502112 kind=judgment since=2026-11-27 links=- -->
### 2026-11-27 已被取代（主路径换掉）
**2026-11-27 已被取代（主路径换掉）**：不要再按「自研算法」推进扫描出图。现行主路径是直接跑
扫描全能王 APK 自身的代码（`app_process` + `DexClassLoader` 反射调 `ImageProgressClient`），
结论与验收口径见 `camscanner-scan-chain-adapted.md`。本文保留的只是「不买商业 SDK」这一条判断，
以及本机算法作为无设备时的回退（回包 `engine=local` 如实标出）。
<!-- claim: id=C-829a55 kind=judgment since=2026-11-28 links=C-80ef1e -->
### 2026-11-28 再改判：扫描功能整体已删干净。
**2026-11-28 再改判：扫描功能整体已删干净。** 跑扫描王 APK 这条主路径同样达不到效果（字迹补全与字体对齐补不上），用户拍板「达不到的话 就清理整掉个功能 删干净」。现行链路是扫描能力整体移除，本文的自研算法清单也不再是回退方案。
