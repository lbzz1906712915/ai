---
name: 东财 push2 路径级拦截
description: 东财 push2 部分路径被上游拦截、空回包 rc=52 先做路径对照再怀疑程序
aliases: 东方财富, 东财, push2, 取数拦截, rc52, 空回包
type: feedback
scope: global
layer: archive
created: 2026-11-17
updated: 2026-12-16
---

<!-- claim: id=C-1b957e kind=fact since=2026-11-17 links=C-54bb3d -->
### rc=52 空回包先按「路径级拦截」判，不要先怀疑程序或网络
**rc=52 空回包先按「路径级拦截」判，不要先怀疑程序或网络**：`push2` 的 `stock/get`、`ulist.np/get`、`push2his` 的 `kline/get` 从本机请求会直接空回包（curl rc=52，约 0.1 秒断连），换 IP、换 UA、加 Referer 都无效；同一主机同一时刻 `clist/get`、`push2ex`、`datacenter` 全部 200。

<!-- claim: id=C-54bb3d kind=judgment since=2026-11-17 links=C-1b957e -->
### 受影响：ETF 份额、单只估值、主力资金、日 K、板块资金流等一切走 push2…
受影响：ETF 份额、单只估值、主力资金、日 K、板块资金流等一切走 push2 的取数。腾讯口径的实时报价不受影响。

**Why:** 这类失败表现为「整批符号全挂」，很容易被当成自己的程序或网络问题去改代码、重试、换代理，实际是上游风控；先做同主机分路径对照，一次就能定位。零星 rc=52 的部分失败往往是同一原因的早期征兆。

**How to apply:** 出现 rc=52 或空回包时，先在同一台机器上分别请求一条可用路径与失败路径做对照，再决定是改代码还是换数据口径；实时价改走腾讯口径，历史与份额类先降级或停任务，别反复重试同一路径。
