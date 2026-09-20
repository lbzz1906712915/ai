---
name: webview-corner-safe-area-inset
description: 用户要求手机页面底部左右下角留安全距离，贴边按钮不能被屏幕圆角吃掉
type: feedback
scope: global
created: 2026-09-20
updated: 2026-09-20
---

**Fact:** 用户 2026-09-20 落地 Practice 答题页顶栏工具时补一句：「要注意到手机的圆角 左下角和右下角留一点区域 不然会被屏幕吃掉」。做法定为在页面根上开三个变量：`--qz-edge-l:max(14px, env(safe-area-inset-left,0px))`、`--qz-edge-r:max(14px, env(safe-area-inset-right,0px))`、`--qz-edge-b:max(8px, env(safe-area-inset-bottom,0px))`，固定顶栏、底部动作条、草稿条的行内/行尾内缩一律走这三个变量；底部条高度改成 `calc(内容高 + var(--qz-edge-b))`，`env()` 取不到值时仍有 14/8px 兜底。

**Why:** Android/iOS 全面屏的物理圆角和手势条会裁掉贴边像素，而 WebView 只有 `viewport-fit=cover` + 非零 inset 时 `env()` 才给值，很多壳里 env() 返回 0，纯用 env() 等于没留。用户要的是「一定看得见、点得到」，所以必须 max() 兜一个固定最小值。

**How to apply:** 本项目所有全屏 WebView 页面（Practice 前端等）的固定条状容器（顶栏、底部动作条、浮层工具条、抽屉贴边元素）都必须走这套内缩，不允许 `padding:0 10px` 这类写死的小内缩；自检时断言「末个按钮右边距 ≥14px、底部条 padding-bottom ≥8px」。同类圆角洁癖见 [[android-ui-draft-first]]、[[practice-flat-list-detail-dialog-primitives]]。
