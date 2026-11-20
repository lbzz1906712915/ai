---
name: 守护 App 图表扩展（diagrams）（已退役）
description: 守护 App 图表扩展（diagrams）：产物落 ~/AI/.tmp/diagrams、archify 用 config.NODE_BIN
aliases: 图表, diagrams, 架构图, 流程图, archify, 图预览, SVG 图片
type: project
scope: global
status: archived
created: 2026-11-20
updated: 2026-11-20
---

> 2026-11-20 退役：这类开发经验属「代码里随时能查到」的实现细节，不进现行记忆；原文留档仅供取证，不作现行口径。



<!-- claim: id=C-88aceb kind=judgment since=2026-11-19 links=- -->
### 事实：浏览器 App 的「应用」栏新增扩展插件「图表」（id `diagrams…
**事实**：浏览器 App 的「应用」栏新增扩展插件「图表」（id `diagrams`，2026-11-19 落地）。

<!-- claim: id=C-cf5026 kind=fact since=2026-11-19 links=- -->
### 登记：`guard/tool_manifest.py` 一条 `{'id':'d…
- 登记：`guard/tool_manifest.py` 一条 `{'id':'diagrams','name':'图表','description':'架构图 · 流程图 · 说明页','icon':'folder','h5':'diagrams'}`；页面在 `Core/h5/diagrams/index.html`，无需改 App，App 从 `/api/v1/h5/tools` 自动发现、下载、更新、卸载（沿用 `_` 前缀共享库机制）。
- 产物根：`config.DIAGRAM_ROOT`（默认 `~/AI/.tmp/diagrams`，可用 `GUARD_DIAGRAM_ROOT` 覆盖）；接口只列该目录一层的 `.html`，不递归、不列 archify 的 `.json` 回执。
- 渲染：`guard/diagrams.py::render` 用 `config.NODE_BIN` 跑 `~/AI/assets/skill/archify/bin/archify.mjs finalize <type> <candidate.json> <out.html> --quality ... --json`。技能真相源是 `~/AI/assets/skill/`，不要另存副本。本机无 Chrome 时 `browser-check` 只是 skipped，HTML 照常产出（约 820KB/张）。
- 接口：工具面 `POST /v1/diagram/render`（MCP `guard_diagram_render`，body `{type,candidate,slug?,quality?}`，返回 `id/path/bytes/url/open`）；管理面 `GET /api/v1/diagram/list`、`/view?id=`、`/open?id=`。2026-11-20 起产物与 view 的口径已改成图片（`image/svg+xml` 内联、无外壳），见 C-328e9a。
- 深链：插件页把 `android_id` 写进 `localStorage`（键 `guard.android_id`），以后点不带参数的 `/api/v1/diagram/open` 也能调通管理面。
- 图类型与 archify 对齐：architecture/workflow/sequence/dataflow/lifecycle/erd/tree/class/timeline/waterfall/explainer；AI 只产 candidate JSON，布局配色由渲染器决定。

**Why:** 用户要「可随时下载/更新/卸载的图预览插件」，并希望 AI 一键跳到插件里看图；做成 H5 扩展+守护渲染，App 侧零改动，3D（GLB+model-viewer）另案。

**How to apply:** 新增/改图只调 `guard_diagram_render`；排查渲染先看 archify `finalize` 的回执 JSON；接口名单同步 `openapi.yaml`、`toolplane/openapi.yaml`、`/help` 路由表与 `tests/golden/routes.json`（GET 才录快照）。

<!-- claim: id=C-14ac49 kind=judgment since=2026-11-19 links=- -->
### 补充（2026-11-19 用户验收意见）
**补充（2026-11-19 用户验收意见）**：
- 界面默认中文：`render()` 在 candidate 没写 `meta.locale` 时补 `zh-CN`（archify 自带 locales/zh-CN.json，按钮/图例/导出菜单全跟着翻译）。
- 控件不随图动：archify 原生把 `.toolbar`/`.diagram-nav` 绝对定位在图表容器里，拖动/缩放会跟着走；`_fix_chrome()` 在产物 `</head>` 前注入 `guard-viewer-chrome-fix` 样式，把两者改成 `position: fixed` 钉在视口角（幂等，重复渲染不叠加）。
- 老图不会自动变，需重新渲染一次。

