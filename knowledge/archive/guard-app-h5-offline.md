---
name: guard-app-h5-offline（已退役）
description: 守护 App 扩展（原名「扩展工具」，2026-11-09 用户定名）的卡片化与离线化契约——宫格收成一张「扩展」卡、列表页按 /api/v
aliases: 扩展离线, 扩展工具, h5 缓存, 扩展卡
type: project
scope: global
status: archived
created: 2026-11-20
updated: 2026-11-20
---

> 2026-11-20 退役：这类开发经验属「代码里随时能查到」的实现细节，不进现行记忆；原文留档仅供取证，不作现行口径。



<!-- claim: id=C-e967a0 kind=judgment since=2026-11-09 links=- -->
### 名称与首页落位（2026-11-09 用户定）
**名称与首页落位（2026-11-09 用户定）**：这个入口就叫**「扩展」**——入口卡标题、列表页标题（`openPage`）、读取中文案（"正在读取扩展资源…"）、宫格分区标题（`tools_section_title`）都不再写"扩展工具"。平板三栏里它不留在下方全宽区，而是进第三栏（服务那栏）**最后**一张卡；全宽区从此不再挂这两张卡（另一张行情卡 2026-11-13 已随接口文档卡一起收进核心坞，见 [guard-app-core-dock-and-stock-quotes](guard-app-core-dock-and-stock-quotes.md)）。

<!-- claim: id=C-46fef4 kind=rule since=2026-11-08 links=- -->
### 入口是一张「隧道形」卡，不在宫格占位
**入口是一张「隧道形」卡，不在宫格占位**：首页服务页里「扩展工具」入口与「隧道 · 88FRP」完全同款（`page_services.xml` 的 `h5_tools_entry`：bg_card + 32dp 图标块 + 12.5sp 标题 + 10sp 副标题 + 右 chevron），`paintToolGrid` 里带 `h5` 字段的条目一律 `continue` 不占宫格；宫格一条不留时分区标题（`tools_section_title`，原文案就是"扩展工具"）自动 GONE——2026-11-08 用户定：宫格上方那行标题不要，卡片要跟隧道一样。副标题"4 个 · 本机已占 X"里的 X **直接扫 `filesDir/h5` 实测**（`paintH5ToolEntry()`），不依赖服务端清单，启动即准确。点入口进 `openH5ToolsPage()`，**点列表行才进插件本体**，且必须用 `h5ManifestEntries()` 按插件名回查清单条目再走 `openTool`，不在列表页重写路由。

<!-- claim: id=C-644735 kind=judgment since=2026-11-08 links=- -->
### 体积与依赖的唯一数据源是服务端
**体积与依赖的唯一数据源是服务端**：`GET /api/v1/h5/tools`（`guard/h5_assets.py`，只读清点、服务器侧不写文件）回 `items[]`（plugin/id/name/description/icon/files/bytes/shared/sharedBytes/totalBytes）与 `shared[]`（h5 根下以 `_` 开头的共享库，带 files/bytes/usedBy）。共享库靠扫插件正文里的 `../_mp/`、`/_ort/` 引用发现，新增 `_xxx` 目录自动纳入，插件名单跟着 `/api/v1/tools` 的 `h5` 字段走——App 与服务端都不硬编码插件名。2026-11-08 实测：手指跟踪 7.5MB 用 `_mp`(9.3MB)，视线焦点 8.4MB 用 `_mp`+`_ort`(20.7MB)。2026-11-09 用户定：TTS 与股票从扩展工具移出（改走 App 原生页、算法在守护侧跑，不需下载资源），扩展工具只剩这两个资源型插件，`h5/tts` 与 `h5/stocks` 目录已删，详见 [guard-app-core-dock-and-stock-quotes](guard-app-core-dock-and-stock-quotes.md)。

<!-- claim: id=C-7e7e7f kind=rule since=2026-11-08 links=- -->
### 下载与移除
**下载与移除**：下载走 `GET /api/v1/h5/pull?plugin=`（内存现打 zip，条目路径与 `/h5/` URL 一致），zip 先流式解到 `filesDir/h5/.pull-<时间戳>` 临时目录，**全部解完才整目录归位**——半途断网若直接写目标目录就留半份包，工具会拿残缺资源跑出莫名其妙的错。顶层目录名以 `_` 开头的进 `filesDir/h5/_shared/<库>/`，其余进 `filesDir/h5/<插件>/`。"已离线"只认 `index.html` 在不在。移除删插件本体，再按 `h5SharedUsers()` 的引用计数删没人用的共享库（`h5Assets` 没拉到时 deps 为空、共享库一律不删，宁多留不误删）。

<!-- claim: id=C-151656 kind=rule since=2026-11-08 links=- -->
### 离线生效靠拦截
**离线生效靠拦截**：容器 WebViewClient 里加 `shouldInterceptRequest`，只按 URL 的 **path** 判断（`/h5/...`），不按 host——局域网与隧道切地址时同一份离线包仍该命中；命中本机文件回 `WebResourceResponse`（`.wasm` 必须显式给 `application/wasm`，onnxruntime 才肯接），否则 `return null` 照常回源。

<!-- claim: id=C-f8a15f kind=rule since=2026-11-11 links=- -->
### 未下载不给用（2026-11-11 用户改口，推翻旧口径"能打开不等于已装载、不下载也能在线跑"）
**未下载不给用（2026-11-11 用户改口，推翻旧口径"能打开不等于已装载、不下载也能在线跑"）**：`openH5Page` 开头先查 `h5Downloaded(plugin)`，本机没副本就只弹提示"还没下载，先去「扩展」列表下载"，**不再在线回源试用**。配套两条：H5 容器 WebView 一律 `LOAD_NO_CACHE`（读写都禁，插件只从本机离线包出，不给 WebView 留 HTTP 缓存副本）；onResume 跑一次 `purgeWebViewCacheOnce()`（SharedPreferences 幂等标记），把改造前攒下的 WebView 共享 HTTP 缓存一次性清干净。列表页一行仍是两样东西：名称 + 装载到手机会占用的体积（`totalBytes`，含它依赖的共用库），状态由按钮本身表达——本机有 `index.html` 就写「移除」（内容指纹对不上服务端 `version` 时前面多一个「更新」），没有就写「下载」。

**Why:** 落 filesDir 而不是 cacheDir——App 已有"每日缓存清扫"会把 `cacheDir` 里的一次性副本删掉，离线包必须活过清扫；且清扫清单只认 `share-in-*`/`reader-img-*`/`preview-*.pdf`/`share/` 这些前缀，新增落缓存的文件不补进清扫清单就是永久残留。

**How to apply:** 再要加离线资源类功能，照这套四件套——服务端只读清点接口 + 内存打包接口（路径与 URL 同构）+ 临时目录换完整体替换 + path 口径拦截；接口两处自述（`control.py` HELP routes、`_API_MODULES`「系统」组、`dict.paths` 词典、`openapi.yaml`）与 `tests/test_control.py` 的路由数断言必须同批补，`test_help_matches_openapi_paths` 会锁两边一致。已知缺口：电脑端插件更新后，手机拿的是旧副本，得先「移除」再「下载」才会刷新。
