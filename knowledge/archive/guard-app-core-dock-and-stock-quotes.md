---
name: guard-app-core-dock-and-stock-quotes（已退役）
description: 守护 APP 首页核心功能坞与行情口径——清单字段驱动分排、扩展收成一格点击直进扩展管理页、模型与余额合并组卡、股票与接口文档收进坞、个股清
aliases: 首页核心坞, 功能坞, 行情, 自选股, 个股清单
type: project
scope: global
status: archived
created: 2026-11-20
updated: 2026-11-20
---

> 2026-11-20 退役：这类开发经验属「代码里随时能查到」的实现细节，不进现行记忆；原文留档仅供取证，不作现行口径。



<!-- claim: id=C-b79091 kind=rule since=2026-11-13 links=- -->
### 核心功能坞按清单字段分排，App 不写死条目
**核心功能坞按清单字段分排，App 不写死条目**：工具清单（`guard/tool_manifest.py`，服务端口径 `/api/v1/tools`）里带 `core=true` 的条目进首页顶部核心坞，`dockRow` 字段决定第几排，缺省第一排。**2026-11-13 用户定：坞里一排四格——文件/定时任务/接口文档/股票**（接口文档、股票由原来的独立卡收编成两个图标格，只有图标＋名称，不再显示现价与热度数字）。模型 2026-11-09 用户定**退坞**（只留 `homeStrip` 长条当宫格排除位），与「余额」**合并成一张组卡 `model_balance_group`** 放第二栏（组内模型在上、余额在下）：卡面 bg_card、左右与上下边距全收在组上，model_entry／balance_card 去掉自带底与横边距、内部排布一律不动；排序单元是这张组卡——homeDefaultOrder 里只有 model_balance_group，两块各自的 id 保留（findViewById 找得到嵌套里的视图）。**改 tool_manifest 后守护进程不会热加载，要 `launchctl kickstart -k gui/$(id -u)/com.guard.daemon` 重启守护；App 侧旧清单要重装/强杀重启才会重画坞。**App 侧按 `dockRow` 分组渲染，每排一条横向 LinearLayout、排内条目等权重；**排本身按行号升序排**（`toSortedMap`），不随清单条目先后漂移。清单里已无 `homeCard`/`box` 条目，`homeCard` 整套机制（行情卡、接口文档卡、`homeDefaultOrder` 里的 quotes_card/api_card 槽）在 App 端一并删除。

<!-- claim: id=C-c3d5d6 kind=judgment since=2026-11-13 links=- -->
### 接口文档与股票两张独立卡已退役（2026-11-13 用户定：「把这两个独立卡片直接输出到工具坞里面的两个图标」）
**接口文档与股票两张独立卡已退役（2026-11-13 用户定：「把这两个独立卡片直接输出到工具坞里面的两个图标」）**：此前接口文档是 `box='api_top'` 卡（一排概况「沸点 N · 过热 M · 共 K 个接口」，数据源 `GET /api/v1/api/top?limit=1`），股票是 `box='quotes'` 行情卡（左上角刷新钮 `?refresh=1` 绕 5 秒缓存、逐条列前 3 只自选股现价涨跌、每分钟轮询、收盘停摆）。现在两条都改标 `core=true`、`client` 不变（`api_docs`／`stocks`），App 端 XML 卡位、`QuoteCard`/`ApiTopCard` 渲染、`loadQuotes`/行情轮询、`loadApiTop` 全部删除；点坞里图标仍走 `openTool(entry)` 进「接口文档」页与「股票」页，现价与热度改在这些页里看。守护侧 `/api/v1/api/top` 与 `/api/v1/stocks/quotes` 接口保留（AI 侧与页面仍可用），只是首页不再取。用户为这张 api 卡连退过四版（六行太大、插进别栏、占比条多余、占整行不合格），最后干脆收成坞里一格。

<!-- claim: id=C-7ebf22 kind=rule since=2026-11-09 links=- -->
### 首页三栏落位（2026-11-09 定，2026-11-13 随两卡退役更新）
**首页三栏落位（2026-11-09 定，2026-11-13 随两卡退役更新）**：卡进栏内各占 1/3 屏宽——第一栏 Mac 指标＋核心坞；第二栏 模型＋余额组卡、设备、**「扩展」入口卡**；第三栏 **服务整体＝一张卡**（守护行 daemon_slot 搬进 service_list 共用 bg_card，行卡去自带底、1dp 分隔线；隧道也走 service_card 行，原独立入口卡退役）。排序时服务这张卡整体动（shaker 一直是 service_list）。**坑：/status 刷新清理 list 时不能 removeAllViews，daemon_slot 会被一并清掉——只摘 id≠daemon_slot 的子项。** 三栏下方是工具宫格（平板最多三列，h5 插件不占格，「扩展」由入口卡承载）。**手机首页＝三栏按列合并成一列**（col1→col2→col3→工具区），XML 先后必须等于这个合并结果；改分组顺序必须同步改 XML 顺序。

<!-- claim: id=C-bb25e1 kind=fact since=2026-11-09 links=- -->
### TTS 与股票 2026-11-09 从扩展工具（h5 插件）移出
**TTS 与股票 2026-11-09 从扩展工具（h5 插件）移出**：算法都在守护侧跑，手机端不下载算法资源，改成清单里的 `client` 原生入口（TTS→`script_audio`、股票→`stocks`），`h5` 字段已删；`h5/tts`、`h5/stocks` 目录已删。TTS 入口 2026-11-12 再从 App 整体摘掉，改成 AI 侧接口（`POST /v1/tts/synthesize`、`GET /v1/tts/job`、`POST /v1/tts/analyze`）。`h5_assets.plugin_names()` 排除 `core=true` 条目，扩展工具列表只剩资源型插件。

