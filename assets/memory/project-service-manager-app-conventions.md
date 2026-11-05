---
name: project-service-manager-app-conventions
description: 守护 APP 的稳定交互契约：动态词典、链路区分、诚实状态、统一页面壳层与加载视图
type: project
scope: global
created: 2026-09-09
updated: 2026-11-05
---
守护 APP 的接口名称由守护自描述动态提供；局域网、隧道、本地用不同颜色区分。主按钮、次按钮、危险按钮和加载态保持统一语义，异步数据先显示骨架/读取中，未知状态不能猜成关闭或失败。

2026-11-05 PI 退役状态：PI 二进制、`~/.pi`、`~/AI/agents/pi`、pi-bridge 进程与 pi_distill 定时任务已连根删除，聊天页当前不可用（预期内）；用户裁定守护侧 `/api/v1/pi/*` 接口层与 `pi_chat`/`pibridge` 骨架、App 聊天页逻辑**都先保留**，后续换 OpenCode 时只替换底层桥实现、端上契约与交互逻辑复用。下文关于 Pi 进程、数据目录、launch_env 的描述为迁移前的历史现状。

视觉基础沿用黑底面板和冰蓝/绿/红/紫/琥珀语义色（#000000、#151F28、#83C9F4、#70DEA7、#F06A75、#C5A0F5、#E5BD71）。导航（2026-10-28 用户改版）改为纯滑动：底部 Dock 整条撤掉，ViewPager2 两页——第 1 页＝AI 聊天页（在左），第 2 页＝首页（服务列表 + 下方同段的常用工具入口卡，在右）；启动落在聊天页，从聊天页向左滑出首页、从首页（或任何子页面）往右滑回聊天页。覆盖层子页面栈不变，系统返回与页面返回共用同一层级栈。刷新用真实推送或明确动作，不靠界面轮询。

聊天后端已于 2026-10-28 从 Goose 整体切换为 Pi，Goose 同日彻底删除（brew formula block-goose-cli、/Applications/Goose.app、~/AI/agents/goose、~/.local/share/goose、守护托管槽位与投影层全部移除）：接口 `/api/v1/pi/{sessions,session,models,prompt,session-delete}`，守护桥 `guard/pi_chat.py` 长驻 `pi --mode rpc` 子进程（JSONL stdin/stdout，命令带 id 关联 response）。Pi 数据目录归位 AI 资产仓库 `/Users/mac/AI/agents/pi`（`~/.pi/agent` 是指向它的软链，终端与守护共用），`.gitignore` 已忽略 `agents/pi/`、`agents/crush/`。守护 launchd 的 PATH 没有 homebrew 的 node，pi 拉起时要在 PATH 前补 `/opt/homebrew/bin`——该补丁收敛为 `pi_chat.launch_env()`，rpc 桥与修复流程共用。原 `com.goose.env` LaunchAgent 改名为 `com.pi.env`：pi 的 models.json 用 `$TOKENHUB_API_KEY`/`$META_API_KEY` 环境变量引用密钥，这个作业不能删只能改名。

连接修复（`POST /api/v1/repair/run`）走 `repair._pi()`：`pi --print <诊断词>`（可带 `--model provider/id`），timeout 180，回包 `via:'pi'`。模型库（`/api/v1/models` 接口，额度页数据源）改为纯守护侧清单：Goose 投影层（供应商 JSON 读写+重启）整体移除，改动只落 `~/.guard/models.db`；`_require_provider` 认库内供应商 + 静态展示名表（bai/meta/tokenhub-gpt/deepseek-official），保证删光后还能加回。App 内部 id（`page_goose_chat.xml`/`gooseChatStream`/`goose_chat_entry`）刻意保留不改名，避免返工；对外文案已全改 Pi（修复对话框「由守护调用 Pi…」；输入框 hint 后改为「键入…」）。环境位置：node 是 brew 管理（/opt/homebrew，v26.7.0），python3 是系统 CLT 3.9.6（守护 plist 写死其路径）——两者都不搬进 AI 资产仓库。

Pi RPC 协议硬教训（2026-10-28 卡住事故）：`prompt` 命令的 response 秒回 `disposition:started`，只代表"已受理"，绝不代表回答完成——轮次结束的唯一权威信号是 `agent_settled` 事件；桥循环若把"响应已回+短暂静默"当结束，工具执行/模型思考的静默期会提前发 done，App 显示空回复而 pi 还在跑（回归测试 `tests/test_pi_chat.py` 钉死）。工具事件 `tool_execution_start/end` 带 `toolName/args/result/isError`，守护侧映射成中文动作（bash→执行命令、read→读取文件、edit→修改文件、grep→搜索内容、ls→列目录、find→查找文件、write→写入文件）并附 `detail`（command/path/pattern 之一，截 100 字）；App 把同标题"进行中"行就地刷成"完成/出错"，行都收进靠左的「🧰 工作过程」大抽屉（见下条展示契约）。本轮只有工具/思考活动没有文字时，空气泡直接撤掉不留"（本轮没有回复）"。`buttonLoading` 清空文字前必须冻结当前宽度，否则 wrap_content 按钮（聊天页发送）会缩块。

模型 chip 数据源改为 `GET /api/v1/pi/models`（平面数组 `[{provider,id,name}]`，来自 pi `get_available_models`；pi 该命令无视 settings 的 enabledModels，守护侧按 `<agent>/settings.json` 的 `enabledModels` 过滤）。实际可用网关配在 `<agent>/models.json`：`tokenhub`（api.tokenhub.market，deepseek-v4-flash，默认）与 `metacn`（nan.meta-api.vip，gpt-6-luna；原 gpt-6.1-sol 已按用户要求删除）；内置 meta 的 muse 模型走 api.meta.ai，本机网络不可达，已用 `enabledModels: ["tokenhub/*","metacn/*"]` 排除。选中存本地随 `POST /api/v1/pi/prompt` 的 `provider`/`model` 下发（守护发 `set_model`）；旧 harness 选择不在 Pi 清单里时 App 不传、跟随 Pi 当前模型。chip 文案只显示模型名，未选择显示"默认"。额度页的模型库与聊天无关，保持原样。

