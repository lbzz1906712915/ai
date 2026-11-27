---
name: "stock-quote"
description: "A股、全球指数、商品、板块情绪与 ETF 行情的统一取数口径：实时值、涨跌幅、时间口径、来源与估值分位；含买卖决策审计（烈火箱体＋韭菜指数）、石化链价差与 B 站财经视频提取。"
---

# 行情与视频取数

统一给晨报和网页提供数字；AI 只负责解释，不负责猜数字。取数走本机 HTTP 接口（这两条不进 MCP 常驻清单，需要时直接调，同一份 Envelope）：行情 `GET http://127.0.0.1:8888/v1/market`（`kind` 必填），视频 `GET http://127.0.0.1:8888/v1/bili?url=`。参数、响应字段与错误码见 `GET /help?module=行情` 与 `Core/toolplane/openapi.yaml`（正文同 App 功能模块），本文只写用法、口径与陷阱，不重复接口字段。

## 决策辅助（用户投资原则最高权重）

任何买卖/仓位/择时判断，按此顺序：① 实测行情（日K窗口按 P-09：10 年管估值参考、半年管操作决策）；② 比对 `knowledge/user-investment-principles.md`（用户原则，最高权重，引用编号作答）；③ `knowledge/investment-decision-log.md` 为操作流水，用于一致性核对；④ 外部方法论（烈火／小鈺／韭菜指数等）只作参考不作决定（P-01），与用户原则冲突时如实点名冲突，不替用户取舍。用户说「记一下」→ 按决策日志格式落原话，不代写。

## quote / announcement

```text
curl "http://127.0.0.1:8888/v1/market?kind=quote&symbol=600346&analysis=true"
curl "http://127.0.0.1:8888/v1/market?kind=announcement&symbol=600346&count=5"
```

- 渠道：A股行情东方财富 push2，失败降级新浪/腾讯；日线 push2his，失败降级新浪；公告走巨潮资讯网。
- `summary` 的成交量/成交额是「今日开盘至抓取时刻累计」，盘中不能当全天；`daily.rows` 才是全天数据。
- 默认响应只有 `realtime` 与 `summary`：要 `daily` 给 `analysis=true`（或 `all=true`、`kline=N`），要分时给 `intraday=true`。
- 估值：`valuation` 的 `peTtmPercentile5y`/`pbPercentile10y` 越大越接近历史高位，直接用于估值分位判断；分母来自最近报告期（财报口径）不是实时；被风控降级腾讯时只剩 peTtm/pb/市值、没有分位；实际渠道看 `valuation.chan`。

## global / gold / sox

```text
curl "http://127.0.0.1:8888/v1/market?kind=global&symbols=nasdaq,sp500,hang_seng,hang_seng_tech"
curl "http://127.0.0.1:8888/v1/market?kind=gold"
curl "http://127.0.0.1:8888/v1/market?kind=sox"
```

- 已接入：纳斯达克、标普500、恒生、恒生科技、恒生国企、美元指数（东财公开行情）；上海金 Au99.99（上金所延时行情）；费城半导体（东财 `RPT_INDUSTRY_INDEX`，仅最近交易日收盘）。
- 比较时用 `dataAsOf`，不要只看 `fetchedAt`；结果带 `isRealtime`、`timezone`。
- 口径红线：Au9999 是官方延时行情，必须写明「上海金 Au9999」，不能冒充国际现货黄金；sox 只能写「最近交易日收盘」，不能写成实时。

## sentiment（板块情绪面 / 韭菜指数数据层）

```text
curl "http://127.0.0.1:8888/v1/market?kind=sentiment&guba=true&boards=BK0433,BK0475"
```

- 返回板块（496 行业＋504 概念）、全市场涨跌与量能、各维滚动历史分位；`guba=true` 附板块吧原料。全量含 guba 约 30-60 秒。
- `warnings`：`sentiment-history-building` 表示历史快照不足 5 个交易日、分位不可用（样本由进程内定时任务每工作日 03:30 积累进 SQLite，调用不写样本）；`guba-partial` 表示部分板块吧抓取失败。
- 指标口径与判读规则对照 `knowledge/investment-methodology-distillations.md`（韭菜指数一节）。

## decision（买卖决策审计）

```text
curl "http://127.0.0.1:8888/v1/market?kind=decision&symbol=600519&kline=750&guba=true"
```

把两套方法论一次跑完，输出「哪些规则被触发」的清单：`liehuo.checks`（箱体位置、量能分位、出货警戒）与 `leek.checks`（全市场宽度、两市量能分位、板块三维交叉），`stance` 给共振标签。阈值与判读口径在 `knowledge/investment-methodology-distillations.md` 的「箱体与量价」「韭菜指数」两节，每个 check 的 `basis` 标注来源；声噪约 10-20 秒，只读样本库。

边界：这是**规则触发器，不是买卖建议**——逐条转述触发情况，`stance` 只描述共振，不替用户下结论；用户问「要不要买卖」时先读 `knowledge/user-investment-principles.md` 与 `knowledge/investment-decision-log.md`，点名哪条一致、哪条冲突，没记录就直说。

