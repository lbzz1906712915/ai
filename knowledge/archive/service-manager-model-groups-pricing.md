---
name: service-manager-model-groups-pricing（已退役）
description: 守护模型页分组只留国产三家（本地写死名单，2026-11-10 加过腾讯混元同日撤回）、余额页加 OpenCode Go 周月额度、模型选择
aliases: 模型分组, 定价, 余额, 国产三家, 模型库
type: project
scope: global
status: archived
created: 2026-11-20
updated: 2026-11-20
---

> 2026-11-20 退役：这类开发经验属「代码里随时能查到」的实现细节，不进现行记忆；原文留档仅供取证，不作现行口径。



<!-- claim: id=C-bb9d68 kind=judgment since=2026-11-06 links=- -->
### 2026-11-06 用户定案的三件事，落点都在守护与守护 App
2026-11-06 用户定案的三件事，落点都在守护与守护 App：

<!-- claim: id=C-cd7c4e kind=judgment since=2026-11-10 links=- -->
### 1. 模型分组可见名单本地写死
1. **模型分组可见名单本地写死**：用户在 OpenCode 网页版关掉了一批模型分组，但那份开关状态本地读不到（引擎 `/config`、`/api/model`、`~/.local/share/opencode/opencode.db` 三处都没有分组级 enable/disable 字段），去网页端每次抓取不成立。改为守护侧写死名单：`guard/config.py` 的 `OPENGO_VISIBLE_VENDORS = ('alibaba', 'zhipuai', 'deepseek')`（千问 / 智谱 GLM / DeepSeek 三家国产）。**名单粒度是厂商 key，不是模型 id**——上游新增同厂商模型自动出现，新增别家厂商默认不显示，要放行就加一条 vendor key。**2026-11-10 用户加腾讯混元**：名单扩为 `('alibaba', 'zhipuai', 'deepseek', 'tencent')`，上游 Go 目录的 tencent 组当场出现 `hy3 / hy4-preview / hy4` 三条，hy4 的 Go 定价原样透出 0.834 / 2.501 / 缓存读 0.042（USD/百万 token，等于腾讯刊例 ¥6/¥18/¥0.3，Go 这条通路没有五折；五折在腾讯云 TokenHub 与 b.ai 侧）。改动只落在 `config.OPENGO_VISIBLE_VENDORS` 一行，`guard/control.py` 的 `/help` 自述同步改口径，守护重启才生效。**同日撤回**：用户看过单价即要求删掉，名单回到三家；留档的口径是 hy4 与 hy4-preview 输入 0.834 / 输出 2.501 / 缓存读 0.042，hy3 只有 0.14 / 0.58 / 0.035 但 DeepSWE 仅 28.0（在用的 GLM-5.3-Flash 是 63.4），贵档不划算、便宜档能力不够，所以要放行随时往名单加回 `'tencent'` 一条即可，不必重新勘查。
2. **余额页加 OpenCode Go 卡**：守护 `GET /api/v1/providers/credentials` 多下发一家 `opencode-go`（base + apiKey），额度页那张家由手机直连上游 `/inference/go/v1/usage`（口径见 `opencode-go-inference-api-notes`），卡面显示周额度、月额度、滚动窗口三段"已用% + 重置时刻"，沿用既有的先回包先渲染骨架。额度页只剩 b.ai 与 OpenCode Go 两张卡（TokenHub 卡与元衡卡先后删除，2026-11-14 收口为两张）；`deepseek` 只下发 key、不做卡。
3. **模型选择标价格**：`GET /api/v1/models` 里 OpenCode Go 的模型条目多一个 `pricing` 字段（上游 `cost` 原样透出：`inputPerMillion` / `outputPerMillion` / 缓存读写价 / `hasTimeMultipliers`）。App 弹窗行在模型名下标一行纯数字「输入-输出」（如 `0.15-0.6`、`2-6`），**不带单位、不带文字**（用户嫌"$ 入/出 每百万 token"不直观）；上游没给 `pricing` 的模型那一行不出现，绝不按名字猜价。OpenCode Go 分组的模型行**不显示英文 description 小字**，模型库分组照旧显示。
4. **模型库分组现状**：`deepseek-official`（DeepSeek 官方，用户自配的 api.deepseek.com）经确认不属于 OpenCode Go，同日按用户要求整组删除；`meta` 与 `tokenhub-gpt` 随后整组删除（`tokenhub-gpt` 于 2026-11-14 按"彻底删干净"口径连模型分组、余额卡、密钥下发、opencode provider 一并摘掉），模型库现在只剩 `bai` 一家。守护接口有"每组最后一个启用模型不能关/删"的硬线，整组删除只能走 `model_store.replace_provider(provider, [])` 这一层。

