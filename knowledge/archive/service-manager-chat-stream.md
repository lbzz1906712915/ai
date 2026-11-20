---
name: service-manager-chat-stream（已退役）
description: 聊天流的硬口径——SSE 转发必须 read1、prompt 按 requestId 幂等、会话尾部悬空轮次要 abort 后重发、终态只认
aliases: 聊天流, SSE, 幂等, abort, 流式输出
type: feedback
scope: global
status: archived
created: 2026-11-20
updated: 2026-11-20
---

> 2026-11-20 退役：这类开发经验属「代码里随时能查到」的实现细节，不进现行记忆；原文留档仅供取证，不作现行口径。



<!-- claim: id=C-a1766a kind=rule since=2026-11-06 links=- -->
### SSE 转发必须 read1，不能 read(amt)
**SSE 转发必须 read1，不能 read(amt)**：Python `http.client.HTTPResponse.read(amt)` 是"攒满 amt 字节才返回"的缓冲语义，`read1(amt)` 才是"缓冲区有几个字节吐几个字节"。桥侧 `_relay` 与 `_track_once` 曾都写 `read(4096)`：小事件（首连 server.connected、轮次增量 deltas、10s 心跳）永远凑不满 4KB 全部滞留缓冲，连带 App 消息流整体不实时、轻轮次几乎只能靠 idle 历史兜底才见内容；守护 reader 拿不到心跳，`guard.log` 每 ~63 秒刷一次"桥事件流瞬断（timed out）"。chunked 响应也不保证分块及时返回，chunked ≠ 流式。任何 Python SSE/流式转发代码一律 `read1(...)`，评审时看到 `read(数字)` 转发流直接列为缺陷。一级分流：分别抽测 serve:4096/event 与桥:8897/event 各 ~10 秒——桥 0 字节＝桥转发层；桥有数据守护没有＝守护 reader；都同迟＝引擎。

<!-- claim: id=C-2c2b27 kind=fact since=2026-11-06 links=- -->
### prompt 按 requestId 幂等
**prompt 按 requestId 幂等**：App 早在请求体里带了 `requestId` 幂等键，宿主端原先完全没用它，导致"发送失败 → 出现两条同名会话"（同一 requestId 在 56ms 内 POST 两次，守护理两次都当新消息，各建一个 opencode 会话）。`/api/v1/bridge/prompt` 的幂等闸 `_prompt_idem_enter` / `_prompt_idem_settle` / `_prompt_idem_fail` + `_PROMPT_IDEM` 表（TTL 600s，并发等待 30s）：同键重复 POST 直接回放第一次的成功响应（`data.sessionId` 一致）不再碰 serve；首次真发**失败**要 fail 退坑，让同 requestId 的重试能真发（失败不能被回放锁死）；并发同键等首次落账后回放，落账只存成功 payload；无 requestId 的旧客户端不经闸门。enter/settle/fail 三段都要在——成功 settle、BridgeChatError 和兜底 except 里都要 fail，漏掉任一段要么锁死重试、要么回归双开。改 control.py 要重载守护主进程（`launchctl kickstart -k gui/$(id -u)/com.guard.daemon`），只重启 bridge 不加载新代码。

<!-- claim: id=C-64d125 kind=judgment since=2026-11-06 links=- -->
### 会话尾部悬空轮次要 abort 后重发
**会话尾部悬空轮次要 abort 后重发**：serve 用会话尾部轮次状态判断忙闲，悬空的 assistant 尾消息（`finish=None`、tokens 全 0、无 completed）让 busy 判断永远为真，后续 prompt 只入队不执行且**无任何错误信号**——用户看到的是"消息入库 200，但完全不响应"。排查这类"发消息没响应"先取 `GET /session/{sid}/message` 看尾部，是悬空就直接 abort + 重新发，不必去查 serve/provider 全局健康（故障是会话级的，不是服务级的）。修复手法：① `POST /session/{sid}/abort`（body `{}`）清掉悬空轮次；② abort **不会自动续跑**排队期间的旧消息，要用相同文本重新 `POST /session/{sid}/prompt_async`；③ 重新发后轮次正常跑，代价是 transcript 多一条重复 user 消息。桥侧已做自愈：`send_prompt` 前做尾部悬空检测（`_tail_dangling`：尾消息 role=assistant、finish=None、tokens 全 0、无 completed），命中且会话不在桥忙闲跟踪（真跑轮次时占位是正常瞬态）才 `bridge.abort(sid)` 清尾再发。读轮次状态要看 `finish`/tokens 字段，不能只取首个 text part——轮次刚启动时 step-start 阶段 text part 为空，会误判"零产出"。

