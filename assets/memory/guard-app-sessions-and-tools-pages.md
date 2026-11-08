---
name: guard-app-sessions-and-tools-pages
description: 守护 APP 端会话页、工具页与模型页的行为契约——默认打开最近会话、外部删除自检、只看最近三轮、工具清单重绘、模型与余额入口位置
type: project
scope: global
created: 2026-10-28
updated: 2026-11-08
---
**会话页**：聊天页首次成功拿到会话清单后，按守护端更新时间倒序自动打开最近一条；加载期间用户若已选新对话或其他会话，不得被迟到的首包覆盖。打开会话（点会话 chip、刚进 APP 自动打开）要直接滚到最新一条（`scrollToBottom(force=true)`，force 路径再 post 一次保证布局完成后落底），平时流式刷新不硬拽、用户往上翻时不被打断。**跟随=锁存开关（2026-11-08 用户定稿为机制，本段为唯一口径）**：跟随开关 `followOn` 锁存——只要列表到最底部（`canScrollVertically(1)` 再无向下残量）就打开，只有用户手动向上滑（`dy<0`）才关；流式中每班/到底即被 `scrollBy(0, Int.MAX_VALUE)` 大额自钳到该帧滚动范围真底。**禁止再走"量气泡底缘 gap"与"scrollToPosition 顶对齐"两跳**：量 gap 与落滚之间内容又长一截、钳位永差一截到不了真底（canScroll 残留 true），后续每班被误判"用户不在最底"而停摆——"只有第一次跟得上"就是这个根因；顶对齐还会甩动视口、打断滚动手势。打开会话（force）、浮标「到底」按钮、`selectSession`/`resetToNewSession` 都把开关重新置开。**流式滑动卡顿（2026-11-08 晚实测修复）**：`requestFlush` 不再无差别画全部——视口外的流式行不通知（滚回来重绑时正文取的就是最新值），工作过程抽屉整行绑定贵、隔一班（240ms）才刷且只在视口里刷；信息流窗按 tag 增量补行，错过一两班不丢内容（`flushTick % 2`）。**渲染占位防重复提交（同日用户报"渲染完成的还重复渲染"）**：Markwon 渲染提交按 `mdSrc` 身份**先占位**——同一条消息在渲染排队/在跑期间再滚入视口的绑定直接贴纯文本、不再重复提交 executor 重解析（旧版每次绑定都重新排队，长文反复解析是掉帧大头）；解析完成落 `mdRendered` 缓存，失败清 `mdSrc` 占位、下次滚回来重试一次。**流式分段渲染（2026-11-08 用户定稿）**：进行中的回复把正文按 `\n\n` 切段，**每完成一段就渲染一次并钉死**（`paraCache` 段索引→(源文本,结果)），ticks 只更新未完成的段尾（`chat_text`）——流式 assistant 行转竖排，段容器 `chat_stream_box` 置于段尾前，非流式绑定一律清空收回（防复用污染）；完成段不参与任何后续渲染，滚动重入纯贴缓存；段渲染在绑定线程同步做（一次最多新完成一段、体量小可接受）、失败贴纯文本一样缓存不重试；收尾整条消息仍整机渲染一次落 `mdRendered` 大缓存。`bindStreamRow` 必须先于 adapter 定义（binder 与 payload 分支都直接调，局部函数前向引用编译错实测踩过两回）。同场归入跟随开关机制：滑到最底不开关、上滑关开关（见上段"跟随=锁存开关"）。**收尾落底（同日用户报）**：收尾时列表尾部追加「已结束」标记行，其高度要等下一轮 layout 才进滚动范围，本帧钳位会差一行——`scrollToBottom` 钳位后 post 一跳再钳一次，把标记行落满。**滑动文字轻微闪烁（2026-11-08 用户报告修复）**：流式每 120ms `notifyItemChanged` 全量 rebind 会触发 `DefaultItemAnimator` 的 change 交叉淡出淡入动画，旧帧新帧叠影成"文字闪烁、帧率低"的观感——修法是 `itemAnimator` 关 `supportsChangeAnimations` 且 `changeDuration=0`（插入/移除动画照留）；根子上全量 rebind 来自无 payload 的变更通知，后续若再动刷新链路优先补 payload 局部更新——**2026-11-08 当日落地**：流式刷新一律带 `payload="stream"`，adapter 走 `onBindViewHolder(payloads)` 分支，续写中的 assistant 长正文行只更新正文一格文本，重绘开销不再随气泡变长线性涨；process 行（工作过程抽屉的计数与信息流推进靠整行绑定）在 payload 分支回退整行绑定，它的分组解析有缓存、整行重绑是廉价的。**「加载更早」（2026-11-08 用户拍板落地）**：历史不再是 3 轮封顶——守护 `/api/v1/bridge/session` 加 `roundPage=k` 参数（配 `rounds=N`，回往前第 k 页 N 轮切片，回包带 `olderMessages`=切片前剩余条数与 `hasMore`），端上顶层纯提示行换成可点的「加载更早（还有 N 条）」loadmore 行（文字带剩余数），点击翻一页，回包整块前插用 `notifyItemRangeInserted` 保持阅读位置不跳变（先插新页再摘旧提示行，两步都是位置通知）；`histRounds` 记已装轮数，静默回填按 `histRounds` 取史、打开会话与 `resetToNewSession` 都回 3；流式中不打扰。守护切片实现两点钉死：切片直接从 msgs 上取、禁止先把 msgs 置空再切（先置空则切片恒空，实测踩过）；页码超出剩余轮数回空页。历史按"最近 N 轮"取（`rounds=3` 初载），回包带 `totalMessages`，提示行用 totalMessages 算，别端上拉全量再裁。会话被别处删掉后点开，守护回 404「会话不存在」，App 认这个错直接回"新会话"状态、不摆红色报错条。

