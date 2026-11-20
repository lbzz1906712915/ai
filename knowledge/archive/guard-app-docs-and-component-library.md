---
name: guard-app-docs-and-component-library（已退役）
description: 公共组件模块归属组件库 App：Gradle 路径改为 :gallery:components，方寸与浏览器只消费
aliases: 组件库归属, gallery, 公共组件, 组件模块
type: project
scope: global
status: archived
created: 2026-11-20
updated: 2026-11-20
---

> 2026-11-20 退役：这类开发经验属「代码里随时能查到」的实现细节，不进现行记忆；原文留档仅供取证，不作现行口径。



<!-- claim: id=C-addeb0 kind=judgment since=2026-11-13 links=- -->
### 文档板块由文件驱动（2026-11-13 用户定）
**文档板块由文件驱动（2026-11-13 用户定）**：App 的「文档」页除固定的「接口」板块外，其余板块全部来自 `~/AI/assets/Document/` 下的 `.md`——文件名即板块 id、正文首行 `# 标题` 作板块标题（没有就用文件名）、`_` 开头的文件是草稿不显示；守护只提供只读 `GET /api/v1/documents` 与 `/api/v1/documents/{id}`（带路径穿越拦截与 512KB 上限）。用户原话是「不要每次一动就去改 APP 的代码要重装」，所以加内容只加文件，不为内容发版。

<!-- claim: id=C-224a41 kind=judgment since=2026-11-13 links=- -->
### 组件库的分层（2026-11-13 用户拍板）
**组件库的分层（2026-11-13 用户拍板）**：可执行代码是唯一真相，留在 App 工程内的 Android library 模块（`Project/fangcun/android/components/`，壳依赖它，改组件只重编这一块）；`组件库.md` 只放「怎么用」，且是生成的：`tools/gen-component-doc.py` 从 `GuardCatalog.kt` + 组件 KDoc 生成，人写的前言在 `Document/_组件库-前言.md`（下划线开头不出现在文档页）。三条明确否决：不新开仓库、不抽 common/KMP 共享层、不把组件说明塞进数据库再走接口或 MCP。拆独立项目的门槛是「第二个 App 要复用 + 要独立版本号发布 + 单模块编译顶不住」三者齐备。

<!-- claim: id=C-2d97b2 kind=judgment since=2026-11-14 links=- -->
### 跨端复用的落点是守护契约，不是 Kotlin
**跨端复用的落点是守护契约，不是 Kotlin**：真正需要复用、又最容易被 AI 在各端写歪的是客户端状态机（流式事件归类、工具行合并、消息模型、板块目录索引），它们沉到守护侧、变成带 `contractVersion` 与递增 `seq` 的领域事件 SSE（断线按 `since=<seq>` 续），桌面/Web/CLI 接同一条流各自只画 UI。守护那半本来就端无关；App 那半（adb、安装、传感器、WebView 桥、通知）换端没有意义，不做共享。

**Why:** 用户目标写得很明确——「AI 开发可控、少返工、质量有底、以后多端复用」；这套壳的病根是没有边界（单文件上万行、状态散在字段里、字段名漂了编译不报错），AI 每次改只能往里插 if，质量下限靠运气。文档改文件驱动是为了加内容不重装；组件库是收窄 AI 自由度的闸门，靠的是源码模块与机械检查，而不是写得再好的规范文档。

**How to apply:** 要往 App 加说明性内容，先看能不能只丢一个 md 进 `Document/`；要加可执行复用件，先在 components 模块建组件并登记索引，别复制进 Document、也别为它开新仓库或抽 KMP。判断一段逻辑由谁算：需要多端一致、或最容易写着跑偏的（事件归类、列表合并、目录索引）放守护并进契约；需要设备能力的留端上。组件库文档与 token 要等色阶、字阶、间距、圆角、动效时长定稿后再写，避免文档先漂。

<!-- claim: id=C-e15c2c kind=rule since=2026-11-14 links=- -->
### 组件入库四步，约束力来自机械闸门（2026-11-14 定）
**组件入库四步，约束力来自机械闸门（2026-11-14 定）**：新组件入库要四样齐——①实现（在 components 模块写公开 Composable）、②登记（`GuardCatalog.kt` 加一条）、③画廊样品（`ComponentGallery` 摆一个能点的样品）、④页面收敛（删掉各页面私有实现，改成调用组件）。只登记不摆样品、或页面里还留只做转发的旧包装（如 `GuardSwitch` 转 `GuardToggleSwitch`），都算没入库。约束力不靠文档而靠检查：`components/README.md` 列三条硬规则，`tools/check-design-rules.py` 挂在 `preBuild`，公开 Composable 未登记或裸字面量不过就不出包。反向也要清：登记在册但生产代码零调用、只在画廊里活着的组件是库内垃圾，要么接入页面要么删掉。

