# Guard 工具面契约（guard @8888 /v1/*，仅本机回环）

本目录承载 Guard **工具面**的接口契约：`openapi.yaml` + `schemas/envelope.schema.json`。
实现在上一级 `guard/tools.py`；行情抓取脚本在 `../scripts/`（只剩命令行外壳）——
**算法与口径在 `guard/services/`，上游渠道适配在 `guard/ports/`**，分层规则见项目 `README.md`「目录分层」。服务总览与运维说明见项目 `README.md`。网关是一个 Python 进程、一个监听面（2026-09-06 端口统一）：
8888 同时承载管理路由（局域网，Android 管理器）与工具路由（本文件所述，仅本机回环来源可调，
非回环来源访问 /v1/* 一律 403）。

## 面定位

| 面 | 默认地址 | 消费方 | 职责 |
|---|---|---|---|
| 工具路由 | `http://127.0.0.1:8888/v1/*`（仅回环来源） | 中枢 MCP（`guard/mcp_hub.py`，各类 Agent 经它接入） | 工具 API、行情、构建安装、Git 资产同步 |
| 管理路由 | `http://127.0.0.1:8888`（/status /api/*） | Android 管理器、人工 | practice / tunnel / finger 启停与状态、日志、隧道额度；tool-service 内嵌于守护进程 |

正式 API 契约以 `openapi.yaml` 为准。工具面响应统一使用 `schemas/envelope.schema.json` 定义的 Envelope（service=guard）。

## 中枢 MCP（mcp-hub）：工具面到 Agent 的唯一桥

`guard/mcp_hub.py`（启动壳 `scripts/mcp_hub.py`）是 stdio MCP server，宿主配置里写一行
`python3 scripts/mcp_hub.py` 即接入（标准写法见 `~/AI/agents/mcp/guard-hub.json`，server 名 `guard-hub`）。
它优先问运行中的守护 `GET /v1/catalog?kind=capabilities` 拉接口清单，**守护不在线时退回
直接 import `guard.tools.capabilities()` 读本地清单**——旧 Node 桥在守护断连时以 0 个工具
启动、只能重启桥恢复，这条缺陷随实现一起消失。清单每 5 分钟刷一次，拉失败沿用上次。
每个能力映射为一个 `guard_*` 工具（如 `guard_memory_search`）：GET 能力拼 query、
POST 能力转 body，响应原样透出；工具名直接取清单里的 `mcpTool`，桥不重算规则。

**接口管理只有一处真相源**：增删改 `guard/tools.py` 的 `capabilities()` 清单即可——
重启守护生效服务端，重启宿主会话生效 Agent 侧工具列表，桥本身永远不用改。
上一代 Node 手写转发桥已废弃删除（依赖包同步移除）；
Node 版 `mcp-hub/server.mjs` 已于 2026-11-15（P3.5）由 Python 实现取代并删除。

Agent 侧当前主要工具（完整以后台清单为准）：

- `guard_memory_search` / `guard_memory_dupcheck` / `guard_memory_verify`：长期记忆检索与归档机械步骤
- `guard_market_query`：查询行情与公告
- `guard_android_build_install`：构建并安装 Android APK
- `guard_git_sync`：盘点或推送 Git 仓库
- `guard_system_help` / `guard_system_catalog`：守护接口自述与能力目录（调接口前先查，别猜路径）
- `guard_schedule_tasks_list` / `guard_schedule_tasks_detail`：定时任务排班清单与单个任务的运行流水

## 常用接口：定时任务排班（只读）

```bash
curl "http://127.0.0.1:8888/v1/schedule/tasks"          # 排班清单：开关、时刻、下次触发、上次结果
curl "http://127.0.0.1:8888/v1/schedule/tasks/cleanup"   # 单个任务：排班状态 + 最近 20 次运行流水
```

与守护 App「定时任务」页同源，同一份本地排班与运行记录，只读、绝不打上游。

## 常用接口：盘点与推送 Git 仓库

只读盘点（不写任何东西，用于回答"哪些仓库有改动待推"）：

```bash
curl -fsS -X POST http://127.0.0.1:8888/v1/git/sync \
  -H 'Content-Type: application/json' \
  -d '{"repos":["ai"]}'
```

提交并推送（用户已明确说"推送"即视为授权，不再追问）：

```bash
curl -fsS -X POST http://127.0.0.1:8888/v1/git/sync \
  -H 'Content-Type: application/json' \
  -d '{"repos":["ai"],"apply":true,"message":"说明这次改了什么"}'
```

每个仓库返回一个 `status`：`ready`（有改动待推）、`clean`（无改动）、`pushed`（已推且核对同步）、
`blocked`（安全判定拦下，附 `reason`）、`failed`（某步失败，附 `stage`）、`skipped`（目录不存在）。
`apply=true` 时服务端按顺序做 `add -A` → 退回备份类路径（`.bak` 等备份后缀、`backup/` 目录、非源码文件名含 backup）→ commit →
`push -u origin HEAD` → 回读 `origin/<分支>..HEAD` 确认为 0；调用方只看 `status` 和 `commit`，
不必再自己跑 `git status`、`git log`、`git push` 逐条核对。

安全判定全部本地完成、零网络探测，因此**不需要**每次推送前校验仓库是不是私有：

- `origin` 必须属于本机 GitHub 账号，否则 `blocked`（这条替代"探测仓库可见性"，只是本地字符串比较）；
- 只对**新增**文件做高置信密钥特征检查（私钥头、GitHub/AWS/Slack token），命中即 `blocked` 并列出
  `secretPaths`；已跟踪文件的日常改动不触发检查，凭据仓库（`Secrets`）不会被反复拦；
- 确实要提交含密钥特征的新文件时传 `force=true`，判断责任在调用方。

普通改动一律全量提交（`add -A`）：同仓库里**全部**未提交改动——包括与本次任务无关的遗留改动——
一并收进同一个 commit 推送，不挑选、不拆分；只排除备份。仓库别名表在脚本里
（`ai`、`practice`、`crush`、`MobileClaw`），也接受绝对路径。

## 常用接口：统一密钥库（secret，按分类区分）

所有密钥/配置（GitHub、FRP 隧道、模型提供商、米家、夸克等）统一存进工具服务自管文件
（默认 `~/.guard/config-vault.json`，可 `GUARD_VAULT_FILE` 覆写，0600 权限），**按分类读写**：

```bash
# 列分类（未存过 any 时 count=0）
curl -fsS http://127.0.0.1:8888/v1/secret

# 写 github 分类（整分类覆盖；body 需带 data，对象或数组）
curl -fsS -X POST http://127.0.0.1:8888/v1/secret/github \
  -H 'Content-Type: application/json' \
  -d '{"data":{"token":"ghp_...","pubkey":"ssh-ed25519 AAAA..."},"source":"manual"}'

# 写隧道信息用 frp 分类
curl -fsS -X POST http://127.0.0.1:8888/v1/secret/frp \
  -d '{"data":{"server":{"host":"8.137.213.214","port":1210,"user":"..."},"proxies":[{"remotePort":13981}]}}'

# 需要 GitHub 信息读 github；隧道读 frp（未存时 ok=true 且 data.exists=false）
curl -fsS http://127.0.0.1:8888/v1/secret/github
curl -fsS http://127.0.0.1:8888/v1/secret/frp

# 读/写「Master Token 主令牌」（约定分类名 master-token；读得纯 token 明文）
curl -fsS http://127.0.0.1:8888/v1/secret/master-token
curl -fsS -X POST http://127.0.0.1:8888/v1/secret/master-token \
  -d '{"data":{"token":"ghp_..."},"source":"manual"}'
```

分类名只能是小写字母/数字/连字符（如 `github`、`frp`、`llm`、`xiaomi`、`master-token`），按需增减。约定名 `master-token` 存放「Master Token 主令牌」（GitHub 等高位 token），读取即得纯 token 明文。密钥按用户要求以明文存进该文件——工具路由（/v1/*）仅本机回环来源可调（非回环一律 403，默认即如此），不要把该文件录入任何会推送的仓库。

## 常用接口：板块情绪面（kind=sentiment）

`GET /v1/market?kind=sentiment`：A股情绪面/资金面快照，是"韭菜指数"反推公式的数据层
（方法论见 `ai/memory/leek-index-methodology.md`）。返回：

- `boards`：1000 个板块（496 行业 + 504 概念），每个含 `pctChg`、`turnoverShare`（成交额占全市场比）、
  `mainNet`/`mainNetShare`（主力净流入及强度）、`retailNet`/`retailNetShare`（中单+小单净额，散户代理）；
  `guba=true` 时附板块吧讨论原料 `guba`（当日发帖数/评论数/浏览数/负向标题占比/评论占比/样本帖）；
  `boards=BK0433,BK0475` 只抓指定板块吧（此时可含概念板块）。
- `market`：涨跌平家数、两市成交额、涨停/跌停家数、上涨占比。
- `proxy`：各原料维度的滚动历史分位（0-100，即"韭菜指数"式打分）；历史快照不足 5 个交易日时为 null，
  顶层 `warnings` 出现 `sentiment-history-building`。样本由工具服务进程内定时任务
  （`guard/sentiment_job.py`，工作日 03:30，`--guba --store`，守护启动时会补跑当日）
  自动积累；样本库是
  SQLite `data/sentiment.db`（`guard/ports/series.py` 的 `SentimentSamples`，`GUARD_SENTIMENT_DB`
  可改位置），只存提炼字段
  （快照表 + 板块每日一行，同交易日覆盖）。接口调用默认只读样本库、不写样本；
  脚本加 `--store` 才写入。资金类历史曾可用 `sentiment_fetch.py --backfill --days 30` 从东财历史接口
  回填，但该 fflow daykline 接口 **2026-09 实测退化**：push2his 被风控直接断连（curl 52），
  push2delay 只回最近 1 天，`--backfill` 实际只能拿到 1 天；讨论类维度
  （发帖/浏览/焦虑）上游不给历史，只能从启用之日起每日积累。
  决策审计（kind=decision）的市场量能分位已改由指数日 K 现算，不依赖样本库。

数据源：东方财富 push2/push2delay（板块资金流、涨跌家数）、push2ex（涨跌停池）、股吧板块吧列表页。
上游风控时会直接断连（curl 52），脚本对 push2 有 push2delay 回退；全量 `guba=true` 约 30-60 秒。

```bash
curl -fsS "http://127.0.0.1:8888/v1/market?kind=sentiment"
curl -fsS "http://127.0.0.1:8888/v1/market?kind=sentiment&guba=true"
```

## 常用接口：A股实时行情（kind=quote）

`GET /v1/market?kind=quote&symbol=600346`：实时快照 + 估值块。`data.valuation` 提供
peDynamic/peLy/peTtm、pb、psTtm、totalShares/floatShares（股）、
totalMarketCapYuan/floatMarketCapYuan（元）、bookValuePerShare，以及东财官方历史分位
peTtmPercentile5y/pbPercentile10y（越大越接近历史高位）；关键字段同步进 `data.summary`。
东财 push2 主渠道（字段已与价格×股本=市值交叉验证），腾讯降级仅 peTtm/pb/市值。
单位见 `valuation.units`；估值分母来自最近报告期（财报口径），非实时。

## 常用接口：财报三大报表（kind=financial）

`GET /v1/market?kind=financial&symbol=600346`：东财 F10 利润表/资产负债表/现金流量表
最近 8 期（`periods` 1-12，`tables` 可选子集）+ 最新报告期财务摘要 + 衍生比例
（derived：毛利率/资产负债率/经营现金流净利比，纯口径计算）。与 quote 同源
（东财 datacenter，零搜索额度），报表行字段中文化，缺列自动跳过。

## 常用接口：买卖决策审计（kind=decision）

`GET /v1/market?kind=decision&symbol=600519`：把两套方法论映射成规则触发清单，单标的"箱体审计 × 市场情绪"
一次拿全。方法论口径与边界在 `ai/memory/liehuo-yanjing-methodology.md`（烈火眼镜箱体低买高卖）和
`ai/memory/leek-index-methodology.md`（韭菜指数判读规则）；脚本 `scripts/market/decision_audit.py`。

返回：

- `liehuo.checks`（烈火眼镜口径，对 symbol 逐条判定）：
  `liehuo-box`（区域选择：500 个交易日箱体位置——≤35% 低买观察区、>70% 卖点区、宽度>60% 判"箱体不成立"）、
  `liehuo-distribution`（出货识别：放量 2 倍 + 涨 5% 两条件齐备才报警，绝不追；缩量小碎步=可持有）、
  `liehuo-volume`（量能水位：当日成交量在近 500 交易日的历史分位，替代 2023 时点的 5000 亿口径）。
- `leek.checks`（韭菜指数口径，对全市场）：
  `leek-breadth`（宽度极端：上涨占比 ≤35% 或跌停 ≥40 为恐慌区；≥75% 且涨停 ≥80 为亢奋区）、
  `leek-turnover`（两市量能历史分位：沪+深指日 K 成交量合计、股数口径，≥90 过热 / ≤15 冰点；
  东财 fflow 历史接口 2026-09 起只回 1 天，分位改由指数日 K 现算、不依赖样本库）、
  `leek-boards`（板块三维交叉：讨论/拥挤分位 ≥85 且上涨=接盘风险；回补 ≥80 且讨论 ≤50=闷声吸筹；
  焦虑 ≥80 且回补 ≤30=出清中；默认取成交额占比前 8，`boards=BKxxxx` 指定自查）。
- `stance`：两套口径的共振标签（低位共振 / 高位共振 / 信号冲突 / 中性 / 区域存疑），只描述规则共振，
  不给买卖指令；`basis` 字段逐条标注来源记忆文件。

参数：`symbol`（6 位 A 股代码，必填）、`kline`（箱体窗口 60-750 交易日，默认 500）、
`guba=true`（附板块吧原料，约 +30-60 秒）、`boards`（逗号分隔 BK 代码，限定板块自查范围）。
每次调用约 10-20 秒（拉 500 日 K + 情绪面），只读样本库不写样本。

```bash
curl -fsS "http://127.0.0.1:8888/v1/market?kind=decision&symbol=600519"
curl -fsS "http://127.0.0.1:8888/v1/market?kind=decision&symbol=sh600519&kline=750&guba=true"
```

## 常用接口：石化链价差指数（kind=chain）

`GET /v1/market?kind=chain`：PTA—聚酯链价差的确定性公式计算，脚本 `scripts/market/chain_spread.py`。
数据源为新浪财经期货：主连日 K（`InnerFuturesNewService.getDailyKLine`）+ 夜盘最新快照（`hq.sinajs.cn/list=nf_*`）。

口径（写死在前端公式里，响应里逐指标回传 `formula`）：

- `polyester_filament_spread` 短纤加工价差 = 短纤主连收盘 − 0.855 × PTA 主连收盘（元/吨）
- `bottle_chip_spread` 瓶片加工价差 = 瓶片主连收盘 − 0.855 × PTA 主连收盘 − 0.335 × 乙二醇主连收盘（元/吨）
- `pta_crude_ratio` PTA/原油比值 = PTA 主连收盘 ÷ (原油主连收盘 × 7.33)（吨/桶，无量纲、不含汇率）
- `polyester_chain_spread` 聚酯链综合价差 = (短纤价差 + 瓶片价差) ÷ 2（元/吨）

每个指标给出 `latest`（最新值、20/60 日变化、250 日分位、区间高低均值）、
`index100`（近 250 日均值=100 的归一化指数）、`rollSuspectDaysExcluded`（剔除的换月天数）。

硬规则：

1. 价差与分位只用主连日 K 收盘序列，同一口径可回溯；夜盘快照单列在 `nightSessionEstimate`，
   只作参考，不与历史序列混算。
2. 主连换月会在换月当天产生跳变，跨品种价差会失真：单腿当日涨跌幅超 8% 的日期标记为疑似换月，
   从分位/均值统计中剔除，数量在 `rollGuard.suspectDays` 披露。
3. 价差是期货口径（含期现基差），不等于现金加工利润；PX—石脑油环节国内无对应期货品种，未计算。

参数：`window`（分位窗口 60-750 交易日，默认 250）、`history=true`（附各指标最近 120 日序列）。
只读、无副作用。

```bash
curl -fsS "http://127.0.0.1:8888/v1/market?kind=chain"
curl -fsS "http://127.0.0.1:8888/v1/market?kind=chain&window=500&history=true"
```

## 常用接口：ETF 动向（kind=etf）

`GET /v1/market?kind=etf`：宽基指数 ETF 的份额/主力资金/成交额日级动向，脚本 `scripts/market/etf_flows.py`，
渠道全部免费公开（东财 push2 份额/市值快照 + push2his 主力资金日K与成交日K，无需登录）。
默认篮子 12 只：沪深300（510300/510310/510330/159919）、上证50（510050）、中证500（510500/159922）、
中证1000（512100）、科创50（588000/588080）、创业板（159915/159948）；`symbols` 可自定义代码清单。

口径硬规则：

1. `sharesYi` 是交易所最新披露总份额（T+1 披露，不是盘中实时申赎）。份额日变化与净申购估算
   依赖本地 `data/etf.db`（定时任务每工作日 15:36 `--store` 积累）：上一快照缺席时返回 null
   并带 `etf-db-coldstart`，不冒充历史。净申购估算 = 份额变化 × 当日收盘（元/份近似净值）。
2. 主力净额 = 东财超大单+大单口径，只作资金行为侧证，**不能唯一归属任何特定主体**（含"国家队"）。
3. 输出是日级状态描述非买卖指令；判断按 `ai/memory/user-investment-principles.md` 原则。

返回：`items`（每只：份额/份额变化/净申购估算/主力今日与近5近N日/成交额相对20日均值倍数/资金日K序列）、
`baskets`（按指数篮聚合）、`summary`（一句话状态）。参数：`days`（资金日K根数 5-60，默认 20）。只读、无副作用（--store 仅定时任务用）。

```bash
curl -fsS "http://127.0.0.1:8888/v1/market?kind=etf"
curl -fsS "http://127.0.0.1:8888/v1/market?kind=etf&days=40"
curl -fsS "http://127.0.0.1:8888/v1/market?kind=etf&symbols=510300,510050"
```

## 常用接口：提取 B 站视频内容

`GET /v1/bili?url=<BV号|视频页URL|b23.tv短链>`：返回视频元数据 + 全文转写。
CC 字幕存在时直接取字幕（秒级）；没有字幕就下载音频流，用本机 whisper.cpp（small 模型，
`state/models/ggml-small.bin`，`GUARD_WHISPER_MODEL` 可覆写）转写——音频先 1.5 倍速变速再转写（`GUARD_BILI_ASR_SPEED` 可调 0.5-4.0），
每 5 分钟视频约 0.5-1 分钟，长视频等待属正常。
`transcript` 是拼接全文；`segments` 带时间戳（from/to 秒）；`transcriptSource.engine`
标明来源（`cc` 或 `whisper.cpp`），whisper 路径还带 `coverage`（转写覆盖视频时长的比例）。
音频优先 DASH 流，老视频回落旧版 durl（含多段拼接）。部分被风控的视频未登录只发 60 秒试看流，
此时顶层 `warnings` 出现 `bili-audio-partial`（附覆盖比例），transcript 不完整；
给守护进程配置 `GUARD_BILI_COOKIE`（B 站 SESSDATA Cookie，加在 launchd
`com.guard.daemon` 的 EnvironmentVariables）后重试可取全量。
脚本侧还可能直接透出 `errorCode`：
`INVALID_TARGET`（400，无法解析 BV 号）、`BILI_VIDEO_NOT_FOUND`（404，稿件不存在/仅自见/风控）、
`BILI_TRANSCRIBE_FAILED`（500，转码或转写失败）。

```bash
curl -fsS "http://127.0.0.1:8888/v1/bili?url=BV18J8i6cEji"
```

## 常用接口：无线调试自动重连（POST /v1/android/reconnect）

Android 11+ 的无线调试每次服务重启都会换一个随机监听端口，Mac 上常驻的 adb server 仍守着旧端口，
设备就从 `adb devices` 里消失，守护端只报"未发现设备"。而且 mDNS 缓存不可单独信赖：
Mac 本机 Bonjour 缓存可能长期挂着死记录——设备换端口后新广播到不了 Mac（AP 疑似挡组播），
`dns-sd` 永远回旧端口，`adb connect` 永远 Connection refused（2026-10 平板实录）。
本接口每台设备按三级顺序重新 connect：

```bash
curl -fsS -X POST -H 'Content-Type: application/json' --data '{"force":true}' \
  "http://127.0.0.1:8888/v1/android/reconnect"
```

- 第一级 mDNS：优先 `adb mdns check` 发现服务（本机 adb 1.0.41 只支持 check，不支持
  `mdns connect`），拿不到就退回 macOS 自带 `dns-sd` 浏览；`dns-sd` 常驻不退出，用伪终端按
  时间窗取输出（管道缓冲会在进程被杀时整块丢失）。服务名解析成 `host:port` 后，主机名换成
  点分十进制 IP（adb connect 解析不了 `.local`）再 `adb connect`。
- 第二级 last-good：mDNS 端点被拒不等于设备不可达，先试上次成功连上的持久化端口
  （`~/.guard/android-endpoints.json`，键 = mDNS 实例名，连上即原子写入，守护重启不丢）。
- 第三级 扫描兜底（仅 `force=true`）：对设备 IP 限时扫 1024-65535（约 500 并发、整体约 15 秒
  上限、跳过已知非 adb 端口如 7890），开放端口逐个 `adb connect` 验证——10 秒内 `adb devices`
  状态为 `device` 才算命中并保留（同时持久化新端口），`offline` 立即 `adb disconnect` 清掉，
  不污染设备清单。
- 成功判定只认输出里的 `connected to`——`adb connect` 失败时退出码也是 0。
- 失败 reason 逐级如实区分（"mDNS 死记录已跳过"/"last-good 被拒"/"扫描无 adb 服务"），
  扫描耗时如实回报 `scanSeconds`，不谎报成秒回。
- 失败像"网络不通"时（No route to host / connection refused）会先重启一次 adb server 再重试
  （只重走前两级，不再付第二遍扫描开销）；仍失败则回 `tcpProbe`（守护端自己做的纯 TCP 探活）与
  `diagnosis`：网络可达但 TLS 握手被拒，说明问题在手机端（弹着"允许调试"确认，或当前 Wi-Fi
  未配对），需要一次性配对码。
- 设备列表读不到任何设备时，守护端会自动做普通重连（冷却 45 秒；只试 mDNS 与 last-good
  两级，不扫描）；显式调用本接口 `force=true` 跳过冷却并启用扫描兜底。

未配对时用一次性配对码：`POST /v1/android/pair`，body `{host, pairPort, connectPort, code}`
（`pairPort` 是配对弹窗里的端口，与连接端口不是同一个；`code` 是 6 位一次性配对码）。

## 工具服务通用约定

- 工具路由随 8888 单监听运行，仅本机回环来源可调（非回环 403；例外：允许清单设备可读 `GET /v1/market`）。端口只有 `GUARD_CONTROL_PORT` 一个旋钮——`GUARD_TOOL_SERVICE_PORT` 是双监听时代遗留，已删除。
- 可传 `X-Request-Id`，服务会在响应 Envelope 和响应头中回传。
- 成功响应 HTTP 200；错误响应仍返回 Envelope，`ok=false`，具体原因在 `error.code`、`error.message` 和可选 `error.details`。
- CORS 不再通配：只回显自有来源（本机/局域网/隧道地址）的 Origin，带外部 Origin 的浏览器跨站请求一律 403；原生 App、curl 等不发 Origin 的请求不受影响。
- 更新、构建安装有副作用；行情和状态查询为只读。

## 错误码清单

`error.code` 全集如下（HTTP 状态即 `ToolError` 的 status；`retryable=true` 表示同类请求稍后重试有意义）。
本表由 `guard/tools.py` 的抛出点维护，`scripts/validate-contract.py` 会校验代码里的码是否都在此表内。

| code | HTTP | retryable | 含义 |
|---|---|---|---|
| `INVALID_ARGUMENT` | 400 | 否 | 字段格式不合法（按 label 指明是哪个字段） |
| `INVALID_BOOLEAN` | 400 | 否 | 布尔参数不是 true/false |
| `INVALID_DATE` | 400 | 否 | since 不是 YYYY-MM-DD |
| `INVALID_INTEGER` | 400 | 否 | 整数参数不是纯数字 |
| `INVALID_JSON` | 400 | 否 | 请求体不是合法 JSON |
| `INVALID_MESSAGE` | 400 | 否 | Git 同步 apply=true 但未给提交信息 |
| `INVALID_REPOS` | 400 | 否 | repos 不是 1-10 个仓库别名/路径，或含非法字符 |
| `INVALID_REQUEST_ID` | 400 | 否 | X-Request-Id 长度不在 1..200 |
| `INVALID_SYMBOL` | 400 | 否 | symbol 不是 6 位 A 股代码（可带 sh/sz/bj 前缀） |
| `OUT_OF_RANGE` | 400 | 否 | 数值参数越出允许区间 |
| `NOT_FOUND` | 404 | 否 | 接口路径不存在 |
| `PROJECT_NOT_FOUND` | 404 | 否 | project 不在可构建目录里 |
| `MEMORY_UNAVAILABLE` | 503 | 是 | 记忆目录不可读（/v1/memory） |
| `DIGEST_UNAVAILABLE` | 503 | 是 | 会话正文解析失败（zstd 解压失败/正文不可读，非"文件不存在"） |
| `ARCHIVE_LEDGER_IO` | 503 | 是 | 提炼台账读写失败（权限/磁盘/内容损坏） |
| `LOOPBACK_ONLY` | 403 | 否 | 工具路由（/v1/*）仅本机回环来源可调，非回环来源拒绝（例外：允许清单设备可读 GET /v1/market） |
| `CROSS_ORIGIN_FORBIDDEN` | 403 | 否 | 浏览器带外部站点 Origin 的跨站请求被拒绝；原生 App/curl 无 Origin 不受影响 |
| `TTS_BUSY` | 409 | 是 | 已有一个整篇合成任务在跑（/v1/tts/synthesize）；查 GET /v1/tts/job 等它完 |
| `TTS_FAILED` | 500 | 是 | 合成/对齐/拼接失败（引擎退出码非 0、转码失败等，message 带原因） |
| `TTS_IO` | 503 | 是 | 合成任务状态或产物读写失败（权限/磁盘） |
| `DEVICE_NOT_FOUND` | 409 | 是 | 指定设备未连接或未授权 |
| `DEVICE_BUSY` | 409 | 否 | 目标设备均已标记繁忙，构建安装整单止步（不跑构建）；解除见 POST /v1/android/busy |
| `DEVICE_BUSY_STATE_UNREADABLE` | 500 | 否 | 繁忙状态文件损坏（~/.guard/device-busy.json），修复或删除后重试 |
| `INVALID_SERIAL` | 400 | 否 | 繁忙标记 deviceSerial 缺失 / 非字符串 / 超 200 字符 |
| `INVALID_BUSY` | 400 | 否 | 繁忙标记 busy 不是布尔值 |
| `INVALID_NOTE` | 400 | 否 | 繁忙标记 note 不是字符串 |
| `BUSY_LIST_FULL` | 500 | 否 | 繁忙清单达到上限（200 条），先解除不用的标记 |
| `BODY_TOO_LARGE` | 413 | 否 | 请求体超过上限 |
| `MESSAGE_TOO_LARGE` | 413 | 否 | 提交信息超过长度上限 |
| `ARTIFACT_NOT_FOUND` | 500 | 否 | 构建成功但 APK 产物不存在 |
| `BUILD_FAILED` | 500 | 否 | Gradle 构建退出码非 0 |
| `INSTALL_FAILED` | 500 | 否 | adb install 失败 |
| `INSTALL_VERIFY_FAILED` | 500 | 否 | 安装后 pm path 校验未通过 |
| `INTERNAL_ERROR` | 500 | 否 | 未分类异常兜底 |
| `INTERNAL` | 500 | 否 | 服务端自身状态不完整（如组件索引还没生成），不是调用方参数问题 |
| `VAULT_WRITE_FAILED` | 500 | 否 | 密钥库写入失败（权限/磁盘） |
| `VAULT_ITEM_LIMIT` | 400 | 否 | 密钥条目达到上限（先删几条再新增） |
| `VAULT_ITEM_NOT_FOUND` | 404 | 否 | 条目不存在（可能已被删掉，重新拉一次列表） |
| `VAULT_TOKEN_INVALID` | 401 | 否 | 密钥页令牌无效，重新进一次密钥页换取新令牌 |
| `VAULT_TOKEN_EXPIRED` | 401 | 是 | 密钥页令牌已过期，重新进一次密钥页换取新令牌 |
| `VAULT_TOKEN_DEVICE` | 403 | 否 | 令牌不是当前设备签发的（换设备或重装 App 后重新取令牌） |
| `VAULT_ITEM_NOT_FOUND` | 404 | 否 | 指定 id 的密钥条目不存在（可能已被删掉） |
| `VAULT_ITEM_LIMIT` | 400 | 否 | 密钥条目达到上限，先删几条再加 |
| `VAULT_TOKEN_INVALID` | 401 | 是 | 密钥页令牌无效（未签发或已从内存清除），重新进一次密钥页再试 |
| `VAULT_TOKEN_EXPIRED` | 401 | 是 | 密钥页令牌已过期（短时令牌），重新进一次密钥页再试 |
| `VAULT_TOKEN_DEVICE` | 403 | 否 | 令牌不是这台设备签发的，换回签发设备或重新签发 |
| `SCRIPT_MISSING` | 500 | 否 | 项目内脚本缺失（Git 同步脚本未随实现部署） |
| `GIT_SYNC_EMPTY` | 502 | 是 | Git 同步脚本未返回数据 |
| `GIT_SYNC_INVALID_JSON` | 502 | 是 | Git 同步脚本输出不是合法 JSON |
| `BILI_UPSTREAM` | 502 | 是 | B 站提取脚本无输出 / 音频流下载失败（errorCode 透传见上文 /v1/bili 一节） |
| `SEARCH_UNAVAILABLE` | 503 | 是 | 联网搜索上游没起或不可达（懒拉起 6s 内没就绪也算）；`details.upstreamCode=browser_unavailable` 时不可重试（本机未装 Playwright） |
| `SEARCH_UPSTREAM` | 502 | 是 | 联网搜索上游回了业务错误（站点拒绝、解析失败等），原因在 `details.upstreamCode` |
| `ANALYSIS_FAILED` | 502 | 是 | 低吸量能分析脚本返回 ok=false（QUOTE_FAILED/INCOMPLETE_DATA 等透传） |
| `CHAIN_SPREAD_FAILED` | 502 | 是 | 石化链价差脚本返回 ok=false（期货腿日K不可用/无共同交易日） |
| `HENGLI_FAILED` | 502 | 是 | 恒力石化综合分析脚本返回 ok=false 且未带具体错误码（兜底） |
| `MUYUAN_FAILED` | 502 | 是 | 牧原股份综合分析脚本返回 ok=false 且未带具体错误码（兜底） |
| `DIANTOU_FAILED` | 502 | 是 | 电投能源综合分析脚本返回 ok=false 且未带具体错误码（兜底） |
| `PAIR_FAILED` | 409 | 是 | 无线调试配对失败（手机端配对码过期或端口已变） |
| `CONNECT_FAILED` | 409 | 是 | 无线调试连接失败（配对成功但 connect 不通） |
| `FORBIDDEN` | 403 | 否 | 路径不在允许的文稿/军队文职目录内 |
| `UPSTREAM_EMPTY` | 502 | 是 | 上游脚本未返回数据 |
| `UPSTREAM_INVALID_JSON` | 502 | 是 | 上游脚本输出不是合法 JSON |
| `ADB_UNAVAILABLE` | 503 | 是 | 读不到 adb devices 输出 |
| `BUILD_TIMEOUT` | 504 | 是 | Gradle 构建超时 |
| `GIT_SYNC_TIMEOUT` | 504 | 是 | Git 同步（含 push）执行超时 |
| `INSTALL_TIMEOUT` | 504 | 是 | adb install 超时 |
| `UPSTREAM_TIMEOUT` | 504 | 是 | 上游脚本执行超时 |
| `FINANCIAL_FAILED` | 502 | 是 | 财报三大报表脚本回 ok=false 且未带错误码时的兜底码 |
| `SKILL_IO` | 503 | 是 | 技能库读写失败（./agents/skills 目录权限/磁盘 IO） |

兼容告警（不算错误，`ok=true` 时出现在 `warnings[]`，条目恒为 `{code, message}` 对象）：

| code | 出现接口 | 含义 |
|---|---|---|
| `DEVICE_BUSY_SKIPPED` | `POST /v1/android/build` | 部分目标设备被标记繁忙，本次安装逐台跳过（明细在 `skippedDevices`） |

## 接口校验

```bash
python3 scripts/validate-contract.py
```

该校验会检查 OpenAPI 路径、Envelope Schema 以及工具服务实现路由是否同步。行情/目录都用一个资源加参数区分：`/v1/market?kind=quote|global|gold|sox|announcement|sentiment|decision`（quote/announcement/decision 带 `symbol`；sentiment/decision 可带 `guba`、`boards`）、`/v1/catalog?kind=capabilities|projects`。
