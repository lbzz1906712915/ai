---
name: dsh-daemon-merge-plan
description: DSH 网关完成态：统一身份 dsh-gateway v2.0.0，单监听 8888（工具路由 /v1/* 仅回环）；含繁忙设备守卫；Harness 归 launchd 保活
type: project
scope: repo
created: 2026-08-31
updated: 2026-09-10
---
目标：把独立 Node 工具服务(tool-service.js)与统一守护(8888, Python)合并为一个服务，对外行为与身份一致。

已完成（2026-08-31）：
1. 合并：新增 `unified_daemon/tools.py`（工具面完整复刻，envelope/错误码/参数校验逐条对齐），守护进程先双监听、后单监听（各为独立 ThreadingHTTPServer 线程）；update-dsh.js 加 `--status/--update[--no-restart]` CLI 供 Python 子进程调用；tool-service 退出 MANAGED_SERVICES 进 BUILTIN_SERVICES；删除 tool-service.js/tool-service-start.sh/daemon.js 等旧实现。
2. 等价性验证：21 例逐路由新旧对比全过；对齐 Node 整数值浮点序列化（1305.0→1305，`_normalize_numbers`）。
3. 韧性验证：合并后守护 kill -9 → launchd 拉回 → 双面+5 槽位全绿，Harness 3080/公网口无恙。
4. **身份统一（最终态）**：服务定名 `dsh-gateway`，版本 2.0.0（config.GATEWAY_NAME/GATEWAY_VERSION，两面共用）。envelope `service` 字段、两面 `/help`、`/status`、`/v1/system/version`、三份 openapi（dsh 工具面 + DSHUnifiedDaemon 管理面 + envelope.schema.json）全部统一；工具面 `/health` 报 daemonPid 证明同进程；两面 `/help` 互指。8888 契约仍是加法改动（faces/version 为新增字段，槽位 id `tool-service` 不变，Android 管理器无感）。
5. **测试插件沙箱化**：新增 `DSH_PRESET_ROOT` 覆写预设根（默认不变），persist 对缺 `apply` 导出的源码照写但回 `warnings` 告警。起因是一次演练残留的坏插件把"新建会话"全打挂（见下）。

6. **资产收口（归属唯一化）**：工具面契约迁入项目 `toolplane/`（openapi.yaml + schemas/ + README.md），行情抓取与更新/校验脚本迁入 `scripts/`；`tools.py` 改用 config 里的项目内路径常量，`update-dsh.js` 安装目录改由 `DSH_INSTALL_DIR` 注入，`validate-contract.py` 全部路径项目内推导并去掉旧实现分支。撤销 `ai/Project/DSHToolService/`（git 历史可恢复），`~/Documents/dsh/` 只留 Harness 安装本体（node_modules/package.json/patches/deepseek-daemon.sh——最后这个是 update-dsh 的回退启动脚本，必须保留）。同步改引用：stock-quote 技能、ai/README、项目 README。新增接口现在要同步五处（tools.py dispatch + tool_help、toolplane/openapi.yaml、错误码清单、必要时 envelope.schema.json、依赖记录），清单在项目 README。

7. **双规范审计与收口**：文档面——`validate-contract.py` 升级为三方对齐（契约路径 ↔ tools.py dispatch ↔ 两面 `/help` 路由，operationId 以 `Legacy` 结尾者豁免未宣传）+ 错误码双向比对；`toolplane/README.md` 建错误码清单；契约补 `code` 别名声明、非 ASCII 的 `operationId` 改 ASCII。代码面——Envelope 平铺改为跳过保留键（实测线上顶层 `schemaVersion` 曾被行情脚本覆盖成 `2.0`，违反 schema 的 `const 1.1`；现回 `1.1`，上游原值保留在 `data` 内）；`agent.cordis.yml` 登记改 tmp+os.replace 原子写（半截写入会打挂所有新建会话）；端口与公网 IP 全部收口到 config 单一来源（`DSH_CONTROL_PORT` / `DSH_TOOL_SERVICE_PORT` / `DSH_PRACTICE_PORT` / `DSH_PRACTICE_TUNNEL_PORT` / `DSH_HARNESS_PORT` / `DSH_HOMEBREW_PREFIX` 派生工具链），此前演练换端口后 `/help` 会谎报；项目根路径由 config 派生，顺带修掉源码里 `Documents/AI` 与真实 `Documents/ai` 的大小写不一致（原先只靠 APFS 大小写不敏感卷兜住）；管理面 do_GET/do_POST 加兜底 except 回 JSON；工具面访问日志复用 `util.append_api_log`。测试 32→34 项（新增 Envelope 保留键与 warnings 形状断言）。

8. **审计后仍开放项**：`unified_daemon/plot.py` 是并行会话未接线的模块（当前死代码，交接说明在项目 `tmp/` 而 tmp 每日清理，需尽快接线）；SIGTERM 不结束 `serve_forever`（实际靠 launchd SIGKILL 退出，改 `os._exit` 需实测退出时序）；8888 的 `Access-Control-Allow-Origin: *` 使局域网任意网页可跨源读状态与日志（去掉前需确认无网页消费方）；`tools.py` 约 660 行占包体三成（行情/构建/插件三域可再拆）；契约各路由的成功 `data` 无独立 schema（只有通用 Envelope）；api-logs 无轮转。

9. **繁忙设备守卫（2026-09-09，用户指令：标记繁忙的设备停装包停测试，未标记默认可装调试）**：`GET/POST /v1/android/busy`（键=物理序列号，tablet/phone 别名与 mDNS 传输名登记时折算，离线按别名展开值/字面值兜底）；构建安装入口前置守卫——目标全忙 409 `DEVICE_BUSY` 连构建都不跑（省 1-10 分钟白等），部分忙照常装其余并在 `skippedDevices`/warnings `DEVICE_BUSY_SKIPPED` 上报；状态落 `~/.dsh/device-busy.json`（`DSH_DEVICE_BUSY_PATH` 测试覆写），**损坏时故意拒绝安装（fail-closed）**而非放行。接口细节以 /help 与 toolplane/openapi.yaml 为准，此处只记设计取向。
 10. **设备卡=繁忙开关（2026-09-09，用户指令：首页平板/手机两卡一组一排，定位是开关，点卡片切繁忙）**：管理面新增 `POST /api/v1/devices/{tablet|phone}/busy`（body `{"busy":bool}`，键折算复用工具面逻辑；tools.py 因继承 control.Handler，control 侧只能在路由内惰性导入防循环）；`/status` 新增 `devices[]`（key/name/deviceId/serial/busy/self）与 `androidId` 回显——**busy/self 真相全在守护侧，App 只渲染**（本地镜像 deviceStates 仅首帧占位）。**ANDROID_ID 关键事实：Android 8+ 每个应用签名各自独立 ID，`adb shell settings get secure android_id` 读到的是 shell 值≠App 实际发送值**（实测：手机 App=7a5162abc530f941、平板 App=6b8f0f5ac0c7c504，与 Practice 隧道日志 android_id 一致；shell 值 38bbbe…/b03a66… 是假线索）。核实手段：管理面非本机来源请求记审计行进 `~/.dsh/api-logs/8888.log`（via=lan/tunnel 才记，local 不记——util.peer_via 返回 'local' 不是'本机'），看 /status 回显的 androidId。

**Why:** 进程合并后"定义上仍是两个系统"——每条工具响应还自称 dsh-tool-service。用户确认按"身份合一、端口不合"收口：两个端口是真实安全边界（8888 局域网裸奔但只给粗粒度管理；旧工具监听回环但权限重），不合并；身份层（名字/版本/自述/文档）必须是一个服务。

**端口统一（2026-09-06，用户指令"把Jack也一起统一了 使用8888"，覆盖上面"端口不合"决策）：** 工具路由 /v1/* 并入 8888 单监听，旧独立工具监听退役；`GatewayHandler(ToolPlaneHandler, control.Handler)` 做双面路由——/v1/* 与 /health、/health/live、/health/ready 走工具逻辑且仅本机回环来源可调（非回环一律 403 `LOOPBACK_ONLY`，错误码清单已补），/help 返回合并自述（管理骨架 + tools 键），/health 归工具心跳、快照用 /status。实测当时旧监听因 LaunchAgent env `DSH_TOOL_SERVICE_HOST=0.0.0.0` 实际绑全网卡且无鉴权，端口统一 + 回环闸门后安全边界更严（该死配置已清：2026-09-06 launchctl unsetenv 后进程环境无此项）。涉及同步：config.py TOOL_PORT 默认 CONTROL_PORT、main.py 单服务器、faces/conventions/routes 文案、toolplane openapi servers→8888、README 错误码表 + 五处消费方（预设 dsh-tool-service.mjs、memory-recall 插件 3 文件、stock-quote/github-asset-sync SKILL.md、ai/README、Android MainActivity.kt 端口改 8888（现有 APK 实测已无旧端口串，无需重装））、api-logs 工具调用并入 8888.log（管理面 /api/v1/logs?port=8888 可读）。

**How to apply:** 服务级称呼一律用 dsh-gateway；改工具面接口只改 `unified_daemon/tools.py` + 项目内 `toolplane/openapi.yaml`，并跑 `scripts/validate-contract.py`（线上 `GET /v1/system/validate` 跑的就是同一个脚本）；契约与脚本只有一个家，不存在跨目录同步问题（历史上曾有两份副本、静默分叉过一次，已收口）；改管理面接口同步 DSHUnifiedDaemon/openapi.yaml 与 /help（8888 契约只加不破）；版本号只改 config.GATEWAY_VERSION 一处。**重启守护用 `launchctl kickstart -k gui/$(id -u)/com.deepseek.unified-daemon`；`POST /v1/dsh` 是"更新 Harness"（npm 装 latest 并重启 3080），不是重启守护**——点错会白跑几分钟 npm install 并把 3080 也搭进去。并跑演练起新实例必须设 `DSH_INSTANCE_LOCK=/tmp/xx.lock`；**演练若涉及写 Agent 插件，必须同时设 `DSH_PRESET_ROOT=/tmp/xx-root`**，否则产物落线上预设——缺 apply 导出的插件会让所有新建会话启动失败（旧会话不受影响，因为插件在会话启动时才加载；现象是"老会话能用、新会话建不了"）。persist 现在对这种源码照写但在 warnings 里告警。清理演练实例用 kill -9（SIGTERM 会误杀它认领的真 practice/frpc 句柄），清完必须回头核对预设目录与 agent.cordis.yml 无残留登记。
