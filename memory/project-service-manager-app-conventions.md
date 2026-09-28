---
name: project-service-manager-app-conventions
description: 守护 APP（DSHServiceManager）用户确认的机制约定：词典放守护 /help、通道三色、按钮三档统一语义
type: project
scope: global
created: 2026-09-09
updated: 2026-09-26
---

**Fact:** 守护 APP 用户确认的机制约定：
1. 接口中文名翻译不放 APP 内置字典，由守护程序 `/help dict` 提供词典，APP 日志行按词典动态翻译（practice 的斜杠路径、工具服务的 Memory→"记忆"等都走词典）。
2. 接口类型后带通道标识，三色区分：隧道=琥珀、局域网=绿、本地=灰（用户要求局域网与隧道颜色必须不同）；类型列要留出空间不被隧道行挤压。
3. 按钮统一三档语义（2026-09-09 用户嫌旧椭圆按钮丑，要求按主题重做）：`btn_primary` 压暗钢蓝实心 #3A7FA8+accent_ink 深字（加入/分析/签到/确定；用户两次点名"天蓝扎眼睛/普通按钮更深"后从 accent #83C9F4 调暗，accent 色值本身只留给文字/边框）、`btn_quiet` 近黑深底 #0B1218+border 描边、语义色在文字（启动/停止/重启/取消）、`btn_danger_soft` red_soft 底+红字（删除确认）；统一 11dp 圆角、按压=提亮一档，oval/方角/胶囊混用时代结束，别再引 `bg_button`/`btn_accent`/`bg_round_button`（已删）。
4. 按钮加载态规范（用户定稿"整个按钮的文案变成一个旋转的加载动态效果"+"放到按钮的中心位置居中"）：禁止整钮 spin() 旋转，一律 `TextView.buttonLoading(true/false)`——清空文案，16dp `SpinnerDrawable` 画在 view overlay 正中（复合图元贴文字流居不了中；overlay 无下标访问，用 WeakHashMap 记引用再移除），颜色取按钮文字色、禁点，结束恢复原文；已覆盖低吸加入/分析/删除、签到、服务启动/停止/重启。整钮旋转只留给 ↻ 同步图标 chip。
5. 低吸分析判据框架（2026-09-10 用户认可按威克夫操盘法超短线完善）：分时级四判据按优先级 spring 弹簧假破位（破位≥15分钟的前低后10分钟内收回+破位段量≥1.2×均量=洗盘，good）> upthrust 上冲回落（缩量冲上分时均价≥0.5%后跌回且现价仍在均价下方，warn）> st-pass 二次测试（贴日内低点≤1.2%不破+回踩段缩量，good）> no-supply 供给枯竭（近20分钟下行均量<前段0.85×，watch）；量比/均价规则兜底；低吸参考带=日内低点~分时均价。全部状态描述非买卖指令。
6. 接口输入输出按字段渲染成网页式结构，不直接抛原始 JSON；历史记录没有输入输出时不显示展开入口，也不加括号说明。
7. 连接路由局域网优先、隧道兜底（2026-09-14）：`controlUrls` 局域网地址在前、隧道在后，`probeBase()` 按序探通即选、局域网成功绝不被更快隧道抢走。但冷启动一旦落到隧道就锁死是 practice 壳翻过车的老坑（见 feedback-practice-shell-lan-reroute），本 APP 同步补防：隧道在身时请求网络异常 catch 里 `executor.execute{reprobeLan()}`、onResume 若 `resolvedBase==tunnelBase` 主动补测；`reprobeLan` 用 `lastLanReprobe` 15 秒去抖防风暴，重新 `probeBase` 探通则把 `resolvedBase` 切回局域网。局域网 IP 当前为 192.168.1.65:8888（直连 HTTP 200），过期会让"优先"形同虚设，换网环境需同步这个地址。
8. 底部 dock 两键（服务/工具）一律走 `goTab(index)`：**先 `popOverlays()` 把浮在 pager 之上的子页面摘掉，再 `setCurrentItem`**。只调 `setCurrentItem` 等于在覆盖页背后换了一页——dock 画在最上层看得见、页也真换了，用户看到的就是"点菜单没反应"（2026-09-20 定时/额度/行情三键就是这个病）。2026-09-26 dock 从五键收成两键，额度/行情/定时/文件改成「工具」页里的入口卡，全部作为子页面挂覆盖层。`pageNames` 数组是 pager 主页身份的唯一真相源，dock、`OnPageChangeCallback` 与底栏高亮共用，不许两处各写一份；退场必须把 `pager.isUserInputEnabled` 恢复 true，否则横滑永久失效。
9. 额度页 TokenHub 那张卡**只留周额度，不显示月额度**（2026-09-20 用户要求，`quota_month_block` 已连同绑定一起删）：旧实现里"月额度"那行的数字与进度条就是上方总额度（已用/总额）的复制，同一屏讲两遍只让人以为是另一个周期口径。上游字段照旧返回，只是不渲染。
10. `showDialog(content)` **只构造不显示**：调用方接完控件必须自己 `d.show()`。漏掉这句时点击链路全跑通（请求都发了）但屏幕毫无反应，而回包回调里 `if (!d.isShowing) return` 还会把错误一起吞掉，看起来就像"功能完全没接上"（2026-09-20 定时任务执行情况弹窗踩过）。
11. b.ai 那张卡的「今日消耗」是**差值**，不是上游给的用量（2026-09-22 用户要求列出今日金额）：b.ai 的 HTTP 节点只放行推理路径与 `/v1/balance`，回包里只有余额、没有任何用量字段（`/v1/usage`、`/v1/dashboard/billing/usage`、`/v1/user/self` 等一律 403），所以"今天花了多少"只能拿**当天最早一次余额**减当前余额。守护侧每天 0 点由定时任务 `bai_baseline` 读一次余额记成当天基线（`~/.dsh/bai-quota-baseline.json`，一 path 两方法：`GET /api/v1/quota/baseline` 读、`POST` 补锚）；App 进额度页读到余额时顺手 POST 报一次，守护**只在当天还没有基线时**落笔，已有就原样回它——晚到的值不许覆盖更早的，否则今日消耗会算少。补锚（`source=first-read`）或 0 点那班晚了半小时以上时，那行必须标「自 HH:MM 起算」，不许拿它冒充"一整天"；守护没响应或今天还没基线就不显示这一行（绝不编数），余额比基线高时显示「今日消耗 — · 余额比基线高」。折算口径只留一份：基线回包里的 `data` 是上游原样回包，App 用 `QuotaDirect.creditsOf()`（读实时余额的同一个派生）折算，守护不替它算。

