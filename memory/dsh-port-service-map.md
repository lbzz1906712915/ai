---
name: dsh-port-service-map
description: 三个系统（Harness/守护/frp）各自的启动项、端口与进程边界；谁杀谁会连带什么
type: reference
scope: global
created: 2026-09-07
updated: 2026-09-07
---

# DSH 端口 / 系统 / 服务边界图

三个顶层系统互相独立（各自一个 launchd 标签），但有 spawn 依赖：

## 1. Harness（Agent 宿主）— launchd `com.dsh.harness`
- node 进程，监听 **3080**（Harness 网页，token 门）+ **3082**（dsh-bridge 网页代理，手机 WebView 走公网 10585 进来打这）。
- **当前 Agent 会话就跑在这个进程里：kickstart/kill 它 = 杀自己的对话后端**（2026-09-07 实测踩过：把它当守护重启导致会话中断）。
- 启动脚本 `~/.dsh/deepseek-daemon.sh`（内含 Clash 代理环境变量）。

## 2. DSH Gateway 守护（dsh-gateway，单监听 **8888**）— launchd `com.deepseek.unified-daemon`
- Python（unified_daemon），管理面 `/api/v1/*`、`/help` 自述；工具面 `/v1/*` 仅回环；SSE 日志流 `/api/v1/logs/stream`。
- 它是 **supervisor**：spawn 并监管全部子服务，SIGTERM 会按进程组带走所有孩子（见 supervisor-handoff-avoids-sigterm）：
  - **19531** Practice 后端（practice-back/runtime/practice_backend.py）
  - **3083** tunnel-relay（tunnel_relay.py）
  - **3000** goose serve
  - frpc 子进程
- **重启守护只准动 `com.deepseek.unified-daemon`**；重启会短暂带走上面全部子服务（launchd KeepAlive 自动拉起）。手机"服务管理器"App 的四张卡片（practice / harness / 工具 / 隧道）全部经 8888 管理面操作；"工具"卡片只是 8888 的别名（tool-service 已合并进网关）。

## 3. frp 隧道 — launchd `dsh-frpc-home`
- frpc 独立进程（ppid=1），配置 `~/.dsh/frpc/frpc-mac.toml`；公网→本机映射：**10585→3082**（手机/公网总入口）、13981→19531（Practice）、16178→8888（守护）。

## 其他监听
- **7897** Clash Verge HTTP 代理（外部软件，勿占）；**5037** adb；**62828** goose 内部。

## 使用规则
- 本图只固化**拓扑与归属边界**（谁管谁、杀谁连带谁）；pid、版本、占用状态一律当场实测：`launchctl list | grep dsh`、`lsof -nP -iTCP -sTCP:LISTEN`、守护 `GET /help`。
- 动端口/标签前先对这张图核对影响面；跨系统重启（动 Harness）必须先告知用户。