<!-- claim: id=C-e2ca1e kind=rule since=2026-11-19 links=- -->
### 补充（2026-11-19 第二次验收：手机布局重做）
**补充（2026-11-19 第二次验收：手机布局重做）**：

**已作废（2026-11-20）：手机外壳方案整体撤销，图表回到 archify 原样、点开走浏览器直看；见 C-80692d。以下记录仅留作踩坑史。**
- 只在 `@media (max-width: 720px)` 注入「应用外壳」：`html,body` 不滚动、整页 flex 列；`.toolbar` 与 `.diagram-nav` 都 `position: fixed` 钉视口；图表卡片按内容高度收口（不再撑出大片空格），宽图额外给一句「左右拖动查看完整图表」提示。桌面/平板（>720px）完全走 archify 原生布局。
- 反向滑动的根因：archify 在窄屏用 `transform: translateX(var(--archify-scroll-x))` 给底栏做滚动补偿；元素一旦改 fixed，这个补偿就变成反向漂移。必须同时 `transform: none !important; translate: none !important`。
- 另一个坑：`.toolbar` 上不要加 `backdrop-filter`，它会给 fixed 后代造新包含块，导出/风格菜单会被顶出视口（实测 top:72px 却渲染在 y=-79）。
- 底栏在 ≤420px 再收一档（按钮 2.5rem、路径/透镜 padding .35rem），保证 360px 宽也不出现内部横向滚动；`html[data-present="true"]` 时给卡片补 4.75rem 底部内边距并隐藏提示，避免压住底栏。

<!-- claim: id=C-25b9e3 kind=judgment since=2026-11-19 links=- -->
### How to apply（改完怎么验收）
**How to apply（改完怎么验收）**：本机无 Chrome，但 `~/Library/Caches/ms-playwright/chromium-1148` 可跑无头 Chromium；`~/AI/.tmp/cdp.py <url> <out.png> --width 390 --height 844 --js '<expr>'` 能拿真实视口截图和 `getBoundingClientRect`，滚动前后对比按钮坐标即可复现/回归。

<!-- claim: id=C-f0dbd9 kind=judgment since=2026-11-19 links=- -->
### 补充（2026-11-19 第三次验收：画布铺满 + 底栏恒定）
**补充（2026-11-19 第三次验收：画布铺满 + 底栏恒定）**：

**已作废（2026-11-20）：手机外壳方案整体撤销，图表回到 archify 原样、点开走浏览器直看；见 C-80692d。以下记录仅留作踩坑史。**
- 手机外壳改为 `@media (max-width: 720px), (max-height: 560px)`，竖屏横屏同一套；`.header` 整块 `display:none`，标题不再占位。
- 画布按可用高度等比铺满：`svg { height:100% !important; width:auto !important }`，宽图横向拖动；横屏宽度够时用 `align-items: safe center` 居中，竖屏溢出时自动退回左对齐可滚（`safe` 关键字避免左侧被裁掉）。
- 顶栏 `height:3rem`、底栏 `height:calc(3rem + safe-area-inset-bottom)` 都 `position:fixed`，按钮固定 `height:2.5rem / font-size:12px`，宽度跟随屏宽；≤380px 再收 gap 与按钮宽度，保证底栏自己不横向滚。
- 取消页面捏合缩放：渲染产物 `<meta name=viewport>` 强制 `maximum-scale=1, user-scalable=no, viewport-fit=cover`，插件页 `Core/h5/diagrams/index.html` 同口径；否则双指缩放会把 fixed 底栏一起放大。要看细节用底栏 +/-（archify 自己缩放图表）。
- 缩放到 ≤100% 时容器仍有布局宽度，视觉上居中但可空滚；接受，不再为它加脚本。

<!-- claim: id=C-d36041 kind=judgment since=2026-11-19 links=- -->
### 补充（2026-11-19 第四次验收：底栏分段不再被「地图」挤动）
**补充（2026-11-19 第四次验收：底栏分段不再被「地图」挤动）**：

