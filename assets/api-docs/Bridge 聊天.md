# Bridge 聊天

<!-- route: GET /api/v1/bridge/sessions -->

### 调用地址

`GET {{base}}/api/v1/bridge/sessions`

### 入参

**路径与查询参数**

| 名称 | 位置 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- | --- |
| `limit` | 查询串 | integer | 否 | 最多返回的会话条数（1-200，默认 50） |

### 出参

### 调用示例

```bash
curl -X GET '{{base}}/api/v1/bridge/sessions?limit=50'
```

### 说明

经 Bridge 聊天桥（guard/opencode_bridge.py，常驻 HTTP 服务代理 opencode serve）读会话清单（serve 侧管理会话）： OpenCode 会话按项目目录隔离，这里合并 serve 上全部项目的会话按 id 去重。排序：正常会话在前（按更新时间倒序）， subagent 子会话（serve 会话行带 parentID，回包带 sub=true）整体垫底，不把派发子任务的探索会话挤出首屏。 最多 limit 条。回包为 Envelope （ok/requestId/data.sessions[]，每条 id/name/agent/model/updatedAt/messageCount，agent 是该会话自己的 build/plan 模式（端上切会话时按它刷按钮），model 是该会话自己的模型 {provider,model,variant?}（provider 是引擎侧 id 如 cmd/opencode-go/bai， 不带 variant 字段=默认档；端上按 /api/v1/models 的 bridgeProvider 翻回分组 id）， 子会话另带 sub=true——只管名字、模式、模型与时间， 工作中/最后一轮状态不在这里，从 GET /api/v1/bridge/events 实时拿，避免二手快照滞后与谎言）。 非回环来源必须携带允许清单内的 X-Android-ID。 桥不可达或读取失败 502 BRIDGE_SESSIONS_FAILED。

标签：Bridge　所属面：管理面　分组：Bridge 聊天

<!-- /route -->

<!-- route: POST /api/v1/bridge/abort -->

### 调用地址

`POST {{base}}/api/v1/bridge/abort`

### 入参

**请求体**（`application/json`）

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `sessionId` | string | 是 | 会话 id 要打断的会话 |

```json
{
  "sessionId": "..."
}
```

### 出参

### 调用示例

```bash
curl -X POST '{{base}}/api/v1/bridge/abort' \
  -H 'Content-Type: application/json' \
  -d '{
  "sessionId": "..."
}'
```

### 说明

要求允许清单内的设备标识。经桥向 opencode serve 发 abort 打断本轮，轮次以 done/aborted 收尾， 轮次随事件流的 session.idle 与会话历史如实收尾，「工作中」标记随之消失； 幂等——没有在跑的轮次也回 200。

标签：Bridge　所属面：管理面　分组：Bridge 聊天

<!-- /route -->

<!-- route: POST /api/v1/bridge/revert -->

### 调用地址

`POST {{base}}/api/v1/bridge/revert`

### 入参

**请求体**（`application/json`，必填）

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `sessionId` | string | 是 | 会话 id |
| `messageId` | string | 是 | 要撤回到的消息 id（该消息及其之后都撤掉） |

```json
{
  "sessionId": "...",
  "messageId": "..."
}
```

### 出参

### 调用示例

```bash
curl -X POST '{{base}}/api/v1/bridge/revert' \
  -H 'Content-Type: application/json' \
  -d '{
  "sessionId": "...",
  "messageId": "..."
}'
```

### 说明

要求允许清单内的设备标识。把会话退回到指定消息之前：撤回点之后的消息从会话里移除， 该消息本身按 serve 的两段式撤回处理。会话不存在 404，桥失败 502 BRIDGE_REVERT_FAILED。

标签：Bridge　所属面：管理面　分组：Bridge 聊天

<!-- /route -->

<!-- route: GET /api/v1/bridge/session -->

### 调用地址

`GET {{base}}/api/v1/bridge/session`

### 入参

**路径与查询参数**

