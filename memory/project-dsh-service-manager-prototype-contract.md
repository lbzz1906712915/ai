---
name: project-dsh-service-manager-prototype-contract
description: dsh-service-manager v2 原型已确认设计契约（色板/导航/SSE/mock 对齐 API 形状）
type: project
scope: global
created: 2026-09-09
updated: 2026-09-09
---

**Fact:** OpenDesign 里的 Android 远程运维原型 `dsh-service-manager-v2.html` + `app.js`，多轮确认的锁定契约：
- 单文件可点击 hi-fi HTML，390–430pt 手机视口居中深色画布，zh-CN，信息密度面向远程运维；v1 保留不动，`_current-state.md` 是真实 API 形状档案。
- 精确色板：#000000 底 / #151F28 面板 / #83C9F4 强调 / #70DEA7 成功 / #F06A75 危险 / #C5A0F5 紫 / #E5BD71 琥珀。
- mock 数据字段名必须与 `_current-state.md` 里真实 API 形状一致。
- 导航：用户授权"不必再沿用Tab滑动分页，可以放开手脚自由设计"，定为总览 + 底部 Dock + 覆盖层推入；文件页后升为与总览平级的独立父页面。
- 刷新机制用守护程序真实 SSE 推送（logs/stream），不用轮询；无左侧说明面板、无态势区、设置抽屉精简。
- 端口数字前不加冒号（URL 形如 `tls://…:10585` 除外）。

**Why:** 这些是用户逐轮确认/纠正后固化的约束，后续迭代该原型或做同类原型时直接沿用，不重新发散。

**How to apply:** 改动该原型前先对照此契约；新增页面沿用 Dock+覆盖层结构与色板；mock 新数据先查 API 档案对齐字段名。
