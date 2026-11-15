# Bridge 聊天

<!-- route: GET /api/v1/bridge/sessions -->

### 调用地址

`GET http://127.0.0.1:18999/api/v1/bridge/sessions`

### 入参格式

**路径与查询参数**

| 名称 | 位置 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- | --- |
| `limit` | 查询串 | integer | 否 | 最多返回的会话条数 |

### 出参格式

Envelope：data.sessions=[{id,name,updatedAt,messageCount,sub?}]

规格里这条接口的出参只登记了类型，没有字段表。

### 调用示例

```bash
curl -X GET 'http://127.0.0.1:18999/api/v1/bridge/sessions?limit=50'
```

### 接口基本说明

**Bridge 最近会话列表（经桥读会话清单）**

标签：Bridge

所属面：管理面　分组：Bridge 聊天

Bridge 最近会话列表（需 X-Android-ID）：经 Bridge 聊天桥读会话清单（serve 侧管理会话；OpenCode 会话按项目隔离，这里合并 serve 上所有项目目录的会话再按 id 去重）；排序：正常会话在前（按更新时间倒序），subagent 子会话（serve 会话行带 parentID，回包带 sub=true）整体垫底，不把派发子任务的探索会话挤出首屏；回包 Envelope（ok/requestId/data.sessions[]，每条 id/name/updatedAt/messageCount、子会话另带 sub=true——只管名字与时间，工作中/最后一轮状态不在这里，从 GET /api/v1/bridge/events 实时拿，避免二手快照的滞后与谎言）；桥不可达或读取失败 502 BRIDGE_SESSIONS_FAILED

本机基址：`http://127.0.0.1:18999`

<!-- /route -->

<!-- route: POST /api/v1/bridge/abort -->

### 调用地址

`POST http://127.0.0.1:18999/api/v1/bridge/abort`

### 入参格式

**请求体**（`application/json`）

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `sessionId` | string | 是 | 会话 id 要打断的会话 |

```json
{
  "sessionId": "..."
}
```

### 出参格式

打断结果（含 aborted 标记）

规格里这条接口的出参只登记了类型，没有字段表。

### 调用示例

```bash
curl -X POST 'http://127.0.0.1:18999/api/v1/bridge/abort' \
  -H 'Content-Type: application/json' \
  -d '{
  "sessionId": "..."
}'
```

### 接口基本说明

**打断进行中的 Bridge 轮次**

标签：Bridge

所属面：管理面　分组：Bridge 聊天

打断某会话在跑的轮次（需 X-Android-ID）：经桥向 opencode serve 发 abort；轮次随事件流的 session.idle 与会话历史如实收尾，「工作中」标记随之消失；幂等——没有在跑的轮次也回 200

本机基址：`http://127.0.0.1:18999`

<!-- /route -->

<!-- route: GET /api/v1/bridge/session -->

### 调用地址

`GET http://127.0.0.1:18999/api/v1/bridge/session`

### 入参格式

**路径与查询参数**

| 名称 | 位置 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- | --- |
| `id` | 查询串 | string | 是 | 会话 id（来自 GET /api/v1/bridge/sessions） |
| `limit` | 查询串 | integer | 否 | 最多取多少条消息（取最近 limit 条后正序返回） |

### 出参格式

Envelope：data={session, messages[]}

规格里这条接口的出参只登记了类型，没有字段表。

### 调用示例

```bash
curl -X GET 'http://127.0.0.1:18999/api/v1/bridge/session?id=&limit=200'
```

### 接口基本说明

**Bridge 单会话历史（正文与思考/工具记录，时间正序）**

标签：Bridge

所属面：管理面　分组：Bridge 聊天