| 名称 | 位置 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- | --- |
| `id` | 查询串 | string | 是 | 会话 id（来自 GET /api/v1/bridge/sessions） |
| `limit` | 查询串 | integer | 否 | 最多取多少条消息（取最近 limit 条后正序返回）（默认 200；范围 1-500） |
| `rounds` | 查询串 | integer | 否 | 只回最近 N 轮（按用户提问切轮）；省略表示整段全取（最小 1） |
| `roundPage` | 查询串 | integer | 否 | 往前翻的轮页序号（0=最近一页；1=再往前的 rounds 轮），配合 rounds 用 |
| `all` | 查询串 | boolean | 否 | 1/true=整段全取（不分轮、不听 limit，olderMessages/hasMore 恒为 0/false；App 默认走这个） |
| `keepRunning` | 查询串 | boolean | 否 | 1/true=允许守护把在跑轮次的未完成 assistant 正文裁掉、保留 thought/tool 过程（端上确信该会话在跑时才带，跑完的会话不带；守护按引擎完成标记兜底，已完成内容不裁）（默认 false） |

### 出参

### 调用示例

```bash
curl -X GET '{{base}}/api/v1/bridge/session?id=&limit=200&roundPage=0&all=False'
```

### 说明

经桥读单会话历史（GET /session/:id/message）：user/assistant 正文外回放 thought/tool 记录； 取最近 limit 条后按时间正序。回包为 Envelope， data={session, messages:[{role,text,createdAt}]}； session 里带该会话自己的模型 model={provider,model,variant?}（引擎口径， 切会话时端上按它回填顶栏；不带 variant=默认档）。 非回环来源必须携带允许清单内的 X-Android-ID。 带 rounds=N 时只回最近 N 轮， totalMessages 是整段对话的消息总数（供端上说明「更早的记录未加载」），另带 pendingQuestions=该会话此刻挂着的待答提问[{sessionID,requestID, questions:[{header,question,options,multiple}]}]（header=小标题、 question=问题正文，多题各占一条；空数组＝确认没有，字段缺省＝serve 拉不到＝未知）——提问是一次性事件不在历史里，缺 id 400 INVALID_REQUEST，会话不存在 404 NOT_FOUND，桥读取失败 502 BRIDGE_SESSION_FAILED。

标签：Bridge　所属面：管理面　分组：Bridge 聊天

<!-- /route -->

<!-- route: GET /api/v1/bridge/models -->

### 调用地址

`GET {{base}}/api/v1/bridge/models`

### 入参

### 出参

### 调用示例

```bash
curl -X GET '{{base}}/api/v1/bridge/models'
```

### 说明

经桥问 opencode serve 的已配置供应商（GET /provider connected）； 桥服务未就绪时经托管机制懒拉起。 回包为 Envelope，data.models=[{provider,id, name}]。 非回环来源必须携带允许清单内的 X-Android-ID。 失败 502 BRIDGE_MODELS_FAILED。

标签：Bridge　所属面：管理面　分组：Bridge 聊天

<!-- /route -->

<!-- route: GET /api/v1/bridge/model -->

### 调用地址

`GET {{base}}/api/v1/bridge/model`

### 入参

### 出参

### 调用示例

```bash
curl -X GET '{{base}}/api/v1/bridge/model'
```

### 说明

App 模型页推过、或聊天请求顺手记过的当前选择；提炼等定时任务按它执行。 回包为 Envelope， data.selection={provider,model} 或 null（没有记录）。

标签：Bridge　所属面：管理面　分组：Bridge 聊天

<!-- /route -->

<!-- route: POST /api/v1/bridge/model -->

### 调用地址

`POST {{base}}/api/v1/bridge/model`

### 入参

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

### 出参

### 调用示例

```bash
curl -X POST '{{base}}/api/v1/bridge/model' \
  -H 'Content-Type: application/json' \
  -d '{
  "provider": "...",
  "model": "..."
}'
```

### 说明

App 模型页换模型时推一次，聊天请求带 provider/model 时守护也顺手记； 持久化到 ~/.guard/bridge_model_selection.json，提炼等无人值守任务跟着它选模型。 2026-12-02 起这份只是「新会话与无人值守任务的默认」：已有会话的模型是会话自己的， 聊天请求不带 provider/model 时守护不再拿它覆盖会话（会话各自的模型见 GET /api/v1/bridge/sessions 的 model 字段）。 非回环来源必须携带允许清单内的 X-Android-ID。

标签：Bridge　所属面：管理面　分组：Bridge 聊天

