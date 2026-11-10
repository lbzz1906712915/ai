---
name: guard-app-core-dock-and-stock-quotes
description: 守护 App 核心功能坞的分排与股票行情盒契约——dockRow 字段分排、TTS/股票从扩展移出改走原生页、行情卡左上角是刷新钮（?refresh=1 绕 5 秒缓存）、平板三栏落位、行情源走 GET /api/v1/stocks/quotes 的腾讯批量接口
type: project
scope: global
created: 2026-11-09
updated: 2026-11-09
---

**核心功能坞按清单字段分排，App 不写死条目**：工具清单（`guard/tool_manifest.py`，服务端口径 `/api/v1/tools`）里带 `core=true` 的条目进首页顶部核心坞，`dockRow` 字段决定第几排，缺省第一排。排在最前的排布口径（当日数改，以此为准）：接口文档与股票都是首页独立卡；模型 2026-11-09 用户定**退坞**，并与「余额」**合并成一张组卡 `model_balance_group`** 放第二栏（组内模型在上、余额在下）：卡面 bg_card、左右与上下边距全收在组上，model_entry／balance_card 去掉自带底与横边距、内部排布一律不动；排序单元是这张组卡——homeDefaultOrder 里只有 model_balance_group，不再有 model_entry/balance_card 两个槽，拖动整组走；两块各自的 id 保留（paintModelEntry 与余额渲染继续 findViewById，找得到嵌套里的视图）。坞里只剩一排——文件/定时任务/TTS。**改 tool_manifest 后守护进程不会热加载，要 `launchctl kickstart -k gui/$(id -u)/com.guard.daemon` 重启守护，App 侧旧清单还要强杀重启才会重画坞。**App 侧按 `dockRow` 分组渲染，每排是一条横向 LinearLayout，排内条目等权重；**排本身按行号升序排**（`toSortedMap`），不随清单条目先后漂移——清单里第一排条目排在第二排之后时，按出现顺序分组会串排。

**接口文档是独立工具卡，与「扩展」无关（2026-11-09 用户定案，当天再收成一排）**：`box='api_top'` 那张卡自己一套设计——**进首页底部工具宫格占一列**（`attachApiTopCard(grid)` 用 `addFlowCard` 加入，平板三列形态下就是一列宽，不许占整行）。**卡面最终形态＝一排**（用户定：不再列近 7 天调用 Top3，`api_card_body`/`api_card_hint` 一起退役）：标题在左，右侧一行概况「沸点 N · 过热 M · 共 K 个接口」（沸点/过热的数字用与接口文档页同一套热度色），再右边箭头，点整卡走 `openTool(entry)` 进「接口文档」页。数据源 `GET /api/v1/api/top?limit=1`（同 `/api/v1/api-docs` 的 usage_for 聚合，`total`=两面已登记接口总数）。`heat.levels[]` 六档计数由守护按 **`api_usage.HEAT_LEVELS` 单一口径**算好下发（冰点<0.12≤过冷<0.30≤微冷<0.50≤微热<0.70≤过热<0.86≤沸点），**App 端不要再自己写一套阈值**——否则首页说"43 个沸点"、点进去数出别的数，就成了对不上的两套口径；清单里没有 `box='api_top'` 就不把这张卡加进宫格，宫格分区标题「扩展」只跟真正的工具卡走（`slot` 不把它算进去）。用户为这张卡连退过四版：六行＋尾提示判"太大、不合格"，扩展卡插进别的栏中间判"布局异常"，加占比条判"不需要"，占整行判"不符合平板布局"。**手机首页就是三栏按列合并成一列**，XML 先后必须等于合并结果；改分组顺序必须同步改 XML 顺序，两边不一致就是手机布局错乱。

**TTS 与股票 2026-11-09 从扩展工具（h5 插件）移出**：两者算法都在守护侧跑，手机端不需要下载算法资源，所以改成清单里的 `client` 原生入口（TTS→`script_audio`、股票→`stocks`），`h5` 字段已删。服务端 `h5_assets.plugin_names()` 排除 `core=true` 的条目，扩展工具列表只剩资源型插件（手指跟踪、视线焦点），对应 h5 目录 `h5/tts`、`h5/stocks` 已删除——原生页功能已覆盖这两个 h5 页面，不留重复实现。

**行情卡轮询（2026-11-09 用户定：每分钟刷一次，收盘就不刷）**：停在首页每 60 秒 `loadQuotes()`（走非强制路径，服务端 5 秒缓存自管）；**回包 session=closed 立刻停摆**，划去聊天页、被子页面盖住也停（定时器摘掉不空跑）；回首页、下拉刷新、点刷新钮都经 `startQuotesPoll` 重新计时（`quotesPollHandler`/`quotesTick`，MainActivity）。

