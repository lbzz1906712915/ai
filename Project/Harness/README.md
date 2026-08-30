# Harness Android 壳

Android 原生 OpenClaw Gateway 控制台。它独立于旧版 CrushSync，不兼容 CrushBridge。

## 当前状态

M1 可用版本已完成并已在真机安装：Kotlin Android 应用、OkHttp WebSocket 传输、Gateway Protocol v4 配对/会话/聊天链路、本地镜像、断线恢复与完成通知均已接通。

```text
app/
  gateway/    # WebSocket、协议帧、RPC 关联与能力探测
  session/    # session/run 状态机与同步仓库
  data/       # Room、DataStore、通知回执
  ui/         # Deck、Chat、连接与设置页面
```

## 已确认的交互方式

Harness Android 壳直接连接 Gateway WebSocket：`connect` → `hello-ok` → capability discovery → `sessions.list/subscribe`、`chat.history`、`sessions.messages.subscribe`、`chat.send`、`chat.abort`。

不引入 CrushBridge，不用 OpenAI HTTP 兼容 API 充当控制面，也不部署额外代理。

详细设计见上级目录的 `（设计文档已迁移，当前以本 README 和源码为准）`。

## 开发约定

- APK 构建、打包和静默安装统一通过 DSH 工具 `dsh_android_build_install`，项目 ID 为 `harness`；不再使用本项目内的构建脚本。
- Gateway 默认只连接本机 `ws://127.0.0.1:18789`；远端 Gateway 应优先使用 `wss://`。
- 本地 SQLite 仅是可再同步的会话镜像；表结构升级时会清空镜像并由 Gateway 回填，不把它当作聊天记录的权威来源。
- 凭据仅以 Android Keystore 加密后保存，配对码不落盘。
