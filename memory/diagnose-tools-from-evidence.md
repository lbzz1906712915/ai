---
name: diagnose-tools-from-evidence
description: 工具和网络故障先按原始报错与实测链路定位，不先入为主归因
type: feedback
scope: global
created: 2026-08-25
updated: 2026-08-25
---

排查工具或网络故障时，先依据原始报错并实测 DNS/连通性、证书和 HTTP/HTTPS，再决定是否使用代理或修改配置；不能默认把失败归因于网络或代理。

**Why:** 代理、网络和应用配置都可能导致相似表象，未经实测就归因容易扩大问题。

**How to apply:** 保留原始错误，按 DNS、TCP/TLS、HTTP 和应用层逐层验证，再做最小范围配置变更。

来源：历史记录 2026-08-12。