**股票格是行情盒，不是图标格**：清单条目带 `box: 'quotes'` 的按行情盒渲染——**左上角不写「股票行情」标题，放「刷新」钮**（2026-11-09 用户定）：点一次走 `GET /api/v1/stocks/quotes?refresh=1` 绕开服务端 5 秒缓存实拿最新价，钮上文字跟着在跑的那次读取显示「刷新／刷新中…」（静态文案，不加动画），右上角状态位只放「时段 · HH:MM」——平板三栏下卡片只有屏宽 1/3，日期塞不下。下面逐条列自选股的名称、现价、当日涨跌幅（涨红跌绿），**默认只展示前 3 个**，超过就补一行「共 N 只，点开看全部」。点整盒进股票页，点单条直达该股综合分析页（个股条目只有 `reportKind`，没有 client/h5/endpoint，`openTool` 要单独分流）。自选股清单跟着工具清单走：`group=stocks` 的条目带 `symbol` 字段（6 位代码），新增个股只加登记数据，App 与服务端都不用改。

**首页两张卡与股票行情卡的共同纪律**：清单里没有对应 box 条目就整卡收掉、不留空壳；点整卡走 `openTool(entry)` 进该工具页面，点单行进更细的一层（行情单条→该股综合分析页）；App 不写死条目名，标题文字也取清单 `name`。

**平板首页三栏的落位（2026-11-09 用户定；当日同日两改）**：首页卡进栏内各占 1/3 屏宽——第一栏 Mac 指标＋核心坞＋股票行情卡，第二栏 余额＋设备＋「扩展」入口卡＋接口文档卡，第三栏 **服务整体＝一张卡（2026-11-09 用户定稿两改）**：守护行不再独立成卡，daemon_slot 搬进 service_list 里共用同一个 bg_card 卡面，行卡去自带底、行间 1dp 分隔线；隧道也走 service_card 行（tag 88FRP、详情=已用/总量 GB 来自 /api/v1/tunnel/overview、点开隧道页，原独立入口卡退役）。排序时这张卡整体动（shaker 一直是 service_list）。**坑：/status 刷新清理 list 时不能 removeAllViews，daemon_slot 在里面会被一并清掉，守护行就画到被摘的容器上消失了——只摘 id≠daemon_slot 的子项。**；三栏下方的工具宫格也按列铺（平板最多三列），接口文档卡进宫格占一格。**手机的首页顺序就是这三栏按列合并成一列**（col1→col2→col3→工具区），XML 先后必须等于这个合并结果，不能让某张卡插进别的列中间——2026-11-09 手机布局翻车正是扩展卡被插进了行情卡与余额卡之间；改分组顺序必须同步改 XML 顺序。

**行情源是独立的批量接口，不复用个股分析链路**：`GET /api/v1/stocks/quotes`（`guard/stock_quote.py`）走腾讯批量接口 `qt.gtimg.cn/q=sh600346,sz002714,...` 一条请求拿全部标的，实测 0.15 秒返回；东财单只接口只做兜底。服务端带 5 秒缓存与 1 秒最小外呼间隔，`quotes(force=True)`／`?refresh=1` 只绕开**读旧值**、不省外呼，实拿的结果照样回写缓存（`tests/test_stock_quotes.py` 钉住这三条口径）。**不用 `scripts/market/quote.py`**：那条链路一次一个标的、带估值与日K、脚本内还有 1.2 秒最小间隔，首页这种「三只股票秒级刷新」用不上。返回字段口径与 `/v1/market?kind=quote` 一致：price 现价 / preClose 昨收 / change 涨跌额 / pct 涨跌幅% / time 交易所行情时点 / channel 渠道；交易时段按 Asia/Shanghai 判定（trading/pre_open/post_close_pending/closed）。

**Why:** 用户明确要求「TTS 和股票不放在扩展工具里」——扩展工具是「要往手机下载算法资源」的功能清单，把算法在守护侧跑的 TTS/股票塞进去既误导又让用户白下载资源。行情另起接口是因为首页与个股分析两种场景的取数需求差别太大（一个要秒级三条、一个要单只深度），硬凑到一起只会让首页变慢。

**How to apply:** 再改核心坞布局，加条目只加清单数据（core/dockRow/box/client），App 零改动；再加快照/行情类盒子，新起一条批量接口并按实测耗时选上游，别把单标的深度链路套上来。新增接口的四处自述（`control.py` HELP routes、`_API_MODULES` 组、`dict.paths` 词典、`openapi.yaml`）与 `tests/test_control.py` 的路由数断言必须同批补；清单结构变更要在 `tests/test_tool_manifest.py` 补断言防漂移。守护改码后需 launchd 重启（`launchctl kickstart -k gui/$(id -u)/com.guard.daemon`）才生效。