Bridge 单会话历史（需 X-Android-ID）：经桥读会话历史；Envelope 回包 data={session, messages[], totalMessages}（role/text/createdAt，user/assistant 正文外还回放 thought 思考与 tool 动态，时间正序，取最近 limit 条；带 rounds=N 时只回最近 N 轮，totalMessages 是整段对话的消息总数，供端上说明"更早的记录未加载"）；另带 pendingQuestions=该会话此刻挂着的待答提问[{sessionID,requestID,questions}]（空数组＝确认没有，字段缺省＝serve 拉不到＝未知）——提问是一次性事件不在历史里，端上打开会话据此立刻补卡，不用等事件流快照 ticker（2026-11-08 用户报"点进等回答的会话弹窗过很久才出"）；缺 id 400 INVALID_REQUEST；会话不存在 404 NOT_FOUND；桥读取失败 502 BRIDGE_SESSION_FAILED

本机基址：`http://127.0.0.1:18999`

<!-- /route -->

<!-- route: GET /api/v1/bridge/models -->

### 调用地址

`GET http://127.0.0.1:18999/api/v1/bridge/models`

### 入参格式

这条接口没有入参。

### 出参格式

Envelope：data.models=[{provider,id,name}]

规格里这条接口的出参只登记了类型，没有字段表。

### 调用示例

```bash
curl -X GET 'http://127.0.0.1:18999/api/v1/bridge/models'
```

### 接口基本说明

**Bridge 可用模型清单（App 聊天页模型选择器数据源）**

标签：Bridge

所属面：管理面　分组：Bridge 聊天

Bridge 可用模型清单（需 X-Android-ID）：Envelope 回包 data.models[]（每条 provider/id/name），数据源是经桥问 opencode serve 的已配置供应商（GET /provider 的 connected）；桥服务未就绪时经托管机制懒拉起，失败 502 BRIDGE_MODELS_FAILED；App 聊天页模型选择器的数据源

本机基址：`http://127.0.0.1:18999`

<!-- /route -->

<!-- route: GET /api/v1/bridge/model -->

### 调用地址

`GET http://127.0.0.1:18999/api/v1/bridge/model`

### 入参格式

这条接口没有入参。

### 出参格式

Envelope：data.selection={provider,model}|null

规格里这条接口的出参只登记了类型，没有字段表。

### 调用示例

```bash
curl -X GET 'http://127.0.0.1:18999/api/v1/bridge/model'
```

### 接口基本说明

**读取用户当前聊天模型选择**

标签：Bridge

所属面：管理面　分组：Bridge 聊天

读取用户当前聊天模型选择（App 模型页推的、聊天请求顺手记的）：回包 data.selection={provider,model} 或 null；提炼等定时任务按它执行

本机基址：`http://127.0.0.1:18999`

<!-- /route -->

<!-- route: POST /api/v1/bridge/model -->

### 调用地址

`POST http://127.0.0.1:18999/api/v1/bridge/model`

### 入参格式

**请求体**（`application/json`，必填）

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `provider` | string | 是 | 供应商 id（见 GET /api/v1/models） |
| `model` | string | 是 | 模型 id |

```json
{
  "provider": "...",
  "model": "..."
}
```

### 出参格式

Envelope：data={provider,model}

规格里这条接口的出参只登记了类型，没有字段表。

### 调用示例

```bash
curl -X POST 'http://127.0.0.1:18999/api/v1/bridge/model' \
  -H 'Content-Type: application/json' \
  -d '{
  "provider": "...",
  "model": "..."
}'
```

### 接口基本说明

**记录用户当前聊天模型选择**

标签：Bridge

所属面：管理面　分组：Bridge 聊天

记录用户当前聊天模型选择：App 模型页换模型时推一次，聊天请求带 provider/model 时守护也顺手记；持久化到 ~/.guard/bridge_model_selection.json，提炼等无人值守任务跟着它选模型

本机基址：`http://127.0.0.1:18999`

<!-- /route -->

<!-- route: POST /api/v1/bridge/prompt -->

### 调用地址

`POST http://127.0.0.1:18999/api/v1/bridge/prompt`

### 入参格式

