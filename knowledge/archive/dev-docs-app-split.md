---
name: dev-docs-app-split（已退役）
description: AI资产（原开发文档）App 与内容检索的分工（含 docs.search 已下线、统一走 search.all）
aliases: AI资产, 开发文档 App, 文档 App, gallery, 拆 App, 记忆板块, 组件库 App
type: project
scope: global
status: archived
created: 2026-11-20
updated: 2026-11-20
---

> 2026-11-20 退役：这类开发经验属「代码里随时能查到」的实现细节，不进现行记忆；原文留档仅供取证，不作现行口径。



<!-- claim: id=C-35abed kind=judgment since=2026-11-16 links=- -->
### 文档独立成 App（2026-11-16 用户定）
**文档独立成 App（2026-11-16 用户定）**：接口文档与 `~/AI/assets/Document/*.md`（开发规范等）整体从方寸搬到「AI资产」APP——工程内 `Project/fangcun/android/gallery` 模块，包名仍是 `com.lbzz.componentlibrary`，桌面名与 android:label 改「开发文档」，versionCode 2 / 0.2.0。方寸里 `ui/feature/docs/`（`DocumentsScreen.kt`、`ApiDocsScreen.kt`）两个文件已删，`GuardNav` 的 `api_docs` / `documents` / `api_docs_module:` 路由已删，守护 `guard/tool_manifest.py` 的 `api_docs` 条目已删（核心坞回到 files / schedule / browser 三格），`guard/tools.py` 项目名改「开发文档」。

<!-- claim: id=C-f871b2 kind=judgment since=2026-11-16 links=- -->
### 新 App 的结构
**新 App 的结构**：根页面 `DevDocsApp.kt` 顶部一排「文档 / 组件库」胶囊切换；文档侧 `docs/DocsScreen.kt`（原 880 行文档站，页头只剩大类下拉＋手机目录开关，下拉刷新包整页）、`docs/DocsParts.kt`（接口模型/弹窗/徽章）、`docs/DocsApi.kt`（自带最小取数客户端，局域网 `http://192.168.1.65:8888` 优先、隧道 `http://8.137.213.214:16178` 兜底，带 `X-Android-ID`）；组件库侧仍是 `ComponentLibraryApp`（搜索 → 真样品），组件本体继续只有 `components` 一份。两个 App 都用默认 debug 签名（证书 SHA-256 相同 → 同机 ANDROID_ID 相同），设备白名单不用另加。

**Why:** 文档是给 AI 与开发看的只读内容，和方寸的聊天/设备控制是两条生命线；放一个 App 里每次改文档页都要重装主 App，且首页核心坞被文档入口占了一格。拆开后文档侧加内容仍只加 md 文件（守护 `GET /api/v1/documents`、`/api/v1/documents/{id}`、`/api/v1/api-docs`、`/api/v1/api-docs/md` 全部保留不动），方寸回归纯控制面。

**How to apply:** 要改文档内容先看能不能只改 `~/AI/assets/Document/` 下的 md；要改文档页样式/交互只编 `gallery` 模块（`guard_android_build_install` project=component-library），别再把文档页往方寸塞。清单里再加 doc 类入口没有意义——方寸已无 docs 路由。

<!-- claim: id=C-69b470 kind=judgment since=2026-11-16 links=- -->
### 2026-11-16 补：开发文档页收口
**2026-11-16 补：开发文档页收口**：文档大类列表跳过 id 为「组件库」的 md（组件库已是顶部 Tab，不再重复）；手机目录抽屉高度上限 300dp → 200dp（按行数估高、仍封顶自滚）。

**Why:** 同一入口出现两次会让人以为文档里还有一套过时组件说明；原抽屉占掉半屏。

**How to apply:** 顶部 Tab 已有的板块不要在文档大类里再开一份；手机目录估高按 `headings.size` 算行数。

