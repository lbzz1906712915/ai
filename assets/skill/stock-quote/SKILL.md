---
name: "stock-quote"
description: "A股与全球市场行情/公告统一抓取：实时值、涨跌幅、时间口径和权威来源；含 B 站财经视频内容提取。"
---

# stock-quote

统一给晨报和网页提供数字；AI 只负责解释，不负责猜数字。运行时必须调用 Guard 通用工具服务的 MCP 工具（`guard_market_query` / `guard_bili_extract`），不直接运行本目录脚本，也不 curl 直连 HTTP 路由（HTTP 仅供桥内部传输与本机运维）。工具面 API 契约以 `ai/Project/guard/toolplane/openapi.yaml` 为准，使用说明以同目录 `README.md` 为准。

## 决策辅助：persona 规则（最高权重）

本模块使命之一是量化用户操作。任何买卖/仓位/择时判断，按此顺序：① 实测行情数据（日K窗口按 P-09：10 年管估值参考、半年管操作决策）；② 比对 `ai/memory/persona/原则.md`（用户原则，最高权重，引用编号作答）；③ `persona/决策日志.md` 为用户操作流水，用于一致性核对；④ 外部方法论（烈火/小鈺/韭菜指数等）只作参考不作决定（P-01），与 persona 冲突时以 persona 为准。用户说「记一下」→ 按决策日志格式落原话，不代写。

## A股与公告

```text
guard_market_query {kind: "quote", symbol: "159559", analysis: true}
guard_market_query {kind: "quote", symbol: "600346", analysis: true}
guard_market_query {kind: "announcement", symbol: "600346", count: 5}
```

A股行情渠道：东方财富 push2，失败降级新浪/腾讯；日线用东方财富 push2his，失败降级新浪。公告使用巨潮资讯网法定披露平台。

注意：`summary` 的实时成交量/成交额是“今日开盘至抓取时刻累计”，盘中不能当全天数据；`daily.rows` 才是交易日全天数据。不带参数的默认响应只有 `realtime` 与 `summary`，要 `daily` 需显式给 `analysis=true`（或 `all=true`、`kline=N`），要分时给 `intraday=true`。所有结果带 `fetchedAt`、`scope` 和单位字段。

估值数据：`data.valuation` 返回 peDynamic/peLy/peTtm（倍）、pb、psTtm、totalShares/floatShares（股）、totalMarketCapYuan/floatMarketCapYuan（元）、bookValuePerShare，以及东财官方历史分位 peTtmPercentile5y/pbPercentile10y（越大越接近历史高位，直接用于"估值分位"判断）；关键字段同步进 `summary`。东财 push2 主渠道（已与 价格×总股本=总市值 交叉验证），被风控时降级腾讯（仅 peTtm/pb/市值，无分位）。注意估值分母来自最近报告期（财报口径），不是实时；`valuation.chan` 标注实际渠道。

## 全球指数

```text
guard_market_query {kind: "global"}
guard_market_query {kind: "global", symbols: "nasdaq,sp500,hang_seng,hang_seng_tech"}
guard_market_query {kind: "gold"}
guard_market_query {kind: "sox"}
```

已接入：

- 纳斯达克、标普500、恒生指数、恒生科技指数、恒生国企指数：东方财富全球指数公开行情接口
- 上海金 Au99.99（Au9999）：上海黄金交易所官方“延时行情”页面
- 美元指数：东方财富全球指数公开行情接口，标的 `100.UDI`
- 费城半导体指数：东方财富数据中心 `RPT_INDUSTRY_INDEX`，标识 `EMI00055562`，仅最近交易日收盘

`guard_market_query kind=global` 返回当前点位、涨跌幅、点数变化、抓取时间、行情数据时间、来源和口径；全球指数结果含 `isRealtime`、`timezone`、`dataAsOf`，比较时使用 `dataAsOf` 而不是仅看 `fetchedAt`。`kind=gold` 返回 Au9999 元/克价格，并用交易所官方当天与前一交易日数据计算涨跌幅；它是官方延时行情，不是实时行情，报告中必须明确写“上海金 Au9999”，不能冒充国际现货黄金。`kind=sox` 返回 SOX 最近交易日收盘，不能写成实时。

## 板块情绪面（韭菜指数数据层）