**请求体**（`application/json`，必填）

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `text` | string | 否 | 用户消息；带 files 时可为空（text 与 files 至少有一样） |
| `sessionId` | string | 否 | 会话 id；省略=新会话 |
| `provider` | string | 否 | Bridge 模型清单里的 provider；省略=沿用当前 |
| `model` | string | 否 | 与 provider 成对的模型 id |
| `files` | array<object> | 否 | 聊天附件；uri 用上传接口回包里的 path（file:// 绝对路径，文件须存在且 20 MiB 内） |
| `files[].uri` | string | 是 | file:// 开头的电脑侧绝对路径 |
| `files[].name` | string | 否 | 展示名（缺省由 serve 按路径取） |

```json
{
  "text": "...",
  "sessionId": "...",
  "provider": "...",
  "model": "...",
  "files": [
    {
      "uri": "...",
      "name": "..."
    }
  ]
}
```

### 出参格式

Envelope：data={sessionId}

规格里这条接口的出参只登记了类型，没有字段表。

### 调用示例

```bash
curl -X POST 'http://127.0.0.1:18999/api/v1/bridge/prompt' \
  -H 'Content-Type: application/json' \
  -d '{
  "text": "...",
  "sessionId": "...",
  "provider": "...",
  "model": "...",
  "files": [
    {
      "uri": "...",
      "name": "..."
    }
  ]
}'
```

### 接口基本说明

**Bridge 发消息（JSON，立即回 sessionId）**

标签：Bridge

所属面：管理面　分组：Bridge 聊天

Bridge 发消息（需 X-Android-ID）：守护把消息转发 serve 的 prompt_async（轮次本体在 OpenCode 里跑）立刻回 Envelope data={sessionId}；files 是聊天附件（2026-11-10 加号上传）：uri 用 POST /api/v1/files/upload 回包里的 path，serve 收理后按文件字节读入转给模型（图片要走支持视觉的模型；file:// 必须指向这台 Mac 上真实存在的文件，一批最多 8 个、单个 20 MiB 内）；输出与状态走 GET /api/v1/bridge/events（端上自己解析，无二次加工流）；同会话已在跑（桥旁路 busy）直接 409 BRIDGE_SESSION_BUSY 一句话说明，不同会话并行互不阻塞；会话不存在/桥失败 502 BRIDGE_PROMPT_FAILED

本机基址：`http://127.0.0.1:18999`

<!-- /route -->

<!-- route: GET /api/v1/bridge/events -->

### 调用地址

`GET http://127.0.0.1:18999/api/v1/bridge/events`

### 入参格式

这条接口没有入参。

### 出参格式

规格里这条接口的出参只登记了类型，没有字段表。

### 调用示例

```bash
curl -X GET 'http://127.0.0.1:18999/api/v1/bridge/events'
```

### 接口基本说明

**OpenCode 原生事件流（SSE，text/event-stream）——端上状态与实时输出的唯一来源**

标签：Bridge

所属面：管理面　分组：Bridge 聊天

OpenCode 原生事件流 SSE（需 X-Android-ID，text/event-stream）：serve 的 /event 事件原样转发（守护零加工、零过滤），端上状态与实时输出的唯一来源；event 名固定 raw，data 是 serve 事件原样 JSON {type, properties}，代表性 type：session.status（properties.status.type=busy|idle）、session.idle、session.deleted、合成快照 bridge.status.snapshot、message.part.updated（part{id,type,tool,state}）、message.part.delta（partID/field/delta）、message.updated、question.asked/replied/rejected；守护在读 serve 事件流每次（重）连后先补一条合成事件 bridge.status.snapshot（properties.active=当前真忙的会话清单，properties.pending=serve 上此刻挂着的待答提问清单[{sessionID,requestID,questions}]，空数组＝确认没有、字段缺省＝未知，端上据此清或保持「等待」标记）用于端上自愈错过的终态与错过的 question.asked（提问无重放、漏了会话就永远等不到答案，2026-11-08 用户报），且每个有订阅者的时段每 15 秒再广播一次同款快照（终态在任何一跳静默丢失时最迟一个周期内校正），之后每 5 秒注入 : ping 心跳；断开重连不重放（没收到的事件去 GET /api/v1/bridge/session 历史补）；守护进程与 serve 都不因本连接断开受影响