12. 卡片流的卡间距只有一处实现：`flowGutter()`（`MainActivity`），卡片 XML 里不各写一遍。左右间距**按容器列数取**——手机单列 5dp（`card_gap_side`），平板多列 12dp（`card_gap_side_wide`）：多列时 5dp 只是每张卡各让 5dp，几张并排看着还是粘在一起（2026-09-22 用户两次反馈"定时任务卡片挨在一起"，第一次没编译进去、第二次是 5dp 太细）；底下统一 10dp。跨满整行的卡（`addWideFlowCard`）左右没有邻卡，仍用 5dp，免得整行卡从页边往里缩一圈。卡片自己写了边距就听卡片的（仪表格那种 5dp 紧凑格不被默认值顶开）。

13. 子页面只有一套返回实现（2026-09-26 用户点名"这些页面都属于子页面，返回时应该返回到父页面，一次性落地"）：所有浮在 pager 之上的页面（行情/额度/定时任务/文件/日志/隧道/Mac 进程/阅读器）统一由 `openPage(name, view, tab?, onLeave?)` 进 `overlays` 栈；返回只有一个动作 `popOverlay()`——退一层回到它的父页，页面自己**不再写返回的 setOnClickListener、也不再决定"返回该去哪"**。页头那颗返回按钮全局唯一 `res/layout/chip_back.xml`（`@+id/page_back`），由 `mount()` 自动接线，新页面只要 `<include layout="@layout/chip_back"/>` 就自带返回，漏 include 就是没按钮、很好查。系统返回/侧滑走同一个判断：有子页面先退一层（文件页正多选时先收选择态，不算一层）→ 栈空后工具页退服务页 → 服务页是根才允许 finish；旧实现按 `pageName` 逐页硬写去向，收成两页时漏掉的四页直接"返回=退出应用"，这类回归以后靠栈杜绝。页面自己的退场清理（日志断流、阅读器收键盘丢草稿）挂在**该层的 `onLeave`**，不由退场函数按页名猜。`paintTabs()` 只认主页面身份（services/tools），子页面归属底栏由栈里的 `tab` 带上（省略就继承父层）。

14. 底栏不再浮在内容之上（2026-09-26 用户点名"首页最下方的隧道卡没展示出来，底栏挡住了一部分"）：`page_shell.xml` 从"FrameLayout 里 dock 用 z 序盖住 pager"改成**上下分区**——上面 `FrameLayout(height=0dp, weight=1)` 装 pager 与覆盖层，下面放 dock，两者互不重叠。由此定死一条：**页面自己不许再留底部高度**，pager 页只留 16dp 呼吸（工具页那个 `paddingBottom=88dp` 猜值已删），覆盖层也不再写 `bottomMargin = tabsBar.height`（`mount()` 里那行已删）。留白只由壳层这一处决定，新页面不可能再被底栏挡；旧写法的必然结果就是"每一页各猜一个数，忘了猜的那页最后一张卡永远被吃掉一截"。

