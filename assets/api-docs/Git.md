# Git

<!-- route: POST /v1/git/sync -->

### 调用地址

`POST {{base}}/v1/git/sync`

### 入参

**路径与查询参数**

| 名称 | 位置 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- | --- |
| `X-Request-Id` | 请求头 | string | 否 | 可选请求追踪 ID；响应会通过同名响应头返回。（最短 1；最长 200） |

**请求体**（`application/json`，必填）

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `repos` | array<string> | 是 | 仓库别名（当前只有 ai）或绝对路径，可混用。 |
| `apply` | boolean | 否 | false 只盘点；true 提交并推送。 |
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

### 出参

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `schemaVersion` | string | 是 | 信封版本，当前 1.1 |
| `ok` | boolean | 是 | 是否成功；失败看 error |
| `requestId` | string | 是 | 本次请求的追踪 ID，与响应头同名 |
| `operation` | string | 是 | 操作名，与接口自述的 operationId 对应 |
| `service` | string | 是 | 响应来自哪个服务 |
| `fetchedAt` | string | 是 | 服务端处理时间 |
| `data` | any | 是 | 业务数据：这条接口真正要的内容，字段见下方「说明」 |
| `warnings` | array<object> | 是 | 非致命提示，没有时为空数组 |
| `error` | null | 是 | 失败时的错误对象，成功时为 null |

### 调用示例

```bash
curl -X POST '{{base}}/v1/git/sync' \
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

### 说明

一次调用完成「看有哪些仓库要推、推没推上去」的全部机械步骤，调用方不必再逐条跑 git 命令。 默认 `apply=false` 只读盘点（返回分支、origin、改动清单、ahead/behind）； `apply=true` 才 add -A → commit → `push -u origin HEAD` → 回读 `origin/<分支>..HEAD` 确认为 0。 调用方只看 `status` 和 `commit`，不必再自己跑 `git status`/`git log`/`git push` 逐条核对。 每个仓库返回一个 `status`： `ready`（有改动待推）、`clean`（无改动）、`pushed`（已推且核对同步）、 `blocked`（安全判定拦下，附 `reason`）、`failed`（某步失败，附 `stage`）、 `skipped`（目录不存在）。 提交口径：同仓库内**全部**未提交改动——包括与本次任务无关的遗留改动——随 `add -A` 一并收进同一个 commit 推送，不挑选、不拆分；只退回备份类路径（`.bak` 等备份后缀、 `backup/` 目录、非源码文件名含 backup）。 安全判定全部本地完成、零网络探测， 因此**不需要**每次推送前校验仓库是不是私有： - `origin` 必须属于本机 GitHub 账号，否则 `blocked`（替代「探测仓库可见性」，只是本地字符串比较）； - 只对**新增**文件做高置信密钥特征检查（私钥头、 GitHub/AWS/Slack token），命中即 `blocked` 并列出 `secretPaths`； 已跟踪文件的日常改动不触发检查，凭据仓库（`Secrets`）不会被反复拦； - 确实要提交含密钥特征的新文件时传 `force=true`，判断责任在调用方。 仓库用别名（`ai`、`practice`、`crush`、 `MobileClaw`）或绝对路径，最多 10 个。 提交并推送需要调用方已持有用户明确授权（用户已明确说「推送」即视为授 权，不再追问）。

标签：Git　所属面：工具面（同 8888 监听，给 AI / MCP 用）　分组：Git

<!-- /route -->
