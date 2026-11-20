---
name: guard-app-sessions-and-tools-pages（已退役）
description: 守护 App 会话清单、工具页与聊天流渲染口径——会话选择与等待态、工具宫格与核心坞、提问卡片逐题展开、结论只认本轮最后一条正文、运行中会话
aliases: 会话页, 工具页, 提问卡片, 多题, 选项, 聊天流, 掉帧, 水位罐
type: note
scope: global
status: archived
created: 2026-11-20
updated: 2026-11-20
---

> 2026-11-20 退役：这类开发经验属「代码里随时能查到」的实现细节，不进现行记忆；原文留档仅供取证，不作现行口径。



<!-- claim: id=C-b9a720 kind=rule since=2026-10-28 links=- -->
### 会话页：聊天页首次成功拿到会话清单后，按守护端更新时间倒序自动打开最近一条
**会话页**：聊天页首次成功拿到会话清单后，按守护端更新时间倒序自动打开最近一条；加载期间用户若已选新对话或其他会话，不得被迟到的首包覆盖。打开会话（点会话 chip、刚进 APP 自动打开）要直接滚到最新一条（`scrollToBottom(force=true)`，force 路径再 post 一次保证布局完成后落底），平时流式刷新不硬拽、用户往上翻时不被打断。

<!-- claim: id=C-d58ca4 kind=rule since=2026-11-08 links=- -->
### 跟随=锁存开关（2026-11-08 用户定稿为机制，本段为唯一口径）
**跟随=锁存开关（2026-11-08 用户定稿为机制，本段为唯一口径）**：跟随开关 `followOn` 锁存——只要列表到最底部（`canScrollVertically(1)` 再无向下残量）就打开，只有用户手动向上滑（`dy<0`）才关；流式中每班/到底即被 `scrollBy(0, Int.MAX_VALUE)` 大额自钳到该帧滚动范围真底。**禁止再走"量气泡底缘 gap"与"scrollToPosition 顶对齐"两跳**：量 gap 与落滚之间内容又长一截、钳位永差一截到不了真底（canScroll 残留 true），后续每班被误判"用户不在最底"而停摆——"只有第一次跟得上"就是这个根因；顶对齐还会甩动视口、打断滚动手势。打开会话（force）、浮标「到底」按钮、`selectSession`/`resetToNewSession` 都把开关重新置开。

<!-- claim: id=C-e8bbb0 kind=judgment since=2026-11-08 links=- -->
### 流式滑动卡顿（2026-11-08 晚实测修复）
**流式滑动卡顿（2026-11-08 晚实测修复）**：`requestFlush` 不再无差别画全部——视口外的流式行不通知（滚回来重绑时正文取的就是最新值），工作过程抽屉整行绑定贵、隔一班（240ms）才刷且只在视口里刷；信息流窗按 tag 增量补行，错过一两班不丢内容（`flushTick % 2`）。

<!-- claim: id=C-fc5074 kind=rule since=2026-11-08 links=- -->
### 收尾重建后的滑动闪烁（2026-11-08 用户报，录屏取证后定案）
**收尾重建后的滑动闪烁（2026-11-08 用户报，录屏取证后定案）**：平板端任务结束、上下滑动时"字体亮度闪"判定为**显示链路特性，不是软件渲染**——screenrecord 全片原生 45fps 逐帧行剖面对齐扫描（±100px 竖移补偿），滚动全程软件帧零闪烁（对齐后残差≤0.65、字亮像素数恒定）；最初"同内容相邻帧字形亮度 182→88 跳变"的证据是**未做几何对齐的像素比对假阳性**（编码混帧/局部滚动都会造出来），教训钉死：像素级取证必须先几何对齐再比亮度。旁证链：手机几乎察觉不到、平板大屏更明显、用户自判"屏幕素质"。缓解方向在显示端（调光方式/护眼/刷新率设定），App 侧无可下手的证据锚点；中途试过 `paint.isSubpixelText=false`+整数字号，A/B 无对照收益已回退。同日仍保留的有效件：`mdMemo` 渲染备忘录（全文指纹 key=长度:hash、accessOrder LRU 上限 60）——消息级缓存会被收尾/静默回填整表重建抹掉，备忘录按内容指纹跨重建命中，滚入即成稿不换体；渲染失败档原文，不再反复重试突换。**渲染占位防重复提交（同日用户报"渲染完成的还重复渲染"）**：Markwon 渲染提交按 `mdSrc` 身份**先占位**——同一条消息在渲染排队/在跑期间再滚入视口的绑定直接贴纯文本、不再重复提交 executor 重解析（旧版每次绑定都重新排队，长文反复解析是掉帧大头）；解析完成落 `mdRendered` 缓存，失败清 `mdSrc` 占位、下次滚回来重试一次。

<!-- claim: id=C-45a5eb kind=judgment since=2026-11-08 links=- -->
### 分段渲染防重复计算+班级让位（2026-11-08 晚用户报"进行中滚动仍掉帧"）
**分段渲染防重复计算+班级让位（2026-11-08 晚用户报"进行中滚动仍掉帧"）**：①滚动让位——**双保险判停**（同日用户确认单窗漏检后升级）：`list.scrollState != IDLE`（拖拽中/惯性收尾中不开班，盖住"按住没动、两次快滑之间"的空当）**或**最近 250ms 有过滚动事件（`lastScrollMotion` 判定）时 `requestFlush` 本班**不绑定不重排**，事件流后续再开班合并刷，静止即上；滚动帧与刷新帧不抢同一拍；②增量段边界——`bindStreamRow` 不再每班整段 `split`（大字符串全量复制成 GC 压力），改逐字扫双换行边界（零复制）只提新完成段与段尾；`paraSealed` 钉死段数单调记录，钉死段按索引直取缓存不重比较，段数回缩才清零；段尾文本没变不重设（同串 setText 也触发布局失效）。同场归入跟随开关机制：滑到最底不开关、上滑关开关（见上段"跟随=锁存开关"）。**收尾落底（同日用户报）**：收尾时列表尾部追加「已结束」标记行，其高度要等下一轮 layout 才进滚动范围，本帧钳位会差一行——`scrollToBottom` 钳位后 post 一跳再钳一次，把标记行落满。