<!-- claim: id=C-cae66d kind=rule since=2026-11-07 links=- -->
### 终态靠快照自愈，不靠轮询
**终态靠快照自愈，不靠轮询**：opencode 的终态事件 `session.idle` 没有重放，任何一跳错过就永久卡"思考中"。修法＝守护读 serve 事件流每次（重）连后先广播合成事件 `bridge.status.snapshot`（properties.active＝当前 busy 会话清单），bridge.py 再加快照 ticker，有订阅者且桥活着时每 15 秒广播一次；端上 `session.idle` 与快照两条路都校正，错过的终态最长约 5 秒（重连周期）补上。**快照的"不忙碌"只能补漏错过的终态，不能当提前收尾的判据**（2026-11-07 反证：旧口径"快照说不忙但渲染态还在流式中就地收尾＋历史回填"导致任务未结束就提前显示结束标志、暂停按钮错变发送按钮——发送瞬间引擎尚未登记忙碌，快照仅反映瞬时状态）：流式会话收尾只认引擎终止事件，发送后本地即时标记运行、约 20 秒内禁止结束判断，后台返回的快照只做单次补收尾。App 侧不再有轮询循环（12 秒看门狗/pollWorking 已删），闪烁从机制上消失；引擎异常收尾三连发 `session.error → session.status idle → session.idle`（事件序已实测），`session.error` 必须当终态处理：红字"本轮异常中断：<信息>" + turnErrored 置真 + finishStream 收尾；用户自己按停止的不重复报错。轮次缓冲/seq、`/bridge/turn` 断线续传、三层保险丝、CONTINUE 续跑、queued 排队、轮次记账与状态落盘（bridge-turns.json）已于 2026-11-06 全部退役，不再复用；同会话连发直接放行（OpenCode 引擎自己按会话串行排队）。

<!-- claim: id=C-f2a49f kind=rule since=2026-11-06 links=- -->
### 空白 delta 过滤口径两端口径必须一致
**空白 delta 过滤口径两端口径必须一致**：模型每轮工具调用前会夹一个只含 `'\n\n'` 的 text 块（`text_start/text_delta/text_end` 三件套，多个 provider 通用）。守护 `_map_event` 只认 `text_delta`、丢掉块边界信息，把空白原样转成 delta 事件，App 侧无条件 `t.text += add` 累加，回复气泡里堆出空白把上方抽屉顶出视野；历史回放路径用 `_text_of(...).strip()` + `if text:` 过滤过空白——**只有流式路径有症状**，两端口径不一致才是根因。修法在守护侧：新增 `_TextStream`（`guard/pi_chat.py`），按 assistant 消息为单位过滤——`message_start`（role=assistant）重置状态，消息开头空白直接丢，消息内空白先扣着等下一段正文到了再补发（保序），消息结尾空白永不补发；`prompt()` 与 `_ingest_recovered()` 两个调用点各自持有本轮 stream。涉及"文本按块/按消息裁剪"的逻辑，流式路径与回放路径必须同一口径，别只在展示层补一刀；`text_start/text_end` 带权威 `content`，是判定"整块纯空白"的依据。

