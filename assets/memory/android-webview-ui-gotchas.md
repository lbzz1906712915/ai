---
name: android-webview-ui-gotchas
description: 端上输入、手势与矢量动画的坑——横向滚动容器吞抬手不触发 performClick、IME 组合态快照、WebView 缩放不产生真实溢出、外链交给系统浏览器、横滑抢下拉的方向锁、AnimatedVectorDrawable 属性只能挂 group、下拉刷新收尾只归用户主动那次
type: feedback
scope: global
created: 2026-09-08
updated: 2026-11-13
---
AnimatedVectorDrawable 属性挂载：alpha/scale 这类属性动画只能挂在 `<group>` 上——`<path>` 对象只有 trim/fillColor/strokeColor 等可反射属性，没有 alpha setter，`start()` 那一刻运行时反射失败（"Property not found"）直接闪退。构造扩散/脉冲类效果的标准写法是：缩放挂在内层嵌套 group、淡出挂在外层 group（group 才有 alpha）。插值器必须用公开资源名（如 `@android:interpolator/decelerate_quad`），同名家族的 `decelerate_quart` 是 @hide 私有的，引用直接构建失败。2026-11-07 守护 APP 脉冲停止图标两次踩中：alpha 挂 path 的那一稿上线即闪退（由用户手动修复），改到缩放挂嵌套 group、淡出挂外层 group 才稳。

横向滚动与输入：单行 `EditText` 默认把横向拖动当成拖选区/挪光标，不会滚文字。要让输入框左右滑动滚整段文字，得自建横向滚动容器（守护 APP 里是 `InputScrollView` + `ChatInput`）：容器按文本撑开、EditText 不被裁剪，光标位置一变就把光标滚进可视区。关键坑：`HorizontalScrollView` 一类容器抬手时自己把这次触摸按"拖动"处理掉，**不会触发 `performClick`**，挂在它身上的点击监听器一次都不会被调用，表现是"只有 EditText 本体那一小块能唤起输入法"。解法是自己记下按下点与位移，抬手时若没超过滑动阈值就主动 `performClick()` 一次。页面在 `ViewPager2` 里时横向手势还会被 pager 抢走：容器"没得滚"时不要申请手势，能滚时先跟父层报备。

IME 组合态：拼音组合态、语音识别等异步输入尚未上屏时，网页读取到的 `value` 可能是旧快照；发送后立即整体清空又会抹掉随后上屏的内容。发送逻辑要先处理当前组合态，再发送和清空，并让输入法退出组合状态。该问题在不同输入法和语音输入中重复出现，表现为发出旧内容、首字被截断或发送后又冒出文字——再遇输入偶发丢失先查 IME composition 时序，不要先归因于网络。

WebView 宽内容：能否左右拖先看文档 `scrollWidth` 是否真的大于视口；`transform:scale` 只改变绘制、不改变可滚动宽度，需要真实溢出时用 `zoom`，并避免 overview 把页面重新缩回屏宽。桌面截图不能替代真机触摸验证。

外链边界：壳应用内的非本机网关 http/https 链接和自定义 scheme 统一交给系统浏览器；`target=_blank` 与 `window.open` 也必须显式转交，不能静默丢弃。WebView 对新窗口的默认处理可能直接丢掉链接，壳内再做浏览页又会混淆产品边界。修改壳导航时只保留业务页面 WebView，外链走系统 `ACTION_VIEW`。