<!-- claim: id=C-11fdff kind=rule since=2026-11-08 links=- -->
### 进行中滚动掉帧——破案定案（2026-11-08 用户实锤）
**进行中滚动掉帧——破案定案（2026-11-08 用户实锤）**：掉帧唯一根因＝**停止按钮 AnimatedVectorDrawable(ic_stop_pulse) 的无限脉冲动画**（运行中会话独占的逐帧 invalidate；点开别的会话滚动无恙，唯运行中会话卡，任务一结束即不卡）。用户定稿"运行中的会话所有无限循环动画一律静态化"：chip 圆点常亮/描边恒色、工作抽屉计数行静态、停止按钮取 AVD 首帧（start() 注释停用）、尾窗不闪光标。方法论：真机用户手指实测+用户一票否决式排除比合成手势快得多——用户报"方案都不对、其他会话顺、运行中才卡"直接指向运行中独占物。**随案回滚（成熟标准）**：为排查错误假设堆上的机器全部撤销——分段渲染整套（chat_stream_box 布局、bindStreamRow、paraCache/paraSealed 字段、六行钉死尾窗、光标三件套）、滚动让位闸（scrollState+250ms 双保险）与 lastScrollMotion、chipBreathAnim 列表；流式恢复恒刷（120ms 局部 payload 绑定、行高自然生长）。**保留的真修复**：滚动跟随三件（跟随=锁存开关、大额自钳底缘、收尾 post 补钳）、mdMemo 渲染备忘录（全文指纹 LRU60 跨重建命中）、加载更早、GestureGateLayout 竖滚锁、局部绑定与抽屉隔班重绘。历史口径中与此相抵者以上述定案为准。

<!-- claim: id=C-663c45 kind=rule since=2026-11-08 links=- -->
### 「加载更早」（2026-11-08 用户拍板落地）
**「加载更早」（2026-11-08 用户拍板落地）**：历史不再是 3 轮封顶——守护 `/api/v1/bridge/session` 加 `roundPage=k` 参数（配 `rounds=N`，回往前第 k 页 N 轮切片，回包带 `olderMessages`=切片前剩余条数与 `hasMore`），端上顶层纯提示行换成可点的「加载更早（还有 N 条）」loadmore 行（文字带剩余数），点击翻一页，回包整块前插用 `notifyItemRangeInserted` 保持阅读位置不跳变（先插新页再摘旧提示行，两步都是位置通知）；`histRounds` 记已装轮数，静默回填按 `histRounds` 取史、打开会话与 `resetToNewSession` 都回 3；流式中不打扰。守护切片实现两点钉死：切片直接从 msgs 上取、禁止先把 msgs 置空再切（先置空则切片恒空，实测踩过）；页码超出剩余轮数回空页。历史按"最近 N 轮"取（`rounds=3` 初载），回包带 `totalMessages`，提示行用 totalMessages 算，别端上拉全量再裁。会话被别处删掉后点开，守护回 404「会话不存在」，App 认这个错直接回"新会话"状态、不摆红色报错条。

<!-- claim: id=C-635871 kind=judgment since=2026-10-28 links=- -->
### 会话被外部删掉要自检
**会话被外部删掉要自检**：App 只认"自己发的删除"这一条路径，别的动作（定时提炼、清理、归档）删掉会话文件后界面不会自动知道，chip 和消息会一直挂着。修法：`loadSessions` 拿到清单后核对当前会话还在不在，**连续两次都不在**才认定真被删（避免刚建好、还没落进清单的会话被误判），认定后走 `resetToNewSession()`（清消息、清气泡/抽屉引用、回到"＋ 新对话"选中态），和本地长按删除走同一套清场；正在流式时先记下（`sessionGonePending`），等这轮收尾再清，不打断正在写的界面。任何"别处会改会话清单"的动作都要在端上留这条自检路径。

<!-- claim: id=C-d96d54 kind=rule since=2026-10-28 links=C-5badb9 -->
### 长按删除与一次性浮层
**长按删除与一次性浮层**：长按会话 chip 弹"删除"小气泡（PopupWindow，红字＋危险描边 `bg_delete_bubble.xml`），点一下即删、不做二次确认；删掉当前会话则清空回"新会话"。气泡必须单例引用（新气泡先 dismiss 旧的）＋一次性触发守卫，`deleteSession` 按 sid 在途去重，成功后先从本地列表摘除再刷新。删除类接口一律幂等——目标状态已达成就回 200 加布尔标记，不要用 404 表达"已经是这样了"；缺 id 报 400、删除动作本身失败报 502。

<!-- claim: id=C-0e92ba kind=judgment since=2026-10-28 links=- -->
### 提炼专用会话删自己＝成功
**提炼专用会话删自己＝成功**：守护定时提炼（`pi_distill.py` 的 pi-session-distill 专用会话）按"台账记了本班条目即判成功"，展示文案是"提炼完成（专用会话删掉了自己、回包中断属正常），台账已记本班 N 条"，不显示成失败；App 定时任务卡按 lastOk 显示"成功"。"成功但过程有瑕疵"的结果按成功展示，别让报错盖住真实产出。

