# Git

<!-- route: POST /v1/git/sync -->

### 调用地址

`POST http://127.0.0.1:18999/v1/git/sync`

### 入参格式

**路径与查询参数**

| 名称 | 位置 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- | --- |
| `X-Request-Id` | 请求头 | string | 否 | 可选请求追踪 ID；响应会通过同名响应头返回。 |

**请求体**（`application/json`，必填）

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `repos` | array<string> | 是 | 仓库别名（当前只有 ai）或绝对路径，可混用。 |
| `apply` | boolean | 否 | false 只盘点；true 提交并推送。（默认 false） |
| `message` | string | 否 | 提交信息；apply=true 时必填。（最长 4000） |
| `force` | boolean | 否 | 越过新增文件的密钥特征拦截。（默认 false） |

```json
{
  "repos": [
    "..."
  ],
  "apply": false,
  "message": "...",
  "force": false
}
```

### 出参格式

请求成功

字段为统一信封（`ok`/`data`/`warnings`/`error`…），业务内容在 `data` 里，具体结构见下方「接口基本说明」。

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `schemaVersion` | string | 是 | 信封版本，当前 1.1 |
| `ok` | boolean | 是 | 是否成功；失败看 error |
| `requestId` | string | 是 | 本次请求的追踪 ID，与响应头同名 |
| `operation` | string | 是 | 操作名，与接口自述的 operationId 对应 |
| `service` | string | 是 | 响应来自哪个服务 |
| `fetchedAt` | string | 是 | 服务端处理时间 |
| `data` | any | 是 | 业务数据：这条接口真正要的内容，字段见下方「接口基本说明」 |
| `warnings` | array<object> | 是 | 非致命提示，没有时为空数组 |
| `error` | null | 是 | 失败时的错误对象，成功时为 null |

### 调用示例

```bash
curl -X POST 'http://127.0.0.1:18999/v1/git/sync' \
  -H 'Content-Type: application/json' \
  -d '{
  "repos": [
    "..."
  ],
  "apply": false,
  "message": "...",
  "force": false
}'
```

### 接口基本说明

**Git 资产盘点 / 提交 / 推送**

标签：Git

所属面：工具面（同 8888 监听，给 AI / MCP 用）　分组：Git

Git 资产盘点/提交/推送，body {repos:[别名或路径], apply:bool, message, force?}（MCP: guard_git_sync）

本机基址：`http://127.0.0.1:18999`

<!-- /route -->