SSE 事件：welcome→delta/thought/tool/ping→done|error。展示契约（2026-10-28 用户改版，2026-10-29 再改）：本轮连续的思考+工具活动合并成一条靠左的大抽屉「🧰 工作过程」（role=process，完成后默认折叠，干活时展开显最近三行预览），思考段落前缀"💭 "、工具行"⚙ 中文动作：目标 · 进行中/完成/出错"；2026-10-29 用户定：折叠标题不再报"N 步"，改报精细计数「🧰 工作过程 · 思考 2 段 · 执行命令 3 次 · 读取文件 5 次」（按动作名分组计数，思考算"段"），展开后抽屉内再按组嵌套折叠——「💭 思考」「⚙ 执行命令」等每组一行标题，点组标题才展开该组条目，组展开状态存在 ChatMsg.procOpen（按组名）。实现：气泡行 `chat_bubble.xml` 增 `chat_proc_box` 容器，process 角色走自绘分组视图（标题 TextView + 组标题 + 条目 TextView），其余角色仍走 `chat_text`。历史回放同构——守护 `get_session` 从会话文件提取 thinking/toolCall（toolResult 按 toolCallId 回填出错态）返回 thought/tool 角色，App 把连续的合并进一个抽屉。回复气泡文本首尾 strip，不留顶部空白行。输入框 hint「键入…」（3 个省略号）。`PullRefreshLayout.finishRefresh` 有 250ms 最短可见时长（`MIN_VISIBLE_MS`+`finishGen` 代次作废待收起任务），数据秒回也不能一闪收掉——2026-10-28 用户定：聊天页原本单跑 0.25 秒，其余页面统一复用这个节奏（组件层唯一常量，不许各页自己写延时）。MAC 指标卡（`view_mac_device_card.xml`）的页眉整行撤掉：左上角聊天入口图标、「MAC指标」文字、右上角刷新钮全不要，指标只靠首页统一下拉刷新（`/status` 回包带 `devices[].metrics`）更新；`goose_chat_entry` id 以 0dp 隐藏控件形式保留避免返工。

聊天流健壮性（2026-10-28 "连接失败：Software caused connection abort" 根因修复）：守护 `_stream_pi_prompt` 发完头立即写 `: ok` 注释行（桥启动/切会话的静默期会让手机网络层掐连接），且 `pi_chat.prompt` 的任何异常必须转成 SSE `error` 事件——让它穿透到外层会拿 500 往已发头的流连接里写、连接被掐，端上只见"连接中断"没有原因。App `send()`：一个事件都没收到就断流时静默重试一次（`startStream(1)`+`sawEvent`）。抽屉流式态靠左（Gravity.START）显最近三行预览（"🧰 干活中…"+tail），`finishStream` 后折叠成「🧰 工作过程 · 各动作精细计数」标题（2026-10-29 起不再用"N 步"）；delta 前导空白不进占位气泡（否则左侧椭圆撑高无内容）。二次复发定位：不是网络——Pi 的 bash 工具跑了不退出脚本（Unix socket PoC 挂起），轮次无输出、连接长挂被手机掐；杀掉挂起子进程后轮次立即续跑并落盘，重开会话可见结果。教训：端上"连接中断"先查 `ps` 里桥的子进程树有没有挂死命令，再看会话文件末条是不是未配对的 toolCall。

聊天断线续传（2026-10-28 根治"connection abort"，用户否决"省电"解释后查实：手机轮询全程正常、只有长驻 SSE 被网络瞬断掐死）：轮次与 TCP 连接解耦——守护 `pi_chat.start_turn` 起后台线程跑 prompt() 并把事件带 seq 存入轮次缓冲（完成保留 600s），`POST /api/v1/pi/prompt` 与 `GET /api/v1/pi/turn?id=&after=<seq>` 都从缓冲 tail（welcome 带 turnId，事件 data 带 seq）；连接断了轮次照跑。App：welcome 存 turnId、每事件记 lastSeq，中途断流先"正在续传…"再 1 秒后 sseGet 续传（最多 2 次），耗尽或老守护无 turnId 才退回 8/30/90 秒 selectSession 回填。pytest 355 绿；实测 curl 掐断后续传 seq 连续无重复。

工作中状态守护侧化（2026-10-28，用户报"退出程序后工作中标记没了"）：状态真相源在守护——`pi_chat.working_sessions()` 返回未终态轮次 {session_id: turn_id}，`GET /api/v1/pi/sessions` 每条带 working+turnId；App chip 对 working 会话加"● "+skeleton_pulse 呼吸动画（非 working 必 clearAnimation 防复用串态），打开 working 会话起 5 秒静默轮询（buildHistory 共用渲染、内容无变化不刷新、`++workingPollToken` 作废旧轮询；守护不再报 working/gen 变/currentSessionId 变/streaming 即停）。pytest 357 绿；实测断连期间标记仍在、轮次结束自动消失。

轮次状态可认 + 可打断（2026-10-29 用户提三件事）：①打断——新增 `POST /api/v1/pi/abort`（body 可带 turnId/sessionId，都省时打断当前唯一在跑的那轮）：守护先给 rpc 桥发 `abort_bash`（Pi 的 bash 跑不退出脚本会把整轮拖住）再发 `abort`，轮次以 done/aborted 收尾，幂等（没有在跑的轮次也回 200 + aborted=false）；App 流式期间把「发送」按钮换成「停止」，点击走该接口（`setStreamingUi` 只改文案/配色，点击行为由底部统一监听按 streaming 分流）。②状态——`GET /api/v1/pi/sessions` 每条增 `state`/`stateAt`（running/done/aborted/error/idle），真相源落盘 `~/.guard/pi-turns.json`（守护重启也不丢）；App 会话 chip 按状态上色标记（●进行中+呼吸 / ✓已完成 / ⏹被打断 / ✕出错），App 回前台（onResume→chatRefreshSessions）重认一次状态：清单刷新后若当前会话还在跑就重新接上它的轮次事件流（GET /api/v1/pi/turn?id=…&after=0），历史里最后一条用户消息之后的内容由实时流重放、不叠两份（buildHistory 加 dropAfterLastUser）。③配色——会话 chip 选中态从"淡蓝描边"改成"浅色实底 + 深色字"（`chip_bg` 选中态改 solid accent，chip() 选中时用 accent_ink，"＋ 新对话"气泡选中时同步换深色字）：浅底白字看不清。

**Why:** 用户退出 APP 后看不出任务还在不在跑，只能干等；跑偏了没法打断；当前会话气泡浅底浅字读不清。

**How to apply:** "任务在不在跑"只认守护侧状态（内存活轮次 + 落盘末态），App 不留本地影子状态；打断走真接口不做假停；深浅配色成对改（浅底必配深字）。


