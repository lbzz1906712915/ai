---
name: 方寸平板会话栏常驻（已退役）
description: 方寸平板把会话栏常驻窗口最左侧（FathomDrawer docked=true，默认展开可收起），新建会话按钮移到聊天页顶栏右上角、抽屉里
aliases: 方寸, 平板会话栏, 侧边栏常驻, 抽屉 docked
type: note
scope: global
status: archived
created: 2026-11-20
updated: 2026-11-20
---

> 2026-11-20 退役：这类开发经验属「代码里随时能查到」的实现细节，不进现行记忆；原文留档仅供取证，不作现行口径。



<!-- claim: id=C-a85448 kind=judgment since=2026-11-17 links=- -->
### 平板会话栏常驻、新建会话在聊天页右上角（2026-11-17 用户定）
**平板会话栏常驻、新建会话在聊天页右上角（2026-11-17 用户定）**

<!-- claim: id=C-f5b4cf kind=judgment since=2026-11-17 links=- -->
### 方寸平板档（可用宽度 ≥ `FathomBreakpoint.tablet` 6…
方寸平板档（可用宽度 ≥ `FathomBreakpoint.tablet` 600dp）把会话栏钉在窗口最左侧常驻：`GuardApp` 用 `Row` 左边放 `SessionSidebar`（`FathomDrawer(docked = true)`），右边 `HorizontalPager` 走 `weight(1f)`；抽屉与常驻栏共用同一份 `SessionDrawerPanel` 与脚栏，不另写第二份清单。常驻意味着不收起、不给开合开关：`ChatScreen(showDrawerButton = false)` 把顶栏抽屉按钮隐藏，`SessionDrawer` 在平板整块不组合。

<!-- claim: id=C-f14418 kind=rule since=2026-11-17 links=- -->
### 新建会话按钮从会话抽屉标题行撤掉，改为聊天页顶栏最右端的 `NewChatBut…
新建会话按钮从会话抽屉标题行撤掉，改为聊天页顶栏最右端的 `NewChatButton`（手机、平板同一入口，走 `newChat()` → 存草稿 + `resetToNew()`）；抽屉点会话仍是 `ChatAgenda.openRequest` + 滑回聊天页。

**Why:** 平板宽屏上抽屉只能算半成品——收起后入口还得再点一次，会话清单本是常驻导航；新建会话放在抽屉里等于把高频动作藏进二级层。

**How to apply:** 改侧栏布局只能走 `FathomDrawer(docked = true)`，不要为常驻另拼面板；新增侧栏动作（如新建、搜索）一律放页面顶栏或会话行，不塞回抽屉标题行。宽度继续走 `FathomDrawerWidth.of(屏宽)`（统一 200dp）。

<!-- claim: id=C-4f1904 kind=judgment since=2026-11-17 links=- -->
### 宽度更正（2026-11-17 用户定）
**宽度更正（2026-11-17 用户定）**：不再是统一 200dp，`FathomDrawerWidth.of(屏宽)` 已改为手机 160dp、平板 200dp（按 `FathomBreakpoint.tablet` 分档），详见 `guard-browser-state-sync.md`。

<!-- claim: id=C-0c1c2d kind=judgment since=2026-11-17 links=- -->
### 侧边栏开合入口两种形态（2026-11-17 用户定，都保留）
**侧边栏开合入口两种形态（2026-11-17 用户定，都保留）**：`FathomDrawer(toggle = FathomDrawerToggle.External)` 是原来那种「页面顶栏放一个按钮控制展开收起」；`Handle` 把按钮做成挂在面板外沿顶部的一小块，跟着面板一起滑进滑出——收起时贴在屏幕边上当入口、展开时停在面板外沿的连接处，点它开合（`onToggle` 翻转 visible，不给则展开态走 `onDismiss`）。方寸手机档已切到 `Handle`，聊天页顶栏的抽屉按钮撤掉；平板常驻栏没有开关。开发文档/浏览器仍是 `External`。**Why:** 手机顶栏只有一个按钮可放，移到侧栏外沿后顶栏让给标题与新建。**How to apply:** 新增侧栏按需要传 `toggle`，`Handle` 形态下页面不要再放抽屉按钮。

<!-- claim: id=C-db57eb kind=judgment since=2026-11-17 links=- -->
### 开合统一成把手、平板也走（2026-11-17 用户定）
**开合统一成把手、平板也走（2026-11-17 用户定）**：`FathomDrawer(docked = true, toggle = FathomDrawerToggle.Handle, onToggle = …)`——常驻栏默认展开、点把手可收起，收起后只占一条把手宽（`FathomDrawerHandleWidth` = 22dp），正文自己补满；把手字形三根横线＝展开态、转 90° 变三根竖线＝收起，位置固定在聊天页标题左侧（手机是浮层，顶栏用 `handleInset` 让位后标题落在把手右边）。手机与平板同一套把手，`External`（页头按钮）仍保留给其它页面。**Why:** 用户要求两端形态一致，且平板也能把侧栏收起来腾地方。**How to apply:** 侧栏开关只做这一个组件，页面不要再放抽屉按钮。