**Why:** 规范写得再好模型也会挑着执行，只有 preBuild 拦得住；「组件改了但页面还用旧私有实现」「登记了但没人调用」是最常见的两种假入库，所以四步清单里收敛和反向清理缺一不可。

**How to apply:** 加/改组件先过四步清单再跑 check-design-rules；发现同一能力被手写多份（分隔线、只读标签、开关、行容器）先收进 components 再删私有实现，不要留在页面里各写一份。
**文档页是文档站工作区，不走 H5（2026-11-15 用户拍板并已落地）**：顶栏右上角下拉切大类——「接口文档」在 App 内固定第一项，其余大类全部由 `Document/` 下的 md 文件决定（丢文件即多一个大类）；平板左栏固定 260dp 导航、右栏正文限宽 880dp，手机导航收在上方可折叠的「目录」里、正文整宽，按 `GuardBreakpoint.tablet` 判。左栏内容随大类换：接口文档是「模块 → 接口」两级树（点模块看概览、点接口看详情：方法徽章、热度、累计/近 7 天/最近一次、最近调用、就地复制 `METHOD path`）；md 大类是标题树，点标题滚到那一段；「组件库」大类额外给一项「组件预览」，直接挂真组件画廊 `ComponentGallery`。

**Why:** 预览必须是真组件才算数，H5 只能拿 HTML 复刻一份，两份实现必然漂；md 渲染、代码块、表格横滑、主题字体原生已有，换 H5 等于再维护一套容器与桥接。文件驱动那条约束（加内容不改 App、不发版）也只能靠原生直读文件保住。

**How to apply:** 加文档仍然只丢 md 进 `Document/`，不要为内容改 App；要在文档里放组件预览就挂真组件（`ComponentGallery`），不许在 md 里贴截图或另写 HTML。改文档页时守住三段：大类下拉管选择、左栏只放导航、右栏只放正文，手机与平板共用同一份内容组合。

<!-- claim: id=C-be79ae kind=judgment since=2026-11-15 links=- -->
### 接口文档的书写顺序（2026-11-15 用户定，已落地）
**接口文档的书写顺序（2026-11-15 用户定，已落地）**：每条接口详情固定六段——① 调用地址 ② 入参格式 ③ 出参格式 ④ 调用示例 ⑤ 接口基本说明 ⑥ 调用情况；调用频率档位（沸点/过热/微热…）放标题行右侧，不在正文里再报一次；地址行只保留路径与行尾一个小号「复制」，不要压在地址下面的大色块按钮。入参出参示例由守护 `guard/api_spec.py` 解析 `openapi.yaml` 与 `toolplane/openapi.yaml` 取得，再由 `guard/api_doc_md.py` 渲染成静态 md（下段）；规格没登记字段的接口如实写"未登记，以实际返回为准"，不编字段。

**Why:** 用户的原话是"接口文档书写需要遵循规范"，并直接否掉了地址下面那块看不懂的大圆角按钮——文档的读者是照着写调用的人，顺序错了（先看调用量后看怎么调）就要来回翻。字段类型、必填、默认值这类机械信息只有规格里有，端上另抄一份必然漂，所以真相源放守护、App 只渲染。

**How to apply:** 新加或修改接口时先更新对应的 openapi.yaml，接口文档页会自动带上入参/出参/示例；改文档页详情时守住六段顺序与"频率跟标题走"，不要恢复大按钮式复制。

<!-- claim: id=C-fd6319 kind=rule since=2026-11-15 links=- -->
### 接口文档正文也是静态文件，所有大类共用 DocArticle（2026-11-15 用户定并已落地）
**接口文档正文也是静态文件，所有大类共用 DocArticle（2026-11-15 用户定并已落地）**：接口正文不再由端上拼字段表——守护 `guard/api_doc_md.py` 把每条接口渲染进 `~/AI/assets/api-docs/<模块>.md`（一条接口一个 `<!-- route: METHOD path -->` 块，前五段写在文件里），App 通过 `GET /api/v1/api-docs/md` 取（无参=模块清单、`module=`=整篇、`method=`+`path=`=单条）。端上 `ApiSpec`/`parseSpec`/`ApiParam`/`ApiField` 已删，`spec` 仍随 `/api/v1/api-docs` 下发但 App 不解析。渲染统一走 components 模块的 `DocArticle`（`MarkdownView` 同期从 app 模块迁入 components，登记进 `GuardCatalog`）：参数是 `markdown` + 可选标题行插槽 `header` + 文末数据块 `blocks`（`DocBlock.Keys/Table/Code`），接口页用它渲染正文，标题行摆方法徽章、路径、右侧调用频率与小号「复制」，第六段「调用情况」作为 `DocBlock.Keys` 拼在文末。

