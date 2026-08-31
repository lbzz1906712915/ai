---
name: dsh-daemon-merge-plan
description: DSH 网关完成态：服务统一身份 dsh-gateway v2.0.0，一进程两面(8888+18883)；Harness 归 launchd 保活
type: project
scope: repo
created: 2026-08-31
updated: 2026-08-31
---
目标：把工具服务(18883, Node tool-service.js)与统一守护(8888, Python)合并为一个服务，对外行为与身份一致。

已完成（2026-08-31）：
1. 合并：新增 `unified_daemon/tools.py`（工具面完整复刻，envelope/错误码/参数校验逐条对齐），守护进程双监听 8888+18883（各为独立 ThreadingHTTPServer 线程）；update-dsh.js 加 `--status/--update[--no-restart]` CLI 供 Python 子进程调用；tool-service 退出 MANAGED_SERVICES 进 BUILTIN_SERVICES；删除 tool-service.js/tool-service-start.sh/daemon.js 等旧实现。
2. 等价性验证：21 例逐路由新旧对比全过；对齐 Node 整数值浮点序列化（1305.0→1305，`_normalize_numbers`）。
3. 韧性验证：合并后守护 kill -9 → launchd 拉回 → 双面+5 槽位全绿，Harness 3080/公网口无恙。
4. **身份统一（最终态）**：服务定名 `dsh-gateway`，版本 2.0.0（config.GATEWAY_NAME/GATEWAY_VERSION，两面共用）。envelope `service` 字段、两面 `/help`、`/status`、`/v1/system/version`、三份 openapi（dsh 工具面 + DSHUnifiedDaemon 管理面 + envelope.schema.json）全部统一；工具面 `/health` 报 daemonPid 证明同进程；两面 `/help` 互指。8888 契约仍是加法改动（faces/version 为新增字段，槽位 id `tool-service` 不变，Android 管理器无感）。
5. **测试插件沙箱化**：新增 `DSH_PRESET_ROOT` 覆写预设根（默认不变），persist 对缺 `apply` 导出的源码照写但回 `warnings` 告警。起因是一次演练残留的坏插件把"新建会话"全打挂（见下）。

6. **资产收口（归属唯一化）**：工具面契约迁入项目 `toolplane/`（openapi.yaml + schemas/ + README.md），行情抓取与更新/校验脚本迁入 `scripts/`；`tools.py` 改用 config 里的项目内路径常量，`update-dsh.js` 安装目录改由 `DSH_INSTALL_DIR` 注入，`validate-contract.py` 全部路径项目内推导并去掉旧实现分支。撤销 `ai/Project/DSHToolService/`（git 历史可恢复），`~/Documents/dsh/` 只留 Harness 安装本体（node_modules/package.json/patches/deepseek-daemon.sh——最后这个是 update-dsh 的回退启动脚本，必须保留）。同步改引用：stock-quote 技能、ai/README、项目 README。新增接口现在要同步五处（tools.py dispatch + tool_help、toolplane/openapi.yaml、错误码清单、必要时 envelope.schema.json、依赖记录），清单在项目 README。

7. **双规范审计与收口**：文档面——`validate-contract.py` 升级为三方对齐（契约路径 ↔ tools.py dispatch ↔ 两面 `/help` 路由，operationId 以 `Legacy` 结尾者豁免未宣传）+ 错误码双向比对；`toolplane/README.md` 建错误码清单；契约补 `code` 别名声明、非 ASCII 的 `operationId` 改 ASCII。代码面——Envelope 平铺改为跳过保留键（实测线上顶层 `schemaVersion` 曾被行情脚本覆盖成 `2.0`，违反 schema 的 `const 1.1`；现回 `1.1`，上游原值保留在 `data` 内）；`agent.cordis.yml` 登记改 tmp+os.replace 原子写（半截写入会打挂所有新建会话）；端口与公网 IP 全部收口到 config 单一来源（`DSH_CONTROL_PORT` / `DSH_TOOL_SERVICE_PORT` / `DSH_PRACTICE_PORT` / `DSH_PRACTICE_TUNNEL_PORT` / `DSH_HARNESS_PORT` / `DSH_HOMEBREW_PREFIX` 派生工具链），此前演练换端口后 `/help` 会谎报；项目根路径由 config 派生，顺带修掉源码里 `Documents/AI` 与真实 `Documents/ai` 的大小写不一致（原先只靠 APFS 大小写不敏感卷兜住）；管理面 do_GET/do_POST 加兜底 except 回 JSON；工具面访问日志复用 `util.append_api_log`。测试 32→34 项（新增 Envelope 保留键与 warnings 形状断言）。

8. **审计后仍开放项**：`unified_daemon/plot.py` 是并行会话未接线的模块（当前死代码，交接说明在项目 `tmp/` 而 tmp 每日清理，需尽快接线）；SIGTERM 不结束 `serve_forever`（实际靠 launchd SIGKILL 退出，改 `os._exit` 需实测退出时序）；8888 的 `Access-Control-Allow-Origin: *` 使局域网任意网页可跨源读状态与日志（去掉前需确认无网页消费方）；`tools.py` 约 660 行占包体三成（行情/构建/插件三域可再拆）；契约各路由的成功 `data` 无独立 schema（只有通用 Envelope）；18883 `/help` 缺结构化 `faces` 数组（与 8888 不对称）；api-logs 无轮转。

**Why:** 进程合并后"定义上仍是两个系统"——每条工具响应还自称 dsh-tool-service。用户确认按"身份合一、端口不合"收口：两个端口是真实安全边界（8888 局域网裸奔但只给粗粒度管理；18883 回环但权限重），不合并；身份层（名字/版本/自述/文档）必须是一个服务。

**How to apply:** 服务级称呼一律用 dsh-gateway；改工具面接口只改 `unified_daemon/tools.py` + 项目内 `toolplane/openapi.yaml`，并跑 `scripts/validate-contract.py`（线上 `GET /v1/system/validate` 跑的就是同一个脚本）；契约与脚本只有一个家，不存在跨目录同步问题（历史上曾有两份副本、静默分叉过一次，已收口）；改管理面接口同步 DSHUnifiedDaemon/openapi.yaml 与 /help（8888 契约只加不破）；版本号只改 config.GATEWAY_VERSION 一处。并跑演练起新实例必须设 `DSH_INSTANCE_LOCK=/tmp/xx.lock`；**演练若涉及写 Agent 插件，必须同时设 `DSH_PRESET_ROOT=/tmp/xx-root`**，否则产物落线上预设——缺 apply 导出的插件会让所有新建会话启动失败（旧会话不受影响，因为插件在会话启动时才加载；现象是"老会话能用、新会话建不了"）。persist 现在对这种源码照写但在 warnings 里告警。清理演练实例用 kill -9（SIGTERM 会误杀它认领的真 practice/frpc 句柄），清完必须回头核对预设目录与 agent.cordis.yml 无残留登记。
