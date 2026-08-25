# ClawDeck — Sync 2.0 设计稿（v0.1）

**定位**：OpenClaw Gateway 的 Android 原生控制台。不是 CrushBridge 的兼容客户端，也不只是聊天软件。

**项目边界**：新建独立仓库 `lbzz1906712915/ClawDeck`；旧 `CrushSync` 保持独立、只作历史客户端维护。首版不改 CrushSync，也不引入 CrushBridge。

## 已确定决策

| 项目 | 决策 |
|---|---|
| 名称 | **ClawDeck** |
| Android 包名 | `com.lbzz.clawdeck` |
| 技术栈 | Kotlin、Jetpack Compose、AndroidX、OkHttp WebSocket、Room、DataStore、WorkManager |
| 最低系统 | Android 8（API 26）：通知渠道、后台限制和安全存储行为可控 |
| 通信 | 直连 OpenClaw Gateway WebSocket / Gateway Protocol；不用 OpenAI HTTP 兼容接口 |
| 鉴权 | OpenClaw 设备配对 + 设备专属 operator token；不在 App 保存 Gateway 共享 token |
| 会话范围 | 当前设备凭据有权限可见的**全部 OpenClaw session**；默认隐藏内部会话，可筛选显示 |
| 旧代码复用 | 仅择取 Markdown、消息渲染经验等无业务耦合部分；不搬运 CrushBridge、SSE、HTTP token 与旧连接解析逻辑 |

## 产品原则

1. **Gateway 是事实源**：会话、消息、run 终态和中止状态不由客户端猜测。
2. **本地数据库是离线/重连镜像**：只用于快速展示、去重、未读与通知事务；重连后以 Gateway 回补纠正。
3. **通知晚于落地**：只有最终消息已被 Gateway 持久化、ClawDeck 已写入本地并提交会话 UI 状态后，后台会话才通知。
4. **协议能力探测**：连接成功的 `hello-ok` 返回 Gateway 支持的方法/事件；ClawDeck 基于它启用功能，不假设所有版本都一样。
5. **协议隔离**：所有 Gateway 帧与版本差异都封在 `gateway/` 模块，UI、数据库、通知层不得直接依赖原始 JSON。

## 通信与配对

### 首次连接

1. 用户在已授权的 OpenClaw Control UI 生成设备 setup code / QR。
2. ClawDeck 扫描 QR 或录入 setup code，建立受信任的 `wss://`（或本机安全链路）连接。
3. Gateway 成功后下发该设备可用的 operator device token。
4. Token 仅加密存储在 Android Keystore 保护的存储中；绝不进入源码、日志、备份或截图。
5. 后续使用 device token 自动连接；设备丢失时在 Gateway 单独撤销，其他客户端不受影响。

ClawDeck 的目标授权为 `operator.admin`，以启用全部 Gateway operator 管理功能（读写、配置、审批与设备管理）。客户端仍必须通过 OpenClaw 正式设备配对取得该权限；实现不得依赖共享 token 或猜测未被 Gateway 授予的 scope。

### 网关 RPC 映射（M0 已从实际源码核验，非文档假设）

已验证事实源：`dist/schema-BuOFpc7K.js`（schema）、`dist/chat-DPrylHin.js`（chat handler）、`dist/sessions-Cs087TE0.js`（sessions handler）、`dist/server-methods-C4KugcqZ.js`（方法清单）。

| ClawDeck 功能 | Gateway Protocol（参数核验） |
|---|---|
| 会话总目录 | `sessions.list`（`{limit?, offset?, activeMinutes?, includeGlobal?, includeUnknown?, configuredAgentsOnly?, includeDerivedTitles?}`）、`sessions.subscribe`（无参） |
| 新建/改名/置顶/未读/归档/删除 | `sessions.create`、`sessions.patch`（`{key, agentId?, label?, category?, archived?, pinned?, unread?, thinkingLevel?, fastMode?}`）、`sessions.delete` |
| 打开聊天历史 | `chat.history`（`{sessionKey, agentId?, limit?(1..1000), offset?, maxChars?(1..500000)}`）；超长单条按需 `chat.message.get`（`{sessionKey, agentId?, messageId, maxChars?(1..2000000)}`） |
| 启动单会话元数据 | `chat.startup`（历史 + agents + metadata）或 `chat.metadata`（`{agentId?}`） |
| 实时会话消息 | `sessions.messages.subscribe`（`{key, agentId?}`）+ 连接的 chat 生命周期事件 |
| 发消息 | `chat.send`，**必须**带客户端生成的 `idempotencyKey`（NonEmptyString），另支持 `sessionId?/agentId?/message/thinking?/fastMode?/deliver?/attachments?/systemInputProvenance?...` |
| 终止（网页端 Stop 同语义） | `chat.abort`（`{sessionKey, agentId?, runId?, preserveSideRuns?}`）；另有 `sessions.abort`（`{key?, runId?, agentId?}`），但 Control UI Stop 用的是 `chat.abort` |
| 断线回补 | 重连后 `sessions.list` + 每个已订阅/有未决 run 的 `chat.history` |