<!-- claim: id=C-016015 kind=rule since=2026-11-07 links=- -->
### serve 的 /message 是倒序且限量，必须在桥侧翻正
**serve 的 /message 是倒序且限量，必须在桥侧翻正**：v2.2.6 的 `GET /api/session/{id}/message` **默认只回最新 50 条、且按新→旧倒序**，limit 上限 200（传 500 直接返回 0 行，不是报错）。守护与 App 的历史契约是**旧→新全量**，所以桥的 `_messages_v1` 必须把返回数组 `reverse()` 翻成正序，且请求侧统一补 `limit=200`（桥的 `_messages_fresh` 对无 limit 的 `/session/{id}/message` 注入）。2026-11-07 实测症状：App 上"用户消息被吃掉、没有任何交代、任务直接结束"——引擎侧 12:19 那轮其实正常跑完并写了总结，但守护侧历史因倒序取数把**最新轮次当成第一条**，尾部悬空判定与轮次切分全部反向，于是 App 看到的是空/错位的历史。**Why:** 引擎换了版本但守护/桥的取数口径没跟上，症状伪装成"模型没干活"。**How to apply:** 任何"消息消失/任务无声结束"的排查，先直接打 serve 的 `/api/session/{id}/message` 拿原始数组，看引擎侧到底有没有存到那一轮；守护侧看不到不代表引擎没存。核对顺序永远以引擎原始返回为准。

<!-- claim: id=C-d35f85 kind=rule since=2026-11-08 links=- -->
### keep_running 裁尾只在"真没跑完"时删正文，旗标要跟实话走、判据取引擎侧完成标记
**keep_running 裁尾只在"真没跑完"时删正文，旗标要跟实话走、判据取引擎侧完成标记**：`GET /api/v1/bridge/session` 的 `keepRunning=1` 意思是"允许守护删掉进行轮的未完成正文当抽屉种子"。2026-11-08 修复前的两个毛病叠加：① App `selectSession` 把它写死在 URL 里常带，等于每条历史请求都自白"这轮没跑完"；② 守护 `get_session(keep_running=True)` 只要尾部是 assistant 正文就删，不看引擎侧完成标记——平铺一轮在平板上正常跑完，手机端打开回放历史，刚完成的总结被当"未完成正文"吞掉（实测同会话 rounds=3 回包 11 条停在 thought、totalMessages=11；不带旗标是完整 12 条）。根源口径（2026-11-08 用户定"成熟做法是别动消息内容，从根源解决"）：**端上只在 `runNow`（liveWorking 快照说在跑）时才带 `keepRunning=1`，跑完的会话请求不带**，服务端对已完成内容零加工；守护侧另保留引擎事实兜底——裁尾前看尾部 assistant 的完成证据（`info.finish` 非 None 或 `info.error` 或 `time.completed` 存在即已完成、一律不删；三者皆无才算在跑才裁），防端上快照过期的竞态（快照说在跑、取数时其实已收尾，端上 runNow 判断会错杀全文）。v2 引擎的 /message 里 `finish` 字段恒缺，完成证据实际靠 `time.completed`，判据要把这三个都列上。端上 `buildHistory(dropAfterLastUser=runNow)` 自己也有一份同款裁剪，和服务端兜底口径一致；改任何一端要先对齐两份口径。**Why:** 引擎事实和请求旗标是两回事；旗标写死或护栏只看请求参数，都会把"刚跑完"误判成"没跑完"。**How to apply:** 请求参数必须语义诚实（标志位只在状态为真时送），服务端凡"删未完成内容"的分支一律以引擎侧完成标记（completed/error/finish/tokens）定性再删；这是同一纪律在两端各落一半。

<!-- claim: id=C-ac88c3 kind=judgment since=2026-11-06 links=- -->
### 后台被系统冻结，回前台一次性补数
**后台被系统冻结，回前台一次性补数**：应用进后台被系统冻结进程时，不仅 SSE 连接断开，连重连定时器也一并停摆——"后台等待期间没响应、回前台不动"要先归因进程冻结，不是网络或服务端问题。修法：回到前台立即重建事件流，并拉取当前选中会话的最新历史做一次性补数，不改动消息流本身逻辑、不加定时任务；推送方案仅在"后台等待"场景才有实际意义。