`warnings`：`liehuo-kline-short`（样本不足 250 交易日，箱体降级）、`sentiment-history-building`（情绪分位不可用）、`sentiment-failed`（韭菜层缺位）。

## chain（石化链价差指数）

```text
curl "http://127.0.0.1:8888/v1/market?kind=chain&window=500&history=true"
```

价差确定性计算（纯 Python，零 LLM），短纤、瓶片、PTA/原油比值、聚酯链综合四类指标，公式随响应回传（不在此重复）。口径硬规则：

1. 价差与分位只用主连日 K 收盘序列；夜盘快照单列参考，不与历史序列混算。
2. 主连换月会跳变：单腿当日涨跌超 8% 标记疑似换月并从分位/均值剔除，`rollGuard.suspectDays` 披露数量——转述分位必须带上这个口径。
3. 价差是期货口径（含期现基差），不等于现金加工利润；PX—石脑油国内无对应期货品种，未计算，只能靠现货或研报另行查证。
4. 这是价差状态不是买卖指令；A股只当影子指标：恒力 600346（全链）、荣盛 002493（PX/浙石化）、桐昆 601233 与新凤鸣 603225（聚酯长丝）、恒逸 000703（杠杆高，仅情绪参考）。
5. `LEG_UNAVAILABLE` / `NIGHT_QUOTE_UNAVAILABLE` 时必须降级说明，不得用不完整数据冒充完整链。

## etf（宽基份额侧证）

```text
curl "http://127.0.0.1:8888/v1/market?kind=etf&days=40&symbols=510300,510050"
```

12 只宽基篮子（沪深300/上证50/中证500/中证1000/科创50/创业板，可自定义），给出份额市值、主力资金日K（5-60 天）与成交额相对 20 日均值倍数，按指数篮聚合。净申购＝份额变化×当日收盘，依赖本地份额日序列（每工作日 15:36 积累）；交易所份额 T+1 披露，冷启动返回 null 并带 `etf-db-coldstart`，不得当成「无申购」。

口径红线：主力净额是东财大单口径，**国家队走一级市场申购不会体现在主力净额里**——判「悄悄抄底」必须看份额 Δ，主力口径只作侧证；资金归属不可唯一判定，输出是日级状态描述非买卖指令。

## B 站财经视频提取

```text
curl "http://127.0.0.1:8888/v1/bili?url=BV18J8i6cEji"
```

接受纯 BV 号、视频页 URL 或 b23.tv 短链。返回元数据、`transcript` 全文、带真实时间轴的分段，以及 `transcriptSource.engine`（`cc` 官方字幕 / `mlx-whisper` 本机转写）。有 CC 秒级返回；无字幕时下载音频后 1.5 倍速转写（本机 Apple Silicon，`uv run --with mlx-whisper` 临时环境，首次要拉模型），实测约 6-7 倍实时，长视频要给客户端 10 分钟以上超时，别提前判失败。

使用规则：

- 总结必须通读 `transcript` 全文再提炼，不得只看开头；引用观点注明 UP 主与「个人观点」属性。
- 无字幕转写来自 ASR，专有名词可能错听（「老登股」→「老灯股」），涉及数字/个股的结论建议回看原视频核对。
- 视频观点是内容素材不是行情数据，不得把视频里的数字当实时行情引用。
- `warnings` 出现 `bili-audio-partial`（疑似 60 秒试看片段）时 transcript 不完整，不得当全文总结；配置 `GUARD_BILI_COOKIE`（SESSDATA）后重试可取全量。
- 「土豆看财报」按 `knowledge/investment-methodology-distillations.md`（韭菜指数、中证红利通道两节）对照（计算方法为口播证据蒸馏，权重未公开，转述须注明）。
- 「烈火眼镜」按 `knowledge/investment-methodology-distillations.md`（箱体与量价一节）对照；「大棋局」叙事属个人推断，须标「个人观点、非行情数据」。
- 「小鈺」卖出类内容按 `knowledge/investment-methodology-distillations.md`（卖出框架一节）对照（4 标准＋隔夜重置测试，未工具化、不进 decision 接口；学术数据标「视频转述、未独立核实」）。

## 尚未接入

VIX、美元兑人民币、美债 10 年期收益率、铜、PX 与石脑油现货价差：未完成稳定统一接入，接入并通过真实抓取验证前，晨报不得把搜索摘要当实时行情，应写「统一行情工具暂未接入」。上海原油 SC 主连已随 chain 接入，仅用于 PTA/原油比值与成本端参考，不是国际原油报价。

## 口径硬规则

1. 先涨跌幅、后当前数值、最后解释；涨跌幅不附加括号说明。
2. 已收盘用收盘值；盘中标明盘中；午盘数据不能冒充收盘。
3. 数据源失败或时间口径不明，明确标注，不编造、不混用。
4. 工具或其内部脚本改动后，至少真实调用一次并检查字段与时间口径。HTTP 200 不代表每个标的都有数据，须同时看 `error` 与 `data`。

## 维护边界

- 本技能只维护使用规则、来源与数据口径，不在技能里重复接口字段。
- 不把 Token、Cookie、私钥、动态设备信息与运行缓存放进仓库。
- 新闻、研报与非公告信息不能只依赖本技能，仍需单独查证。