本机基址：`http://127.0.0.1:18999`

<!-- /route -->

<!-- route: GET /api/v1/chat/events -->

### 调用地址

`GET http://127.0.0.1:18999/api/v1/chat/events`

### 入参格式

**路径与查询参数**

| 名称 | 位置 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- | --- |
| `since` | 查询串 | integer | 否 | 上一条收到事件的 seq；省略＝只看新事件 |

### 出参格式

规格里这条接口的出参只登记了类型，没有字段表。

### 调用示例

```bash
curl -X GET 'http://127.0.0.1:18999/api/v1/chat/events?since=1'
```

### 接口基本说明

**聊天域事件流（SSE，text/event-stream）——端无关契约，端上不再解析引擎形状**

标签：Bridge

所属面：管理面　分组：Bridge 聊天

聊天域事件流（需 X-Android-ID，text/event-stream）：守护把 serve 原始事件归类成端无关契约，端上不必再自己解析引擎形状。事件名固定 chat，data 每条带 contractVersion/seq/at/sessionId/turnId/type；type=status（busy|idle|retry|error，轮次起止的唯一真相）、tool（toolId/name/raw/state=running|done|error/detail，已翻成中文动作名）、message（partId/part/delta，正文与思考的增量）、question（requestId/questions/state=asked|answered|rejected，reason=snapshot 表示由校准补发）、permission、session（action=deleted）；type=resync 时去 GET /api/v1/chat/snapshot 重建本地状态。终态丢失由桥的 15 秒真忙闲快照校准（reason=snapshot）。连接每 15 秒写 : ping 心跳；GET /api/v1/bridge/events 原样转发照旧可用

本机基址：`http://127.0.0.1:18999`

<!-- /route -->

<!-- route: GET /api/v1/chat/snapshot -->

### 调用地址

`GET http://127.0.0.1:18999/api/v1/chat/snapshot`

### 入参格式

这条接口没有入参。

### 出参格式

Envelope

规格里这条接口的出参只登记了类型，没有字段表。

### 调用示例

```bash
curl -X GET 'http://127.0.0.1:18999/api/v1/chat/snapshot'
```

### 接口基本说明

**聊天域状态快照（会话忙闲、轮次、进行中工具、待答提问）**

标签：Bridge

所属面：管理面　分组：Bridge 聊天

聊天域状态快照（需 X-Android-ID）：Envelope 回包 data={contractVersion, seq, sessions[{sessionId,turnId,status,tools[],pendingCount,updatedAt}], pending[{sessionId,requestId,questions}]}；seq 对齐事件流，端上先取快照再带 ?since=<seq> 订阅，断线重连同理。只读、不触发 serve 写操作

本机基址：`http://127.0.0.1:18999`

<!-- /route -->

<!-- route: POST /api/v1/bridge/question/reply -->

### 调用地址

`POST http://127.0.0.1:18999/api/v1/bridge/question/reply`

### 入参格式

**请求体**（`application/json`，必填）

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `requestID` | string | 是 | question 事件里的 requestID（que…） |
| `answers` | array<array<string>> | 是 | 外层每项对应一道题 |

```json
{
  "requestID": "...",
  "answers": [
    [
      "..."
    ]
  ]
}
```

### 出参格式

回答结果（{requestID, replied:true}）

规格里这条接口的出参只登记了类型，没有字段表。

### 调用示例

```bash
curl -X POST 'http://127.0.0.1:18999/api/v1/bridge/question/reply' \
  -H 'Content-Type: application/json' \
  -d '{
  "requestID": "...",
  "answers": [
    [
      "..."
    ]
  ]
}'
```