```text
guard_market_query {kind: "sentiment"}
guard_market_query {kind: "sentiment", guba: true}
guard_market_query {kind: "sentiment", guba: true, boards: "BK0433,BK0475"}
```

返回 `boards`（496 行业 + 504 概念：涨跌幅、成交额占比、主力/散户净流入强度）、`market`（涨跌家数、两市成交额、涨停跌停数）、`proxy`（各维滚动历史分位 0-100）；`guba=true` 附板块吧讨论原料（当日发帖/评论/浏览、负向标题占比）。检查顶层 `warnings`：`sentiment-history-building` 表示历史快照不足 5 个交易日、分位打分不可用——样本由工具服务进程内定时任务每个工作日 03:30 自动积累进 SQLite `guard/data/sentiment.db`（只存提炼字段，接口调用不写样本）；`guba-partial` 表示部分板块吧抓取失败。全量含 guba 约 30-60 秒。韭菜指数的指标口径与判读规则按 `ai/memory/leek-index-methodology.md` 对照使用。

## 买卖决策审计（kind=decision）

```text
guard_market_query {kind: "decision", symbol: "600519"}
guard_market_query {kind: "decision", symbol: "sh600519", kline: 750, guba: true}
```

把两套方法论一次跑完，输出"哪些规则被触发"的清单，不给买卖指令：`liehuo.checks`（对 symbol 的箱体审计：500 交易日箱体位置——≤35% 低买观察区、>70% 卖点区、宽度>60% 判箱体不成立；放量 2 倍+涨 5% 两条件齐备=出货警戒；量能历史分位）与 `leek.checks`（对全市场的韭菜指数口径：宽度极端、两市量能历史分位（沪+深指日 K 成交量合计、股数口径，东财资金流历史接口 2026-09 起只回 1 天，分位由指数日 K 现算）、板块讨论/回补/焦虑三维交叉），`stance` 给两套口径的共振标签（低位共振/高位共振/信号冲突/中性/区域存疑）。参数：`symbol` 必填、`kline` 60-750（默认 500）、`guba=true` 附板块吧原料（+30-60 秒）、`boards` 限定板块自查。每次约 10-20 秒，只读样本库。每个 check 的 `basis` 字段标注来源记忆文件；方法论口径与阈值边界按 `ai/memory/liehuo-yanjing-methodology.md` 与 `ai/memory/leek-index-methodology.md` 对照使用。

使用规则（决策辅助边界）：

- 这是"规则触发器"，不是买卖建议：回答时逐条转述触发情况，`stance` 只描述共振，不替用户下"买/卖"结论。
- 一切外部方法论（烈火、小鈺、韭菜指数等）只作参考不作决定，最终以 `ai/memory/persona/原则.md` 的用户本人原则为准；两者冲突时如实点名冲突，不替用户取舍。
- 用户问"要不要买/卖"时，除本接口外先读 `ai/memory/persona/`（原则、决策日志、模式），按全局规则点名"哪条与之一致、哪条冲突"；persona 无记录就直说。
- 检查顶层 `warnings`：`liehuo-kline-short`（样本不足 250 交易日，箱体结论降级）、`sentiment-history-building`（情绪分位不可用）、`sentiment-failed`（韭菜层缺位）。

## 石化链价差指数（kind=chain）

```text
guard_market_query {kind: "chain"}
guard_market_query {kind: "chain", window: 500, history: true}
```

PTA—聚酯链价差的确定性公式计算（纯 Python，零 LLM），脚本 `Project/guard/scripts/market/chain_spread.py`，数据源新浪财经期货（主连日 K + `nf_` 夜盘快照）。指标与公式（响应里每个指标都回传 `formula`/`unit`/`note`）：

- `polyester_filament_spread` 短纤加工价差 = 短纤主连 − 0.855 × PTA主连（元/吨）
- `bottle_chip_spread` 瓶片加工价差 = 瓶片主连 − 0.855 × PTA主连 − 0.335 × 乙二醇主连（元/吨）
- `pta_crude_ratio` PTA/原油比值 = PTA主连 ÷ (原油主连 × 7.33)（吨/桶，无量纲、不含汇率）
- `polyester_chain_spread` 聚酯链综合价差 = (短纤价差 + 瓶片价差) ÷ 2（元/吨）