<!-- claim: id=C-98dc30 kind=rule since=2026-11-06 links=- -->
### 其他已定口径
**其他已定口径**：opencode 的 `message.part.delta` 不带 part 类型，靠 `message.part.updated` 建 partID→类型映射、先到缓存后到按类型补发、始终没到则丢弃；Envelope 回包 data 平铺进顶层，App 读字段优先顶层、data 嵌套兜底；urllib 默认 UA 会被 opencode.ai 前置 Cloudflare 403，守护侧拉公开端点必须显式设 User-Agent；客户端断线 ≠ serve 故障，"连 serve 发请求"（可重试重拉）与"回写客户端"（BrokenPipe 静默返回）分开；孤儿 serve 占 4096 导致新桥永远认领不到，启动前先按端口清残留，桥重启不杀还在跑的 serve（认领而非夺生）；会话按项目目录（serve cwd）隔离，`GET /session` 只回本项目会话，全量列表要 `GET /project` 取 worktree 后逐个带 `x-opencode-directory` 头查并按 id 合并去重，`?directory=` 只做精确目录过滤。

<!-- claim: id=C-024ad1 kind=rule since=2026-11-08 links=- -->
### 历史取数上限回归（2026-11-08 实测）
**历史取数上限回归（2026-11-08 实测）**：v2.2.6 /api 前缀适配把 `_serve_path` 的段位整体后移一格，`_messages_fresh` 仍按 seg[0]=='session' 判断，limit=200 从此注入不上，桥取会话历史只剩 serve 默认的最新 50 条——更早的轮次、"这轮调了哪些工具"的细节全回放不出来（用户报"过程展示太笼统"排查时实证；端上表现为打开会话只有最近几条，且不分页也不报差多少）。修法：seg[:1]==['api'] 时把段位表整块后移一格再判，锁死在 tests/test_bridge.py 的 MessagesWindowTest（注入、限参不改、别路径不搭车三条）。**Why:** 前缀适配只加了一行拼接，没想到后面的判断口径也依赖段位；带条件注入的凭据类参数，适配层一动必须回查所有调用点。**How to apply:** 凡"按路径段位路由/判断"的工具函数，前面再给同一函数包一层路径翻译时要一并回查段位口径；怀疑历史被截，先直接打 serve 原生 `/message?limit=200` 对比桥回包条数。

<!-- claim: id=C-6d2396 kind=rule since=2026-11-10 links=- -->
### 供应商透传的英文报错要翻人话（2026-11-10 用户报"Upstream request field 是啥"）
**供应商透传的英文报错要翻人话（2026-11-10 用户报"Upstream request field 是啥"）**：网关转发模型厂失败时，serve 的 session.error 原文是英文（`Upstream request failed: [unsupported_country_region_territory] Country, region, or territory not supported`，HTTP 403 / code upstream_error），App 当场甩出来用户看不懂。落点两处、口径镜像：① 守护 `guard/bridge.py` `friendly_error()`——认不出 code/msg 时原样透传的兜底前面加规则：含 `unsupported_country_region_territory` ＝"服务商中转出口被按地区拒收（重试多半没用），换模型更实际"；含 `upstream` ＝"供应商临时出错，稍后再试，反复出现就换模型"。② App `MainActivity.kt` 的 `session.error` 分支——现场报错不走 friendly_error（那是历史回填 role:'error' 用的），同两条规则要在端上再写一份，按 `msg.contains("Upstream", true)` 命中。**Why:** "认不出就原样透传"是兜底，不该成为把英文甩给用户的常客。**How to apply:** 新增英文报错翻认时两端（friendly_error 与 App session.error）同改；改完跑 `tests/test_bridge.py` 全量 + App 侧 `guard_android_build_install`；守护侧改了 bridge.py 必须 `launchctl kickstart -k gui/$(id -u)/com.guard.daemon`。

<!-- claim: id=C-98edea kind=judgment since=2026-11-14 links=- -->
### 打断只留一条终态（2026-11-14 用户报「打断后『已结束』和『已打断』并排」）
**打断只留一条终态（2026-11-14 用户报「打断后『已结束』和『已打断』并排」）**：服务端 `idle` 常常比 abort 回包先到，`finishTurn()` 先按"正常收尾"落了「已结束」，回包再补「已打断」，两条终态同时挂在消息流尾部。修法：用户按停止时同步把本轮标成 `turnAborted` 并清掉尾部终态行，`finishTurn` 的 `bad = errored || turnErrored || turnAborted` 一并抑制「（本轮没有回复）」与「已结束」；电脑端触发打断走 `session.error` 的 abort 分支，同样先落标记再清尾。新一轮 `busy` 时复位。