方向锁（2026-11-05 守护 APP，用户原话："守护APP左右滑动做的太灵敏了 有时候我下拉 但还没下拉完就触发了左右滑动 导致下拉刷新失败"）：ViewPager2 内部的 RecyclerView 判横向只看横向位移、完全不看纵向位移，下拉途中手指横漂一点横向就被抢走，页面里的 PullRefreshLayout 收到 CANCEL、下拉刷新中途夭折；子页面浮层 SwipeOverlay 的横滑判定同样只看 dx>dy，手势会串。改动（`app/src/main/java/com/lbzz/servicemanager/`）：新增 `GestureGateLayout.kt`（extends FrameLayout）包住 pager 与 overlay，判方向并回调 `onVerticalIntent`——判横向 = absDx > touchSlop*3 且 absDx > absDy*1.5，判纵向 = absDy > touchSlop 且 absDy >= absDx*0.8（斜着下拉也算下拉），两者都成立以横向为准，**2026-11-08 用户定稿修订：竖向一旦过阈值定型即锁定整条手势直到抬手，不再逐帧改判**（旧逐帧重判会在竖滚途中手一横漂把纵向翻回横向，pager 半路夺走手势——聊天列表收 CANCEL 滚动夭折还顺带切页，正是"先触发滚动就只认滚动"）； 起点**起手就明确横滑的仍归 pager 换页**；锁住分支 `return super.dispatchTouchEvent(ev)`（返回 Boolean 的分发器不能裸 return）；`SwipeOverlay.kt` 加 `var verticalIntent` 与 verticalLocked（判纵向后本次手势不再考虑横滑），横滑门槛从 touchSlop 收紧到 32dp 且需 dx > dy*1.5；`PullRefreshLayout.kt` 确认下拉/上拉时 `parent?.requestDisallowInterceptTouchEvent(true)`、UP/CANCEL 时 false；`MainActivity.kt` 在 gate 回调里设 verticalGesture / overlay.verticalIntent / `pager.getChildAt(0) as? RecyclerView)?.requestDisallowInterceptTouchEvent(vertical)` / updatePagerInput()，其中 `pager.isUserInputEnabled = !overlayBlocks && !verticalGesture`；`res/layout/page_shell.xml` 把 pager 与 overlay 包进 GestureGateLayout（@id/gesture_gate）。光关 `pager.isUserInputEnabled` 不够——已经起手的横向拖拽还会把内容抢走，必须 `requestDisallowInterceptTouchEvent(true)` 打在 pager 内部的 RecyclerView 上（自身打 flag 才会跳过 onInterceptTouchEvent）。

- **下拉刷新的收尾只归"用户主动下拉"那一次（2026-11-13 守护 APP 额度卡实测）**：后台的 `refresh()` 也调 `pull.finishRefresh()`，会把用户正看着的下拉态提前收掉，表现成"下拉根本没进入加载状态、也不可能刷新"。改法是只有用户主动下拉那一次有资格 `finishRefresh()`，切页/onResume/状态回包触发的后台刷新一律不碰。同一请求已在飞时，下拉不并发叠请求而是**挂一个补读标记**，等在飞那次落地后再串一次强制重读，期间下拉态一直开着。**强制重读不清空旧值**：卡头显示「分组名 · 更新中…」、额度条切成不确定态进度（indeterminate），回包到达后整块重建成条形百分比——先清空再转圈会被看成"数据没了"。触发距离别按理论算（72dp 触发再乘 0.52 实际要拖约 138dp 才算到位，改 56dp 不再乘系数）；兜底收尾时长要大于上游最慢耗时（手机直连供应商最慢约 40 秒，30 秒会在数据没回来时提前收掉下拉态，改 75 秒）。

**Why:** 2026-10-30 守护 APP 聊天页实测：滑动文字效果做出来了，但唤起输入法的触发区只有左侧那一小块，根因就是横向滚动容器吞掉抬手不触发 `performClick`，第一版挂的点击监听器形同虚设。

**How to apply:** 改输入框交互时把"滚动容器"和"可编辑控件"当两层事做，抬手逻辑自己判、不指望系统自动 `performClick`；出现"只有部分区域能点"先查容器是否吞触摸，再查手势是否被父级 pager 抢走。在真机上验证发送、清空和回填顺序。App 里凡有"横向翻页 + 纵向滚动/下拉"并存的地方，都要有一层统一方向锁，且下拉要判得比翻页早（纵向 8dp 就锁，翻页要 24dp+ 才认）。设备操作与无线调试见 android-device-ops-and-verify。