**chat 事件四态（`ChatEventSchema` 联合）**，均带公共字段 `{runId, sessionKey, agentId?, spawnedBy?, seq}`：

| event.state | 含义 | 关键字段 |
|---|---|---|
| `delta` | 增量输出 | `deltaText`、`replace?`（true=全文替换刷新）、`message?`、`usage?` |
| `final` | 成功终态 | `message?`、`usage?`、`stopReason?` |
| `aborted` | 用户/协调方中止 | `message?`、`errorMessage?`、`stopReason?` |
| `error` | 失败 | `message?`、`errorMessage?`、`errorKind?(refusal/timeout/rate_limit/context_length/unknown)`、`usage?`、`stopReason?` |

`chat.send` 立即确认并返回 `runId` 与 started 状态；正文和终态从 Gateway 的实时事件接收。不可把 HTTP 成功或“文本暂时不再增长”当作完成。终态判定**必须**以收到 `final`/`aborted`/`error` 事件（或等价的 terminal run 状态）为准。

## 会话与可见性

- "所有 session"指当前设备 token 在 Gateway 规则下**有权读取的全部 session**，不是绕过权限读取隐藏/他人 session。
- 默认列表显示人主动管理的会话；顶部筛选可展开：Agent、置顶、未读、归档、运行中、全部、内部。
- 内部会话（cron、subagent、ACP 等）默认折叠，避免污染日常聊天；开启“内部”后可查看详情。首版只允许对明确可写的会话执行管理操作。
- 会话标题、分类、置顶、归档、未读等以 Gateway `sessions.patch` 返回结果为准；本地先乐观更新，失败即回滚并提示。

## Run 状态机与通知保证

### 状态

```text
IDLE
  └─ send → STARTING(runId)
       └─ gateway started → RUNNING
            ├─ chat/message delta → RUNNING（更新临时展示）
            ├─ abort → ABORTING
            └─ terminal event → FINALIZING
                  ├─ final history 同步成功 → COMMITTED
                  │     ├─ 当前前台会话：UI 展示完成，不发系统通知
                  │     └─ 后台/未打开会话：发一次系统通知 → NOTIFIED
                  └─ 同步失败/断线 → RECOVERING（重连回补后再进入 COMMITTED）
```

### "落地后才通知"的精确定义

针对后台会话，通知的前置条件必须同时成立：

1. Gateway 已明确给出该 `runId` 的终态（正常完成、中止或错误）；
2. ClawDeck 通过最终历史/消息订阅取得最终可展示消息；
3. 在一个 Room 数据库事务中写入最终消息、run 终态、会话摘要、未读状态；
4. UI 数据流已收到该事务后的状态。若该会话正在前台，等待当前消息列表的提交/绘制回调；
5. `notification_receipts(sessionKey, runId)` 中不存在该 run 的已通知记录。

第 3 与第 5 步同一事务完成：先持久化、再投递系统通知，因此崩溃/重连不会提前通知或重复通知。后台会话通常没有实际可见的聊天 View；这里的“展示完成”严格定义为**可立即打开并展示的最终 UI 状态已提交**，而不是错误地等待一个不存在的后台 View 绘制。

通知内容：会话标题 + 最终回复摘要；点击进入已同步的对应 session。中止的 run 默认不弹“完成”通知；只有用户离开该会话且确实存在需要阅读的部分输出时，才按“已中止”单独提示。

## 与网页端一致的中止行为

- 运行中主操作按钮为 **Stop**。
- Stop 调用 `chat.abort({ sessionKey })`，这正是 Control UI 的语义：终止该会话当前活跃 run。
- 终止确认前显示“正在停止”，不伪造已终止状态。
- Gateway 保存的部分回答保留在聊天记录里，按终态标记“已中止”；不把半截文本伪装成完整回复。
- 后续普通消息遵循 Gateway 的队列规则；后续增强可提供网页同等的 Steer（插入/引导当前运行）。

## 信息架构与界面

### 1. 会话 Deck（首页）

- 顶部：搜索、筛选、连接状态、New Chat。
- 分段：Pinned / Unread / Recent / Archived；按 Agent 筛选。
- 会话行：标题、最后消息摘要、时间、agent/model 标签、未读点、运行中圆点、错误/中止标记。
- 长按/更多菜单：重命名、置顶、标已读/未读、归档、删除、Fork（后续首个增强项）。
- 视觉：深石墨背景、低饱和青绿强调、细分隔，避免旧 Sync 的大玻璃卡和过重装饰。