### 接口基本说明

**回答模型的提问请求**

标签：Bridge

所属面：管理面　分组：Bridge 聊天

回答模型的提问请求（需 X-Android-ID）：经桥透传 serve POST /question/{requestID}/reply（请求体 {answers}，每题是"已选项 label"字符串数组，自定义输入的补充文本按条追加）；成功回 {requestID, replied:true}，问题随即被 question_closed 事件落成已答终态；缺 requestID 400；问题不存在/已回答 502 BRIDGE_QUESTION_FAILED

本机基址：`http://127.0.0.1:18999`

<!-- /route -->

<!-- route: POST /api/v1/bridge/question/reject -->

### 调用地址

`POST http://127.0.0.1:18999/api/v1/bridge/question/reject`

### 入参格式

**请求体**（`application/json`，必填）

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `requestID` | string | 是 | question 事件里的 requestID（que…） |

```json
{
  "requestID": "..."
}
```

### 出参格式

拒绝结果（{requestID, rejected:true}）

规格里这条接口的出参只登记了类型，没有字段表。

### 调用示例

```bash
curl -X POST 'http://127.0.0.1:18999/api/v1/bridge/question/reject' \
  -H 'Content-Type: application/json' \
  -d '{
  "requestID": "..."
}'
```

### 接口基本说明

**拒绝（跳过）模型的提问请求**

标签：Bridge

所属面：管理面　分组：Bridge 聊天

拒绝（跳过）模型的提问请求（需 X-Android-ID）：经桥透传 serve POST /question/{requestID}/reject；成功回 {requestID, rejected:true}，问题随即被 question_closed{rejected:true} 事件落成已拒绝终态；缺 requestID 400；问题不存在/已处理 502 BRIDGE_QUESTION_FAILED

本机基址：`http://127.0.0.1:18999`

<!-- /route -->

<!-- route: POST /api/v1/bridge/permission/reply -->

### 调用地址

`POST http://127.0.0.1:18999/api/v1/bridge/permission/reply`

### 入参格式

**请求体**（`application/json`，必填）

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `sessionId` | string | 是 | 权限框所属会话 id |
| `permissionID` | string | 是 | permission.asked 事件里的 id（per…） |
| `response` | string | 是 | once=允许一次，always=允许并记住，reject=拒绝（取值 once / always / reject） |

```json
{
  "sessionId": "...",
  "permissionID": "...",
  "response": "once"
}
```

### 出参格式

应答结果（{sessionID, permissionID, replied:true}）

规格里这条接口的出参只登记了类型，没有字段表。

### 调用示例

```bash
curl -X POST 'http://127.0.0.1:18999/api/v1/bridge/permission/reply' \
  -H 'Content-Type: application/json' \
  -d '{
  "sessionId": "...",
  "permissionID": "...",
  "response": "once"
}'
```

### 接口基本说明

**应答权限确认框**

标签：Bridge

所属面：管理面　分组：Bridge 聊天

应答权限确认框（需 X-Android-ID）：serve 在等人工放行时（permission.asked），App 封装此接口代答，透传 serve POST /session/{id}/permission/{permissionID}/reply（v2.2.6 契约：单数 permission、请求体 decision=once|always|reject，serve 回 204 空体）；成功回 {sessionID, permissionID, replied:true}，终态由 permission.replied 事件落；缺字段 400；框不存在/已处理 502 BRIDGE_PERMISSION_FAILED

本机基址：`http://127.0.0.1:18999`

<!-- /route -->

<!-- route: POST /api/v1/bridge/session/delete -->

### 调用地址

`POST http://127.0.0.1:18999/api/v1/bridge/session/delete`

### 入参格式

**请求体**（`application/json`，必填）

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `id` | string | 是 | 会话 id（来自 GET /api/v1/bridge/sessions） |

```json
{
  "id": "..."
}
```

### 出参格式