<!-- claim: id=C-c5f6d9 kind=rule since=2026-11-11 links=- -->
### 输入框暂存跟会话走（2026-11-11 用户定）
**输入框暂存跟会话走（2026-11-11 用户定）**：聊天输入框里没发出去的字是"这个会话的暂存"，切换会话时同步切换——`draftBySession`（accessOrder LRU、上限 40 份）按会话 id 各记一份草稿（"新对话"态键用空串），`selectSession` 切走前 `saveDraft()`（此时 `currentSessionId` 还是旧的，必须在赋值前）、切入即 `restoreDraft()`（光标落尾部）；`resetToNewSession` 同款两步（被删会话那份留在 map 里不会再被翻出）。`send()` 清空输入框的同时 `clearDraft()`——发出去的话不再回填。草稿是页内内存态，不落盘（进程被杀不保）。注意 Kotlin 局部函数只能引用**先声明**的变量：saveDraft/restoreDraft 要放在 `currentSessionId` 声明之后，放在输入框取视图那一段会编译不过（Unresolved reference 实测踩过）。

<!-- claim: id=C-8875c9 kind=rule since=2026-10-28 links=- -->
### 工具清单与加载态
**工具清单与加载态**：工具清单返回后必须同时重绘首页宫格和已打开的工具分组页——异步清单不能只刷它的原始入口，所有由同一数据源构建的已打开页面都要订阅回包重绘、页面销毁时解绑引用。加载提示必须是**独立的加载视图**（`view_loading`），不能塞进宫格/列表里当一行子 view（否则页面重建出现"卡片是新的、提示行还是旧的"残留）；改成独立加载位与数据区成对开关，宫格按登记制维护——清单回包时把所有还活着的宫格一起重画，页面销毁时注销。成功/失败回包都要移除旧提示并呈现数据或明确失败原因，离页时释放分组页列表引用。

<!-- claim: id=C-da3739 kind=rule since=2026-10-28 links=- -->
### 工具区重排（顶部核心坞）
**工具区重排（顶部核心坞）**：`guard/tool_manifest.py` 前四条（files/quota/api_docs/schedule）带 `'core': True`，`GET /api/v1/tools` 原样返回该字段，App 按字段分流，继续守"清单驱动、App 零硬编码"。`page_services.xml` 有 `LinearLayout#core_tools_dock`（bg_card 圆角 14）＋ `GridLayout#core_tools_grid`（columnCount=4），核心坞格＝42dp 图标块 + 11sp 名称 + 9sp 副标题，`paintToolGrid` 跳过 core=true；原「常用工具」标题改为「扩展工具」。GridLayout.LayoutParams 必须两个 Spec 参数（`spec(行), spec(列)`），单参数会编译报 "actual type is Spec! but LayoutParams! was expected"；整行占满用 `spec(0), spec(0,4)` ＋ width=MATCH_PARENT。守护改了 `tool_manifest.py` 必须重启守护（launchd com.guard.daemon）。

<!-- claim: id=C-6a0e27 kind=judgment since=2026-11-14 links=- -->
### 模型与余额的入口位置
**模型与余额的入口位置**：聊天页左上角的模型 chip 与弹窗已撤掉——会话列表直接顶到页面第一行，右侧「＋ 新对话」固定，横向滚动区只占按钮左侧、不能盖住按钮，会话列表右缘加一条渐隐过渡。模型选择移到工具页原「额度」入口（现名「模型」）：页内列供应商分组卡，点卡进模型弹窗，点一行即选中（无开关）；首页 Mac 指标下方新增一条全宽长条「模型」，显示已选模型名与分组，点整条进模型页；「模型」入口带 `homeStrip` 不进工具宫格。余额拆成独立页（`tool_manifest` 加 `client=balance` 的 core 条目，核心坞第 3 格，图标 `ic_tools_wallet`），只渲染 b.ai 与 OpenCode Go 两张额度卡（元衡卡与 TokenHub 卡已先后删除，2026-11-14 收口为两张），点卡不再弹模型（模型页与余额页各归各）；核心坞条目多于一行时按 `GridLayout.columnCount` 换行。发起对话时选中的 provider/model 一定随请求带上，守护按别名表翻成引擎侧 provider 再 `set_model`，端上不认引擎命名；换模型后下一发立即用新选择。模型页供应商卡用触摸位移阈值区分点按与滑动，左滑不再误弹模型选择。

<!-- claim: id=C-21201a kind=judgment since=2026-10-28 links=- -->
### 首页服务卡顺序
**首页服务卡顺序**：App 首页服务卡顺序改 `MainActivity.fixed` 一处即可，守护侧 `/status` 顺序靠 `FIXED_SERVICES` 顺序同步。

<!-- claim: id=C-529b31 kind=rule since=2026-11-08 links=- -->
### 会话「等待」态（2026-11-08 用户定）
**会话「等待」态（2026-11-08 用户定）**：会话清单除蓝色「进行中」再加一种状态——AI 挂着待答提问或待放行权限框时，该会话气泡给**黄色**（`R.color.amber`＋`dot_waiting.xml` 圆点＋黄描边＋黄字），且**优先于「进行中」**（此时"在跑"不是用户要看的，"等我回话"才是）。端上两张表分别记来源：`waitingReqs`（提问，快照 `pending` 字段与历史回包 `pendingQuestions` 都按权威整表覆盖，空数组＝确认没有、字段缺省＝未知不动）与 `waitingPerms`（权限框，`permission.asked` 一次性事件、快照不带，单独记免得被快照回写抹掉）；`question.replied/rejected`、`permission.replied`、`session.idle/error/deleted` 一律撤标（轮次收尾＝挂着的提问作废）。标记静态无循环动画（沿用同日"运行中不跑无限动画"口径）。

