---
name: fangcun-model-picker-folding
description: 模型显示白名单按当前连接的守机平台各取一份：Mac 保留 cmd DeepSeek 与 tokenhub M4，Windows lite 只放行 opencode-go/deepseek-v4.1-flash
aliases: 模型选择, 折叠栏, 模型分组, 额度窗口, 5小时窗口
type: note
scope: global
layer: active
created: 2026-11-24
updated: 2026-12-19
---

<!-- claim: id=C-a2304f kind=rule since=2026-11-25 links=C-3508e6 -->
### 模型选择改为悬浮面板平铺，不再用折叠栏
点顶栏模型名直接在模型名下方弹出悬浮面板：分组只占一行字，组名靠左、该组用量靠右对齐；下面平铺该组全部模型，模型行右侧放单价；点任一行即选中并收起，没有折叠/展开这一步，也不再跳模型页。

**Why:** 改判：原「抽屉式分组折叠、默认收起、点分组只展开」被 2026-11-25 用户新口径取代——「点击顶部的模型选择之后，就不要弹出抽屉了。直接在模型选择器下方弹出一个悬浮面板，将里面的所有模型平铺开，不再使用折叠栏，分组就用一行字，模型的用量放在字的右侧」。

**How to apply:** 模型选择器一律做浮层平铺；要收紧就缩面板宽度与行距，不要退回折叠栏或抽屉。

<!-- claim: id=C-3508e6 kind=judgment since=2026-11-24 links=C-a2304f,C-efe32f -->
### 模型额度只显示本周与本月
模型额度卡只给本周、本月两个窗口，不显示滚动活动窗口与 5 小时窗口。

**Why:** 用户原话「OpenClaw余额不再显示活动窗口 CommandClaw不再显示5小时窗口」。

**How to apply:** 余额与额度展示统一按周/月口径；新增渠道也别把短窗口塞回来。

<!-- claim: id=C-efe32f kind=judgment since=2026-12-08 links=C-3508e6,C-7f3a91 -->
### 渠道分组右侧一律显示「已用」百分比
模型选择面板里每个渠道分组右端的用量数字统一显示**已用**（(总额度−剩余)÷总额度），不显示剩余或余额百分比；新增渠道（如 TokenHub）按同一读法接进来。

**Why:** 改判：用户先要求「把余额百分比展示出来」，随后明确「tokenhub 分组显示已用余额」——与其他分组保持一致，读的是消耗而不是存货。

**How to apply:** 加分组先看其他组怎么读；额度取该套餐第一张卡的总额与剩余，算成已用百分比，别各写一套。

<!-- claim: id=C-7f3a91 kind=rule since=2026-12-13 links=C-a2304f,C-efe32f,C-d41b7c -->
### 模型只显示后缀短名
模型选择器与顶栏只显示型号短名（Flash、Pro、Ultra Fast），不显示完整 id，也不拿分组名占顶栏；同一分组内重名时前面加厂商名区分，分组名只在弹出面板里出现。

**Why:** 用户 2026-12-13 两次要求「名称只显示后缀，比如 fast」「直接展示模型后缀，而不是分组名称」。

**How to apply:** 新增渠道或模型先定短名；改名只改显示名不动 id；别把「DeepSeek V4.1 Flash Ultra Fast」这类全名塞回列表。

<!-- claim: id=C-d41b7c kind=rule since=2026-12-17 links=C-efe32f,C-3508e6,C-7f3a91,C-359bfd -->
### 渠道订阅到期时额度处显示「过期」
渠道订阅状态不是 active/trialing（如 past_due 欠费）时，余额页该渠道卡片、右上胶囊与模型浮层右端一律显示「过期」，不显示已用百分比；恢复 active 后自动回到百分比。

**Why:** 用户要求「额度展示那儿，到期了就显示过期」——到期后付费模型一律报余额不足，继续显示旧百分比会让人以为还有额度。

**How to apply:** 新增渠道沿用同一判定：只认 active/trialing 为正常，其余状态按到期处理。

<!-- claim: id=C-359bfd kind=judgment since=2026-12-19 links=C-d41b7c -->
### 模型显示白名单按「当前连着的守机平台」分开取
模型选择的显示白名单按**当前连接的后端平台**各取一份（`GuardChannel.activeDevice().platform`，守护自述的 darwin/windows，不是手机系统），不做全局一份：
- Mac：opengo-deepseek/deepseek-v4.1-flash、opencode-free/deepseek-v4.1-flash-free、cmd/deepseek/deepseek-v4.1-flash、tokenhub/MiniMax-M4。
- Windows lite：/api/v1/models 的 provider id 是 `opencode-go`（OpenCode Go）与 `opencode`（Personal），与 Mac 的分组 id 完全不同；Windows 端只放行 `opencode-go/deepseek-v4.1-flash`（普通版 Flash），同组的 flash-fast、Pro 与 opencode 的 Free 都不显示。

**Why:** 用户「在 Mac 端模型列表需要展示 Command Code 里面的 DeepSeek 普通版与 Tokenhub 里面的 M4 之前一直是有的」——白名单全局生效把它们一起藏了；2026-12-19 同一份白名单套到 Windows lite 上，分组 id 对不上，整张列表变空（用户「方寸APP的模型列表现在是空的 给我将 Open Code Go 的 DeepSeek Flash 模型展示出来，我只要普通版本的 Flash」）。

**How to apply:** 改白名单先确认当前连的是哪台守机、它的 provider id 是什么；新增隐藏规则只作用于对应平台，别用一个列表管两端。平台判断取连接后端而非设备 OS。