Envelope：data={id, deleted:true|false}（false=会话本就不存在，幂等成功）

规格里这条接口的出参只登记了类型，没有字段表。

### 调用示例

```bash
curl -X POST 'http://127.0.0.1:18999/api/v1/bridge/session/delete' \
  -H 'Content-Type: application/json' \
  -d '{
  "id": "..."
}'
```

### 接口基本说明

**删除 Bridge 会话（经桥删会话，幂等，无需二次确认）**

标签：Bridge

所属面：管理面　分组：Bridge 聊天

删除 Bridge 会话（需 X-Android-ID）：经桥删会话（DELETE /session/:id，serve 侧清理；OpenCode 多会话并存，无"桥当前会话"顾虑）；手机端长按会话气泡点“删除”后调它，无需二次确认；幂等——会话已不存在返回 deleted=false（200），真删掉返回 deleted=true；缺 id 400 INVALID_REQUEST；删除失败 502 BRIDGE_DELETE_FAILED

本机基址：`http://127.0.0.1:18999`

<!-- /route -->

<!-- route: POST /api/v1/bridge/session/fork -->

### 调用地址

`POST http://127.0.0.1:18999/api/v1/bridge/session/fork`

### 入参格式

**请求体**（`application/json`，必填）

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `id` | string | 是 | 要分叉的会话 id（来自 GET /api/v1/bridge/sessions） |

```json
{
  "id": "..."
}
```

### 出参格式

Envelope：data={sessionID, title}（title 为分身标题）

规格里这条接口的出参只登记了类型，没有字段表。

### 调用示例

```bash
curl -X POST 'http://127.0.0.1:18999/api/v1/bridge/session/fork' \
  -H 'Content-Type: application/json' \
  -d '{
  "id": "..."
}'
```

### 接口基本说明

**会话分叉（serve 原生分身，新会话同上下文）**

标签：Bridge

所属面：管理面　分组：Bridge 聊天

会话分叉（需 X-Android-ID）：经桥调 serve POST /session/:id/fork——serve 原生分身，新会话携带与原会话到此刻为止的同一段上下文，之后两边各自对话互不影响；标题自动「原标题 (fork #N)」；手机端长按会话气泡点「分支」后调它，回包 data={sessionID, title}，端上刷新会话清单并切到分身；缺 id 400 INVALID_REQUEST；会话不存在/桥失败 502 BRIDGE_FORK_FAILED

本机基址：`http://127.0.0.1:18999`

<!-- /route -->

<!-- route: POST /api/v1/bridge/compact -->

### 调用地址

`POST http://127.0.0.1:18999/api/v1/bridge/compact`

### 入参格式

**请求体**（`application/json`，必填）

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `id` | string | 是 | 要压缩的会话 id（来自 GET /api/v1/bridge/sessions） |

```json
{
  "id": "..."
}
```

### 出参格式

Envelope：data={sessionID, requested:true}（已受理，异步完成）

规格里这条接口的出参只登记了类型，没有字段表。

### 调用示例

```bash
curl -X POST 'http://127.0.0.1:18999/api/v1/bridge/compact' \
  -H 'Content-Type: application/json' \
  -d '{
  "id": "..."
}'
```

### 接口基本说明

**主动压缩上下文（serve 原生端点透传）**

标签：Bridge

所属面：管理面　分组：Bridge 聊天

主动压缩上下文（需 X-Android-ID）：经桥调 serve POST /session/:id/compact（OpenCode 原生端点，摘要由会话模型自写，旧对话换摘要、最近约 1.5 万 token 原样保留）；回包只代表已受理（data={sessionID, requested:true}），真正完成以事件流 session.compaction 为准——App 长按会话气泡、用量到阈值时展示「压缩上下文」调它；缺 id 400 INVALID_REQUEST；会话不存在/桥失败 502 BRIDGE_COMPACT_FAILED

本机基址：`http://127.0.0.1:18999`

<!-- /route -->