每个指标含 `latest`（最新值、20/60 日变化、250 日分位、区间高低均值）、`index100`（近 250 日均值=100）、`rollSuspectDaysExcluded`；`inputs` 给各腿主连收盘与夜盘最新，`nightSessionEstimate` 给夜盘口径实时估算，`rollGuard` 给换月标记阈值与天数。参数 `window` 60-750（默认 250）、`history=true` 附最近 120 日序列。

口径硬规则：

1. 价差与分位只用主连日 K 收盘序列（同一口径、可回溯）；夜盘快照单列参考，不与历史序列混算。
2. 主连换月当天会跳变，跨品种价差会失真：单腿当日涨跌幅超 8% 的日期标记疑似换月，从分位/均值统计中剔除，数量在 `rollGuard.suspectDays` 披露——转述分位时必须带上这个口径。
3. 价差是期货口径（含期现基差），不等于现金加工利润；PX—石脑油环节国内无对应期货品种，未计算，PX/石脑油只能靠现货或研报口径另行查证。
4. 这是价差状态，不是买卖指令；与 A 股的映射只能当影子指标：恒力石化 600346（炼化+PTA+聚酯全链）、荣盛石化 002493（PX/浙石化）、桐昆 601233 与新凤鸣 603225（纯聚酯长丝）、恒逸 000703（杠杆高，仅情绪参考）。
5. `warnings` 出现 `LEG_UNAVAILABLE`（某腿日 K 抓取失败）或 `NIGHT_QUOTE_UNAVAILABLE`（夜盘快照不可用）时降级说明，不得用不完整数据冒充完整链。

## ETF 动向（国家队侧证，kind=etf）

```text
guard_market_query {kind: "etf"}
guard_market_query {kind: "etf", days: 40, symbols: "510300,510050"}
```

宽基篮子 12 只（沪深300/上证50/中证500/中证1000/科创50/创业板，symbols 可自定义）：东财 push2 最新披露总份额/市值 + push2his 主力资金日K（days 5-60，默认20）与成交额相对 20 日均值倍数，按指数篮聚合。净申购估算=份额变化×当日收盘，依赖本地 data/etf.db 份额日序列（定时任务每工作日 15:36 积累）；交易所份额为 T+1 披露，接入后的次个交易日收盘快照起才给日 Δ，冷启动返回 null 并带 etf-db-coldstart，不得当成"无申购"。

口径硬规则：主力净额是东财大单划分口径，**国家队若走一级市场申购（篮子股票）根本不会体现在主力净额里**——判"悄悄抄底"必须看份额 Δ，主力口径只作侧证；资金归属不可唯一判定；输出是日级状态描述非买卖指令。

## B 站财经视频内容提取

```text
guard_bili_extract {url: "BV18J8i6cEji"}
guard_bili_extract {url: "https://www.bilibili.com/video/BV18J8i6cEji"}
guard_bili_extract {url: "https://b23.tv/xxxxxxx"}
```

`url` 接受纯 BV 号、视频页 URL 或 b23.tv 短链（自动解析）。返回 `video`（标题/UP主/时长/播放/弹幕/评论等元数据）、`transcript`（拼接全文）、`segments`（带时间戳分段，from/to 为真实时间轴秒）、`transcriptSource.engine`（`cc`=官方字幕，`whisper.cpp`=本机语音转写）。

等待预期：有 CC 字幕秒级返回；无字幕时下载音频后 1.5 倍速变速转写，每 5 分钟视频约 0.5-1 分钟（`GUARD_BILI_ASR_SPEED` 可调 0.5-4.0）。长视频请给客户端 10 分钟以上超时，不要提前判定失败。

使用规则：

