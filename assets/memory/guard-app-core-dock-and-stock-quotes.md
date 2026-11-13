---
name: guard-app-core-dock-and-stock-quotes
description: 守护 App 核心功能坞契约——dockRow 字段分排、坞内一排四格（文件/定时任务/接口文档/股票）、接口文档与股票两张独立卡已退役、平板三栏落位、股票行情批量接口 GET /api/v1/stocks/quotes 的口径
type: project
scope: global
created: 2026-11-09
updated: 2026-11-13
---

**核心功能坞按清单字段分排，App 不写死条目**：工具清单（`guard/tool_manifest.py`，服务端口径 `/api/v1/tools`）里带 `core=true` 的条目进首页顶部核心坞，`dockRow` 字段决定第几排，缺省第一排。**2026-11-13 用户定：坞里一排四格——文件/定时任务/接口文档/股票**（接口文档、股票由原来的独立卡收编成两个图标格，只有图标＋名称，不再显示现价与热度数字）。模型 2026-11-09 用户定**退坞**（只留 `homeStrip` 长条当宫格排除位），与「余额」**合并成一张组卡 `model_balance_group`** 放第二栏（组内模型在上、余额在下）：卡面 bg_card、左右与上下边距全收在组上，model_entry／balance_card 去掉自带底与横边距、内部排布一律不动；排序单元是这张组卡——homeDefaultOrder 里只有 model_balance_group，两块各自的 id 保留（findViewById 找得到嵌套里的视图）。**改 tool_manifest 后守护进程不会热加载，要 `launchctl kickstart -k gui/$(id -u)/com.guard.daemon` 重启守护；App 侧旧清单要重装/强杀重启才会重画坞。**App 侧按 `dockRow` 分组渲染，每排一条横向 LinearLayout、排内条目等权重；**排本身按行号升序排**（`toSortedMap`），不随清单条目先后漂移。清单里已无 `homeCard`/`box` 条目，`homeCard` 整套机制（行情卡、接口文档卡、`homeDefaultOrder` 里的 quotes_card/api_card 槽）在 App 端一并删除。

**接口文档与股票两张独立卡已退役（2026-11-13 用户定：「把这两个独立卡片直接输出到工具坞里面的两个图标」）**：此前接口文档是 `box='api_top'` 卡（一排概况「沸点 N · 过热 M · 共 K 个接口」，数据源 `GET /api/v1/api/top?limit=1`），股票是 `box='quotes'` 行情卡（左上角刷新钮 `?refresh=1` 绕 5 秒缓存、逐条列前 3 只自选股现价涨跌、每分钟轮询、收盘停摆）。现在两条都改标 `core=true`、`client` 不变（`api_docs`／`stocks`），App 端 XML 卡位、`QuoteCard`/`ApiTopCard` 渲染、`loadQuotes`/行情轮询、`loadApiTop` 全部删除；点坞里图标仍走 `openTool(entry)` 进「接口文档」页与「股票」页，现价与热度改在这些页里看。守护侧 `/api/v1/api/top` 与 `/api/v1/stocks/quotes` 接口保留（AI 侧与页面仍可用），只是首页不再取。用户为这张 api 卡连退过四版（六行太大、插进别栏、占比条多余、占整行不合格），最后干脆收成坞里一格。

**首页三栏落位（2026-11-09 定，2026-11-13 随两卡退役更新）**：卡进栏内各占 1/3 屏宽——第一栏 Mac 指标＋核心坞；第二栏 模型＋余额组卡、设备、**「扩展」入口卡**；第三栏 **服务整体＝一张卡**（守护行 daemon_slot 搬进 service_list 共用 bg_card，行卡去自带底、1dp 分隔线；隧道也走 service_card 行，原独立入口卡退役）。排序时服务这张卡整体动（shaker 一直是 service_list）。**坑：/status 刷新清理 list 时不能 removeAllViews，daemon_slot 会被一并清掉——只摘 id≠daemon_slot 的子项。** 三栏下方是工具宫格（平板最多三列，h5 插件不占格，「扩展」由入口卡承载）。**手机首页＝三栏按列合并成一列**（col1→col2→col3→工具区），XML 先后必须等于这个合并结果；改分组顺序必须同步改 XML 顺序。

**TTS 与股票 2026-11-09 从扩展工具（h5 插件）移出**：算法都在守护侧跑，手机端不下载算法资源，改成清单里的 `client` 原生入口（TTS→`script_audio`、股票→`stocks`），`h5` 字段已删；`h5/tts`、`h5/stocks` 目录已删。TTS 入口 2026-11-12 再从 App 整体摘掉，改成 AI 侧接口（`POST /v1/tts/synthesize`、`GET /v1/tts/job`、`POST /v1/tts/analyze`）。`h5_assets.plugin_names()` 排除 `core=true` 条目，扩展工具列表只剩资源型插件。

**自选股清单跟着工具清单走**：`group=stocks` 的条目带 `symbol`（6 位代码）与 `reportKind`，新增个股只加登记数据，App 与服务端都不用改；个股条目没有 client/h5/endpoint，点单行由 `openTool` 单独分流到该股综合分析页。

**行情源是独立的批量接口，不复用个股分析链路**：`GET /api/v1/stocks/quotes`（`guard/stock_quote.py`）走腾讯批量接口 `qt.gtimg.cn/q=sh600346,sz002714,...` 一条请求拿全部标的，实测 0.15 秒返回；东财单只接口只做兜底。服务端带 5 秒缓存与 1 秒最小外呼间隔，`quotes(force=True)`／`?refresh=1` 只绕开**读旧值**、不省外呼，实拿结果照样回写缓存（`tests/test_stock_quotes.py` 钉住这三条）。**不用 `scripts/market/quote.py`**：那条链路一次一个标的、带估值与日K、脚本内还有 1.2 秒最小间隔。返回字段：price 现价 / preClose 昨收 / change 涨跌额 / pct 涨跌幅% / time 行情时点 / channel 渠道；交易时段按 Asia/Shanghai 判定（trading/pre_open/post_close_pending/closed）。

**Why:** 用户明确要求「TTS 和股票不放在扩展工具里」——扩展工具是「要往手机下载算法资源」的功能清单。2026-11-13 又要求把股票与接口文档两张卡收进工具坞：首页卡片越叠越多（Mac、坞、行情、模型+余额、设备、扩展、接口文档、服务），两张只读概况卡各占一整张卡面，价值不如坞里一格；用户原话是「就是把工具的这两个卡片 独立的卡片 直接输出到工具坞里面的两个图标」。行情接口与热度接口仍保留，是因为 AI 侧和详情页还要用，退役的只是首页卡片。

**How to apply:** 再改核心坞布局，加条目只加清单数据（core/dockRow/client），App 零改动；坞里格子只承载「图标＋名称」，要展示实时数据就放进对应工具页，别往坞格里塞内容。新增批量/行情类接口按实测耗时选上游，别把单标的深度链路套上来。新增接口的四处自述（`control.py` HELP routes、`_API_MODULES` 组、`dict.paths` 词典、`openapi.yaml`）与 `tests/test_control.py` 的路由数断言必须同批补；清单结构变更要在 `tests/test_tool_manifest.py` 补断言防漂移。守护改码后需 launchd 重启（`launchctl kickstart -k gui/$(id -u)/com.guard.daemon`）才生效。