<!-- claim: id=C-1fe911 kind=rule since=2026-11-08 links=- -->
### 打开会话必须当场补提问卡（2026-11-08 用户报"点进等回答的会话，弹窗过了很久才出"）
**打开会话必须当场补提问卡（2026-11-08 用户报"点进等回答的会话，弹窗过了很久才出"）**：提问是一次性事件、不在消息历史里，端上旧口径只能等下一份快照 ticker（最长 15 秒）才补卡。修法在守护：`GET /api/v1/bridge/session` 回包加 `pendingQuestions`＝该会话此刻挂着的待答提问 `[{sessionID,requestID,questions}]`（拉到才带，空数组＝确认没有，serve 拉不到＝字段缺省），端上 `selectSession` 与静默回填都走 `applyPendingQuestions(sid, …)` 与历史同一拍落地并按 sid 整表替换等待集合。同类"一次性事件＋端上后到的读者"都要在**读取入口**带一份现状，别只靠 ticker 补。**Why:** ticker 的周期就是用户感到的延迟，而读历史的那一刻本来就有更权威的数据源。**How to apply:** 守护改了 `guard/bridge.py`/`control.py` 要 `launchctl kickstart -k gui/$(id -u)/com.guard.daemon` 才加载（桥进程单独重启走 `POST /api/v1/services/bridge/restart`）；App 侧 `guard_android_build_install` 装机验证。

<!-- claim: id=C-1de21a kind=rule since=2026-11-08 links=- -->
### 工具行细节扩展（2026-11-08 用户定"执行过程别只剩状态"）
**工具行细节扩展（2026-11-08 用户定"执行过程别只剩状态"）**：抽屉工具行与历史回放 ⚙ 行按"能看懂的目标"补细节——能扩就扩，扩不了的维持「进行中/完成/出错」状态兜底。两端必须口径镜像：守护 `bridge.py` 的 `_tool_title`/`_tool_detail` 与 App `MainActivity.kt` 的 `toolTitle`/`toolDetail`/`toolZh` 改要两边同改。口径：① Code Mode（execute/codemode）三种调用形式都提接口名——`tools.fn(...)` 点取、`tools["ns"].fn(...)` 括号取、`tools.ns.member(...)` 两级命名空间；已知守护接口按别名表翻中文（guard_* 命名空间去掉前缀查 `_GUARD_TOOL_ZH`），一个都提不出再退一步取 `fetch()` 直连 URL 的接口路径（掐协议与主机、去 api/v1 前缀），显示上限 3 个、多余的记省略号。② 通用参数键顺序：搜索词（pattern/q/query）排在目录（path）前——"搜索内容"显示的应该是搜什么，不是在哪搜；另收 command/filePath/url/kind/symbol/description/agent/name/id。③ 中文标题表补齐：shell/execute/skill/subagent 一并登记（旧表漏登记导致历史回放露出英文原名），skill 行带上技能 id（加载技能：practice）。

**Why:** 旧口径 Code Mode 只认点取式，`tools["guard-hub"].guard_x(...)` 一条接口名都提不出，抽屉只剩"调用守护工具 · 完成"，看不出调了谁；编程改文件倒是点了名但搜索行把目录当内容。

**How to apply:** 改这两处后先跑 `tests/test_bridge.py`（execute 括号取式、skill 行两条测试锁死口径），再全量跑 guard 测试；App 侧经 `guard_android_build_install` 装机；同类"看一眼不知道干了啥"的行先扩 `_tool_detail` 的取式或键，别在端上另写一份提取逻辑。

<!-- claim: id=C-f9f412 kind=rule since=2026-11-10 links=- -->
### 中间产物全收进「工作过程」（2026-11-10 用户定）
**中间产物全收进「工作过程」（2026-11-10 用户定）**：聊天页一轮里只有**最后一条 assistant 正文**算结论、上气泡；思考、工具动态、以及本轮更早几步写完的正文都是中间产物，一律进「工作过程」抽屉，历史回放与流式同一口径。

<!-- claim: id=C-3f4df3 kind=judgment since=2026-11-14 links=- -->
### 展开「工作过程」要自动把底边露出来（2026-11-14 用户报）
**展开「工作过程」要自动把底边露出来（2026-11-14 用户报）**：面板在列表尾部时展开，新增的几行会伸到屏幕外，用户得自己往下滑才看得全。修法＝`ProcessPanelView.onExpandedChange` 回调到 Compose，列表项外面挂 `BringIntoViewRequester`，展开动画 260ms 期间分 6 次（每 60ms）调 `bringIntoView()`——只滚最小距离，底边跟着高度增长一路露出来，用户原本的滚动位置不被硬拽到顶；收起时不滚。
① 历史 `buildHistory`：先按 user 提问分轮，扫出每轮**最后一条 assistant** 的下标集合 `finalIdx`；不在集合里的正文压成一行 `✍ 摘要`（`procDigest`：换行并空格、截 200 字，与守护侧思考记录截 200 字同一口径）并进本轮那**一个**抽屉，抽屉只在终者面前 flush——旧版每条 assistant 正文各 flush 一次，一轮里能摊出两三张抽屉夹几条正文。