- 总结视频时必须通读 `transcript` 全文再提炼，不得只看开头；引用观点注明 UP 主与"个人观点"属性。
- 无字幕视频的转写来自 ASR，专有名词可能错听（例："老登股"被转成"老灯股"）；转写文本中可疑名词需结合上下文判断，涉及具体数字/个股的结论建议回看原视频核对后再引用。
- 视频观点是内容素材，不是行情数据：不得把视频里的数字当实时行情引用，两者口径不同。
- 检查响应顶层 `warnings`：出现 `bili-audio-partial` 说明音频疑似 60 秒试看片段、`transcriptSource.coverage` 记录实际覆盖比例，此时 transcript 不完整，不得当成全文总结；给守护配置 `GUARD_BILI_COOKIE`（SESSDATA，加在 launchd `com.guard.daemon` 的 EnvironmentVariables）后重试可取全量。
- 解读"土豆看财报"视频时，韭菜指数与红利画线法的指标含义、判读规则和口径边界按长期记忆 `ai/memory/leek-index-methodology.md` 与 `ai/memory/csi-dividend-channel-rule.md` 对照使用；其计算方法已按口播证据重建（数据源→六维 0-100 分→经验阈值，权重未公开），转述时注明"公式未公开，为证据链蒸馏"。
- 解读"烈火眼镜"（B站 mid 485083371，20 多年老股民）的视频时，箱体低买高卖、出货识别（放量大涨）、不割肉+分仓纪律等交易方法论的口径与边界按长期记忆 `ai/memory/liehuo-yanjing-methodology.md` 对照使用；其"大棋局"叙事属个人推断，转述必须标注"个人观点、非行情数据"。
- 回答"该不该卖/要不要换股"类问题或解读 UP 主"小鈺"的卖出类视频时，行为面与基本面判据按长期记忆 `ai/memory/xiaoyu-sell-framework.md` 对照使用：4 标准（买入逻辑物理毁灭一票否决、估值过载 PEG+历史分位、机会成本换股、睡眠指数仓位校准）+ 隔夜重置测试（持有=每天以当前价重新买入）；与烈火箱体判据并用（技术面区域 + 行为面纪律），本框架未工具化，不进 decision 接口，转述引用的学术数据需标注"视频转述、未独立核实"。
- 常见错误：`INVALID_TARGET`（400，url 解析不出 BV 号）、`BILI_VIDEO_NOT_FOUND`（404，稿件删除/仅自见/风控）、`BILI_TRANSCRIBE_FAILED`（500，转码或转写失败）、`UPSTREAM_TIMEOUT`（504，可重试）。

## 统一接口规范

唯一运行入口是 Guard 通用工具服务的 MCP 工具：行情用 `guard_market_query` 加 `kind` 参数区分（quote/global/gold/sox/announcement/sentiment/decision/bottom/lowxi-analysis/chain），B 站视频提取用 `guard_bili_extract`；完整参数、响应和错误约定见 `ai/Project/guard/toolplane/README.md` 与 `openapi.yaml`（HTTP 路由 `/v1/market`、`/v1/bili` 仅供桥内部传输与本机运维，技能与 agent 不得 curl 直连）。行情抓取脚本随实现放在 `Project/guard/scripts/market/`，B 站提取脚本在 `Project/guard/scripts/bili/`，调用方一律走 MCP 工具，不直接跑脚本。

所有成功结果必须保留 `fetchedAt`、`source`、`scope`、单位和数据时间字段。HTTP 200 不代表每个标的都有数据，须同时检查响应中的 `error` 和 `data`。

## 尚未接入

VIX、美元兑人民币、美国10年期国债收益率、铜等，当前没有在本技能中完成稳定的统一接口接入；在接入并通过真实抓取验证前，晨报不得把搜索摘要当作实时行情；应写“统一行情工具暂未接入”。原油期货（上海原油 SC 主连）已随 kind=chain 接入，仅用于 PTA/原油比值与成本端参考，不是国际原油报价；PX、石脑油现货与现货价差仍未接入。

## 维护边界

- 行情脚本仅作为 Guard 通用工具服务的内部实现；调用方统一使用 MCP 工具 `guard_market_query`（kind=quote|global|gold|sox|announcement|sentiment|decision 等）和 `guard_bili_extract`，不得 curl 直连 HTTP 路由。
- 本技能只维护使用规则、来源和数据口径，不在 `memory/` 重复维护接口字段。
- 不把 API Token、Cookie、私钥、动态设备信息和运行缓存放入仓库。
- 新闻、研报和非公告外部信息不能只依赖本技能，仍需单独查证。

## 口径硬规则

1. 先涨跌幅、后当前数值、最后解释；涨跌幅不要附加括号说明。
2. 交易已收盘时使用收盘值；盘中标明盘中；午盘数据不能冒充收盘。
3. 数据源失败或时间口径不明，明确标注，不编造、不混用。
4. 工具服务或其内部脚本改动后，至少调用一次真实接口，并检查 JSON 字段和时间口径。