**已作废（2026-11-20）：手机外壳方案整体撤销，图表回到 archify 原样、点开走浏览器直看；见 C-80692d。以下记录仅留作踩坑史。**
- 根因：archify 的「地图」钮（`#btn-overview-map`）只在 `.diagram-container.is-pannable` 时才显示；按高度铺满后图形一可平移它就冒出来，底栏总宽从 371 涨到 429，整条 `overflow-x:auto` 从左侧排布，把 `+` 顶出屏幕。
- 修法：`_CHROME_FIX` 注入一段幂等脚本，把底栏拆成 `.guard-nav-features`（功能钮，`flex:1;min-width:0;overflow-x:auto`）与 `.guard-nav-zoom`（`flex:0 0 auto`，钉右端）；底栏本体 `overflow:hidden`。地图钮出现只让左带可横拖，缩放组 x 坐标不变（390 下实测始终 `zoomX=235`、`+` 右沿 378；360 下 354；横屏 832）。
- 以后别再给底栏恢复整条横向滚动，也别用 `margin-left:auto` 去顶缩放组（总宽超屏时 auto 会塌成 0）。

<!-- claim: id=C-8dc1f1 kind=judgment since=2026-11-20 links=- -->
### 补充（2026-11-20 第五次验收：画布高度塌成 0、卡片滑不动）
**补充（2026-11-20 第五次验收：画布高度塌成 0、卡片滑不动）**：

**已作废（2026-11-20）：手机外壳方案整体撤销，图表回到 archify 原样、点开走浏览器直看；见 C-80692d。以下记录仅留作踩坑史。**
- 症状：手机上画布完全看不到（量出来 `h=0`），左右拖不到内容，备注卡片也上下滑不动。
- 根因：外壳 `.container` 写成 `display:flex; flex-direction:column` 却没给确定高度，高度只能由子元素反算；`.diagram-container` 又 `flex:1` + `overflow-y:hidden`，两个「谁定高」互相等，最后算成 0。卡片被 `body{overflow:hidden}` 锁死，等于整页没有滚动容器。
- 修法：外壳改 `display:block; flex:1 1 auto; min-height:0`（高度由视口给）+ `overflow-y:auto`，图形与卡片一起在壳内纵向滚；画布 `flex:none; height:auto`，宽图保底 `min-width:45rem`，普通图 100% 宽；`align-items/justify-content` 用 `safe center` 防左侧被裁。
- 手势：画布 `touch-action: pan-x pan-y`（只写 `pan-x` 会让画布区的纵向手势失效，卡片滑不动）；放大进入 `.is-pannable` 时再让位给 archify 的 pointer 拖动（`touch-action:none`）。
- 必守：外壳高度只能「视口 → 外壳」单向传，别让子元素反算；`.reader-rail`/`.cards` 必须留在文档流里（`display:block`），不要再套一层 overflow。

<!-- claim: id=C-5b71d4 kind=judgment since=2026-11-20 links=- -->
### 补充（2026-11-20 注入样式与交付回执）
**补充（2026-11-20 注入样式与交付回执）**：
**已作废（2026-11-20）：手机外壳方案整体撤销，图表回到 archify 原样、点开走浏览器直看；见 C-80692d。以下记录仅留作踩坑史。**
`_fix_chrome` 注入样式的时机在 archify `finalize` 之后，产物字节会变；不同步 `.delivery.json` 的 `artifact.sha256/bytes` 就等于每次渲染都让回执作废，`archify check --require-provenance` 报 `delivery/provenance-mismatch`。现在 `_fix_chrome` 末尾调 `_sync_delivery` 就地改回执，只换摘要不动其余字段；`tests/test_diagrams.py` 钉住这条。

<!-- claim: id=C-80692d kind=judgment since=2026-11-20 links=C-e2ca1e,C-f0dbd9,C-d36041,C-8dc1f1,C-5b71d4 -->
### 撤销（2026-11-20 外壳方案作废，图表回到普通 HTML）
**撤销（2026-11-20 外壳方案作废，图表回到普通 HTML）**：用户拍板不要「手机外壳」，架构图就是普通 HTML，点开用浏览器原生预览。`guard/diagrams.py` 已删掉 `_CHROME_FIX`、`_VIEWPORT`、`_fix_chrome`、`_sync_delivery`，`render()` 直接返回 archify `finalize` 的产物，一个字节都不改；存量产物里的 `#guard-viewer-chrome-fix` 样式块与 `user-scalable=no` viewport 已清掉，`.delivery.json` 摘要重新对齐，两张图 `archify check --require-provenance` 都是 `current`。
- 深链 `/api/v1/diagram/open?id=` 改成 302 到 `/api/v1/diagram/view?id=`（带 android_id），浏览器直接看图，不再经 `/h5/diagrams/index.html` iframe 套一层；不带 id 才回列表页。2026-11-20 起 view 返回的是 SVG 图片（C-328e9a）。
- `tests/test_diagrams.py` 改成反向契约：render 后产物必须与 archify 写出的字节完全一致，模块里不许再有注入钩子，存量图不许带旧外壳。
- 别再给图表加顶栏/底栏/整屏外壳或强制禁止缩放：archify 原生页面在手机浏览器里自己就能看，加壳只会制造新的布局坑。