<!-- claim: id=C-3850af kind=rule since=2026-11-16 links=- -->
## 2026-11-16 侧边栏与可配接口地址（0.2.2 / versionCode 4）
- 顶部胶囊退役，改为「侧边栏 + 单页」：左上角是侧边栏开关（`ic_menu`），侧边栏依次是 `/api/v1/documents` 返回的文档（排除「组件库」，首项开发规范）、组件库、接口，最下方一条「设置」。
- 组件库两级页面都留开关：搜索页用 `DevTopBar`，组件页在返回 chip 右侧再放一个 `FathomIconButton`，不能只有一级能开抽屉。
- 接口基址不在文档里写死：守护 `api_doc_md.py` 输出 `{{base}}` 占位符（去掉「本机基址」行，示例里的真实地址同样替换成占位符），App 端 `DocsApi` 存 `dev_docs/api_base` 偏好、渲染前把占位符换成当前基址；没设置时仍先局域网 `192.168.1.65:8888`、失败退隧道。
- 接口详情按 `### ` 拆段，一段一张 `FathomCard`；「调用地址」由 App 用当前基址 + 路径现拼并复制整条 URL，「调用情况」用清单数据现拼；复制统一走 `CopyChip`，成功变蓝 1.5 秒。
- 换域名只改设置页、不重装；设置页保存/恢复自动后各页按新基址重取。

**Why:** 守护地址以后会换（域名/端口/隧道），写进 md 等于每次换地址都要重生成文档并重装 App；端上可配后文档内容与部署位置解耦。

**How to apply:** 新增接口文档段落时不要在 md 里写真实基址，一律 `{{base}}`；端上要展示地址就走 `DocsApi.displayBase()` + `withBase()`，不要另写死 IP。

<!-- claim: id=C-f4ddc2 kind=rule since=2026-11-16 links=C-2f5ed9 -->
## 2026-11-16 接口卡片口径微调
- 接口段的静态 md 标题收短：`### 入参` / `### 出参` / `### 说明`（守护 `api_doc_md.py` 同步改），测试 `SECTIONS` 跟着改。
- 入参/出参只写参数表、字段表与请求体示例，删掉「这条接口没有入参」「规格未登记」「统一信封」这类叙述句；段内没内容就不摆空卡。
- 每张段卡点标头可收起（收起态只留标题行），收起状态按接口记，不做持久化。
- 调用地址卡不再放「改地址」入口，改地址只留侧边栏「设置」；地址卡只留方法徽章、URL 与复制。

**Why:** 用户看接口时卡片里夹叙述句是噪音，改地址入口出现在每张地址卡也重复；收起让一屏能放下更多段。

**How to apply:** 生成接口正文时不要在入参/出参段补解释性句子；新增段卡一律走 `DocSectionCard(expanded/onToggle)`，别绕过收起状态。

**文档按「主题归属」分工（2026-11-16 用户定）**：`assets/Document/工程细则.md` 只放工程动作（装机、无线调试、依赖、WebView、迁移、发布、在线信号）；凡是描述组件、配色、字体、动效的口径一律归 `组件库.md`，工程细则对应小节只留一行「见 AI资产『组件库』」加 App 侧落地动作。

**Why:** 用户看到工程细则里塞着字体与配色细则，要求「字体放到字体库，跟组件相关的放到组件注意里」——同一事实写两处必然漂移（实测组件库还写着「四档 0.9/1.0/1.15/1.3」，代码早已是连续滑条 0.9–1.3）。

**How to apply:** 组件库.md 由 `tools/gen-component-doc.py` 从「`_组件库-前言.md`（人写）+ `component_doc.py` 里的 Token/字体/USAGE_MD/NOTES + FathomCatalog」生成，改配色与字体要改这两处源码再跑生成并过 `--check`，不能直接编辑生成的 md。

**检索去重（2026-11-16 用户定）**：字号、字体相关只允许出现在「组件库·字体」一节，其他板块不许提；平板排布（断点/列数/最大宽/交互等价）归「组件库·排布」，异步加载与失败态口径归「组件库·草稿口径」，`工程细则` 只留 App 侧动作（重建时机、共享偏好键名、edgeToEdge、原生取色）。

**Why:** 用户原话「搜出来只保留字体字号那一页，其他地方都不要提及，不然干扰搜索」；同一件事写多处还会漂移（组件库曾写死「四档」，代码实为连续滑条）。

**How to apply:** 新写或搬动口径时先问「这属于组件/主题/字体/排布还是工程动作」；工程细则里不再写「见组件库·某个字面标题」，只写一句范围说明。