<!-- /route -->

<!-- route: POST /api/v1/bridge/prompt -->

### 调用地址

`POST {{base}}/api/v1/bridge/prompt`

### 入参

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
| `delivery` | string | 否 | 投递时机；省略=steer（本轮下一次模型调用前插进去）。queue=排在当前轮次之后， 轮次跑完再由 serve 一条条投递，未投递的停在收件箱（见 GET /api/v1/bridge/inbox）。 |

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
  ],
  "delivery": "steer"
}
```

### 出参

### 调用示例

```bash
curl -X POST '{{base}}/api/v1/bridge/prompt' \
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
  ],
  "delivery": "steer"
}'
```

### 说明

守护把消息转发 opencode serve 的 prompt_async（轮次本体在 OpenCode 里跑）， 立刻回 Envelope data={sessionId}。sessionId = 空：开新会话（标题取首条消息前 40 字）； 非空：直接在那个会话追问。给了 provider+model 由守护按 BRIDGE_PROVIDER_ALIAS 翻成 opencode 侧 id 随请求附上，并记为用户当前选择。files 是聊天附件 （2026-11-10 聊天加号上传）： 发的元素 {uri, name 可选}，uri 用 POST /api/v1/files/upload 回包里的电脑侧绝对路径（file://），serve 收理后按文件 字节读入并转给模型——图片要走支持视觉输入的模型； 一批最多 8 个，单个 20 MiB 内， 文件必须真实存在。delivery=queue 时不进正文、先进收件箱， 等当前轮次跑完再投递（端上「任务在跑又发一条」走这条）；不给 delivery 就按 steer 直接进本轮。 不同会话并行。 输出与状态走 GET /api/v1/bridge/events（端上订阅一次，按 sessionID 过滤）。 非回环来源必须携带允许清单内的 X-Android-ID。 会话不存在/桥失败 502 BRIDGE_PROMPT_FAILED。

标签：Bridge　所属面：管理面　分组：Bridge 聊天

<!-- /route -->

<!-- route: GET /api/v1/bridge/inbox -->

### 调用地址

`GET {{base}}/api/v1/bridge/inbox`

### 入参

**路径与查询参数**

| 名称 | 位置 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- | --- |
| `id` | 查询串 | string | 是 | 会话 id |

### 出参

### 调用示例

```bash
curl -X GET '{{base}}/api/v1/bridge/inbox?id='
```

### 说明

读 opencode serve 的 GET /session/:id/inbox：只有 delivery=queue 发进去的消息会停在这里， 当前轮次跑完后 serve 按序一条条投递，投出即从箱里消失（正文与状态照旧走事件流）。 端上据此在输入框上方列出「待发」并允许撤销。非回环来源必须携带允许清单内的 X-Android-ID。 缺 id 400 INVALID_REQUEST，桥读取失败 502 BRIDGE_INBOX_FAILED。

标签：Bridge　所属面：管理面　分组：Bridge 聊天

<!-- /route -->

<!-- route: POST /api/v1/bridge/inbox/remove -->

### 调用地址

`POST {{base}}/api/v1/bridge/inbox/remove`

### 入参

**请求体**（`application/json`，必填）

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `sessionId` | string | 是 | 会话 id |
| `id` | string | 是 | 排队消息 id（见 GET /api/v1/bridge/inbox） |

```json
{
  "sessionId": "...",
  "id": "..."
}
```

### 出参

### 调用示例

```bash
curl -X POST '{{base}}/api/v1/bridge/inbox/remove' \
  -H 'Content-Type: application/json' \
  -d '{
  "sessionId": "...",
  "id": "..."
}'
```

### 说明

透传 serve 的 DELETE /session/:id/inbox/:itemId（成功回 204 空体）。只动收件箱： 已经在跑或已投递的消息撤不回来（那是打断的活）。非回环来源必须携带允许清单内的 X-Android-ID。 缺字段 400，桥失败 502 BRIDGE_INBOX_FAILED。

标签：Bridge　所属面：管理面　分组：Bridge 聊天

<!-- /route -->

<!-- route: GET /api/v1/bridge/events -->

### 调用地址

`GET {{base}}/api/v1/bridge/events`

### 入参

### 出参

### 调用示例

```bash
curl -X GET '{{base}}/api/v1/bridge/events'
```

### 说明

opencode serve 的 /event 事件原样转发（守护零加工、零过滤）。event 名固定 raw， data 是 serve 事件原样 JSON {type, properties}。代表性 type： session.status（properties.status.type=busy|idle）、session.idle、 session.deleted、 message.part.updated（part{id,type,tool, state}）、message.part.delta（partID/field/delta）、 message.updated、question.asked / question.replied / question.rejected。 守护自己每 5 秒注入 : ping 心跳注释行；断开重连不重放，没收到的事件去 GET /api/v1/bridge/session 历史补。守护与 serve 都不因本连接断开受影响。 非回环来源必须携带允许清单内的 X-Android-ID。 守护在读 serve 事件流每次（重）连后先补一条合成事件 bridge.status.snapshot（properties.active=当前真忙的会话清单， properties.pending=serve 上此刻挂着的待答提问清单[{sessionID,requestID, questions}]，空数组＝确认没有、字段缺省＝未知，端上据此清或保持「等待」标记）用于端上自愈错过的终态与错过的 question.asked（提问无重放、漏了会话就永远等不到答案，2026-11-08 用户报），且每个有订阅者的时段每 15 秒再广播一次同款快照（终态在任何一跳静默丢失时最迟一个周期内校正）。

标签：Bridge　所属面：管理面　分组：Bridge 聊天

<!-- /route -->

<!-- route: GET /api/v1/chat/events -->

### 调用地址

`GET {{base}}/api/v1/chat/events`

### 入参

**路径与查询参数**

| 名称 | 位置 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- | --- |
| `since` | 查询串 | integer | 否 | 上一条收到事件的 seq；从环形缓冲（最近 500 条）续传，太旧则先回一条 type=resync；省略＝只看新事件 |

### 出参

### 调用示例

```bash
curl -X GET '{{base}}/api/v1/chat/events?since=1'
```

### 说明

守护把 serve 原始事件归类成域事件：每条带 contractVersion/seq/at/sessionId/turn Id/type。 type=status（busy|idle|retry|error，轮次起止的唯一真相）、 tool（toolId/name/raw/state、 detail 为一句话目标，动作名已翻中文）、 message（partId/part/delta，正文与思考增量）、 question（requestId/questions/state，reason=snapshot 表示由校准补发）、 permission、 session（action=deleted）；type=resync 时去 GET /api/v1/chat/snapshot 重建本地状态。 questions[] 每题给 {header(引擎小标题), question(问题正文), options[], multiple}： 两个字段都要显示——只取 title 会让卡片只剩标题（2026-11-16 修）。 sub=true 表示这是 subagent 子会话 （派出去的子任务）：它的收尾不是整轮任务结束，提醒音对它静音（2026-11-30）。 seq 全局单调递增，?since=<seq> 从环形缓冲（最近 500 条）续传，太旧则先回 resync。 每 15 秒写 : ping 心跳。GET /api/v1/bridge/events 原样转发照旧可用。 非回环来源必须携带允许清单内的 X-Android-ID。 type=fuse 是执行熔断提示（带 reason），之后轮次继续，tool 的 state 取 running|done|error，question 的 state 取 asked|answered|rejected。

标签：Bridge　所属面：管理面　分组：Bridge 聊天

<!-- /route -->

<!-- route: GET /api/v1/chat/snapshot -->

### 调用地址

`GET {{base}}/api/v1/chat/snapshot`

### 入参

### 出参

### 调用示例

```bash
curl -X GET '{{base}}/api/v1/chat/snapshot'
```

### 说明

Envelope：data={contractVersion, seq, sessions[{sessionId, turnId,status,tools[], pendingCount,updatedAt}], pending[{sessionId,requestId,questions}]}。seq 对齐事件流， 端上先取快照再带 ?since=<seq> 订阅；断线重连同理。只读，不触发 serve 写操作。 pending 里的 questions 与事件流同形（header/question/options/multiple 四件套）。 非回环来源必须携带允许清单内的 X-Android-ID。

标签：Bridge　所属面：管理面　分组：Bridge 聊天

<!-- /route -->

<!-- route: POST /api/v1/bridge/question/reply -->

### 调用地址

`POST {{base}}/api/v1/bridge/question/reply`

### 入参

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

### 出参

### 调用示例

```bash
curl -X POST '{{base}}/api/v1/bridge/question/reply' \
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

