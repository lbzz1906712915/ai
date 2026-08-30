# DSH Tool Service

DSH 通用工具服务：通过本机 HTTP 接口统一提供市场行情/公告、Android APK 构建安装，以及 Agent 插件持久化能力。行情抓取脚本在本项目 `scripts/market/`，服务是唯一运行入口。

## 目录

```text
Project/DSHToolService/
├── README.md
├── schemas/
│   └── envelope.schema.json
├── openapi.yaml
├── scripts/
│   ├── market/            # 行情抓取脚本（quote/global/gold/sox/announcement），服务内部实现
│   ├── update-dsh.js
│   └── validate-contract.py
├── tool-service.js
└── tool-service-start.sh
```

## 服务

默认地址：`http://127.0.0.1:18883`

服务作为一个整体运行，领域能力按模块组织，但共享协议、错误处理、参数校验、子进程执行、超时和生命周期检查均由同一服务基础层负责。

```http
GET  /health
GET  /health/live
GET  /health/ready
GET  /v1/system/version
GET  /v1/system/validate
GET  /v1/catalog/projects
GET  /v1/catalog/capabilities
GET  /v1/projects
GET  /v1/market/quote?symbol=600346&all=true
GET  /v1/market/global?symbols=nasdaq,sp500
GET  /v1/market/gold
GET  /v1/market/sox
GET  /v1/market/announcement?symbol=600346&count=5
POST /v1/android/build
POST /v1/plugins/persist
```

## 规范文件

- `openapi.yaml`：OpenAPI 3.1 接口契约，描述全部公开路由、参数、请求体、响应和错误状态；修改接口实现时必须同步更新。
- 当前契约版本为 `1.1.0`；`/v1/*` 表示API主版本，响应 `schemaVersion` 表示Envelope版本。
- `schemas/envelope.schema.json`：所有接口共用的响应Envelope Schema。
- `scripts/validate-contract.py`：接口实现完成后运行的离线契约校验工具。
- 文档是接口契约；行情脚本只是服务内部实现，不作为调用入口。

## 接口完成后的校验

每次新增或修改接口后，在项目根目录运行（也可通过 `GET /v1/system/validate` 从运行中的服务触发）：

```sh
python3 scripts/validate-contract.py
```

校验器会检查OpenAPI版本、全部公开路由、operationId、公共Envelope Schema、请求追踪头以及实现文件中的路由和Envelope版本。返回 `ok: false` 或非零退出码时，说明文档、Schema和实现不一致，不得继续交付。

## 统一响应

所有接口均返回统一Envelope：`schemaVersion`、`ok`、`requestId`、`operation`、`service`、`fetchedAt`、`data`、`warnings`、`error`。成功业务结果放在 `data`，兼容字段会暂时保留在顶层；失败时使用标准 `error.code/message/retryable`。请求可通过 `X-Request-Id` 传入追踪ID。

## 市场行情 API 规范

所有市场接口均为只读 `GET`，禁止通过这些接口写入业务数据。参数使用 URL 查询参数，字符集 UTF-8。默认调用本机 `127.0.0.1:18883`；远程调用必须使用实际可达的工具服务地址，不得猜测端口。

### A 股行情

`GET /v1/market/quote?symbol=<代码>[&all=true][&intraday=true][&kline=<1..120>][&analysis=true]`

- `symbol` 必填：6 位 A 股代码，可带 `sh`、`sz`、`bj` 前缀。
- `all=true` 同时返回分时和最近 20 根日线；`intraday=true` 只返回分时；`kline` 返回指定根数；`analysis=true` 自动请求最近 60 根日线，并额外返回 `technical`（区间高低、20/60日均线、量比、趋势初筛）。
- 业务数据由行情内部实现生成；HTTP响应统一使用Envelope，调用方读取 `data`，并检查 `ok`、`error` 和 `requestId`。行情内部脚本不是对外入口。

### 全球指数、黄金、SOX

- `GET /v1/market/global[?symbols=nasdaq,sp500,...]`；不传 `symbols` 返回全部已支持标的。
- `GET /v1/market/gold`：上海金 Au99.99，官方延时行情，非实时。
- `GET /v1/market/sox`：费城半导体指数，最近交易日收盘，非实时。
- 全球/黄金/SOX响应统一带 `fetchedAt`、`timezone`、`dataAsOf` 或 `dataDate`、`isRealtime`；比较不同市场时优先使用数据时间字段，不使用抓取时间替代行情时间。

### A 股公告

`GET /v1/market/announcement?symbol=<6位代码>[&count=<1..50>][&since=YYYY-MM-DD]`。来源为巨潮资讯网；响应包含公告标题、时间、类型和原文链接。

### 错误与数据口径

- 参数错误返回 HTTP `400`，响应为 `{\"ok\":false,\"error\":\"...\"}`。
- 上游无数据或抓取失败时，响应会包含 `error` 和空 `data`；调用方不得把空数据当成零值。
- 行情来源按脚本既定降级链路执行；响应中的 `source`、`fetchedAt`、`scope` 和单位字段必须原样保留。
- 盘中成交量/成交额是开盘至抓取时刻累计；收盘后明确使用最近交易日数据。
- `fetchedAt` 使用 `Asia/Shanghai` ISO 时间；`realtime.asOf` 与抓取时间对应，日线使用各自 `date`，不得把盘中快照与全天日线混作同一时点。
- 查询接口只返回上游结构化 JSON，不包装成猜测值；调用方必须检查 `error`、`data`、`realtime` 或 `announcements` 是否存在。

支持项目：

- `harness`：`/Users/mac/Documents/AI/Project/Harness`
- `practice`：`/Users/mac/Documents/practice`
- `service-manager`：`/Users/mac/Documents/DSHServiceManager`

构建并安装示例：

```json
{"project":"harness"}
```

指定设备安装：

```json
{"project":"harness","deviceSerial":"设备序列号"}
```

设备别名：

- `LBZZ`：红米 K80 Ultra（当前 ADB 序列号由工具内部映射）
- 调用时可传 `{"project":"practice","deviceSerial":"LBZZ"}`

工具不提供只构建不安装模式。成功响应中的 `installedDeviceIds` 会直接列出完成安装校验的设备序列号；安装后不会启动应用。

## 运行

服务由统一 DSH 守护程序托管。手动运行时：

```sh
./tool-service-start.sh
```

环境变量：

- `DSH_TOOL_SERVICE_HOST`：监听地址，默认 `127.0.0.1`
- `DSH_TOOL_SERVICE_PORT`：监听端口，默认 `18883`

## 引用与迁移规则

- `scripts/market/` 仅为服务内部实现，任何 Agent、技能、项目文档和用户流程都必须调用 HTTP API。
- `GET /v1/catalog/capabilities` 是能力发现入口；`GET /v1/catalog/projects` 是项目发现入口。
- `/v1/build` 仅为兼容入口，新调用统一使用 `/v1/android/build`。
- 所有响应先检查 `ok`、`error`、`requestId`，业务数据从 `data` 读取。

## Agent 连接

Agent 通过持久化插件 `dsh-tool-service.mjs` 调用本服务，工具名为 `dsh_android_build_install`。

项目路径和运行服务配置均以本仓库 `Project/DSHToolService/` 为唯一同步副本；运行时使用的服务文件由部署流程从这里同步到 `/Users/mac/Documents/dsh/`。