**会话被外部删掉要自检**：App 只认"自己发的删除"这一条路径，别的动作（定时提炼、清理、归档）删掉会话文件后界面不会自动知道，chip 和消息会一直挂着。修法：`loadSessions` 拿到清单后核对当前会话还在不在，**连续两次都不在**才认定真被删（避免刚建好、还没落进清单的会话被误判），认定后走 `resetToNewSession()`（清消息、清气泡/抽屉引用、回到"＋ 新对话"选中态），和本地长按删除走同一套清场；正在流式时先记下（`sessionGonePending`），等这轮收尾再清，不打断正在写的界面。任何"别处会改会话清单"的动作都要在端上留这条自检路径。

**长按删除与一次性浮层**：长按会话 chip 弹"删除"小气泡（PopupWindow，红字＋危险描边 `bg_delete_bubble.xml`），点一下即删、不做二次确认；删掉当前会话则清空回"新会话"。气泡必须单例引用（新气泡先 dismiss 旧的）＋一次性触发守卫，`deleteSession` 按 sid 在途去重，成功后先从本地列表摘除再刷新。删除类接口一律幂等——目标状态已达成就回 200 加布尔标记，不要用 404 表达"已经是这样了"；缺 id 报 400、删除动作本身失败报 502。

**提炼专用会话删自己＝成功**：守护定时提炼（`pi_distill.py` 的 pi-session-distill 专用会话）按"台账记了本班条目即判成功"，展示文案是"提炼完成（专用会话删掉了自己、回包中断属正常），台账已记本班 N 条"，不显示成失败；App 定时任务卡按 lastOk 显示"成功"。"成功但过程有瑕疵"的结果按成功展示，别让报错盖住真实产出。

**工具清单与加载态**：工具清单返回后必须同时重绘首页宫格和已打开的工具分组页——异步清单不能只刷它的原始入口，所有由同一数据源构建的已打开页面都要订阅回包重绘、页面销毁时解绑引用。加载提示必须是**独立的加载视图**（`view_loading`），不能塞进宫格/列表里当一行子 view（否则页面重建出现"卡片是新的、提示行还是旧的"残留）；改成独立加载位与数据区成对开关，宫格按登记制维护——清单回包时把所有还活着的宫格一起重画，页面销毁时注销。成功/失败回包都要移除旧提示并呈现数据或明确失败原因，离页时释放分组页列表引用。

**工具区重排（顶部核心坞）**：`guard/tool_manifest.py` 前四条（files/quota/api_docs/schedule）带 `'core': True`，`GET /api/v1/tools` 原样返回该字段，App 按字段分流，继续守"清单驱动、App 零硬编码"。`page_services.xml` 有 `LinearLayout#core_tools_dock`（bg_card 圆角 14）＋ `GridLayout#core_tools_grid`（columnCount=4），核心坞格＝42dp 图标块 + 11sp 名称 + 9sp 副标题，`paintToolGrid` 跳过 core=true；原「常用工具」标题改为「扩展工具」。GridLayout.LayoutParams 必须两个 Spec 参数（`spec(行), spec(列)`），单参数会编译报 "actual type is Spec! but LayoutParams! was expected"；整行占满用 `spec(0), spec(0,4)` ＋ width=MATCH_PARENT。守护改了 `tool_manifest.py` 必须重启守护（launchd com.guard.daemon）。

**模型与余额的入口位置**：聊天页左上角的模型 chip 与弹窗已撤掉——会话列表直接顶到页面第一行，右侧「＋ 新对话」固定，横向滚动区只占按钮左侧、不能盖住按钮，会话列表右缘加一条渐隐过渡。模型选择移到工具页原「额度」入口（现名「模型」）：页内列供应商分组卡，点卡进模型弹窗，点一行即选中（无开关）；首页 Mac 指标下方新增一条全宽长条「模型」，显示已选模型名与分组，点整条进模型页；「模型」入口带 `homeStrip` 不进工具宫格。余额拆成独立页（`tool_manifest` 加 `client=balance` 的 core 条目，核心坞第 3 格，图标 `ic_tools_wallet`），只渲染 TokenHub/b.ai/元衡/OpenCode Go 额度卡，点卡不再弹模型（`page_models.xml` 与 `page_tokenhub_quota.xml` 各归各）；核心坞条目多于一行时按 `GridLayout.columnCount` 换行。发起对话时选中的 provider/model 一定随请求带上，守护按别名表翻成引擎侧 provider 再 `set_model`，端上不认引擎命名；换模型后下一发立即用新选择。模型页供应商卡用触摸位移阈值区分点按与滑动，左滑不再误弹模型选择。

**首页服务卡顺序**：App 首页服务卡顺序改 `MainActivity.fixed` 一处即可，守护侧 `/status` 顺序靠 `FIXED_SERVICES` 顺序同步。

**Why:** 会话被定时提炼删掉后界面一直停在一条已不存在的会话上，看着像"删不掉"，点发送还会打到一条没了的会话；加载提示行残留在重建后的宫格里；模型选择入口散在聊天页与额度页两处，两页清单不一致时端上就没有单一真相源。

**How to apply:** 端上展示会拉的东西默认按"最近 N 轮"裁，接口支持服务端裁剪就别端上拉全量；打开会话默认定位到最新一条。清单驱动的东西只改守护清单＋重启守护，App 端不硬编码清单。架构与端点见 service-manager-chat-bridge，流式与终态见 service-manager-chat-stream，页面与组件契约见 guard-app-interaction-contract。
