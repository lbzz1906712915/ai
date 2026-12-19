---
name: Mac mini 多人 OA 的外网与数据口径
description: Mac mini 跑多人 OA 时外网走公网 IP 端口转发直连、数据放 NAS，不用隧道与 VPN
aliases: Mac mini 服务器, OA 部署, 公网IP, 端口转发, NAS, 企业OA
type: feedback
scope: global
layer: active
created: 2026-12-20
updated: 2026-12-20
---

<!-- claim: id=C-4a71be kind=judgment since=2026-12-19 links=C-60d2ac -->
### 多人 OA 放 Mac mini：外网走公网 IP 端口转发，数据放 NAS
以 Mac mini 当服务器跑多人 OA 时，外网访问按公网 IP（或 DDNS）＋路由器端口转发直连，不用 frp/Cloudflare 隧道、也不上 VPN；数据落 NAS，不放本机磁盘。单用户守护那套「隧道常开、局域网优先」的口径只管守护自己，不套到对外服务的 OA 上。

**Why:** 用户原话「外网直接使用公网ip转发」「数据使用nas」——在助手推荐隧道与 VPN 之后仍明确要这两条，属于他对部署形态的拍板。

**How to apply:** 再谈这台机器的对外访问与存储按这两条走；要改回隧道或本地盘存数据，先问一句再动。
