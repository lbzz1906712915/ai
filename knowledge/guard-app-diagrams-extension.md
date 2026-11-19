---
name: 守护 App 图表扩展（diagrams）
description: 图表预览扩展 plugins=diagrams：产物落 ~/AI/output/diagrams、archify 用 config.NODE_BIN 渲染、工具面 POST /v1/diagram/render 与 /api/v1/diagram/{list,view,open} 深链、插件页持久化 android_id；默认中文、手机端整屏外壳布局（画布按高度自适应、底栏分段固定）
aliases: 图表, diagrams, 架构图, 流程图, archify, 图预览
type: project
scope: global
created: 2026-11-19
updated: 2026-11-19
---

**事实**：浏览器 App 的「应用」栏新增扩展插件「图表」（id `diagrams`，2026-11-19 落地）。

- 登记：`guard/tool_manifest.py` 一条 `{'id':'diagrams','name':'图表','description':'架构图 · 流程图 · 说明页','icon':'folder','h5':'diagrams'}`；页面在 `Core/h5/diagrams/index.html`，无需改 App，App 从 `/api/v1/h5/tools` 自动发现、下载、更新、卸载（沿用 `_` 前缀共享库机制）。
- 产物根：`config.DIAGRAM_ROOT`（默认 `~/AI/output/diagrams`，可用 `GUARD_DIAGRAM_ROOT` 覆盖）；接口只列该目录一层的 `.html`，不递归、不列 archify 的 `.json` 回执。
- 渲染：`guard/diagrams.py::render` 用 `config.NODE_BIN` 跑 `~/AI/assets/skill/archify/bin/archify.mjs finalize <type> <candidate.json> <out.html> --quality ... --json`。技能真相源是 `~/AI/assets/skill/`，不要另存副本。本机无 Chrome 时 `browser-check` 只是 skipped，HTML 照常产出（约 820KB/张）。
- 接口：工具面 `POST /v1/diagram/render`（MCP `guard_diagram_render`，body `{type,candidate,slug?,quality?}`，返回 `id/path/bytes/url/open`）；管理面 `GET /api/v1/diagram/list`、`/view?id=`（text/html 内联）、`/open?id=`（302 到 `/h5/diagrams/index.html?open=<id>&android_id=`，插件未下载时回说明页）。
- 深链：插件页把 `android_id` 写进 `localStorage`（键 `guard.android_id`），以后点不带参数的 `/api/v1/diagram/open` 也能调通管理面。
- 图类型与 archify 对齐：architecture/workflow/sequence/dataflow/lifecycle/erd/tree/class/timeline/waterfall/explainer；AI 只产 candidate JSON，布局配色由渲染器决定。

**Why:** 用户要「可随时下载/更新/卸载的图预览插件」，并希望 AI 一键跳到插件里看图；做成 H5 扩展+守护渲染，App 侧零改动，3D（GLB+model-viewer）另案。

**How to apply:** 新增/改图只调 `guard_diagram_render`；排查渲染先看 archify `finalize` 的回执 JSON；接口名单同步 `openapi.yaml`、`toolplane/openapi.yaml`、`/help` 路由表与 `tests/golden/routes.json`（GET 才录快照）。

**补充（2026-11-19 用户验收意见）**：
- 界面默认中文：`render()` 在 candidate 没写 `meta.locale` 时补 `zh-CN`（archify 自带 locales/zh-CN.json，按钮/图例/导出菜单全跟着翻译）。
- 控件不随图动：archify 原生把 `.toolbar`/`.diagram-nav` 绝对定位在图表容器里，拖动/缩放会跟着走；`_fix_chrome()` 在产物 `</head>` 前注入 `guard-viewer-chrome-fix` 样式，把两者改成 `position: fixed` 钉在视口角（幂等，重复渲染不叠加）。
- 老图不会自动变，需重新渲染一次。