<!-- claim: id=C-2f520a kind=judgment since=2026-11-11 links=- -->
### 开关行只留图标＋计数（2026-11-11 用户定）
**开关行只留图标＋计数（2026-11-11 用户定）**："过程"两字删掉，脑花图标本身就说明是什么，后面直接跟计数档。
② 流式判据用**伪 partID 前缀**：桥把增量挂在 `<assistant消息ID>:text|reasoning` 上（`guard/opencode_bridge.py`），`routeDelta` 一见前缀变了就 `foldStepIntoProc`——旧气泡正文折一行进抽屉、气泡清空让位给正在写的这一步。别改成猜 `message.updated` 的时序：快照与 delta 会交错，正文字都吐出来了才收到那条 updated，就会把新步骤的开头当中间产物吞掉。
③ 折完的空气泡**不能占一行白**：整行绑定与流式 payload 廉价绑定**两处都要**重算 `tv.visibility`——只在一处算，下一拍走的是廉价路径，新来的正文会被一直藏着。
④ 抽屉限宽 `procWide`＝**屏宽−68dp

<!-- claim: id=C-c8cab0 kind=rule since=2026-11-10 links=- -->
### （页根 LinearLayout 左右各 20dp 内边距扣 40dp，bg_i…
**（页根 LinearLayout 左右各 20dp 内边距扣 40dp，bg_inner 盒子再吃 10dp 横向内边距，逐条 TextView 再让 14dp 缩进＋4dp 余量）；`chat_proc_box` 从 wrap_content 改 match_parent。**上限严禁按"屏宽百分比"硬算**：`0.94×屏宽 > 屏宽−40dp 的可用行宽`，手机上整条抽屉实打实伸出屏幕右缘（2026-11-10 用户报"超出了屏幕宽度"）——先扣页级 padding 与盒内边距再谈百分比；正文与发言仍是 78% 的 `wide`。
⑤ 开关与底盘盒子布局（2026-11-10 用户定，同日"雾面/透明磨砂"实测两稿后撤回）：**不做雾面、不加透明，背景用实底**——`bg_inner.xml`（card_inner 暗实底、无描边、10dp 圆角）当底盘，废除 `bg_proc_blur`。整个过程经历三稿：`mini_chip` 描边卡（用户否："不要边框"）→ 白雾磨砂两版（9% 白零感知 + 渐变层可见但用户仍不要）→ 结论＝**暗实底、无边框**。`renderProc` 与流式两路都先建一个 VERTICAL 盒子，开关行＝`ic_brain` 18dp ＋「**过程**」两字 ＋ 计数（思考/读取/执行，只有折进过中间正文才补「中间 N」档）**同一行**，尾部 `ic_arrow_down` 矢量尖角（收起转 -90°），点按统一走 `tapOnly`；分组标题同款尖角行、条目行、运行中的信息流窗都在**盒内**，收起时盒里只剩那一行开关。流式分支的 tag 契约不变（`(m, 信息流窗, 计数 TextView)`），只是内容装进盒子。计数仍三档（思考/读取/执行），只有真折进过中间正文才补第四档「中间 N」，不挂 0 制造噪音。
⑥ 同场修掉的隐性脱管：静默回填的"该会话在跑"分支重建整表后必须 `streamMsg = null; streamStepKey = ""`——旧气泡对象已不在列表里，增量继续往上写既看不见也不报错。

**Why:** 用户报聊天页中间产物太多——引擎多步任务每步都吐一段正文，历史与流式都把它们当结论铺开，真正的最后一句被埋在一串自述中间。
**How to apply:** 再动这块先认清两件事：**结论**＝本轮最后一条 assistant 正文，**过程**＝其余全部（含更早步骤的正文）；两端（`buildHistory` 与 `routeDelta` 的 fold）必须同口径，改一端就改另一端。装机走 `guard_android_build_install`（2026-11-10 这版构建通过，无设备在线未安装）。

