---
name: dsh-daemon-merge-plan
description: DSH 合并任务已完成：工具面(18883)并入统一守护(8888)，一进程两面；Harness 归 launchd 保活
type: project
scope: repo
created: 2026-08-31
updated: 2026-08-31
---
目标：把工具服务(18883, Node tool-service.js)与统一守护(8888, Python)合并为一个进程、两个监听面，对外行为不变。

已完成（2026-08-31）：
1. Harness 生命周期移交 LaunchAgent `com.dsh.harness`（launchd KeepAlive + 端口等待包装器），守护分层 MANAGED/EXTERNAL，harness 启停透传 launchctl；kill -9 与 kickstart -k 双演练通过。
2. 合并实施：新增 `unified_daemon/tools.py`（工具面完整复刻，envelope/错误码/参数校验逐条对齐），守护进程双监听 8888+18883（各为独立 ThreadingHTTPServer 线程）；update-dsh.js 加 `--status/--update[--no-restart]` CLI 供 Python 子进程调用；tool-service 退出 MANAGED_SERVICES 进 BUILTIN_SERVICES（stop 拒绝、restart 内置化应答）；validate-contract.py 校验 tools.py；删除 tool-service.js/tool-service-start.sh/daemon.js/daemon-openapi.yaml/start-daemon.sh。
3. 等价性验证：21 例逐路由新旧对比（含错误码/形状）全过；发现并对齐一个隐性差异——Node 整数值浮点序列化（1305.0→1305），用 `_normalize_numbers` 修复。
4. 韧性验证：合并后守护 kill -9 → launchd 拉回 → 双面+5 槽位全绿，Harness 3080/公网口全程无恙。

**Why:** 减一个常驻进程与一套健康检查，工具面随守护统一保活；前提是先解除 Harness 生命周期耦合。

**How to apply:** 后续改动工具面接口只改 `unified_daemon/tools.py` 并跑 `validate-contract.py`；8888 契约冻结（Android DSHServiceManager 消费 /help 与 openapi.yaml，只能加不能破）；并跑演练起新实例必须设 `DSH_INSTANCE_LOCK=/tmp/xx.lock`（否则全局实例锁互斥退出），清理演练实例用 kill -9（SIGTERM 会触发 shutdown 误杀它认领的真 practice/frpc 句柄）。
