---
name: project-service-manager-app-conventions
description: 守护 APP（DSHServiceManager）用户确认的机制约定：词典放守护 /help、通道三色、按钮三档统一语义
type: project
scope: global
created: 2026-09-09
updated: 2026-09-10
---

**Fact:** 守护 APP 用户确认的机制约定：
1. 接口中文名翻译不放 APP 内置字典，由守护程序 `/help dict` 提供词典，APP 日志行按词典动态翻译（practice 的斜杠路径、工具服务的 Memory→"记忆"等都走词典）。
2. 接口类型后带通道标识，三色区分：隧道=琥珀、局域网=绿、本地=灰（用户要求局域网与隧道颜色必须不同）；类型列要留出空间不被隧道行挤压。
3. 按钮统一三档语义（2026-09-09 用户嫌旧椭圆按钮丑，要求按主题重做）：`btn_primary` 压暗钢蓝实心 #3A7FA8+accent_ink 深字（加入/分析/签到/确定；用户两次点名"天蓝扎眼睛/普通按钮更深"后从 accent #83C9F4 调暗，accent 色值本身只留给文字/边框）、`btn_quiet` 近黑深底 #0B1218+border 描边、语义色在文字（启动/停止/重启/取消）、`btn_danger_soft` red_soft 底+红字（删除确认）；统一 11dp 圆角、按压=提亮一档，oval/方角/胶囊混用时代结束，别再引 `bg_button`/`btn_accent`/`bg_round_button`（已删）。
4. 按钮加载态规范（用户定稿"整个按钮的文案变成一个旋转的加载动态效果"+"放到按钮的中心位置居中"）：禁止整钮 spin() 旋转，一律 `TextView.buttonLoading(true/false)`——清空文案，16dp `SpinnerDrawable` 画在 view overlay 正中（复合图元贴文字流居不了中；overlay 无下标访问，用 WeakHashMap 记引用再移除），颜色取按钮文字色、禁点，结束恢复原文；已覆盖低吸加入/分析/删除、签到、服务启动/停止/重启。整钮旋转只留给 ↻ 同步图标 chip。
5. 低吸分析判据框架（2026-09-10 用户认可按威克夫操盘法超短线完善）：分时级四判据按优先级 spring 弹簧假破位（破位≥15分钟的前低后10分钟内收回+破位段量≥1.2×均量=洗盘，good）> upthrust 上冲回落（缩量冲上分时均价≥0.5%后跌回且现价仍在均价下方，warn）> st-pass 二次测试（贴日内低点≤1.2%不破+回踩段缩量，good）> no-supply 供给枯竭（近20分钟下行均量<前段0.85×，watch）；量比/均价规则兜底；低吸参考带=日内低点~分时均价。全部状态描述非买卖指令。
6. 接口输入输出按字段渲染成网页式结构，不直接抛原始 JSON；历史记录没有输入输出时不显示展开入口，也不加括号说明。

**Why:** 2026-09-08 APP 多轮迭代中用户逐条确认：词典集中放守护可随 /help 更新、APP 不用发版；通道三色让用户一眼分清流量走哪条链路；按钮椭圆被点名"太丑"，视觉资产必须跟着主题黑底冰蓝体系走。

**How to apply:** 迭代该 APP 或同类运维界面时：新增接口先补守护词典而不是硬编码中文；通道/链路标识沿用三色语义；新按钮从 btn_primary/btn_quiet/btn_danger_soft 三档里选，主操作字色配 accent_ink，异步按钮加载态一律 buttonLoading() 别整钮转；改类型列时验证手机单列布局下不被换行挤压。