<!-- claim: id=C-2a976a kind=judgment since=2026-11-08 links=- -->
### 5. Free 分组（2026-11-08 用户修订第 1 条）
5. **Free 分组（2026-11-08 用户修订第 1 条）**：引擎内置免费目录重新可见，单独成 Free 分组（id=opencode-free、name/group=Free），且同样只收国产三家。**免费判定只认 id 的 `-free` 后缀**——内置免费目录里混着同 id 的收费模型（deepseek-v4.1-flash、qwen3.8-flash 无后缀版都在其中， OpenGo 上游给它们标价 0.15/0.5 起），只按厂商前缀收会把收费模型误进 Free 组；厂商归属按 id 前缀查 `config.OPENCODE_FREE_VENDOR_PREFIXES`（deepseek/glm/qwen→deepseek/zhipuai/alibaba）。实测免费档只有 `deepseek-v4.1-flash-free` 与 `glm-5.3-flash-free` 两条（qwen 没有免费版，mimo/iceman/inkling 非三家不进组），测试钉在 `test_model_catalog.py::test_free_group_keeps_only_domestic_three_vendors`。**2026-11-10 复核**：内置免费目录实测只有 deepseek/glm/iceman/inkling/longcat/mimo/minimax 的 `-free` 条目，Go 目录里混元也没有免费档，所以混元进的是 OpenGo 分组、不进 Free 组，`OPENCODE_FREE_VENDOR_PREFIXES` 不加 `hy` 前缀（没有免费档就不进组，不猜）。
6. **Free 档时的余额卡（2026-11-08 用户定案，同日两次纠偏后定稿）**：当前聊天选用的模型是免费档（Free 分组 / OpenCode 通道 `-free` 后缀）时，**工具页/首页那张聚合余额卡**（`MainActivity.kt` 的 `refreshBalanceCard`）在进各家余额数据流**之前**就拦下，卡面描述区只写「免费」两个字（不带其他文字），`body.tag="ok"`——不走 `QuotaDirect`（走去拿余额会回「没有这家的额度口径」闪在卡上，第一次上线就踩过）。OpenCode Go 卡面其余口径不受影响：**额度页里那张 Go 订阅明细卡（`paintQuotaRow`）保持原样**照常显示；切回收费分组时聚合卡走正常各家余额。免费判定 `isFreeChatModel()`（认 `-free` 后缀与 `opencode-free` 分组），守护端无接口变更。

<!-- claim: id=C-f0d9b8 kind=judgment since=2026-11-14 links=- -->
### 2026-11-14 用户修订
**2026-11-14 用户修订**：名单收窄到只剩 `('deepseek',)`——智谱与千问两个 OpenCode Go 分组按用户要求隐藏；要放行就往元组加回 `'zhipuai'` 或 `'alibaba'`。**Free 分组不动**：`glm-5.3-flash-free` 仍是用户日常在用的免费档，不在隐藏范围内。

**Why:** 网页版的分组开关没有任何本地可读的落点，继续追求"跟随网页端"就会退化成每次人工去网页端抄一遍；用户明确选择"本地写死名单"。价格与配额都属于上游已有的现成事实，端上只做透传与简化显示，不另建第二份口径（模型清单本身仍不落盘、10 分钟缓存现取）。

**How to apply:** 再遇到"某个上游客户端的开关本地读不到"时，先实测确认没有落点（配置端点、API、本地库三处都查过），再和用户确认要不要本地写死，不要默默加同步脚本。改这份名单只动 `config.OPENGO_VISIBLE_VENDORS`，别在 `model_catalog` 里再写一层过滤。展示上游数字时优先原样透出（价格给纯数对、配额给百分比），要简化就减掉文字，不要折算或猜值。