<!-- claim: id=C-328e9a kind=judgment since=2026-11-20 links=C-80692d -->
### 补充（2026-11-20 第六次验收：只交付一张 SVG 图片）
**补充（2026-11-20 第六次验收：只交付一张 SVG 图片）**：用户不要带工具栏的 HTML 查看器，也不要任何顶栏/底栏/按钮——图表交付就是**一张图片**，浏览器原生看图、双指缩放。
- 产物：`guard/diagrams.py::render()` 照旧跑 archify `finalize` 出 HTML，但 HTML 只落 `DIAGRAM_ROOT/.src/<id>.html`（连同 `.delivery.json` 等回执）当渲染源与溯源，不对外、不进清单；对外只有 `<id>.svg`。存量两张图是搬进来的，回执里的 `output` 路径已同步到 `.src/`，`archify check --require-provenance` 仍为 `current`。
- 导出：`Core/scripts/diagram-svg-export.mjs` 起无头 Chromium（`ARCHIFY_CHROME`/`GUARD_CHROME_BIN` 优先，否则找 playwright 缓存与常见安装位置），等页面就绪后点 archify 自己的「导出 → SVG」，把下载的独立 SVG 落到目标路径。不自己解析 CSS：字体、主题变量、节点样式都由页面按当前主题算好内联，自己拼迟早漏规则。
- 收尾 `_staticize_svg`：保留固有 `width/height` 属性，CSS 改 `width:100%; height:auto`——只写 `width` 会让根元素高度退回 100% 视口，整图被拉成方块再上下留白；同时删 `data-animation`/`data-animate`，免得支持的浏览器重跑描边动画、不支持的停在透明初态。
- 接口：`view` 按真实类型回 `image/svg+xml`；`items` 只列根目录图片（`.svg` 为主，兼容常见位图）；插件页点一行直接 `location.href` 到 view，不再 iframe 套壳。
- 验收：`tests/test_diagrams.py` 钉住「根目录只有一张 SVG、无 `<script`/`btn-export`/`user-scalable=no`、有固有宽高与 `width:100%;height:auto`」。

**Why:** 用户要放大看细节，archify HTML 的工具栏和外壳在手机上是干扰；矢量 SVG 缩放不糊、体积小（约 186KB/张），比 PNG 位图合适。

**How to apply:** 重渲染只走 `guard_diagram_render`；无头浏览器不可用会报 `DRAW_ENGINE_MISSING`/`DRAW_FAILED`，先确认 Chromium 路径。存量图转换也走 `.src/` + 导出器，别手写解析 HTML。

<!-- claim: id=C-6f7b86 kind=rule since=2026-11-20 links=C-cf5026,C-328e9a -->
### 图表产物落临时目录
**图表产物落临时目录**（2026-11-20 用户定）：`config.DIAGRAM_ROOT` 默认从 `~/AI/output/diagrams` 改成 `~/AI/.tmp/diagrams`（仍可用 `GUARD_DIAGRAM_ROOT` 覆盖）；架构图/流程图是一次性的看图产物，不进 `output/` 成品区。

**Why:** 用户原话「以后都要放到临时文件夹」——成品区只留要长期交付的东西，避免几十张图把 `output/` 稀释掉。

**How to apply:** 要长期留图就把文件搬出 `.tmp/`（或调 `GUARD_TMP_MAX_AGE_DAYS`）；凌晨临时清理按 mtime 删隔夜未动的条目，包括整个 `diagrams` 目录。
