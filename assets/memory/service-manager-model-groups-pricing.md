---
name: service-manager-model-groups-pricing
description: 守护模型页分组只留国产三家（本地写死名单，2026-11-10 加过腾讯混元同日撤回）、余额页加 OpenCode Go 周月额度、模型选择标纯数字价
type: project
scope: global
created: 2026-11-06
updated: 2026-11-10
---

2026-11-06 用户定案的三件事，落点都在守护与守护 App：

1. **模型分组可见名单本地写死**：用户在 OpenCode 网页版关掉了一批模型分组，但那份开关状态本地读不到（引擎 `/config`、`/api/model`、`~/.local/share/opencode/opencode.db` 三处都没有分组级 enable/disable 字段），去网页端每次抓取不成立。改为守护侧写死名单：`guard/config.py` 的 `OPENGO_VISIBLE_VENDORS = ('alibaba', 'zhipuai', 'deepseek')`（千问 / 智谱 GLM / DeepSeek 三家国产）。**名单粒度是厂商 key，不是模型 id**——上游新增同厂商模型自动出现，新增别家厂商默认不显示，要放行就加一条 vendor key。**2026-11-10 用户加腾讯混元**：名单扩为 `('alibaba', 'zhipuai', 'deepseek', 'tencent')`，上游 Go 目录的 tencent 组当场出现 `hy3 / hy4-preview / hy4` 三条，hy4 的 Go 定价原样透出 0.834 / 2.501 / 缓存读 0.042（USD/百万 token，等于腾讯刊例 ¥6/¥18/¥0.3，Go 这条通路没有五折；五折在腾讯云 TokenHub 与 b.ai 侧）。改动只落在 `config.OPENGO_VISIBLE_VENDORS` 一行，`guard/control.py` 的 `/help` 自述同步改口径，守护重启才生效。**同日撤回**：用户看过单价即要求删掉，名单回到三家；留档的口径是 hy4 与 hy4-preview 输入 0.834 / 输出 2.501 / 缓存读 0.042，hy3 只有 0.14 / 0.58 / 0.035 但 DeepSWE 仅 28.0（在用的 GLM-5.3-Flash 是 63.4），贵档不划算、便宜档能力不够，所以要放行随时往名单加回 `'tencent'` 一条即可，不必重新勘查。
2. **余额页加 OpenCode Go 卡**：守护 `GET /api/v1/providers/credentials` 多下发一家 `opencode-go`（base + apiKey），额度页那张家由手机直连上游 `/inference/go/v1/usage`（口径见 `opencode-go-inference-api-notes`），卡面显示周额度、月额度、滚动窗口三段"已用% + 重置时刻"，沿用既有的先回包先渲染骨架。额度页共四张卡：TokenHub / b.ai / 元衡 / OpenCode Go；`deepseek` 只下发 key、不做卡。
3. **模型选择标价格**：`GET /api/v1/models` 里 OpenCode Go 的模型条目多一个 `pricing` 字段（上游 `cost` 原样透出：`inputPerMillion` / `outputPerMillion` / 缓存读写价 / `hasTimeMultipliers`）。App 弹窗行在模型名下标一行纯数字「输入-输出」（如 `0.15-0.6`、`2-6`），**不带单位、不带文字**（用户嫌"$ 入/出 每百万 token"不直观）；上游没给 `pricing` 的模型那一行不出现，绝不按名字猜价。OpenCode Go 分组的模型行**不显示英文 description 小字**，模型库分组照旧显示。
4. **模型库分组现状**：`deepseek-official`（DeepSeek 官方，用户自配的 api.deepseek.com）经确认不属于 OpenCode Go，同日按用户要求整组删除；模型库只剩 `bai` / `meta` / `tokenhub-gpt` 三家。守护接口有"每组最后一个启用模型不能关/删"的硬线，整组删除只能走 `model_store.replace_provider(provider, [])` 这一层。

5. **Free 分组（2026-11-08 用户修订第 1 条）**：引擎内置免费目录重新可见，单独成 Free 分组（id=opencode-free、name/group=Free），且同样只收国产三家。**免费判定只认 id 的 `-free` 后缀**——内置免费目录里混着同 id 的收费模型（deepseek-v4.1-flash、qwen3.8-flash 无后缀版都在其中， OpenGo 上游给它们标价 0.15/0.5 起），只按厂商前缀收会把收费模型误进 Free 组；厂商归属按 id 前缀查 `config.OPENCODE_FREE_VENDOR_PREFIXES`（deepseek/glm/qwen→deepseek/zhipuai/alibaba）。实测免费档只有 `deepseek-v4.1-flash-free` 与 `glm-5.3-flash-free` 两条（qwen 没有免费版，mimo/iceman/inkling 非三家不进组），测试钉在 `test_model_catalog.py::test_free_group_keeps_only_domestic_three_vendors`。**2026-11-10 复核**：内置免费目录实测只有 deepseek/glm/iceman/inkling/longcat/mimo/minimax 的 `-free` 条目，Go 目录里混元也没有免费档，所以混元进的是 OpenGo 分组、不进 Free 组，`OPENCODE_FREE_VENDOR_PREFIXES` 不加 `hy` 前缀（没有免费档就不进组，不猜）。
6. **Free 档时的余额卡（2026-11-08 用户定案，同日两次纠偏后定稿）**：当前聊天选用的模型是免费档（Free 分组 / OpenCode 通道 `-free` 后缀）时，**工具页/首页那张聚合余额卡**（`MainActivity.kt` 的 `refreshBalanceCard`）在进各家余额数据流**之前**就拦下，卡面描述区只写「免费」两个字（不带其他文字），`body.tag="ok"`——不走 `QuotaDirect`（走去拿余额会回「没有这家的额度口径」闪在卡上，第一次上线就踩过）。OpenCode Go 卡面其余口径不受影响：**额度页里那张 Go 订阅明细卡（`paintQuotaRow`）保持原样**照常显示；切回收费分组时聚合卡走正常各家余额。免费判定 `isFreeChatModel()`（认 `-free` 后缀与 `opencode-free` 分组），守护端无接口变更。

**Why:** 网页版的分组开关没有任何本地可读的落点，继续追求"跟随网页端"就会退化成每次人工去网页端抄一遍；用户明确选择"本地写死名单"。价格与配额都属于上游已有的现成事实，端上只做透传与简化显示，不另建第二份口径（模型清单本身仍不落盘、10 分钟缓存现取）。

**How to apply:** 再遇到"某个上游客户端的开关本地读不到"时，先实测确认没有落点（配置端点、API、本地库三处都查过），再和用户确认要不要本地写死，不要默默加同步脚本。改这份名单只动 `config.OPENGO_VISIBLE_VENDORS`，别在 `model_catalog` 里再写一层过滤。展示上游数字时优先原样透出（价格给纯数对、配额给百分比），要简化就减掉文字，不要折算或猜值。
