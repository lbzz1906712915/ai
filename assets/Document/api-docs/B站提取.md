# B站提取

<!-- route: GET /v1/bili -->

### 调用地址

`GET http://127.0.0.1:18999/v1/bili`

### 入参格式

**路径与查询参数**

| 名称 | 位置 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- | --- |
| `url` | 查询串 | string | 是 | B 站视频定位：纯 BV 号、视频页 URL 或 b23.tv 短链均可，自动解析。 |
| `X-Request-Id` | 请求头 | string | 否 | 可选请求追踪 ID；响应会通过同名响应头返回。 |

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
curl -X GET 'http://127.0.0.1:18999/v1/bili?url='
```

### 接口基本说明

**提取 B 站视频内容（url=BV号/视频页URL/b23.tv短链）**

标签：Bili

所属面：工具面（同 8888 监听，给 AI / MCP 用）　分组：B站提取

B站视频内容提取，url=BV号/视频页URL/短链；元数据+CC字幕或本机语音转写，长视频耗时可达十几分钟（MCP: guard_bili_extract）

本机基址：`http://127.0.0.1:18999`

<!-- /route -->