<!-- claim: id=C-1ae342 kind=judgment since=2026-11-09 links=- -->
### 自选股清单跟着工具清单走
**自选股清单跟着工具清单走**：`group=stocks` 的条目带 `symbol`（6 位代码）与 `reportKind`，新增个股只加登记数据，App 与服务端都不用改；个股条目没有 client/h5/endpoint，点单行由 `openTool` 单独分流到该股综合分析页。

<!-- claim: id=C-ace655 kind=rule since=2026-11-13 links=- -->
### 行情源是独立的批量接口，不复用个股分析链路
**行情源是独立的批量接口，不复用个股分析链路**：`GET /api/v1/stocks/quotes`（`guard/stock_quote.py`）走腾讯批量接口 `qt.gtimg.cn/q=sh600346,sz002714,...` 一条请求拿全部标的，实测 0.15 秒返回；东财单只接口只做兜底。服务端带 5 秒缓存与 1 秒最小外呼间隔，`quotes(force=True)`／`?refresh=1` 只绕开**读旧值**、不省外呼，实拿结果照样回写缓存（`tests/test_stock_quotes.py` 钉住这三条）。**不用 `scripts/market/quote.py`**：那条链路一次一个标的、带估值与日K、脚本内还有 1.2 秒最小间隔。返回字段：price 现价 / preClose 昨收 / change 涨跌额 / pct 涨跌幅% / time 行情时点 / channel 渠道；交易时段按 Asia/Shanghai 判定（trading/pre_open/post_close_pending/closed）。

**Why:** 用户明确要求「TTS 和股票不放在扩展工具里」——扩展工具是「要往手机下载算法资源」的功能清单。2026-11-13 又要求把股票与接口文档两张卡收进工具坞：首页卡片越叠越多（Mac、坞、行情、模型+余额、设备、扩展、接口文档、服务），两张只读概况卡各占一整张卡面，价值不如坞里一格；用户原话是「就是把工具的这两个卡片 独立的卡片 直接输出到工具坞里面的两个图标」。行情接口与热度接口仍保留，是因为 AI 侧和详情页还要用，退役的只是首页卡片。

**How to apply:** 再改核心坞布局，加条目只加清单数据（core/dockRow/client），App 零改动；坞里格子只承载「图标＋名称」，要展示实时数据就放进对应工具页，别往坞格里塞内容。新增批量/行情类接口按实测耗时选上游，别把单标的深度链路套上来。新增接口的四处自述（`control.py` HELP routes、`_API_MODULES` 组、`dict.paths` 词典、`openapi.yaml`）与 `tests/test_control.py` 的路由数断言必须同批补；清单结构变更要在 `tests/test_tool_manifest.py` 补断言防漂移。守护改码后需 launchd 重启（`launchctl kickstart -k gui/$(id -u)/com.guard.daemon`）才生效。

<!-- claim: id=C-2fe72b kind=judgment since=2026-11-16 links=- -->
### 2026-11-16 用户定：扩展并入工具坞
**2026-11-16 用户定：扩展并入工具坞**：首页「扩展」入口卡（`h5_tools_entry` 槽位）退役，清单里 `h5` 非空的工具直接进坞——核心条目下方加一条分隔线与「扩展 / 管理」行，扩展工具同样四格一行、点击直开 `h5:<name>`；「管理」进原扩展页做下载/更新/移除。默认卡片顺序删掉该槽位，`loadHomeOrder` 会自动丢弃旧偏好里的未知 id，不需迁移。页面末尾的常用工具宫格标题随之从「扩展」改成「常用工具」，避免同名。

**Why:** 一个坞管所有入口，首页少一张卡；下载/更新这类低频管理动作不该占首页位置。

**How to apply:** 新工具要进坞就给它写 `h5`（扩展）或 `core=true`+`dockRow`（核心）；别再加独立入口卡。

<!-- claim: id=C-ce3016 kind=judgment since=2026-11-16 links=- -->
### 2026-11-16 改口（推翻同日的「扩展直接进坞」）
**2026-11-16 改口（推翻同日的「扩展直接进坞」）**：扩展工具不铺在工具坞里——坞里只在核心条目最后一排留一格「扩展」，点它才在坞内展开全部扩展（四格一行，点击直开 `h5:<name>`），展开后右上角「管理」进扩展页做下载/更新/移除。默认收起，坞里永远不出现扩展工具本身。

**Why:** 用户原话「将扩展这个图标落档在工具坞里，里面的工具不要弄出来了，点击扩展再展示里面的扩展」——坞是入口面，不是扩展清单。

**How to apply:** 改坞布局时别再把 `h5` 条目当核心格平铺；扩展格是坞里一格，展开态只放在本页内存里，不写入偏好。

<!-- claim: id=C-5b779e kind=judgment since=2026-11-16 links=- -->
### 2026-11-16 最终口径（推翻同日「点扩展在坞内展开」）
**2026-11-16 最终口径（推翻同日「点扩展在坞内展开」）**：坞里只留一格「扩展」，点击**直接进扩展管理页**（`nav.push(Route("extensions", "扩展"))`），不在坞内展开扩展工具列表；扩展页是唯一看列表/下载/更新/移除的地方。

**Why:** 用户原话「扩展点击之后直接进入扩展管理 不需要在下面展开」——坞是入口面，展开态多此一举。

**How to apply:** `CoreDockCard` 只接 `onOpen` 与 `onManageExtensions` 两个回调，`onOpenH5` 与展开态已删除；别再加回来。