### 说明

经桥透传 opencode serve 的 POST /question/{requestID}/reply。 answers 与提问一一对应：外层每一项对应一道题（按 questions 顺序）， 每项是"已选项 label"的字符串数组；自定义输入的补充文本按条追加进该数组 （单选一题 ["选项A"]，多选 ["A","B"]， 带自定义输入再带补充文本）。 成功后该请求会以 question_closed{requestID,answers} 事件落到聊天流里，卡片随即落成已答终态。 非回环来源必须携带允许清单内的 X-Android-ID。 缺 requestID 400，问题不存在/已回答 502 BRIDGE_QUESTION_FAILED。

标签：Bridge　所属面：管理面　分组：Bridge 聊天

<!-- /route -->

<!-- route: POST /api/v1/bridge/question/reject -->

### 调用地址

`POST {{base}}/api/v1/bridge/question/reject`

### 入参

**请求体**（`application/json`，必填）

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `requestID` | string | 是 | question 事件里的 requestID（que…） |

```json
{
  "requestID": "..."
}
```

### 出参

### 调用示例

```bash
curl -X POST '{{base}}/api/v1/bridge/question/reject' \
  -H 'Content-Type: application/json' \
  -d '{
  "requestID": "..."
}'
```

### 说明

经桥透传 opencode serve 的 POST /question/{requestID}/reject。 成功后该请求会以 question_closed{requestID,rejected:true} 事件落到聊天流里， 卡片随即落成已拒绝终态。 非回环来源必须携带允许清单内的 X-Android-ID。 缺 requestID 400， 问题不存在/已处理 502 BRIDGE_QUESTION_FAILED。