<!-- claim: id=C-bac81d kind=rule since=2026-11-14 links=- -->
### 2026-11-14 b.ai 额度定口径：只走手机本地，不经守护代读
**2026-11-14 b.ai 额度定口径：只走手机本地，不经守护代读**：用户报"用移动网络看不到 b.ai 额度、连上局域网 WiFi 就能看"。根因不是上限/密钥，而是那条路**写死了局域网代理**——`provider_credentials` 下发的 `proxy{host,port}` 是这台 Mac 的局域网地址（quota_relay 8899 或 Clash 7897），手机在蜂窝网根本到不了，所以出门必然失败。曾试过加 `GET /api/v1/quota/balance` 让守护兜底代跑，用户明确否决（"只走手机，也就是本地访问"），守护侧那条端点连同 openapi、`/help` 自述、接口词典、模块表、测试一并回滚，路由计数回到 94。App 侧现在只有两条路：① 本机有同 /24 的 site-local IPv4 且 `proxy.open` 才借局域网代理（`sameLan()` 的前置判定是必需的，否则移动网络下白等 15 秒代理连接超时）；② 否则直连，手机自带代理/VPN 时能通，没有就如实显示 `proxyUnavailable`（卡面 Unproxied 药丸）。**移动网络读不到是物理限制，不是 bug**，不要再往守护端加代跑。折算仍只在 App 的 `QuotaDirect.creditsOf` 一处。

<!-- claim: id=C-b96ae0 kind=rule since=2026-11-15 links=- -->
### 2026-11-15 Command Code（GOAT）接入，额度页第三张卡
**2026-11-15 Command Code（GOAT）接入，额度页第三张卡**：用户订阅 Command Code GOAT（$10/月）并要求只用 DeepSeek V4.1 Flash 一个模型、卡面不显示描述文字。opencode 侧 **provider id 必须避开 `commandcode`**——内置目录同名（env `CMD_API_KEY`、92 个模型），同名就会把 92 条全撑进列表；做法是 `disabled_providers: ["commandcode"]` 屏蔽内建 + 自建 provider `cmd`（name `Command Code`，baseURL `https://api.commandcode.ai/provider/v1`，密钥走 `{env:COMMAND_CODE_API_KEY}`）只挂 `deepseek/deepseek-v4.1-flash`。密钥库 `llm` 条目、opencode provider、模型库供应商三处 id 统一为 `cmd`（`provider_api_key('cmd')` 才取得到），`model_catalog._PROVIDER_NAMES` 加 `'cmd': 'Command Code'`。额度接口全在 `https://api.commandcode.ai/alpha/*`（命令行 `/usage` 同一对）：`billing/credits` 给 `fiveHour/weekly` 的 used·cap·resetAt(ms) 与 `credits.monthlyCredits`（剩余），`usage/summary` 给 `totalMonthlyCredits`（本计费周期已用），月度总数只在"已用+剩余"现算，**不抄上游套餐档位表**（会随活动漂）。守护只多下发一个 `CMD_API_BASE`（`GUARD_CMD_API_BASE` 可覆盖）的 host，App 自己拼 `/alpha/*`。卡面三段 5 小时/本周/本月只报「已用% + 重置时刻」，与 OpenCode Go 同一种读法，不折算金额、不写小字。

<!-- claim: id=C-3de0a7 kind=rule since=2026-11-15 links=- -->
### 余额页版式（2026-11-15 用户定稿）
**余额页版式（2026-11-15 用户定稿）**：照 opencode.ai 控制台用量页——单列分段列表，段标题＝供应商名 + 状态胶囊，段内每行两行（上行「标签 + 右侧重置时刻」、下行「细进度条 + 右对齐等宽百分比」），行间发丝线，无卡片框、无内嵌色块。手机单列、平板（≥600dp）三段并排三列（`GuardBreakpoint.tablet`，单段 720dp、三列总宽 1080dp）。**描述信息一律不显示**：段标题下不放小字（原来那句"Go 订阅 · 百分比为已用量"已删），行右侧只放重置时刻或金额，不写"周重置""总额"这类前缀。b.ai 只报余额一行，「已用」行与总额小字都删掉。