**Why:** 2026-09-08 APP 多轮迭代中用户逐条确认：词典集中放守护可随 /help 更新、APP 不用发版；通道三色让用户一眼分清流量走哪条链路；按钮椭圆被点名"太丑"，视觉资产必须跟着主题黑底冰蓝体系走。
**How to apply:** 迭代该 APP 或同类运维界面时：新增接口先补守护词典而不是硬编码中文；通道/链路标识沿用三色语义；新按钮从 btn_primary/btn_quiet/btn_danger_soft 三档里选，主操作字色配 accent_ink，异步按钮加载态一律 buttonLoading() 别整钮转；改类型列时验证手机单列布局下不被换行挤压。

**数据未加载先给骨架，不许急着下"不可用"结论（2026-09-14 用户确认）：** 任何列表/卡片页发起异步读取时，第一帧就渲染与真卡同外框的占位骨架（res/layout/view_quota_skeleton.xml + res/anim/skeleton_pulse.xml 呼吸动画），数据到一帧换一帧；红色"不可用/失败"胶囊只允许出现在**真实拿到过该条失败数据**之后。（2026-09-18 起守护侧额度缓存/失败降 TTL 那套已整体删除，额度改由 App 直连供应商，见 dsh-daemon-merge-plan；骨架纪律不变。）

**Why:** 2026-09-14 用户看到额度页加载瞬间直接呈现"不可用"，明确要求改成先骨架/加载态——空白或误报失败比慢更伤信任。

**How to apply:** 新页面接异步接口时照 quota 页模式：进函数先 removeAllViews + 挂 N 张骨架卡 + 发请求，回调里再 removeAllViews 渲染真数据；骨架宽度动画用 AnimationUtils.loadAnimation 复用 skeleton_pulse，不要每卡造动画。文字型 chip/胶囊同规矩：XML 默认值里禁止预写"不可用/未签到"这类结论（2026-09-14 修 Mac 指标卡与隧道页时踩到——deviceStates 初始占位串"正在读取监控指标…"被 metricValue 正则失配兜底成"不可用"，加载态被误判成失败），默认一律"读取中…"灰态，值等于"读取中…"时挂 skeleton_pulse 呼吸、拿到真值 clearAnimation；连接失败/解析失败分支必须显式把该卡标成真实"不可用"，不许永远假转"读取中"。

**开关未知态=禁用+呼吸，禁止用默认布尔值猜（2026-09-14 用户确认）：** 守护回包前所有 Switch 的状态真相是"未知"，本地态一律可空（autoRelaunch: Boolean?、DeviceCardState.discovered: Boolean?），null 渲染为 isEnabled=false + skeleton_pulse 呼吸 + 副文案"读取…"；读到真值 clearAnimation+alpha=1。守护在线但回包缺字段=旧守护落实为 false，不许永远呼吸；读取失败则静态灰化+文案标"读取失败"。加载中点击无效（`autoRelaunch?.let{...}`），服务卡启停按钮只在确认保活关闭时显示。
**Why:** 用户指出"未获取到的开关都显示关闭状态"同样是急着下结论——假"关"可能诱发误操作（比如误以为设备繁忙去点无线调试）。
**How to apply:** 新增任何跟随守护状态的开关时，初始态用 null 不用默认布尔；三态渲染（null 呼吸/真值正常/失败灰化）抄 paintAutoRelaunch。

**HyperOS 无线调试页无成熟直达，跳开发者选项定案（2026-09-15 真机+网络双重实测）：** 未调试的本机设备卡点击跳 `ACTION_APPLICATION_DEVELOPMENT_SETTINGS`；非本机卡绝不跳设置（跳的是本机页没意义）只 Toast 指引。禁止再试：`WIRELESS_DEBUG_SETTINGS`/`WIRELESS_DEBUGGING_SETTINGS` action（HyperOS 不解析）、`SubSettings + :android:fragment`（HyperOS 把 SubSettings 重映射：AOSP 类名 WirelessDebuggingDashboard 落设置首页=用户抱怨来源；真实类名 development.WirelessDebuggingFragment 也只回落开发者列表）、QS tile（BIND_QUICK_SETTINGS_TILE 不可外部启动）。SO 最高票结论一致：无公开 intent，社区变通=快捷面板 tile 长按。附带实测：该平板 adb 无线通道 `input tap/keyevent` 被 SecurityException 拒注入，adb 模拟点击不可用。