**Why:** 「改点内容就重装 App」是用户反复划的线，接口文档原先靠端上解析 `spec` 拼卡片，改一段字段说明照样要发版；热度、累计次数却每次调用都变，写进静态文件等于每秒改磁盘、diff 全是噪音。所以正文与数据分开：正文进文件、会变的数据走接口数据块，同一个 `DocArticle` 保证两半观感一致，不在页面里另拼一套卡片。

**How to apply:** 要改接口文档内容，先改 openapi.yaml 或直接改 `assets/api-docs/` 那份 md，不要动 App；要让接口正文出现在文档页，必须保证接口在 `_API_MODULES` 里归了类（漏归类会落进「其他」，测试会比对覆盖率）。新增会随调用变化的展示内容一律用 `DocBlock`，不许塞进静态 md；页面里不要再出现第二个接口详情渲染或私有 md 容器。

<!-- claim: id=C-6a6eb3 kind=judgment since=2026-11-15 links=- -->
### 接口文档搬出 Document、组件库文档改生成（2026-11-15 用户定并已落地）
**接口文档搬出 Document、组件库文档改生成（2026-11-15 用户定并已落地）**：`Document/` 只当规范类静态资源（丢 md 即板块），接口文档是从 OpenAPI 生成的产物，落 `~/AI/assets/api-docs/`（守护 `config.API_DOC_ROOT`，`api_doc_md.py` 只写这一个目录），不再和规范混在一个文件夹。组件库文档不再手写：`GuardCatalog.kt` 是唯一真相（闸门也读它），`tools/gen-component-doc.py` 生成 `Document/组件库.md`（token 表 + 每组件一节：用途/参数/源码行号/签名/实际取值），`--check` 可判文档是否过期；组件说明的正文写进登记表或源码 KDoc，不手改 md。AI 取一个组件用 `tools/component-lookup.py <关键词>` 或 `--name GuardCard`，一次只拿命中的那一个，不整篇读文档。

**Why:** 接口文档会随规格变、由守护生成，混进"规范"目录后同一个文件夹既指规范又指生成物，人分不清哪份能手改；组件库文档手写必然和登记表漂（当时文档列 10 个组件、登记表已有 23 个），漂了以后 AI 按文档选组件就会用到不存在的东西。

**How to apply:** 往 App 加规范类说明仍只丢 md 进 `Document/`；改接口文档改 openapi 或 `assets/api-docs/` 下的 md，别往 `Document/` 里塞；改组件说明改 `GuardCatalog.kt` 的 purpose/params 或组件 KDoc，再跑 `gen-component-doc.py`，不要手改 `组件库.md`。

<!-- claim: id=C-1c7e5d kind=judgment since=2026-11-15 links=- -->
### 组件库独立成单独 App（2026-11-15 用户定，已落地）
**组件库独立成单独 App（2026-11-15 用户定，已落地）**：可执行组件仍只有 `:components` 一份，另建 `:gallery` 模块打成独立安装的 App（包名 `com.lbzz.componentlibrary`，守护构建项目名 `component-library`），同仓库不同模块，不是新开仓库；主 App 里的「组件预览」入口已删。定位是"开发规范与组件的唯一出处"，对 AI 以检索接口提供内容，App 只承担人看的可视化审查。组件页固定四段：样品直接摆真组件（不加外层卡片、不写序号、不写"展示"二字）、调用方法（折叠）、注意事项（折叠）、说明（默认展开）；折叠栏标题只写段名，不出现"给 AI 看 / 调用示例与参数"这类解释。组件实现统一加 `Fathom` 前缀，名字本身用本名（Button、IconButton），不加 Card 后缀；业务壳层（GuardApi、GuardSettings、GuardNav）不跟着改名。

**Why:** 用户要的是"规范与组件只有一处真相，AI 走接口、人走 App 审查"，独立 App 才能单独装机审查，不必把审查界面塞进主 App；命名去掉 Pill/Card 是因为按钮已有胶囊、圆角、正圆三种形态，再叫 PillButton 自相矛盾。

**How to apply:** 加组件仍只动 `:components` 并登记，审查走 gallery App；改组件页守住四段顺序与折叠默认值，标题里不解释给谁看。新组件命名先按本名，统一 Fathom 前缀，不要起形态名或 Card 后缀。

