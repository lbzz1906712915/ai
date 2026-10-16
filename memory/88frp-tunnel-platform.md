---
name: 88frp-tunnel-platform
description: 88FRP 隧道用于受控远程访问，签到保留，公网服务必须有边界
type: reference
scope: global
created: 2026-09-10
updated: 2026-10-10
---
88FRP 是本机 Practice/Harness 远程访问和签到的基础设施。Practice、Harness 与管理面保持独立入口；未认证的业务接口不得直接暴露公网。隧道配置只保留一个受管生效来源，签到属于基础设施任务，不因清理界面轮询而删除。

使用或排查隧道时以当前守护自描述和实际连接为准，不把旧节点、旧副本或历史地址当成事实。