**首页只有一个搜索框（2026-11-16 用户定）**：AI资产 APP 首页不摆热门、目录、说明文字，只一个搜索框；搜全部 `assets/Document/*.md`（工程细则、开发规范、组件库含字体），命中以结果列表呈现；点一条**只显示命中的那一段**（按段标题从全文切出，顶栏「全文」再摊开整份），不把整份文件摆出来。

**组件库不再自带搜索（2026-11-16 用户定）**：侧边栏第一项固定「搜索」回首页，组件库整页改成组件清单（`ComponentListScreen`），找组件统一回首页搜；一个 App 里只留一套搜索框（`DocsSearchField`）。

**全局文档搜索接口**：`GET /api/v1/documents/search?q=`（`guard/documents.py` 的 `search()`）——按 1–3 级标题切段，`_` 草稿不参与；query 按空白拆词，每个词都要出现（AND）；命中标题或正文即算，按命中密度排序，最多 60 条；回 `hits[]` 的 `doc/title/heading/line/snippet/body`（`snippet` 是命中的那一行，`body` 是这一段正文、超 1200 字截断；同一段只回一条，只有标题没有正文的父标题不回），`heading` 与 `MarkdownView.onHeadingOffset` 的 key 一致，直接当滚动锚点用。搜的字号/字体内容只来自组件库·字体一节，不另立来源。

**改完只构建装机**：`guard_android_build_install(project="component-library")`（APK 落 `gallery/build/outputs/apk/debug/gallery-debug.apk`），界面交用户验证，不代点。

**Why:** 文档分散在多份 md，用户只想一处搜到全部再直达段落；后端按段搜比端上全文下发省流量，也让 App 不依赖文档结构。

**How to apply:** 新增文档板块只丢 md 进 `assets/Document/` 就自动进搜索；要加接口文档进搜索改 `documents.search()` 的扫描目录，别在 App 侧另写匹配。AI 要「一段」也调这个接口拿 `body`，不必 `guard_docs_get` 整份文件再自己切。

**搜索列表不许被返回清空（2026-11-16 用户定）**：搜索的词、命中与列表滚动位置放在根页面持有的 `DocSearchState`（词走 rememberSaveable，命中在内存），从文档页按系统返回回首页时列表原样还在，只有清空输入框才清；同一个词回首页不重查、不闪。

**组件库 md 从搜索结果进**：侧边栏文档清单排除了 `组件库.md`（避免和固定「组件库」项重复），但搜索结果里会出现它的段落——点它要按板块 id 直接打开那份 md 的段页，不能因为清单里没有就落回首页（踩过一次：点了没反应）。

**Why:** 用户搜完点进去看一段，返回后还要接着看别的条目，列表被重置等于每次重新输入；搜索命中的文档 id 不在侧边栏清单里时被当成无效板块，表现为「点了没反应」。

**How to apply:** 首页搜索状态一律放 `DevDocsApp` 持有再传给 `DocSearchScreen`，不要在页面内部 remember；新增「清单里有、搜索也能命中」的板块时，板块解析要按 id 兜底，不要只认清单。

**组件库标题与「用法」代码（2026-11-16 用户定）**：组件库清单页与组件详情页页头都用中文组件名当主标题，`FathomXxx` 英文名降为次要标题（字段 `FathomComponentEntry.zh`，27 条全部填好，空则退回英文名）。