<!-- claim: id=C-c116be kind=rule since=2026-11-16 links=- -->
### 内容库对 AI 的读取入口（2026-11-16 用户要求「我的所有内容 AI 都需要读到」）
**内容库对 AI 的读取入口（2026-11-16 用户要求「我的所有内容 AI 都需要读到」）**：工具面新增三条只读路由——`GET /v1/docs` 一次给全 `Document/` 板块清单与 api-docs 模块名（MCP `guard_docs_list`）、`GET /v1/docs/{id}` 取文档原文（`guard_docs_get`）、`GET /v1/api-doc/{module}` 取某模块整篇接口文档（`guard_api_doc_get`，与 App 接口文档页同一份 md）。此前 AI 只有文件系统或管理面 `/api/v1/...` 两条路，接 MCP 却无工具，只能猜路径。新增工具面路由必须同批改四处：`guard/tools.py`（GET 分发 + `capabilities()` + `tool_help()` 自述）、`guard/control.py` 的 `_API_MODULES` 归类（否则落进「其他」）、`toolplane/openapi.yaml`（每操作一个 operationId）、再跑 `scripts/golden.py record`（不录 `test_golden` 必红），最后 `launchctl kickstart -k` 重启守护。MCP 侧工具名要等 OpenCode 宿主重连才刷新，HTTP 路由即刻可用。

**Why:** 记忆与技能早有 MCP 读写口，文档/接口文档却没有，等于「AI 只能读到一半内容」；用户明确要求所有内容都可被 AI 读到，所以把内容根也纳入工具面，而不是靠 AI 自己摸文件路径。

**How to apply:** 需要读用户写的内容（开发规范、组件库、接口文档）时，先 `guard_docs_list` 看有哪些，再按 id 取原文；给内容库加新能力就照上面四处同批改，别只加 HTTP 路由——那样 App 能用、AI 看不到。

<!-- claim: id=C-2f5ed9 kind=rule since=2026-11-16 links=C-f4ddc2 -->
### 纠偏：组件库 md 已删除，规则段落改落《设计规范》（2026-11-16 用户拍板，覆盖上面「组件库文档改生成」一段）
**纠偏：组件库 md 已删除，规则段落改落《设计规范》（2026-11-16 用户拍板，覆盖上面「组件库文档改生成」一段）**：`Document/组件库.md` 已物理删除——组件页（真样品 + 参数 + 用法）本来就比 md 全，md 只是同一份登记表的第二份抄本。现在只有两处：`components/.../FathomCatalog.kt`（唯一真相）与生成索引 `assets/components.json`（AI 检索用，含 arguments/usage/tokens/notes）；规则段落（配色 / Token / 字体 / 排布 / 草稿口径 / 入库流程）拆成 `Document/设计规范.md`，人写前言改叫 `_设计规范-前言.md`。

**Why:** 用户原话「既然能够直接检索组件库 为什么要留着MD文件 属于是重复」；两处真相必然漂，AI 按文档选组件会用到不存在的东西。

**How to apply:** 改组件只改 `FathomCatalog.kt` 再跑 `python3 tools/gen-component-doc.py`（一次产出 `设计规范.md` + `components.json`，`--check` 判过期），不要新建第二份组件文档；组件检索对 AI 用 `guard_components_list/search/get`（`/v1/components*`，只读），对人用 App 组件页。已淘汰的「组件库.md」写法一律以代码为准。

<!-- claim: id=C-6a161a kind=judgment since=2026-11-18 links=- -->
### 公共组件模块归属组件库 App（2026-11-18 用户定，覆盖「组件留在 App 工程内」的旧说法）
**公共组件模块归属组件库 App（2026-11-18 用户定，覆盖「组件留在 App 工程内」的旧说法）**

<!-- claim: id=C-753c47 kind=rule since=2026-11-14 links=- -->
### 组件模块不再叫
组件模块不再叫 `:components`，Gradle 路径与物理位置统一为 `:gallery:components`（`Project/fangcun/android/gallery/components/`），由组件库 App（`:gallery`）拥有；方寸 `:app` 与 `:browser` 只写 `implementation(project(":gallery:components"))` 消费，方寸的定位是调试宿主，标准一律以组件库为准。

<!-- claim: id=C-aed2c8 kind=judgment since=2026-11-14 links=- -->
### 工具侧同步改
工具侧同步改：`tools/check-design-rules.py`、`tools/component_doc.py`、`FathomCatalog.SOURCE_ROOT`、`gallery/components/README.md` 全部指向 `gallery/components/...`；`python3 tools/gen-component-doc.py` 重新生成 `assets/Document/设计规范.md` 与 `assets/components.json` 后，三端构建通过。

**Why:** 用户明确「不希望公共模块放在方寸工程，一切参考以组件库为准」；旧结构组件模块挂在工程根，归属含糊。

**How to apply:** 加/改组件只动 `gallery/components/` 并跑生成器；新 App 消费统一写 `project(":gallery:components")`，不要重建模块或另抄一份；把组件搬回工程根、或让方寸自带组件副本都算违规。
