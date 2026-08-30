---
name: openclaw-gateway-daemon
description: 哈尔(OpenClaw)网关的唯一监督者是 LaunchAgent；Hal 失联先查 launchctl 是否加载，bootstrap 即可复活
type: project
scope: global
created: 2026-08-29
updated: 2026-08-30
---
哈尔女士 = OpenClaw 网关（node，bind lan）。守护 = LaunchAgent `ai.openclaw.gateway`（KeepAlive+RunAtLoad，plist 在 `~/Library/LaunchAgents/`），没有第二层看护（dsh-doctor 未部署、unified-daemon 不管它、无 cron）。终端里的裸 `openclaw`（TUI）是前台嵌入式进程，关掉就没，不是守护。网关监听端口动态查 `lsof` 或统一守护 `/status`。

**Why:** 任务一旦被 bootout（停止/重装/重启失败都可能），KeepAlive 不会生效，Hal 会静默失联，而 plist 的 stderr 指向 /dev/null，死因不留痕。2026-08-29 曾因 bootout 后任务脱离 launchd 且期间无重启/登录，网关三天没起来。

**How to apply:** Hal 失联时按序：`launchctl print gui/$(id -u)/ai.openclaw.gateway`（未加载则 `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/ai.openclaw.gateway.plist`）→ `lsof -nP -iTCP:<端口> -sTCP:LISTEN` 确认监听 → 日志看 `~/Library/Logs/openclaw/gateway.log` 与 `/tmp/openclaw/openclaw-$(date +%F).log`。

来源：2026-08-29 根因排查结论。