`组件库.md` 每节除 用途/参数/取值/注意 外还有「用法」```kotlin 代码块：由 `tools/component_doc.py` 解析登记表 `usage = listOf(...)` 逐行还原（Kotlin 字面量转义），改用法只改 `FathomCatalog.kt` 再跑 `python3 tools/gen-component-doc.py`，不手改生成的 md。搜索接口返回的 `body` 就是这一段，和 AI 通过 MCP 拿到的是同一份内容。

**Why:** 用户要求「组件使用」里要有现成用法，AI 与人都照抄同一段，不回源码猜参数怎么填；中文名做主标题是可读性，英文名留着对得上代码。

**How to apply:** 新增组件时在登记表补 `zh` 与 `usage`，跑生成器与 `--check`；解析登记表一律按条目块取字段，不要用一条大正则抠多个字段——`purpose` 用 `+` 拼多行的条目会被漏掉（`AnimatedNumber` 就这么漏过）。

**AI 侧按段搜索工具（2026-11-16）**：`docs.search`（MCP 名 `guard_docs_search`，`GET /v1/docs/search?q=&limit=`）与 App 首页搜索共用 `guard/documents.py::search()`——同一份 `assets/Document/*.md`、同一套按段切分与排序，回 `hits[]`（doc/title/heading/line/snippet/body）。AI 要一段就调它，别先 `guard_docs_get` 取整篇再自己切。

**Why:** 用户问「搜索出来的结果就是 AI 拿到的东西吗」——之前不是：App 走 `/api/v1/documents/search`（管理面），AI 工具面只有 `docs.get` 整篇，口径会分叉。

**How to apply:** 文档检索相关改动只改 `documents.search()` 一处，App 与 AI 两条路由都调它；新增工具面能力按 `capabilities()` 的 `cap()` 格式登记，同步 `toolplane/openapi.yaml`，改完 `launchctl kickstart -k gui/$(id -u)/com.guard.daemon` 才生效。

**AI 侧读文档不许整篇塞上下文（2026-11-16 用户定）**：AI 找内容只调 `docs.search`（MCP `guard_docs_search`），回的是命中的那一段（`snippet` + `body`）；`docs.get` 改成分页（`maxChars` 默认 8000、`offset`/`nextOffset`/`truncated`），只在确实要整篇时按页读，描述里已写明「找内容先搜」。

**两条路由、一份实现**：App 首页走管理面 `GET /api/v1/documents/search`，AI 走工具面 `GET /v1/docs/search`，两个 handler 都调 `documents.search()`，同一份 `assets/Document/*.md`、同一套切段与排序——实测同词同结果、同 `body`。App 的整篇读取 `GET /api/v1/documents/{id}` 仍是整篇（它自己渲染，不进 AI 上下文）。

**Why:** 用户要求「AI 侧同样不允许搜整个文件，和我的搜索结果保持一致」；整篇动辄上万字，会把真正要看的那句冲掉，还会让 App 与 AI 的口径分叉。

**How to apply:** 新增检索类能力一律回段不回整篇并带 `body`；改搜索口径只改 `documents.search()` 一处，两条路由自动一致。

**搜索命中组件进组件页，不进 md（2026-11-16 用户定）**：`组件库.md` 的 `### FathomXxx` 段命中后，App 用 `FathomCatalog.entry(段标题)` 对上登记项，直接打开菜单里的组件页（真样品 + 参数 + 用法），行标题用中文名、副标题「组件 · FathomXxx」；返回仍回首页原列表。md 段本身保留，因为 AI 那侧的内容口径就是它。

**两条搜索路由不能合并（2026-11-16）**：`/api/v1/documents/search` 给手机（管理面，X-Android-ID 白名单），`/v1/docs/search` 给 AI 工具面（仅本机回环，403 LOOPBACK_ONLY），MCP 只是把后者包成 `guard_docs_search`。App 是局域网设备，直接调 `/v1/*` 会被拒；能统一的是实现——两个 handler 都调 `documents.search()`，同词同结果已实测。

**Why:** 用户问「能不能统一成一个接口」「为什么搜到的是 md 不是菜单组件」；把 `/v1/*` 对局域网开放会连带把有副作用的工具面暴露给设备。

**How to apply:** 改搜索口径只改 `documents.search()`；页面命中组件一律按登记表转到组件页，不要把 md 段当组件详情展示。

**文档清单不许藏文件（2026-11-16 用户定，已报过一次「幽灵文档」）**：\`assets/Document/*.md\` 里每一份都必须出现在AI资产 App 的侧边栏；界面要换入口就改 \`picked\` 决议（\`组件库.md\` 清单项 → 组件库页，搜索点名某一段才摊 md），不许在清单构造里 \`continue\` 掉某份文档。闸门 \`tools/check-design-rules.py\` 第五条盯着这条：清单块里出现 \`id == "…"\` 就报错。

**文档正文不带界面标记（2026-11-16 用户定）**：\`组件库.md\` 里的 \`@@组件名\`（就地摆样品）与 \`@c(#RRGGBB)\`（画色块）已从生成器与前言里清掉——AI 通过 \`docs.get\`/\`docs.search\` 读到的是纯 Markdown。配套：\`MarkdownView\` 现在认裸写的 \`#RRGGBB\` 直接画色块；\`documents._plain()\` 出口再兜一层（整行 \`@@\` 删掉、\`@c(#…)\` 还原成 \`#…\`），旧文件也不会漏标记给 AI。

**Why:** 用户看到搜索结果里的组件库 md 不在列表里，认为这是失误；又担心「文档里夹着 App 样式」AI 读不懂。

**How to apply:** 新增文档只往 Document 丢 md，App 自动出现；渲染指令一律留在界面代码里，不写进文档正文。

**组件库不再有 md，只有组件本体（2026-11-16 用户拍板）**：`assets/Document/组件库.md` 已物理删除——用户原话「既然能够直接检索组件库 为什么要留着MD文件 属于是重复」。组件唯一真相仍是 `components/.../FathomCatalog.kt`，另有一份生成索引 `assets/components.json`（27 组件，含 `arguments` 逐条参数、`usage` 现成 kotlin 用法、tokens、notes）供 AI 检索；App 组件页直接读登记表。原 md 的规则段落不丢，拆成 `assets/Document/设计规范.md`（配色 / Token / 字体 / 排布 / 草稿口径 / 入库四步），由 `tools/gen-component-doc.py` 从 `Document/_设计规范-前言.md` + `component_doc.py` 的 `render_rules()` 生成；同一个脚本用 `render_index()` 生成 `assets/components.json`，`--check` 同时判两份产物是否过期。

**首页搜索两源合一**：`DocSearchScreen` 的 `componentHits()` 直接查 `FathomCatalog.entries`（空白拆词 AND，中文名/英文名高权重），先摆本地组件、再合并 `/api/v1/documents/search` 的文档命中；组件命中排在前面，断网也能搜组件。侧边栏恢复「组件库」一项（`PICK_LIBRARY`），点开是组件页；搜索命中组件直接进 `DevSection.Component`，不经过任何文档。

**AI 侧组件工具面**：`GET /v1/components`（清单）、`/v1/components/search?q=&limit=`（按词检索，每条自带参数表/用法/注意）、`/v1/components/{name}`（英文名或中文名，未登记 404），实现 `guard/components.py`，MCP 名 `guard_components_list/search/get`；只读、每次按文件读索引（改登记表重新生成即生效，不缓存）。

**Why:** 组件页（真样品 + 参数 + 用法）本来就比 md 全，md 是同一份登记表的第二份抄本，还会漂移；用户要的是「一处搜到全部」，不是「搜到文档再跳组件」。

**How to apply:** 改组件只改 `FathomCatalog.kt` 再跑 `python3 tools/gen-component-doc.py`（有 `--check` 闸门），不要新建第二份组件文档；文档只写规则类内容（设计规范/开发规范/工程细则），组件口径一律归登记表。新增组件检索相关路由按 `cap()` 登记并同步 `toolplane/openapi.yaml`，改完重启守护。

<!-- claim: id=C-f1bccf kind=rule since=2026-11-16 links=- -->
## 2026-11-16 侧边栏与方寸同步
**AI资产侧边栏直接沿用方寸 App 的 `FathomDrawer` 口径（2026-11-16 用户定）**：宽度只用 `FathomDrawerWidth.of(屏宽)`（手机 34%、平板固定 320dp），最下方整条脚栏（含上下内边距）都是「设置」的触发区，用 `onFooterClick` 承接；footer 里只摆 38dp 容器 + 18dp 图标，不要再把图标单独包一层 clickable。组件库样品表已补 `FathomDrawer` / `FathomDrawerItem`，可直接指按验证。

**Why:** 用户看到AI资产 App 的脚栏只有齿轮图标能点，要求与方寸现状一致；同一个共享组件在两处两种手感，等于没同步。

**How to apply:** 新增侧边栏一律复用 `FathomDrawer`，宽度不许自己写比例；脚栏跳转传 `onFooterClick`，图标不自己加点击态。改样式先看组件页样品，再同步所有调用方。

**检索口子归一到 search.all（2026-11-16 下半天）**：`GET /v1/docs/search`（MCP `guard_docs_search`）与 `GET /v1/components/search`（MCP `guard_components_search`）已删除，上文提到「只调 docs.search」的说法作废。原因：两者与统一检索的 doc/component 源同一实现（都调 `documents.search()` / `components.search()`），AI 侧今天 0 次调用，而且描述互相打架（docs 说「检索内容一律先用我」，search.all 说「先调我」）。现在按词找内容一律 `guard_search_all`，要某源就用 `source=doc|component`；`docs.get` / `components.get` 仍是取全文的第二步。工具数 46→44，检索类工具只剩 search_all / memory_search / search_web / search_fetch / search_status。**How to apply:** 别再新增「只查某一源」的 MCP 检索工具，搜就是 search_all 加 source。

**更名（2026-11-18 用户定）**：App 名由「开发文档」改为「AI资产」（中间一版叫过 AI资产落地，同日收敛）——`android:label` 两处、守护构建项目名（`component-library` 键不变）同步改，包名 `com.lbzz.componentlibrary`、工程路径与接口都不动；桌面看到的新名字要重装 APK 才更新。

<!-- claim: id=C-80087f kind=judgment since=2026-11-18 links=C-3605db,C-23b634 -->
## 2026-11-18 记忆板块（只读）
**App 新增「记忆」板块（2026-11-18 用户定）**：侧边栏「功能模块」之后、「字体」之前加固定项「记忆」，列表按 type 分组（feedback 纪律与反馈 → project 项目 → reference 参考口径 → user 用户偏好 → note 笔记与流水），不摆 README.md 与 archive/；点一条进整篇，页头补一行「类型 · 作用域 · 更新时间」。只读，不做编辑、不放第二个搜索框。数据走管理面 `GET /api/v1/memory?kind=index|doc&file=`（与工具面 `/v1/memory` 同一实现，走设备白名单）；写入/查重/校验仍只在工具面。首页搜索命中记忆改为进整篇并停在命中段（顶栏「全文」摊开），为此 `/v1/search/all` 的记忆命中带 `file` 字段。

**Why:** 记忆此前只在搜索命中时露一段，没有地方通读；用户要的是能把全部条目翻一遍。

**How to apply:** 记忆页复用 `MdDocScreen`（`loader` 换取数、`meta` 补元信息），不要另造渲染；新增记忆入口只在侧边栏这一处，列表过滤口径与检索一致（不列 README 与 archive/）。

**大分类（2026-11-18 用户要）**：列表分组不用 `type`（feedback/project…），改用 README.md 的六个 `##`（用户与协作方式／执行纪律／工程项目／投资决策／备考／登记流水）；服务端 index 由 `_readme_sections()` 解析登记簿，每条 `docs[]` 带 `group`、顶层 `groups` 给顺序，App 原样分组，未登记归「未归类」。`type` 退成次行小标签。**How to apply:** 大分类只在 README.md 里改（挪一条 ＝ 改登记簿那一行），不要在 App 或 memory.py 里另立分类表。

**分类导航（2026-11-18 用户要）**：记忆列表右上角加导航，条目就是六个大分类（名字 + 篇数）；手机点右上角列表图标出右侧抽屉，平板常驻右栏，与文档页目录同一套 `FathomDrawer` / `FathomSideNav`。点一下按表头下标 `animateScrollToItem` 滚到那一组。**How to apply:** 导航天生跟着 README 分组走，不另写分类；要新增页内导航就复用这套面板，别再引第三方目录组件。

**记忆检索改口语口径（2026-11-18）**：记忆板块的搜索跟着守护侧一起放宽——中文长词不再要求整词字面出现，按二元组覆盖六成即算命中，问句里的填充字（的了吗呢怎么在哪）先剔掉；每条记忆可带 `aliases`（口语别称、项目代号、股票简称，最多 12 条），权重压在正式名之下、摘要之上。App 侧无需改动，命中仍走首页搜索进整篇并定位命中段。**Why:** 用户不会按记忆标题的原话提问，「跑飞了怎么办」「音乐播放页」这类问法此前一条都搜不到，最该回的那条以关联度 0 被丢掉。**How to apply:** 记忆检索口径只剩守护侧一处（`search_all._mentions` 通吃闸门、命中段挑选与关联度打分），App 不复制一份；要调权重或闸门改守护并重跑 `tests/test_search_all.py`。
