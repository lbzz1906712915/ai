# DSH Tool Service

DSH 通用工具服务：通过本机 HTTP 接口统一提供 Android APK 构建、打包、安装，以及 Agent 插件持久化能力。

## 目录

```text
Project/DSHToolService/
├── README.md
├── tool-service.js
└── tool-service-start.sh
```

## 服务

默认地址：`http://127.0.0.1:18883`

```http
GET  /health
GET  /v1/projects
POST /v1/android/build
POST /v1/plugins/persist
```

支持项目：

- `harness`：`/Users/mac/Documents/Harness`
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

工具不提供只构建不安装模式。成功响应中的 `installedDeviceIds` 会直接列出完成安装校验的设备序列号；安装后不会启动应用。

## 运行

服务由统一 DSH 守护程序托管。手动运行时：

```sh
./tool-service-start.sh
```

环境变量：

- `DSH_TOOL_SERVICE_HOST`：监听地址，默认 `127.0.0.1`
- `DSH_TOOL_SERVICE_PORT`：监听端口，默认 `18883`

## Agent 连接

Agent 通过持久化插件 `dsh-tool-service.mjs` 调用本服务，工具名为 `dsh_android_build_install`。Agent 核心说明位于 `Agent/AGENTS.md` 和 `Agent/TOOLS.md`。

项目路径和运行服务配置均以本仓库 `Project/DSHToolService/` 为唯一同步副本；运行时使用的服务文件由部署流程从这里同步到 `/Users/mac/Documents/dsh/`。