**补充（2026-11-19 第二次验收：手机布局重做）**：
- 只在 `@media (max-width: 720px)` 注入「应用外壳」：`html,body` 不滚动、整页 flex 列；`.toolbar` 与 `.diagram-nav` 都 `position: fixed` 钉视口；图表卡片按内容高度收口（不再撑出大片空格），宽图额外给一句「左右拖动查看完整图表」提示。桌面/平板（>720px）完全走 archify 原生布局。
- 反向滑动的根因：archify 在窄屏用 `transform: translateX(var(--archify-scroll-x))` 给底栏做滚动补偿；元素一旦改 fixed，这个补偿就变成反向漂移。必须同时 `transform: none !important; translate: none !important`。
- 另一个坑：`.toolbar` 上不要加 `backdrop-filter`，它会给 fixed 后代造新包含块，导出/风格菜单会被顶出视口（实测 top:72px 却渲染在 y=-79）。
- 底栏在 ≤420px 再收一档（按钮 2.5rem、路径/透镜 padding .35rem），保证 360px 宽也不出现内部横向滚动；`html[data-present="true"]` 时给卡片补 4.75rem 底部内边距并隐藏提示，避免压住底栏。

**How to apply（改完怎么验收）**：本机无 Chrome，但 `~/Library/Caches/ms-playwright/chromium-1148` 可跑无头 Chromium；`~/AI/.tmp/cdp.py <url> <out.png> --width 390 --height 844 --js '<expr>'` 能拿真实视口截图和 `getBoundingClientRect`，滚动前后对比按钮坐标即可复现/回归。

**补充（2026-11-19 第三次验收：画布铺满 + 底栏恒定）**：
- 手机外壳改为 `@media (max-width: 720px), (max-height: 560px)`，竖屏横屏同一套；`.header` 整块 `display:none`，标题不再占位。
- 画布按可用高度等比铺满：`svg { height:100% !important; width:auto !important }`，宽图横向拖动；横屏宽度够时用 `align-items: safe center` 居中，竖屏溢出时自动退回左对齐可滚（`safe` 关键字避免左侧被裁掉）。
- 顶栏 `height:3rem`、底栏 `height:calc(3rem + safe-area-inset-bottom)` 都 `position:fixed`，按钮固定 `height:2.5rem / font-size:12px`，宽度跟随屏宽；≤380px 再收 gap 与按钮宽度，保证底栏自己不横向滚。
- 取消页面捏合缩放：渲染产物 `<meta name=viewport>` 强制 `maximum-scale=1, user-scalable=no, viewport-fit=cover`，插件页 `Core/h5/diagrams/index.html` 同口径；否则双指缩放会把 fixed 底栏一起放大。要看细节用底栏 +/-（archify 自己缩放图表）。
- 缩放到 ≤100% 时容器仍有布局宽度，视觉上居中但可空滚；接受，不再为它加脚本。

**补充（2026-11-19 第四次验收：底栏分段不再被「地图」挤动）**：
- 根因：archify 的「地图」钮（`#btn-overview-map`）只在 `.diagram-container.is-pannable` 时才显示；按高度铺满后图形一可平移它就冒出来，底栏总宽从 371 涨到 429，整条 `overflow-x:auto` 从左侧排布，把 `+` 顶出屏幕。
- 修法：`_CHROME_FIX` 注入一段幂等脚本，把底栏拆成 `.guard-nav-features`（功能钮，`flex:1;min-width:0;overflow-x:auto`）与 `.guard-nav-zoom`（`flex:0 0 auto`，钉右端）；底栏本体 `overflow:hidden`。地图钮出现只让左带可横拖，缩放组 x 坐标不变（390 下实测始终 `zoomX=235`、`+` 右沿 378；360 下 354；横屏 832）。
- 以后别再给底栏恢复整条横向滚动，也别用 `margin-left:auto` 去顶缩放组（总宽超屏时 auto 会塌成 0）。
