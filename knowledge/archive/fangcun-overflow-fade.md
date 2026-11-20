---
name: 方寸溢出渐隐容器（已退役）
description: 方寸溢出渐隐统一走组件库 FathomOverflowFade；输入框改用带 scrollState 的新 BasicTextField，上
aliases: 方寸, 溢出渐隐, 渐隐, 输入框滚动, OverflowFade
type: project
scope: global
status: archived
created: 2026-11-20
updated: 2026-11-20
---

> 2026-11-20 退役：这类开发经验属「代码里随时能查到」的实现细节，不进现行记忆；原文留档仅供取证，不作现行口径。



<!-- claim: id=C-a1db30 kind=rule since=2026-11-17 links=- -->
## 2026-11-17 用户定：溢出提示统一成组件库的渐隐容器
- 组件：`components/.../FathomOverflowFade.kt`，两个入口同一个实现——容器 `FathomOverflowFade(moreAbove, moreBelow, enabled, color, fadeHeight, strength, content)` 与修饰符 `Modifier.fathomOverflowFade(...)`；已在 `FathomCatalog.kt` 登记（中文名「溢出渐隐」），gallery 有可点样品（开关一拨就能对比开/关）。
- 只做一件正确的事：容器里**上面或下面还有内容被挡住**时，在那一侧压一道用容器底色淡出的遮罩；`enabled` 是总管开关，默认开。渐隐带高度默认 `FathomSpace.xxxl`，最多只吃容器一半高；`strength` 调浓度（0..1，输入框用 0.55，满浓度像脏斑）。
- **输入框的上下边只认它自己的 `ScrollState`**（2026-11-17 用户两次实测：靠 `didExceedMaxLines` 或光标位置推断都不成立——溢出时下沿不出现、滚到顶了模糊还在）。用新 `BasicTextField`（`TextFieldState` + `TextFieldLineLimits.MultiLine` + `scrollState`），`moreAbove = scroll.value > 0`、`moreBelow = scroll.value < scroll.maxValue`，两侧各归各的。
- 新 API 的配套：文本用 `rememberTextFieldState`，外部文本变更走 `setTextAndPlaceCursorAtEnd`，清空走 `clearText`，发送键走 `onKeyboardAction`（不再有 `keyboardActions/maxLines`）。
- **列表/信息流不要用 `canScrollForward` / `canScrollBackward` 判溢出**：它把内容内边距、键盘动画留下的几像素也算成"还有"，底部会一直挂着糊影。改为量首/末可见项的 `offset`、`size` 与 `viewportStartOffset`/`viewportEndOffset`，留 12dp 余量，真越界才画。
- 键盘展开落底不要等固定时长（旧代码 `delay(160)`）：改盯 `listState.layoutInfo.viewportSize.height`，配 `collectLatest + delay(60)` 去抖，高度停稳后再落底。
- 落点：聊天页信息流、聊天页输入框、组件库 `Composer`、限高卡片（样品演示）。渐隐带压在 `padding` 以内的文字区；圆角容器先 `clip` 再压渐隐。
- 不做 RenderEffect 模糊：整层模糊会把正在看的字一起糊掉，Android 12 以下不生效；多层透明停靠点的渐隐观感等同"边缘糊掉"。

**Why:** 用户要的是统一的容器设计，不是聊天输入框的一次性补丁——信息流、输入框、卡片内部溢出是同一个语义（那边还有内容），各自手写渐变必然漂移；一个开关才能在个别页关掉。输入框的裁剪标志只反映可见段，滚动状态标志又会把内边距和动画余量当真，只有输入框自己的 ScrollState 是准的。

**How to apply:** 新页面遇到"可视区装不下内容"，先找这个组件，别自己拼 `Brush.verticalGradient`；输入框一律用带 `scrollState` 的新 BasicTextField + 0.55 浓度；列表一律量首末项越界量、留 12dp 余量，不用 canScrollForward；改组件行为只改 `FathomOverflowFade.kt`，再跑 `tools/gen-component-doc.py`（`--check` 必须过）与设计闸门，最后 `guard_android_build_install` 构建。