接口分类口径（2026-10-28 用户定）：本机接口分两类——"MCP 供给"类=工具路由 /v1/*（toolplane/openapi.yaml，26 接口，给模型经 MCP 调用，仅本机回环可调，403 LOOPBACK_ONLY 已实装并实测局域网拒绝/回环放行）；"服务供给"类=管理路由（openapi.yaml，43 接口，给守护 APP/Practice 壳等端上工具，8888 局域网监听+设备白名单）。两份文档标题与描述已按此口径标注，规范抽查 69 接口 tags/summary/operationId 齐全。注意：本机 7000 端口是 macOS ControlCenter（AirPlay 接收），不是 frp 面板——88FRP 面板在官网、本机不开端口，别打它主意；本机常驻监听只有 8888，业务服务（practice 8000、finger 8100）起来才监听。

Pi 接入守护中枢（2026-10-28）：`<agent>/mcp.json`（`~/.pi/agent` 软链下，即 `~/AI/agents/pi/mcp.json`）注册 `guard-hub`——`/opt/homebrew/bin node /Users/mac/AI/Project/guard/mcp-hub/server.mjs`（stdio，转发守护 8888 的 /v1/*，记忆/行情/装机/密钥等全部接口经此一个 server）。Pi 把 MCP 工具包在 `codemode` 通道里调用：会话文件只记外层 `codemode` toolCall，流式事件里才有内层 `mcp__guard_hub__*`——守护侧 `_tool_title` 剥前缀译中文（guard_memory_search→检索记忆等），`codemode` 显「调用守护工具」。

Pi 会话口径：会话是 JSONL 文件（`<agent>/sessions/--<cwd>--/<时间>_<uuid>.jsonl`，首行 header type=session），列表/读取/删除都是守护纯文件操作；长按 chip 弹"删除"小气泡（PopupWindow，红字+危险描边 `bg_delete_bubble.xml`），点一下即删、不做二次确认，删掉当前会话则清空回"新会话"；走 `POST /api/v1/pi/session/delete`（body `{"id": "..."}`），底层就是删文件。

接口幂等（2026-10-28 改版）：会话已不存在也回 200，`data={id, deleted:false}`；真删掉是 `deleted:true`；只有缺 id 报 400、删除动作本身失败报 502。App 侧同时加了两道闸：气泡单例（新气泡先 dismiss 旧的）+ 一次性触发守卫，`deleteSession` 按 sid 做在途去重并在成功后先从本地列表摘除再刷新。

**Why:** 删除"已经不存在的会话"结果就是"没有这个会话了"，属于成功不是失败。原先回 404 时，长按气泡会残留（`PopupWindow` 是局部变量、`paintSessionChips()` 又 `removeAllViews()` 摘掉 anchor），用户误点旧气泡对同一 id 补发第二发，必然 404，界面反复提示"删除失败"。

**How to apply:** 删除类接口一律幂等——目标状态已达成就回 200 加布尔标记，不要用 404 表达"已经是这样了"；一次性浮层（PopupWindow/Dialog）必须有单例引用并先关旧的，触发即失效，异步动作按 id 去重。聊天页刷新只走全 App 统一的下拉刷新（`PullRefreshLayout`+`page_pull_refresh`），不放单点刷新钮（2026-10-28 用户明确撤掉右上角刷新钮）；会话清单的加载态与会话 chip 行严格互斥——读取中 chip 行整行收起、读态由消息区居中的统一加载组件（`view_loading`+`setLoading`）承担，失败提示独占 chip 行；后台刷新失败时手里已有清单就保住旧列表，只有从没加载出来过才显示失败提示。

**Why:** 动态词典避免每次发版改文案，诚实状态避免把未加载误报成故障，统一返回栈避免子页面直接退出应用；该原型契约由用户多轮确认。新接口先补自描述，新页面复用既有壳层和共享组件；不重复造按钮、弹窗、间距、图标或返回逻辑。

## Pi 桥与 MCP 参数两条教训（2026-10-29 会话中断事故）

轮次台账 `pi-turns.json` 必须走 `config.PI_TURNS_PATH`（尊重 `GUARD_STATE_DIR` 沙箱），路径写死 `~/.guard` 时 pytest 会直写生产台账、冲掉真实轮次状态；守护重启会连带杀死 pi 桥（桥是守护子进程），残留 `running` 会在读取时降级为 `aborted`（"守护重启中断"）并回写。同日完成解耦：pi 桥独立为常驻服务 `guard/pibridge.py`（127.0.0.1:8897，`/health` `/cmd` `/events`），登记进 `MANAGED_SERVICES` 并列入 `DETACHED_SERVICES`——守护停机不杀、重启后经端口认领继续监督；pi_chat 侧改为同接口 HTTP 客户端（`_RemoteBridge`），守护重启不再打断 pi。注意：桥侧 `_restart_locked` 只在替换活 pi 时广播 None 哨兵，首次懒启动广播会把新接上的事件流误报成进程退出。mcp-hub 桥把所有参数声明成 string，Pi codemode 严格按 schema 校验——数组传不进去、字符串网关又不认；修复是桥侧 POST 前把以 `[`/`{` 开头的字符串参数 `JSON.parse` 还原，工具描述注明"以 JSON 数组字符串传入"。TRAE 不严格校验所以无感，问题只在 Pi 侧暴露。

**Why:** 2026-10-29「打开TRAE」会话跑到一半被守护重启打断且台账被测试污染，用户端表现为"异常中断、状态丢失"；同一 MCP 工具 TRAE 能用、Pi 报参数错误，根因是校验严格度差异不是数据源差异。

**How to apply:** 守护内任何状态文件路径一律经 config 的 `_env_dir` 派生，禁止在模块里写死 `~/.guard`；给 Pi 用的 MCP 桥参数如需数组/对象，桥侧做 JSON 字符串还原并在清单描述里写清传法；改动 pi_chat/config 后跑 `tests/test_pi_chat.py` 并 diff 生产台账确认测试零写入。

默认会话与工具清单加载（2026-10-29）：聊天页首次成功拿到会话清单后，按守护端更新时间倒序自动打开最近一条；加载期间用户若已选新对话或其他会话，不得被迟到的首包覆盖。工具清单返回后必须同时重绘首页宫格和已打开的股票工具分组页；加载提示只在未拿到清单时显示，成功/失败回包都要移除旧提示并呈现数据或明确失败原因，离页时释放分组页列表引用。

加载提示必须是**独立的加载视图**（`view_loading`），不能作为宫格/列表里的一行子 view（2026-10-30 修）：提示原先是塞进工具宫格 `GridLayout` 的一行，页面一重建就出现"卡片是新的、提示行还是旧的"残留。改成独立加载位与数据区成对开关，并让宫格按登记制维护——清单回包时把所有还活着的宫格一起重画，页面销毁时注销。

**Why:** 首次打开默认落在空白新对话，用户要多点一次才能继续最近工作；股票工具页若在清单回包前打开，旧的“正在读取”行不会随首页宫格的重绘自动更新，造成数据已到但提示还在。

**How to apply:** 启动自动选择只在首次成功加载清单后做一次，并尊重用户在途操作；异步清单不能只刷新它的原始入口，所有由同一数据源构建的已打开页面都要订阅回包重绘，页面销毁时解绑引用。

子页面滑动去聊天页 + 聊天页空白占位根因（2026-10-30 用户报，方向当天纠正两次定稿）：用户原话先后是"子页面向左滑直接进聊天页"、"其实不是子页面往右滑，是把聊天页面放在功能页的左侧"——定稿口径是**聊天页在左（pager index 0）、功能页在右（index 1），于是在子页面往右滑＝回聊天页**。pager 顺序保持 chat=0/home=1（启动仍落聊天页）。新增 `SwipeOverlay`（`app/src/main/java/com/lbzz/servicemanager/SwipeOverlay.kt`）：子页面浮层自己认"向右快滑"，滑到聊天页时栈不拆——顶层浮层向右滑出屏外、下面几层藏起来，点返回或从聊天页往左滑回原样放回（层级不打断）；手势起点落在横向滚动容器里就让给那个容器，竖向甩动不误触发。App 侧 `MainActivity` 用 `chatOverStack`/`stackBasePage`/`openChatOverStack()`/`restoreStackFromChat()` 记这套状态。

空白占位侧——根因是 App 把"纯空白增量"（模型分段之间的 `\n\n`）当正文建了回复气泡：看不见的空气泡，模型每吐一次空行它就更高；重进 App／断线续传接上还在跑的那轮时（`attachRunningTurn` 没有待填气泡）必现，一轮只跑思考+工具没出文字时那个空气泡就一直留着。守护侧轮次事件流（`~/.guard/pi-turn-events/*.jsonl`）里确实有大量纯空白 delta，按旧逻辑回放必出空白气泡。修法：气泡里还没有内容时，纯空白增量一律不建气泡（气泡里已有内容时空行照收，段落换行要留住）；一轮只留一个回复气泡（断线提示插在中间就把气泡挪到末尾，不再拆成两段）；新气泡去掉开头空行；整轮没有思考/工具记录时把那个空抽屉（只写"思考中…"）撤掉。

**Why:** 用户报"子页面滑到不了聊天页"和"聊天页莫名出现空白占位、随 AI 执行越变越多"，而故障会话已被删除不好定位故障源，只能从守护侧轮次事件流回放复现；导航方向用户自己纠正了两次，说明"方向"必须以用户当下这句为准，不能靠推理固化。

**How to apply:** 导航层级用"栈不拆＋返回复原"表达，别用"切页就清栈"；滑动语义全 App 统一（聊天页在左、子页面往右滑回聊天），主页面和子页面方向一致，用户改方向就按新口径整体改一遍（含 XML 注释与本记忆）；流式正文只认"有内容的增量"，空白与占位一律不建节点、用完即撤，不留空壳。

Pi 纳入守护服务管理 + 对外可达（2026-10-30 用户定："把 PI 这个进程加上来监听一下，就放在 practice 服务的上方"）：守护侧把 pi 桥从"127.0.0.1:8897 只听回环"放宽为 `PI_BRIDGE_HOST` 默认 `0.0.0.0`（`guard/config.py`），并在 `FIXED_SERVICES` 里给 pi-bridge 单开一个槽位（port 8897、健康路径 `/health`、名字"Pi 桥"），槽位排在 practice 前——`/status` 的服务顺序即 App 首页服务卡顺序（App `MainActivity.fixed` 也同步加了 `("pi-bridge","Pi",8897)`，排在 Practice 前）。桥的 `/health` `/events` `/cmd` 加了设备白名单校验：回环免检，局域网与公网必须带允许清单内的 `X-Android-ID`（或 `android_id`），否则 401（与守护管理面同一把锁）。

外网可达现状：Pi 对话本身**已经能从外网用**——走守护管理面公网口 `8.137.213.214:16178` 的 `/api/v1/pi/*`（带设备头，实测 200）；桥端口 8897 的**独立公网直连还没通**：88FRP 的 frps 由面板统一管理、隧道端口必须在面板预分配，客户端侧新增代理会被拒（实测 frpc 反复报"未找到代理 PiBridge8897 的活跃隧道"），所以 `config/frpc-mac.toml` 里 Pi 代理是注释状态，等面板分配端口和代理名再启用（禁掉运行时热加代理）。局域网直连已可用：`http://192.168.1.65:8897/health` 带设备头 200、不带头 401。

**Why:** 用户想让 Pi 跟 Practice 一样被守护管起来、能从外网碰；结果发现守护公网口本来就能跑 Pi 对话，真正缺的只是面板侧那条独立隧道端口，而那条端口只能用户自己在面板申请。

**How to apply:** 新增对外监听端口一律"全网卡监听 + 设备白名单"，不做裸奔；frps 端口先问面板再改客户端，别在客户端硬凑代理名或端口；App 首页服务卡顺序改 `MainActivity.fixed` 一处即可，守护侧 `/status` 顺序靠 `FIXED_SERVICES` 顺序同步。

会话被外部删掉后 App 要自己收干净（2026-10-30 用户报："定时任务基于提炼会把自身的那个会话也删掉，删掉之后当前的会话要将内容清空，进入新增会话的那个状态；现在删掉之后还保留着被删掉的那个会话记录"）：App 只认"自己发的删除"这一条路径，守护侧定时提炼（`guard/pi_distill.py` 的 pi-session-distill 专用会话）删掉会话文件后，界面不会自动知道，于是 chip 和消息一直挂着。修法在 App 侧：`loadSessions` 拿到清单后核对当前会话还在不在，连续两次都不在才认定真被删（避免刚建好、还没落进清单的会话被误判），认定后走 `resetToNewSession()`（清消息、清气泡/抽屉引用、回到"＋ 新对话"选中态），和本地长按删除走同一套清场；正在流式时先记下（`sessionGonePending`），等这轮收尾再清，不打断正在写的界面。另加会话清单看门狗：App 在前台每 12 秒静默拉一次清单（只改 chip 和"当前会话是否已存在"，不碰消息区），`appForeground` 标志随 onResume/onPause 切换，后台不白耗电。

**Why:** 定时提炼每天凌晨会删会话，手机端没人手动刷新时，界面就一直停在一条已经不存在的会话上，看着像"删不掉"；用户点发送还会打到一条没了的会话。

**How to apply:** 任何"别处会改会话清单"的动作（提炼、清理、归档）都要在端上留一条自检路径：清单与本地状态对不上时按"已删除"处理，清场走同一套；不要只在用户主动操作时同步。

聊天只取最近三轮 + 打开会话直接落到底部（2026-10-30 用户定）：`GET /api/v1/pi/session` 加 `rounds=N` 参数（按用户提问切轮，只回最近 N 轮），回包多带 `totalMessages`（整段对话的消息总数）；App 请求改成 `rounds=3`（不再 `limit=200` 拉一整段），"更早的 N 条记录未加载，只展示最近 3 轮"这行提示用 totalMessages 算（旧口径用本地 trim 的下标算，已废）。打开会话（点会话 chip、刚进 APP 自动打开最近一条）要直接滚到最新一条：`scrollToBottom(force=true)`——原实现只在"已经贴着底部"时才滚，所以打开会话停在最上面；force 路径再 post 一次，保证布局完成后落到底部，平时（流式刷新）不硬拽，用户往上翻时不被打断。会话被别处删掉后点开，守护回 404「会话不存在」，App 认这个错直接回到"新会话"状态，不摆红色报错条。

提炼专用会话删自己＝成功（2026-10-30 用户定："你确实完成了提炼，只是把提炼的那个会话也删了导致报错，这种情况是允许的，算任务成功，调整一下展示"）：守护 `guard/pi_distill.py` 已按"台账记了本班条目即判成功"，展示文案改成"提炼完成（专用会话删掉了自己、回包中断属正常），台账已记本班 N 条"，不再显示成失败；App 的定时任务卡按 lastOk 显示"成功"。

**Why:** 用户查了记忆确认提炼已产出，看到的却是任务"失败/报错"，误以为没跑；聊天页打开会话停在最上面、还把整段历史拉下来，都是白费流量和时间。

**How to apply:** 端上展示会拉的东西默认按"最近 N 轮"裁，接口支持服务端裁剪就别在端上拉全量再裁；打开会话默认定位到最新一条（除非用户明确要看历史）；"成功但过程有瑕疵"的结果要按成功展示，别让报错盖住真实产出。

模型选择＝模型库同一份清单（2026-10-30 定数据源，2026-11-02 改入口）：App 的模型清单只认 `GET /api/v1/models`（守护模型库），按供应商分组、`enabled` 即可选，不再有「跟随默认」一档。2026-11-02 用户定：聊天页左上角的模型 chip 与弹窗撤掉——会话列表直接顶到页面第一行，右侧「＋ 新对话」固定，横向滚动区只占按钮左侧，不能盖住按钮；模型选择移到工具页原「额度」入口（现名「模型」）：页内仍列供应商额度卡，点卡进模型清单，清单只给选择（点一行即选中，不再有开关）。首页 Mac 指标下方新增一条全宽长条「模型」，显示已选模型名与分组（如「模型 · TokenHub 分组」），点整条进模型页；「模型」入口带 `homeStrip` 不进工具宫格。发起对话时选中的 provider/model 一定随请求带上，守护按 `config.PI_PROVIDER_ALIAS`（tokenhub-gpt/deepseek-official/meta ↔ Pi tokenhub/deepseek/metacn）翻成 Pi 侧 provider 再 `set_model`——端上不认 Pi 的命名；换模型后聊天页下一发立即用新选择。旧「额度」文案、聊天页模型 chip 与模型开关都不再做。2026-11-03 再定：会话列表右缘加一条渐隐过渡（到新建钮前淡出，不硬切）；模型入口图标换成 CPU 芯片 `ic_tools_model`（不再用钱包）；b.ai/Meta 卡额度标题下不再重复「余额 / 控制台余额」小字；元衡签到整体删除（App 签到胶囊/标签、手动接口、每日定时任务一起下线），88FRP 隧道签到保留；模型页供应商卡改用触摸位移阈值区分点按与滑动，左滑不再误弹模型选择，只有真点按才进模型清单。

为了让模型库那份清单里的模型真能在聊天里用：Pi 的 `models.json` 补了 bai（qwen3.8-flash、deepseek-v4.1-flash）与 deepseek（deepseek-flash）两个 provider，`settings.json` 的 enabledModels 放开 `bai/*`、`deepseek/*`；密钥不写进 agent 目录，由守护从配置库（vault）按 apiKeyEnv 注入 pi 子进程环境（`pibridge.launch_env()`）。模型库顺手纠了两处：deepseek 官方的模型 id 实际是 `deepseek-flash`（原来的 `deepseek-v4-flash` 调上游 404），已改正；meta 的 `gpt-6.1-sol` 当前密钥无权（两个网关都回 403「无权访问 OpenAI · 优质分组」），已在模型库里关掉（模型库显示为关，模型页与聊天都不列它）。

b.ai 只能经本机 Clash 出口（2026-10-30 实测：系统 DNS 把 api.b.ai 解析到 Twitter 段地址，直连必超时；Python 读系统代理能通，Node 不读）。污染不止系统 DNS：国内 DoH 同样返回假 IP（Facebook 段），旧 GeoIP 库还会把污染 IP 标成 CN 让 GEOIP,CN,DIRECT 误直连——换 DNS 解析方案绕不开，正解是用 DOMAIN-SUFFIX 域名规则钉住 b.ai 走代理（域名规则优先级高于 IP 规则），并把规则写进 Clash 规则增强独立文件，订阅更新才不会丢。守护为此在回环上开了一条窄转发口 `guard/bai_proxy.py`（127.0.0.1:8898，明文 HTTP 进、HTTPS 出，Host 改写成 api.b.ai，响应按块回传保流式），Pi 的 bai provider 的 baseUrl 指这里。不给 Pi 设全局 HTTP_PROXY：那是全局开关，Clash 一挂全部模型调用跟着挂。

**Why:** 用户发现聊天页的模型选择只有两个模型、BAI 分组整个不见了，还有个"默认"档让人以为选不选都能跑；两页清单不一致时，端上就没有单一真相源。

**How to apply:** 同一个"能选什么"的问题只有一份清单（模型库），额度页与聊天页都从它读；跨系统命名不同就靠守护的别名表翻译，别让端上各认一套；新增供应商模型先确认上游真能调通（调一次真实请求），再放进清单；Node 客户端连不上被污染的域名时，给它开一条回环窄口，别改全局代理。

出错/被打断会话＝红色文案，不放重试按钮（2026-10-30 用户定：点击重试没有实际作用）：会话出错或被打断时，界面只显示红色提示文案——被打断＝「上一轮任务被打断，没有跑完」，出错＝「上一轮任务出了错，没有跑完」；重试按钮及其点击回调、发送「继续」的整条逻辑链路已删除，不要再加回来。

**Why:** 此前的"重试按钮点击发送「继续」从断点恢复"设计实测没有实际作用，按钮只是摆设，用户要求撤掉换成如实的状态文案。

**How to apply:** 守护 APP 会话状态展示遵循"诚实状态"：做不到真正恢复就不给恢复入口，用一句话文案说明上一轮怎么停的；同类"看起来能用其实没用"的控件一律砍掉。

Pi 并发模型（2026-10-30 两轮排查确认）：Pi 桥 rpc 模式是**单活动会话**——同一时刻只跑一轮，轮次靠锁串行；多端同时发消息不丢失，会排队等前序轮次完成。排队消息必须写入历史（历史接口回填排队态），App 用 queued 事件提示"有任务在排队"并在轮到它时自动移除提示，否则切会话时本地气泡重建会把排队内容抹掉。要真正的多会话并发需架构级改动：起多个 pi 桥进程。

**Why:** 用户两次问"Pi 能不能同时跑不同会话"，答案都是否；排队不显示这个 bug 的根因就是排队消息没进历史。并发边界与排队回填契约不记下来，下次还会被问、还会踩。

**How to apply:** 有人问 Pi 多会话并发就按单活动会话＋排队口径回答，别再逐轮翻代码；任何"前序未完成就进来"的输入都要落历史并可回填，展示层重建不能丢未消费状态；提并发需求先说清要动桥进程架构。

扩展功能一律走守护端 H5 页面（2026-11-01 定稿）：TTS、股票、手指跟踪等扩展功能都以守护端 h5 目录里的页面实现，App 端只做壳与能力桥（摄像头等经桥接提供）；新增扩展功能不改 App 代码，只需在 h5 目录放置页面并登记入口，常用工具区首排保留常驻功能、扩展功能排在后面。

**Why:** 扩展功能迭代频繁，绑在 App 发版节奏上返工成本高；H5 容器＋登记制让"加工具"降级为纯守护端改动，APK 不用重建。

**How to apply:** 新增工具先按 H5 形态做（h5 目录放页＋登记入口），不往 App 里加功能代码；页面需要摄像头等硬件能力时走 App 既有桥接（前置/后置分开），桥接缺能力才动 App 且必须同步兼容旧版提示。

聊天页空态占位（2026-11-02 用户定："没有会话没有内容就显示一个空白页面占位，要好看、符合主题"）：新增自绘矢量插画 `res/drawable/ic_empty_chat.xml`（Lucide 描边语言：一个对话气泡，气泡尾巴直接长在轮廓上（描边和光晕共用同一条 path，不做外挂小三角），里面嵌终端提示符 ">_"；右上紫、左下冰蓝两颗星光；配色走主题冰蓝 #83C9F4／高亮 #A6DBF8／紫 #C5A0F5，气泡内一层径向冷光渐变，黑底不发灰；用户嫌外圈柔光环和底部三点多余，已去掉）+ 布局 `res/layout/view_chat_empty.xml`（插画＋"还没有对话"＋"在下方输入内容，开始和 Pi 对话"）。App 侧 `page_goose_chat.xml` 的消息 FrameLayout 里 `<include android:id="@+id/chat_empty">`；显示条件只有一个：消息列表为空**且**当前不在加载态（`setChatLoading` 统一管加载态并顺带开关占位），有消息就撤掉。原先"该会话暂无消息"那条占位文字删掉，改由插画承担；空会话不再占一条气泡。

**Why:** 空白页看着像"加载失败/页面坏了"；用户明确要一个好看的占位，并要求风格贴合黑底冰蓝的终端感。

**How to apply:** 空态只画在"真的没内容"时，加载中不画、有内容不画；插画走矢量自绘或 Lucide（ISC）这类描边图标语言，别用彩色扁平插画跟黑底打架；空态占位不要再塞成一条聊天气泡。

滑动与点按彻底隔离（2026-11-04 用户报："向右滑动到聊天页的时候，如果在工具页停留的是子页面，就比如说定时任务，焦点落在定时任务上面滑动，就会在聊天页面打开子页面的窗口"；用户定："滑动逻辑要做清晰的隔离"）：一次手势只有一个身份。`SwipeOverlay`（子页面浮层）在浮层里确有子页面时，横向位移一过 `ViewConfiguration.scaledTouchSlop` 就抢下手势——子页面（卡片、按钮、列表行）收到 CANCEL、按压作废，抬手不再触发点按；空浮层不抢，手势交给下面的 pager。端上可点控件统一走 `tapOnly(view) { … }`（MainActivity）：按下记位移，超过阈值即判"滑动"、不再执行点击，并带 350ms 滑动保护窗（`SWIPE_CLICK_BLOCK_MS`／`noteSwipe()`／`swipeLocked()`），滑动刚发生时落下的点按一律作废。fling 判定要求本次手势确已判为滑动——位移不过阈值的抬手是点按，不换页。pager 侧只在用户手指拖动时（`SCROLL_STATE_DRAGGING`）置保护窗，代码切页不置。起手落在横向滚动容器（文件页地址条、标签行）里的手势让给那个容器。

**Why:** 之前浮层只做"检测到向右甩动就回聊天页"，甩动前子页面已经收齐 DOWN/UP，抬手时照常触发点按——子页面的详情窗口被打开，落在聊天页上（2026-11-04 用户报）。

**How to apply:** 新增可点控件一律用 `tapOnly` 包装，别裸用 `setOnClickListener` + `pressScale`；横滑手势层要在位移过阈值时取消子视图触摸（`onInterceptTouchEvent` 返回 true），不能只靠 fling 判定；保护窗只在用户拖动时置，别把代码切页也当成滑动。

流式正文空白累积的服务端口径统一（2026-11-04 用户报"没有看到最新的思考执行过程，反而在下方开始累积空白占位"，并行任务改完 App 后落地）：根因不在 App——模型每轮工具调用前都会夹一个只含 `'\n\n'` 的 text 块（`pi-ai` 的 `text_start/text_delta/text_end` 三件套，`openai-completions` 等多个 provider 通用），守护 `guard/pi_chat.py` 的 `_map_event` 只认 `text_delta`、丢掉块边界信息，把空白原样转成 delta 事件；App 侧无条件 `t.text += add` 累加，于是回复气泡里堆出一片片空白，把插在其上方的「工作过程」抽屉顶出视野。历史回放路径用 `_text_of(...).strip()` + `if text:` 过滤过空白，所以**只有流式路径有症状**——两条路径口径不一致才是根因。修法在守护侧：新增 `_TextStream`（`guard/pi_chat.py`），按 assistant 消息为单位过滤——`message_start`（role=assistant）重置状态，消息开头的空白直接丢，消息内空白先扣着等下一段正文到了再补发（保序），消息结尾的空白永不补发；`_map_event(msg, stream)` 挂上，`prompt()` 与 `_ingest_recovered()` 两个调用点各自持有本轮 stream（状态按轮次隔离）。验证：真实会话里工具轮确有纯空白块 `'\n\n'`，过滤后守护落盘的 delta 片段拼接结果与「各消息正文 strip 后拼接」逐字相同。

**Why:** 同一份对话，回放出来干净、流式出来一片空白——说明问题出在"流式增量怎么裁"而不是"App 怎么显示"；只在 App 侧 trimEnd 治不了根（空白分散在正文各处，不在尾部），而且 App 和守护两端口径不一致的坑还会再踩。

**How to apply:** 涉及"文本按块/按消息裁剪"的逻辑，守护侧流式路径与回放路径必须同一口径，别只在展示层补一刀；pi 事件里的 `text_start/text_end` 带权威 `content`，是判定"整块纯空白"的依据，别把块边界信息丢了；`contentIndex` 跨 assistant 消息会重号，块级状态要按消息重置，不能只按 index 存。

子页面返回按钮改版（2026-11-04 用户报"按钮太大、中间图标没对齐"）：`res/layout/chip_back.xml` 原是 44dp 的 TextView 写字符「‹」＋ `chip_bg` 描边底框——字符有基线，视觉偏下且整体显笨重。改成 36dp 的 ImageView、无底框，图形取 Lucide arrow-left（ISC，开源矢量库）自绘 `res/drawable/ic_back.xml`（stroke 2、round cap、描边色 `@color/muted`），`scaleType=centerInside` 保证居中。点击行为不变，仍由 `MainActivity.mount()` 统一接 `popOverlay()`。

**Why:** 用户明确不要原来那个样子，要紧凑、图标要对齐；用字符冒充图标必然对不齐。

**How to apply:** 端上图标一律走矢量自绘（Lucide 描边语言，和 `ic_arrow_down`、`ic_empty_chat` 一致），不用字符代替图标；按钮尺寸按"图标 18–20dp 视觉＋36dp 触达区"来定，别再堆 44dp 描边胶囊。

文件页右侧三个按钮图标化（2026-11-04 用户提"工具页文件页右侧的三个按钮图标也要找矢量图替换"）：文件页页头右边的「显示隐藏文件 / 排序 / 布局切换」原是字符按钮（◉、↕、⠿ 网格），换成 Lucide 矢量：`ic_eye.xml`（eye，显示中）、`ic_eye_off.xml`（eye-off，未显示）、`ic_sort.xml`（arrow-up-down）、`ic_layout_grid.xml`（layout-grid）、`ic_layout_list.xml`（list）。`page_files.xml` 里三个控件由 TextView 改成 28dp ImageView（padding 6dp、`scaleType=centerInside`、底框沿用 `mini_chip`）；`MainActivity` 里 `fileModeToggleBtn`/`fileSortToggleBtn` 字段类型改 ImageView，改图标用 `setImageResource`，改颜色用 `imageTintList`（不再 setTextColor）。状态语义不变：隐藏文件开着＝eye＋绿，排序按名称＝绿、按时间＝accent，布局图标随当前形态（网格态显示网格图标）。

**Why:** 字符当图标必然对不齐、字形各平台还不一样；这套按钮的表达已经是矢量语言。

**How to apply:** 端上"图标型按钮"统一走矢量自绘＋运行时 tint，别再写字符；字符只留给纯文字按钮。

工具区重排·方案A落地（2026-11-04 用户从三选一草稿里定了方案A「顶部核心坞」）：
- 清单 `guard/tool_manifest.py` 的前四条（files/quota/api_docs/schedule）加 `'core': True`；`GET /api/v1/tools` 原样返回该字段，App 按字段分流，继续守「清单驱动、App 零硬编码」。
- `res/layout/page_services.xml` 新增 `LinearLayout#core_tools_dock`（bg_card 圆角 14，margin 5/12/5，padding 6/12/6/10）＋ `GridLayout#core_tools_grid`（columnCount=4）；原「常用工具」标题改为 `TextView#tools_section_title` 文案「扩展工具」。原 `model_entry` 长条保留但 visibility=GONE（模型并入坞）。
- `MainActivity.kt` 新增：coreToolGrids（WeakHashMap，同 toolGrids 纪律）、paintCoreTools(root)、refreshCoreTools()、paintCoreToolGrid(grid)、coreToolCell(t)（42dp 图标块 bg_inner + 11sp 名称 + 9sp 副标题）、coreToolSubtitle(t)、loadCoreSummaries()（GET /api/v1/api-docs 数接口、GET /api/v1/schedule/tasks 数启用任务）；paintToolGrid 跳过 core=true；paintModelEntry 拆成 wrapper + paintModelEntryContent()（改完刷新坞）；文件目录变化处调 refreshCoreTools()；layoutServicesPage 三栏时把坞放进第一栏（仪表盘）。
- 踩坑：GridLayout.LayoutParams 必须两个 Spec 参数（spec(行), spec(列)），单参数 GridLayout.LayoutParams(spec(0,4f)) 编译报 "actual type is Spec! but LayoutParams! was expected"；整行占满用 spec(0), spec(0, 4) ＋ width=MATCH_PARENT。
- 守护改了 tool_manifest.py 必须重启守护才生效（launchd com.guard.daemon）；本环境对 launchctl kickstart 有闸门：重启延后到本轮结束自动执行，不能用 pkill 绕过。

## 2026-11-04 全局布局重设计（第二轮，落地版）

**统一返回条的真实机制（踩过的坑）**
- `MainActivity.openPage(name, view)` 会判断：页面 XML 里若已 `@include layout="@layout/chip_back"`（如 `page_api_docs.xml`），就直接用它；否则走 `withUnifiedBackBar(view, name)` 自动包一层「左箭头 chip_back + 15sp 粗标题」。
- 所以文件页、定时任务页运行时**都有返回按钮和页标题**，只看 XML 会误判成"没有返回按钮"——2026-11-04 我犯过一次这个错，被自己的核对推翻。

**这一轮改了什么**
- 首页：Mac 指标块改「小图标 + 标签 | 18sp 数值」+ 4dp 细进度条；设备行加 18dp 设备类型图标（ic_tablet/ic_phone）；服务卡行首加 3dp 状态竖条（绿=运行中/红=已停/灰=未知）；隧道入口 emoji 🌐 → ic_globe；两个「›」字符 → ic_chevron_right 16dp。
- 扩展工具卡：minimumHeight 96dp→72dp、图标 36→30dp、标题 15sp→13.5sp、描述 10.5sp→10sp。
- 文件页：file_up 字符「↑」→ ic_arrow_up 28dp；编辑栏 5 个文字按钮 → 图标按钮（ic_check_square/ic_pencil/ic_share/ic_archive/ic_trash，32dp，contentDescription 保文案）；file_summary 降为 10.5sp 单行副行。
- 接口文档页：模块卡加 28dp ic_tools_docs 图标块；method 从纯文字变徽章（GET 蓝/POST 绿/DELETE·PUT·PATCH 红，9.5sp 圆角 5dp）；purpose 最多 2 行。
- 定时任务行：名称 15sp→14sp、时刻 17sp→16sp；「改时刻」文字钮 → ic_pencil 28dp；「立即运行/删除」→ 34dp 图标 Button（drawableStart + drawableTint）。这两个按钮没有文字，改用 **alpha 0.45 + isEnabled=false** 表达加载态（原 buttonLoading 依赖 text，图标按钮不适用）。
- 模型选择行：已选 → ic_check_circle 16dp 勾选圆；未选 → 右侧显示一句 description。

**Why**：用户嫌页面"笨重、图标不齐、状态看半天"；统一到「矢量图标 + 降字号 + 状态用色块表达」。
**How to apply**：端上图标一律矢量自绘 Lucide 描边语言；文字按钮改图标时加载态别再用 buttonLoading；页面标题/返回优先复用 withUnifiedBackBar，别在每个页面 XML 里重复造页头。

## 2026-11-04 闪退根因：控件换类型后 Kotlin 泛型 findViewById 没跟着改

**现象**：改版后一点进「文件」页就闪退。
**根因**：`res/layout/file_row.xml` 的 `row_chevron` 从字符 TextView 改成矢量 ImageView，但 `MainActivity.kt` 里仍是
`v.findViewById<TextView>(R.id.row_chevron)`。Kotlin 的 `findViewById<T>` 是**编译期不校验、运行期插入 checkcast**，
所以编译能过、一渲染列表就抛 `ClassCastException`（TextView cannot be cast to …），页面直接崩。
**修复**：改成 `findViewById<View>(R.id.row_chevron)`（只设 visibility 用 View 就够）。
**How to apply（改版纪律）**：
1. 任何控件从 TextView 改成 ImageView/Button（或反过来）时，Kotlin 侧必须同步改泛型；漏改 = 运行期闪退。
2. 改完跑一次全量交叉核对：把所有 `findViewById<X>(R.id.Y)` 的 X 与 `res/layout/*.xml` 里 Y 的实际标签类型逐一比对（182 个 id 用脚本比对过，本轮只有 row_chevron 一处不匹配）。
3. 同一个 id 在多个布局里必须是同一类型，否则强转会时灵时不灵。

## 2026-11-05 手势方向锁：横滑太灵敏抢走下拉刷新

**现象（用户原话）**："守护APP左右滑动做的太灵敏了 有时候我下拉 但还没下拉完就触发了左右滑动 导致下拉刷新失败"。
**根因**：ViewPager2 内部的 RecyclerView 判横向只看横向位移（横向过 touchSlop 就抢下手势），完全不看纵向位移。
下拉途中手指横漂一点，横向就被抢走 → 页面里的 PullRefreshLayout 收到 CANCEL，下拉刷新中途夭折。
子页面浮层 SwipeOverlay 的横滑判定同样只看 dx>dy，手势会串。

**改动**（app/src/main/java/com/lbzz/servicemanager/）：
- 新增 `GestureGateLayout.kt`（extends FrameLayout）：包住 pager 与 overlay，逐帧判方向并回调 `onVerticalIntent`。
  判横向 = absDx > touchSlop*3 且 absDx > absDy*1.5；判纵向 = absDy > touchSlop 且 absDy >= absDx*0.8（斜着下拉也算下拉）；两者都成立以横向为准；都不成立保持原判定（不来回抖）；UP/CANCEL 解除。
- `SwipeOverlay.kt`：加 `var verticalIntent`；加 verticalLocked（判纵向后本次手势不再考虑横滑）；横滑门槛从 touchSlop 收紧到 32dp 且需 dx > dy*1.5。
- `PullRefreshLayout.kt`：确认下拉/上拉时 `parent?.requestDisallowInterceptTouchEvent(true)`，UP/CANCEL 时 `false`。
- `MainActivity.kt`：gate 回调里设 verticalGesture / overlay.verticalIntent / `(pager.getChildAt(0) as? RecyclerView)?.requestDisallowInterceptTouchEvent(vertical)` / updatePagerInput()；
  `updatePagerInput()` 里 `pager.isUserInputEnabled = !overlayBlocks && !verticalGesture`。
- `res/layout/page_shell.xml`：pager 与 overlay 包进 GestureGateLayout（@id/gesture_gate）。

**Why**：光关 `pager.isUserInputEnabled` 不够——已经起手的横向拖拽还会把内容抢走。
必须 `requestDisallowInterceptTouchEvent(true)` 打在 pager 内部的 RecyclerView 上（自身打 flag 才会跳过 onInterceptTouchEvent）。
**How to apply**：App 里凡有"横向翻页 + 纵向滚动/下拉"并存的地方，都要有一层统一方向锁，且下拉要判得比翻页早（纵向 8dp 就锁，翻页要 24dp+ 才认）。