<!-- claim: id=C-826350 kind=judgment since=2026-11-17 links=- -->
### 把手与侧栏融合（2026-11-17 用户定）
**把手与侧栏融合（2026-11-17 用户定）**：把手贴面板那一侧不描线，只用 `drawBehind` 画外侧三条边，并用 `Brush.horizontalGradient`（`Color.Transparent` → `FathomColors.BorderSoft`，起点约 0.6×宽）让线从左端渐隐，视觉上和侧栏是一整块；不要给它套整圈 `border`。**Why:** 整圈描边会把它割成贴上去的独立小块。**How to apply:** 侧栏把手只有这一份实现，页面不要再自己画边框。

<!-- claim: id=C-e68e4b kind=judgment since=2026-11-17 links=- -->
### 尺寸终值（2026-11-17 用户定，改过一次）
**尺寸终值（2026-11-17 用户定，改过一次）**：侧栏把手横向 `FathomDrawerHandleWidth` = 30dp、竖直 44dp（用户说「加宽」指水平方向，长度保持最初值，别再动竖直）；侧栏底部动作行两个图标（设置、模式切换）统一 `SidebarIconSize` = 22dp，整行左右留白 16dp（`FathomSpace.xl`），两个图标都往中间收一点。**How to apply:** 要调手感只改这两个常量，页面让位跟着 `FathomDrawerHandleWidth` 走。

<!-- claim: id=C-f79422 kind=judgment since=2026-11-18 links=- -->
### 把手宽度终值 40dp、按页显示（2026-11-18 用户定，覆盖前面的 22/30）
**把手宽度终值 40dp、按页显示（2026-11-18 用户定，覆盖前面的 22/30）**：横向 `FathomDrawerHandleWidth` = 40dp，竖直 44dp 不变；手机只在聊天页（pager 页 0）显示把手，工具页（页 1）传 `FathomDrawer(showHandle = false)` 整块不显示，切页时抽屉自动收起；平板常驻栏始终显示。**Why:** 用户后面要把工具页并到同一页里展示，工具页先不挂入口。**How to apply:** 新页面要不要入口用 `showHandle` 控制，别改 `toggle`。

<!-- claim: id=C-e173a3 kind=judgment since=2026-11-18 links=- -->
### 整体结构是「一张纸、左右两个模块」（2026-11-18 用户定，覆盖前面按页显隐的做法）
**整体结构是「一张纸、左右两个模块」（2026-11-18 用户定，覆盖前面按页显隐的做法）**：页 0 ＝ 聊天模块，内部先是一栏会话侧栏、再是聊天正文；页 1 ＝ 工具模块，整页宽、本来就没有侧栏。侧栏因此挂在聊天页内部（`GuardApp` 的 pager 页 0 里），滑到工具页时跟这一页一起滑走；不要挂在外壳层，否则别的页也会浮着它。手机侧栏默认收起、平板默认展开，两端同一套把手；`FathomDrawer(showHandle=)` 已撤销——显隐靠位置解决，不靠开关。**Why:** 用户把 App 当成左右翻页的一张纸，工具页不属于侧栏的地盘。**How to apply:** 以后把工具页并进聊天页时，侧栏仍留在聊天这一侧。

<!-- claim: id=C-785032 kind=judgment since=2026-11-18 links=- -->
### 常驻栏收起时把手被裁掉的坑（2026-11-18 已修）
**常驻栏收起时把手被裁掉的坑（2026-11-18 已修）**：`DockedHandleDrawer` 外层 Box 收起后只有一条把手宽，里面的「面板＋把手」这一整条要用 `requiredWidth(面板宽 + 把手宽)` 量，用普通 `width`/`fillMaxSize` 会被这层约束压扁，把手被挤到 `clipToBounds` 外面看不见。手机档的浮层分支外层是整屏，没有这个问题。

<!-- claim: id=C-37de5c kind=rule since=2026-11-18 links=- -->
### 常驻栏收起后把手消失（2026-11-18 连修两次，最终做法）
**常驻栏收起后把手消失（2026-11-18 连修两次，最终做法）**：`DockedHandleDrawer` 里面板与把手必须各占一层、各用自己的 `offset` 摆放——面板用 `requiredWidth(width)` 保住宽度并整体外移，把手位置按当前栏宽单独算（展开＝`width`、收起＝`0`），外层 Box 只做 `width(occupied)` + `clipToBounds`。**Why:** 靠一行 Row 推位置时，收起后外层只有一条把手宽，子项会被这层约束压扁/挤到裁切区外，把手整块看不见。**How to apply:** 这个组件里不要再「一行装下整条侧栏再平移」。

<!-- claim: id=C-8c5b2b kind=rule since=2026-11-18 links=- -->
### 侧栏标准已定稿并写进组件库（2026-11-18）
**侧栏标准已定稿并写进组件库（2026-11-18）**：形态＝把手（`toggle=Handle`）；平板 `docked=true`＋`visible` 初值 true，默认展开、与正文同一层级（正文让位，收起只留一条把手宽）；手机同一套把手但是浮层，`visible` 初值 false 默认收起，不占正文宽度。底部动作行是标准件：两个图标 22dp、点区 38dp、整行左右 16dp（`FathomSpace.xl`）、贴面板左下角。**「注意」里新增一条**：平板上开合会改右侧正文宽度，文字重排后列表旧像素偏移失效、内容往上跳，宿主必须锚定（跟随落底／贴顶项回填）＋宽度变化期间轻微淡出过渡；手机是浮层、正文宽度不变，没有这个问题。**How to apply:** 新页面侧栏照这套抄，别再从 External 起步。