<!-- claim: id=C-5d026a kind=rule since=2026-11-10 links=- -->
### 长按会话气泡＝「分支 + 删除」菜单式操作弹层（2026-11-10 用户定「分支」＋同日"去框重排"）
**长按会话气泡＝「分支 + 删除」菜单式操作弹层（2026-11-10 用户定「分支」＋同日"去框重排"）**：弹层无框（bg_inner 暗实底、10dp 圆角，bg_delete_bubble 已删），两行各带矢量图标＋文案——分支＝`ic_git_branch`（Lucide git-branch，新增）＋accent 字，删除＝`ic_trash`＋红字，行间 1dp `card_border` 横线隔断（左右缩进对齐文字），行按压走 `pressScale`。**"分支"**＝把这个会话复制一份挂进会话清单，新会话与原会话**到此刻的同一段上下文一致**、之后两边各自对话互不影响；"删除"照旧红字秒删。链路两端：守护新增 `POST /api/v1/bridge/session/fork`（`guard/bridge.py` `fork_session` 经桥调 **serve 原生 `POST /session/:id/fork`**——引擎自带分身能力，v2.2.6 实测好用，不要在守护侧自己搬消息拼上下文），回包 `data={sessionID, title}`，标题自动是「原标题 (fork #N)」；App 侧同 deleteSession 同款幂等表（`forkInFlight` 按 sid 去重），成功后 `loadSessions()`＋`selectSession(分身)`——`userSelectedSession=true` 天然挡住迟到的首包不得覆盖选择，原会话原地不动。
**Why:** 想在不污染主线对话的前提下换一条思路继续跑，手工复制粘贴摘要会丢工具调用与 token 记账上下文；serve 的 fork 原生整段复制。
**How to apply:** 改这条链先实测 serve 的路由（serve 有 Basic 认证：`opencode:<桥共享密码>`，凭证盯 `opencode_bridge.py` 的 `_AUTH`，语义上 `opencode_sessions.py`）；探测产生的分身会话要立刻 DELETE 清掉，别留在用户会话清单里。openapi.yaml 加过路由时 `tests/test_control.py` 的 `ControlHelpTest` 锁定 help 与 openapi 一致、路由总数要同步 +1。

<!-- claim: id=C-cbad5f kind=rule since=2026-11-10 links=- -->
### 同日弹层与停止的三处收口（2026-11-10 用户定）
**同日弹层与停止的三处收口（2026-11-10 用户定）**：① **弹层宽度按内容自适应**——竖排 LinearLayout 给子项默认 `MATCH_PARENT`，会一路把 `PopupWindow` 撑到整屏宽；先裸量两行取较宽者当整块定宽，分隔横线定宽＝行宽−两侧缩进（缩进对齐文字），别再 MATCH。② **删除会话成功不弹 Toast**——气泡从清单里消失就是 feedback 本身；**App 全部提示统一走共享出口 `iconlessToast`（2026-11-10 用户令扩展到全口径）**：最初只接会话操作（分支成功/失败、删除失败、打断失败），当日用户报"提示要适应主题、前面不要加 APP 图标"，遂把 90 处系统 `Toast.makeText` 全量改走该出口（会话被外处删掉的"已切换"提示也归它）；**自定义视图 Toast**——HyperOS 系统样式卡上带 APP 图标芯，自定义视图前台合法且无图标；配色按系统深浅主题二选一（暗底浅字 0xF2151515/白字、浅底 0xF2FFFFFF/深字，圆角 10dp），签名 `(msg, dur=Toast.LENGTH_SHORT)`，转换走脚本机械改写、逐处括号配平校验。③ **停止不再二次确认**——按一次就停，"这一轮还在跑"确认框删掉；不再用"已打断这一轮"气泡说话，改为落一条红字终态标记 **`ABORT_MARK`＝"—— 已打断 ——"**（note 行专例着色，成员常量别散字面量），落标记时 `turnErrored` 置真，防收尾再叠"已结束/没有回复"；`dropTrailingEndNote` 新一轮开跑时把该标记连同"已结束"一起摘（abort 后 5 秒兜底收尾/静默回填推开界面时标记会被历史真值替换，正常）。**打断标记扩到全部来源（2026-11-11 用户定）**：打断大概率是用户手动触发，被打断的轮次一律不甩"中断了什么"的气泡或说明——实时路径 `session.error` 里 aborted 分支不再给"这一轮被中断了，没有跑完"红气泡，改落同款 `ABORT_MARK` 标记行（与手按停止口径一致，电脑端/接口触发的 abort 同样吃到）；历史回放路径守护 `bridge.py` 把 aborted 轮按 `role:'note'` 回"—— 已打断 ——"（端上 `buildHistory` 加 note 分支，落在 `finalIdx` 判定之外防被当中间产物），端上 note 渲染例外已是红字、样式即"已结束"同款。**非打断类的真实错误（供应商透传、上游报错）仍保留红字错误气泡与一句人话说明**；守护回放判据抽 `_is_abort_error`（friendly_error 与历史回放共用），该轮后来成功回答则标记照旧撤掉。

**Why:** 会话被定时提炼删掉后界面一直停在一条已不存在的会话上，看着像"删不掉"，点发送还会打到一条没了的会话；加载提示行残留在重建后的宫格里；模型选择入口散在聊天页与额度页两处，两页清单不一致时端上就没有单一真相源。

**How to apply:** 端上展示会拉的东西默认按"最近 N 轮"裁，接口支持服务端裁剪就别端上拉全量；打开会话默认定位到最新一条。清单驱动的东西只改守护清单＋重启守护，App 端不硬编码清单。架构与端点见 service-manager-chat-bridge，流式与终态见 service-manager-chat-stream，页面与组件契约见 guard-app-interaction-contract。

<!-- claim: id=C-b25dd3 kind=judgment since=2026-11-11 links=- -->
### subagent 子会话＝SUB 标志＋排序垫底（2026-11-11 用户定）
**subagent 子会话＝SUB 标志＋排序垫底（2026-11-11 用户定）**：serve 会话行带 `parentID` 的就是别的会话派出来的子会话（subagent，`agent` 字段是派发角色名）。守护 `bridge.list_sessions`：这类会话回包带 `sub=true`（普通会话字段缺省），排序**整体垫底**——正常会话在前按更新时间倒序，子会话排在最后、组内同样倒序，别让派发子任务的探索会话把用户自己的会话挤出首屏（App 默认打开"最近会话"取清单第一条，垫底后自然不会误开子会话）。App 端不重排清单（排序单一真相源在守护），chip 名字前挂「SUB·」前缀当标志（`o.optBoolean("sub")`），进行中/压缩中分支同吃这一个 label。

<!-- claim: id=C-a51929 kind=rule since=2026-11-11 links=- -->
### 水位罐倾角按显示旋转补偿（2026-11-11 用户报平板横屏修正）
**水位罐倾角按显示旋转补偿（2026-11-11 用户报平板横屏修正）**：水面方向来自加速度计重力角，而重力原始值在设备自然方向坐标系里——平板横屏时 UI 已转 90°，不补偿水面就永远停在竖屏的横线上。修法：`WaterMotion.kt` 顶部纯函数 `screenGravity(x, y, rotation)` 按当前 `display.rotation` 把重力向量旋进屏幕系再 `atan2`；**符号以平板实机钉死（2026-11-11 用户验证：设备逆时针转 90°＝`ROTATION_90`，此姿位静止时物理上＝设备 +x，必须映射出 sy>0 水贴罐底，即 90°↔(−y,x)、270°↔(y,−x)、180°↔(−x,−y)、0 恒等）**——照抄"传感器重映射"惯用表会把水翻到罐顶，别信表格信直觉，以实机为准。`register(context)` 缓存 Display、每次传感器事件现读 rotation，用户转横竖屏不用重注册、下一拍水线方向就跟着换。模长（晃动能量）与 z 轴（平放判定）与平面旋转无关，不补偿。

<!-- claim: id=C-b99a97 kind=rule since=2026-11-11 links=- -->
### 水量不同，晃动轨迹也不同（2026-11-11 用户定，端上已落地）
**水量不同，晃动轨迹也不同（2026-11-11 用户定，端上已落地）**：水位罐原先所有会话共用 `WaterMotion` 单例的同一份相位与波幅，看起来每个会话晃得一模一样。真实罐子的晃动周期随水深变（矩形罐 ω²=g·k·tanh(kh)，浅水 ω≈k√gh），所以改成**倾角仍共用**（整机姿态本来就一致），**相位、波幅、余晃衰减按各自 `level` 派生**：`WaveFillDrawable` 里 `waveSpeed=0.35·√(tanh(3h)/tanh(3))`（h=1 时等于原速，浅水变慢）、`ampK=1+0.5(1−h)`（浅水相对波高更大）、`damp=0.86+0.04h`（浅水收得快）、相位起点按 `level·7.31` 错开。`WaterMotion.tick` 在原有 20fps 心跳里逐罐调 `advance()`，不新增定时器、不增加重绘次数、不新增分配——性能代价可忽略。同水量的罐仍然同步，这是物理上对的，不拿随机数硬造差异。**选中态只加 accent 描边（1.6 倍粗）不铺实底**（2026-11-11 用户报"选中背景色把水位挡住了"），文字同步改 accent 亮色——原选中态是 accent 浅底＋深色 accent_ink 字，在黑洞底上没底就看不见。描边按线宽一半往内缩（`edge` 矩形，圆角同步减 inset）：Canvas 的描边以路径为中心，半根线落在 View 边界外直接被裁，直边只剩半宽、圆角内外都在界内显得更粗，就是"四角比直线粗"的根因；自定义 drawable 画描边一律先内缩，别贴满 bounds。

**Why:** 表现层把物理常量当成全局值是最省事的写法，但用户一眼就能看出"所有水都在同一拍晃"；真按水量派生只多几次浮点运算，比加动画帧省得多。

**Why:** 子会话是工具性探索记录，更新时间常常最新，按纯时间倒序会顶到最前面，用户找自己的会话要先划过它们。

**How to apply:** 改 `list_sessions` 排序先想清楚"默认打开最近会话"取的是清单第一条——把子会话垫底的口径挪走前先确认这条不破；App 侧只在 `paintSessionChips` 的 label 构造处挂标，别在排序端再写一份。口径测试锁在 `tests/test_bridge.py` 的 `SubSessionListTest`（sub 标志＋垫底＋缺时间不崩三条）。

<!-- claim: id=C-d0f824 kind=rule since=2026-11-11 links=- -->
### 压缩完成后水位必须归零、提示行必须摘掉（2026-11-11 用户报"压缩完成了还显示正在压缩、还占四十几"）
**压缩完成后水位必须归零、提示行必须摘掉（2026-11-11 用户报"压缩完成了还显示正在压缩、还占四十几"）**：根因两条，都与压缩本身无关（压缩一直是成功的，本地库里 4 条 compaction 全 status=completed）。① **压缩不改任何一条消息的 tokens**，serve 的 `/session/:id/message` 里也看不到压缩记录（只有 user/assistant），所以压缩完成到下一轮 assistant 落地之间，`_context_usage` 读到的仍是压缩前那条带用量的消息——用户看到的四十几正是压缩前的真实用量（实测 86,491/200k≈43%）。修法：守护 `opencode_sessions.last_compaction_times()` 从 v2 本地库取 `session_message.type='compaction'` 且 `data.status=='completed'` 的每会话最大 `time_created`（v1 无此表回空表）；`bridge._context_usage` 多回一个 `at`（该消息 `time.completed`/`created` 毫秒）；`list_sessions` 拿压缩时刻跟 `at` 比新旧，压缩更新就标 `compacted: True`；`control._bridge_sessions` 见 `compacted` 直接把 `contextPct=0` 并跳过窗口换算——水位空、压缩入口收起，下一轮 assistant 一到自然回真实值。② **「正在压缩上下文…」是端上本地临时 note 行**，历史里没有它，`refreshHistoryQuietly` 的 `js == lastHistoryJson` 闸门直接 return，这条提示永远清不掉；修法 `MainActivity.kt` 加局部函数 `dropCompactNote()`（摘 role=note 且以「正在压缩上下文」开头的那行），在 `session.compaction.started`（先去重再插）、`.ended`、`.failed`、`session.idle`（且 sid 不在 `compactInFlight`）四处调用，ended/failed 是主路径、idle 是漏收事件的兜底。
**Why:** 压缩改的是"下一轮请求带什么"，不是任何一条已存消息的数字；水位与提示行都是端上按历史推算的派生量，压缩后没人通知它们，就会一起卡在压缩前的状态，看起来像压缩失败。
**How to apply:** 以后再给水位加新口径，先分清"引擎能给的真相"（`/message` 的 tokens）与"引擎不给的过渡态"（压缩空窗）——过渡态一律显式标记（`compacted`）让端上归零，别用字符估算或猜 token（`/session/:id/context` 有压缩后活跃上下文但无 token 计数，实测误差太大，不采用）。端上任何"本地插入、历史里没有"的临时行都必须自带撤除路径：历史刷新闸门按内容指纹判断，永远看不见这类行。

<!-- claim: id=C-e500b1 kind=judgment since=2026-11-14 links=- -->
### 聊天空态只留图标（2026-11-14 用户定）
**聊天空态只留图标（2026-11-14 用户定）**：新会话/无消息时的占位（`ChatEmptyState`）只显示那枚大括号图标，`blurRadius` 从 7dp 加重到 18dp（"很模糊很模糊"是要柔光剪影，不是能认出的括号），下面「说点什么」/「正在读取会话记录…」的 `EmptyHint` 容器整体去掉，组件不再接文案参数。`EmptyHint` 本身还服务聊天正文的 note 行，不能顺手删。

<!-- claim: id=C-d680e6 kind=rule since=2026-10-28 links=- -->
### 聊天页四个布局硬坑（实测踩过，改页面时先看）
**聊天页四个布局硬坑（实测踩过，改页面时先看）**：① `TextView.maxWidth` 设 `0` 会把文字宽度压成 0 像素，整页看着全黑却不报错——不限宽要显式给 `Int.MAX_VALUE`，没有"默认不限宽"。② RecyclerView 用 `setHasStableIds(true)`＋`identityHashCode` 当行 ID 会让视图错绑同一行内容，全量刷新回 `notifyDataSetChanged()`、追加或改单行才用对应位置通知。③ 消息气泡整行 `setTextIsSelectable(true)` 会吞掉行内按钮的点击，含按钮的行必须单独关掉可选。④ 把 `match_parent` 高度的裸 View 塞进 `wrap_content` 的 FrameLayout，会把它一路撑满整屏、把消息区压成 0 高，顶行高度必须定死。

<!-- claim: id=C-90c70b kind=rule since=2026-11-15 links=- -->
### 渲染与工具页底座的机械条目（2026-11-15 收口，原写在「开发规范」里，规范只留通用底线，数字落这里）
**渲染与工具页底座的机械条目（2026-11-15 收口，原写在「开发规范」里，规范只留通用底线，数字落这里）**：①流式正文按 90ms 合批落状态（`ChatScreen` 里 `delay(90)` + `flushDeltas()`），token 级写状态会让整页每帧重组，是滚动发涩的主因；②拖动或惯性滚动中不落正文，抬手 250ms 后合并刷一次（`scrollGate.busy()`，双保险判停）；③运行中的会话不许有常驻无限循环动画（chip 圆点、抽屉计数行、停止按钮取 AVD 首帧、尾窗光标一律静态），无限动画的进度只在绘制层读、不在组合期读；④启动期主线程只做首屏文字排版，Markdown 解析放后台预热，不在主线程全量解析会话历史；⑤工具页只做底座：渲染网关注册的算法模块，App 不实现算法、不内嵌 Python，模块清单唯一来源是网关服务列表，卡片按清单动态生成，禁止硬编码服务名/端口/数量，新增算法只在 Mac 侧落清单、App 零改动。

**Why:** 这几条是实测定出来的性能与职责边界——90ms/250ms 是拿真机录屏逐帧对齐后定的闸值，改一个数就要同口径重测；工具页一旦在端上实现算法，同一份逻辑就会有两处真相，改一处必然漏另一处。

**How to apply:** 再动聊天流渲染先读本文件「跟随=锁存开关」与本节，改数值必须同脚本录屏前后对比；新增工具卡片只改网关清单，App 侧代码不许出现具体服务名。

<!-- claim: id=C-ca6a63 kind=fact since=2026-11-16 links=- -->
### 提问卡片：小标题 + 正文都要，多题逐题展开（2026-11-16 用户报"回答问题只显示了一个标题"）
**提问卡片：小标题 + 正文都要，多题逐题展开（2026-11-16 用户报"回答问题只显示了一个标题"）**：serve 的 form field 是 `title`=小标题（header）、`description`=问题正文；守护侧 `opencode_bridge._sse_rekey_line` 的 form.created 与 `bridge._pending_questions` 旧实现只取 `title or description`，正文被丢掉，端上 `parseQuestionPayload` 还把同一 requestID 的多个小问压成一条、选项 flatMap 混在一起，用户看到的就是两行标题 + 一堆对不上题目的选项。现在事件流与待答快照都回 `{header, question, options, multiple}`（question 取 description，退化才用 title），端上每题一条 ChatQuestion（带 header），QuestionCard 先显示 header 再显示正文，多题走"第 N/M 题"分页、答案按题序回传。

**Why:** 提问是唯一需要用户动手的交互，只给标题等于让用户猜要答什么；选项合并后回传的答案数组还会和 serve 的按题序契约错位。

**How to apply:** 改提问链路时同时验四条：事件流撞上快照两条路（`/api/v1/bridge/events` 与历史 `pendingQuestions`）、多题顺序、答案数组对齐、旧字段缺省时的退化文案。