标签：Bridge　所属面：管理面　分组：Bridge 聊天

<!-- /route -->

<!-- route: POST /api/v1/bridge/permission/reply -->

### 调用地址

`POST {{base}}/api/v1/bridge/permission/reply`

### 入参

**请求体**（`application/json`，必填）

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `sessionId` | string | 是 | 权限框所属会话 id |
| `permissionID` | string | 是 | permission.asked 事件里的 id（per…） |
| `response` | string | 是 | once=允许一次，always=允许并记住，reject=拒绝 |

```json
{
  "sessionId": "...",
  "permissionID": "...",
  "response": "once"
}
```

### 出参

### 调用示例

```bash
curl -X POST '{{base}}/api/v1/bridge/permission/reply' \
  -H 'Content-Type: application/json' \
  -d '{
  "sessionId": "...",
  "permissionID": "...",
  "response": "once"
}'
```

### 说明

serve 在等人工放行时（permission.asked），App 封装此接口代答。 经桥透传 opencode serve 的 POST /session/{id}/permission/{permissionID}/reply（ser ve 侧单数 permission，它那侧请求体字段叫 decision=once|always|reject，serve 回 204 空体）； App 这侧字段名是 response（缺省 once）。 终态以 permission.replied 事件为准。 成功回 {sessionID, permissionID, replied:true}；缺 sessionId/permissionID 回 400； 框不存在或已处理回 502 BRIDGE_PERMISSION_FAILED。 非回环来源必须携带允许清单内的 X-Android-ID。

标签：Bridge　所属面：管理面　分组：Bridge 聊天

<!-- /route -->

<!-- route: POST /api/v1/bridge/session/delete -->

### 调用地址

`POST {{base}}/api/v1/bridge/session/delete`

### 入参

**请求体**（`application/json`，必填）

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `id` | string | 是 | 会话 id（来自 GET /api/v1/bridge/sessions） |

```json
{
  "id": "..."
}
```

### 出参

### 调用示例

```bash
curl -X POST '{{base}}/api/v1/bridge/session/delete' \
  -H 'Content-Type: application/json' \
  -d '{
  "id": "..."
}'
```

### 说明

