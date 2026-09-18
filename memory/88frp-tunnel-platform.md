---
name: 88frp-tunnel-platform
description: 88FRP 免费隧道平台的入口、签到与流量接口，及本机 frpc 双隧道配置的唯一生效位置
type: reference
scope: global
created: 2026-09-10
updated: 2026-09-11
---
**平台（88FRP，用户口述"88FTR"系笔误）：** 面板 https://88frp.com/（Vue3 SPA），API 基址 `https://api.88frp.com/api`；8.137.213.214 只是 frp 节点，面板不在节点上。认证用 Bearer Token：`POST /api/auth/login`（JSON username/password → data.token）。每日签到走 API：`POST /api/domain/value-added-rights/signIn`（赠送流量+1GB、解析次数+5、经验+5）；"今日已签到"仅靠前端 localStorage 标记，服务端可重复触发判断。流量查询：`GET /api/subscriptions/mine`、`GET /api/traffic-logs/subscription/{id}`。GitHub 无现成签到脚本，可参考客户端项目 88FRP-Windows--。

**本机 frpc 配置唯一生效位置：** `~/Documents/Secrets/frpc-mac.toml`（双隧道：13981→127.0.0.1:19531 Practice，25498→127.0.0.1:18789 Harness/OpenClaw）。`~/.openclaw/service-env/frpc-mac.toml` 是过时副本（13981 错指向 18882），排查隧道问题先看 Secrets 这份。

**公网暴露边界（审计确认）：** Practice API 当前无认证，不得经隧道直接公网裸暴露；DSH 管理面 8888、工具面、3080/3082 等均不对外网开放。建议保留 Practice 与 Harness 两个独立 TCP 入口，不做单端口路径合并。