<!-- claim: id=C-950eb8 kind=judgment since=2026-11-14 links=- -->
### 静默不等于卡住（2026-11-14 用户报「息屏久回来看对话早跑完了，界面却提示 90 秒没有输出、让我打断」）
**静默不等于卡住（2026-11-14 用户报「息屏久回来看对话早跑完了，界面却提示 90 秒没有输出、让我打断」）**：聊天页原来靠"90 秒没有事件"直接往消息流里写一条"引擎卡住、可按停止重发"，这是拿沉默推结论——长工具/长思考本来就没有增量，桥重启后端点状态也可能归零，于是跑完的对话被判成卡死。修法：超 90 秒没有事件先拉 `GET /api/v1/chat/snapshot` 判真忙闲——快照说 `idle` 就地 `finishTurn()` 并静默回填历史；快照说 `busy` 什么都不提示、继续等；快照里认不到这个会话（桥重启后状态归零的典型现场）要连续两次都认不到才收尾，避免新会话首条事件未到被误判。`rebuild()`（进页/重连 resync）同样按快照校正，但"不忙"要过了发送后 20 秒窗口才允许收尾，守住上面 2026-11-07 的盲区纪律。

**Why:** 「消息流迟迟不出最新内容」「发消息没响应」「发一次开出两条会话」「任务异常中断后 App 还在呼吸」四类症状各自有独立根因，但都落在"靠单点信号判断状态"上；快照自愈与幂等闸是同一思路的两次落地。空白累积则暴露了流式与回放两条路径口径分叉的历史欠账。「终态靠快照自愈」的旧口径被 2026-11-07 实测推翻一半：快照"不忙"就地收尾造成任务未结束就提前显示结束标志——发送瞬间引擎还没登记忙碌，快照盲区不可用于提前收尾，只能补漏；同轮实测确认后台冻结会同时掐断连接与重连定时器，故补数动作放在前台恢复时一次性执行。

**How to apply:** 改流式链路先确认 read1 与口径一致性，再谈超时调参；改 prompt 链路确认幂等闸三段齐全；报"没响应"先看会话尾部 finish/tokens；报"卡思考中"先等快照自愈再查引擎。守护 APP 侧改动优先动事件解析（`handleRaw`），守护只改转发；会话状态字段不要再加回会话清单。架构与配置见 service-manager-chat-bridge。

<!-- claim: id=C-a06386 kind=rule since=2026-11-16 links=- -->
### Compose 版聊天页丢了回前台补数（2026-11-16 用户报「后台跑完切回来没最后一段」）
**Compose 版聊天页丢了回前台补数（2026-11-16 用户报「后台跑完切回来没最后一段」）**：Compose 迁移只搬了布局，旧 View 版 `onResume` 的 chat 分支没平移（文件页平了、聊天页没有）。后台冻结期间 SSE 与 90ms 合批一起停摆，轮次在后台结束、终止事件一条没送到，本地 `chat.busy` 残留为真，`refreshHistoryQuiet()` 一进门就早退，最终正文因此不渲染。修法（`ChatScreen.kt`）：`LifecycleEventEffect(ON_RESUME)` → 先 `chat.flushDeltas()` 再 `ChatApi.snapshot()` 问真忙闲；`live == null || live.status != "busy"` 才 `finishTurn()` + `refreshHistoryQuiet()` + `loadSessions()`，仍在跑就不动忙闲、交给事件流；快照拿不到也不动 busy。无论哪种最后都 `streamGen++` 把 `LaunchedEffect(streamGen)` 整条重建（首趟取数只在 `booting` 还立着时跑），续传 `since=lastSeq`，超出守护 500 条环形缓冲由 `resync` 兜底。**Why:** 补数是「回前台」触发的动作，不是新口径；漏掉它的表现和「引擎没回」一模一样，最容易误判成服务端问题。**How to apply:** 迁 Compose 时逐个对照旧 Activity 的 onResume/onStart 分支；凡「后台跑完回前台没内容」，先看端上有没有 resume 补数，再看 `refreshHistoryQuiet` 是否被 `chat.busy` 早退挡住——补数前必须先 `finishTurn()`。