经桥 DELETE /session/:id，serve 侧清理；OpenCode 多会话并存，无「桥当前会话」顾虑。 手机端长按会话气泡点「删除」后调它即可，不再弹确认框。 幂等：会话已不存在（重复删除、别处已删）也返回 200， data.deleted=false； 真删掉时 data.deleted=true。 非回环来源必须携带允许清单内的 X-Android-ID。 缺 id 400 INVALID_REQUEST，删除失败 502 BRIDGE_DELETE_FAILED。

标签：Bridge　所属面：管理面　分组：Bridge 聊天

<!-- /route -->

<!-- route: POST /api/v1/bridge/session/fork -->

### 调用地址

`POST {{base}}/api/v1/bridge/session/fork`

### 入参

**请求体**（`application/json`，必填）

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `id` | string | 是 | 要分叉的会话 id（来自 GET /api/v1/bridge/sessions） |

```json
{
  "id": "..."
}
```

### 出参

### 调用示例

```bash
curl -X POST '{{base}}/api/v1/bridge/session/fork' \
  -H 'Content-Type: application/json' \
  -d '{
  "id": "..."
}'
```

### 说明

经桥调 serve POST /session/:id/fork：新会话携带与原会话到此刻为止的同一段 上下文（引擎按当前消息边界整段复制），之后两边各自对话互不影响； 标题自动「原标题 (fork #N)」。 手机端长按会话气泡点「分支」后调它， 端上刷新会话清单并切到分身。 非回环来源必须携带允许清单内的 X-Android-ID。 回包 data={sessionID, title}，缺 id 400 INVALID_REQUEST，会话不存在/桥失败 502 BRIDGE_FORK_FAILED。

标签：Bridge　所属面：管理面　分组：Bridge 聊天

<!-- /route -->

<!-- route: POST /api/v1/bridge/session/lock -->

### 调用地址

`POST {{base}}/api/v1/bridge/session/lock`

### 入参

**请求体**（`application/json`，必填）

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `id` | string | 是 | 会话 id（来自 GET /api/v1/bridge/sessions） |
| `locked` | boolean | 是 | true 锁住（提炼不删）/ false 解锁 |

```json
{
  "id": "...",
  "locked": true
}
```

### 出参

### 调用示例

```bash
curl -X POST '{{base}}/api/v1/bridge/session/lock' \
  -H 'Content-Type: application/json' \
  -d '{
  "id": "...",
  "locked": true
}'
```

### 说明

锁定是用户的长期选择，存守护 state 目录（opencode-locks.json），与会话本身无关。 每日深夜的会话记忆提炼照旧读锁住的会话并归档，但删原文那一步跳过它们； 其余会话照原口径处理完就删。手机端在侧栏会话行右滑锁定、行首长按菜单也能锁， 回包里的 lockedSessions 是当前全部锁住的 id，端上据此画锁标。 非回环来源必须携带允许清单内的 X-Android-ID。 缺 id 或 locked 不是布尔值 400 INVALID_REQUEST， 写锁文件失败 502 BRIDGE_LOCK_FAILED。

标签：Bridge　所属面：管理面　分组：Bridge 聊天

<!-- /route -->

<!-- route: POST /api/v1/bridge/compact -->

### 调用地址

`POST {{base}}/api/v1/bridge/compact`

### 入参

**请求体**（`application/json`，必填）

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `id` | string | 是 | 要压缩的会话 id（来自 GET /api/v1/bridge/sessions） |

```json
{
  "id": "..."
}
```

### 出参

### 调用示例

```bash
curl -X POST '{{base}}/api/v1/bridge/compact' \
  -H 'Content-Type: application/json' \
  -d '{
  "id": "..."
}'
```

### 说明

经桥调 serve POST /session/:id/compact：旧对话换成会话模型自写的结构化摘要， 最近约 1.5 万 token 原样保留。App 长按会话气泡、用量到阈值（85%，对齐 OpenCode 自动压缩默认触发点）时展示「压缩上下文」调它。 回包只代表已受理；真正完成以事件流 session.compaction 为准。 非回环来源必须携带允许清单内的 X-Android-ID。 回包只代表已受理（data={sessionID, requested:true}），缺 id 400 INVALID_REQUEST，会话不存在/桥失败 502 BRIDGE_COMPACT_FAILED。

标签：Bridge　所属面：管理面　分组：Bridge 聊天

<!-- /route -->
