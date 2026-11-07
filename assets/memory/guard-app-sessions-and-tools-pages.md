---
name: guard-app-sessions-and-tools-pages
description: 守护 APP 端会话页、工具页与模型页的行为契约——默认打开最近会话、外部删除自检、只看最近三轮、工具清单重绘、模型与余额入口位置
type: project
scope: global
created: 2026-10-28
updated: 2026-11-07
---
**会话页**：聊天页首次成功拿到会话清单后，按守护端更新时间倒序自动打开最近一条；加载期间用户若已选新对话或其他会话，不得被迟到的首包覆盖。打开会话（点会话 chip、刚进 APP 自动打开）要直接滚到最新一条（`scrollToBottom(force=true)`，force 路径再 post 一次保证布局完成后落底），平时流式刷新不硬拽、用户往上翻时不被打断。历史按"最近 N 轮"取（`rounds=3`），回包带 `totalMessages`，提示行用 totalMessages 算，别端上拉全量再裁。会话被别处删掉后点开，守护回 404「会话不存在」，App 认这个错直接回"新会话"状态、不摆红色报错条。

**会话被外部删掉要自检**：App 只认"自己发的删除"这一条路径，别的动作（定时提炼、清理、归档）删掉会话文件后界面不会自动知道，chip 和消息会一直挂着。修法：`loadSessions` 拿到清单后核对当前会话还在不在，**连续两次都不在**才认定真被删（避免刚建好、还没落进清单的会话被误判），认定后走 `resetToNewSession()`（清消息、清气泡/抽屉引用、回到"＋ 新对话"选中态），和本地长按删除走同一套清场；正在流式时先记下（`sessionGonePending`），等这轮收尾再清，不打断正在写的界面。任何"别处会改会话清单"的动作都要在端上留这条自检路径。

**长按删除与一次性浮层**：长按会话 chip 弹"删除"小气泡（PopupWindow，红字＋危险描边 `bg_delete_bubble.xml`），点一下即删、不做二次确认；删掉当前会话则清空回"新会话"。气泡必须单例引用（新气泡先 dismiss 旧的）＋一次性触发守卫，`deleteSession` 按 sid 在途去重，成功后先从本地列表摘除再刷新。删除类接口一律幂等——目标状态已达成就回 200 加布尔标记，不要用 404 表达"已经是这样了"；缺 id 报 400、删除动作本身失败报 502。

**提炼专用会话删自己＝成功**：守护定时提炼（`pi_distill.py` 的 pi-session-distill 专用会话）按"台账记了本班条目即判成功"，展示文案是"提炼完成（专用会话删掉了自己、回包中断属正常），台账已记本班 N 条"，不显示成失败；App 定时任务卡按 lastOk 显示"成功"。"成功但过程有瑕疵"的结果按成功展示，别让报错盖住真实产出。

**工具清单与加载态**：工具清单返回后必须同时重绘首页宫格和已打开的工具分组页——异步清单不能只刷它的原始入口，所有由同一数据源构建的已打开页面都要订阅回包重绘、页面销毁时解绑引用。加载提示必须是**独立的加载视图**（`view_loading`），不能塞进宫格/列表里当一行子 view（否则页面重建出现"卡片是新的、提示行还是旧的"残留）；改成独立加载位与数据区成对开关，宫格按登记制维护——清单回包时把所有还活着的宫格一起重画，页面销毁时注销。成功/失败回包都要移除旧提示并呈现数据或明确失败原因，离页时释放分组页列表引用。

**工具区重排（顶部核心坞）**：`guard/tool_manifest.py` 前四条（files/quota/api_docs/schedule）带 `'core': True`，`GET /api/v1/tools` 原样返回该字段，App 按字段分流，继续守"清单驱动、App 零硬编码"。`page_services.xml` 有 `LinearLayout#core_tools_dock`（bg_card 圆角 14）＋ `GridLayout#core_tools_grid`（columnCount=4），核心坞格＝42dp 图标块 + 11sp 名称 + 9sp 副标题，`paintToolGrid` 跳过 core=true；原「常用工具」标题改为「扩展工具」。GridLayout.LayoutParams 必须两个 Spec 参数（`spec(行), spec(列)`），单参数会编译报 "actual type is Spec! but LayoutParams! was expected"；整行占满用 `spec(0), spec(0,4)` ＋ width=MATCH_PARENT。守护改了 `tool_manifest.py` 必须重启守护（launchd com.guard.daemon）。

**模型与余额的入口位置**：聊天页左上角的模型 chip 与弹窗已撤掉——会话列表直接顶到页面第一行，右侧「＋ 新对话」固定，横向滚动区只占按钮左侧、不能盖住按钮，会话列表右缘加一条渐隐过渡。模型选择移到工具页原「额度」入口（现名「模型」）：页内列供应商分组卡，点卡进模型弹窗，点一行即选中（无开关）；首页 Mac 指标下方新增一条全宽长条「模型」，显示已选模型名与分组，点整条进模型页；「模型」入口带 `homeStrip` 不进工具宫格。余额拆成独立页（`tool_manifest` 加 `client=balance` 的 core 条目，核心坞第 3 格，图标 `ic_tools_wallet`），只渲染 TokenHub/b.ai/元衡/OpenCode Go 额度卡，点卡不再弹模型（`page_models.xml` 与 `page_tokenhub_quota.xml` 各归各）；核心坞条目多于一行时按 `GridLayout.columnCount` 换行。发起对话时选中的 provider/model 一定随请求带上，守护按别名表翻成引擎侧 provider 再 `set_model`，端上不认引擎命名；换模型后下一发立即用新选择。模型页供应商卡用触摸位移阈值区分点按与滑动，左滑不再误弹模型选择。

**首页服务卡顺序**：App 首页服务卡顺序改 `MainActivity.fixed` 一处即可，守护侧 `/status` 顺序靠 `FIXED_SERVICES` 顺序同步。

**Why:** 会话被定时提炼删掉后界面一直停在一条已不存在的会话上，看着像"删不掉"，点发送还会打到一条没了的会话；加载提示行残留在重建后的宫格里；模型选择入口散在聊天页与额度页两处，两页清单不一致时端上就没有单一真相源。

**How to apply:** 端上展示会拉的东西默认按"最近 N 轮"裁，接口支持服务端裁剪就别端上拉全量；打开会话默认定位到最新一条。清单驱动的东西只改守护清单＋重启守护，App 端不硬编码清单。架构与端点见 service-manager-chat-bridge，流式与终态见 service-manager-chat-stream，页面与组件契约见 guard-app-interaction-contract。
