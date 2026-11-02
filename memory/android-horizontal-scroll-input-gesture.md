---
name: android-horizontal-scroll-input-gesture
description: Android 单行输入框做左右滑动滚文字要自建横向滚动容器；滚动容器抬手会吞掉触摸不触发 performClick
type: feedback
scope: global
created: 2026-10-31
updated: 2026-10-31
---
单行 `EditText` 默认把横向拖动当成拖选区/挪光标，不会滚文字。要让输入框左右滑动滚的是整段文字，得自建横向滚动容器（守护 APP 里是 `InputScrollView` + `ChatInput`）：容器按文本撑开、EditText 不被裁剪，光标位置一变就把光标滚进可视区。

关键坑：`HorizontalScrollView` 一类容器抬手时自己把这次触摸按"拖动"处理掉，**不会触发 `performClick`**——挂在它身上的点击监听器一次都不会被调用，表现是"只有 EditText 本体那一小块能唤起输入法"。解法是自己记下按下点与位移，抬手时若没超过滑动阈值就主动 `performClick()` 一次。

页面在 `ViewPager2` 里时，横向手势还会被 pager 抢走：容器"没得滚"时不要申请手势，页面左右滑动照旧；能滚时先跟父层报备。

**Why:** 2026-10-30 守护 APP 聊天页输入框实测：滑动文字的效果做出来了，但唤起输入法的触发区只有左侧那一小块，右侧空白点了没反应；根因就是横向滚动容器吞掉抬手不触发 `performClick`，第一版挂的点击监听器形同虚设。

**How to apply:** 改输入框交互时把"滚动容器"和"可编辑控件"当两层事做，抬手逻辑自己判、不指望系统自动 `performClick`；出现"只有部分区域能点"的症状先查容器是否吞触摸，再查手势是否被父级 pager 抢走。
