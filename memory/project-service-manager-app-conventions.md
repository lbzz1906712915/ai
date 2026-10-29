---
name: project-service-manager-app-conventions
description: 守护 APP 的稳定交互契约：动态词典、链路区分、诚实状态和统一页面壳层
type: project
scope: global
created: 2026-09-09
updated: 2026-10-29
---
守护 APP 的接口名称由守护自描述动态提供；局域网、隧道、本地用不同颜色区分。主按钮、次按钮、危险按钮和加载态保持统一语义，异步数据先显示骨架/读取中，未知状态不能猜成关闭或失败。

视觉基础沿用黑底面板和冰蓝/绿/红/紫/琥珀语义色（#000000、#151F28、#83C9F4、#70DEA7、#F06A75、#C5A0F5、#E5BD71）。导航（2026-10-28 用户改版）改为纯滑动：底部 Dock 整条撤掉，ViewPager2 两页——第 1 页＝AI 聊天页，第 2 页＝首页（服务列表 + 下方同段的常用工具入口卡）；启动落在聊天页，向右滑出首页、向左滑回聊天。覆盖层子页面栈不变，系统返回与页面返回共用同一层级栈。刷新用真实推送或明确动作，不靠界面轮询。

聊天后端已于 2026-10-28 从 Goose 整体切换为 Pi，Goose 同日彻底删除（brew formula block-goose-cli、/Applications/Goose.app、~/AI/agents/goose、~/.local/share/goose、守护托管槽位与投影层全部移除）：接口 `/api/v1/pi/{sessions,session,models,prompt,session-delete}`，守护桥 `guard/pi_chat.py` 长驻 `pi --mode rpc` 子进程（JSONL stdin/stdout，命令带 id 关联 response）。Pi 数据目录归位 AI 资产仓库 `/Users/mac/AI/agents/pi`（`~/.pi/agent` 是指向它的软链，终端与守护共用），`.gitignore` 已忽略 `agents/pi/`、`agents/crush/`。守护 launchd 的 PATH 没有 homebrew 的 node，pi 拉起时要在 PATH 前补 `/opt/homebrew/bin`——该补丁收敛为 `pi_chat.launch_env()`，rpc 桥与修复流程共用。原 `com.goose.env` LaunchAgent 改名为 `com.pi.env`：pi 的 models.json 用 `$TOKENHUB_API_KEY`/`$META_API_KEY` 环境变量引用密钥，这个作业不能删只能改名。

连接修复（`POST /api/v1/repair/run`）走 `repair._pi()`：`pi --print <诊断词>`（可带 `--model provider/id`），timeout 180，回包 `via:'pi'`。模型库（harness/models 接口，额度页数据源）改为纯守护侧清单：Goose 投影层（供应商 JSON 读写+重启）整体移除，改动只落 `~/.guard/models.db`；`_require_provider` 认库内供应商 + 静态展示名表（bai/meta/tokenhub-gpt/deepseek-official），保证删光后还能加回。App 内部 id（`page_goose_chat.xml`/`gooseChatStream`/`goose_chat_entry`）刻意保留不改名，避免返工；对外文案已全改 Pi（修复对话框「由守护调用 Pi…」；输入框 hint 后改为「键入…」）。环境位置：node 是 brew 管理（/opt/homebrew，v26.7.0），python3 是系统 CLT 3.9.6（守护 plist 写死其路径）——两者都不搬进 AI 资产仓库。

Pi RPC 协议硬教训（2026-10-28 卡住事故）：`prompt` 命令的 response 秒回 `disposition:started`，只代表"已受理"，绝不代表回答完成——轮次结束的唯一权威信号是 `agent_settled` 事件；桥循环若把"响应已回+短暂静默"当结束，工具执行/模型思考的静默期会提前发 done，App 显示空回复而 pi 还在跑（回归测试 `tests/test_pi_chat.py` 钉死）。工具事件 `tool_execution_start/end` 带 `toolName/args/result/isError`，守护侧映射成中文动作（bash→执行命令、read→读取文件、edit→修改文件、grep→搜索内容、ls→列目录、find→查找文件、write→写入文件）并附 `detail`（command/path/pattern 之一，截 100 字）；App 把同标题"进行中"行就地刷成"完成/出错"，行都收进靠左的「🧰 工作过程」大抽屉（见下条展示契约）。本轮只有工具/思考活动没有文字时，空气泡直接撤掉不留"（本轮没有回复）"。`buttonLoading` 清空文字前必须冻结当前宽度，否则 wrap_content 按钮（聊天页发送）会缩块。

模型 chip 数据源改为 `GET /api/v1/pi/models`（平面数组 `[{provider,id,name}]`，来自 pi `get_available_models`；pi 该命令无视 settings 的 enabledModels，守护侧按 `<agent>/settings.json` 的 `enabledModels` 过滤）。实际可用网关配在 `<agent>/models.json`：`tokenhub`（api.tokenhub.market，deepseek-v4-flash，默认）与 `metacn`（nan.meta-api.vip，gpt-6-luna；原 gpt-6.1-sol 已按用户要求删除）；内置 meta 的 muse 模型走 api.meta.ai，本机网络不可达，已用 `enabledModels: ["tokenhub/*","metacn/*"]` 排除。选中存本地随 `POST /api/v1/pi/prompt` 的 `provider`/`model` 下发（守护发 `set_model`）；旧 harness 选择不在 Pi 清单里时 App 不传、跟随 Pi 当前模型。chip 文案只显示模型名，未选择显示"默认"。额度页的 harness 模型库与聊天无关，保持原样。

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
