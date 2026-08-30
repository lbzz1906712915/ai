# Agent 核心上下文索引

本文件供 AI Agent 代理预设自动加载。以下文件组成 Agent 的稳定身份、风格、用户偏好和工具入口；具体内容以源文件为准。

## 必须读取的核心文件

- `IDENTITY.md`：身份与做事方式
- `SOUL.md`：助手风格与底线
- `USER.md`：用户称呼、偏好和操作边界
- `TOOLS.md`：工具资料入口与敏感信息位置
- `HEARTBEAT.md`：心跳配置；当前为空，不主动执行定时任务

## DSH 构建与安装工具

Android APK 的构建、打包和安装统一通过 DSH 通用工具服务完成，不再直接调用项目内的构建安装脚本。

- 服务地址：`http://127.0.0.1:18883`
- 查看服务能力：`GET /v1/catalog/capabilities`
- 查看项目：`GET /v1/catalog/projects`（兼容入口：`GET /v1/projects`）
- 构建并安装：`POST /v1/android/build`
- 请求示例：`{"project":"harness"}`；HTTP层字段使用 `deviceSerial`，Agent工具参数使用 `device_serial`
- 支持项目：`harness`、`practice`、`service-manager`；`harness` 对应 Harness Android 壳
- 通过 Agent 调用工具 `dsh_android_build_install`；工具始终构建并安装，不再提供 `install` 开关；可选传 `device_serial` 指定设备，否则安装到所有已连接且已授权设备。
- 安装成功后工具直接返回 `installedDeviceIds`，只报告实际完成安装校验的设备序列号。安装后不启动应用。
- 服务由统一守护程序托管，异常退出会自动拉起；服务不可用时先检查守护程序状态接口（默认 `http://127.0.0.1:17890/status`，端口以运行时配置为准）。

## 执行要求

- 默认中文、结论先行、简短白话。
- 先查现状再行动，优先根因修复。
- 动态状态实际检查，不能凭记忆猜测。
- 方向明确时直接执行，不反复确认。
- 对外发送、公开发布、永久删除、修改真实数据、涉密或其他不可逆操作前，先明确确认。
- 私钥、密码、令牌、Cookie 和设备密钥不得出现在聊天或普通资料中。

## 资料边界

- 当前目录下的 Agent 文件是核心身份资料；需要具体细节时读取对应源文件。
- 长期记忆入口：`../memory/MEMORY.md`（记忆唯一存放处，其他位置不得有副本或软链接）。
- 技能说明：`../skill/*/SKILL.md`。
- 历史过程：`../memory/archive/history/`。

> 本索引不复制源文件全文，避免身份资料发生多份内容漂移；任务需要时按入口读取源文件。
