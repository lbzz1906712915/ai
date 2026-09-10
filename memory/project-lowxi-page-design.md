---
name: project-lowxi-page-design
description: 守护 App「低吸」页设计定案：自选存守护侧 SQLite 走接口增删、点行载行情、分析按钮出量能结论
type: project
scope: global
created: 2026-09-09
updated: 2026-09-10
---

**Fact:** 低吸页三层结构（用户对旧"输入代码+查询"设计点名"设计完全没有逻辑"后重做）：
1. 自选列表 = 守护侧 SQLite（~/.dsh/lowxi.db，只存代码），走 /api/v1/lowxi/stocks 增删查；顶部输入 6 位代码点「加入」POST，行右侧 × 点 DELETE；进场即查列表、回包快照就地刷新（无手动刷新按钮）。
2. 点行展开详情并自动抓实时行情（/v1/market?kind=quote&intraday=true），显示现价/涨跌幅/日内高低。
3. 「分析」按钮 → /v1/market?kind=lowxi-analysis：双层判定。**日线级优先（2026-09-10 用户方法论：判断低吸不只靠日内分时——下跌趋势中看量能是否衰减，量能极致缩量且 MACD 有反转趋势，才可以估计低吸区间）**：趋势=现价<MA20<MA60；量能衰减=5日均量/20日均量（≤0.5 极致缩量、≤0.75 衰减中）；MACD 反转=绿柱连缩≥3日/底背离（新低而 DIF 不新低）/DIF 上拐；三者齐→"低吸区间成立"（good），趋势+衰减+MACD酝酿→观察区，趋势+极致缩量无 MACD→预备区；低吸参考区=20日低点×1.05 上沿。分时级威克夫判据（spring/upthrust/st-pass/no-supply，详见 app-conventions #5）确认盘中时机，量比（近3分钟均量/全天分钟均量）兜底。全部状态描述非买卖指令。
分析口径在守护 scripts/market/lowxi_analysis.py（quote.py --intraday --kline 90 一次取齐）；旧 paintBottom（位置层/S1/S2/档位）已从 App 移除，盘中低吸结构信号仍可经 /v1/market?kind=bottom 获取。

**Why:** 2026-09-09 用户原话：加入常驻股票可增删、存数据库、用接口操作；点击自动获取当前信息，信息加载后点分析按钮，自动获取实时股价判断当日分时量能适不适合低吸。2026-09-10 用户补方法论：判断是否符合低吸不应仅靠日内分时，要考虑很多因素；更准确地说，判断下跌趋势时看量能是否衰减，量能极致缩量且 MACD 有反转趋势，就可以估计低吸区间。

**How to apply:** 再动低吸页时保持三段流（增删→行情→分析）；新增分析维度改守护侧脚本+market kind 注册，App 只渲染回包；量能结论永远标"状态非指令"。