### 2. Chat Deck（聊天页）

- 顶栏：返回、标题、运行状态、模型/会话状态、更多菜单。
- 消息：阅读优先；用户/助手/错误/中止清晰区分。工具过程默认折叠成进度条目，可展开查阅；不把工具 XML 泄漏为聊天正文。
- 输入区：附件入口（v1 先预留）、文本框、发送；运行中换为 Stop，队列消息有明确标签。
- 底部运行条：显示“正在思考/调用工具/等待结果/正在停止”；离开页面仍持续同步。
- 视觉参考 Control UI 的信息层级，而非复制桌面三栏布局。

### 3. 设置与连接

- Gateway 列表：已配对网关、连通状态、最后同步、移除设备凭据。
- 通知：总开关、仅后台会话、内部会话通知、摘要隐私开关。
- 数据：缓存大小、手动重新同步、清空本地缓存（不删除 Gateway 会话）。
- 不在 v1 放入网关配置编辑、shell/终端、权限审批、密钥管理。

## 可靠性策略

- WebSocket 断线：指数退避 + 网络恢复触发重连；不把短暂断线标为 run 失败。
- 重连：恢复会话订阅，针对活跃/未完成 run 回补历史；基于 messageId 与 `sessionKey + runId` 去重。
- 每次发送使用稳定幂等键；网络重试不得产生重复提问。
- 应用切后台：前台服务仅在存在活跃 run 或需要可靠同步时运行；无活跃工作时释放，避免常驻耗电。
- 系统通知：Android Notification Channel 分为“回复完成”“异常/中止”；通知权限被拒绝时仍完整同步未读状态。
- 兼容性：协议版本、方法与事件以 `hello-ok` 特性清单为准；不支持的能力禁用并给出可理解提示。

## 实施里程碑与验收

### M0 — 协议验证（做中，源码静态核验完成）
- ✅ 已从实际源码静态核验本机版本（2026.7.1）的 RPC 参数与 chat 事件四态（见上方“网关 RPC 映射”表）。已确认 `chat.abort` 即网页端 Stop 方法，`chat.send` 必须带 `idempotencyKey`。
- ✅ 已用只读临时 WebSocket 探针连接本机运行中 Gateway，确认真实 `hello-ok`：协议 **v4**、Gateway **2026.7.1**、`policy={maxPayload:26214400,maxBufferedBytes:52428800,tickIntervalMs:30000}`，并确认其 features 同时公布 `chat.abort`、`chat.send`、`sessions.list/subscribe/messages.subscribe`、`sessions.abort` 与 `chat/session.message/session.operation/session.tool/sessions.changed` 等事件。
- ⚠️ 实时 session 结果行与 chat 事件录制暂被 Gateway 授权状态阻塞：当前本机共享 Gateway token 虽握手身份为 `operator`，协商 scopes 实际为 `[]`；调用只读 `sessions.list` 被拒绝为 `missing scope: operator.read`。ClawDeck 必须通过设备配对取得 Gateway 实际授予的 device token；产品目标是 `operator.admin`。
- ⏳ 待补：在获得授权后，以一次可撤销的测试设备配对取得最小权限 device token；抓取 `sessions.list` 结果行及不含正文的订阅/chat 事件夹具，完成后立即撤销测试 token。
- 验收：确认 session 订阅、chat 事件、终态字段、设备配对细节，避免按文档猜字段。

### M1 — 安全连接与会话目录
- QR/setup code 配对、operator.admin device token、重连、`sessions.list/subscribe`。
- 验收：可看见全部有权 session；新建、改名、归档、删除准确反映到 Control UI。

### M2 — 聊天与最终一致性
- history、send、流式展示、断线回补、消息去重。
- 验收：同一 session 在 Control UI 与 ClawDeck 双端操作，不丢消息、不重复发送。

### M3 — Stop 与可靠通知（核心）
- `chat.abort`、终态状态机、Room 通知回执、后台通知。
- 验收：在后台 session 完成后，通知发出前最终消息已在本地可打开；中止显示部分输出和中止状态；重连/杀进程不重复通知。

### M4 — UI 打磨与增强
- Control UI 风格重绘、内部会话筛选、工具折叠、模型/会话覆盖、附件与 Fork。

## 明确不做（v1）

- CrushBridge 协议兼容层。
- CrushBridge 兼容层或由 App 猜测 Gateway 权限。
- 在未获得明确授权前新建 GitHub 仓库、推送、编译或安装 APK。
